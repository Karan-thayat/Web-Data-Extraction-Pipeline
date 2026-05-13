from copy import deepcopy

import pytest

from processing.cleaner import clean_records
from processing.normalizer import clean_text, price


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("₹1,299.00", (1299.0, "INR")),
        ("£0", (0, "GBP")),
        ("-£12", (-12, "GBP")),
        ("$ 1.90", (1.90, "USD")),
        ("USD 1,000.01", (1000.01, "USD")),
        ("12,3", ("12,3", None)),
        (None, (None, None)),
    ],
)
def test_price(raw, expected):
    assert price(raw) == expected


def test_cleaning_preserves_raw(books, product):
    product.update(
        category="  crime fiction ",
        availability="IN STOCK",
        rating="Three",
        product_url="HTTPS://EXAMPLE.ORG:443/path#item",
        price="£17.88",
        scraped_at="2026-03-04T14:30:00+05:30",
        description=" Not Available ",
    )
    before = deepcopy(product)
    row = clean_records([product], {"books": books})[0]
    assert product == before
    assert row["product_url"] == "https://example.org/path"
    assert row["scraped_at"] == "2026-03-04T09:00:00.000+00:00"
    assert row["description"] is None and row["rating"] == 3
    assert row["availability"] == "In Stock" and row["category"] == "Crime Fiction"
    assert row["price"] == 17.88 and row["currency"] == "GBP"


def test_business_contact_normalization(business):
    rows = clean_records(
        [
            {
                "source": "org",
                "email": " SALES@EXAMPLE.COM  ",
                "phone": "(212) 555-1234",
                "country": "US",
            },
            {"source": "org", "country": "India", "phone": None},
        ],
        {"org": business},
    )
    assert rows[0]["email"] == "sales@example.com"
    assert rows[0]["phone"] == "+12125551234"
    assert rows[1]["phone"] is None and rows[1]["email"] is None
    assert clean_text(" <b>Hyderabad,</b>   Telangana  ") == "Hyderabad, Telangana"
    assert clean_text("FranÃ§ais") == "Français"


def test_urls_preserve_query_parameters(books, product):
    url = "https://example.org/books?page=1&copy=1&notable=1"
    product.update(source_url=url, product_url=url + "#tab", image_url=" Not Available ")
    record = clean_records([product], {"books": books})[0]
    assert record["source_url"] == url
    assert record["product_url"] == url
    assert record["image_url"] is None
