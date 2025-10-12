from playwright.sync_api import sync_playwright
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from playwright_stealth import Stealth
import time
import random
import re

load_dotenv()

from bs4 import BeautifulSoup
from typing import List, Dict, Any

def find_elements_with_attribute_text(html: str, text: str) -> List[str]:
    """
    Finds all elements in the given HTML where any attribute name or value contains the given text.
    
    Parameters:
        html (str): The HTML content as a string.
        text (str): The text to search for in attribute names or values (case-insensitive).

    Returns:
        List[str]: A list of outerHTML strings of matching elements.
    """
    if not html or not text:
        return []
        
    soup = BeautifulSoup(html, 'html.parser')
    matching_elements = []
    text_lower = text.lower()  # Make search case-insensitive

    for element in soup.find_all(True):  # True means all tags
        element_matched = False
        
        # Check if element has any attributes
        if not hasattr(element, 'attrs') or not element.attrs:
            continue
            
        for attr_name, attr_value in element.attrs.items():
            try:
                # Handle None values
                if attr_value is None:
                    continue
                    
                # Convert list attributes (like class) to string
                if isinstance(attr_value, list):
                    attr_value_str = ' '.join(str(v) for v in attr_value)
                else:
                    attr_value_str = str(attr_value)
                
                # Case-insensitive search in both attribute name and value
                if (text_lower in attr_name.lower() or 
                    text_lower in attr_value_str.lower()):
                    matching_elements.append(str(element))
                    element_matched = True
                    break  # No need to check more attributes for this element
                    
            except (AttributeError, TypeError) as e:
                # Skip problematic attributes
                print(f"Warning: Error processing attribute {attr_name}: {e}")
                continue
        
        if element_matched:
            continue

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
    
    # JavaScript function to search for elements comprehensively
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
            
            // XPath selector as fallback
            let path = '';
            let current = element;
            while (current && current.nodeType === Node.ELEMENT_NODE) {{
                let index = 1;
                let sibling = current.previousElementSibling;
                while (sibling) {{
                    if (sibling.tagName === current.tagName) index++;
                    sibling = sibling.previousElementSibling;
                }}
                const tagName = current.tagName.toLowerCase();
                path = `/${{tagName}}[${{index}}]` + path;
                current = current.parentElement;
            }}
            if (path) {{
                selectors.push(`xpath=//${{path.substring(1)}}`);
            }}
            
            // Tag-based selector (lowest priority)
            selectors.push(element.tagName.toLowerCase());
            
            return selectors;
        }}
        
        function normalizeText(text) {{
            if (!text) return '';
            return text.toLowerCase()
                .replace(/[\\s_-]+/g, '')  // Remove spaces, underscores, hyphens
                .replace(/[^a-z0-9]/g, ''); // Keep only alphanumeric
        }}
        

        
        function checkElement(element) {{
            const matches = [];
            const searchNormalized = normalizeText(searchText);
            
            // Check all attributes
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
        
        // Sort by relevance (visible, interactive elements and match quality first)
        results.sort((a, b) => {{
            // Calculate match quality score
            const maxScoreA = Math.max(...a.matches.map(m => m.maxScore || m.score || 50));
            const maxScoreB = Math.max(...b.matches.map(m => m.maxScore || m.score || 50));
            
            // Calculate total relevance score
            const scoreA = (a.isVisible ? 20 : 0) + (a.isInteractive ? 15 : 0) + (a.isClickable ? 10 : 0) + maxScoreA + a.matches.length * 5;
            const scoreB = (b.isVisible ? 20 : 0) + (b.isInteractive ? 15 : 0) + (b.isClickable ? 10 : 0) + maxScoreB + b.matches.length * 5;
            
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
            # Calculate enhanced priority score with fuzzy matching
            priority_score = 0
            
            # Visibility and interaction bonuses
            if result['isVisible']:
                priority_score += 20
            if result['isInteractive']:
                priority_score += 15
            if result['isClickable']:
                priority_score += 10
            
            # Match quality bonus
            match_scores = []
            for match in result['matches']:
                if 'maxScore' in match:
                    match_scores.append(match['maxScore'])
                elif 'score' in match:
                    match_scores.append(match['score'])
                else:
                    match_scores.append(50)  # Default score for old format
            
            if match_scores:
                max_match_score = max(match_scores)
                avg_match_score = sum(match_scores) / len(match_scores)
                priority_score += max_match_score + (avg_match_score * 0.3)
            
            # Number of matches bonus
            priority_score += len(result['matches']) * 5
            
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
                'element_summary': f"{result['tagName']} ({'visible' if result['isVisible'] else 'hidden'}, {'interactive' if result['isInteractive'] else 'static'}) - {len(result['matches'])} matches"
            }
            processed_results.append(processed_result)
        
        return processed_results
        
    except Exception as e:
        print(f"Error in live element search: {{e}}")
        return []

def find_elements_with_attribute_text_detailed(html: str, text: str) -> List[Dict[str, Any]]:
    """
    Finds all elements in the given HTML where any attribute name or value contains the given text.
    Returns detailed information about each match.
    
    NOTE: This function works with static HTML. Use find_elements_with_text_live() for dynamic content.
    
    Parameters:
        html (str): The HTML content as a string.
        text (str): The text to search for in attribute names or values (case-insensitive).

    Returns:
        List[Dict]: A list of dictionaries containing element info, matched attributes, and selectors.
    """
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


USER_AGENTS = [
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/109.0.2227.0 Safari/537.36',
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/110.0.0.0 Safari/537.36',
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/109.0.3497.92 Safari/537.36',
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/110.0.0.0 Safari/537.36',
]

def run():

    with Stealth().use_sync(sync_playwright()) as p:
        browser = p.chromium.launch(headless=False, args = [
            '--disable-blink-features=AutomationControlled',
            '--disable-extensions',
            '--disable-infobars',
            '--no-first-run',
            '--enable-webgl',
            '--use-gl=swiftshader',
            '--enable-accelerated-2d-canvas',
        ])

        context = browser.new_context(
            user_agent=random.choice(USER_AGENTS),
            viewport={'width': random.randint(1024, 1920), 'height': random.randint(768, 1080)},
            device_scale_factor=1,
            has_touch=False,
            is_mobile=False,
            java_script_enabled=True,
            color_scheme='light',
            reduced_motion='no-preference',
            screen={'width': 1920, 'height': 1080},  # Full screen simulation
            extra_http_headers={
                'Accept-Language': 'en-in,en;q=0.9',
                'Accept-Encoding': 'gzip, deflate, br',
                'Referer': 'https://www.google.com/',
            }
        )

        context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

        page = context.new_page()
        # page.goto(url="https://www.linkedin.com/jobs/search?trk=guest_homepage-basic_guest_nav_menu_jobs", timeout=60000, wait_until="domcontentloaded")
        # page.goto(url="https://signup.live.com/signup?sru=https%3a%2f%2flogin.live.com%2foauth20_authorize.srf%3flc%3d16393%26client_id%3d9199bf20-a13f-4107-85dc-02114787ef48%26cobrandid%3dab0455a0-8d03-46b9-b18b-df2f57b9e44c%26mkt%3dEN-IN%26opid%3d46290201C24C9360%26opidt%3d1760294008%26uaid%3d7cfc12d94400aba83d6a8962cf93aeab%26contextid%3dB73D3E503847FA52%26opignore%3d1&mkt=EN-IN&uiflavor=web&fl=dob%2cflname%2cwld&cobrandid=ab0455a0-8d03-46b9-b18b-df2f57b9e44c&client_id=9199bf20-a13f-4107-85dc-02114787ef48&uaid=7cfc12d94400aba83d6a8962cf93aeab&suc=9199bf20-a13f-4107-85dc-02114787ef48&fluent=2&lic=1", timeout=60000, wait_until="domcontentloaded")
        page.goto(url="https://cagle.com", timeout=60000, wait_until="domcontentloaded")
        # page.goto(url="https://iherb.com", timeout=60000, wait_until="domcontentloaded")
        # page.wait_for_load_state("domcontentloaded")
        # page.wait_for_selector(selector="div[class='welcome-no-thanks']", timeout=60000, state='attached')
        time.sleep(5)
        # page_content = page.content()
        # normalized_page_content = re.sub(r'\s+', ' ', page_content).strip()
        # with open("page.html", "w", encoding="utf-8") as f:
        #     f.write(normalized_page_content)
        # page.wait_for_selector("svg", timeout=60000)
        # page.locator(".modal__overlay").click(force=True)

        soup = BeautifulSoup(page.content(), 'html.parser')

        # svgs = soup.find_all('svg')

        # for svg in svgs:
        #     try:
        #         page.click('svg')
        #     except Exception as e:
        #         print(f"Failed to click on svg: {e}")
        # elements = soup.find_all(class_=re.compile(r'overlay'))

        # nested = elements[0].find_parent()
        # print(f"Nested: {elements[0]}")

        # print("="*20)
        
        # for el in elements:
        #     classname = el.get('class')
        #     print(classname)
        #     if classname:
        #         for cls in classname:
        #             try:
        #                 page.evaluate(f"document.querySelector('.{cls}')?.click()")
        #             except Exception as e:
        #                 print(f"Failed to click on .{cls}: {e}")

        time.sleep(5)

        inputs = page.query_selector_all('input')

        for inp in inputs:
            try:
                if inp.is_enabled() and inp.is_visible():
                    inp.fill("")
            except Exception as e:
                print(f"Failed to clear input fields: {e}")

        while True:

            command = input("Enter command (print/detailed/search/live/click): ")

            if command == "exit":
                break

            elif command == "print":
                search_term = input("Enter text to print for: ")
                results = find_elements_with_attribute_text(page.content(), search_term)
                print(f"Found {len(results)} elements with '{search_term}' in attributes:")
                for i, result in enumerate(results[:5]):  # Show first 5 results
                    print(f"{i+1}. {result[:200]}...")
                    
            elif command == "detailed":
                search_term = input("Enter text to search for: ")
                results = find_elements_with_attribute_text_detailed(page.content(), search_term)
                print(f"Found {len(results)} elements with '{search_term}' in attributes:")
                for i, result in enumerate(results[:3]):  # Show first 3 detailed results
                    print(f"\n{i+1}. Tag: {result['tag_name']}")
                    print(f"   Matched attributes: {result['matched_attributes']}")
                    print(f"   Suggested selectors: {result['suggested_selectors']}")
                    print(f"   Element: {result['element_html'][:150]}...")
                    
            elif command == "search":
                search_term = input("Enter text to search for: ")
                results = find_elements_with_attribute_text_detailed(page.content(), search_term)
                print(f"Found {len(results)} elements with '{search_term}' in attributes:")
                for i, result in enumerate(results[:5]):
                    print(f"\n{i+1}. {result['tag_name']} - {result['suggested_selectors'][0] if result['suggested_selectors'] else 'No good selector'}")
                    for attr in result['matched_attributes']:
                        match_type = "name" if attr['name_match'] else "value"
                        print(f"   Match in {match_type}: {attr['name']}='{attr['value'][:50]}...'")
                        
            elif command == "live":
                search_term = input("Enter text to search for (LIVE SEARCH): ")
                results = find_elements_with_text_live(page, search_term)
                print(f"\n🔍 LIVE SEARCH RESULTS: Found {len(results)} elements with '{search_term}'")
                print("="*80)
                
                for i, result in enumerate(results[:10]):  # Show first 10 results
                    visibility = "👁️ VISIBLE" if result['is_visible'] else "👻 HIDDEN"
                    interactivity = "🖱️ INTERACTIVE" if result['is_interactive'] else "📄 STATIC"
                    priority = "🎯 HIGH" if result['priority_score'] > 15 else "📍 NORMAL" if result['priority_score'] > 5 else "⬇️ LOW"
                    
                    print(f"\n{i+1}. {priority} {result['element_summary']}")
                    print(f"   Status: {visibility} | {interactivity}")
                    print(f"   Position: {result['position']['x']},{result['position']['y']} ({result['position']['width']}x{result['position']['height']})")
                    print(f"   Methods: {', '.join(result['interaction_methods']) if result['interaction_methods'] else 'None'}")
                    print(f"   Top Selectors: {', '.join(result['suggested_selectors'][:3])}")
                    
                    # Show match details with scores
                    match_details = []
                    for match in result['matches'][:3]:  # Show first 3 matches
                        if match['type'] == 'attribute':
                            score = match.get('maxScore', 0)
                            match_type = "name" if match.get('nameMatch') else "value"
                            match_details.append(f"{match['name']} ({match_type}, score: {score})")
                        else:
                            score = match.get('score', 0)
                            match_details.append(f"{match['type']}: {match['value'][:30]}... (score: {score})")
                    
                    if match_details:
                        print(f"   Matches: {', '.join(match_details)}")
                    
                    # Show the best match score
                    best_score = max([m.get('maxScore', m.get('score', 0)) for m in result['matches']], default=0)
                    if best_score > 0:
                        match_quality = "🎯 PERFECT" if best_score >= 100 else "🔥 EXCELLENT" if best_score >= 80 else "✅ GOOD" if best_score >= 60 else "📍 PARTIAL"
                        print(f"   Best Match: {match_quality} (Score: {best_score})")
                    
                    if result['text_content']:
                        print(f"   Text: {result['text_content'][:100]}...")
                        
            elif command == "click":
                # Interactive element clicking for testing
                search_term = input("Enter text to find element to click: ")
                results = find_elements_with_text_live(page, search_term)
                
                if not results:
                    print("❌ No elements found!")
                    continue
                
                print(f"Found {len(results)} elements. Showing clickable ones:")
                clickable_elements = [r for r in results if r['is_clickable'] and r['is_visible']]
                
                for i, result in enumerate(clickable_elements[:5]):
                    print(f"{i+1}. {result['element_summary']}")
                    print(f"   Selector: {result['suggested_selectors'][0] if result['suggested_selectors'] else 'N/A'}")
                
                if clickable_elements:
                    try:
                        choice = int(input("Enter number to click (0 to cancel): "))
                        if 1 <= choice <= len(clickable_elements):
                            element = clickable_elements[choice-1]
                            selector = element['suggested_selectors'][0] if element['suggested_selectors'] else None
                            if selector:
                                print(f"🖱️ Clicking element with selector: {selector}")
                                try:
                                    if selector.startswith('text='):
                                        text_content = selector[5:]  # Remove 'text=' prefix
                                        page.locator(f"text={text_content}").click(timeout=5000)
                                    elif selector.startswith('xpath='):
                                        xpath = selector[6:]  # Remove 'xpath=' prefix
                                        page.locator(f"xpath={xpath}").click(timeout=5000)
                                    else:
                                        page.locator(selector).click(timeout=5000)
                                    print("✅ Successfully clicked!")
                                    time.sleep(2)  # Wait for any dynamic content to load
                                except Exception as e:
                                    print(f"❌ Click failed: {e}")
                                    # Try alternative selectors
                                    for alt_selector in element['suggested_selectors'][1:3]:
                                        try:
                                            print(f"🔄 Trying alternative selector: {alt_selector}")
                                            page.locator(alt_selector).click(timeout=3000)
                                            print("✅ Successfully clicked with alternative selector!")
                                            break
                                        except:
                                            continue
                            else:
                                print("❌ No usable selector found")
                    except ValueError:
                        print("❌ Invalid input")
                else:
                    print("❌ No clickable elements found")
                    
            else:
                print("Available commands: print, detailed, search, live, click, exit")
            

        # jobs_element = soup.find(string=re.compile(r'Jobs', re.IGNORECASE))
        
        # if jobs_element:
        #     parent = jobs_element.find_parent()

        #     if el.get('class'):
        #         for class_name in el.get('class'):
        #             if 'overlay' in class_name:
        #                 print(f"Clicking on element with class: {class_name}")
        #                 try:
        #                     page.click(f".{class_name}", timeout=5000)
        #                     time.sleep(2)  # Wait a bit after clicking
        #                 except Exception as e:
        #                     print(f"Failed to click on .{class_name}: {e}")
        # page.locator(f"text={elements[0]}").nth(0).click()
        # print(elements)
        # if element:
        #     print(f"Found: {element}")
        #     print(f"Parent class: {element.find_parent().get('class')}")
        #     page.click(f".{element.find_parent().get('class')[0]}")
        # page.locator("text=Jobs").click()
        # parent_element = element.find_parent()
        # if parent_element and parent_element.get('class'):
        #     page.click(f".{parent_element.get('class')[0]}")
        # element = soup.find(string="No thanks!")
        # print(element.find_parent().get('class'))
        # page.click(f".{element.find_parent().get('class')[0]}")

        # time.sleep(2)

        # element = soup.find_all(string=re.compile(r'Supplements', re.IGNORECASE))
        # for element in element:
        #     print(f"Found: {element}")
        #     if element.find_parent().get('class'):
        #         print(f"Parent class: {element.find_parent().get('class')}")
        #         page.click(f".{element.find_parent().get('class')[0]}")
        # page.click(f".{element[0].find_parent().get('class')[0]}")
        # # command = input("Enter command: ")
        # # if command == "print":
        # #     print(page.content())
        # page.click(selector="input[placeholder='Search all of iHerb']")
        page.wait_for_timeout(600000)


if __name__ == "__main__":
    run()
    

