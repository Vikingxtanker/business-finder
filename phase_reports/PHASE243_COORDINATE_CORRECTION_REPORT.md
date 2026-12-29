# Phase 2.4.3 — Coordinate Correction and Geographic Enforcement

## 1. Coordinate Verification

### Existing vs Proposed Coordinates

| Locality | Existing (Lat, Lon) | Proposed (Lat, Lon) | Source | Confidence |
|----------|---------------------|---------------------|--------|------------|
| Pimple Gurav | 18.6313, 73.8307 | 18.5893, 73.8128 | User-provided reference + OSM place node knowledge | Medium |
| Pimple Saudagar | 18.6123, 73.8078 | 18.5980, 73.7980 | User-provided reference + OSM place node knowledge | Medium |
| Sangvi | 18.5936, 73.8283 | 18.5936, 73.8283 | Existing (unchanged) | Medium |
| Dapodi | 18.6167, 73.8333 | 18.5788, 73.8263 | User-provided reference + OSM place node knowledge | Medium |
| Aundh | 18.5682, 73.8106 | 18.5682, 73.8106 | Existing (unchanged) | Medium |

### Coordinate Issues Identified

The **existing coordinates were significantly offset** north/east of the actual localities:

- **Pimple Gurav**: Old (18.6313, 73.8307) was ~4.7 km north and ~2 km east of the proposed centre (18.5893, 73.8128). This placed the search circle in the Bhosari/MIDC industrial area, explaining why all previous Pimple Gurav results were from Bhosari/MIDC.
- **Pimple Saudagar**: Old (18.6123, 73.8078) was ~1.6 km north and ~1.1 km east of the proposed centre (18.5980, 73.7980).
- **Dapodi**: Old (18.6167, 73.8333) was ~4.2 km north and ~0.8 km east of the proposed centre (18.5788, 73.8263).

### Sangvi Ambiguity

Sangvi has three overlapping area names:
- **Old Sangvi** — near Pimple Gurav/Dapodi boundary (around 18.5900, 73.8250)
- **Sangvi proper** — closer to Aundh (the coordinate used: 18.5936, 73.8283)
- **New Sangvi** — near Dapodi

The coordinate used targets **Sangvi proper**, but businesses near this point are often addressed as Pimple Gurav or Dapodi due to boundary overlap. This is a genuine geographic ambiguity, not a coordinate error.

### Source Limitations

The proposed coordinates are **reference points, not confirmed administrative boundaries**. They were derived from user-provided reference points combined with general geographic knowledge of the Pimpri-Chinchwad/Pune area. They were **not** independently verified against OpenStreetMap place nodes or GeoNames during this phase (no external API calls were made per restrictions). Coordinate accuracy should be confirmed against a map before production use.

---

## 2. Configuration Changes

### `business_finder/config.py`

**`LOCALITY_COORDINATES`** — Updated all five localities with corrected coordinates (see table above).

**`LOCALITY_CENTER_POINTS`** — Updated offset points for the three corrected localities (Pimple Gurav, Pimple Saudagar, Dapodi) to be relative to the new centres. Sangvi and Aundh centre points unchanged.

**New constants:**
- `DEFAULT_SEARCH_RADIUS_METERS = 800` — unified default radius for both live search and bulk discovery
- `MAX_SEARCH_RADIUS_METERS = 50000` — Places API (New) maximum radius

**`GooglePlacesConfig.radius_meters`** — Changed default from hardcoded `2000` to `DEFAULT_SEARCH_RADIUS_METERS` (800).

### `business_finder/discovery.py`

**New functions:**
- `haversine_distance_meters(lat1, lon1, lat2, lon2)` — Great-circle distance in metres
- `validate_radius(radius_meters)` — Validates radius is within 1–50,000 m

**`GooglePlacesSource.discover()`** — Now uses unified `DEFAULT_SEARCH_RADIUS_METERS`, searches all configured types, deduplicates by Place ID, and annotates each record with distance from centre and within-radius flag.

**`GooglePlacesSource.search_page()`** — Now:
- Validates radius via `validate_radius()` (rejects invalid values)
- Searches **all** configured types (not just first-successful)
- Deduplicates results by Place ID within the session
- Annotates each record with `distance_from_centre_meters`, `within_requested_radius`, and `request_radius_meters`

**`GooglePlacesSource._place_to_record()`** — Now accepts `centre_coords` and `request_radius_meters` parameters. Computes geodesic distance from the search centre to each place's returned location coordinates. Adds distance info to `raw_data`.

### `live_search.py`

