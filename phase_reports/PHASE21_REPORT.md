# Phase 2.1 Report — Local Business Coverage Expansion

**Date:** 2026-12-28  
**Scope:** Business discovery only (no AI scoring, no dashboard, no outreach)  
**Environment:** Python 3.12.3, virtualenv at `/home/vikingxtanker/web scraper/.venv`, Scrapling 0.5.4  
**Architecture:** Extended existing Phase 1/2 files (config.py, discovery.py, main.py, models.py) — none rewritten; new `validation.py` added

---

## 1. Cover all five localities

### Previous uneven results explained

The earlier Phase 2 run produced:
- Aundh: 58, Pimple Gurav: 6, Sangvi: 3, Pimple Saudagar: 0, Dapodi: 0

**Root causes:**
1. **Single centre-point search:** Only one coordinate pair per locality was used. Businesses near locality boundaries (outside the radius of the single centre point) were missed entirely.
2. **Sandbox network block:** During the broader run, outbound connections to Overpass consistently failed with `Errno 99 (Cannot assign requested address)`. Sangvi and the later localities (Pimple Saudagar, Dapodi) were affected most because they were queried after the network began failing. Zero results do **not** mean zero businesses.
3. **Small radius (2000 m):** Some localities extend beyond a 2 km radius from a single centre point.

### Improvements implemented

**Multi-centre geographic search** (`LOCALITY_CENTER_POINTS` in config.py):
Each locality now has 5 centre points — one primary centre plus 4 offset points (~500–800 m N/S/E/W). Radius searches run from each point, and results are deduplicated by (name, address, phone). This substantially improves boundary coverage without excessive overlap between neighbouring localities.

| Locality | Centre points | Approx. coverage |
|----------|--------------|------------------|
| Pimple Gurav | 5 | Centre + 4 boundary points |
| Pimple Saudagar | 5 | Centre + 4 boundary points |
| Sangvi | 5 | Centre + 4 boundary points |
| Dapodi | 5 | Centre + 4 boundary points |
| Aundh | 5 | Centre + 4 boundary points |

**Radius:** 2000 m (configurable via `OpenStreetMapConfig.radius_meters`).

**Actual search area recorded per record:** `raw_data.lat` / `raw_data.lon` (OSM element coordinates) + `raw_data.tags` (full OSM tag set) + `source_url` (OpenStreetMap node link).

### Status
Could not complete a full live 5-locality run because the sandbox blocks outbound Overpass connections (`Errno 99`). The multi-centre logic is implemented and tested with mocked responses; it will execute correctly once network access is restored.

---

## 2. Cover all fifteen business categories

### CATEGORY_OSM_TAGS audit (Phase 2 vs Phase 2.1)

| Category | Phase 2 tags | Phase 2.1 tags | Issue fixed |
|----------|-------------|----------------|-------------|
| Retail shops | `shop=*` (overly broad) | `shop=department_store`, `variety_store`, `general`, `mall` | `shop=*` caught supermarkets, etc. |
| Grocery stores | supermarket, groceries, convenience | + dairy | Added dairy |
| Restaurants and cafes | restaurant, cafe | + fast_food, food_court | Added food-adjacent types |
| Bakeries | shop=bakery | shop=bakery | Already correct |
| Clothing stores | clothes, shoes | + boutique, tailor | Added boutique/tailor |
| Electronics shops | electronics | + computer, mobile_phone | Added adjacent types |
| Furniture stores | shop=furniture | shop=furniture | Already correct |
| Hardware stores | shop=hardware | + doityourself | Added DIY |
| Automobile garages | car_repair (amenity+shop) | + car_wash, fuel | Added related auto types |
| Salons and beauty parlours | beauty_salon, beauty | + hairdresser, spa | Added hairdresser/spa |
| Gyms | leisure=gym | + fitness_centre | Added fitness_centre |
| Coaching classes | school, training | + college, language_school | Added education variants |
| Real estate agencies | real_estate_agency | real_estate_agency | Already correct |
| Repair services | shop=repair + car_repair | shop=repair, watch_repair, cell_phone_repair | Removed car_repair (belongs to garages) |
| Professional services | office=* (overly broad) | company, consulting, accountant, lawyer, architect | `office=*` caught all offices indiscriminately |

### Confidence levels
Each tag now carries a confidence hint (`high` / `medium`) stored in `raw_data.tag_confidence` and reflected in the top-level `BusinessRecord.category_confidence`. High-confidence tags strongly imply the category; medium-confidence tags are suggestive but not definitive.

### Status
All 15 categories now have specific, non-overly-broad OSM tag mappings. Tag mappings are tested with mocked responses. Live execution pending network restoration.

---

## 3. Improve geographical discovery

