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


def find_elements_with_attribute_text_detailed(html: str, text: str) -> List[Dict[str, Any]]:
    """
    Finds all elements in the given HTML where any attribute name or value contains the given text.
    Returns detailed information about each match.
    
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
        page.goto(url="https://signup.live.com/signup?sru=https%3a%2f%2flogin.live.com%2foauth20_authorize.srf%3flc%3d16393%26client_id%3d9199bf20-a13f-4107-85dc-02114787ef48%26cobrandid%3dab0455a0-8d03-46b9-b18b-df2f57b9e44c%26mkt%3dEN-IN%26opid%3d46290201C24C9360%26opidt%3d1760294008%26uaid%3d7cfc12d94400aba83d6a8962cf93aeab%26contextid%3dB73D3E503847FA52%26opignore%3d1&mkt=EN-IN&uiflavor=web&fl=dob%2cflname%2cwld&cobrandid=ab0455a0-8d03-46b9-b18b-df2f57b9e44c&client_id=9199bf20-a13f-4107-85dc-02114787ef48&uaid=7cfc12d94400aba83d6a8962cf93aeab&suc=9199bf20-a13f-4107-85dc-02114787ef48&fluent=2&lic=1", timeout=60000, wait_until="domcontentloaded")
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

            command = input("Enter command (print/detailed/search): ")

            if command == "exit":
                break

            if command == "print":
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
            else:
                print("Available commands: print, detailed, search")
            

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
    

