PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
CREATE TABLE IF NOT EXISTS sources (
    name TEXT PRIMARY KEY, url TEXT NOT NULL, scraper TEXT NOT NULL, dataset TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS scraping_jobs (
    id INTEGER PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT,
    status TEXT NOT NULL, validated_at TEXT, report TEXT
);
CREATE TABLE IF NOT EXISTS checkpoints (
    job_id INTEGER REFERENCES scraping_jobs, source TEXT REFERENCES sources,
    config TEXT NOT NULL, next_url TEXT, pages INTEGER DEFAULT 0, records INTEGER DEFAULT 0,
    PRIMARY KEY(job_id,source)
);
CREATE TABLE IF NOT EXISTS raw_pages (
    job_id INTEGER, source TEXT, page INTEGER, cursor TEXT NOT NULL,
    source_url TEXT NOT NULL, scraped_at TEXT NOT NULL, rows_json TEXT NOT NULL,
    PRIMARY KEY(job_id,source,page), UNIQUE(job_id,source,cursor),
    FOREIGN KEY(job_id,source) REFERENCES checkpoints
);
CREATE TABLE IF NOT EXISTS scraping_errors (
    id INTEGER PRIMARY KEY, job_id INTEGER REFERENCES scraping_jobs, source TEXT REFERENCES sources,
    url TEXT NOT NULL, occurred_at TEXT NOT NULL, reason TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS products (
    product_id TEXT PRIMARY KEY, product_name TEXT NOT NULL, category TEXT,
    price REAL NOT NULL CHECK(price >= 0), currency TEXT, rating REAL, availability TEXT,
    description TEXT, product_url TEXT NOT NULL UNIQUE, image_url TEXT,
    source TEXT REFERENCES sources, source_url TEXT NOT NULL, scraped_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS businesses (
    business_id TEXT PRIMARY KEY, business_name TEXT NOT NULL, category TEXT,
    website TEXT, email TEXT, phone TEXT, address TEXT, city TEXT, country TEXT,
    source TEXT REFERENCES sources, source_url TEXT NOT NULL, scraped_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS quotes (
    quote_id TEXT PRIMARY KEY, quote TEXT NOT NULL, author TEXT NOT NULL, tags TEXT,
    source TEXT REFERENCES sources, source_url TEXT NOT NULL, scraped_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS countries (
    country_id TEXT PRIMARY KEY, country TEXT NOT NULL, capital TEXT, population INTEGER, area_km2 REAL,
    source TEXT REFERENCES sources, source_url TEXT NOT NULL, scraped_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS hockey (
    team_id TEXT PRIMARY KEY, team TEXT NOT NULL, year INTEGER NOT NULL, wins INTEGER, losses INTEGER,
    ot_losses INTEGER, win_pct REAL, goals_for INTEGER, goals_against INTEGER, goal_diff INTEGER,
    source TEXT REFERENCES sources, source_url TEXT NOT NULL, scraped_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS films (
    film_id TEXT PRIMARY KEY, title TEXT NOT NULL, year INTEGER NOT NULL, nominations INTEGER,
    awards INTEGER, best_picture INTEGER,
    source TEXT REFERENCES sources, source_url TEXT NOT NULL, scraped_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS results (
    job_id INTEGER REFERENCES scraping_jobs, position INTEGER, dataset TEXT NOT NULL,
    status TEXT NOT NULL, reason TEXT, match_id TEXT, similarity REAL, record TEXT NOT NULL,
    PRIMARY KEY(job_id,position)
);
CREATE TABLE IF NOT EXISTS rejected_records (
    job_id INTEGER, position INTEGER, status TEXT NOT NULL, reason TEXT NOT NULL, record TEXT NOT NULL,
    PRIMARY KEY(job_id,position), FOREIGN KEY(job_id,position) REFERENCES results ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS verifications (
    job_id INTEGER, position INTEGER, outcome TEXT NOT NULL, note TEXT, checked_at TEXT NOT NULL,
    PRIMARY KEY(job_id,position), FOREIGN KEY(job_id,position) REFERENCES results ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS products_by_source ON products(source, category);
CREATE INDEX IF NOT EXISTS businesses_by_name ON businesses(business_name, address);
CREATE INDEX IF NOT EXISTS results_by_status ON results(job_id, status);
-- A verification applies only to the exact record that the operator inspected.
CREATE TRIGGER IF NOT EXISTS invalidate_changed_check AFTER UPDATE OF record ON results
WHEN old.record <> new.record
BEGIN
    DELETE FROM verifications WHERE job_id = old.job_id AND position = old.position;
END;
