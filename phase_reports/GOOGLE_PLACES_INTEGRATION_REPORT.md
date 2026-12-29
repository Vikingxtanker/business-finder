# Google Places API Integration Report

## Summary

Integrated the **Google Places API (New)** into the existing business discovery pipeline.
The provider skeleton already existed in the codebase — this work fixed endpoint paths,
enabled source-specific deduplication, added cost tracking, and verified end-to-end with
a live test query.

---

## 1. Inspection Performed

Before making changes, the following were inspected:

| Component | File | Finding |
|-----------|------|---------|
| Google Places provider | `business_finder/discovery.py` | `GooglePlacesSource` class existed; used `BaseProvider` interface |
| API configuration | `business_finder/config.py` | `GooglePlacesConfig` existed with `base_url`, `field_mask`, `max_daily_requests`, `max_daily_cost_usd` |
| Env loading | `business_finder/config.py` | `load_env()` reads `.env` without python-dotenv dependency; `python-dotenv` is already installed (v1.2.4) |
| `.env` file | Project root | Contains `GOOGLE_PLACES_API_KEY` (not committed, in `.gitignore`) |
| Database schema | `business_finder/storage.py` | `businesses` table has `source_record_id`, `dedup_key` UNIQUE, `raw_data` JSON |
| Provider registry | `business_finder/main.py` | `google_places` already registered in `SOURCE_REGISTRY` |
| Unit tests | `tests/test_providers.py` | `TestGooglePlacesSource` tests existed with mocked responses |

---

## 2. API Version

**Places API (New)** — `https://places.googleapis.com/v1/places`

- Auth header: `X-Goog-Api-Key`
- Field mask header: `X-Goog-FieldMask`
- Endpoints: `:searchText` and `:searchNearby` (colon-prefixed custom method paths, per Places API (New) spec)
- Field mask requests Basic + Contact data types only (no Atmosphere fields like rating/priceLevel) to control billing

---

## 3. Files Modified

| File | Change |
|------|--------|
| `business_finder/config.py` | Fixed `text_search_path` and `nearby_search_path` from `/searchText`/`/searchNearby` to `:searchText`/`:searchNearby` |
| `business_finder/discovery.py` | Four changes: (1) `discover()` uses configured path variables; (2) `_place_to_record()` sets `source_record_id=place_id` for dedup; (3) `is_available()` enforces `max_daily_cost_usd` guard; (4) `_post()` tracks `cost_estimate_usd` per call (~$0.005/call estimate) |
| `tests/test_providers.py` | Updated `dedup_key()` assertion to `Google Places:ChIJabc123` (source-specific key now that `source_record_id` is set) |

No new files created. No parallel scraper or duplicate pipeline added.

---

## 4. Authentication

**Succeeded.**

- API key loaded from `.env` via `AppConfig.from_env()` → `load_env()`
- Provider reported as `available`
- Live API calls returned real business data from Google

---

## 5. Test Results

**Test query:** 1 locality (Aundh) × 1 category (Grocery stores), max 5 records

| Metric | Value |
|--------|-------|
| Records retrieved from API | 5 |
| Records inserted into SQLite | 5 (all new, no duplicates) |
| Database before | 2,263 records |
| Database after | 2,268 records |

Sample inserted records:
- `Guru Nanak Shop` — Aundh, grocery
- `Ke Mart` — Aundh, grocery, phone `09545441335`
- `Wellness Forever Pharmacy - Parihar Chowk, Aundh` — website `https://www.wellnessforever.com/`

Each record has `source_name = "Google Places"`, `source_record_id` set to the Google Place ID, and `dedup_key = "Google Places:<place_id>"`.

---

## 6. Billing / Quota Considerations

| Setting | Value |
|---------|-------|
| `max_daily_requests` | 50 |
| `max_daily_cost_usd` | $5.00 |
| Estimated cost per call | ~$0.005 (Contact SKU, Basic+Contact field mask) |
| Test cost incurred | ~$0.01–$0.015 (2–3 calls) |

The `is_available()` check now blocks requests once either the daily request count or the estimated daily cost is reached. Actual billing is controlled by Google Cloud; these are local guardrails only.

---

## 7. Command for Full Discovery Scan

```bash
cd "/home/vikingxtanker/web scraper"
.venv/bin/python -m business_finder.main \
    --sources google_places \
    --db data/businesses.db \
    --delay 2.0 \
    --max-records 50
```

To target specific localities/categories:

```bash
.venv/bin/python -m business_finder.main \
    --sources google_places \
    --localities "Aundh" "Pimple Gurav" "Pimple Saudagar" "Sangvi" "Dapodi" \
    --categories "Grocery stores" "Restaurants and cafes" "Bakeries" "Clothing stores" \
    --db data/businesses.db \
    --max-records 50
```

---

## 8. Security

- API key loaded from `.env` — never hardcoded
- `.env` is in `.gitignore` and was **not** committed
- No API key appears in logs, reports, or terminal output
- No outreach, contact, or automated purchasing performed

---

## 9. Test Suite

All **240 unit tests pass** (1 skipped — missing PBF test file, unrelated to this change).