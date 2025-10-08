import os
import json
import time
import asyncio
import logging
import subprocess
from pathlib import Path
from filelock import FileLock
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError
from playwright_stealth import Stealth
import aiohttp

# ------------------------- Logger Setup -------------------------
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("android_browser")

# ------------------------- Configuration -------------------------
UTILS_FOLDER = "utils"
PORT_MAP_FILE = Path(UTILS_FOLDER) / "device_port_map.json"
PORT_MAP_LOCK = str(PORT_MAP_FILE) + ".lock"
BASE_PORT = 9222
SCREENSHOTS_FOLDER = "screenshots"
DOWNLOADS_FOLDER = "downloads"

# Create necessary directories
os.makedirs(UTILS_FOLDER, exist_ok=True)
os.makedirs(SCREENSHOTS_FOLDER, exist_ok=True)
os.makedirs(DOWNLOADS_FOLDER, exist_ok=True)

# ------------------------- Utility Functions -------------------------

def get_connected_devices():
    """Get list of connected Android devices."""
    try:
        result = subprocess.run(["adb", "devices"], capture_output=True, text=True, check=True)
        lines = result.stdout.strip().split('\n')[1:]  # Skip header
        devices = []
        for line in lines:
            if line.strip() and 'device' in line:
                device_id = line.split()[0]
                devices.append(device_id)
        return devices
    except subprocess.CalledProcessError:
        logger.error("❌ ADB not found or no devices connected")
        return []

def get_devtools_port(device_id):
    """Assign or retrieve a unique port for a device."""
    with FileLock(PORT_MAP_LOCK):
        port_map = {}
        if PORT_MAP_FILE.exists():
            try:
                port_map = json.loads(PORT_MAP_FILE.read_text())
            except json.JSONDecodeError:
                logger.warning("⚠️ Failed to parse port map file. Starting fresh.")

        if device_id not in port_map:
            assigned_ports = set(port_map.values())
            port = BASE_PORT
            while port in assigned_ports:
                port += 1
            port_map[device_id] = port
            PORT_MAP_FILE.write_text(json.dumps(port_map, indent=2))
        return port_map[device_id]

def run_adb_command(device_id, *args):
    """Run ADB command safely."""
    try:
        cmd = ["adb", "-s", device_id] + list(args)
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        return result.stdout.strip()
    except subprocess.CalledProcessError as e:
        logger.warning(f"ADB command failed: {' '.join(args)} | {e}")
        return None

def setup_chrome_remote_debugging(device_id):
    """Setup Chrome for remote debugging."""
    logger.info(f"[{device_id}] 🔧 Setting up Chrome remote debugging...")
    
    # Enable Chrome remote debugging
    run_adb_command(device_id, "shell", "am", "start", 
                   "-n", "com.android.chrome/com.google.android.apps.chrome.IntentDispatcher",
                   "-a", "android.intent.action.VIEW",
                   "--ez", "enable-remote-debugging", "true")
    
    # Force stop Chrome first
    run_adb_command(device_id, "shell", "am", "force-stop", "com.android.chrome")
    time.sleep(2)

def force_stop_chrome(device_id):
    """Force stop Chrome browser."""
    logger.info(f"[{device_id}] 🚪 Force-stopping Chrome...")
    run_adb_command(device_id, "shell", "am", "force-stop", "com.android.chrome")

def start_chrome_incognito(device_id):
    """Launch Chrome in incognito mode with remote debugging."""
    logger.info(f"[{device_id}] 🌀 Launching Chrome in incognito mode...")
    run_adb_command(device_id, "shell", "am", "start",
                   "-n", "com.android.chrome/com.google.android.apps.chrome.Main",
                   "-d", "chrome://incognito",
                   "--ez", "create_new_tab", "true")

    logger.info(f"[{device_id}] ✅ Chrome launched")

