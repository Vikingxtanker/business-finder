# Phase 2 Report — Multi-Source Business Discovery

**Date:** 2026-12-28  
**Scope:** Business discovery only (no AI lead scoring, no dashboard, no outreach)  
**Environment:** Python 3.12.3, virtualenv at `/home/vikingxtanker/web scraper/.venv`, Scrapling 0.5.4  
**Architecture:** Extended existing Phase 1 files (config.py, discovery.py, main.py) — none were rewritten.

---

## 1. Provider integrations implemented

All providers expose the same interface (`name`, `is_available()`, `discover(locality, category)`) and feed `BusinessRecord` objects into the existing SQLite store with cross-provider deduplication.

| Provider | File/class | Status | Verified live? | Notes |
|----------|-----------|--------|----------------|-------|
| OpenStreetMap / Overpass | `discovery.OpenStreetMapSource` | ✅ Working | **Yes** — 67 real records | No API key. Respects ODbL. See limitations below. |
| Justdial | `discovery.JustdialSource` (Phase 1) | ⛔ Blocked | **Yes** — returns HTTP 403 | Marked unavailable automatically on 403. Never bypassed. |
| Google Places API (New) | `discovery.GooglePlacesSource` | ⚠️ Configured | No — needs API key | Text Search + Nearby Search, field masks, pagination, spending guards. |
| Foursquare Places | `discovery.FoursquareSource` | ⚠️ Configured | No — needs API key | Official `/v3/places/search` endpoint, quota-aware. |
| CSV Import (manual) | `discovery.CSVImportSource` | ✅ Working | **Yes** — via unit tests | Imports name/category/locality/address/phone/website/source_url/source_name. |

### Provider availability (no credentials provided)

- **Google Places** and **Foursquare** are wired up and read keys from `GOOGLE_PLACES_API_KEY` / `FOURSQUARE_API_KEY` (via `.env` or environment). With no keys present, `is_available()` returns `False` and they are skipped — **no API charges were incurred and no live calls were made**.
- **OpenStreetMap** requires no key and is enabled by default.

---

## 2. OpenStreetMap discovery (verified working)

A single live Overpass request was made to confirm connectivity (investigative only — not for recurring commercial use). It returned real businesses with names, phones, and websites. A broader discovery run followed.

**Real run:** 3 localities × 3 categories, delay 1.5s, max 80 records/run  
**Result:** 67 records inserted (70 seen, 3 deduped as duplicates).

| Locality | Records |
|----------|---------|
| Aundh | 58 |
| Pimple Gurav | 6 |
| Sangvi | 3 |

| Category | Records |
|----------|---------|
| Restaurants and cafes | 42 |
| Grocery stores | 20 |
| Bakeries | 5 |

**Sample real records (not fabricated):**

| Name | Category | Locality | Phone | Website | Source |
|------|----------|----------|-------|---------|--------|
| Milawat Free | Grocery stores | Aundh | — | milawatfree.com | OSM node |
| Shiv Sagar | Restaurants and cafes | Aundh | +919423791244… | — | OSM node |
| Radhika | Restaurants and cafes | Aundh | +919881444989 | — | OSM node |
| Rahul | Restaurants and cafes | Aundh | +912040056932… | — | OSM node |
| Hotel Bhairavee | Restaurants and cafes | Aundh | +912027293999 | — | OSM node |
| Polka Dots | Restaurants and cafes | Aundh | +917447766365… | — | OSM node |
| Marshall's Book Cafe | Restaurants and cafes | Aundh | 09637651304 | — | OSM node |
| Third wave coffee | Restaurants and cafes | Aundh | +919529883500 | — | OSM node |
| MadyMade Pizza | Restaurants and cafes | Aundh | 07414900543 | — | OSM node |
| Cafe Durga | Restaurants and cafes | Aundh | +919156055553 | — | OSM node |

Every record carries: `source_url` (openstreetmap.org node link), `source_name` = "OpenStreetMap", `discovered_at` timestamp, and `raw_data` with OSM element ID, type, lat/lon, tags, and ODbL attribution.

