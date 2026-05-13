from dataclasses import replace

import pytest

from processing.validator import valid_phone, validate


@pytest.mark.parametrize(
    ("key", "value", "expected"),
    [
        ("price", -1, "invalid"),
        ("price", "NaN", "invalid"),
        ("price", None, "incomplete"),
        ("price", 0, "valid"),
        ("product_name", "", "incomplete"),
        ("rating", 6, "invalid"),
        ("rating", 0, "invalid"),
        ("source_url", None, "incomplete"),
        ("image_url", "http://bad host", "invalid"),
        ("source_url", "ftp://example.org", "invalid"),
        ("product_url", "http://[bad", "invalid"),
        ("scraped_at", "2025-01-02", "invalid"),
        ("scraped_at", "yesterday", "invalid"),
        ("currency", "XYZ", "invalid"),
    ],
)
def test_product_rules(books, product, key, value, expected):
    product[key] = value
    assert validate(product, books)[0] == expected


def test_configured_scale(books, product):
    product["rating"] = 8
    assert validate(product, replace(books, rating_max=10))[0] == "valid"


def test_contact_rules(business):
    record = {"business_name": "Test", "source_url": business.url, "scraped_at": "2026-01-01T01:00:00Z"}
    assert validate(record, business)[0] == "valid"
    record.update(email="bad@", phone="321")
    assert validate(record, business) == ("invalid", "invalid email | invalid phone")
    assert valid_phone("+442079460018", "GB")
    assert not valid_phone("+442079460018", "US")
