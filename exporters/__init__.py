from collections import defaultdict

from processing.cleaner import COLUMNS

from .csv_exporter import write_csv
from .excel_exporter import write_excel
from .json_exporter import write_json


def raw_export(db, job_id):
    sources = db.sources(job_id)
    groups = defaultdict(list)
    for row in db.raw(job_id):
        groups[sources[row["source"]].dataset].append(row)
    for dataset in COLUMNS:
        # Clear stale views from earlier jobs without creating unrelated files in a fresh run.
        if (
            dataset not in {"products", "businesses", *[s.dataset for s in sources.values()]}
            and not (db.root / "output" / f"raw_{dataset}.json").exists()
        ):
            continue
        rows = groups[dataset]
        columns = list(dict.fromkeys(k for row in rows for k in row)) or COLUMNS[dataset][1:]
        base = db.root / "output" / f"raw_{dataset}"
        write_json(base.with_suffix(".json"), rows)
        write_csv(base.with_suffix(".csv"), columns, rows)


def verification_sample(results, checks):
    reviewed = {r["position"]: r for r in checks}
    groups = defaultdict(list)
    for row in results:
        if row["status"] == "valid":
            groups[row["record"]["source"]].append(row)
    for rows in groups.values():
        # Evenly spread up to five samples across each source, including first and last.
        positions = sorted({round(i * (len(rows) - 1) / 4) for i in range(5)})
        for index in positions:
            item = rows[index]
            check = reviewed.get(item["position"], {})
            yield {
                "job_id": item["job_id"],
                "position": item["position"],
                "source_url": item["record"]["source_url"],
                "record": item["record"],
                "outcome": check.get("outcome", "pending"),
                "note": check.get("note"),
            }


def export(db, job_id, summary, fmt="all", folder=None):
    folder = folder or db.root / "output"
    results = db.results(job_id)
    groups = defaultdict(list)
    for row in results:
        if row["status"] == "valid":
            groups[row["dataset"]].append(row["record"])
        else:
            kind = {"duplicate": "duplicate_records", "review": "manual_review"}.get(
                row["status"], "rejected_records"
            )
            groups[kind].append(row)
    tables = {}
    for dataset in COLUMNS:
        if (
            groups[dataset]
            or dataset in ("products", "businesses")
            or dataset in summary["missing_value_pct"]
            or (fmt == "all" and (folder / f"cleaned_{dataset}.json").exists())
        ):
            tables[f"cleaned_{dataset}"] = (COLUMNS[dataset], groups[dataset])
    for name in ("duplicate_records", "rejected_records", "manual_review"):
        tables[name] = (
            ["job_id", "position", "dataset", "status", "reason", "match_id", "similarity", "record"],
            groups[name],
        )
    tables["verification_sample"] = (
        ["job_id", "position", "source_url", "record", "outcome", "note"],
        list(verification_sample(results, summary["verifications"])),
    )
    for name, (columns, rows) in tables.items():
        if fmt in ("csv", "all"):
            write_csv(folder / f"{name}.csv", columns, rows)
        if fmt in ("json", "all"):
            write_json(folder / f"{name}.json", rows)
    if fmt in ("excel", "all"):
        sheets = {
            name.removeprefix("cleaned_").replace("_", " ").title(): data
            for name, data in tables.items()
        }
        sheets["Duplicates"] = sheets.pop("Duplicate Records")
        metrics = [
            {"metric": key, "value": value}
            for key, value in summary.items()
            if not isinstance(value, (list, dict))
        ]
        for group, fields in summary["missing_value_pct"].items():
            metrics.extend(
                {"metric": f"Missing % • {group}.{key}", "value": v} for key, v in fields.items()
            )
        sheets["Data Quality Summary"] = (["metric", "value"], metrics)
        sources = db.sources(job_id)
        info = [
            {"source": name, "scraper": sources[name].scraper, **details}
            for name, details in summary["by_source"].items()
        ]
        sheets["Source Information"] = (list(info[0]), info)
        sheets["Scraping Errors"] = (
            ["source", "url", "occurred_at", "reason"],
            summary["scraping_errors"],
        )
        write_excel(folder / "final_dataset.xlsx", sheets)
    write_json(folder / "scraping_report.json", summary)