def start_chrome_normal(device_id):
    """Launch Chrome in normal mode with remote debugging."""
    logger.info(f"[{device_id}] 🌀 Launching Chrome in normal mode...")
    run_adb_command(device_id, "shell", "am", "start",
                   "-n", "com.android.chrome/com.google.android.apps.chrome.IntentDispatcher",
                   "-a", "android.intent.action.VIEW",
                   "-d", "about:blank",
                   "--ez", "create_new_tab", "true")
    logger.info(f"[{device_id}] ✅ Chrome launched")

def forward_port(device_id, port):
    """Forward port for DevTools connection."""
    run_adb_command(device_id, "forward", f"tcp:{port}", "localabstract:chrome_devtools_remote")
    logger.info(f"[{device_id}] 🔌 Port {port} forwarded")

async def wait_for_devtools(port, retries=10, delay=2):
    """Wait for DevTools endpoint to be available."""
    url = f"http://localhost:{port}/json/version"
    logger.info(f"⏳ Waiting for DevTools on port {port}...")
    
    async with aiohttp.ClientSession() as session:
        for attempt in range(retries):
            try:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=5)) as resp:
                    if resp.status == 200:
                        logger.info("✅ DevTools endpoint is ready")
                        return True
            except Exception as e:
                logger.debug(f"DevTools connection attempt {attempt + 1} failed: {e}")
            
            await asyncio.sleep(delay)
    
    logger.error("❌ DevTools endpoint not available")
    return False

def clean_chrome_downloads(device_id):
    """Clean existing downloads from Chrome."""
    logger.info(f"[{device_id}] 🗑️ Cleaning up existing downloads...")
    # Clear Chrome downloads
    run_adb_command(device_id, "shell", "rm", "-f", "/sdcard/Download/*")
    run_adb_command(device_id, "shell", "rm", "-f", "/sdcard/Android/data/com.android.chrome/files/Download/*")

def get_device_info(device_id):
    """Get basic device information."""
    info = {}
    info["device_id"] = device_id
    info["model"] = run_adb_command(device_id, "shell", "getprop", "ro.product.model")
    info["android_version"] = run_adb_command(device_id, "shell", "getprop", "ro.build.version.release")
    info["brand"] = run_adb_command(device_id, "shell", "getprop", "ro.product.brand")
    return info

# ------------------------- Core Browser Controller -------------------------

