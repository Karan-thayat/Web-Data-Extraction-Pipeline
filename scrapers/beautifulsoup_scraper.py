from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .base_scraper import BaseScraper, Page, check_status


def attr(node, selector, key):
    tag = node.select_one(selector)
    return tag.get(key) if tag else None


def text(node, selector):
    tag = node.select_one(selector)
    return tag.get_text(" ") if tag else None


def absolute(url, link):
    return urljoin(url, link) if link else None


def book(card, url, category):
    rating = attr(card, ".star-rating", "class") or []
    return {
        "product_name": attr(card, "h3 a", "title") or text(card, "h3 a"),
        "price": text(card, ".price_color"),
        "category": category,
        "rating": next((v for v in rating if v != "star-rating"), None),
        "availability": text(card, ".availability"),
        "product_url": absolute(url, attr(card, "h3 a", "href")),
        "image_url": absolute(url, attr(card, "img", "src")),
    }


def business(card, url):
    # Read only explicitly marked organisation contact fields.
    fields = {
        "business_name": "name",
        "category": "category",
        "email": "email",
        "phone": "telephone",
        "address": "streetAddress",
        "city": "addressLocality",
        "country": "addressCountry",
    }
    row = {}
    for key, prop in fields.items():
        selector = f'[itemprop="{prop}"]'
        value = attr(card, selector, "content") or text(card, selector)
        if key in ("email", "phone"):
            link = attr(card, selector, "href") or ""
            if link.startswith(("mailto:", "tel:")):
                value = link.split(":", 1)[1].split("?")[0]
        row[key] = value
    row["website"] = absolute(url, attr(card, '[itemprop="url"]', "href"))
    return row


def parse_html(html, url, source):
    soup = BeautifulSoup(html, "html.parser")
    if source.parser == "books":
        rows = [book(card, url, source.category) for card in soup.select("article.product_pod")]
    else:
        rows = [
            business(card, url)
            for card in soup.select(
                '.business, [itemtype$="/LocalBusiness"], [itemtype$="/Organization"]'
            )
        ]
    link = attr(soup, 'li.next a, a[rel="next"]', "href")
    return Page(url, rows, absolute(url, link))


class BeautifulSoupScraper(BaseScraper):
    def fetch(self, url, index):
        response = self.policy.session.get(url, timeout=self.source.timeout, allow_redirects=False)
        check_status(response.status_code, url, response.headers)
        return parse_html(response.content, response.url, self.source)
