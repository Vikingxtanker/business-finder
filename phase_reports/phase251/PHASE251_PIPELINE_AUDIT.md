# Phase 2.5.1 — Verification Pipeline Quality Audit

## Executive Summary

The Phase 2.5 Overture-to-OSM verification results are **partially trustworthy but significantly compromised by a critical geographic coordinate mismatch**. The overall verification rate of 2.1% (27 Confirmed + 20 Probable out of 2,263) is primarily driven by a **bounding box alignment defect** that caused zero matches for Pimple Gurav, Dapodi, and Pimple Saudagar, combined with sparse OSM coverage in Pune localities and an overly permissive name-similarity threshold generating false-positive candidate matches.

**Bottom line:** Phase 2.5 classifications for Aundh and Sangvi are directionally useful but incomplete. Classifications for Pimple Gurav, Dapodi, and Pimple Saudagar (1,184 records, 52% of the dataset) are **not reliable** due to the geographic mismatch defect. No classifications should be accepted as final without correction.

---

## 1. OSM Retrieval Coverage Audit

### Queries attempted

| Locality | Query attempted | Query successful | OSM elements retrieved | Named OSM businesses |
|----------|----------------|------------------|----------------------|---------------------|
| Aundh | Yes | Yes | ~80+ | 80 |
| Pimple Gurav | Yes | Yes | ~19+ | 19 |
| Pimple Saudagar | Yes | Yes | ~101+ | 101 |
| Sangvi | Yes | Yes | ~17+ | 17 |
| Dapodi | Yes | Yes | ~24+ | 24 |

All five Overpass queries succeeded. No failures, timeouts, or partial completions were recorded. Every locality was covered.

### Bounding boxes used

| Locality | OSM search box (lat_min, lon_min, lat_max, lon_max) |
|----------|---------------------------------------------------|
| Aundh | 18.5625, 73.8040, 18.5740, 73.8170 |
| Pimple Gurav | 18.5835, 73.8065, 18.5950, 73.8190 |
| Pimple Saudagar | 18.5920, 73.7915, 18.6040, 73.8045 |
| Sangvi | 18.5875, 73.8220, 18.5995, 73.8345 |
| Dapodi | 18.5730, 73.8200, 18.5845, 73.8325 |

### Key finding: Geographic box mismatch

The OSM search boxes are centered on the **Phase 2.4.3 corrected coordinates**, but the Overture records in `data/businesses.db` still contain their **original coordinates** from the Overture raw_data bboxes (pre-correction).

| Locality | Overture records inside OSM box | Outside box | % outside |
|----------|-------------------------------|-------------|-----------|
| Pimple Gurav | 0 | 431 | 100% |
| Dapodi | 0 | 170 | 100% |
| Pimple Saudagar | 0 | 583 | 100% |
| Sangvi | 171 | 86 | 33% |
| Aundh | 491 | 331 | 40% |

**Root cause:** Phase 2.4.3 corrected `LOCALITY_COORDINATES` in `config.py` but did not update the Overture records' stored coordinates in the database. The Phase 2.5 verification uses OSM search boxes centered on the corrected coordinates, then matches each Overture record against OSM businesses using the Overture record's original (pre-correction) coordinates. For Pimple Gurav, Dapodi, and Pimple Saudagar, every Overture record's coordinate falls outside the OSM search box, producing distances of 4–6 km to any OSM business — far beyond the 1 km verification threshold.

**Result:** All 431 Pimple Gurav, all 170 Dapodi, and all 583 Pimple Saudagar records are classified "Could not verify" despite OSM businesses existing in those areas.

---

## 2. Geographic Matching Audit

### Coordinate systems

Both Overture raw_data bboxes and OSM node/way coordinates use WGS84 (latitude/longitude in degrees). No coordinate system mismatch.

### Distance calculation

The haversine formula is correctly implemented. Verified against confirmed matches:
- McDonald's: reported 3 m, visually plausible
- Shoppers Stop: reported 75 m and 36 m (two separate Overture records matching the same OSM node), plausible
- Saltwater: reported 19 m, plausible

