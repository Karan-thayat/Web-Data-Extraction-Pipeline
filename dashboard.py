"""Local Streamlit operator console. Run with streamlit run dashboard.py."""

import json
from dataclasses import replace
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
import streamlit as st
from filelock import FileLock, Timeout

from config.settings import ROOT, load_sources
from database.db_manager import Database
from exporters import export, verification_sample
from exporters.csv_exporter import cell
from main import run
from reports.report_generator import report

st.set_page_config(page_title="Extraction monitor", page_icon=":material/database:", layout="wide")
st.html("""
<style>
[data-testid="stHeader"] {background:transparent}
.block-container {padding: 2.5rem 3rem 3rem; max-width:1500px}
[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] {padding-top:2.8rem}
[data-testid="stSidebar"] {border-right:1px solid #dce6e7}
h1 {font-size:2.15rem!important; letter-spacing:-.075rem}
h2 {font-size:1.28rem!important; letter-spacing:-.03rem}
h3 {font-size:1.04rem!important}
.kicker {color:#08796d; font-size:11px; font-weight:750; letter-spacing:2px}
.numbers {display:grid; grid-template-columns:repeat(4,1fr);gap:12px;margin:4px 0 8px}
.stat {border:1px solid #dce6e7; padding:16px 18px; border-radius:12px; color:#526775;font-size:14px}
.stat b {display:block; font-size:29px;letter-spacing:-1px;color:#152e40;margin-top:3px}
.stat:first-child {background:#103949; color:#c4dfe3; border-color:#103949}
.stat:first-child b {color:white}
.count {display:grid; grid-template-columns: 105px 1fr 55px;align-items:center;
font-size:14px;gap:12px; margin:11px 0;line-height:19px}
.track {height:9px; background:#edf3f4;border-radius:4px;overflow:hidden}
.count b {text-align:right;font-variant-numeric:tabular-nums}
.fill {height:100%; background:#138879; border-radius:4px}
@media(max-width:780px){.numbers{grid-template-columns:repeat(2,1fr)}
.block-container {padding:3rem 1rem}}
</style>
""")


def start(db, sources, resume=None):
    bar = st.progress(0, text="Preparing sources…")

    def progress(job_id, source, page, size):
        checks = db.checkpoints(job_id)
        configs = db.sources(job_id)
        fraction = sum(
            1 if not cp["next_url"] else cp["pages"] / configs[cp["source"]].max_pages for cp in checks
        ) / len(checks)
        bar.progress(fraction, text=f"Job {job_id} · {source.name} · page {page} · {size} records")

    try:
        with FileLock(ROOT / "data/run.lock", timeout=0):
            result = run(db, "pipeline", resume, sources, progress=progress)
        if resume is None:
            st.session_state["history"] = result["job_id"]
        st.session_state.pop("workbook", None)
        st.rerun()
    except Timeout:
        st.warning("Another job is active. Refresh to check progress.")
    except (ValueError, OSError) as error:
        st.error(str(error))


def controls(db, jobs):
    config = load_sources()
    with st.sidebar:
        st.html('<div class="kicker">WEB DATA PIPELINE</div>')
        st.header("New collection")
        method = st.selectbox(
            "Extraction method",
            ["All methods", "beautifulsoup", "scrapy", "playwright", "selenium"],
            format_func=lambda k: {"beautifulsoup": "BeautifulSoup"}.get(k, k.title()),
        )
        available = [k for k, s in config.items() if method == "All methods" or s.scraper == method]
        selected = st.multiselect("Sources", available, default=available[:1], key=f"sources_{method}")
        limit = st.number_input("Page limit per source", min_value=1, max_value=500, value=2)
        defaults = st.checkbox("Use configured page limits")
        sources = [config[k] if defaults else replace(config[k], max_pages=limit) for k in selected]
        if st.button(
            "Start collection",
            type="primary",
            icon=":material/play_arrow:",
            width="stretch",
            disabled=not selected,
        ):
            start(db, sources)
        st.caption("Collections respect each source’s configured delay and robots policy.")
        st.divider()
        st.header("Run history")
        if not jobs:
            return None
        job_id = st.selectbox(
            "Saved jobs",
            list(jobs),
            key="history",
            format_func=lambda j: f"#{j}  ·  {jobs[j]['started_at'][:10]}  ·  {jobs[j]['status']}",
        )
        if any(cp["next_url"] for cp in db.checkpoints(job_id)) and st.button("Resume job"):
            start(db, None, job_id)
        st.button("Refresh", icon=":material/refresh:")
        return job_id


