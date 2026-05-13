from collections import Counter, defaultdict
from datetime import datetime
from urllib.parse import urlsplit

from database.db_manager import encode
from processing.cleaner import COLUMNS
from scrapers.base_scraper import now

STATUSES = ("valid", "duplicate", "invalid", "incomplete", "review")


def percent(value, total):
    return round(value * 100 / total, 2) if total else 0.0


def progress_snapshot(db, job_id):
    checkpoints = db.checkpoints(job_id)
    return {
        "job_id": job_id,
        "status": db.job(job_id)["status"],
        "updated_at": now(),
        "pages_processed": sum(cp["pages"] for cp in checkpoints),
        "total_records_extracted": sum(cp["records"] for cp in checkpoints),
        "by_source": {
            cp["source"]: {k: cp[k] for k in ("pages", "records", "next_url")} for cp in checkpoints
        },
    }


def report(db, job_id):
    job = db.job(job_id)
    sources = db.sources(job_id)
    checks = db.checkpoints(job_id)
    counts = {
        cp["source"]: {
            "url": sources[cp["source"]].url,
            "pages": cp["pages"],
            "records": cp["records"],
            "next_url": cp["next_url"],
            **dict.fromkeys(STATUSES, 0),
        }
        for cp in checks
    }
    errors = db.query(
        "SELECT source, url, occurred_at, reason FROM scraping_errors WHERE job_id=?", (job_id,)
    )
    validated = bool(job["validated_at"])
    results = db.results(job_id) if validated else []
    by_dataset = defaultdict(list)
    for result in results:
        row = result["record"]
        counts[row["source"]][result["status"]] += 1
        by_dataset[result["dataset"]].append(row)
    missing = {
        dataset: {
            key: percent(sum(r.get(key) in (None, [], "") for r in rows), len(rows))
            for key in COLUMNS[dataset][1:]
        }
        for dataset, rows in by_dataset.items()
    }
    complete = Counter(r["status"] for r in results)
    extracted = sum(cp["records"] for cp in checks)
    by_website = defaultdict(Counter)
    for name, counts_for_source in counts.items():
        host = urlsplit(sources[name].url).hostname
        by_website[host].update({k: counts_for_source[k] for k in ("pages", "records", *STATUSES)})
    end = job["finished_at"] or now()
    duration = (datetime.fromisoformat(end) - datetime.fromisoformat(job["started_at"])).total_seconds()
    summary = {
        "job_id": job_id,
        "status": job["status"],
        "started_at": job["started_at"],
        "finished_at": job["finished_at"],
        "validated_at": job["validated_at"],
        "execution_seconds": round(duration, 3),
        "websites_processed": len(by_website),
        "sources_processed": len(counts),
        "pages_processed": sum(cp["pages"] for cp in checks),
        "total_records_extracted": extracted,
        "failed_requests": len(errors),
        "duplicate_records_removed": complete["duplicate"] if validated else None,
        "invalid_records": complete["invalid"] if validated else None,
        "incomplete_records": complete["incomplete"] if validated else None,
        "manual_review": complete["review"] if validated else None,
        "final_valid_records": complete["valid"] if validated else None,
        "valid_record_yield_pct": percent(complete["valid"], extracted) if validated else None,
        "by_source": counts,
        "by_website": dict(by_website),
        "missing_value_pct": missing,
        "failure_reasons": dict(Counter(r["reason"] for r in results if r["reason"])),
        "scraping_errors": errors,
        "verifications": db.query(
            "SELECT * FROM verifications WHERE job_id=? ORDER BY position", (job_id,)
        ),
    }
    with db.conn:
        db.conn.execute("UPDATE scraping_jobs SET report=? WHERE id=?", (encode(summary), job_id))
    return summary
