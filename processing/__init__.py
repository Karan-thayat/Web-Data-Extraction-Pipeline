from database.db_manager import encode

from .cleaner import clean_records
from .deduplicator import classify


def clean(db, job_id):
    records = clean_records(db.raw(job_id), db.sources(job_id))
    path = db.root / f"data/processed/{job_id}.jsonl"
    path.write_text("".join(encode(r) + "\n" for r in records), encoding="utf8")
    return records


def validate_job(db, job_id):
    results = list(classify(clean(db, job_id), db.sources(job_id)))
    db.save_results(job_id, results)
    path = db.root / f"data/rejected/{job_id}.jsonl"
    path.write_text(
        "".join(encode(r) + "\n" for r in results if r["status"] in ("invalid", "incomplete")),
        encoding="utf8",
    )
    return results