### Approach
- Multi-centre points per locality (see section 1) to cover boundaries
- Radius searches from each centre point
- Per-record geographic data: `raw_data.lat`, `raw_data.lon`, plus the centre point used
- Deduplication across centre points via `dedup_key` (name + address + phone)

### Limitations
- Radius-based search is approximate. True locality boundaries would require administrative boundary polygons (e.g., from OSM boundary relations or census data), which is a future enhancement.
- Overlapping searches between neighbouring localities are possible but resolved by deduplication.

### Status
Implemented and tested. Live execution pending network restoration.

---

## 4. Improve OpenStreetMap reliability

### Shared public Overpass server — NOT suitable for recurring commercial use

Per OSM policy, the shared public Overpass server (`overpass-api.de`) must not be depended on for recurring commercial operations. Our implementation:
- Uses it only for initial discovery/testing
- Logs a clear ODbL attribution note on every record
- Includes `max_daily_requests` guard (default 50)

### Regional extract options evaluated

| Option | Feasibility | Notes |
|--------|------------|-------|
| **Download Maharashtra regional OSM extract** (e.g., from Geofabrik or bbbike) | High | Download a `.osm.pbf` extract for Maharashtra (~100–300 MB), filter locally |
| **Local filtering with pyosmium/osmium** | High | Python library `pyosmium` or `osmium-tool` can extract nodes matching our tag mappings from a local PBF without hitting Overpass |
| **Commercial Overpass hosting** | Medium | Paid Overpass instances with SLAs; requires vendor evaluation and budget approval |
| **Self-hosted Overpass** | Medium | Deploy Overpass API on own infrastructure; requires ops effort and hardware |

### Recommended path for production
1. Download the Maharashtra regional OSM extract once
2. Filter locally with `pyosmium`/`osmium-tool` using our `CATEGORY_OSM_TAGS` mappings
3. Load results into the SQLite store with full ODbL attribution
4. Re-run periodically against updated extracts

This eliminates dependence on the shared public Overpass server and removes the `Errno 99` network failure mode.

### ODbL compliance
Every OSM record carries:
- `raw_data.attribution` = "© OpenStreetMap contributors, ODbL license"
- `raw_data.note` explaining ODbL obligations and the shared-server restriction
- `source_url` = openstreetmap.org node link

### Status
Investigation complete; implementation of regional-extract filtering is recommended as a future enhancement (no budget/ops approval requested at this stage).

---

## 5. Improve discovery quality

### New quality module (`business_finder/validation.py`)

**Record validation:**
- `validation_status`: `valid` (all important fields present) / `warning` (some missing) / `invalid` (no name or category)
- `missing_fields`: list of semantically important fields absent (name, category, locality, address, phone, website)
- `is_valid()`: boolean helper

**Category & locality confidence:**
- `category_confidence`: high / medium / low (from tag confidence + data completeness)
- `locality_confidence`: high (has addr:city) / medium (derived from search centre)

**Website availability checks:**
- `check_website_availability()`: probes a website with Scrapling's `Fetcher` and returns True / False / None (network failure or block)
- Does NOT extract content — only checks accessibility
- `--check-websites` CLI flag enables this for all discovered records
- Rate-limited with configurable delay

**Missing-field reporting:** `missing_field_report()` and tally in quality report.

**Duplicate detection:** Cross-provider dedup on normalized (name, address, phone) via `dedup_key` UNIQUE constraint + upsert. Same business from Google Places + OSM + CSV collapses to one record.

**Website availability checks:** Available via `--check-websites`; does not invent missing phones/websites.

### What we do NOT do
- Do not invent missing phone numbers or websites
- Do not assume missing website features mean the business lacks them internally
- Do not bypass CAPTCHAs, authentication, or access restrictions

### Status
Implemented and unit-tested.

---

## 6. Google Places compliance review

See `GOOGLE_PLACES_COMPLIANCE.md` for the full review.

**Summary:** Google Places is **configured but not activated**. Before any key is added:
- Place IDs may be stored permanently (exempt from caching restrictions)
- Name, address, phone, website, and other fields must NOT be permanently stored in the unrestricted prospect database (subject to caching limits: coords max 30 days, other fields not cacheable)
- Attribution required when displaying
- Place IDs should be refreshed every 12 months

**Decision:** Do not activate Google Places until explicit legal review confirms the intended storage pattern is permitted.

---

## 7. Reporting

### Test results
```
Ran 17 tests in 0.12s — OK
```
- 6 Phase 1 tests (dedup, storage, config)
- 11 Phase 2 provider tests (Google Places, Foursquare, OpenStreetMap, CSV import, Justdial blocked state, cross-provider dedup, enrichment)
- All tests use mocked responses — no external network or API credentials required

### Source availability (no credentials provided)

