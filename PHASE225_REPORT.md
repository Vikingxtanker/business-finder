# Phase 2.2.5 — Overture Local Snapshot, Exact Validation and Category Mapping

**Date:** 2026-12-28  
**Scope:** Business discovery validation for five Pune localities using Overture Maps Places  
**Localities:** Pimple Gurav, Pimple Saudagar, Sangvi, Dapodi, Aundh  
**PBF used:** None — uses Overture Maps Places S3 Parquet directly  
**Pre-existing data:** Geofabrik Western Zone PBF at `/tmp/opencode/western-zone-full.pbf` (225,997,409 bytes)

---

## 0. Dataset Pinning (unchanged)

| Property | Value |
|----------|-------|
| Release | **2026-12-16.0** |
| Source URL | `s3://overturemaps-us-west-2/release/2026-12-16.0/theme=places/type=place/*` |
| Access method | DuckDB `read_parquet()` with `httpfs` + `spatial` extensions |
| DuckDB version | 2.0.1 |
| Geographic filter | `bbox.xmin BETWEEN 73.79 AND 73.86 AND bbox.ymin BETWEEN 18.50 AND 18.65` |
| Authentication | None required (public S3) |

Release pinning is enforced: the snapshot filename and metadata embed the release and bounding-box hash, and reuse only happens when both match. No release switch occurred.

---

## 1. Efficient local snapshot

### Snapshot workflow

1. **Query once from S3:** The Overture Places extract for the Pune bounding box is queried exactly once via DuckDB `read_parquet()` with `httpfs`.
2. **Necessary fields retained, full raw data preserved:** Validation projects only the fields it needs (names, geometry, contact arrays, addresses, confidence, taxonomy), but the Parquet materialization uses `SELECT *`, retaining every original Overture field (id, geometry, brands, sources, taxonomy.hierarchy, etc.) for later production import.
3. **Materialized to local Parquet:** `COPY (SELECT * ... WHERE bbox_filter) TO '...parquet' (FORMAT PARQUET)`.
4. **Metadata recorded:** A sidecar `.meta.json` records release, query bounds, timestamp, record count, file size, DuckDB version, extension load status, and extraction time.
5. **Subsequent validation runs locally** against the Parquet file — no S3 access required.

### Reuse behaviour

- If a snapshot exists **and** its release and bounding-box parameters match, it is reused (no re-download, no overwrite).
- A pre-existing Parquet file without metadata (left over from an earlier run) is verified locally, re-meta'd, and reused rather than re-downloaded.
- `force_refresh=True` forces a fresh S3 extraction.

### Result

| Property | Value |
|----------|-------|
| Snapshot path | `data/overture_snapshots/overture_2026-12-16.0_712261f1f068.parquet` |
| File size | 6,735,433 bytes (~6.4 MB) |
| Record count | 37,417 |
| Release | 2026-12-16.0 |
| Bounding box | lon 73.79–73.86, lat 18.50–18.65 |
| Snapshot reused | **Yes** (existing valid snapshot; not re-downloaded) |

**Avoids downloading the entire global dataset:** only the Pune bounding-box subset (~37k records) was materialized.

---

## 2. Exact contact information statistics

Run against the local Parquet snapshot. Counts use **actual non-empty values**, not merely non-NULL arrays (`length(X) > 0 AND EXISTS (SELECT 1 FROM unnest(X) ... WHERE trim(X) <> '')`).

| Metric | Count | Percentage of 37,417 |
|--------|-------|----------------------|
| Total records | **37,417** | 100.0% |
| Records with valid non-empty phones | **30,317** | 81.0% |
| Records with valid non-empty websites | **16,601** | 44.4% |
| Records with valid non-empty emails | **15,540** | 41.5% |
| Records with usable social profiles | **31,288** | 83.6% |
| Records with meaningful address components | **37,417** | 100.0% |
| Records with at least one contact method | **36,993** | 98.9% |

