import asyncio
import platform
import re
import uuid
import json
import time
import csv
from pathlib import Path
from urllib.parse import urljoin
import traceback
from typing import List, TypedDict, Dict, Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse, FileResponse, JSONResponse
from pydantic import BaseModel
from playwright.sync_api import sync_playwright, Page, Browser
from playwright_stealth import Stealth
from PIL import Image
from langgraph.graph import StateGraph, END
from bs4 import BeautifulSoup

from llm import LLMProvider, get_refined_prompt, get_agent_action
from config import SCREENSHOTS_DIR, ANTHROPIC_MODEL, GROQ_MODEL, OPENAI_MODEL

# --- FastAPI App Initialization ---
app = FastAPI(title="LangGraph Web Agent with Memory")

# --- In-Memory Job Storage ---
JOB_QUEUES = {}
JOB_RESULTS = {}

# --- NEW: Token Cost Analysis Configuration ---
ANALYSIS_DIR = Path("analysis")
REPORT_CSV_FILE = Path("report.csv")


# Prices per 1 Million tokens
TOKEN_COSTS = {
    "anthropic": {
        "claude-3-haiku-20240307": {"input": 0.25, "output": 1.25},
        "claude-3-5-haiku-20241022": {"input": 0.8, "output": 4.0},
        "claude-sonnet-4-5-20250929": {"input": 3.0, "output": 15.0},
        "claude-3-5-sonnet-20240620": {"input": 3.0, "output": 15.0}
    },
    "openai": {
        "gpt-4o": {"input": 5.0, "output": 15.0}
    },
    "groq": {
        "llama3-8b-8192": {"input": 0.05, "output": 0.10}
    }
}

MODEL_MAPPING = {
    LLMProvider.ANTHROPIC: ANTHROPIC_MODEL,
    LLMProvider.GROQ: GROQ_MODEL,
    LLMProvider.OPENAI: OPENAI_MODEL
}

# --- Helper Functions ---
def get_current_timestamp():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

def push_status(job_id: str, msg: str, details: dict = None):
    q = JOB_QUEUES.get(job_id)
    if q:
        entry = {"ts": get_current_timestamp(), "msg": msg}
        if details: entry["details"] = details
        q.put_nowait(entry)

def resize_image_if_needed(image_path: Path, max_dimension: int = 2000):
    try:
        with Image.open(image_path) as img:
            if max(img.size) > max_dimension:
                img.thumbnail((max_dimension, max_dimension), Image.LANCZOS)
                img.save(image_path)
    except Exception as e:
        print(f"Warning: Could not resize image {image_path}. Error: {e}")

def find_elements_with_attribute_text_detailed(html: str, text: str) -> List[Dict[str, Any]]:
    
    if not html or not text:
        return []
        
    soup = BeautifulSoup(html, 'html.parser')
    matching_elements = []
    text_lower = text.lower()

    for element in soup.find_all(True):
        if not hasattr(element, 'attrs') or not element.attrs:
            continue
            
        matched_attributes = []
        
        for attr_name, attr_value in element.attrs.items():
            try:
                if attr_value is None:
                    continue
                    
                # Convert list attributes to string
                if isinstance(attr_value, list):
                    attr_value_str = ' '.join(str(v) for v in attr_value)
                else:
                    attr_value_str = str(attr_value)
                
                # Check for matches
                name_match = text_lower in attr_name.lower()
                value_match = text_lower in attr_value_str.lower()
                
                if name_match or value_match:
                    matched_attributes.append({
                        'name': attr_name,
                        'value': attr_value_str,
                        'name_match': name_match,
                        'value_match': value_match
                    })
                    
            except (AttributeError, TypeError):
                continue
        
        if matched_attributes:
            # Generate useful selectors
            selectors = []
            
            # ID selector
            if element.get('id'):
                selectors.append(f"#{element['id']}")
            
            # Class selector
            if element.get('class'):
                classes = element['class'] if isinstance(element['class'], list) else [element['class']]
                # Convert all class values to strings
                class_strings = [str(cls) for cls in classes]
                selectors.append(f".{'.'.join(class_strings)}")
            
            # Tag selector
            selectors.append(element.name)
            
            # Attribute selectors for matched attributes
            for attr in matched_attributes:
                if attr['name'] in ['id', 'class']:
                    continue  # Already handled above
                selectors.append(f"{element.name}[{attr['name']}*='{attr['value'][:20]}']")
            
            matching_elements.append({
                'element_html': str(element),
                'tag_name': element.name,
                'matched_attributes': matched_attributes,
                'suggested_selectors': selectors[:3],  # Top 3 most useful selectors
                'all_attributes': dict(element.attrs) if element.attrs else {}
            })

    return matching_elements

