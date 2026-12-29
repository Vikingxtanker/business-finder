# Phase 2.4.1 — Google Places Locality Accuracy and Live Search

## Root Cause of Locality Leakage

The Google Places API (New) `Nearby Search` uses a `locationRestriction` circle
defined by a centre point and radius. This is a **proximity search**, not a
strict administrative boundary:

1. **Radius is not a hard boundary.** Google may return businesses slightly
   outside the requested radius, especially when results are sparse within it.
2. **Centre points are approximate.** The `LOCALITY_COORDINATES` in
   `config.py` are single centroid points; the actual locality boundaries are
   irregular polygons that may extend well beyond an 800 m circle.
3. **Adjacent localities overlap geographically.** Aundh, Pimple Gurav, Sangvi,
   Dapodi, and Pimple Saudagar are all within ~5–7 km of each other in the
   Pimpri-Chinchwad / Pune area. A circle around one centre easily reaches into
   a neighbouring locality.
4. **Industrial/commercial zones dominate results.** Bhosari MIDC and Pimpri
   Colony (near Pimple Gurav, Pimple Saudagar, and Dapodi) are dense with
   businesses, so Google returns them even when the requested locality is
   different.

## Changes Made

### `business_finder/discovery.py`
- Added `radius_meters` optional parameter to `GooglePlacesSource.search_page()`.
  Callers can override the default 2000 m radius (from `GooglePlacesConfig`)
  with a smaller value to reduce overlap between adjacent localities.

### `live_search.py` (rewritten)
- Added `validate_locality_address(address, requested_locality)` — checks whether
  the returned address string contains the requested locality name
  (case-insensitive). Returns `(is_match, reason)`.
- Added `classify_records(records, requested_locality)` — splits results into
  "in locality" and "nearby/outside" lists, annotating each record with
  `_locality_match` and `_locality_reason`.
- Added `--radius` CLI flag (default 800 m, range 1–50000) for controlling the
  search radius.
- Updated `display_results()` to show two sections:
  1. **In Requested Locality** — addresses containing the requested locality name
  2. **Nearby / Outside Requested Locality** — addresses from other areas, with
     mismatch reason shown for each
- Added locality validation line to each record display (✅ in locality or
  ⚠️ outside with reason).
- Preserved terminal-only, session-only architecture: no SQLite, CSV, JSON, or
  prospect-ranking pipeline writes.

## Test Results

All five searches used `--radius 800` and `--limit 20`.

### Test 1: Aundh — Grocery stores

| Metric | Value |
|--------|-------|
| Total results | 1 |
| In locality | 1 |
| Nearby / outside | 0 |
| Locality accuracy | 100% |

**Results:**

| # | Name | Address | Locality match | Reason |
|---|------|---------|----------------|--------|
| 1 | Guru Nanak Shop | Sarkar Wada, Ward No. 8, Aundh Gaon, Aundh, Pune, Maharashtra 411067, India | ✅ | Address contains 'Aundh' |

---

### Test 2: Pimple Gurav — Restaurants and cafes

| Metric | Value |
|--------|-------|
| Total results | 20 |
| In locality | 0 |
| Nearby / outside | 20 |
| Locality accuracy | 0% |

**Results:** All 20 results are from **Bhosari / MIDC / Pimpri-Chinchwad**, not Pimple Gurav. Sample:

| # | Name | Address | Locality match | Reason |
|---|------|---------|----------------|--------|
| 1 | Hotel Vrunda | JRJM+3V9 Hotel, Indrayani Nagar Rd, S Block, MIDC, Bhosari, Pimpri-Chinchwad, Pune, Maharashtra 411026, India | ⚠️ | Address does not contain 'Pimple Gurav' |
| 2 | Hotel Farmaish | 35, J Block Rd, S Block, MIDC, Bhosari, Pimpri-Chinchwad, Maharashtra 411026, India | ⚠️ | Address does not contain 'Pimple Gurav' |
| 3 | Hotel Mayur Misal | 93, Indrayani Nagar Rd, J Block, S Block, MIDC, Bhosari, Pimpri-Chinchwad, Maharashtra 411026, India | ⚠️ | Address does not contain 'Pimple Gurav' |

---

### Test 3: Pimple Saudagar — Clothing stores

| Metric | Value |
|--------|-------|
| Total results | 20 |
| In locality | 0 |
| Nearby / outside | 20 |
| Locality accuracy | 0% |

**Results:** All 20 results are from **Pimpri Colony / Shastri Nagar**, not Pimple Saudagar. Sample:

| # | Name | Address | Locality match | Reason |
|---|------|---------|----------------|--------|
| 1 | Kaivay Men's Wear | Shop No 1, Shastri Nagar, Pimpri Colony, Pimpri-Chinchwad, Maharashtra 411017, India | ⚠️ | Address does not contain 'Pimple Saudagar' |
| 2 | Priyanka Costume World | Shop no.1, Sai Park Apartment, Shastri Nagar, Pimpri Colony, Pimpri-Chinchwad, Maharashtra 411017, India | ⚠️ | Address does not contain 'Pimple Saudagar' |
| 3 | The Pushpanjali | SR.NO.958, HARI APPARTMENT, Tapovan Mandir Rd, Pimpri Gaon, Pimpri Colony, Pimpri-Chinchwad, Maharashtra 411017, India | ⚠️ | Address does not contain 'Pimple Saudagar' |

---

### Test 4: Sangvi — Electronics shops

| Metric | Value |
|--------|-------|
| Total results | 7 |
| In locality | 0 |
| Nearby / outside | 7 |
| Locality accuracy | 0% |