### Threshold implementation

| Threshold | Documented | Implemented | Status |
|-----------|-----------|-------------|--------|
| Confirmed: distance < 100–200 m | `< 100` or `< 200` depending on name sim | `< 100` (criterion 1) or `< 200` (criterion 2) | Minor inconsistency in docs vs code |
| Probable: distance < 500 m | `< 500` | `< 500` | Correct |
| Manual review: distance < 1 km | `< 1000` | `< 1000` | Correct |
| Could not verify: distance > 1 km | `> 1000` | `> 1000` | Correct |

### Distance distribution of all OSM matches

| Distance bucket | Count |
|-----------------|-------|
| Within 100 m | 177 |
| Within 200 m | 270 |
| Within 500 m | 695 |
| Within 1 km | 851 |
| Over 1 km | 1,115 |

Maximum distance: 6,507 m. 1,115 of 1,966 matches (57%) are beyond 1 km — these are correctly classified as "Could not verify" due to excessive distance.

### Boundary exclusion

For Aundh and Sangvi, a substantial fraction of Overture records (40% and 33% respectively) have coordinates outside the OSM search box. These records can still match OSM businesses found within the box, but at distances typically exceeding 1 km, causing them to be classified "Could not verify."

---

## 3. Name Matching Audit

### Normalization logic

`_normalize_name()` lowercases, strips punctuation, and removes common business suffixes (ltd, limited, pvt, private, llp, llc, inc, corp, corporation, co). It does **not** handle:
- Token order differences ("Bank of India" vs "India Bank")
- Abbreviations ("St." vs "Street", "Rd" vs "Road")
- Transliteration variants (Hindi/Marathi names rendered differently in English)
- Generic name disambiguation

### Name similarity threshold: 0.4 (too permissive)

The matching loop skips candidates with name similarity < 0.4. This admits many clearly wrong matches:

| Overture name | Matched OSM name | Distance | Similarity | Assessment |
|---------------|-----------------|----------|------------|------------|
| Visava Heights | Irani Chai | 485 m | 0.42 | False positive — unrelated businesses |
| Head To Toes Salon | Shoppers Stop | 256 m | 0.45 | False positive — unrelated businesses |
| Care It Detailerz | Ankura Hospital | 473 m | 0.44 | False positive — unrelated businesses |
| Kothari Endoscopy Centre | Kotak Mahindra Bank | 483 m | 0.42 | False positive — unrelated businesses |
| Stinger Golf Club | Spicer Highschool | 1,232 m | 0.47 | False positive — wrong category + far |

1,652 records had low-similarity (0.40–0.60) matches that were considered and rejected. These false positives create noise and could mislead reviewers.

### False negatives

No analysis was done to detect legitimate matches missed because name similarity fell below 0.4. Short Overture names or names with significant spelling variations against OSM could be missed entirely.

### Good name match, category mismatch

Zero records had name similarity ≥ 0.80 with a category mismatch. This suggests the category matching is not causing false rejections for high-similarity matches.

---

## 4. Classification Consistency Audit

Every record's classification was checked against the documented thresholds. No misclassifications were found — all classifications correctly follow the thresholds **given the data available**.

However, the thresholds themselves interact badly with the geographic defect:

| Classification | Count | Reliable? | Reason |
|---------------|-------|-----------|--------|
| Confirmed | 27 | Yes (mostly Aundh) | High bar (sim ≥ 0.85, dist < 100–200 m, category match) |
| Probable | 20 | Yes (mostly Aundh) | Good bar (sim ≥ 0.70, dist < 500 m, category/address) |
| Needs manual verification | 191 | Partially | Aundh/Sangvi records are reviewable; Pimple Gurav/Dapodi/Pimple Saudagar records have no valid OSM candidates due to box mismatch |
| Could not verify | 2,025 | No for 3 localities | 1,184 records from Pimple Gurav/Dapodi/Pimple Saudagar failed due to box mismatch, not data absence |

### Duplicate detection failure