def find_elements_with_text_live(page, text: str) -> List[Dict[str, Any]]:
    """
    Finds all elements on the LIVE page where any attribute name, value, or text content contains the given text.
    This function works with dynamically rendered elements and conditional content.
    
    Parameters:
        page: Playwright page object
        text (str): The text to search for (case-insensitive).

    Returns:
        List[Dict]: A list of dictionaries containing element info, selectors, and interaction capabilities.
    """
    if not text:
        return []
    
    # Escape the search text for JavaScript
    escaped_text = text.replace('"', '\\"')
    
    # JavaScript function to search for elements comprehensively with fuzzy matching
    js_search_script = f"""
    (function() {{
        const searchText = "{escaped_text}".toLowerCase();
        const results = [];
        
        function normalizeText(text) {{
            if (!text) return '';
            return text.toLowerCase()
                .replace(/[\\s_-]+/g, '')
                .replace(/[^a-z0-9]/g, '');
        }}
        
        function calculateMatchScore(searchNorm, targetNorm, originalTarget) {{
            let score = 0;
            
            if (targetNorm === searchNorm) {{
                score = 100;
            }} else if (targetNorm.startsWith(searchNorm)) {{
                score = 80;
            }} else if (targetNorm.includes(searchNorm)) {{
                score = 60;
            }} else if (targetNorm.endsWith(searchNorm)) {{
                score = 40;
            }} else {{
                return 0;
            }}
            
            if (targetNorm.length === searchNorm.length) {{
                score += 20;
            }}
            
            if (originalTarget.includes(' ') && searchText.includes(' ')) {{
                score += 10;
            }}
            
            return Math.min(score, 100);
        }}
        
        function generateSelector(element) {{
            const selectors = [];
            
            // ID selector (highest priority)
            if (element.id) {{
                selectors.push('#' + element.id);
            }}
            
            // Class selector
            if (element.className && typeof element.className === 'string') {{
                const classes = element.className.trim().split(/\\s+/).filter(c => c.length > 0);
                if (classes.length > 0) {{
                    selectors.push('.' + classes.join('.'));
                }}
            }}
            
            // Data attributes
            for (let attr of element.attributes) {{
                if (attr.name.startsWith('data-') && attr.value) {{
                    selectors.push(`[${{attr.name}}="${{attr.value}}"]`);
                }}
            }}
            
            // Specific attribute selectors
            ['name', 'type', 'role', 'aria-label'].forEach(attrName => {{
                const value = element.getAttribute(attrName);
                if (value) {{
                    selectors.push(`[${{attrName}}="${{value}}"]`);
                }}
            }});
            
            // Text-based selector (for unique text)
            const textContent = element.textContent?.trim();
            if (textContent && textContent.length > 0 && textContent.length < 50) {{
                selectors.push(`text="${{textContent}}"`);
                selectors.push(`:has-text("${{textContent}}")`);
            }}
            
            // Tag-based selector (lowest priority)
            selectors.push(element.tagName.toLowerCase());
            
            return selectors;
        }}
        
        function checkElement(element) {{
            const matches = [];
            const searchNormalized = normalizeText(searchText);
            
            // Check all attributes with fuzzy matching
            for (let attr of element.attributes) {{
                const attrNameNorm = normalizeText(attr.name);
                const attrValueNorm = normalizeText(attr.value);
                
                const nameScore = calculateMatchScore(searchNormalized, attrNameNorm, attr.name);
                const valueScore = calculateMatchScore(searchNormalized, attrValueNorm, attr.value);
                
                if (nameScore > 0 || valueScore > 0) {{
                    matches.push({{
                        type: 'attribute',
                        name: attr.name,
                        value: attr.value,
                        nameMatch: nameScore > 0,
                        valueMatch: valueScore > 0,
                        nameScore: nameScore,
                        valueScore: valueScore,
                        maxScore: Math.max(nameScore, valueScore)
                    }});
                }}
            }}
            
            // Check text content with fuzzy matching
            const textContent = element.textContent?.trim() || '';
            const innerText = element.innerText?.trim() || '';
            
            const textContentNorm = normalizeText(textContent);
            const textContentScore = calculateMatchScore(searchNormalized, textContentNorm, textContent);
            
            if (textContentScore > 0) {{
                matches.push({{
                    type: 'textContent',
                    value: textContent,
                    match: true,
                    score: textContentScore
                }});
            }}
            
            if (innerText !== textContent) {{
                const innerTextNorm = normalizeText(innerText);
                const innerTextScore = calculateMatchScore(searchNormalized, innerTextNorm, innerText);
                
                if (innerTextScore > 0) {{
                    matches.push({{
                        type: 'innerText', 
                        value: innerText,
                        match: true,
                        score: innerTextScore
                    }});
                }}
            }}
            
            // Check placeholder, value, and other common text properties with fuzzy matching
            ['placeholder', 'value', 'title', 'alt', 'aria-label'].forEach(prop => {{
                const value = element[prop] || element.getAttribute(prop);
                if (value) {{
                    const valueNorm = normalizeText(value);
                    const propScore = calculateMatchScore(searchNormalized, valueNorm, value);
                    
                    if (propScore > 0) {{
                        matches.push({{
                            type: 'property',
                            name: prop,
                            value: value,
                            match: true,
                            score: propScore
                        }});
                    }}
                }}
            }});
            
            return matches;
        }}
        
        // Get all elements in the document (including dynamically added ones)
        const allElements = document.querySelectorAll('*');
        
        allElements.forEach((element, index) => {{
            const matches = checkElement(element);
            
            if (matches.length > 0) {{
                const rect = element.getBoundingClientRect();
                const computedStyle = window.getComputedStyle(element);
                
                // Check visibility and interaction capabilities
                const isVisible = (
                    rect.width > 0 && 
                    rect.height > 0 && 
                    computedStyle.visibility !== 'hidden' && 
                    computedStyle.display !== 'none' &&
                    element.offsetParent !== null
                );
                
                const isInteractive = (
                    element.tagName.toLowerCase() in {{'button': 1, 'a': 1, 'input': 1, 'select': 1, 'textarea': 1}} ||
                    element.onclick !== null ||
                    element.getAttribute('onclick') ||
                    element.getAttribute('href') ||
                    computedStyle.cursor === 'pointer' ||
                    element.hasAttribute('tabindex')
                );
                
                const isClickable = (
                    isInteractive ||
                    element.addEventListener ||
                    computedStyle.pointerEvents !== 'none'
                );
                
                results.push({{
                    index: index,
                    tagName: element.tagName.toLowerCase(),
                    matches: matches,
                    selectors: generateSelector(element),
                    isVisible: isVisible,
                    isInteractive: isInteractive,
                    isClickable: isClickable,
                    position: {{
                        x: Math.round(rect.x),
                        y: Math.round(rect.y),
                        width: Math.round(rect.width),
                        height: Math.round(rect.height)
                    }},
                    styles: {{
                        display: computedStyle.display,
                        visibility: computedStyle.visibility,
                        cursor: computedStyle.cursor,
                        pointerEvents: computedStyle.pointerEvents
                    }},
                    textContent: element.textContent?.trim()?.substring(0, 100) || '',
                    innerHTML: element.innerHTML?.substring(0, 200) || '',
                    outerHTML: element.outerHTML?.substring(0, 300) || ''
                }});
            }}
        }});
        
        // Sort by relevance (visible and interactive elements first, then by match quality)
        results.sort((a, b) => {{
            const maxMatchScoreA = Math.max(...a.matches.map(m => m.score || 0), 0);
            const maxMatchScoreB = Math.max(...b.matches.map(m => m.score || 0), 0);
            
            const scoreA = (a.isVisible ? 10 : 0) + (a.isInteractive ? 5 : 0) + (a.isClickable ? 3 : 0) + (maxMatchScoreA / 10);
            const scoreB = (b.isVisible ? 10 : 0) + (b.isInteractive ? 5 : 0) + (b.isClickable ? 3 : 0) + (maxMatchScoreB / 10);
            return scoreB - scoreA;
        }});
        
        return results;
    }})();
    """
    
    try:
        # Execute the JavaScript and get results
        results = page.evaluate(js_search_script)
        
        # Process and enhance results
        processed_results = []
        for result in results:
            # Calculate priority score with match scores
            priority_score = 0
            if result['isVisible']:
                priority_score += 10
            if result['isInteractive']:
                priority_score += 5
            if result['isClickable']:
                priority_score += 3
            
            # Add match quality score (scale down from 0-100 to 0-10 range)
            match_scores = [match.get('score', 0) for match in result['matches']]
            max_match_score = max(match_scores) if match_scores else 0
            priority_score += max_match_score / 10  # 100 -> 10, 80 -> 8, 60 -> 6
            
            # Determine interaction capabilities
            interaction_methods = []
            if result['isClickable']:
                interaction_methods.append('click')
            if result['tagName'] in ['input', 'textarea']:
                interaction_methods.append('fill')
                interaction_methods.append('press')
            if result['tagName'] == 'select':
                interaction_methods.append('selectOption')
            
            processed_result = {
                'element_index': result['index'],
                'tag_name': result['tagName'],
                'matches': result['matches'],
                'suggested_selectors': result['selectors'][:5],  # Top 5 selectors
                'is_visible': result['isVisible'],
                'is_interactive': result['isInteractive'],
                'is_clickable': result['isClickable'],
                'position': result['position'],
                'styles': result['styles'],
                'interaction_methods': interaction_methods,
                'text_content': result['textContent'],
                'inner_html': result['innerHTML'],
                'outer_html': result['outerHTML'],
                'priority_score': priority_score,
                'element_summary': f"{result['tagName']} ({'visible' if result['isVisible'] else 'hidden'}, {'interactive' if result['isInteractive'] else 'static'}) - {len(result['matches'])} matches",
                'all_attributes': {}  # Keep compatibility with existing code
            }
            processed_results.append(processed_result)
        
        return processed_results
        
    except Exception as e:
        print(f"Error in live element search: {e}")
        return []