**Results:** Results from Pimple Gurav, Dapodi, and Kasarwadi — none from Sangvi:

| # | Name | Address | Locality match | Reason |
|---|------|---------|----------------|--------|
| 1 | NAMAN ENTERPRISES | Rahul Chambers, Laxman Krupa Housing Society, Kasarwadi, Pimpri-Chinchwad, Maharashtra 411034, India | ⚠️ | Address does not contain 'Sangvi' |
| 2 | Krishna Hardware And Electricals | Shop No 2, Laxmi Nagar, 60 Feet Rd, Gaonthan, Pimple Gurav, Pimpri-Chinchwad, Maharashtra 411061, India | ⚠️ | Address mentions 'Pimple Gurav' instead of 'Sangvi' |
| 3 | ELECTRO HOMES | Laxmi Niwas, Bhau Saheb Kadam Nagar, Agrasen Nagar Society, Pimple Gurav, Pimpri-Chinchwad, Maharashtra 411061, India | ⚠️ | Address mentions 'Pimple Gurav' instead of 'Sangvi' |
| 7 | S.R. AUDIO | Shri Swami Samarth Path, 471/43, Sanjay Nagar, Phugewadi, Dapodi, Pimpri-Chinchwad, Maharashtra 411012, India | ⚠️ | Address mentions 'Dapodi' instead of 'Sangvi' |

---

### Test 5: Dapodi — Automobile garages

| Metric | Value |
|--------|-------|
| Total results | 20 |
| In locality | 0 |
| Nearby / outside | 20 |
| Locality accuracy | 0% |

**Results:** All 20 results are from **MIDC / Bhosari**, not Dapodi. Sample:

| # | Name | Address | Locality match | Reason |
|---|------|---------|----------------|--------|
| 1 | Hyundai Sales & Service - Kothari Hyundai | Block No 81, B/9, Pimpri Chinchwad Rd, off Pune - Nashik Highway, MIDC, Bhosari, Pimpri-Chinchwad, Maharashtra 411026, India | ⚠️ | Address does not contain 'Dapodi' |
| 2 | Car Dynamic Pvt. Ltd. | BGP-P-10/12, next to The Fern Residency, MIDC, Bhosari, Pune, Pimpri-Chinchwad, Maharashtra 411026, India | ⚠️ | Address does not contain 'Dapodi' |
| 3 | Sanjay Hyundai Bodyshop & Accident Repair | T-155, MIDC Rd, T Block, MIDC, Bhosari, Pimpri-Chinchwad, Maharashtra 411026, India | ⚠️ | Address does not contain 'Dapodi' |

---

## Summary Table

| Search | Total | In Locality | Nearby/Outside | Accuracy |
|--------|-------|-------------|----------------|----------|
| Aundh — Grocery stores | 1 | 1 | 0 | 100% |
| Pimple Gurav — Restaurants and cafes | 20 | 0 | 20 | 0% |
| Pimple Saudagar — Clothing stores | 20 | 0 | 20 | 0% |
| Sangvi — Electronics shops | 7 | 0 | 7 | 0% |
| Dapodi — Automobile garages | 20 | 0 | 20 | 0% |
| **Overall** | **68** | **1** | **67** | **~1.5%** |

## Remaining Geographic Limitations

1. **No true boundary enforcement.** Google Places API (New) does not support
   searching within arbitrary polygon boundaries. The `locationRestriction`
   circle is the only geographic constraint available, and it is not a hard
   boundary.
2. **Centre-point approximation.** A single lat/lon per locality cannot capture
   irregular locality shapes. Multiple centre points (already defined in
   `LOCALITY_CENTER_POINTS`) could improve coverage but would require multiple
   API calls per search.
3. **Business density bias.** Dense commercial zones (Bhosari MIDC, Pimpri
   Colony) dominate results even when the requested locality is residential or
   a different commercial area.
4. **Address text may not contain locality name.** Some legitimate businesses
   within a locality may have addresses that reference a nearby landmark or
   pincode instead of the locality name, causing false negatives in validation.
5. **Radius tuning trade-offs.** A smaller radius (e.g. 500 m) improves
   precision but may return zero results for sparsely-mapped localities. A
   larger radius (e.g. 1500 m) increases recall but worsens locality leakage.

## Commands for Running the Searches

```bash
cd "/home/vikingxtanker/web scraper"

# Aundh — Grocery stores
.venv/bin/python live_search.py --locality "Aundh" --category "Grocery stores" --limit 20 --radius 800

# Pimple Gurav — Restaurants and cafes
.venv/bin/python live_search.py --locality "Pimple Gurav" --category "Restaurants and cafes" --limit 20 --radius 800

# Pimple Saudagar — Clothing stores
.venv/bin/python live_search.py --locality "Pimple Saudagar" --category "Clothing stores" --limit 20 --radius 800

# Sangvi — Electronics shops
.venv/bin/python live_search.py --locality "Sangvi" --category "Electronics shops" --limit 20 --radius 800

# Dapodi — Automobile garages
.venv/bin/python live_search.py --locality "Dapodi" --category "Automobile garages" --limit 20 --radius 800
```

## Architecture Preserved

- Terminal-only, session-only: results exist in memory for the live session
- No SQLite writes: `data/businesses.db` unchanged (still 5 Google Places
  records from the earlier Phase 2.4 authentication test)
- No CSV, JSON, or file exports
- No prospect-ranking pipeline integration
- Overture Maps remains the persistent prospect database
- No outreach or business contact
- Google Maps attribution notice displayed with every result
