from urllib.parse import urljoin

from playwright.sync_api import sync_playwright

from .base_scraper import BaseScraper, Page, check_status, same_origin


class PlaywrightScraper(BaseScraper):
    def __enter__(self):
        self.runtime = sync_playwright().start()
        try:
            self.browser = self.runtime.chromium.launch()
            self.tab = self.browser.new_page(viewport={"width": 1000, "height": 450})
            self.tab.set_default_timeout(self.source.timeout * 1000)
            self.tab.route("**/*", self.guard)
            self.batch = 0
        except Exception:
            self.runtime.stop()
            raise
        return self

    def __exit__(self, *args):
        try:
            self.browser.close()
        finally:
            self.runtime.stop()
            super().__exit__(*args)

    def guard(self, route):
        request = route.request
        if not same_origin(self.source.url, request.url) or request.resource_type in ("image", "font"):
            route.abort()
        elif not self.policy.rules.can_fetch(request.url, self.policy.session.headers["User-Agent"]):
            route.abort()
        else:
            route.continue_()

    def rows(self):
        self.tab.locator(".quote").first.wait_for()
        return self.tab.locator(".quote").evaluate_all("""cards => cards.map(c => ({
            quote: c.querySelector('.text')?.textContent,
            author: c.querySelector('.author')?.textContent,
            tags: Array.from(c.querySelectorAll('.tag'), t => t.textContent)
        }))""")

    def fetch(self, url, index):
        if self.source.parser == "scroll":
            try:
                return self.scroll(index)
            except Exception:
                self.batch = 0
                raise
        response = self.tab.goto(url, wait_until="domcontentloaded")
        check_status(response.status, url, response.headers)
        rows = self.rows()
        link = self.tab.locator("li.next a")
        href = link.first.get_attribute("href") if link.count() else None
        return Page(self.tab.url, rows, urljoin(self.tab.url, href) if href else None)

    def scroll(self, index):
        # On resume, reconstruct the in-memory DOM but emit only the requested batch.
        first_batch = self.batch
        while self.batch <= index:
            if self.batch > first_batch:
                self.policy.wait()
            api = urljoin(self.source.url, f"/api/quotes?page={self.batch + 1}")
            self.policy.check(api)
            with self.tab.expect_response(api) as result:
                if self.batch == 0:
                    response = self.tab.goto(self.source.url, wait_until="domcontentloaded")
                    check_status(response.status, self.source.url, response.headers)
                    self.seen = 0
                else:
                    self.tab.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            response = result.value
            check_status(response.status, api, response.headers)
            data = response.json()
            self.tab.wait_for_function(
                "n => document.querySelectorAll('.quote').length >= n",
                arg=self.seen + len(data["quotes"]),
            )
            rows = self.rows()[self.seen :]
            self.seen += len(rows)
            self.batch += 1
            if not data["has_next"] and self.batch <= index:
                raise ValueError("Scroll ended before the checkpoint")
        link = f"{self.source.url}#batch={self.batch + 1}" if data["has_next"] else None
        return Page(self.source.url, rows, link)