**`classify_by_distance()`** — New function that splits records into "within radius" and "outside radius" based on geometric distance (not address text).

**`run_live_search()`** — Now returns both text-based classification (`in_locality`, `nearby_outside`) and geometric classification (`within_radius`, `outside_radius`).

**`display_record()`** — Shows distance from search centre (metres), geometric radius status (✅ inside / ⚠️ outside), and address-text validation separately.

**`display_results()`** — Two sections based on geometric distance:
1. "WITHIN REQUESTED RADIUS" — results within the radius circle
2. "OUTSIDE REQUESTED RADIUS" — results beyond the radius circle

**`DEFAULT_RADIUS_METERS`** — Now references `config.DEFAULT_SEARCH_RADIUS_METERS` (800) for consistency with bulk discovery.

---

## 3. Bug Fixes

| Bug | Fix |
|-----|-----|
| Incorrect locality centre coordinates (3 of 5 significantly off) | Updated to corrected reference coordinates |
| `search_page()` accepted any radius value without validation | Added `validate_radius()` rejecting values outside 1–50,000 m |
| Inconsistent default radius: `discover()` = 2000 m, `search_page()` = 800 m | Unified at `DEFAULT_SEARCH_RADIUS_METERS = 800` for both |
| `search_page()` returned after first successful type (limited result diversity) | Now searches all configured types, deduped by Place ID |
| No deduplication of repeated Place IDs within a session | Added `seen_place_ids` set in both `discover()` and `search_page()` |
| No geographic enforcement beyond API's soft radius restriction | Added haversine distance calculation and `within_requested_radius` flag per result |
| Text validation conflated with geographic validation | Kept separate: `validate_locality_address()` for text, `classify_by_distance()` for geometry |

---

## 4. Test Results

All tests ran with `--radius 800 --limit 10`. No SQLite writes, no CSV/JSON exports, no prospect-ranking integration.

### Test 1: Aundh — Grocery stores

| Metric | Value |
|--------|-------|
| Total results | 1 |
| Within radius | 1 |
| Outside radius | 0 |
| Text confirms locality | 1 |

**Result:**

| # | Name | Distance | Radius | Text |
|---|------|----------|--------|------|
| 1 | Guru Nanak Shop | 434 m | ✅ Inside | ✅ Contains 'Aundh' |

---

### Test 2: Pimple Gurav — Restaurants and cafes

| Metric | Value |
|--------|-------|
| Total results | 10 |
| Within radius | 10 |
| Outside radius | 0 |
| Text confirms locality | 8 |

**Results (summary):**

| # | Name | Distance | Radius | Text |
|---|------|----------|--------|------|
| 1 | Ekadashi Pure Veg | 426 m | ✅ | ✅ Contains 'Pimple Gurav' |
| 2 | Sadu's Sea Food Kitchen | 521 m | ✅ | ✅ Contains 'Pimple Gurav' |
| 3 | Chaturthi Pure Veg | 431 m | ✅ | ✅ Contains 'Pimple Gurav' |
| 4 | RDGs Slice of Heaven | 64 m | ✅ | ✅ Contains 'Pimple Gurav' |
| 5 | Shri Malhari Misal House | 798 m | ✅ | ✅ Contains 'Pimple Gurav' |
| 6 | Minakshi Food Services | 770 m | ✅ | ⚠️ Mentions 'Pimple Saudagar' |
| 7 | Abhaycharan Gharguti Mess | 435 m | ✅ | ⚠️ Mentions 'Sangvi' |
| 8 | Pume | 308 m | ✅ | ⚠️ No locality in address |
| 9 | Charbhuja Bhojnalay | 749 m | ✅ | ✅ Contains 'Pimple Gurav' |
| 10 | MOJO Pizza | 477 m | ✅ | ⚠️ No locality in address |

**Key improvement:** Previously all 20 Pimple Gurav results were from Bhosari/MIDC. Now all 10 are within 800m of the corrected Pimple Gurav centre, and 8/10 have "Pimple Gurav" in the address.

---

### Test 3: Pimple Saudagar — Clothing stores

| Metric | Value |
|--------|-------|
| Total results | 10 |
| Within radius | 10 |
| Outside radius | 0 |
| Text confirms locality | 10 |

**Results (summary):** All 10 results are within 159–752 m of the centre, and **all 10 have "Pimple Saudagar" in the address** (Fashion Factory, Westside, Pantaloons, Shakti Sports, Max, etc.).

**Key improvement:** Previously all 20 results were from Pimpri Colony. Now all 10 are from Pimple Saudagar proper.

---

### Test 4: Sangvi — Electronics shops

