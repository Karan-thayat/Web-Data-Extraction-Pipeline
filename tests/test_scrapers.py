from dataclasses import replace

import pytest

from config.settings import Source, load_sources
from scrapers import engine
from scrapers.base_scraper import PermanentError, Policy, check_status
from scrapers.beautifulsoup_scraper import parse_html
from scrapers.selenium_scraper import parse_dom

BOOK = """<article class=product_pod><h3><a title="A long name" href="item">A…</a></h3>
<img src="../cover.png"><p class=price_color>£25.00</p><p class="star-rating Two"></p></article>"""


def test_extract_book(books):
    page = parse_html(BOOK + '<li class=next><a href="2"></a></li>', books.url + "list/1", books)
    assert page.rows[0]["product_name"] == "A long name"
    assert page.rows[0]["product_url"] == books.url + "list/item"
    assert page.rows[0]["image_url"] == books.url + "cover.png"
    assert page.rows[0]["rating"] == "Two"
    assert page.next_url == books.url + "list/2"


def test_organisation_table(business):
    page = parse_html(
        """<table><tr class="business"><td itemprop="name">Example</td><td>
        <a itemprop="url" href="/business"></a><a itemprop="email" href="mailto:info@example.com?subject=Hi">Mail</a>
        <a itemprop="telephone" href="tel:+12125551234">Call</a>
        </td></tr></table>""",
        business.url,
        business,
    )
    assert page.rows[0]["email"] == "info@example.com"
    assert page.rows[0]["phone"] == "+12125551234"
    assert page.rows[0]["website"] == "https://example.org/business"
    assert page.rows[0]["address"] is None


def test_policy_blocks_and_stops(server, books):
    url, routes, calls = server
    routes["/robots.txt"] = 200, "User-agent: *\nDisallow: /blocked\nCrawl-delay: 2"
    policy = Policy(replace(books, url=url, request_delay=0))
    with pytest.raises(PermanentError):
        policy.check(url + "/blocked")
    with pytest.raises(PermanentError):
        policy.check("https://example.org/")
    assert calls == ["/robots.txt"]
    assert policy.delay == 2


def test_retry_respects_server(books, monkeypatch):
    policy = Policy(books)
    monkeypatch.setattr(policy, "check", lambda url: None)
    monkeypatch.setattr(policy, "wait", lambda: None)
    waits = []
    monkeypatch.setattr("scrapers.base_scraper.time.sleep", waits.append)
    statuses = iter([503, 429, 200])
    policy.retry(books.url, lambda: check_status(next(statuses), books.url, {"Retry-After": "4"}))
    assert waits == [4, 4]
    with pytest.raises(PermanentError):
        policy.retry(books.url, lambda: check_status(403, books.url, {}))
    assert waits == [4, 4]


def test_scrapy_runs_twice_and_respects_limits(server):
    url, routes, calls = server
    card = """<div class="thumbnail"><a class="title" title="Laptop" href="/item"></a>
    <p data-rating="4"></p><span itemprop="price">$1.25</span><p class="description">Notebook</p></div>"""
    routes["/a"] = 200, card + '<a rel="next" href="/b"></a>'
    routes["/b"] = 200, card + '<a rel="next" href="/c"></a>'
    source = replace(load_sources()["laptops"], url=url + "/a", max_pages=2, request_delay=0)
    for _ in range(2):
        with engine(source) as scraper:
            pages = list(scraper.pages(source.url))
        assert len(pages) == 2
        assert pages[0].rows[0]["product_url"] == url + "/item"
        assert pages[-1].rows[0]["description"] == "Notebook"
    assert "/c" not in calls


def test_hockey_numbered_links():
    html = """<table><tr class="team"><td class=name>A</td><td class=year>2000</td></tr></table>
    <ul class=pagination><a href="page1">Next</a><a href="page2">2</a></ul>"""
    page = parse_dom(html, "https://example.org/", "hockey", 0)
    assert page.rows[0]["team"] == "A"
    assert page.next_url == "https://example.org/page2"


@pytest.mark.browser
def test_quotes_rendered(server):
    url, routes, _ = server
    routes["/quotes"] = (
        200,
        """<body><script>setTimeout(() => document.body.innerHTML =
    '<div class=quote><span class=text>Hello</span><b class=author>Tester</b><a class=tag>one</a></div>', 70)
    </script></body>""",
    )
    source = Source("quotes", url + "/quotes", "playwright", "quotes", request_delay=0)
    with engine(source) as scraper:
        page = next(scraper.pages(source.url))
    assert page.rows == [{"quote": "Hello", "author": "Tester", "tags": ["one"]}]


@pytest.mark.browser
def test_selenium_click(server):
    url, routes, _ = server
    routes["/films"] = (
        200,
        """<a class="year-link" id="2025" href="#2025"
    onclick="setTimeout(() => document.querySelector('tbody').innerHTML =
    '<tr class=film><td class=film-title>Example</td><td class=film-awards>2</td></tr>',50)">2025</a>
    <table><tbody></tbody></table>""",
    )
    source = Source("films", url + "/films", "selenium", "films", request_delay=0)
    with engine(source) as scraper:
        page = next(scraper.pages(source.url))
    assert page.rows[0]["title"] == "Example"
    assert page.url.endswith("#2025")


def test_restaurant_api_pagination():
    from scrapy.http import TextResponse

    from scrapers.scrapy_scraper import restaurants

    response = TextResponse(
        url="https://example.org/list?%24limit=1&%24offset=5",
        body=b'[{"camis":"42","dba":"Shop","building":"15","street":"Street","boro":"Brooklyn"}]',
        encoding="utf8",
    )
    page = restaurants(response)
    assert page.rows[0]["address"] == "15 Street, Brooklyn"
    assert page.rows[0]["phone"] is None
    assert page.next_url.endswith("%24offset=6")