Phase 2.5 reported **0 potential duplicates**, but the database contains 15 duplicate name groups within the same locality:

| Locality | Name | Count |
|----------|------|-------|
| Aundh | Math Tuition Classes Cuemath | 4 |
| Aundh | Axis Bank ATM | 3 |
| Aundh | HDFC Bank | 3 |
| Pimple Gurav | Axis Bank ATM | 3 |
| Pimple Gurav | HDFC Bank ATM | 3 |
| Aundh | HDFC Bank ATM | 2 |
| Aundh | Axis Bank | 2 |
| ...and 9 more | | |

The duplicate detection logic only flags duplicates based on **OSM matches** (`num_osm_matches_nearby > 1`), not on Overture-to-Overture name/address similarity. This is a design gap — it will never detect duplicates where OSM has no matching entry.

---

## 5. Unmapped Category Analysis

### Root cause

1,614 of 2,263 records (71%) have `category = "Unmapped"`. The mapping logic only converts Overture `basic_category` values into the 15 project categories. Many Overture `basic_category` values have no mapping.

### Available Overture taxonomy fields

| Field | Values present | Notes |
|-------|---------------|-------|
| `overture_basic_category` | 30+ distinct values (see below) | Primary Overture classification |
| `overture_taxonomy` | JSON with primary + hierarchy | Richer classification data |

### Top unmapped basic_category values with deterministic mapping potential

| basic_category | Count | Suggested project category | Confidence |
|---------------|-------|---------------------------|------------|
| restaurant | 120 | Restaurants and cafes | High |
| fashion_and_apparel_store | 111 | Clothing stores | High |
| shopping | 109 | Retail shops | High |
| real_estate_service | 94 | Real estate agencies | High |
| professional_service | 77 | Professional services | High |
| corporate_or_business_office | 66 | Professional services | High |
| bank_or_credit_union | 49 | Professional services | High |
| financial_service | 48 | Professional services | High |
| personal_or_beauty_service | 41 | Salons and beauty parlours | High |
| education | 41 | Coaching classes | Medium (could be school/college) |
| home_service | 40 | Repair services | Medium |
| electronics_store | 40 | Electronics shops | High |
| hardware_home_and_garden_store | 39 | Hardware stores | High |
| specialty_school | 31 | Coaching classes | Medium |
| automotive_service | 32 | Automobile garages | High |
| atm | 25 | Professional services | Medium |
| casual_eatery | 23 | Restaurants and cafes | High |

### Categories that genuinely cannot be confidently mapped

| basic_category | Count | Reason |
|---------------|-------|--------|
| manufacturer | 131 | Too broad — could be any manufacturing sector |
| historic_site | 65 | Not a business category per se |
| hotel | 45 | No project category for hospitality/lodging |
| lodging | 30 | No project category for hospitality/lodging |
| event_or_party_service | 67 | No clear project category |
| b2b_service | 33 | Too broad |
| technical_service | 34 | Too broad |
| building_or_construction_service | 45 | Overlaps with Repair services and Professional services |
| diagnostics_imaging_or_lab_service | 25 | Healthcare-adjacent but no project category |
| None | 73 | Missing data |

Approximately 600–700 of the 1,614 unmapped records could be deterministically mapped with high confidence using the basic_category field alone.

---

## 6. Specific Defects Requiring Correction

### Defect A: Geographic coordinate / bounding box mismatch (CRITICAL)

**Description:** Phase 2.4.3 corrected `LOCALITY_COORDINATES` but the database retains original Overture coordinates. Phase 2.5 OSM search boxes are centered on corrected coordinates, causing 100% of Overture records for Pimple Gurav, Dapodi, and Pimple Saudagar to fall outside the search area.

**Impact:** 1,184 records (52% of dataset) incorrectly classified "Could not verify." Overall verification rate artificially depressed from an estimated ~4–5% to 2.1%.

**Correction proposal:** Before re-running verification, either:
1. Update the OSM search boxes to use the **original Overture coordinates** (pre-correction centers), or
2. Update the Overture records' coordinates in the database to match the corrected centers (requires write access — violates restriction), or
3. Use the `LOCALITY_CENTER_POINTS` from config.py (which were also corrected) as the box centers, and expand box size to capture all Overture record coordinates.

