# Phase 2.4 — Google Places Live Business Discovery

## Overview

A live, session-only Google Places discovery workflow has been built on top of
the existing `GooglePlacesSource` implementation. It searches businesses by
locality and category, supports pagination and configurable result limits, and
displays results live in the terminal — with **no persistence to SQLite or CSV**.

## What Was Built

| Deliverable | File |
|-------------|------|
| Live-search CLI command | `live_search.py` |
| Page-level search method | `business_finder/discovery.py` (`GooglePlacesSource.search_page()`) |
| Usage report | `phase_reports/PHASE24_GOOGLE_PLACES_LIVE_SEARCH_REPORT.md` |

## Key Design Decisions (aligned with requirements)

| Requirement | How it's met |
|-------------|--------------|
| Reuse existing `GooglePlacesSource` | `live_search.py` imports and uses `GooglePlacesSource` directly — no parallel scraper |
| Use existing category/locality config | Reuses `AppConfig`, `DEFAULT_LOCALITIES`, `DEFAULT_CATEGORIES`, `CATEGORY_GOOGLE_TYPES`, `LOCALITY_COORDINATES` |
| Pagination + configurable limits | `--limit` (1–20) and `--page-token` flags; `search_page()` returns `(records, next_page_token)` |
| Live display of name, address, phone, website, category, Place ID | Formatted terminal output with all fields |
| Clearly identify Google Places as source | Every result shows `Source: Google Places` and `Maps URL` |
| No bulk storage in SQLite/CSV | `live_search.py` never calls `BusinessStore.upsert()`; no CSV export |
| Only persist Place IDs where permitted | No persistence at all — Place IDs exist only in memory for the session |
| No prospect-ranking pipeline integration | Not connected to any scoring/ranking code |
| Session-only results, no permanent DB | Results held in memory; lost when the command exits |
| Google Maps attribution | Attribution notice printed with every result |
| Overture Maps remains persistent DB | Untouched — Google Places results never written to `data/businesses.db` |
| No outreach/contact | Read-only display only |

## Files Modified

### `business_finder/discovery.py`
Added `GooglePlacesSource.search_page(locality, category, page_token=None)` —
fetches a single page of Places API (New) results and returns
`(records, next_page_token)`. Iterates through the category's mapped Google
types until a successful response is received. Does not touch SQLite.

### `live_search.py` (new)
CLI entry point for live search. Loads config from `.env`, runs one search
page via `search_page()`, prints formatted results, and exits. No persistence.

## Files Unchanged
- `business_finder/storage.py` — SQLite untouched
- `business_finder/main.py` — no changes to the discovery orchestrator
- `business_finder/config.py` — no changes (already had Places API (New) config)
- `data/businesses.db` — not modified by live search

## Demo Results

**Command:**
```bash
cd "/home/vikingxtanker/web scraper"
.venv/bin/python live_search.py --locality "Aundh" --category "Grocery stores" --limit 10
```

**Result:** 5 businesses returned from Google Places API (New):

| # | Name | Address | Phone | Website | Place ID |
|---|------|---------|-------|---------|----------|
| 1 | J Mart india | Premraj Complex, near Bhagini Nivedita Bank, Anand Nagar, Shri Krupa Society, Old Sangvi, Pune, Pimpri-Chinchwad, Maharashtra 411027, India | 07744077441 | https://bit.ly/JMARTAPP | ChIJq6qq_su4wjsRgXV2GRxFb10 |
| 2 | Wellness Forever Pharmacy - Parihar Chowk, Aundh | Shop No 8, Ground Floor, Sagar Apartment, Ground Floor, Parihar chowk, Sanghvi Nagar, Ward No. 8, Sadhu Vasvani Nagar, Aundh, Pune, Maharashtra 411067, India | 08657452381 | https://www.wellnessforever.com/ | ChIJM3728RG_wjsRl_s3lRvzIjU |
| 3 | Unit Run Canteen | Nisarg Nirmitee, Unnamed Road, Defence Area, Pimple Gurav, Pimpri-Chinchwad, Maharashtra 411027, India | — | — | ChIJU59Oiym5wjsRtTPILUZJVOQ |
| 4 | Ke Mart | Priyadarshani Nagar, Old Sangvi, Pimpri-Chinchwad, Maharashtra 411027, India | 09545441335 | — | ChIJkU383LK4wjsRC9WxcWLDaAU |
| 5 | Guru Nanak Shop | Sarkar Wada, Ward No. 8, Aundh Gaon, Aundh, Pune, Maharashtra 411067, India | — | — | ChIJMaDgDTG_wjsR3DuXeYPI6Xo |

**Database check:** `data/businesses.db` still contains 5 Google Places records
(from the earlier `main.py` authentication test). `live_search.py` added **zero**
new records.

## How to Use

### Basic search (one locality, one category)
```bash
.venv/bin/python live_search.py \
    --locality "Aundh" \
    --category "Grocery stores" \
    --limit 20
```

### Search another locality
```bash
.venv/bin/python live_search.py \
    --locality "Pimple Gurav" \
    --category "Restaurants and cafes" \
    --limit 15
```

### Pagination — fetch the next page
If the result shows "More pages: Yes", copy the `next_page_token` from the
output (or capture it programmatically) and pass it back:

```bash
.venv/bin/python live_search.py \
    --locality "Aundh" \
    --category "Grocery stores" \
    --limit 20 \
    --page-token "<next_page_token_from_previous_run>"
```

### Supported localities
- Aundh
- Pimple Gurav
- Pimple Saudagar
- Sangvi
- Dapodi

### Supported categories
All 15 configured categories: Retail shops, Grocery stores, Restaurants and
cafes, Bakeries, Clothing stores, Electronics shops, Furniture stores, Hardware
stores, Automobile garages, Salons and beauty parlours, Gyms, Coaching classes,
Real estate agencies, Repair services, Professional services.

## Billing / Quota Notes

- Uses Places API (New) `Nearby Search` / `Text Search` with Basic + Contact
  field mask only (no Atmosphere fields like rating/priceLevel).
- Local guardrails: `max_daily_requests = 50`, `max_daily_cost_usd = 5.00`.
- Estimated ~$0.005 per call (~$5.00 per 1,000 calls). Actual billing controlled
  by Google Cloud.
- The demo used ~1 API call (~$0.005).

## Test Suite

All 11 provider unit tests pass, including `TestGooglePlacesSource`.
