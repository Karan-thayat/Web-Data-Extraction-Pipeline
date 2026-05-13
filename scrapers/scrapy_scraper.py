"""One isolated Scrapy reactor per crawl. Stream pages to the controller over stdout."""

import asyncio
import json
import logging
import subprocess
import sys
from dataclasses import asdict
from urllib.parse import parse_qsl, urlencode, urlsplit

import scrapy
from scrapy.crawler import CrawlerProcess

from config.settings import AGENT, ROOT, Source

from .base_scraper import TRANSIENT, BaseScraper, Page, Policy, retry_after


def catalogue(response, source):
    rows = []
    for card in response.css(".thumbnail"):
        link = card.css("a.title::attr(href)").get()
        image = card.css("img::attr(src)").get()
        rows.append(
            {
                "product_name": card.css("a.title::attr(title)").get()
                or card.css("a.title::text").get(),
                "price": card.css('[itemprop="price"]::text').get() or card.css(".price::text").get(),
                "currency": card.css('[itemprop="priceCurrency"]::attr(content)').get(),
                "category": source.category,
                "rating": card.css("[data-rating]::attr(data-rating)").get(),
                "description": card.css(".description::text").get(),
                "product_url": response.urljoin(link) if link else None,
                "image_url": response.urljoin(image) if image else None,
            }
        )
    link = response.css('a[rel="next"]::attr(href)').get()
    return Page(response.url, rows, response.urljoin(link) if link else None)


def restaurants(response):
    rows = []
    for item in response.json():
        street = " ".join(filter(None, [item.get("building"), item.get("street")]))
        address = ", ".join(filter(None, [street, item.get("boro"), item.get("zipcode")]))
        rows.append(
            {
                "native_id": item.get("camis"),
                "business_name": item.get("dba"),
                "category": item.get("cuisine_description"),
                "phone": item.get("phone"),
                "address": address or None,
                "city": "New York",
                "country": "US",
            }
        )
    url = urlsplit(response.url)
    params = dict(parse_qsl(url.query))
    limit = int(params.get("$limit", 1000))
    params["$offset"] = int(params.get("$offset", 0)) + limit
    link = url._replace(query=urlencode(params)).geturl() if len(rows) == limit else None
    return Page(response.url, rows, link)


def send(**message):
    print(json.dumps(message), flush=True)


class DirectorySpider(scrapy.Spider):
    name = "directory"

    def __init__(self, source, policy, url, completed, **kwargs):
        super().__init__(**kwargs)
        self.source, self.policy = source, policy
        self.url, self.completed = url, completed

    def request(self, url, attempt=0):
        self.policy.check(url)
        return scrapy.Request(
            url,
            errback=self.failure,
            dont_filter=attempt > 0,
            meta={"attempt": attempt, "handle_httpstatus_all": True},
        )

    async def start(self):
        yield self.request(self.url)

    async def retry(self, request, reason, wait=0):
        attempt = request.meta["attempt"]
        if attempt >= self.source.retries:
            send(error=reason)
            return []
        delay = max(2**attempt, wait)
        send(warning=f"Retry {request.url} in {delay}s after {reason}")
        await asyncio.sleep(delay)
        return [self.request(request.url, attempt + 1)]

    async def failure(self, failure):
        return await self.retry(failure.request, failure.getErrorMessage())

    async def parse(self, response):
        if response.status in TRANSIENT:
            wait = retry_after(response.headers.get("Retry-After", b"").decode())
            return await self.retry(response.request, f"HTTP {response.status}", wait)
        if not 200 <= response.status < 300:
            send(error=f"HTTP {response.status} at {response.url}")
            return []
        try:
            page = (
                restaurants(response)
                if self.source.parser == "restaurants"
                else catalogue(response, self.source)
            )
            self.completed += 1
            send(page=asdict(page))
            if page.next_url and self.completed < self.source.max_pages:
                return [self.request(page.next_url)]
        except Exception as error:
            send(error=str(error))
        return []


def worker():
    spec, url, completed = json.load(sys.stdin)
    source = Source(**spec)
    policy = Policy(source)
    # Use the shared robots policy before scheduling each request, including retries.
    policy.retry(url, lambda: None)
    process = CrawlerProcess(
        settings={
            "USER_AGENT": AGENT,
            "DOWNLOAD_DELAY": policy.delay,
            "RANDOMIZE_DOWNLOAD_DELAY": False,
            "DOWNLOAD_TIMEOUT": source.timeout,
            "CONCURRENT_REQUESTS": 1,
            "LOG_LEVEL": "ERROR",
            "RETRY_ENABLED": False,
            "REDIRECT_ENABLED": False,
            "METAREFRESH_ENABLED": False,
            "COOKIES_ENABLED": False,
            "TELNETCONSOLE_ENABLED": False,
            "ROBOTSTXT_OBEY": False,
            "DOWNLOAD_VERIFY_CERTIFICATES": True,
            "TWISTED_REACTOR": "twisted.internet.asyncioreactor.AsyncioSelectorReactor",
        }
    )
    process.crawl(DirectorySpider, source=source, policy=policy, url=url, completed=completed)
    process.start()


class ScrapyScraper(BaseScraper):
    def pages(self, url, completed=0):
        with subprocess.Popen(
            [sys.executable, "-m", "scrapers.scrapy_scraper"],
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        ) as proc:
            try:
                json.dump([asdict(self.source), url, completed], proc.stdin)
                proc.stdin.close()
                done = False
                for line in proc.stdout:
                    message = json.loads(line)
                    if "warning" in message:
                        logging.warning("%s", message["warning"])
                    elif "error" in message:
                        raise RuntimeError(message["error"])
                    else:
                        page = Page(**message["page"])
                        completed += 1
                        done = not page.next_url or completed >= self.source.max_pages
                        yield page
                if proc.wait() or not done:
                    raise RuntimeError("Scrapy worker exited before the last page")
            finally:
                if proc.poll() is None:
                    proc.terminate()


if __name__ == "__main__":
    try:
        worker()
    except Exception as error:
        send(error=str(error))
        sys.exit(1)
