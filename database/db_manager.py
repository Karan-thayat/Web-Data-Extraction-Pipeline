import json
import sqlite3
from dataclasses import asdict
from pathlib import Path

from config.settings import ROOT, Source
from scrapers.base_scraper import now


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


class Database:
    def __init__(self, root=ROOT):
        self.root = Path(root)
        for path in ("data/raw", "data/processed", "data/rejected", "output", "logs"):
            (self.root / path).mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.root / "data/pipeline.sqlite3", timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(Path(__file__).with_name("schema.sql").read_text())

    def query(self, sql, params=()):
        return [dict(row) for row in self.conn.execute(sql, params)]

    def job(self, job_id=None):
        rows = self.query(
            "SELECT * FROM scraping_jobs WHERE id=COALESCE(?,(SELECT MAX(id) FROM scraping_jobs))",
            (job_id,),
        )
        if not rows:
            raise ValueError("No matching job. Start with scrape or pipeline.")
        return rows[0]

    def create_job(self, sources):
        with self.conn:
            job_id = self.conn.execute(
                "INSERT INTO scraping_jobs(started_at,status) VALUES(?, 'running')", (now(),)
            ).lastrowid
            for source in sources:
                self.conn.execute(
                    """
                    INSERT INTO sources VALUES(?,?,?,?) ON CONFLICT(name) DO UPDATE SET
                    url=excluded.url, scraper=excluded.scraper, dataset=excluded.dataset
                """,
                    (source.name, source.url, source.scraper, source.dataset),
                )
                self.conn.execute(
                    "INSERT INTO checkpoints(job_id,source,config,next_url) VALUES(?,?,?,?)",
                    (job_id, source.name, encode(asdict(source)), source.url),
                )
        return job_id

    def checkpoints(self, job_id):
        return self.query("SELECT * FROM checkpoints WHERE job_id=? ORDER BY rowid", (job_id,))

    def sources(self, job_id):
        return {cp["source"]: Source(**json.loads(cp["config"])) for cp in self.checkpoints(job_id)}

    def save_page(self, job_id, source, cursor, page, number):
        if not page.rows and source.parser != "restaurants":
            raise ValueError("No records found. Check the page layout or access policy.")
        next_url = page.next_url if number < source.max_pages else None
        with self.conn:
            self.conn.execute(
                "INSERT INTO raw_pages VALUES(?,?,?,?,?,?,?)",
                (job_id, source.name, number, cursor, page.url, now(), encode(page.rows)),
            )
            if next_url and self.query(
                "SELECT 1 FROM raw_pages WHERE job_id=? AND source=? AND cursor=?",
                (job_id, source.name, next_url),
            ):
                raise ValueError(f"Pagination cycle pointing to {next_url}")
            self.conn.execute(
                """
                UPDATE checkpoints SET next_url=?, pages=?, records=records+?
                WHERE job_id=? AND source=?
            """,
                (next_url, number, len(page.rows), job_id, source.name),
            )

    def raw(self, job_id):
        for page in self.conn.execute(
            "SELECT * FROM raw_pages WHERE job_id=? ORDER BY rowid", (job_id,)
        ):
            for row in json.loads(page["rows_json"]):
                yield {
                    **row,
                    "source": page["source"],
                    "source_url": page["source_url"],
                    "scraped_at": page["scraped_at"],
                }

    def error(self, job_id, source, url, reason):
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO scraping_errors(job_id,source,url,occurred_at,reason) VALUES(?,?,?,?,?)
            """,
                (job_id, source.name, url, now(), reason),
            )

    def finish(self, job_id, status):
        with self.conn:
            self.conn.execute(
                "UPDATE scraping_jobs SET finished_at=?,status=? WHERE id=?", (now(), status, job_id)
            )
        path = self.root / f"data/raw/{job_id}.jsonl"
        with path.with_suffix(".tmp").open("w", encoding="utf8") as file:
            for record in self.raw(job_id):
                file.write(encode(record) + "\n")
        path.with_suffix(".tmp").replace(path)

    def save_results(self, job_id, results):
        from processing.cleaner import COLUMNS

        # Use the job snapshot for reports. Older jobs must not overwrite newer observations.
        with self.conn:
            self.conn.execute("DELETE FROM rejected_records WHERE job_id=?", (job_id,))
            for result in results:
                row = result["record"]
                status, dataset = result["status"], result["dataset"]
                pos, reason = result["position"], result["reason"]
                self.conn.execute(
                    """INSERT INTO results VALUES(?,?,?,?,?,?,?,?)
                                  ON CONFLICT(job_id, position) DO UPDATE SET
                                  dataset=excluded.dataset, status=excluded.status,
                                  reason=excluded.reason, match_id=excluded.match_id,
                                  similarity=excluded.similarity, record=excluded.record""",
                    (
                        job_id,
                        pos,
                        dataset,
                        status,
                        reason,
                        result["match_id"],
                        result["similarity"],
                        encode(row),
                    ),
                )
                if status in ("invalid", "incomplete"):
                    self.conn.execute(
                        "INSERT INTO rejected_records VALUES(?,?,?,?,?)",
                        (job_id, pos, status, reason, encode(row)),
                    )
                if status != "valid":
                    continue
                columns = COLUMNS[dataset]
                marks = ",".join("?" for _ in columns)
                updates = ",".join(f"{k}=excluded.{k}" for k in columns[1:])
                values = [encode(row[k]) if isinstance(row[k], list) else row[k] for k in columns]
                self.conn.execute(
                    f"""
                    INSERT INTO {dataset}({",".join(columns)}) VALUES({marks})
                    ON CONFLICT({columns[0]}) DO UPDATE SET {updates}
                    WHERE excluded.scraped_at >= {dataset}.scraped_at
                """,
                    values,
                )
            self.conn.execute("UPDATE scraping_jobs SET validated_at=? WHERE id=?", (now(), job_id))

    def results(self, job_id):
        if not self.job(job_id)["validated_at"]:
            raise ValueError(f"Run validate --job {job_id} first")
        rows = self.query("SELECT * FROM results WHERE job_id=? ORDER BY position", (job_id,))
        for row in rows:
            row["record"] = json.loads(row["record"])
        return rows

    def search(self, dataset, term="", source=None, limit=50):
        from processing.cleaner import COLUMNS

        field = COLUMNS[dataset][1]
        return self.query(
            f"""SELECT * FROM {dataset} WHERE {field} LIKE ?
                          AND (? IS NULL OR source=?) ORDER BY {field} LIMIT ?""",
            (f"%{term}%", source, source, limit),
        )

    def verify(self, job_id, position, outcome, note):
        if outcome not in {"match", "mismatch", "uncertain"}:
            raise ValueError("Expected match, mismatch or uncertain")
        with self.conn:
            if not self.query("SELECT 1 FROM results WHERE job_id=? AND position=?", (job_id, position)):
                raise ValueError("Unknown job or record position")
            self.conn.execute(
                "INSERT OR REPLACE INTO verifications VALUES(?,?,?,?,?)",
                (job_id, position, outcome, note, now()),
            )