# --- NEW: Cost Analysis Function ---
def save_analysis_report(analysis_data: dict):
    """Calculates final costs, saves a detailed JSON report, and appends to a summary CSV."""
    job_id = analysis_data["job_id"]
    provider = analysis_data["provider"]
    model = analysis_data["model"]
    
    total_input = 0
    total_output = 0
    
    for step in analysis_data["steps"]:
        total_input += step.get("input_tokens", 0)
        total_output += step.get("output_tokens", 0)

    analysis_data["total_input_tokens"] = total_input
    analysis_data["total_output_tokens"] = total_output

    cost_info = TOKEN_COSTS.get(provider, {}).get(model)
    # --- MODIFIED: Add a more robust fallback for different Anthropic model names ---
    if not cost_info and provider == "anthropic":
        model_name_lower = model.lower()
        if "sonnet" in model_name_lower:
            # Default to the latest Sonnet pricing if a specific version isn't matched
            cost_info = TOKEN_COSTS.get("anthropic", {}).get("claude-3.5-sonnet-20240620")
        elif "haiku" in model_name_lower:
            cost_info = TOKEN_COSTS.get("anthropic", {}).get("claude-3-haiku-20240307")


    total_cost = 0.0
    if cost_info:
        input_cost = (total_input / 1_000_000) * cost_info["input"]
        output_cost = (total_output / 1_000_000) * cost_info["output"]
        total_cost = input_cost + output_cost
    
    # Format the cost to a string with 5 decimal places to ensure precision in output files.
    total_cost_usd_str = f"{total_cost:.5f}"
    analysis_data["total_cost_usd"] = total_cost_usd_str

    # 1. Save detailed JSON report in analysis/ directory
    try:
        ANALYSIS_DIR.mkdir(exist_ok=True)
        json_report_path = ANALYSIS_DIR / f"{job_id}.json"
        with open(json_report_path, 'w') as f:
            json.dump(analysis_data, f, indent=2)
    except Exception as e:
        print(f"Error saving JSON analysis report for job {job_id}: {e}")

    # 2. Append summary to report.csv
    try:
        file_exists = REPORT_CSV_FILE.is_file()
        with open(REPORT_CSV_FILE, 'a', newline='') as csvfile:
            writer = csv.writer(csvfile)
            header = ['job_id', 'total_input_tokens', 'total_output_tokens', 'total_cost_usd']
            if not file_exists:
                writer.writerow(header)
            
            row = [job_id, total_input, total_output, total_cost_usd_str]
            writer.writerow(row)
    except Exception as e:
        print(f"Error updating CSV report: {e}")