**Transient network note:** During the broader run, some Overpass requests failed with `Errno 99 (Cannot assign requested address)` — a sandbox outbound-connectivity issue, not a provider problem. Retry/backoff (up to 3 attempts) handled it; affected locality/category pairs returned 0 records and were logged. Sangvi shows few records partly for this reason.

**ODbL / attribution:** All OSM records carry `© OpenStreetMap contributors, ODbL license`. Per OSM policy, the shared public Overpass server must not be used for recurring commercial operations — use a regional extract, commercial provider, or self-hosted instance for production.

---

## 3. Google Places API (New) — configured, not live-verified

**Endpoints implemented:**
- Text Search: `POST /v1/places:searchText`
- Nearby Search: `POST /v1/places:searchNearby` (radius-based, uses locality coordinates)

**Cost controls (field mask):** The default field mask requests only Basic + Contact data types:
```
places.id,places.displayName,places.formattedAddress,
places.location,places.types,places.websiteUri,
places.nationalPhoneNumber,places.internationalPhoneNumber
```
Atmosphere fields (priceLevel, rating, userRatingCount, etc.) are omitted to avoid higher-priced data types.

**Pagination:** `nextPageToken` is followed with a 2s delay between pages (token becomes valid after a short delay).

**Spending guards:** `max_daily_requests` (default 50) and `max_daily_cost_usd` (default 5.0). Requests stop once either limit is reached.

**Data-storage restrictions:** Google Places data is subject to Google Maps/Places Terms of Service — data must not be republished without attribution, place details should be refreshed periodically, and the data must not be used to build a competing mapping service. Records are stored with `source_name="Google Places"` and `place_id` in `raw_data` for provenance.

**To activate:** add `GOOGLE_PLACES_API_KEY` to `.env`. No key = provider skipped automatically.

---

## 4. Foursquare Places — configured, not live-verified

**Endpoint:** `GET /v3/places/search` with `ll`, `radius`, `limit`, `query` parameters.

**Credentials:** `FOURSQUARE_API_KEY` sent via `Authorization` header.

**Quotas:** `max_daily_requests` guard (default 50). Respect Foursquare's API terms and rate limits.

**To activate:** add `FOURSQUARE_API_KEY` to `.env`. No key = provider skipped automatically.

---

## 5. CSV import (manual research)

**Implemented:** `CSVImportSource` reads a CSV with columns:
```
name,category,locality,address,phone,website,source_url,source_name
```
Each row becomes a `BusinessRecord` and is upserted with cross-provider dedup. Verified by unit test. No network required.

**Usage:** `--import-csv path/to/file.csv`

---

## 6. SQLite schema (no changes required)

The existing Phase 1 schema already captures full provenance, so **no schema migration was necessary**:

| Column | Purpose |
|--------|---------|
| `source_name` | Provider name (OpenStreetMap, Google Places, Foursquare, CSV Import, Justdial) |
| `source_url` | Canonical source URL (OSM node link, Google maps link, CSV source_url) |
| `raw_data` | JSON with provider-specific IDs (place_id, osm_id/external_id, fsq_id) + attribution + notes |
| `discovered_at` | UTC timestamp of discovery |
| `dedup_key` | UNIQUE — normalized name + address + phone (cross-provider dedup) |

Indexes exist on `locality`, `category`, `dedup_key`, and `source_url`.

**Restricted-provider data:** Google Places / Foursquare records are stored *with* their provider attribution (`source_name`, `raw_data.note`) so restricted data is never re-published as unattributed. No restricted provider data is copied into unrestricted permanent storage without provenance.

---

## 7. Scrapling website enrichment

Module: `business_finder/enrichment.py`

For each discovered business with a `website`, Scrapling's `Fetcher` visits the site and extracts:
- Page title
- Meta description
- Social media links (Facebook, Instagram, Twitter/X, LinkedIn, YouTube)
- WhatsApp links (`wa.me`, `whatsapp.com`)
- Online booking indicators (book/appointment/reserve/schedule)
- Online ordering indicators (order/delivery/takeaway/Swiggy/Zomato/cart)
- Contact/enquiry form indicators
- Customer portal/login indicators
- Product catalogue indicators

**Access restrictions respected:** HTTP 4xx responses, thin/empty bodies (likely JS-only or blocked), and fetch errors are recorded as `error` in `raw_data["enrichment"]` — no bypassing. Rate-limited with the configured download delay.

