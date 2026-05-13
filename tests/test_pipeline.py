import csv
import json
from dataclasses import asdict, replace

import pytest
from openpyxl import load_workbook

from config.settings import Source
from main import main, run
from scrapers.base_scraper import Page


def test_pipeline_and_resume(server, db, books):
    url, routes, calls = server
    source = replace(books, url=url + "/first", request_delay=0, retries=0, max_pages=2)
    item = """<article class="product_pod"><h3><a href="/a" title=" First "></a></h3>
        <p class="price_color">£2.50</p><p class="star-rating Five"></p></article>"""
    routes["/first"] = 200, item + '<li class="next"><a href="/second"></a></li>'
    routes["/second"] = 503, ""
    result = run(db, "pipeline", sources=[source])
    assert result["status"] == "partial"
    assert result["failed_requests"] == 1
    assert result["scraping_errors"][0]["url"] == url + "/second"
    assert result["final_valid_records"] == 1
    raw_before = list(db.raw(1))
    routes["/second"] = (
        200,
        item + item.replace("/a", "/b").replace("2.50", "-1") + item.replace(" First ", ""),
    )
    result = run(db, "pipeline", job_id=1)
    assert calls.count("/first") == 1
    assert result["status"] == "completed" and result["total_records_extracted"] == 4
    assert result["final_valid_records"] == 1 and result["duplicate_records_removed"] == 1
    assert result["invalid_records"] == result["incomplete_records"] == 1
    assert result["valid_record_yield_pct"] == 25
    assert result["missing_value_pct"]["products"]["description"] == 100
    assert len(db.query("SELECT * FROM rejected_records")) == 2
    assert list(db.raw(1))[:1] == raw_before
    assert raw_before[0]["product_name"] == " First "
    assert db.search("products", "First", "books")[0]["product_name"] == "First"
    out = db.root / "output"
    assert json.loads((out / "scraping_report.json").read_text()) == result
    assert len(json.loads((out / "raw_products.json").read_text())) == 4
    with (out / "cleaned_products.csv").open(encoding="utf-8-sig") as f:
        clean = list(csv.DictReader(f))
    assert len(clean) == 1 and clean[0]["currency"] == "GBP"
    workbook = load_workbook(out / "final_dataset.xlsx")
    assert {
        "Products",
        "Businesses",
        "Duplicates",
        "Rejected Records",
        "Source Information",
        "Data Quality Summary",
    } <= set(workbook.sheetnames)
    sheet = workbook["Products"]
    assert sheet.freeze_panes == "A2" and sheet.auto_filter.ref == "A1:M2"
    assert sheet["D2"].value == 2.5 and sheet["D2"].number_format == "#,##0.00"
    assert len(db.query("SELECT * FROM scraping_jobs")) == 1
    with pytest.raises(ValueError, match="already complete"):
        run(db, "pipeline", job_id=1)


def test_interruption_recovery_and_history(db, books, monkeypatch):
    import scrapers
    from scrapers.base_scraper import BaseScraper

    visited = []

    class Interrupted(BaseScraper):
        def pages(self, url, completed=0):
            visited.append((url, completed))
            if completed == 0:
                yield Page(
                    url, [{"product_name": "First", "price": "£1", "product_url": url + "1"}], url + "2"
                )
                raise KeyboardInterrupt
            yield Page(url, [{"product_name": "Second", "price": "£2", "product_url": url}], None)

    monkeypatch.setattr(scrapers, "engine", Interrupted)
    with pytest.raises(KeyboardInterrupt):
        run(db, "pipeline", sources=[books])
    assert db.job()["status"] == "interrupted"
    assert len(list(db.raw(1))) == 1
    result = run(db, "pipeline", job_id=1)
    assert result["final_valid_records"] == 2 and visited == [(books.url, 0), (books.url + "2", 1)]
    assert len(db.search("products")) == 2
    db.verify(1, 1, "match", "Name and price checked")
    run(db, "validate", job_id=1)
    assert len(db.query("SELECT * FROM verifications")) == 1
    with pytest.raises(ValueError):
        db.verify(1, 99, "match", "")