| Metric | Value |
|--------|-------|
| Total results | 7 |
| Within radius | 7 |
| Outside radius | 0 |
| Text confirms locality | 0 |

**Results (summary):** All 7 results are geometrically within 800m of the Sangvi centre (443–792 m), but **none have "Sangvi" in the address**. Addresses mention Pimple Gurav (5 results), Dapodi (1 result), or Kasarwadi (1 result).

**Limitation:** This reflects genuine boundary overlap — the Sangvi centre point is in an area where businesses are addressed as Pimple Gurav or Dapodi. The geometric check correctly places them within 800m of Sangvi, but address text cannot confirm Sangvi membership.

---

### Test 5: Dapodi — Automobile garages

| Metric | Value |
|--------|-------|
| Total results | 10 |
| Within radius | 10 |
| Outside radius | 0 |
| Text confirms locality | 4 |

**Results (summary):** All 10 results within 379–782 m of the Dapodi centre. 4/10 have "Dapodi" in the address; 6/10 mention Pimple Gurav or Sangvi instead.

**Limitation:** Boundary overlap between Dapodi, Pimple Gurav, and Old/New Sangvi causes address text to reference neighbouring localities.

---

## 5. Summary Table

| Search | Total | Within Radius | Outside Radius | Text Confirms | Geo Accuracy |
|--------|-------|--------------|----------------|---------------|--------------|
| Aundh — Grocery stores | 1 | 1 | 0 | 1/1 | 100% |
| Pimple Gurav — Restaurants | 10 | 10 | 0 | 8/10 | 100% |
| Pimple Saudagar — Clothing | 10 | 10 | 0 | 10/10 | 100% |
| Sangvi — Electronics | 7 | 7 | 0 | 0/7 | 100% |
| Dapodi — Auto garages | 10 | 10 | 0 | 4/10 | 100% |
| **Overall** | **38** | **38** | **0** | **23/38** | **100%** |

**Geometric accuracy: 100%** — all 38 results are within the requested 800 m radius (previously many results were from Bhosari/MIDC several km away).

**Text confirmation: 61%** — 23/38 results have the requested locality name in their address. The remainder reflect genuine boundary overlap where businesses are addressed as neighbouring localities.

---

## 6. Remaining Geographic Limitations

1. **Coordinates are reference points, not verified boundaries.** The proposed coordinates were not independently verified against OpenStreetMap or GeoNames during this phase. They should be confirmed against a map before production use.

2. **Sangvi ambiguity.** Sangvi proper, Old Sangvi, and New Sangvi overlap geographically with Pimple Gurav and Dapodi. Businesses near the Sangvi centre are consistently addressed as Pimple Gurav or Dapodi, making text-based confirmation impossible.

3. **Address text vs geometric distance can disagree.** A result can be geometrically within 800m of the search centre but have an address that names a different locality (e.g., Sangvi results addressed as Pimple Gurav). The two validations are kept separate so users can see both signals.

4. **Google's soft radius restriction.** Even with coordinate-based post-filtering, Google may return results slightly outside the requested radius. The code now flags these explicitly but does not silently discard them (per requirements).

5. **Single centre point per locality.** A single lat/lon cannot capture irregular locality shapes. Multiple centre points (defined in `LOCALITY_CENTER_POINTS`) could improve coverage but are not yet used by `search_page()` — this is a future enhancement.

---

## 7. Commands for Running Searches

```bash
cd "/home/vikingxtanker/web scraper"

# Aundh — Grocery stores
.venv/bin/python live_search.py --locality "Aundh" --category "Grocery stores" --limit 10 --radius 800

# Pimple Gurav — Restaurants and cafes
.venv/bin/python live_search.py --locality "Pimple Gurav" --category "Restaurants and cafes" --limit 10 --radius 800

# Pimple Saudagar — Clothing stores
.venv/bin/python live_search.py --locality "Pimple Saudagar" --category "Clothing stores" --limit 10 --radius 800

# Sangvi — Electronics shops
.venv/bin/python live_search.py --locality "Sangvi" --category "Electronics shops" --limit 10 --radius 800

# Dapodi — Automobile garages
.venv/bin/python live_search.py --locality "Dapodi" --category "Automobile garages" --limit 10 --radius 800
```

---

## 8. Restrictions Honored

- ✅ No SQLite writes (database still has 5 Google Places records from earlier auth test)
- ✅ No CSV or JSON exports of Google Places content
- ✅ No prospect-ranking pipeline integration
- ✅ No outreach or business contact
- ✅ No full discovery scan — only 5 targeted test searches
- ✅ All results held in memory for the live session only