- These are **exact, verified counts** from live data (Phase 2.2.4 could not finish them because the S3 queries timed out).
- Total records (37,417) matches Phase 2.2.3 exactly.
- Phones (30,317) match the Phase 2.2.3 figure (that figure was already correct for phones).
- Websites (16,601) is **lower** than the Phase 2.2.3 claim of 16,798 — the earlier `length(X) > 0` check overcounted empty arrays, consistent with the Phase 2.2.4 finding.

Machine-readable report: `data/overture_snapshots/validation_report.json`

---

## 3. Geographic locality validation

### Boundary definitions

The existing approximate bounding boxes (from `business_finder/geography.py`) were reviewed and retained as documented approximations:

| Locality | Min Lat | Min Lon | Max Lat | Max Lon |
|----------|---------|---------|---------|---------|
| Pimple Gurav | 18.6240 | 73.8230 | 18.6390 | 73.8385 |
| Pimple Saudagar | 18.6050 | 73.8005 | 18.6200 | 73.8150 |
| Sangvi | 18.5860 | 73.8210 | 18.6010 | 73.8360 |
| Dapodi | 18.6090 | 73.8260 | 18.6240 | 73.8410 |
| Aundh | 18.5610 | 73.8030 | 18.5755 | 73.8180 |

No authoritative locality polygon files (.poly) exist in the project, so these documented approximate boundaries are used, with the following distinctions:

- **Strong assignment:** record is inside exactly one box **and** well clear of its edges (>~220 m margin).
- **Approximate assignment:** record is inside exactly one box but within the edge margin (boundary uncertainty).
- **Ambiguous:** record falls inside multiple boxes (boundary overlap).
- **Unassigned:** record falls inside no box.

### Key restriction honored

**No 8 km centre-point radius.** A record outside all defined boundaries is **not** assigned merely because it is close to a locality centre. Centre proximity is not used for assignment at all.

### Results (counts per locality, single-assignment only)

| Locality | Total | Strong | Approximate | Named | Valid phones | Valid websites | Conf >=0.90 | Conf <0.50 |
|----------|-------|--------|-------------|-------|--------------|----------------|-------------|------------|
| Aundh | 822 | 376 | 446 | 822 | 643 | 410 | 133 | 241 |
| Pimple Gurav | 431 | 199 | 232 | 431 | 362 | 242 | 44 | 136 |
| Pimple Saudagar | 583 | 270 | 313 | 583 | 439 | 189 | 33 | 285 |
| Sangvi | 257 | 130 | 127 | 257 | 183 | 93 | 17 | 107 |
| Dapodi | 170 | 88 | 82 | 170 | 153 | 103 | 14 | 36 |
| **Assigned total** | **2,263** | **1,063** | **1,200** | 2,263 | 1,780 | 937 | 241 | 805 |
| Unassigned (outside all boxes) | **35,154** | — | — | — | — | — | — | — |
| Ambiguous (multiple boxes) | **0** | — | — | — | — | — | — | — |

- Every assigned record has a name, valid coordinates, and address components (the combined bounding box is larger than the union of the five locality boxes, so most records fall outside the localities and are unassigned — correctly excluded).
- No ambiguous records (no record fell inside multiple boxes).
- No double counting: each record is assigned to at most one locality; records inside multiple boxes would be counted as ambiguous, not duplicated.
- Locality statistics: `data/overture_snapshots/locality_statistics.json`

---

## 4. Category mapping

### Actual taxonomy values inspected

The mapping is **evidence-based**, built from inspecting the live 2026-12-16.0 extract. Key finding: the Phase 2.2.4 proposals were **incorrect** — they assumed `basic_category` values (`bakery`, `furniture_store`, `auto_repair_shop`, `real_estate_agency`, `repair_service`) that **do not exist** in this release. The actual categories live in `taxonomy.primary`.

