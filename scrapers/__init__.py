import logging

from .beautifulsoup_scraper import BeautifulSoupScraper

log = logging.getLogger(__name__)


def engine(source):
    if source.scraper == "beautifulsoup":
        return BeautifulSoupScraper(source)
    if source.scraper == "scrapy":
        from .scrapy_scraper import ScrapyScraper

        return ScrapyScraper(source)
    if source.scraper == "playwright":
        from .playwright_scraper import PlaywrightScraper

        return PlaywrightScraper(source)
    from .selenium_scraper import SeleniumScraper

    return SeleniumScraper(source)


def collect(db, job_id, progress=None):
    configs = db.sources(job_id)
    with db.conn:
        db.conn.execute(
            """UPDATE scraping_jobs SET status='running',finished_at=NULL,
                           validated_at=NULL,report=NULL WHERE id=?""",
            (job_id,),
        )
    try:
        for checkpoint in db.checkpoints(job_id):
            url = checkpoint["next_url"]
            if not url:
                continue
            source = configs[checkpoint["source"]]
            count = checkpoint["pages"]
            try:
                with engine(source) as scraper:
                    for page in scraper.pages(url, count):
                        count += 1
                        db.save_page(job_id, source, url, page, count)
                        log.info(
                            "Job %s | %s %d/%d | %d rows | %s",
                            job_id,
                            source.name,
                            count,
                            source.max_pages,
                            len(page.rows),
                            page.url,
                        )
                        url = page.next_url
                        if progress:
                            progress(job_id, source, count, len(page.rows))
            except Exception as error:
                reason = f"{type(error).__name__}: {error}"[:1500]
                log.error("Job %s failed at %s: %s", job_id, url, reason)
                db.error(job_id, source, url or source.url, reason)
    except BaseException:
        db.finish(job_id, "interrupted")
        raise
    state = "partial" if any(cp["next_url"] for cp in db.checkpoints(job_id)) else "completed"
    db.finish(job_id, state)
    return state
