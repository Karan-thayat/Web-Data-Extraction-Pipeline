import json
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as conditions
from selenium.webdriver.support.ui import WebDriverWait

from .base_scraper import BaseScraper, Page, check_status
from .beautifulsoup_scraper import text


def parse_dom(html, url, parser, index):
    soup = BeautifulSoup(html, "html.parser")
    if parser == "countries":
        fields = {
            "country": "name",
            "capital": "capital",
            "population": "population",
            "area_km2": "area",
        }
        return Page(
            url,
            [
                {key: text(row, ".country-" + cls) for key, cls in fields.items()}
                for row in soup.select(".country")
            ],
            None,
        )
    if parser == "hockey":
        fields = {
            "team": "name",
            "year": "year",
            "wins": "wins",
            "losses": "losses",
            "ot_losses": "ot-losses",
            "win_pct": "pct",
            "goals_for": "gf",
            "goals_against": "ga",
            "goal_diff": "diff",
        }
        rows = [
            {key: text(row, "." + cls) for key, cls in fields.items()} for row in soup.select("tr.team")
        ]
        # The first page's Next arrow points back to page 1. Use the numbered links.
        link = next(
            (
                a["href"]
                for a in soup.select("ul.pagination a[href]")
                if a.get_text(strip=True) == str(index + 2)
            ),
            None,
        )
        return Page(url, rows, urljoin(url, link) if link else None)
    years = [a["id"] for a in soup.select("a.year-link[id]")]
    rows = [
        {
            "year": years[index],
            "title": text(row, ".film-title"),
            "nominations": text(row, ".film-nominations"),
            "awards": text(row, ".film-awards"),
            "best_picture": bool(row.select_one(".film-best-picture i")),
        }
        for row in soup.select("tr.film")
    ]
    link = urljoin(url, "#" + years[index + 1]) if index + 1 < len(years) else None
    return Page(url, rows, link)


class SeleniumScraper(BaseScraper):
    def __enter__(self):
        options = webdriver.ChromeOptions()
        options.add_argument("--headless=new")
        options.add_argument("--disable-dev-shm-usage")
        options.set_capability("goog:loggingPrefs", {"performance": "ALL"})
        options.add_experimental_option("prefs", {"profile.default_content_setting_values.images": 2})
        options.page_load_strategy = "eager"
        self.driver = webdriver.Chrome(options=options)
        self.driver.set_page_load_timeout(self.source.timeout)
        self.wait = WebDriverWait(self.driver, self.source.timeout)
        return self

    def __exit__(self, *args):
        try:
            self.driver.quit()
        finally:
            super().__exit__(*args)

    def check_network(self):
        for event in self.driver.get_log("performance"):
            msg = json.loads(event["message"])["message"]
            params = msg["params"]
            if msg["method"] == "Network.responseReceived" and params["type"] in ("Document", "XHR"):
                response = params["response"]
                if response["url"].startswith(self.source.url):
                    check_status(response["status"], response["url"], response["headers"])

    def fetch(self, url, index):
        parser = self.source.parser
        selector = {"countries": ".country", "hockey": "tr.team", "films": "tr.film"}[parser]
        if parser == "films":
            self.driver.get(self.source.url)
            self.check_network()
            links = self.wait.until(
                conditions.presence_of_all_elements_located((By.CSS_SELECTOR, ".year-link"))
            )
            year = links[index].get_attribute("id")
            self.policy.check(f"{self.source.url}?ajax=true&year={year}")
            self.policy.wait()
            links[index].click()
        else:
            self.driver.get(url)
            self.check_network()
        self.wait.until(conditions.visibility_of_element_located((By.CSS_SELECTOR, selector)))
        self.check_network()
        self.policy.check(self.driver.current_url)
        return parse_dom(self.driver.page_source, self.driver.current_url, parser, index)