**Caveat:** Missing a feature on the public site does not mean the business lacks it internally.

---

## 8. Quality & reliability

- **Source-specific error handling:** Each provider catches HTTP errors, network failures, and parse errors independently.
- **Retry + backoff:** Exponential backoff (max 3 retries) on 429/5xx and network errors.
- **Rate limiting:** `download_delay` enforced between every request.
- **Deduplication:** Cross-provider on normalized (name, address, phone) via `dedup_key` UNIQUE constraint + upsert.
- **Normalized categories:** Friendly category names used consistently across providers.
- **Provenance tracking:** `source_name`, `source_url`, `raw_data`, `discovered_at` on every record.
- **Discovery timestamps:** UTC ISO-8601 `discovered_at`; upserts preserve the original `discovered_at`.
- **Provider usage statistics:** `by_provider` (seen/inserted) and `skipped_unavailable` in the run summary.
- **Tests:** 17 unit tests, all passing, no external network or API credentials required.

---

## 9. Configuration

### `.env` (create from `.env.example`)
```
GOOGLE_PLACES_API_KEY=your_google_places_api_key_here
FOURSQUARE_API_KEY=your_foursquare_api_key_here
```
Never commit `.env`. Keys are read via `AppConfig.from_env()` and never hardcoded.

### Config knobs (`business_finder/config.py`)
- `DEFAULT_LOCALITIES` / `DEFAULT_CATEGORIES` — override via `--localities` / `--categories`
- `ScrapePolicy` — `download_delay`, `max_records_per_run`, `max_retries`, `timeout_seconds`, `robots_txt_obey`
- `GooglePlacesConfig` — `max_daily_requests`, `max_daily_cost_usd`, `field_mask`, `radius_meters`
- `OpenStreetMapConfig` — `radius_meters`, `max_results_per_query`, `timeout_seconds`, `max_daily_requests`
- `LOCALITY_COORDINATES` — centre points for radius searches
- `CATEGORY_GOOGLE_TYPES` / `CATEGORY_OSM_TAGS` — category → provider query mappings

### CLI
```
python -m business_finder.main \
    --localities "Aundh" "Pimple Gurav" \
    --categories "Grocery stores" "Restaurants and cafes" \
    --sources openstreetmap \
    --db data/businesses.db \
    --delay 1.5 --max-records 80
```
Options: `--sources` (justdial/google_places/openstreetmap/foursquare), `--import-csv`, `--delay`, `--max-records`.

---

## 10. Source limitations & failures (honest)

| Source | Limitation |
|--------|------------|
| **Justdial** | Returns HTTP 403 on all search URLs (bot wall). Marked unavailable, never bypassed. Zero records. |
| **Google Places** | Requires `GOOGLE_PLACES_API_KEY`; no key provided, so not live-verified; no charges incurred. Data subject to Google ToS + storage limits. |
| **Foursquare** | Requires `FOURSQUARE_API_KEY`; no key provided, so not live-verified; no charges incurred. Quota/pricing apply. |
| **OpenStreetMap** | Working, but shared public Overpass server must not be used for recurring commercial operations. Transient `Errno 99` network errors occurred in this sandbox for some Sangvi queries. Use regional extract / commercial provider / self-hosting for production. |
| **Scrapling itself** | Scraping framework only — does not provide business discovery (per Phase 1 constraints). |

**No records were fabricated.** Every record in the database came from a real provider response. Where a provider was blocked or lacked credentials, it was skipped and reported — not invented.

---

## 11. How to run tests

```
# All tests (no network, no API keys)
.venv/bin/python -m unittest tests.test_phase1 tests.test_providers -v

# Real discovery (OpenStreetMap only, no key needed)
.venv/bin/python -m business_finder.main \
    --sources openstreetmap --db data/businesses.db
```

---

## 12. Next steps (not started)

Per instructions, the following are intentionally NOT built yet:
- AI lead / opportunity scoring
- Dashboard
- Automated messaging / outreach

Recommended next step: add an official business-data API key (Google Places / Foursquare) to `.env`, then re-run discovery to combine OSM + API results. The storage, dedup, config, and CLI are already in place.
