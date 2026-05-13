"""Command line entry point and shared job orchestration."""

import argparse
import json
import logging
import sys
from dataclasses import replace
from pathlib import Path

from filelock import FileLock, Timeout

from config.settings import ROOT, load_sources
from database.db_manager import Database
from exporters import export, raw_export
from exporters.json_exporter import write_json
from processing import clean, validate_job
from processing.cleaner import COLUMNS
from reports.report_generator import progress_snapshot, report
from scrapers import collect


def choose(config, names, pages):
    sources = load_sources(config)
    if not names:
        names = [k for k, s in sources.items() if s.enabled]
    if not names or not set(names) <= sources.keys():
        raise ValueError(f"Choose from {', '.join(sources)}")
    return [
        replace(sources[name], max_pages=pages) if pages is not None else sources[name]
        for name in dict.fromkeys(names)
    ]


def run(db, command, job_id=None, sources=None, fmt="all", progress=None):
    if command in ("scrape", "pipeline"):
        if job_id is None:
            job_id = db.create_job(sources)
        elif db.job(job_id)["status"] == "completed":
            raise ValueError("Job not found or already complete")
        logging.info("Job %s started", job_id)

        def update(current_job, source, count, size):
            write_json(db.root / "output/progress.json", progress_snapshot(db, current_job))
            if progress:
                progress(current_job, source, count, size)

        try:
            collect(db, job_id, update)
        finally:
            write_json(db.root / "output/progress.json", progress_snapshot(db, job_id))
            raw_export(db, job_id)
            write_json(db.root / "output/scraping_report.json", report(db, job_id))
    else:
        job_id = db.job(job_id)["id"]
    if command == "clean":
        return {"job_id": job_id, "cleaned": len(clean(db, job_id))}
    if command in ("validate", "pipeline"):
        validate_job(db, job_id)
    summary = report(db, job_id)
    if command in ("export", "pipeline"):
        if command == "export" and fmt == "all":
            raw_export(db, job_id)
        export(db, job_id, summary, fmt)
    else:
        write_json(db.root / "output/scraping_report.json", summary)
    return summary


def parser():
    app = argparse.ArgumentParser(description=__doc__)
    app.add_argument("--config", type=Path, default=ROOT / "config/sources.json")
    app.add_argument("--root", type=Path, default=ROOT, help="Storage directory")
    commands = app.add_subparsers(dest="command", required=True)
    for name in ("scrape", "pipeline"):
        cmd = commands.add_parser(name)
        group = cmd.add_mutually_exclusive_group(required=True)
        group.add_argument("--source", action="append", help="Repeat for multiple sources")
        group.add_argument("--all", action="store_true")
        group.add_argument("--resume", type=int, metavar="JOB")
        cmd.add_argument("--max-pages", type=int)
    for name in ("clean", "validate", "export", "report", "verify"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--job", type=int, required=name == "verify")
        if name == "export":
            cmd.add_argument("--format", choices=["all", "csv", "json", "excel"], default="all")
        if name == "verify":
            cmd.add_argument("--position", type=int, required=True)
            cmd.add_argument("--outcome", required=True, choices=["match", "mismatch", "uncertain"])
            cmd.add_argument("--note", default="")
    commands.add_parser("history")
    cmd = commands.add_parser("search")
    cmd.add_argument("dataset", choices=COLUMNS)
    cmd.add_argument("--term", default="")
    cmd.add_argument("--source")
    return app


def main(argv=None):
    args = parser().parse_args(argv)
    db = Database(args.root)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.FileHandler(db.root / "logs/pipeline.log"), logging.StreamHandler()],
    )
    try:
        if args.command == "history":
            result = db.query(
                "SELECT id,started_at,finished_at,status,validated_at FROM scraping_jobs ORDER BY id DESC"
            )
        elif args.command == "search":
            result = db.search(args.dataset, args.term, args.source)
        else:
            with FileLock(db.root / "data/run.lock", timeout=0):
                job_id = getattr(args, "job", None)
                sources = None
                if args.command in ("pipeline", "scrape"):
                    job_id = args.resume
                    if job_id is None:
                        sources = choose(args.config, args.source, args.max_pages)
                    elif args.max_pages is not None:
                        raise ValueError("Resuming uses the original page limits")
                if args.command == "verify":
                    db.verify(job_id, args.position, args.outcome, args.note)
                result = run(db, args.command, job_id, sources, getattr(args, "format", "all"))
        print(json.dumps(result, indent=2, ensure_ascii=False))
        if args.command in ("scrape", "pipeline") and result["status"] == "partial":
            return 2
        return 0
    except (ValueError, TypeError, KeyError, OSError, Timeout) as error:
        logging.error("%s", error)
        return 1
    except KeyboardInterrupt:
        logging.warning("Stopped. Use history to find the job ID and --resume to continue.")
        return 130
    finally:
        db.conn.close()


if __name__ == "__main__":
    sys.exit(main())
