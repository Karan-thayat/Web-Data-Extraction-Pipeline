from processing.deduplicator import classify


def test_duplicate_types(books, product):
    rows = [
        product,
        {**product, "source_url": books.url + "page2"},
        {**product, "price": 4},
        {**product, "product_url": books.url + "other"},
    ]
    results = list(classify(rows, {"books": books}))
    assert [r["status"] for r in results] == ["valid", "duplicate", "duplicate", "valid"]
    assert results[1]["reason"] == "exact match"
    assert results[2]["reason"] == "identity key match"
    assert results[2]["match_id"] == results[0]["record"]["product_id"]


def test_similarity_is_not_a_merge(business):
    base = {
        "source": "org",
        "address": "1 Example Lane",
        "source_url": business.url,
        "scraped_at": "2026-04-01T01:00:00Z",
    }
    rows = [
        {**base, "business_name": name}
        for name in (
            "ABC Technologies Pvt. Ltd.",
            "ABC Technologies Private Limited",
            "ABC Technologies Pvt Ltd",
        )
    ]
    rows.append({**rows[0], "phone": "+12125551234"})
    results = list(classify(rows, {"org": business}))
    assert [r["status"] for r in results] == ["valid", "review", "review", "duplicate"]
    assert results[1]["similarity"] == 100
    assert results[1]["match_id"] != results[1]["record"]["business_id"]
