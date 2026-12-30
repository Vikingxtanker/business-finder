# Phase 2.5.2 — Geographic Correction and Targeted OSM Reverification

## Executive Summary

The Phase 2.5 zero-match results for Pimple Gurav, Dapodi, and Pimple Saudagar were **entirely caused by a geographic retrieval defect**, not by missing or invalid businesses. The Phase 2.5 OSM search boxes were centered ~4-5km away from the actual Overture record coordinates, placing 100% of records (1,184 out of 1,184) outside the search area.

After correcting the retrieval areas to match the actual Overture coordinate distributions, 146 records changed classification: 5 Confirmed, 15 Probable, 119 additional Manual Review, and 3 Potential Duplicates were newly identified. The remaining 1,037 records still lack sufficiently close OSM matches, reflecting sparse OSM coverage in these localities rather than a data defect.

---

## Question-by-Question Answers

### 1. Were the original Overture coordinates correctly located within their intended localities?

**Yes.** Analysis of all 1,184 target records confirms their coordinates fall squarely within their named localities:

| Locality | Latitude range | Longitude range | Coordinate centroid |
|----------|---------------|-----------------|---------------------|
| Pimple Gurav | 18.6240–18.6389 | 73.8230–73.8385 | 18.6322, 73.8329 |
| Dapodi | 18.6100–18.6240 | 73.8260–73.8410 | 18.6211, 73.8345 |
| Pimple Saudagar | 18.6053–18.6200 | 73.8005–73.8148 | 18.6157, 73.8033 |

All 1,184 records have valid coordinates (0 missing/invalid). The coordinates are consistent with the geographic locations of these Pune localities.

### 2. Did the corrected OSM retrieval areas cover all 1,184 records?

**Yes.** The corrected retrieval boxes were built directly from the observed Overture coordinate distributions with a ~300m buffer:

| Locality | Retrieval box (lat_min, lon_min, lat_max, lon_max) | Overture records | Valid coords | Records inside box | OSM businesses retrieved |
|----------|---------------------------------------------------|-----------------|--------------|-------------------|-------------------------|
| Pimple Gurav | 18.6210, 73.8200, 18.6420, 73.8415 | 431 | 431 | 431 (100%) | 33 |
| Dapodi | 18.6070, 73.8230, 18.6270, 73.8440 | 170 | 170 | 170 (100%) | 15 |
| Pimple Saudagar | 18.6020, 73.7975, 18.6230, 73.8180 | 583 | 583 | 583 (100%) | 583 (100%) | 42 |

**Coverage is complete.** Every record with valid coordinates falls inside its retrieval box.

### 3. How many additional plausible matches were found?

| Classification | Before (Phase 2.5) | After (Phase 2.5.2) | Change |
|---------------|-------------------|-------------------|--------|
| Confirmed | 0 | 5 | +5 |
| Probable | 0 | 15 | +15 |
| Needs manual verification | 5 | 124 | +119 |
| Potential duplicate | 0 | 3 | +3 |
| Could not verify | 1,179 | 1,037 | −142 |

**144 records** moved from "Could not verify" to a classified status. **146 total** classifications changed (including 2 records that changed between non-"Could not verify" categories).

### 4. How many records are now Confirmed, Probable, Manual Review, and Could Not Verify?

| Classification | Count | Percentage (of 1,184) |
|---------------|-------|----------------------|
| Confirmed | 5 | 0.4% |
| Probable | 15 | 1.3% |
| Needs manual verification | 124 | 10.5% |
| Potential duplicate | 3 | 0.3% |
| Could not verify | 1,037 | 87.6% |

By locality:

| Locality | Total | Confirmed | Probable | Manual Review | Potential Duplicate | Could Not Verify |
|----------|-------|-----------|----------|---------------|---------------------|------------------|
| Pimple Gurav | 431 | 3 | 9 | 49 | 1 | 369 |
| Dapodi | 170 | 0 | 0 | 13 | 0 | 157 |
| Pimple Saudagar | 583 | 2 | 6 | 62 | 2 | 511 |

### 5. Did the geographic defect explain the previous zero-match results?

**Yes, completely.** The previous Phase 2.5 OSM search boxes were:

| Locality | Previous box center | Actual Overture centroid | Offset |
|----------|--------------------|-------------------------|--------|
| Pimple Gurav | 18.5893, 73.8128 | 18.6322, 73.8329 | ~4.7 km |
| Dapodi | 18.5788, 73.8263 | 18.6211, 73.8345 | ~4.8 km |
| Pimple Saudagar | 18.5980, 73.7980 | 18.6157, 73.8033 | ~2.1 km |

0 of 431 Pimple Gurav, 0 of 170 Dapodi, and 0 of 583 Pimple Saudagar records were inside the previous boxes. The geographic defect fully explains the zero-match results.

### 6. Are there remaining coordinate or retrieval problems?