def test_large_snapshot_and_updates(db, books):
    job_id = db.create_job([books])
    rows = [
        {"product_name": f"Title {i}", "price": "₹1,299.00", "product_url": books.url + str(i)}
        for i in range(1000)
    ]
    db.save_page(job_id, books, books.url, Page(books.url, rows, None), 1)
    db.finish(job_id, "completed")
    assert run(db, "validate", job_id)["final_valid_records"] == 1000
    new_id = db.create_job([books])
    rows[0]["price"] = "₹99"
    db.save_page(new_id, books, books.url, Page(books.url, rows[:1], None), 1)
    db.finish(new_id, "completed")
    run(db, "validate", new_id)
    run(db, "validate", job_id)
    assert db.query("SELECT source,COUNT(*) AS n FROM products GROUP BY source") == [
        {"source": "books", "n": 1000}
    ]
    assert db.search("products", "Title 0")[0]["price"] == 99
    assert db.results(job_id)[0]["record"]["price"] == 1299


def test_cli_stages_and_spreadsheet_safety(server, db):
    url, routes, _ = server
    routes["/orgs"] = (
        200,
        """<div class=business><b itemprop=name>=1+2</b>
        <span itemprop=email>HELLO@example.com</span></div>""",
    )
    source = Source("orgs", url + "/orgs", "beautifulsoup", "business", request_delay=0)
    config = db.root / "config.json"
    config.write_text(json.dumps({"sources": [asdict(source)]}))
    flags = ["--root", str(db.root), "--config", str(config)]
    for args in (
        ["scrape", "--all"],
        ["clean"],
        ["validate"],
        ["export", "--format", "excel"],
        ["export", "--format", "csv"],
        ["export", "--format", "json"],
        ["report"],
        ["history"],
        ["search", "businesses", "--term", "1+2"],
        ["verify", "--job", "1", "--position", "1", "--outcome", "match"],
    ):
        assert main(flags + args) == 0
    out = db.root / "output"
    assert "'=1+2" in (out / "cleaned_businesses.csv").read_text()
    assert json.loads((out / "cleaned_businesses.json").read_text())[0]["business_name"] == "=1+2"
    assert load_workbook(out / "final_dataset.xlsx")["Businesses"]["B2"].data_type == "s"
    assert main(flags + ["pipeline", "--source", "invalid"]) == 1


def test_pagination_cycle_rolls_back(db, books):
    job_id = db.create_job([books])
    with pytest.raises(ValueError, match="cycle"):
        db.save_page(job_id, books, books.url, Page(books.url, [{}], books.url), 1)
    assert not list(db.raw(job_id))
    assert db.checkpoints(job_id)[0]["pages"] == 0


def test_directory_quality_queues(server, db, business):
    from pathlib import Path

    url, routes, _ = server
    routes["/"] = 200, Path(__file__).with_name("fixtures").joinpath("directory.html").read_text()
    summary = run(db, "pipeline", sources=[replace(business, url=url + "/", request_delay=0)])
    assert [r["status"] for r in db.results(1)] == [
        "valid",
        "review",
        "duplicate",
        "invalid",
        "incomplete",
    ]
    assert summary["valid_record_yield_pct"] == 20
    assert summary["by_website"]["127.0.0.1"]["records"] == 5
    assert len(db.search("businesses")) == 1
    assert db.search("businesses")[0]["email"] == "sales@example.org"
    files = db.root / "output"
    assert json.loads((files / "progress.json").read_text())["total_records_extracted"] == 5
    assert len(json.loads((files / "manual_review.json").read_text())) == 1
    assert len(json.loads((files / "rejected_records.json").read_text())) == 2


def test_reject_policy_errors_and_continue(server, db, books):
    url, routes, calls = server
    routes["/robots.txt"] = 200, "User-agent: *\nDisallow: /private"
    routes["/public"] = (
        200,
        '<article class="product_pod"><h3><a href="/item">Book</a></h3><p class="price_color">£2</p></article>',
    )
    sources = [
        replace(books, name=name, url=url + "/" + name, request_delay=0)
        for name in ("private", "public")
    ]
    result = run(db, "pipeline", sources=sources)
    assert "/private" not in calls
    assert result["failed_requests"] == 1 and result["final_valid_records"] == 1
    assert result["status"] == "partial"


def test_verification_invalidated_only_for_changed_records(db, books):
    job = db.create_job([books])
    db.save_page(
        job,
        books,
        books.url,
        Page(books.url, [{"product_name": "Demo", "price": "£8", "product_url": books.url + "x"}], None),
        1,
    )
    db.finish(job, "completed")
    run(db, "validate", job)
    db.verify(job, 1, "match", "Checked")
    rows = db.results(job)
    rows[0]["record"]["price"] = 18
    db.save_results(job, rows)
    assert not db.query("SELECT * FROM verifications")
