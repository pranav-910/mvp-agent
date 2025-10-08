from appium import webdriver
from appium.options.android import UiAutomator2Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By
from appium.webdriver.common.appiumby import AppiumBy
from bs4 import BeautifulSoup
import time

# Desired Capabilities
# These capabilities tell Appium how to configure the automation session.
options = UiAutomator2Options()
options.platform_name = 'Android'
options.device_name = 'emulator-5554'  # Replace with your device name (e.g., 'Pixel 4 API 30')
options.platform_version = '16' # Replace with your Android version
# options.app_package = 'com.android.chrome'  # Chrome app package name
# options.app_activity = 'com.google.android.apps.chrome.Main'  # Chrome main activity
options.set_capability('browserName', 'Chrome')
# options.set_capability('chromedriverAutodownload', True)
# options.set_capability('autoGrantPermissions', True)  # Automatically grant permissions
options.set_capability('chromedriverExecutable', "C:\\Users\\prana\\Downloads\\chromedriver.exe")
options.new_command_timeout = 60000

# Appium server URL
appium_server_url = 'http://127.0.0.1:4723'

# Initialize the driver
driver = webdriver.Remote(appium_server_url, options=options)

try:
    # Wait for Chrome app to launch
    print("Launching Chrome app...")
    # time.sleep(3)  # Give Chrome time to fully load

    # # guest_button = driver.find_element(AppiumBy.XPATH, '//android.widget.Button[@text="Use without an account"]')
    # # guest_button.click()

    # WebDriverWait(driver, 10).until(
    #     EC.presence_of_element_located((AppiumBy.XPATH, '//android.widget.Button[@text="Use without an account"]'))
    # ).click()

    # WebDriverWait(driver, 10).until(
    #     EC.presence_of_element_located((AppiumBy.XPATH, '//android.widget.Button[@text="Got it"]'))
    # ).click()

    time.sleep(5)

    contexts = driver.contexts
    print("Available contexts:", contexts)

    # for context in contexts:
    #     if 'WEBVIEW' in context:
    #         try:
    #             driver.switch_to.context(context)
    #             print(f"Switched to context: {context}")
    #         except Exception as e:
    #             print(f"Failed to switch context due to: {e}")
    #         break

    # Wait for Chrome to be ready and navigate to a URL
    driver.get('https://amazon.in/')
    print("Navigated to Amazon homepage")

    time.sleep(5)

    # print(driver.page_source)

    with open('amazon_page_source.html', 'w', encoding='utf-8') as f:
        f.write(driver.execute_script("return document.documentElement.outerHTML;"))
    print('HTML content save to amazon_page_source.html')

    soup = BeautifulSoup(driver.page_source, 'html.parser')

    # Extract the search box element
    # search_box_by_text = soup.find_all(string="Search")
    # for element in search_box_by_text:
    #     print(element.find_parent())

    # Wait for the search box to be present
    search_box = WebDriverWait(driver, 15).until(
        EC.presence_of_element_located((By.CSS_SELECTOR, 'input[placeholder="Search Amazon.in"]'))
    )

    time.sleep(7)

    
    # # Example interaction: Search for "Smart Watches"
    search_box.clear()
    search_box.send_keys('Smart Watches')
    search_box.submit()
    
    
    # # Wait for search results to load
    # WebDriverWait(driver, 10).until(
    #     EC.presence_of_element_located((By.ID, 'search'))
    # )

    time.sleep(5)

    print("Chrome app launched successfully and search completed!")

except Exception as e:
    print(f"An error occurred: {e}")
    # Take a screenshot for debugging if needed
    # try:
    #     driver.save_screenshot("error_screenshot.png")
    #     print("Screenshot saved as error_screenshot.png")
    # except:
    #     pass

finally:
    # Close the Chrome app
    if driver:
        driver.quit()
        print("Chrome app closed.")