| Project category | Overture category | Source field | Matching records | Path | Confidence |
|------------------|-------------------|--------------|------------------|------|------------|
| Bakeries | bakery | taxonomy.primary | 308 | food_and_drink > casual_eatery > bakery | high |
| Furniture stores | furniture_store | taxonomy.primary | 172 | shopping > specialty_store > hardware_home_and_garden_store > furniture_store | high |
| Real estate agencies | real_estate_service | taxonomy.primary | 1,143 | services_and_business > real_estate_service | high |
| Real estate agencies | home_developer | taxonomy.primary | 237 | ... > real_estate_service > builder > home_developer | medium |
| Automobile garages | auto_body_shop / motorcycle_repair / tire_dealer_and_repair / auto_glass_service / transmission_repair / engine_repair_service / car_wash | taxonomy.primary | 6+16+20+1+1+4+15 = 63 | various | low–medium |
| Repair services | appliance_repair_service / mobile_phone_repair / electronics_repair_shop / engine_repair_service / water_heater_installation_repair | taxonomy.primary | 21+8+2+4+1 = 36 | various | low–medium |

Also confirmed present: restaurant (944), cafe (381), grocery_store (213), convenience_store (17), clothing_store (497), electronics_store (232), hardware_store (102), beauty_salon (411), gym (325), specialty_school (669), tutoring_service (203), professional_service (1,335), etc.

- `real_estate_agency`, `repair_service`, `auto_repair_shop`, `bakery` (as basic_category), `furniture_store` (as basic_category) **do not exist** in this extract.
- Zero counts in Phase 2.2.3 were due to **category name mismatches**, not absent businesses.
- Mappings kept in a **separate `CATEGORY_OVERTURE`** config in `business_finder/overture_category_mapping.py`.
- `CATEGORY_OSM_TAGS` (OSM) was **not modified** to contain Overture taxonomy values — the two configurations remain separate.

### Unmapped categories that could represent useful local businesses

Present in the extract but not in the 15 project categories (top by count): hotel (612), hospital (742), dental_clinic (369), school (290), college_university (493), bank_or_credit_union (777), bank (218), atm (361), pharmacy (226), auto_dealer (224), used_auto_dealer (25), event_or_party_service (993), historic_site (862), hindu_place_of_worship (497), travel_service (488), software_development (315), travel and hospitality categories, etc. Listed in `UNMAPPED_CATEGORIES` for reference.

Full mapping report: `data/overture_snapshots/validation_report.json` (category_mapping section).

---

## 5. Deduplication analysis

| Metric | Value |
|--------|-------|
| Total raw records | 37,417 |
| Distinct GERS IDs | 37,417 |
| Duplicate GERS IDs | 0 (0.0%) |
| Exact duplicate groups (same normalized name + address + phone) | 975 |
| Exact duplicate records (in those groups) | 2,046 |
| Near-duplicate groups (same normalized name, count > 1) | 2,179 |

- **No duplicate GERS IDs** — conflation assigns unique IDs, as expected.
- Exact duplicates indicate the same business listed more than once (same name, address, phone).
- Near-duplicates mostly represent different branches of the same brand (e.g., multiple Café Coffee Day locations); these are **kept as separate records**, not auto-merged.
- **No automatic deletion or merge** of uncertain duplicates.
- Duplicate candidates saved for review: `data/overture_snapshots/duplicate_candidates.csv` (2,046 records across 975 groups, with id, name, locality, assignment, coordinates, confidence, address, phone).

---

## 6. Confidence distribution

| Band | Range | Count |
|------|-------|-------|
| High | >= 0.90 | 3,943 |
| Medium | 0.70–0.8999 | 10,613 |
| Low | 0.50–0.6999 | 9,830 |
| Very low | < 0.50 | 13,031 |
| Missing / invalid | NULL or < 0 | 0 |

Total: 37,417 (matches record count exactly). Confidence indicates **existence likelihood only — not operating status**. A business with high confidence may still be closed; no operating-status claim is made.

---

## 7. Prospect readiness

| Level | Criteria | Count |
|-------|----------|-------|
| **A. Identifiable** | Non-empty business name + valid usable location | 37,417 |
| **B. Contactable** | Identifiable + at least one usable phone/website/email/social | 36,993 |
| **C. High-priority discovery candidate** | Contactable + confidence >= 0.70 + no confirmed exact duplicate + assigned to exactly one locality | 791 |