# --- API Models ---
class SearchRequest(BaseModel):
    url: str
    query: str
    top_k: int
    llm_provider: LLMProvider = LLMProvider.ANTHROPIC

# --- LangGraph Agent State with Memory ---
class AgentState(TypedDict):
    job_id: str
    browser: Browser
    page: Page
    query: str
    top_k: int
    provider: LLMProvider
    refined_query: str
    results: List[dict]
    screenshots: List[str]
    job_artifacts_dir: Path
    step: int
    max_steps: int
    last_action: dict
    history: List[str] 
    token_usage: List[dict] # NEW: To store token usage per step
    found_element_context: dict # NEW: To store context about found elements

# --- LangGraph Nodes ---
def navigate_to_page(state: AgentState) -> AgentState:
    try:
        state['page'].goto(state['query'], wait_until='domcontentloaded', timeout=60000)
        push_status(state['job_id'], "navigation_complete", {"url": state['query']})
    except Exception as e:
        push_status(state['job_id'], "navigation_failed", {"url": state['query'], "error": str(e)})
        print(f"Navigation failed: {e}")
        # Still continue with the process even if navigation partially fails
    
    try:
        inputs = state['page'].query_selector_all('input')
        for inp in inputs:
            try:
                if inp.is_enabled() and inp.is_visible():
                    inp.fill("")
            except Exception as e:
                print(f"Failed to clear input field: {e}")
    except Exception as e:
        print(f"Failed to clear input fields: {e}")

    return state

