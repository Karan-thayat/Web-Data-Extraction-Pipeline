import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
AGENT = "WebDataPipeline/1.0"
PARSERS = {
    "books": ("beautifulsoup", "products"),
    "business": ("beautifulsoup", "businesses"),
    "catalogue": ("scrapy", "products"),
    "restaurants": ("scrapy", "businesses"),
    "quotes": ("playwright", "quotes"),
    "scroll": ("playwright", "quotes"),
    "countries": ("selenium", "countries"),
    "hockey": ("selenium", "hockey"),
    "films": ("selenium", "films"),
}


@dataclass(frozen=True)
class Source:
    name: str
    url: str
    scraper: str
    parser: str
    max_pages: int = 1
    request_delay: float = 2
    timeout: int = 25
    retries: int = 2
    rating_max: float = 5
    rating_min: float = 0
    region: str | None = None
    category: str | None = None
    enabled: bool = True

    @property
    def dataset(self):
        return PARSERS[self.parser][1]

    def __post_init__(self):
        if not re.fullmatch(r"[a-z][a-z0-9_-]*", self.name):
            raise ValueError(f"Invalid source name {self.name}")
        if self.parser not in PARSERS or PARSERS[self.parser][0] != self.scraper:
            raise ValueError(f"Unsupported parser or scraper for {self.name}")
        parts = urlsplit(self.url)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None:
            raise ValueError(f"Invalid public URL for {self.name}")
        if any(
            type(x) is not int or x < minimum
            for x, minimum in [(self.max_pages, 1), (self.timeout, 1), (self.retries, 0)]
        ):
            raise ValueError(f"Invalid limits for {self.name}")
        if not (
            0 <= self.request_delay < math.inf and 0 <= self.rating_min < self.rating_max < math.inf
        ):
            raise ValueError(f"Invalid delay or scale for {self.name}")


def load_sources(path=ROOT / "config/sources.json"):
    sources = [Source(**spec) for spec in json.loads(Path(path).read_text())["sources"]]
    if not sources or len({s.name for s in sources}) != len(sources):
        raise ValueError("Provide at least one source and use unique source names")
    return {s.name: s for s in sources}