**Expected effect:** Pimple Gurav, Dapodi, and Pimple Saudagar verification rates should rise from 0% to levels comparable with Aundh (~3–4% confirmed + probable).

### Defect B: Name similarity threshold too permissive (HIGH)

**Description:** The 0.4 similarity threshold admits clearly wrong matches (e.g., "Visava Heights" → "Irani Chai" at 0.42 similarity).

**Impact:** 1,652 false-positive candidate matches create noise and could mislead manual reviewers.

**Correction proposal:** Raise the minimum consideration threshold from 0.4 to 0.60, and require name similarity ≥ 0.50 for "Needs manual verification" classification.

**Expected effect:** Fewer false-positive matches; cleaner manual review queue.

### Defect C: Duplicate detection logic (MEDIUM)

**Description:** Duplicate detection only considers OSM-based nearby matches, not Overture-to-Overture name/address similarity.

**Impact:** 15 duplicate name groups in Overture go undetected (0 potential duplicates reported).

**Correction proposal:** Add a pre-pass that detects Overture records with identical or near-identical normalized names and addresses within the same locality.

**Expected effect:** 15+ potential duplicate groups identified for review.

### Defect D: Unmapped category gap (MEDIUM)

**Description:** 1,614 records (71%) are unmapped because ~30 basic_category values lack project-category mappings.

**Impact:** Category-based analysis and filtering is severely limited.

**Correction proposal:** Add deterministic mappings for ~17 basic_category values with high-confidence project-category equivalents (see table in Section 5).

**Expected effect:** Unmapped count reduced from 1,614 to approximately 900–1,000.

---

## 7. Recommended Next Action (Prioritized)

| Priority | Action | Effort | Expected Impact |
|----------|--------|--------|----------------|
| 1 | Fix geographic box mismatch (Defect A) | Low | Restores verification for 1,184 records in 3 localities |
| 2 | Raise name similarity threshold to 0.60 (Defect B) | Low | Eliminates ~1,650 false-positive candidate matches |
| 3 | Add deterministic category mappings for ~17 basic_category values (Defect D) | Low | Reduces Unmapped from 1,614 to ~900–1,000 |
| 4 | Add Overture-to-Overture duplicate detection (Defect C) | Medium | Identifies 15+ duplicate groups |
| 5 | Re-run verification after Defects A–C fixed | Low | Produces reliable classification distribution |

**Smallest immediate next step:** Fix Defect A (geographic box mismatch) and re-run verification only for Pimple Gurav, Dapodi, and Pimple Saudagar. This single correction addresses 52% of the dataset's zero-match problem.

---

## 8. Data Sources and Output Preservation

- Original Phase 2.5 output files are **preserved unchanged**:
  - `phase_reports/phase25/overture_verification_results.csv`
  - `phase_reports/phase25/PHASE25_VERIFICATION_REPORT.md`
  - `phase_reports/phase25/verify_overture.py`
- Original database `data/businesses.db` is **unchanged** (2,263 Overture + 5 Google Places = 2,268 records)
- No Google Places bulk extraction was performed
- No records were modified, deleted, or reclassified

---

## Conclusion

**Are Phase 2.5 results trustworthy?** Partially. The 27 Confirmed and 20 Probable classifications (all in Aundh and Sangvi) appear reliable. The 191 "Needs manual verification" records in Aundh and Sangvi are reviewable. However, **all 1,184 records for Pimple Gurav, Dapodi, and Pimple Saudagar classified as "Could not verify" are unreliable** due to the geographic bounding box mismatch. The overall 2.1% verification rate is an artifact of this defect, not a reflection of Overture data quality.

**Recommended smallest next step:** Correct the OSM search bounding boxes to align with the actual Overture record coordinates (or expand them to cover both old and new coordinate centers), then re-run verification for the three affected localities. This alone should materially improve verification coverage without modifying the original database or using Google Places.