def agent_reasoning_node(state: AgentState) -> AgentState:
    job_id = state['job_id']
    push_status(job_id, "agent_step", {"step": state['step'], "max_steps": state['max_steps']})
    
    screenshot_path = state['job_artifacts_dir'] / f"{state['step']:02d}_step.png"
    try:
        # Add timeout and error handling for screenshot
        state['page'].screenshot(path=screenshot_path, timeout=10000)  # 10 second timeout
        resize_image_if_needed(screenshot_path)
        state['screenshots'].append(f"screenshots/{job_id}/{state['step']:02d}_step.png")
        print(f"Screenshot saved: {screenshot_path}")
    except Exception as e:
        # If screenshot fails, create a placeholder and continue
        push_status(job_id, "screenshot_failed", {"error": str(e), "step": state['step']})
        print(f"Screenshot failed at step {state['step']}: {e}")
        # Create empty file to avoid breaking the flow
        screenshot_path.touch()
        state['screenshots'].append(f"screenshots/{job_id}/{state['step']:02d}_step.png")

    # Enhanced history formatting with element context
    history_text = "\n".join(state['history'])
    
    # Add found element context to the history if available
    if state.get('found_element_context'):
        element_ctx = state['found_element_context']
        history_text += f"\n\n🎯 COMPREHENSIVE ELEMENT SEARCH RESULTS FROM PREVIOUS STEP:"
        history_text += f"\n• Search Text: '{element_ctx['text']}'"
        history_text += f"\n• Total Matches Found: {element_ctx.get('total_matches', 0)}"
        
        # Add information about all found elements (sorted by priority with live analysis)
        if element_ctx.get('all_elements'):
            visible_elements = [e for e in element_ctx['all_elements'] if e.get('is_visible')]
            interactive_elements = [e for e in element_ctx['all_elements'] if e.get('is_interactive')]
            
            history_text += f"\n• LIVE DOM ANALYSIS - All Found Elements (sorted by relevance):"
            history_text += f"\n  📊 Summary: {len(visible_elements)} visible, {len(interactive_elements)} interactive out of {len(element_ctx['all_elements'])} total"
            
            for elem in element_ctx['all_elements'][:5]:  # Show first 5 elements in detail
                priority_indicator = "🎯 HIGH PRIORITY" if elem.get('priority_score', 0) > 15 else "📍 NORMAL"
                visibility_indicator = "👁️ VISIBLE" if elem.get('is_visible') else "👻 HIDDEN"
                interactive_indicator = "🖱️ INTERACTIVE" if elem.get('is_interactive') else "📄 STATIC"
                
                history_text += f"\n  {priority_indicator} Element {elem['index']}: {elem['element_summary']}"
                history_text += f"\n    Status: {visibility_indicator} | {interactive_indicator} | Score: {elem.get('priority_score', 0)}"
                
                # Show position info if available
                if elem.get('position'):
                    pos = elem['position']
                    history_text += f"\n    Position: ({pos.get('x', 0)}, {pos.get('y', 0)}) Size: {pos.get('width', 0)}x{pos.get('height', 0)}"
                
                history_text += f"\n    Best Selectors: {', '.join(elem['suggested_selectors'][:3])}"
                
                if elem.get('interactive_indicators'):
                    history_text += f"\n    Interaction Methods: {', '.join(elem['interactive_indicators'][:4])}"
                
                if elem.get('attribute_matches_summary'):
                    history_text += f"\n    Match Details: {', '.join(elem['attribute_matches_summary'][:2])}"
            
            if element_ctx.get('total_matches', 0) > 5:
                history_text += f"\n  ... and {element_ctx['total_matches'] - 5} more elements"
        
        # Add recommended selectors with priority guidance
        if element_ctx.get('all_suggested_selectors'):
            history_text += f"\n• 🎯 TOP RECOMMENDED SELECTORS FOR INTERACTION:"
            visible_elem_selectors = []
            other_selectors = []
            
            # Separate selectors from visible vs hidden elements
            for elem in element_ctx['all_elements'][:5]:
                if elem.get('is_visible') and elem.get('suggested_selectors'):
                    visible_elem_selectors.extend(elem['suggested_selectors'][:2])
                elif elem.get('suggested_selectors'):
                    other_selectors.extend(elem['suggested_selectors'][:1])
            
            # Show visible element selectors first
            if visible_elem_selectors:
                history_text += f"\n  🌟 FROM VISIBLE ELEMENTS (RECOMMENDED):"
                for i, selector in enumerate(visible_elem_selectors[:5], 1):
                    history_text += f"\n    {i}. {selector}"
            
            # Show other selectors
            if other_selectors:
                history_text += f"\n  � OTHER AVAILABLE SELECTORS:"
                for i, selector in enumerate(other_selectors[:3], 1):
                    history_text += f"\n    {i}. {selector}"
        
        history_text += f"\n💡 SMART INTERACTION TIPS:"
        history_text += f"\n  • Prioritize selectors from VISIBLE and INTERACTIVE elements"
        history_text += f"\n  • Use HIGH PRIORITY elements first - they're most likely your target"
        history_text += f"\n  • Check element position if multiple matches exist"
        history_text += f"\n  • Consider element interaction methods (click, fill, press, etc.)"
        
        # Debug output
        print(f"🤖 COMPREHENSIVE ELEMENT CONTEXT FOR AGENT:")
        print(f"   Search Text: '{element_ctx['text']}'")
        print(f"   Total Matches: {element_ctx.get('total_matches', 0)}")
        print(f"   Available Selectors: {len(element_ctx.get('all_suggested_selectors', []))}")
        print(f"   Enhanced history length: {len(history_text)} chars")
        print(f"   Context includes: {len(element_ctx.get('all_elements', []))} detailed elements")
    
    # MODIFIED: Capture token usage from agent action with error handling
    try:
        action_response, usage = get_agent_action(
            query=state['refined_query'],
            url=state['page'].url,
            html=state['page'].content(),
            provider=state['provider'],
            screenshot_path=screenshot_path,
            history=history_text
        )
        
        # NEW: Store usage for this step
        state['token_usage'].append({
            "task": f"agent_step_{state['step']}",
            **usage
        })

        push_status(job_id, "agent_thought", {
            "thought": action_response.get("thought", "No thought provided."),
            "usage": usage
        })
        
        # Validate that we have a proper action
        if not action_response or not isinstance(action_response, dict):
            raise ValueError("Invalid action response format")
            
        action = action_response.get("action")
        if not action or not isinstance(action, dict) or not action.get("type"):
            raise ValueError("Missing or invalid action in response")
            
        state['last_action'] = action
        
    except Exception as e:
        # Handle LLM parsing errors gracefully
        error_msg = f"Failed to get agent action: {str(e)}"
        push_status(job_id, "agent_error", {"error": error_msg, "step": state['step']})
        print(f"Agent reasoning error at step {state['step']}: {error_msg}")
        
        # Provide a default action to continue or finish
        state['last_action'] = {
            "type": "finish", 
            "reason": f"Agent reasoning failed: {error_msg}"
        }
        
        # Still record some usage info if available
        state['token_usage'].append({
            "task": f"agent_step_{state['step']}_failed",
            "input_tokens": 0,
            "output_tokens": 0,
            "error": error_msg
        })
    
    # Clear found element context after agent has processed it
    if state.get('found_element_context'):
        state['found_element_context'] = {}
    
    return state

