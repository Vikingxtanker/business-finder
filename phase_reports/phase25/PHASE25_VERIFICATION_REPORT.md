# Phase 2.5 — Overture Business Verification Report

## Overview

Independent verification of all 2,263 Overture Maps business records
in `data/businesses.db` using OpenStreetMap (ODbL) as the
independent verification source. The original database was not
modified. No Google Places data was bulk-downloaded or persisted.

**Total businesses assessed:** 2263

## Classification Summary

| Classification | Count | Percentage |
|----------------|-------|------------|
| Confirmed | 27 | 1.2% |
| Probable | 20 | 0.9% |
| Needs manual verification | 191 | 8.4% |
| Potential duplicate | 0 | 0.0% |
| Could not verify | 2025 | 89.5% |

## Classification Definitions

- **Confirmed:** Strong name match (≥85%), within 100–200m, category consistent
- **Probable:** Good name match (≥70%), within 500m, category/address consistent
- **Needs manual verification:** Moderate name match (≥50%), within 1km, needs review
- **Potential duplicate:** Multiple nearby OSM matches with similar names
- **Could not verify:** No sufficiently close OSM match found

## Locality-wise Distribution

| Locality | Total | Confirmed | Probable | Manual Review | Potential Duplicate | Could Not Verify |
|----------|-------|-----------|----------|---------------|---------------------|------------------|
| Aundh | 822 | 25 | 18 | 167 | 0 | 612 |
| Dapodi | 170 | 0 | 0 | 0 | 0 | 170 |
| Pimple Gurav | 431 | 0 | 0 | 0 | 0 | 431 |
| Pimple Saudagar | 583 | 0 | 0 | 5 | 0 | 578 |
| Sangvi | 257 | 2 | 2 | 19 | 0 | 234 |

## Category-wise Distribution

| Category | Total | Confirmed | Probable | Manual Review | Could Not Verify |
|----------|-------|-----------|----------|---------------|------------------|
| Automobile garages | 9 | 0 | 1 | 0 | 8 |
| Clothing stores | 111 | 1 | 2 | 17 | 91 |
| Coaching classes | 36 | 0 | 0 | 0 | 36 |
| Electronics shops | 45 | 0 | 0 | 1 | 44 |
| Furniture stores | 4 | 1 | 0 | 0 | 3 |
| Grocery stores | 12 | 0 | 0 | 3 | 9 |
| Gyms | 22 | 0 | 0 | 3 | 19 |
| Hardware stores | 17 | 0 | 0 | 0 | 17 |
| Professional services | 143 | 1 | 0 | 5 | 137 |
| Real estate agencies | 80 | 0 | 0 | 8 | 72 |
| Repair services | 7 | 0 | 0 | 1 | 6 |
| Restaurants and cafes | 101 | 3 | 0 | 9 | 89 |
| Retail shops | 8 | 2 | 0 | 0 | 6 |
| Salons and beauty parlours | 54 | 1 | 0 | 4 | 49 |
| Unmapped | 1614 | 18 | 17 | 140 | 1439 |

## Data Quality Problems

- Records without phone: 483
- Records without website: 1226
- Records without address: 189
- Records with 'Unmapped' category: 1614
- Records with Overture confidence < 0.3: 415

## Recommended Next Steps

1. **Manual review of 'Needs manual verification' records** — These have
   moderate OSM name matches but need human confirmation of name, address,
   and category consistency.

2. **Investigate 'Could not verify' records** — These have no close OSM
   match. They may be genuinely missing from OSM, newly opened, or
   incorrectly located in the Overture data.

3. **Resolve 'Potential duplicate' records** — Multiple Overture records
   may refer to the same physical business. Review and merge where appropriate.

4. **Improve 'Unmapped' category records** — 1,614 records lack a project
   category. Consider additional Overture taxonomy mapping.

5. **Use Google Places for targeted spot checks** — For individual records
   where verification is critical, use the existing Google Places live search
   (Phase 2.4) for one-off lookups, respecting API quota limits.

## Data Sources

- **Primary dataset:** Overture Maps Places (release 2026-12-16.0)
  - License: CDLA-Permissive-2.0
  - Stored in: `data/businesses.db` (read-only, unmodified)
- **Verification source:** OpenStreetMap (Overpass API)
  - License: ODbL (Open Data Commons Open Database License)
  - Attribution: © OpenStreetMap contributors

## Output Files

- `phase_reports/phase25/overture_verification_results.csv` —
  Per-record verification results with OSM match details
- `phase_reports/phase25/PHASE25_VERIFICATION_REPORT.md` — This report