async def open_website_on_android(device_id, url, incognito=True, wait_time=5, take_screenshot=False, custom_actions=None):
    """
    Open any website on Android device using Chrome.
    
    Args:
        device_id (str): Android device ID
        url (str): Website URL to open
        incognito (bool): Use incognito mode (default: True)
        wait_time (int): Time to wait after opening URL (seconds)
        take_screenshot (bool): Take screenshot after loading
        custom_actions (function): Optional custom function to perform actions on the page
    
    Returns:
        dict: Result containing status, page info, and any extracted data
    """
    logger.info(f"[{device_id}] 🚀 Opening website: {url}")
    
    # Setup
    port = get_devtools_port(device_id)
    
    # Launch Chrome
    force_stop_chrome(device_id)
    await asyncio.sleep(2)
    
    if incognito:
        start_chrome_incognito(device_id)
    else:
        start_chrome_normal(device_id)
    
    await asyncio.sleep(3)
    forward_port(device_id, port)
    await asyncio.sleep(2)
    
    # Wait for DevTools
    if not await wait_for_devtools(port):
        return {"status": "error", "message": "Failed to connect to Chrome DevTools"}
    
    result = {
        "status": "success", 
        "url": url, 
        "device_id": device_id,
        "incognito": incognito,
        "data": {}
    }

    async with Stealth().use_async(async_playwright()) as p:
        try:
            # Connect to Chrome on Android
            browser = await p.chromium.connect_over_cdp(f"http://localhost:{port}")
            context = browser.contexts[0] if browser.contexts else await browser.new_context()
            page = await context.new_page()

            # Navigate to the website
            logger.info(f"[{device_id}] 🌐 Navigating to: {url}")
            await page.goto(url, timeout=30000)
            
            # Wait for the specified time
            await asyncio.sleep(wait_time)

            page_source = await page.content()

            with open('page_source.html', 'w', encoding='utf-8') as f:
                f.write(page_source)

            print(f"Page source saved to page_source.html")

            await page.click('.css-7i7ajc')
            
            # Get page information
            result["data"]["title"] = await page.title()
            result["data"]["final_url"] = page.url
            logger.info(f"[{device_id}] ✅ Page loaded: {result['data']['title']}")
            
            # Take screenshot if requested
            if take_screenshot:
                screenshot_path = os.path.join(SCREENSHOTS_FOLDER, f"{device_id}_{int(time.time())}.png")
                await page.screenshot(path=screenshot_path, full_page=True)
                result["data"]["screenshot"] = screenshot_path
                logger.info(f"[{device_id}] 📸 Screenshot saved: {screenshot_path}")
            
            # Execute custom actions if provided
            if custom_actions and callable(custom_actions):
                try:
                    logger.info(f"[{device_id}] 🎯 Executing custom actions...")
                    custom_result = await custom_actions(page, device_id)
                    result["data"]["custom_actions_result"] = custom_result
                    logger.info(f"[{device_id}] ✅ Custom actions completed")
                except Exception as e:
                    logger.warning(f"[{device_id}] ⚠️ Custom actions failed: {e}")
                    result["data"]["custom_actions_error"] = str(e)
            
            # Get basic page metrics
            result["data"]["viewport"] = await page.evaluate("() => ({ width: window.innerWidth, height: window.innerHeight })")
            result["data"]["scroll_height"] = await page.evaluate("() => document.body.scrollHeight")
            
            await browser.close()

        except Exception as e:
            logger.error(f"[{device_id}] ❌ Failed to open website: {e}")
            result["status"] = "error"
            result["message"] = str(e)
            return result

    logger.info(f"[{device_id}] 🎉 Website opened successfully!")
    return result

# ------------------------- Custom Action Examples -------------------------

async def example_google_search(page, device_id):
    """Example custom action: Perform a Google search."""
    try:
        # Wait for search box
        await page.wait_for_selector("input[name='q']", timeout=10000)
        
        # Type search query
        search_query = "Android automation with Python"
        await page.fill("input[name='q']", search_query)
        logger.info(f"[{device_id}] 🔍 Searching for: {search_query}")
        
        # Press Enter or click search button
        await page.press("input[name='q']", "Enter")
        await asyncio.sleep(3)
        
        # Get search results
        results = await page.query_selector_all("h3")
        search_results = []
        for i, result in enumerate(results[:5]):  # First 5 results
            title = await result.inner_text()
            search_results.append(f"{i+1}. {title}")
        
        return {
            "action": "google_search",
            "query": search_query,
            "results_count": len(search_results),
            "top_results": search_results
        }
    except Exception as e:
        return {"action": "google_search", "error": str(e)}

async def example_form_fill(page, device_id):
    """Example custom action: Fill a form."""
    try:
        # Look for common form elements
        inputs = await page.query_selector_all("input[type='text'], input[type='email'], textarea")
        filled_fields = 0
        
        for input_elem in inputs:
            placeholder = await input_elem.get_attribute("placeholder")
            name = await input_elem.get_attribute("name")
            
            # Fill based on field type
            if placeholder and "email" in placeholder.lower():
                await input_elem.fill("test@example.com")
                filled_fields += 1
            elif placeholder and "name" in placeholder.lower():
                await input_elem.fill("Test User")
                filled_fields += 1
            elif name and "search" in name.lower():
                await input_elem.fill("test search")
                filled_fields += 1
        
        return {
            "action": "form_fill",
            "fields_filled": filled_fields,
            "total_inputs": len(inputs)
        }
    except Exception as e:
        return {"action": "form_fill", "error": str(e)}