def download_excel(db, job_id, summary):
    if st.button("Prepare Excel workbook", icon=":material/table_view:"):
        with TemporaryDirectory() as folder:
            export(db, job_id, summary, "excel", Path(folder))
            st.session_state["workbook"] = (job_id, (Path(folder) / "final_dataset.xlsx").read_bytes())
    job, data = st.session_state.get("workbook", (None, None))
    if job == job_id:
        st.download_button(
            "Download Excel",
            data,
            f"job-{job_id}.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )


def preview(results):
    valid = [r for r in results if r["status"] == "valid"]
    if not valid:
        st.info("This job has no validated rows to preview.")
        return
    left, right = st.columns([1, 3])
    dataset = left.selectbox(
        "Dataset", list(dict.fromkeys(r["dataset"] for r in valid)), format_func=str.title
    )
    query = right.text_input("Search records", placeholder="Search across all columns…").casefold()
    records = [
        r["record"]
        for r in valid
        if r["dataset"] == dataset and query in " ".join(map(str, r["record"].values())).casefold()
    ]
    if not records:
        st.info("No matches.")
        return
    df = pd.DataFrame(records)
    st.dataframe(
        df,
        hide_index=True,
        height=320,
        width="stretch",
        column_order=list(df.columns[1:]) + [df.columns[0]],
        column_config={
            "price": st.column_config.NumberColumn(format="%.2f"),
            "source_url": st.column_config.LinkColumn(display_text="Open source"),
        },
    )
    with st.container(horizontal=True):
        st.download_button(
            "Download CSV",
            df.map(cell).to_csv(index=False).encode("utf-8-sig"),
            f"{dataset}.csv",
            "text/csv",
            icon=":material/download:",
        )
        st.download_button(
            "Download JSON",
            json.dumps(records, ensure_ascii=False, indent=2),
            f"{dataset}.json",
            "application/json",
            icon=":material/download:",
        )


def verification(db, job_id, results, summary):
    sample = list(verification_sample(results, summary["verifications"]))
    if not sample:
        st.info("No valid rows to sample.")
        return
    st.write("Compare the selected row with its source. Record the result after checking the fields.")
    item = st.selectbox(
        "Sample",
        sample,
        format_func=lambda x: f"{x['record']['source']} · row {x['position']} · {x['outcome']}",
    )
    st.link_button("Open source page", item["source_url"])
    st.json(item["record"])
    with st.form(f"verify-{job_id}-{item['position']}"):
        outcome = st.radio("Outcome", ["match", "mismatch", "uncertain"], horizontal=True, index=2)
        note = st.text_input("Notes", item.get("note") or "")
        if st.form_submit_button("Save check"):
            try:
                with FileLock(ROOT / "data/run.lock", timeout=0):
                    db.verify(job_id, item["position"], outcome, note)
                    report(db, job_id)
                st.session_state.pop("workbook", None)
                st.rerun()
            except Timeout:
                st.warning("Wait for the current job to finish.")


def console(db):
    jobs = {job["id"]: job for job in db.query("SELECT * FROM scraping_jobs ORDER BY id DESC")}
    job_id = controls(db, jobs)
    st.html('<div class="kicker">OPERATIONS &nbsp; / &nbsp; COLLECTIONS</div>')
    st.title("Extraction monitor")
    if job_id is None:
        st.info("Choose sources in the sidebar and start your first collection.")
        return
    job = jobs[job_id]
    checks = db.checkpoints(job_id)
    if not job["report"] or not job["validated_at"]:
        st.write(f"Job {job_id} · {job['status']} · awaiting validation")
        st.dataframe(pd.DataFrame(checks).drop(columns=["config"]), hide_index=True)
        return
    summary = json.loads(job["report"])
    results = db.results(job_id)
    st.caption(
        f"Job #{job_id}   ·   {job['status'].title()}   ·   {job['started_at'][:16].replace('T', ' ')} UTC"
        f"   ·   {summary['websites_processed']} websites   ·   {summary['execution_seconds']:.1f} seconds"
    )
    stats = [
        ("Valid records", f"{summary['final_valid_records']:,}"),
        ("Valid yield", f"{summary['valid_record_yield_pct']:.2f}%"),
        ("Pages collected", f"{summary['pages_processed']:,}"),
        ("Failed requests", summary["failed_requests"]),
    ]
    st.html(
        '<div class="numbers">'
        + "".join(f'<div class="stat">{label}<b>{value}</b></div>' for label, value in stats)
        + "</div>"
    )
    data, quality, verify, history = st.tabs(["Overview", "Data quality", "Verification", "Job history"])
    with data:
        st.header("Records by source")
        counts = sorted(summary["by_source"].items(), key=lambda pair: pair[1]["records"], reverse=True)
        maximum = max(1, counts[0][1]["records"])
        st.html(
            "".join(
                f'<div class="count"><span>{escape(k.title())}</span><div class="track">'
                f'<div class="fill" style="width:{v["records"] / maximum * 100}%"></div></div>'
                f"<b>{v['records']:,}</b></div>"
                for k, v in counts
            )
        )
        st.header("Dataset preview")
        preview(results)
        download_excel(db, job_id, summary)
    with quality:
        st.header("Validation outcomes")
        st.dataframe(pd.DataFrame(summary["by_source"]).T.drop(columns=["url", "next_url"]).astype(int))
        st.header("Missing fields (%)")
        for dataset, fields in summary["missing_value_pct"].items():
            with st.expander(dataset.title()):
                st.dataframe(
                    pd.DataFrame(fields.items(), columns=["Field", "Missing %"]), hide_index=True
                )
        for row in results:
            if row["status"] != "valid":
                with st.expander(f"Row {row['position']} · {row['status']} · {row['reason']}"):
                    st.json(row)
        if summary["scraping_errors"]:
            st.dataframe(summary["scraping_errors"])
        st.download_button(
            "Download quality report", job["report"], "scraping_report.json", "application/json"
        )
    with verify:
        verification(db, job_id, results, summary)
    with history:
        st.dataframe(
            pd.DataFrame(jobs.values()).drop(columns="report"), hide_index=True, width="stretch"
        )


database = Database()
try:
    console(database)
finally:
    database.conn.close()