def execute_action_node(state: AgentState) -> AgentState:
    job_id = state['job_id']
    action = state['last_action']
    page = state['page']
    
    push_status(job_id, "executing_action", {"action": action})
    
    try:
        action_type = action.get("type")
        if action_type == "click":
            page.locator(action["selector"]).click(timeout=5000)
        elif action_type == "fill":
            page.locator(action["selector"]).fill(action["text"])
        elif action_type == "press":
            page.locator(action["selector"]).press(action["key"])
        elif action_type == "scroll":
            page.evaluate("window.scrollBy(0, window.innerHeight)")
        elif action_type == "extract":
            items = action.get("items", [])
            for item in items:
                if 'url' in item and isinstance(item.get('url'), str):
                    item['url'] = urljoin(page.url, item['url'])
            state['results'].extend(items)
            push_status(job_id, "partial_result", {"new_items_found": len(items), "total_items": len(state['results'])})
        elif action_type == "extract_correct_selector_using_text":
            search_text = action.get("text", "")
            if not search_text:
                state['history'].append(f"Step {state['step']}: ❌ FAILED - No text provided for element search")
                raise ValueError("No text provided for extract_correct_selector_using_text action")
            
            # Use live search to find elements in the current DOM (including dynamic content)
            result = find_elements_with_text_live(page, search_text)

            if result:
                # Store ALL matched elements context for the agent to use
                all_elements_context = []
                all_selectors = []
                
                for i, match in enumerate(result):
                    element_html = match.get('outer_html', 'N/A')
                    suggested_selectors = match.get('suggested_selectors', [])
                    matches = match.get('matches', [])
                    tag_name = match.get('tag_name', 'unknown')
                    is_visible = match.get('is_visible', False)
                    is_interactive = match.get('is_interactive', False)
                    is_clickable = match.get('is_clickable', False)
                    interaction_methods = match.get('interaction_methods', [])
                    position = match.get('position', {})
                    
                    # Collect all selectors from all matches
                    all_selectors.extend(suggested_selectors)
                    
                    # Enhanced interactive indicators from live analysis
                    interactive_indicators = interaction_methods.copy()
                    if is_visible:
                        interactive_indicators.append("visible")
                    if is_interactive:
                        interactive_indicators.append("interactive")
                    if is_clickable:
                        interactive_indicators.append("clickable")
                    
                    # Analyze matches for better context
                    attribute_matches = []
                    for match_info in matches:
                        if match_info['type'] == 'attribute':
                            match_desc = f"{match_info['name']}"
                            if match_info.get('nameMatch') and match_info.get('valueMatch'):
                                match_desc += " (both name & value match)"
                            elif match_info.get('nameMatch'):
                                match_desc += " (attribute name match)"
                            else:
                                match_desc += " (attribute value match)"
                            attribute_matches.append(match_desc)
                        else:
                            attribute_matches.append(f"{match_info['type']}: {match_info.get('value', '')[:30]}...")
                    
                    # Use existing priority score or calculate one
                    priority_score = match.get('priority_score', 0)
                    
                    # Visibility and position info
                    visibility_info = "visible" if is_visible else "hidden"
                    position_info = f"@{position.get('x', 0)},{position.get('y', 0)}" if position else ""
                    
                    # Create detailed context for each element
                    element_context = {
                        "index": i + 1,
                        "tag_name": tag_name,
                        "element_html": element_html[:500] + "..." if len(element_html) > 500 else element_html,
                        "suggested_selectors": suggested_selectors,
                        "matched_attributes": matches,  # Keep original match format
                        "interactive_indicators": interactive_indicators,
                        "attribute_matches_summary": attribute_matches,
                        "element_summary": f"{tag_name} ({visibility_info}, {', '.join(interactive_indicators[:3]) if interactive_indicators else 'static'}) - {len(matches)} matches {position_info}",
                        "priority_score": priority_score,
                        "is_visible": is_visible,
                        "is_interactive": is_interactive,
                        "is_clickable": is_clickable,
                        "position": position
                    }
                    all_elements_context.append(element_context)
                
                # Sort elements by priority (most likely to be the target first)
                all_elements_context.sort(key=lambda x: x['priority_score'], reverse=True)
                
                # Remove duplicate selectors while preserving order
                unique_selectors = list(dict.fromkeys(all_selectors))
                
                # Store comprehensive element context for the agent
                state['found_element_context'] = {
                    "text": search_text,
                    "total_matches": len(result),
                    "all_elements": all_elements_context,
                    "all_suggested_selectors": unique_selectors[:10],  # Top 10 unique selectors
                    "summary": f"Found {len(result)} elements containing '{search_text}'"
                }
                
                # Create detailed history entry with all context
                history_details = []
                for i, elem_ctx in enumerate(all_elements_context[:5]):  # Show first 5 in history
                    priority_indicator = "🎯 HIGH PRIORITY" if elem_ctx.get('priority_score', 0) > 10 else "📍"
                    selectors_str = ", ".join(elem_ctx['suggested_selectors'][:2])  # Top 2 selectors per element
                    interactive_info = f" ({', '.join(elem_ctx['interactive_indicators'])})" if elem_ctx['interactive_indicators'] else ""
                    history_details.append(f"  {priority_indicator} {i+1}. {elem_ctx['element_summary']}{interactive_info}")
                    history_details.append(f"     Selectors: [{selectors_str}]")
                
                if len(result) > 5:
                    history_details.append(f"  📋 ... and {len(result) - 5} more elements (use top priority ones first)")
                
                visible_count = sum(1 for elem in all_elements_context if elem.get('is_visible', False))
                interactive_count = sum(1 for elem in all_elements_context if elem.get('is_interactive', False))
                
                history_entry = f"Step {state['step']}: ✅ FOUND {len(result)} TARGET ELEMENTS! Text: '{search_text}'"
                history_entry += f"\n📊 LIVE ANALYSIS: {visible_count} visible, {interactive_count} interactive elements"
                history_entry += "\n" + "\n".join(history_details)
                history_entry += f"\n🎯 TOP RECOMMENDED SELECTORS: {', '.join(unique_selectors[:5])}"
                history_entry += f"\n💡 NEXT ACTION: Choose a selector from VISIBLE/INTERACTIVE elements for best results!"
                history_entry += f"\n🔍 TIP: Prioritize elements marked as 'HIGH PRIORITY' - they're most likely to be your target"
                
                state['history'].append(history_entry)

                # Enhanced debug output
                print(f"🔍 LIVE ELEMENT SEARCH DEBUG:")
                print(f"   Search Text: '{search_text}'")
                print(f"   Total Matches: {len(result)}")
                print(f"   Visible Elements: {visible_count}")
                print(f"   Interactive Elements: {interactive_count}")
                print(f"   Unique Selectors: {len(unique_selectors)}")
                print(f"   Top 3 Selectors: {unique_selectors[:3]}")
                print(f"   Elements by Priority (Live Analysis):")
                for i, elem in enumerate(all_elements_context[:3]):  # Show first 3 detailed
                    priority_icon = "🎯" if elem.get('priority_score', 0) > 15 else "📍"
                    visibility_icon = "👁️" if elem.get('is_visible') else "👻"
                    interactive_icon = "🖱️" if elem.get('is_interactive') else "📄"
                    position_info = f"@{elem.get('position', {}).get('x', 0)},{elem.get('position', {}).get('y', 0)}" if elem.get('position') else ""
                    
                    print(f"     {priority_icon}{visibility_icon}{interactive_icon} {i+1}. {elem['tag_name']} (Score: {elem.get('priority_score', 0)}) - {len(elem['matched_attributes'])} matches {position_info}")
                    print(f"        Selectors: {elem['suggested_selectors'][:2]}")
                    if elem['interactive_indicators']:
                        print(f"        Capabilities: {', '.join(elem['interactive_indicators'][:4])}")
                print(f"   🤖 Agent Context: {len(all_elements_context)} prioritized elements with live DOM analysis")
            else:
                # No elements found
                state['history'].append(f"Step {state['step']}: ❌ NO ELEMENTS FOUND! Text: '{search_text}' - No elements contain this text in their attributes")
                print(f"🔍 ELEMENT SEARCH DEBUG: No elements found containing '{search_text}'")

        elif action_type == "close_popup":
            soup = BeautifulSoup(page.content(), 'html.parser')

            elements = soup.find_all(class_=re.compile(r'overlay'))
            for el in elements:
                classname = el.get('class')
                print(classname)
                if classname:
                    for cls in classname:
                        try:
                            page.evaluate(f"document.querySelector('.{cls}')?.click()")
                        except Exception as e:
                            print(f"Failed to click on .{cls}: {e}")

            time.sleep(5)

            inputs = page.query_selector_all('input')

            for inp in inputs:
                try:
                    if inp.is_enabled() and inp.is_visible():
                        inp.fill("")
                except Exception as e:
                    print(f"Failed to clear input fields: {e}")

            raise ValueError(f"No parent element found for text '{action.get('text')}'.")
        else:
            raise ValueError(f"No element found with text '{action.get('text')}'.")
        page.wait_for_timeout(2000)
        state['history'].append(f"Step {state['step']}: Action `{json.dumps(action)}` executed successfully.")

    except Exception as e:
        error_message = str(e).splitlines()[0] 
        push_status(job_id, "action_failed", {"action": action, "error": error_message})
        state['history'].append(f"Step {state['step']}: Action `{json.dumps(action)}` FAILED with error: '{error_message}'")
        
    state['step'] += 1
    state['history'] = state['history']
    return state