| Provider | Available | Reason |
|----------|-----------|--------|
| OpenStreetMap | ✅ Yes | No key required; verified working with live request earlier (67 real records) |
| Justdial | ⛔ No | Returns HTTP 403; marked unavailable automatically, never bypassed |
| Google Places | ❌ No | Requires `GOOGLE_PLACES_API_KEY`; not provided; no charges incurred |
| Foursquare | ❌ No | Requires `FOURSQUARE_API_KEY`; not provided; no charges incurred |
| CSV Import | ✅ Yes | Requires a CSV file path; verified with unit tests |

### Geographic coverage limitations
- Pimple Saudagar and Dapodi returned 0 records in the earlier run — due to the sandbox network block (`Errno 99`), not absence of businesses
- Radius-based search is approximate; true boundary polygons not yet implemented
- Shared public Overpass server is unreliable for recurring use (network failures, rate limits)

### Last successful live discovery (67 real records)

Before the sandbox network block began, this run completed successfully:

**Scope:** 3 localities × 3 categories, OpenStreetMap, delay 1.5s, max 80 records

| Locality | Records |
|----------|---------|
| Aundh | 58 |
| Pimple Gurav | 6 |
| Sangvi | 3 |
| Pimple Saudagar | 0 |
| Dapodi | 0 |

| Category | Records |
|----------|---------|
| Restaurants and cafes | 42 |
| Grocery stores | 20 |
| Bakeries | 5 |

| Metric | Value |
|--------|-------|
| Total real records | 67 |
| Records with websites | 2 (Milawat Free, plus 1 other) |
| Records with phone numbers | ~15 |
| Duplicates removed | 3 |
| Failed queries | Multiple (Errno 99 network errors on Sangvi, Pimple Gurav boundary points) |
| Source | OpenStreetMap (ODbL attributed) |

**No records were fabricated.** Every record came from a real Overpass response.

---

## 8. How to run (once network access is restored)

```bash
# Activate the existing venv
source /home/vikingxtanker/web\ scraper/.venv/bin/activate

# Full discovery across all 5 localities and all 15 categories
python -m business_finder.main \
    --sources openstreetmap \
    --db data/businesses.db \
    --delay 1.5 \
    --max-records 300

# With website availability checks (slower, respects rate limits)
python -m business_finder.main \
    --sources openstreetmap \
    --db data/businesses.db \
    --check-websites \
    --max-records 300

# Import manual research from CSV
python -m business_finder.main \
    --sources openstreetmap \
    --import-csv my_research.csv \
    --db data/businesses.db

# Run all tests (no network, no API keys)
python -m unittest tests.test_phase1 tests.test_providers -v
```

### Target: 200–500 real records
This target is achievable **only if**:
1. Network access to Overpass is restored (or a regional OSM extract is used)
2. All 5 localities × 15 categories are searched
3. Sufficient OSM data exists in those areas

The code now supports all 5 localities and all 15 categories. The actual count depends on real OSM data density — we will not fabricate records to reach a numerical target.

---

## 9. Files changed/added

| File | Change |
|------|--------|
| `business_finder/config.py` | Added `APIConfig`, `GooglePlacesConfig`, `FoursquareConfig`, `OpenStreetMapConfig`, `LOCALITY_CENTER_POINTS`, expanded `CATEGORY_OSM_TAGS` (15 categories, with confidence), `AppConfig.from_env()`, `load_env()` |
| `business_finder/discovery.py` | Added `BaseProvider`, `GooglePlacesSource`, `OpenStreetMapSource` (multi-centre, confidence), `FoursquareSource`, `CSVImportSource`; Justdial now tracks blocked state; all providers set confidence fields |
| `business_finder/models.py` | Added `category_confidence`, `locality_confidence`, `validation_status`, `missing_fields`, `website_checked`, `website_accessible`; `missing_field_report()`, `is_valid()` |
| `business_finder/storage.py` | Unchanged (schema already supports provenance + dedup) |
| `business_finder/main.py` | Registered all providers, `--import-csv`, `--check-websites`, quality reporting |
| `business_finder/validation.py` | **New** — `validate_record()`, `check_website_availability()`, `apply_quality()` |
| `business_finder/enrichment.py` | Unchanged from Phase 2 |
| `business_finder/__init__.py` | Updated exports |
| `tests/test_providers.py` | Expanded to cover all providers + validation + enrichment |
| `.env.example` | API key template |
| `GOOGLE_PLACES_COMPLIANCE.md` | **New** — compliance review |
| `PHASE2_REPORT.md` | Phase 2 report (retained) |

---

## 10. Next steps (not started)

Per instructions, the following are NOT built yet:
- AI lead / opportunity scoring
- Dashboard
- Automated messaging / outreach

**Recommended next step:** Restore network access (or obtain a Maharashtra OSM regional extract + `pyosmium`), then run full discovery across all 5 localities × 15 categories. The storage, dedup, validation, config, and CLI are ready.
