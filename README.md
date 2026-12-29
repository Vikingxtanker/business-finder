# business-finder

**Local Business Opportunity Finder** — a Python pipeline for discovering, cataloguing, and analysing local businesses in a target area. Built around Pune, Maharashtra, India by default, but fully configurable to any locality and category set.

## What it does

Discovers local businesses across multiple sources, stores them in a SQLite database with deduplication, scores digital-opportunity prospects, runs a manual verification workflow, and exports results to CSV. No business data is fabricated, no CAPTCHA/anti-bot protections are bypassed, and no automated outreach is performed.

### Discovery sources

| Source | Status | API key required? | Notes |
|--------|--------|-------------------|-------|
| OpenStreetMap / Overpass | ✅ Working | No | Live-verified; returns real businesses (phones, websites). Respects ODbL. |
| Justdial | ⛔ Blocked | No | Returns HTTP 403 on all search URLs; detected and skipped automatically. Never bypassed. |
| Google Places API (New) | ⚠️ Configured | Yes | Text Search + Nearby Search, field masks, spending guards. |
| Foursquare Places | ⚠️ Configured | Yes | Official `/v3/places/search`, quota-aware. |
| CSV import | ✅ Working | No | Import manual research via `--import-csv`. |

### Phases implemented

- **Phase 1** — Discovery pipeline: config, `BusinessRecord` model, SQLite store with dedup, provider framework, CLI orchestrator, unit tests.
- **Phase 2** — Multi-source discovery: OpenStreetMap, Google Places, Foursquare, CSV import all wired into the same store with cross-provider deduplication.
- **Phase 2.2.x** — Overture Maps Places import (GERS ID provenance), digital-presence analysis, opportunity scoring, 4-way locality classification, duplicate-candidate flagging, manual verification workflow, confidence bands.

## Default configuration

**Localities (Pune, Maharashtra, India):**
Pimple Gurav, Pimple Saudagar, Sangvi, Dapodi, Aundh

**Categories (15):**
Retail shops, Grocery stores, Restaurants and cafes, Bakeries, Clothing stores, Electronics shops, Furniture stores, Hardware stores, Automobile garages, Salons and beauty parlours, Gyms, Coaching classes, Real estate agencies, Repair services, Professional services

**Scrape policy (default):**
2s delay between requests, sequential (1 concurrent), 30s timeout, 2 retries, robots.txt obey, max 50 records/run, max 5 pages/source.

All of the above is configurable via CLI flags (`--localities`, `--categories`, `--city`, `--delay`, `--max-records`) or by editing `business_finder/config.py`.

## Quick start

```bash
# Clone
git clone https://github.com/Vikingxtanker/business-finder.git
cd business-finder

# Create and activate a virtual environment (Python 3.12+ recommended)
python -m venv .venv
source .venv/bin/activate

# Install dependencies (key packages)
pip install scrapling duckdb

# Configure API keys (optional — only needed for Google Places / Foursquare)
cp .env.example .env
# edit .env and add your keys

# Run discovery (OpenStreetMap is the default source, no key needed)
python -m business_finder.main --db data/businesses.db

# Smaller bounded run (recommended for testing)
python -m business_finder.main \
    --localities "Aundh" "Pimple Gurav" \
    --categories "Grocery stores" "Restaurants and cafes" \
    --db data/businesses.db \
    --delay 2.0 --max-records 10

# Run unit tests (no network required)
python -m unittest discover tests -v

# Export the database to CSV
python export_db.py
```

CLI flags: `--localities`, `--categories`, `--city`, `--db`, `--sources`, `--delay`, `--max-records`, `--import-csv`, `--check-websites`, `--website-delay`, `--process-pbf-duckdb`, `--pbf-path`, `--pbf-force`.

## Project structure