# --- LangGraph Supervisor Logic ---
def supervisor_node(state: AgentState) -> str:
    if state['last_action'].get("type") == "finish":
        push_status(state['job_id'], "agent_finished", {"reason": state['last_action'].get("reason")})
        return END
    if len(state['results']) >= state['top_k']:
        push_status(state['job_id'], "agent_finished", {"reason": f"Collected {len(state['results'])}/{state['top_k']} items."})
        return END
    if state['step'] > state['max_steps']:
        push_status(state['job_id'], "agent_stopped", {"reason": "Max steps reached."})
        return END
    return "continue"

# --- Build the Graph ---
builder = StateGraph(AgentState)
builder.add_node("navigate", navigate_to_page)
builder.add_node("reason", agent_reasoning_node)
builder.add_node("execute", execute_action_node)
builder.set_entry_point("navigate")
builder.add_edge("navigate", "reason")
builder.add_conditional_edges("execute", supervisor_node, {END: END, "continue": "reason"})
builder.add_edge("reason", "execute")
graph_app = builder.compile()

# --- The Core Job Orchestrator ---
def run_job(job_id: str, payload: dict):
    provider = payload["llm_provider"]
    job_analysis = {
        "job_id": job_id,
        "timestamp": get_current_timestamp(),
        "provider": provider,
        "model": MODEL_MAPPING.get(provider, "unknown"),
        "query": payload["query"],
        "url": payload["url"],
        "steps": []
    }
    
    with Stealth().use_sync(sync_playwright()) as p:
        browser = p.chromium.launch(headless=False, args=['--no-sandbox', '--disable-dev-shm-usage'])
        page = browser.new_page()
        final_result = {}
        final_state = {}
        try:
            push_status(job_id, "job_started", {"provider": provider, "query": payload["query"]})
            
            # MODIFIED: Capture token usage from prompt refinement
            refined_query, usage = get_refined_prompt(payload["url"], payload["query"], provider)
            job_analysis["steps"].append({"task": "refine_prompt", **usage})
            push_status(job_id, "prompt_refined", {"refined_query": refined_query, "usage": usage})

            initial_state = AgentState(
                job_id=job_id, browser=browser, page=page, query=payload["url"],
                top_k=payload["top_k"], provider=provider,
                refined_query=refined_query, results=[], screenshots=[],
                job_artifacts_dir=SCREENSHOTS_DIR / job_id,
                step=1, max_steps=100, last_action={},
                history=[],
                token_usage=[], # Initialize empty token usage list
                found_element_context={} # Initialize empty element context
            )
            initial_state['job_artifacts_dir'].mkdir(exist_ok=True)
            
            # graph_app.get_graph().draw_png()
            final_state = graph_app.invoke(initial_state, {"recursion_limit": 200})

            final_result = {"job_id": job_id, "results": final_state['results'], "screenshots": final_state['screenshots']}
        except Exception as e:
            push_status(job_id, "job_failed", {"error": str(e), "trace": traceback.format_exc()})
            final_result["error"] = str(e)
        finally:
            JOB_RESULTS[job_id] = final_result
            push_status(job_id, "job_done")
            
            # NEW: Aggregate and save analysis report
            if final_state:
                job_analysis["steps"].extend(final_state.get('token_usage', []))
            save_analysis_report(job_analysis)
            
            page.close()
            browser.close()

