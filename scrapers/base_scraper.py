"""One yielded Page is one transactional checkpoint, including for AJAX batches."""

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlsplit

import requests
from protego import Protego

from config.settings import AGENT

log = logging.getLogger(__name__)
TRANSIENT = {408, 425, 429, 500, 502, 503, 504}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


@dataclass
class Page:
    url: str
    rows: list[dict]
    next_url: str | None


def retry_after(value):
    if not value:
        return 0
    try:
        return max(0, int(value))
    except ValueError:
        try:
            return max(0, (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return 0


class PermanentError(RuntimeError):
    pass


def check_status(code, url, headers):
    if code in TRANSIENT:
        error = RuntimeError(f"HTTP {code} for {url}")
        error.delay = retry_after(headers.get("Retry-After") or headers.get("retry-after"))
        raise error
    if not 200 <= code < 300:
        raise PermanentError(f"HTTP {code} for {url}")


def same_origin(start, url):
    parts = urlsplit(url)
    origin = urlsplit(start)
    return (parts.scheme, parts.netloc) == (origin.scheme, origin.netloc)


class Policy:
    """Only follow pagination on the configured origin. Fail closed on unknown policy."""

    def __init__(self, source):
        self.source = source
        self.session = requests.Session()
        self.session.headers["User-Agent"] = AGENT
        self.delay = source.request_delay
        self.last = 0
        self.rules = None

    def wait(self):
        time.sleep(max(0, self.last + self.delay - time.monotonic()))
        self.last = time.monotonic()

    def check(self, url):
        if not same_origin(self.source.url, url):
            raise PermanentError(f"Off-origin navigation blocked: {url}")
        if self.rules is None:
            robots = urljoin(url, "/robots.txt")
            self.wait()
            response = self.session.get(robots, timeout=self.source.timeout, allow_redirects=False)
            if response.status_code in (404, 410):
                content = ""
            else:
                check_status(response.status_code, robots, response.headers)
                content = response.text
                if "<html" in content.lower():
                    raise PermanentError(f"Unexpected HTML at {robots}")
            self.rules = Protego.parse(content)
            self.delay = max(self.delay, self.rules.crawl_delay(AGENT) or 0)
        if not self.rules.can_fetch(url, AGENT):
            raise PermanentError(f"robots.txt disallows {url}")

    def retry(self, url, fetch):
        for attempt in range(self.source.retries + 1):
            try:
                self.check(url)
                self.wait()
                return fetch()
            except (PermanentError, requests.exceptions.SSLError):
                raise
            except Exception as error:
                if attempt == self.source.retries:
                    raise
                delay = max(2**attempt, getattr(error, "delay", 0))
                log.warning("Retry %s in %.1fs after %s", url, delay, error)
                time.sleep(delay)


class BaseScraper:
    def __init__(self, source):
        self.source = source
        self.policy = Policy(source)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.policy.session.close()

    def fetch(self, url, index):
        raise NotImplementedError

    def pages(self, url, completed=0):
        for index in range(completed, self.source.max_pages):
            page = self.policy.retry(url, lambda url=url, index=index: self.fetch(url, index))
            yield page
            if not page.next_url:
                break
            url = page.next_url