```
business-finder/
├── README.md
├── .env.example                  # API key template (copy to .env, never commit .env)
├── .gitignore
├── export_db.py                  # SQLite -> CSV exporter (all / contactable / summary)
├── GOOGLE_PLACES_COMPLIANCE.md   # Google Places API usage compliance notes
├── phase_reports/                # All phase implementation reports (PHASE1..PHASE2331)
│   ├── PHASE1_REPORT.md          # Phase 1 implementation report
│   ├── PHASE2_REPORT.md          # Phase 2 multi-source discovery report
│   ├── PHASE21_REPORT.md ...     # Phase 2.1+ detailed reports
│   ├── PHASE230_REPORT.md        # Phase 2.3.0 prospect ranking report
│   ├── phase231/                 # Phase 2.3.1 calibrated opportunity rankings
│   ├── phase232/                 # Phase 2.3.2 quality corrections & client shortlist
│   ├── phase233/                 # Phase 2.3.3 classification & duplicate resolution
│   ├── phase2331/                # Phase 2.3.3.1 final qualified prospects
│   └── phase30/                  # Phase 3.0 outreach kit & first-contact priorities
├── phase_reports/full_prospect_rankings.csv   # Full prospect ranking (all 2,263 businesses)
├── phase_reports/full_prospect_top100.csv     # Top 100 prospects by opportunity score
├── phase_reports/full_prospect_rankings_summary.csv  # Ranking summary statistics
├── business_finder/
│   ├── __init__.py
│   ├── main.py                   # CLI orchestrator (discovery + PBF + reporting)
│   ├── config.py                 # Localities, categories, scrape policy, API configs
│   ├── models.py                 # BusinessRecord dataclass + dedup_key()
│   ├── storage.py                # SQLite store with dedup/upsert + query helpers
│   ├── discovery.py              # Source framework + provider implementations
│   ├── validation.py             # Record quality validation
│   ├── geography.py              # Locality classification
│   ├── opportunity_scoring.py    # Digital-opportunity scoring
│   ├── prospect_analyzer.py      # Website/digital-presence analysis
│   ├── prospect_rules.py         # Record classification rules
│   ├── verification_manager.py   # Manual verification workflow (Phase 2.2.8)
│   ├── duckdb_extractor.py       # DuckDB Spatial PBF extraction
│   ├── osm_processor.py          # Custom OSM PBF parser (preserved)
│   ├── pbf_acquisition.py        # PBF download + checksum verification
│   ├── pbf_integration.py        # PBF processing integration (preserved)
│   ├── overture_category_mapping.py
│   ├── overture_importer.py      # Overture Maps Places import
│   ├── overture_snapshot.py      # Overture snapshot handling
│   ├── overture_validator.py     # Overture record validation
│   └── verification_manager.py   # Manual verification workflow
├── tests/                        # Unit tests (no network)
└── data/                         # SQLite DBs, exports, analysis CSVs (gitignored)
```

## Key design principles

- **No fabrication:** Records are only inserted when a legitimate source returns them. Empty results are reported honestly.
- **No access restriction bypass:** A 403 / bot wall is treated as a hard stop; it is never circumvented.
- **Polite scraping:** Sequential fetching, configurable delays, robots.txt respect, per-run caps.
- **Deduplication:** Cross-provider dedup on a stable key (`name|address|phone` for OSM; `source_name:source_record_id` for Overture GERS IDs). Re-discovery refreshes provenance without duplicating rows.
- **Audit trail:** Every record stores `source_url`, `source_name`, `discovered_at`, and `raw_data` so provenance is verifiable.
- **Read-only verification:** The manual verification workflow stores notes/evidence in a separate store and never modifies or deletes original source records.

## Environment variables

Copy `.env.example` to `.env` and fill in values:

```
GOOGLE_PLACES_API_KEY=your_google_places_api_key_here
FOURSQUARE_API_KEY=your_foursquare_api_key_here
```

OpenStreetMap / Overpass requires no key. API-key sources are skipped automatically when no key is present — **no charges are incurred**.

## Reports

Detailed phase-by-phase implementation reports are in `phase_reports/`:
- `phase_reports/PHASE1_REPORT.md` — Discovery pipeline
- `phase_reports/PHASE2_REPORT.md` — Multi-source discovery (incl. the verified OSM run: 67 real records)
- `phase_reports/PHASE21_REPORT.md` ... `PHASE2331_REPORT.md` — Opportunity scoring, digital presence, Overture import, locality classification, verification workflow, prospect ranking, calibration, quality corrections, classification & duplicate resolution, and final qualified prospects

Prospect ranking CSVs:
- `phase_reports/full_prospect_rankings.csv` — Full ranking of all 2,263 businesses by total opportunity score
- `phase_reports/full_prospect_top100.csv` — Top 100 prospects
- `phase_reports/full_prospect_rankings_summary.csv` — Summary statistics for the ranking

Outreach materials (`phase_reports/phase30/`):
- `first_contact_priority.md` — Prioritized first-contact list
- `outreach_kit.md` / `outreach_kit.txt` — Outreach messaging kit
- `prospect_service_offers.csv` — Service offers per prospect
- `five_business_names.txt` / `five_business_names_with_address.txt` — Top five first-client targets

## License / ethics

This tool is for educational and legitimate business-discovery use. Respect each source's terms of service, robots.txt, and rate limits. Do not use for automated messaging, telemarketing, or any activity that violates a platform's ToS.

---

Built with Python 3.12 + Scrapling, SQLite, DuckDB Spatial.