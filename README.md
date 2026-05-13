# Web Data Extraction Pipeline

Collect public listings with four Python extraction engines, inspect data quality, and export a reproducible snapshot of each job. Run the same pipeline from the command line or a local Streamlit dashboard.

[Sample workbook](samples/final_dataset.xlsx) · [All-source report](samples/all_sources_report.json) · [Duplicate report](samples/duplicate_report.json) · [Test results](docs/test-results.txt) · [Quality dashboard](docs/quality.png)

![Dashboard showing collection totals, source volumes and the product preview](docs/dashboard.png)

## Measured results

A live run on **22 December 2026 UTC** processed **113 pages** across five hosts in **249.3 seconds** of collection time. All 2,186 rows passed the configured rules. There were no terminal request failures or duplicates in this run. Counts can change as sources change.

| Source | Engine | Pages or batches | Rows |
|---|---|---:|---:|
| [Books to Scrape](https://books.toscrape.com/) | Requests and BeautifulSoup | 50 | 1,000 |
| [Web Scraper laptops](https://webscraper.io/test-sites/e-commerce/static/computers/laptops) | Scrapy | 20 | 117 |
| [JavaScript quotes](https://quotes.toscrape.com/js/) | Playwright | 10 | 100 |
| [Countries](https://www.scrapethissite.com/pages/simple/) | Selenium | 1 | 250 |
| [Hockey seasons](https://www.scrapethissite.com/pages/forms/) | Selenium | 24 | 582 |
| [Oscar-winning films](https://www.scrapethissite.com/pages/ajax-javascript/) | Selenium | 6 | 87 |
| [NYC restaurant directory data](https://data.cityofnewyork.us/Health/DOHMH-New-York-City-Restaurant-Inspection-Results/43nn-pn8j) | Scrapy and the NYC Open Data API | 2 | 50 |

**Quality interpretation.** The restaurant source provided 41 public business phone numbers and no email addresses or business websites. Book listings lack descriptions. Missing optional fields stay null and appear in the missing-value percentages. Five books spread across the catalogue were checked against the listing HTML for title, price, rating and availability. Their outcomes are in the [book report](samples/scraping_report.json). Other records have no manual verification claim.

A separate run fetched the first two batches of both the JavaScript and [infinite scrolling](https://quotes.toscrape.com/scroll) versions of Quotes to Scrape. Of 40 observations, 20 were kept and 20 were classified as duplicates. The optional `scroll` source is excluded from `--all` to avoid this intentional overlap.

## Install

Use Python 3.12, a recent desktop Chrome for Selenium, and a writable project directory. Run these commands in the repository root. If this workspace already has the prepared environment, run `source .venv/bin/activate` and skip to Quick start.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m playwright install chromium
```

With uv, the equivalent setup is

```bash
uv venv --python 3.12
source .venv/bin/activate
uv pip install -r requirements.txt
python -m playwright install chromium --only-shell
```

On Windows, create the environment with `py -3.12 -m venv .venv` and activate it with `.venv\Scripts\Activate.ps1` in PowerShell. On a minimal Linux host, `python -m playwright install --with-deps chromium` installs browser libraries and may require administrative privileges. Selenium Manager resolves the ChromeDriver version on first use. Alternatively, provide a compatible ChromeDriver on PATH. Static sources work without browser binaries.

## Quick start

```bash
python main.py pipeline --source books --max-pages 2
python main.py report
streamlit run dashboard.py
```

The example creates SQLite tables, collects up to 40 books and writes reports, a workbook and datasets under `output/`. The dashboard binds to localhost. Choose a method to filter compatible sources, choose sources, set a page limit and select **Start collection**. Use **Run history** for earlier snapshots. Search filters the current table and its CSV and JSON downloads. The workbook covers the selected job.

### Run a collection

```bash
python main.py pipeline --source books
python main.py pipeline --source laptops --source restaurants --max-pages 2
python main.py pipeline --all
python main.py --root ./data/overlap pipeline --source quotes --source scroll --max-pages 2
```

`--max-pages` overrides the configured per-source maximum. The crawler stops early when there is no next link or batch. Place `--root` and `--config` before the subcommand. Use a separate root to keep independent output folders and databases.

### Run the stages separately

```bash
python main.py scrape --source books
python main.py scrape --all
python main.py clean
python main.py validate
python main.py export --format excel
python main.py export --format all
python main.py report
python main.py history
python main.py search products --term "art" --source books
python main.py search businesses --term "bakery"
```

Each scrape starts a new job. Later stages default to the latest job and accept `--job ID`. Cleaning writes an intermediate JSON Lines file. Validation repeats the deterministic cleaning step from the original raw data, classifies each row and updates SQLite. Export requires validation. Choose `csv`, `json`, `excel` or `all`. The search command reads up to 50 matches from the current SQL tables.

### Resume a job

```bash
python main.py history
python main.py pipeline --resume 3
```

Replace 3 with the unfinished job's ID. Use `scrape --resume 3` for extraction only. A saved job keeps its original configuration, even after edits to the JSON file. Each successful page commits its raw rows, URL, UTC timestamp, counters and next cursor in one SQLite transaction. Resume skips completed sources and starts at the first uncommitted page. Scrolling rebuilds the browser DOM from earlier batches and emits only the new batch.

Transient HTTP failures use bounded retries with exponential backoff and respect Retry-After. A terminal error leaves the cursor available and proceeds to the next source. Exit codes are 0 for success, 1 for a command error, 2 for a partial collection or argument parsing error and 130 for Ctrl+C. A hard stop can leave a job marked running. Once the writer process exits, the lock releases and the same resume command works. A completed scrape can be validated and exported independently if a later stage failed.

## Architecture

```mermaid
flowchart TD
    A[CLI or Streamlit] --> B[Controller and JSON configuration]
    B --> C[Requests and BeautifulSoup]
    B --> D[Scrapy worker]
    B --> E[Selenium Chrome]
    B --> F[Playwright Chromium]
    C --> G[(SQLite raw pages and checkpoints)]
    D --> G
    E --> G
    F --> G
    G --> H[Raw JSON Lines archive]
    G --> I[Pandas cleaning and normalization]
    I --> J[Validation and duplicate detection]
    J --> K[(Current datasets and job snapshots)]
    J --> L[Rejected rows, duplicates and review queue]
    K --> M[CSV, JSON and Excel]
    L --> M
    G --> N[Progress and quality reports]
    K --> N
    L --> N
    M --> O[Dashboard and manual verification]
    N --> O
```

| Directory | Responsibility |
|---|---|
| `config/` | Source definitions, parser registry and limits |
| `scrapers/` | HTTP policy, source parsers, browser interactions and crawling |
| `processing/` | Normalization, typed values, rules and RapidFuzz comparisons |
| `database/` | SQL schema, transactions, history, search and verification |
| `reports/` and `exporters/` | Per-job summaries, CSV, JSON and formatted Excel worksheets |
| `tests/` | Local HTTP fixtures, browser checks, recovery, dashboard and end-to-end tests |

## Data and quality rules

The raw archive preserves extracted fields before cleanup. Source names, original page URLs and UTC capture timestamps travel with every record. A film's URL includes the selected year fragment. The source URL for a scroll batch points to the rendered page and its checkpoint identifies the batch.

- Products require a title, non-negative numeric price and a product URL. Ratings, when supplied, must be within the source's configured scale. The normalizer reads GBP, INR, USD and EUR symbols, ISO codes and comma thousands separators. Prices keep their currencies.
- Businesses require a name. Public email syntax is checked without DNS or delivery probes. Phone numbers use libphonenumber metadata, a country or configured region, and E.164 storage. Email syntax and phone numbering rules cannot establish ownership or reachability.
- Quotes require text and author. Countries require a name. Hockey seasons and films require a name or title and year. Numeric fields are checked before SQL insertion. Every dataset requires an HTTP(S) source URL and a timezone-aware timestamp.
- Missing required fields produce `incomplete`. Malformed fields produce `invalid`. A record with both is counted once as incomplete and retains both reasons.
- After validation, exact matching compares cleaned content excluding capture metadata. Identity matching uses product URL, business name and address with locality, or dataset-specific keys such as team and year. Without an address, a business uses its source identifier when available, then its complete content. Only the first valid observation of a key in a job is kept.
- RapidFuzz compares normalized business names against accepted names within the job. The default threshold is 90/100. Variants such as Pvt. Ltd. and Private Limited can trigger review even if their normalized names score 100. The candidate, match ID and score are saved separately. The system never merges on name similarity alone.
- Stable IDs allow repeated runs to update the current tables. The newest capture wins. Reports and exports use job snapshots, so a later price change cannot rewrite an older export.

### Manual checks

The verification sample contains up to five evenly spaced valid rows per source. Open a source from the dashboard's **Verification** tab or use `output/verification_sample.csv`. Compare the displayed values to the listing and save a match, mismatch or uncertain outcome. For example, after checking the specified row, run

```bash
python main.py verify --job 1 --position 1 --outcome match --note "Checked title and price"
python main.py export --job 1 --format all
```

Notes are stored separately from validation decisions. Revalidation preserves the note while the record is unchanged. A changed record requires a fresh check. Regenerate file exports after recording checks. Review candidates are held out of the valid tables pending a human decision.

### Outputs and metric definitions

| Location | Contents |
|---|---|
| `data/pipeline.sqlite3` | Current data, job history, errors, verification results, raw pages and checkpoints |
| `data/raw/<job>.jsonl` | Original extracted rows with provenance |
| `data/processed/<job>.jsonl`, `data/rejected/<job>.jsonl` | Cleaned candidates and rejected rows with reasons |
| `output/raw_*.csv`, `output/raw_*.json` | Dataset-specific raw views |
| `output/cleaned_*.csv`, `output/cleaned_*.json` | Valid records by dataset |
| `output/duplicate_records.*`, `output/rejected_records.*`, `output/manual_review.*` | Separate exception queues with record details |
| `output/final_dataset.xlsx` | Filterable worksheets, frozen headers, numeric formats, summary, sources, errors and verification sample |
| `output/progress.json`, `output/scraping_report.json` | Live checkpoint counters and the current job report |
| `logs/pipeline.log` | CLI page progress, retry messages and errors |

Use `export --job ID --format all` to refresh all dataset files for an older job. The output folder is a working directory. Single-format exports update only that format and the report. JSON and SQLite preserve original strings. Spreadsheet-facing CSV text starting with formula characters gets a leading apostrophe, including international phone numbers. Excel stores these cells as literal text.

Yield is valid rows divided by all extracted rows. Missing percentages cover all cleaned candidates in each dataset, including rejected and duplicate rows. The count of failed requests includes terminal source errors across attempts and resumes. Individual retries appear in logs. Elapsed seconds measure collection from the original start through the last collection finish, including any pause before resume. A page is a successful listing response, year selection or scroll batch. Browser assets are excluded.

## Adding a permitted source

Edit [config/sources.json](config/sources.json) or pass a separate file with `--config`. A source uses a unique lowercase name and a supported scraper/parser pair. The optional `business` parser reads explicitly marked organization contact fields from `.business` cards, table rows, or schema.org LocalBusiness and Organization elements. See the [synthetic HTML example](tests/fixtures/directory.html).

```json
{
  "sources": [
    {
      "name": "directory",
      "url": "https://example.org/directory/",
      "scraper": "beautifulsoup",
      "parser": "business",
      "region": "IN",
      "max_pages": 3,
      "request_delay": 3,
      "timeout": 25,
      "retries": 2,
      "enabled": false
    }
  ]
}
```

Replace the placeholder with an authorized directory. Use `--source directory` to select a disabled source explicitly. To support a new layout, implement a parser, register its engine and dataset in `config/settings.py`, and add a local fixture test. A new dataset also needs validation, identity rules, columns and an SQL table.

The [practice sandbox](https://toscrape.com/), [Web Scraper test catalogues](https://webscraper.io/test-sites) and [Scrape This Site sandbox](https://www.scrapethissite.com/pages/) provide training pages. The real directory adapter uses the [NYC Open Data restaurant dataset](https://data.cityofnewyork.us/Health/DOHMH-New-York-City-Restaurant-Inspection-Results/43nn-pn8j). It requests distinct establishment details, omits inspection details, derives city and country from the dataset's NYC scope and limits the default job to 50 listings. It does not visit restaurant websites.

Before adding a source, check its terms, permitted uses, rate limits, privacy restrictions and robots policy. Use only public business channels. The shared policy checks robots.txt, honors crawl delays, stops on access denials, and limits pagination to the configured origin. A missing robots file (404 or 410) means there are no published rules at that location. Other unavailable policies stop collection. Use trusted configuration files. Local data, logs, configuration secrets and live exports are excluded from Git.

## Query SQLite

Run the following in an SQLite client connected to `data/pipeline.sqlite3`.

```sql
SELECT category, COUNT(*) AS products, ROUND(AVG(price), 2) AS average_price
FROM products WHERE currency = 'GBP' GROUP BY category;

SELECT source, COUNT(*) AS products FROM products GROUP BY source;

SELECT job_id, status, reason, COUNT(*) AS rows
FROM results WHERE status <> 'valid' GROUP BY job_id, status, reason;

SELECT job_id, source, pages, records, next_url FROM checkpoints ORDER BY job_id DESC;
```

## Tests and samples

```bash
python -m pytest -q
python -m pytest -q -m "not browser"
```

Tests use temporary databases and local HTTP fixtures. Browser tests need the installed browser binaries and a compatible driver. The second command skips the two browser tests. The suite covers all five outcomes, 1,000-row reprocessing, source restrictions, repeated Scrapy workers, interrupts, retries, SQL updates, workbook formatting, formula handling and dashboard controls.

The repository includes the first 20 [raw](samples/raw_products.json) and [cleaned](samples/cleaned_products.csv) book rows, a [1,000-book workbook](samples/final_dataset.xlsx), its [report](samples/scraping_report.json) and aggregate reports for the multi-source and duplicate runs. Live business contacts and the full quotes collection stay in local storage.

## Known limits

- Parsers depend on the current site markup and API field names. Listing-only extraction leaves optional detail fields empty. The sandbox book prices and ratings are practice data.
- Pagination follows one chain per source. Scrolling replays earlier browser batches after a restart. Source changes during a long run can shift page boundaries.
- Fuzzy comparisons run within one job and can be expensive on large directories. Similar names may represent separate branches. Review and verification do not edit master records automatically.
- Cleaning and workbook generation hold a job in memory. The local dashboard and SQLite writer lock are designed for one operator. The dashboard has no authentication and should remain local.
- Schedules, login flows, CAPTCHA solving, and access-control workarounds are outside the pipeline.