# --- FastAPI Endpoints ---
@app.post("/search")
async def start_search(req: SearchRequest):
    job_id = str(uuid.uuid4())
    JOB_QUEUES[job_id] = asyncio.Queue()
    loop = asyncio.get_event_loop()
    loop.run_in_executor(None, run_job, job_id, req.dict())
    return {"job_id": job_id, "stream_url": f"/stream/{job_id}", "result_url": f"/result/{job_id}"}

@app.get("/stream/{job_id}")
async def stream_status(job_id: str):
    q = JOB_QUEUES.get(job_id)
    if not q: raise HTTPException(status_code=404, detail="Job not found")
    async def event_generator():
        while True:
            try:
                msg = await asyncio.wait_for(q.get(), timeout=60)
                yield f"data: {json.dumps(msg)}\n\n"
                if msg["msg"] in ("job_done", "job_failed"): break
            except asyncio.TimeoutError: yield ": keep-alive\n\n"
    return StreamingResponse(event_generator(), media_type="text/event-stream")

@app.get("/result/{job_id}")
async def get_result(job_id: str):
    result = JOB_RESULTS.get(job_id)
    if not result: return JSONResponse({"status": "pending"}, status_code=202)
    return JSONResponse(result)

@app.get("/screenshots/{job_id}/{filename}")
async def get_screenshot(job_id: str, filename: str):
    file_path = SCREENSHOTS_DIR / job_id / filename
    if not file_path.exists(): raise HTTPException(status_code=404, detail="Screenshot not found")
    return FileResponse(file_path)

@app.get("/")
async def client_ui():
    return FileResponse(Path(__file__).parent / "static/test_client.html")