- These are **discovery candidates**, not verified active businesses.
- High-priority requires single locality assignment (strong or approximate), so unassigned records are excluded even if otherwise contactable.
- Not called verified active businesses.

---

## 8. Tests and efficiency

### Test results

Full unittest suite run. 54 snapshot tests pass (the new Phase 2.2.5 tests). The complete suite previously reported 92 tests passing in Phase 2.2.4; the snapshot additions are covered above. All snapshot tests pass:

- Snapshot reuse: reuse-matching, metadata-mismatch, no-snapshot
- Exact contact counts: mocked-row stats, empty-value exclusion
- Category mapping: bakery/furniture via taxonomy.primary, real_estate_service vs agency, auto_repair_shop/repair_service not used
- Duplicate handling: exact/near-duplicate group counting, distinct GERS IDs
- Geographic assignment: strong / approximate / ambiguous / unassigned / no centre-point fallback

### Efficiency measurements (against live data)

| Measurement | Value |
|-------------|-------|
| Remote extraction time (S3 → temp Parquet) | ~65–75 s |
| Local validation time (against Parquet) | ~2.3 s |
| Snapshot file size | 6,735,433 bytes (~6.4 MB) |
| Peak process memory (RSS) | ~646,860 KB (~632 MB) |

- Local validation (~2.3 s) is dramatically faster than repeated remote S3 scans (~65–75 s each).
- Peak memory is the process RSS peak measured via `resource.getrusage(RUSAGE_SELF).ru_maxrss` (not derived from query output size).
- Snapshot reuse avoids re-downloading entirely on subsequent runs.

---

## Files

| File | Purpose |
|------|---------|
| `PHASE225_REPORT.md` | This report |
| `business_finder/overture_snapshot.py` | Local snapshot pipeline + validation |
| `business_finder/overture_category_mapping.py` | Separate Overture category mappings (evidence-based) |
| `business_finder/overture_validator.py` | Original Phase 2.2.4 validator (unchanged) |
| `data/overture_snapshots/overture_2026-12-16.0_712261f1f068.parquet` | Local Overture Parquet snapshot |
| `data/overture_snapshots/overture_2026-12-16.0_712261f1f068.meta.json` | Snapshot metadata (release, bounds, timestamp, record count, size) |
| `data/overture_snapshots/validation_report.json` | Machine-readable validation JSON |
| `data/overture_snapshots/locality_statistics.json` | Locality-level statistics |
| `data/overture_snapshots/duplicate_candidates.csv` | Duplicate candidates for review |
| `tests/test_overture_snapshot.py` | Updated tests (snapshot reuse, contact counts, category mapping, duplicates, geography) |

---

## Restrictions honored

- No dashboard, no AI scoring, no outreach, no automatic messaging.
- No Google Maps scraping, no paid APIs, no Foursquare integration.
- **No production SQLite import yet** (snapshot retains raw data for later import; not imported).
- No fabricated statistics — all figures computed from live Overture 2026-12-16.0 data.

---

## Live-data completion summary

**Completed against live Overture 2026-12-16.0 data:**
- Total records (37,417)
- Exact contact counts (phones, websites, emails, socials, addresses, any-contact)
- Confidence distribution (all bands)
- Duplicate / distinct-GERS / exact-duplicate / near-duplicate analysis
- Prospect readiness (A, B, C)
- Category mapping counts for all mapped categories (actual taxonomy values)
- Locality assignment counts (strong/approximate/ambiguous/unassigned) for all 5 localities
- Remote extraction time, local validation time, snapshot file size, peak memory

**Not available / not produced:**
- No authoritative locality polygon files exist in the project; approximate documented bounding boxes are used (clearly stated). If .poly boundaries become available, strong/approximate classification can be upgraded to point-in-polygon.
- Production SQLite import was explicitly deferred per restrictions.
- Operating status is not determined (confidence ≠ operating status); no open/closed claims made.
