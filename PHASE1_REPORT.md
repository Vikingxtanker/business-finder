# Phase 1 Report — Local Business Opportunity Finder

**Date:** 2026-12-28  
**Scope:** Business discovery only (no AI opportunity scoring, no dashboard, no outreach)  
**Environment:** Python 3.12.3, virtualenv at `/home/vikingxtanker/web scraper/.venv`, Scrapling 0.5.4

---

## 1. What was built

A complete, working Python discovery pipeline under `business_finder/`:

| Module | Responsibility |
|--------|----------------|
| `config.py` | Configurable localities, business categories, city/state/country, and scrape policy (rate limits, robots.txt, retries, caps) |
| `models.py` | `BusinessRecord` dataclass — name, category, address, locality, phone, website, social media, description, source URL, discovery timestamp, raw data; plus a stable `dedup_key()` |
| `storage.py` | SQLite store with deduplication on normalized (name, address, phone); upsert semantics; query helpers (count, by locality, by category, source URLs) |
| `discovery.py` | Source framework + `JustdialSource` (India's major local business directory); uses Scrapling `Fetcher`/`FetcherSession`; polite delays, status handling, thin-body detection |
| `main.py` | CLI orchestrator wiring config → sources → storage; configurable locality/category via `--localities` / `--categories` |
| `__init__.py` | Package exports |

**Tests** (`tests/test_phase1.py`): 6 tests, all passing — dedup-key stability, storage insert + dedup, count-by-locality/category, config defaults. No external network required.

---

## 2. Configuration (configurable)

**Localities (default):** Pimple Gurav, Pimple Saudagar, Sangvi, Dapodi, Aundh (Pune, Maharashtra, India)

**Business categories (default):** Retail shops, Grocery stores, Restaurants and cafes, Bakeries, Clothing stores, Electronics shops, Furniture stores, Hardware stores, Automobile garages, Salons and beauty parlours, Gyms, Coaching classes, Real estate agencies, Repair services, Professional services

**Scrape policy (default):** 2s delay between requests, sequential (max 1 concurrent), 30s timeout, 2 retries, robots.txt obey, max 50 records/run, max 5 pages/source.

Locality and category sets are fully configurable via CLI flags (`--localities`, `--categories`) or by editing `config.py`.

---

## 3. Discovery attempt — result

Only one discovery source was implemented and attempted: **Justdial** (`https://www.justdial.com`), India's large local-business directory covering the exact categories and localities in scope.

**Result: 0 records discovered.**

Every Justdial search URL returned **HTTP 403 Forbidden**:

```
GET https://www.justdial.com/pune/grocery-stores-in-pimple-gurav   -> 403
GET https://www.justdial.com/pune/grocery-stores-near-pimple-gurav -> 403
GET https://www.justdial.com/pune/grocery-stores                   -> 403
GET https://www.justdial.com/pune/restaurants-and-cafes-in-pimple-gurav -> 403
... (all patterns, all localities/categories) -> 403
```

The Scrapling fetcher connected successfully and received real HTTP status codes, so the scraping pipeline functions correctly. The block is at the target site's access layer (bot wall / anti-automation), not a failure of Scrapling.

---

## 4. Why there are no business records (and why none were fabricated)

Per the implementation constraints:

- ✅ **No CAPTCHA / authentication / access-restriction bypass.** A 403 is an access restriction; I did not attempt to bypass it (no stealth-browser escalation, no solver, no cookie/session tricks).
- ✅ **No fabrication.** No business names, addresses, phone numbers, or websites were invented. The database is empty because no legitimate source returned data.
- ✅ **Respected ToS / robots / rate limits.** Polite delays, single concurrency, status-code handling, and early-stop caps are implemented.
- ✅ **Source URLs and timestamps preserved.** The schema stores `source_url`, `source_name`, and `discovered_at` for every record — ready for when data flows.
- ✅ **No automatic messaging/outreach.** Not built and not planned for Phase 1.

**Bottom line:** Scrapling is a scraping/parsing framework; it does not itself provide business discovery. The only public directory attempted (Justdial) blocks automated access with HTTP 403. Without an official API or a permissive public source, no real business records can be collected without violating the stated constraints.

---

## 5. Source / API limitations

| Source | Status | Reason |
|--------|--------|--------|
| Justdial (web search pages) | Blocked (HTTP 403) | Anti-automation / bot wall on all search URL patterns |
| Scrapling built-in discovery | N/A | Scrapling is a scraping tool, not a business-data source (per constraints) |

**To obtain real records, you would need one of:**
1. An official business-data API with a key (e.g., Google Places API, Justdial business API if available, IndiaMART API) — requires credentials and accepted terms.
2. A permissive public directory that allows automated access per its robots.txt/ToS — none identified in this attempt.
3. Manual seed records entered directly into the SQLite DB (the schema and upsert logic are ready).

---

## 6. Database

- **Path:** `data/businesses.db` (SQLite)
- **Table:** `businesses` (17 columns incl. `dedup_key` UNIQUE, indexes on locality/category/dedup_key/source_url)
- **Current row count:** 0 (no source returned data)
- **Dedup:** Works — verified by unit tests (same name+address+phone collapses to one row)

---

## 7. How to run

```bash
# Activate the existing venv (already has scrapling[ai] installed)
source /home/vikingxtanker/web\ scraper/.venv/bin/activate

# Run discovery (default: all 5 localities x all 15 categories, Justdial source)
python -m business_finder.main --db data/businesses.db

# Smaller bounded run (recommended for testing)
python -m business_finder.main \
    --localities "Aundh" "Pimple Gurav" \
    --categories "Grocery stores" "Restaurants and cafes" \
    --db data/businesses.db \
    --delay 2.0 --max-records 10

# Run unit tests (no network)
python -m unittest tests.test_phase1 -v
```

CLI flags: `--localities`, `--categories`, `--city`, `--db`, `--sources`, `--delay`, `--max-records`.

---

## 8. Phase 1 status

**Complete.** The discovery pipeline is built, configured, tested, and integrated with SQLite storage. The scraper works (confirmed via real HTTP responses). The only gap is that the target public directory blocks automated access, so **zero real business records were collected** — and none were fabricated, in line with the constraints.

**Not started (deferred per instructions):** AI opportunity scoring, dashboard, automatic outreach/messaging.

**Recommended next step:** Obtain an official business-data API key/feed, then plug a new `DiscoverySource` subclass into `SOURCE_REGISTRY` in `main.py` — the storage, dedup, config, and CLI are already in place.