async def example_scroll_and_extract(page, device_id):
    """Example custom action: Scroll page and extract text."""
    try:
        # Scroll down multiple times
        scroll_count = 3
        for i in range(scroll_count):
            await page.mouse.wheel(0, 500)
            await asyncio.sleep(1)
        
        # Extract all visible text
        text_content = await page.evaluate("() => document.body.innerText")
        word_count = len(text_content.split())
        
        # Extract all links
        links = await page.query_selector_all("a[href]")
        link_texts = []
        for link in links[:10]:  # First 10 links
            text = await link.inner_text()
            href = await link.get_attribute("href")
            if text and href:
                link_texts.append({"text": text.strip(), "href": href})
        
        return {
            "action": "scroll_and_extract",
            "scrolls_performed": scroll_count,
            "word_count": word_count,
            "links_found": len(link_texts),
            "sample_links": link_texts
        }
    except Exception as e:
        return {"action": "scroll_and_extract", "error": str(e)}

# ------------------------- Main Functions -------------------------

async def demo_websites(device_id):
    """Demo function to open various websites."""
    websites = [
        {
            "url": "https://www.google.com",
            "custom_actions": example_google_search,
            "description": "Google Search with custom search"
        },
        {
            "url": "https://httpbin.org/forms/post",
            "custom_actions": example_form_fill,
            "description": "Form filling example"
        },
        {
            "url": "https://news.ycombinator.com",
            "custom_actions": example_scroll_and_extract,
            "description": "Scroll and extract content"
        },
        {
            "url": "https://www.github.com",
            "take_screenshot": True,
            "description": "GitHub homepage with screenshot"
        }
    ]
    
    results = []
    for site in websites:
        logger.info(f"\n{'='*50}")
        logger.info(f"🌐 Opening: {site['description']}")
        logger.info(f"{'='*50}")
        
        result = await open_website_on_android(
            device_id=device_id,
            url=site["url"],
            incognito=True,
            wait_time=5,
            take_screenshot=site.get("take_screenshot", False),
            custom_actions=site.get("custom_actions")
        )
        
        results.append(result)
        
        # Wait between sites
        await asyncio.sleep(3)
    
    return results

async def main():
    """Main function to run the browser controller."""
    # Check for connected devices
    devices = get_connected_devices()
    if not devices:
        logger.error("❌ No Android devices found. Please:")
        logger.error("   1. Connect your Android device via USB")
        logger.error("   2. Enable USB Debugging in Developer Options")
        logger.error("   3. Run 'adb devices' to verify connection")
        return

    logger.info(f"📱 Found {len(devices)} connected device(s): {devices}")
    
    # Use the first available device
    device_id = devices[0]
    device_info = get_device_info(device_id)
    logger.info(f"🎯 Using device: {device_info}")
    
    # Setup Chrome remote debugging
    setup_chrome_remote_debugging(device_id)
    
    # Replace this URL with any website you want to test
    custom_url = "https://in.iherb.com"  # Change this to any URL
    
    result = await open_website_on_android(
        device_id=device_id,
        url=custom_url,
        incognito=True,
        wait_time=8,
        take_screenshot=True,
        custom_actions=example_scroll_and_extract
    )
    
    # Summary
    print("\n" + "="*60)
    print("FINAL RESULTS SUMMARY")
    print("="*60)
    # for i, result in enumerate([result1, result2] + demo_results, 1):
    #     status = "✅" if result["status"] == "success" else "❌"
    #     url = result.get("url", "Unknown")
    #     title = result.get("data", {}).get("title", "No title")
    #     print(f"{i}. {status} {url} - {title}")

if __name__ == "__main__":
    print("🤖 Android Browser Controller Starting...")
    print("📋 Make sure your Android device is connected and USB debugging is enabled!")
    print("🌐 This script can open ANY website on your Android device!")
    
    # Run the main demo
    asyncio.run(main())
    
    # Or use the simple function:
    # asyncio.run(open_custom_website("https://www.reddit.com", take_screenshot=True))