**Yes, two remain:**

1. **Sparse OSM coverage.** Only 90 OSM businesses were retrieved across all three localities (33 + 15 + 42), compared to 1,184 Overture records. This is an OSM data sparsity problem, not a retrieval defect. 1,037 records (87.6%) still cannot be verified because no OSM business exists close enough to match.

2. **Retrieval boxes derive from Overture coordinates.** The corrected boxes assume Overture coordinates are correct. Step 1 confirmed they appear geographically consistent with their localities, but this assumption has not been independently validated against a map source. If some Overture coordinates are systematically offset, those records would remain unverifiable even with perfect retrieval coverage.

---

## Confirmed Matches (5)

| Overture name | Locality | OSM match | Distance | Name similarity |
|---------------|----------|-----------|----------|-----------------|
| HDFC Bank | Pimple Gurav | HDFC BANK | 39m | 1.00 |
| Kunal Wine Mart | Pimple Gurav | Kunal Wine Mart | 6m | 1.00 |
| Singh Kebab | Pimple Gurav | Singh kebab | 11m | 1.00 |
| Amrut hospital | Pimple Saudagar | Amrut Hospital | 15m | 1.00 |
| Singapur Stores | Pimple Saudagar | Singapur Stores | 4m | 1.00 |

All five confirmed matches have exact or near-exact name similarity (≥1.00 after normalization) and are within 39m of their Overture coordinates.

---

## Notable Probable Matches

| Overture name | Locality | OSM match | Distance | Name similarity |
|---------------|----------|-----------|----------|-----------------|
| Hotel Mayur Misal | Pimple Gurav | Mayur Misal | 5m | 0.79 |
| LPs Biryani House | Pimple Gurav | Naaz biryani house | 33m | 0.80 |
| Jaihind Primary School | Pimple Saudagar | Jaihind High School | 24m | 0.78 |
| Mahalaxmi Mariaai Mata Mandir | Pimple Saudagar | MAHALAXMI MANDIR | 3m | 0.71 |
| Dr. D. Y. Patil Dental College & Hospital | Pimple Gurav | Dr. D. Y. Patil Medical College and Hospital | 159m | 0.86 |

---

## Suspicious Matches Requiring Review

| Overture name | Locality | OSM match | Distance | Name similarity | Concern |
|---------------|----------|-----------|----------|-----------------|---------|
| HDFC Bank ATM | Pimple Gurav | HDFC Bank | 1,854m | 0.82 | Classified as "Potential duplicate" but 1.85km away — likely a different branch |
| Suryoday Park | Pimple Saudagar | Sant Tukaram Park | 2,117m | 0.60 | 2.1km distance, moderate similarity only |
| Aamya Vihar | Pimple Saudagar | Aman KIA | 2,242m | 0.63 | 2.2km distance, different name root |

These three "Potential duplicate" classifications are based on the duplicate detection rule (multiple nearby OSM matches with similar names), but the distances exceed 1km, suggesting they may be distinct entities rather than duplicates. Manual review is recommended.

---

## Data Sources

- **Primary dataset:** Overture Maps Places (release 2026-12-16.0), stored read-only in `data/businesses.db`
- **Verification source:** OpenStreetMap (Overpass API), ODbL licensed — © OpenStreetMap contributors
- **No Google Places data was used** for this reverification

---

## Output Files

| File | Description |
|------|-------------|
| `phase_reports/phase252/PHASE252_GEOGRAPHIC_CORRECTION_REPORT.md` | This report |
| `phase_reports/phase252/targeted_reverification_results.csv` | Per-record results for all 1,184 target records |
| `phase_reports/phase252/locality_coverage_report.csv` | Retrieval coverage statistics by locality |
| `phase_reports/phase252/before_after_comparison.csv` | 146 records whose classification changed |

---

## Restrictions Honored

- ✅ `data/businesses.db` treated as read-only — no records modified (2,268 total: 2,263 Overture + 5 Google Places)
- ✅ All Phase 2.5 and 2.5.1 files preserved unchanged
- ✅ No Google Places bulk verification
- ✅ Name-matching thresholds, category mappings, and duplicate detection logic unchanged from Phase 2.5
- ✅ No invented matches or classifications based solely on proximity
- ✅ Output written to new `phase_reports/phase252/` directory — Phase 2.5 files not overwritten

---

## Recommended Next Step

The geographic defect is resolved. The remaining 1,037 unverified records reflect genuine OSM data sparsity in these localities. Recommended actions:

1. **Manual review of 124 "Needs manual verification" records** — moderate OSM name matches needing human confirmation
2. **Review 3 "Potential duplicate" records** — particularly the three flagged above with >1km distances
3. **Consider Google Places for targeted spot checks** — using the existing Phase 2.4 live search for individual high-priority records, respecting API quota limits
4. **No further bulk OSM retrieval** — coverage is already complete; additional searches would not materially improve results