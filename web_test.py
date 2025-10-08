from playwright.sync_api import sync_playwright
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from playwright_stealth import Stealth
import time
import random
import re

load_dotenv()

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
]

def run():

    with Stealth().use_sync(sync_playwright()) as p:
        browser = p.chromium.launch(headless=False)

        context = browser.new_context(
            user_agent=random.choice(USER_AGENTS),
            extra_http_headers={
                "Accept-Language": "en-US,en;q=0.9",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8"
            }
        )

        page = context.new_page()
        page.goto(url="https://walmart.com", timeout=6000, wait_until="domcontentloaded")
        # page.wait_for_load_state("domcontentloaded")
        page.wait_for_selector(selector="div[class='welcome-no-thanks']", timeout=60000, state='attached')
        soup = BeautifulSoup(page.content(), 'html.parser')
        element = soup.find(string="No thanks!")
        print(element.find_parent().get('class'))
        page.click(f".{element.find_parent().get('class')[0]}")

        time.sleep(2)

        element = soup.find_all(string=re.compile(r'Supplements', re.IGNORECASE))
        for element in element:
            print(f"Found: {element}")
            if element.find_parent().get('class'):
                print(f"Parent class: {element.find_parent().get('class')}")
                page.click(f".{element.find_parent().get('class')[0]}")
        page.click(f".{element[0].find_parent().get('class')[0]}")
        # command = input("Enter command: ")
        # if command == "print":
        #     print(page.content())
        page.click(selector="input[placeholder='Search all of iHerb']")
        page.wait_for_timeout(600000)


if __name__ == "__main__":
    run()