# Phase 2.2.6 — Production Overture Integration

**Date:** 2026-12-28  
**Scope:** Import validated Overture Maps Places records into the existing SQLite database  
**Snapshot used:** `data/overture_snapshots/overture_2026-12-16.0_712261f1f068.parquet`  
**Release:** 2026-12-16.0 (pinned; not switched)  
**Database:** `data/businesses.db` (existing schema preserved; no OSM records touched)

---

## Objective

Integrate validated Overture Maps Places records into the existing SQLite database without losing source provenance, corrupting existing OSM records, or introducing duplicate businesses.

Records were imported **only from the existing local snapshot** — no Overture data was re-downloaded.

---

## 1. Database architecture

### Existing schema preserved

The `businesses` table schema is backward compatible. New columns were added via an idempotent migration (`migrate_database()`, run on every `BusinessStore` open):

| Column | Purpose |
|--------|---------|
| `emails` | JSON array text (Overture contact emails) |
| `source_record_id` | Source-specific record ID (GERS ID for Overture) |
| `overture_gers_id` | Overture GERS ID (primary Overture identity) |
| `overture_release` | Dataset release (2026-12-16.0) |
| `overture_basic_category` | Overture basic_category |
| `overture_taxonomy` | JSON — full Overture taxonomy (primary + hierarchy) |
| `overture_confidence` | Original confidence score |
| `operating_status` | Default `unknown`; never invented |
| `has_phone` / `has_website` / `has_email` / `has_social` | Normalized contact availability |
| `address_complete` | Whether meaningful address components exist |
| `confidence_band` | high / medium / low / very_low / missing |
| `locality_assignment` | strong | approximate | unassigned |
| `locality_method` | bounding_box |
| `exact_dup_key` | Normalized name\|address\|phone for duplicate review |
| `duplicate_candidate` | Flagged for review (not merged) |
| `duplicate_resolution` | Recorded when a duplicate is confirmed |
| `import_batch_id` | Import batch identifier |

A new companion table `businesses_overture_meta` holds Overture-specific metadata indexed by `overture_gers_id`, `source_record_id`, and `import_batch_id`.

Every Overture record retains:
- Source name (`Overture Maps`)
- Source record ID (`overture:<gers_id>`)
- Overture GERS ID, release, taxonomy, confidence
- Original contact information (phones, websites, emails, socials)
- Original address information
- Full original `raw_data`

OSM and Overture records remain independently identifiable (separate `dedup_key` strategies).

### Dedup key strategy

- **Overture records:** `source_name:source_record_id` → `Overture Maps:overture:<gers_id>`. Every source record is independently identifiable; re-importing the same GERS ID updates rather than duplicating.
- **OSM records:** historical `name|address|phone` key (unchanged behavior).

Identical business names from different sources are **not** assumed to be the same business.

---

## 2. Import scope

Imported only records assigned to the five target localities (strong or approximate assignment):

| Locality | Imported | Strong | Approximate |
|----------|----------|--------|-------------|
| Aundh | 822 | 376 | 446 |
| Pimple Gurav | 431 | 199 | 232 |
| Pimple Saudagar | 583 | 270 | 313 |
| Sangvi | 257 | 130 | 127 |
| Dapodi | 170 | 88 | 82 |
| **Total** | **2,263** | **1,063** | **1,200** |

- Assignment method (`bounding_box`) and locality name are preserved per record.
- **Unassigned records (35,154) were NOT imported** — they remain available in the Parquet snapshot for future expansion.
- Ambiguous records: 0.

---

## 3. Category mapping

Used `CATEGORY_OVERTURE` from `business_finder/overture_category_mapping.py` (evidence-based, from Phase 2.2.5). `CATEGORY_OSM_TAGS` was **not** modified — the two configurations remain separate.

| Project category | Imported records | Example Overture categories |
|------------------|------------------|------------------------------|
| Professional services | 143 | professional_service, corporate_or_business_office |
| Clothing stores | 111 | clothing_store, fashion_and_apparel_store |
| Restaurants and cafes | 101 | restaurant, cafe, fast_food_restaurant, casual_eatery |
| Real estate agencies | 80 | real_estate_service, home_developer |
| Salons and beauty parlours | 54 | beauty_salon, hair_salon, spa |
| Electronics shops | 45 | electronics_store, computer_store, mobile_phone_store |
| Coaching classes | 36 | specialty_school, tutoring_service, language_school |
| Gyms | 22 | gym |
| Hardware stores | 17 | hardware_store, home_improvement_store |
| Automobile garages | 9 | auto_body_shop, motorcycle_repair, tire_dealer_and_repair |
| Retail shops | 8 | department_store, gift_shop, florist |
| Repair services | 7 | appliance_repair_service, mobile_phone_repair |
| Furniture stores | 4 | furniture_store |
| Grocery stores | 12 | grocery_store, convenience_store |
| Bakeries | — | mapped but none in the assigned localities |
| **Unmapped** | **1,614** | historic_site, automotive_service, bank_or_credit_union, event_or_party_service, real_estate_service, etc. |

- The original Overture taxonomy is preserved even when a project category is assigned (in `overture_basic_category`, `overture_taxonomy`).
- Unmapped categories **remain available as unmapped records** — they were imported with `category = 'Unmapped'`, not silently discarded. 1,614 unmapped records imported.

---

## 4. Data quality

Original contact values preserved; normalized versions calculated for searching and duplicate detection:

| Quality flag | Imported records |
|--------------|------------------|
| Has usable phone | 1,780 |
| Has usable website | 1,037 |
| Has usable email | 905 |
| Has usable social profile | 1,861 |
| Address complete | 2,263 |

Confidence band distribution:
| Band | Count |
|------|-------|
| High (>=0.90) | 241 |
| Medium (0.70–0.89) | 604 |
| Low (0.50–0.69) | 613 |
| Very low (<0.50) | 805 |
| Missing | 0 |

- Operating status defaults to **`unknown`** for all 2,263 imported records — no operating status invented.
- Low-confidence records were **not automatically excluded**; they can be filtered later.

---

## 5. Deduplication

- GERS ID is the primary Overture source identity (distinct GERS IDs = 37,417 in snapshot; 0 duplicate GERS IDs).
- Overture and OSM records are **never** merged.
- Separate branches of the same brand are **kept as separate records** (different GERS IDs).
- Exact-duplicate candidates (same normalized name\|address\|phone) are **flagged for review, not merged or deleted**.

| Metric | Value |
|--------|-------|
| Exact-duplicate candidate records flagged | 20 |
| Records deleted | 0 |
| Records merged | 0 |

If a duplicate is confirmed later, the resolution is recorded in `duplicate_resolution` rather than silently deleting source data.

---

## 6. Import safety

The importer (`business_finder/overture_importer.py`) is:

- **Idempotent** — re-importing the same GERS ID updates the existing record (verified: second run inserted 0, updated 2,263, total stayed 2,263).
- **Transactional** — all writes occur in a single explicit `BEGIN`/`COMMIT`; on failure the transaction rolls back.
- **Restartable** — safe to run multiple times.
- **Dry-run mode** — `dry_run_overture_snapshot()` reports insert/update/skip counts without writing (verified: database row count stayed 0 after dry-run).
- Reports inserted, updated, unchanged, skipped, and rejected records.

No existing database records were deleted.

---

## 7. Validation

### Comparison against Phase 2.2.5

| Metric | Phase 2.2.5 (snapshot) | Imported (database) | Match |
|--------|------------------------|---------------------|-------|
| Assigned records | 2,263 | 2,263 | ✅ |
| Strong assignments | 1,063 | 1,063 | ✅ |
| Approximate assignments | 1,200 | 1,200 | ✅ |
| Aundh | 822 | 822 | ✅ |
| Pimple Gurav | 431 | 431 | ✅ |
| Pimple Saudagar | 583 | 583 | ✅ |
| Sangvi | 257 | 257 | ✅ |
| Dapodi | 170 | 170 | ✅ |
| Confidence high | 241 | 241 | ✅ |
| Confidence medium | 604 | 604 | ✅ |
| Confidence low | 613 | 613 | ✅ |
| Confidence very_low | 805 | 805 | ✅ |
| Has phone | 1,780 | 1,780 | ✅ |
| Has website | 1,037 | 1,037 | ✅ |
| Unassigned (not imported) | 35,154 | 0 imported | ✅ (correctly excluded) |
| Duplicate GERS IDs | 0 | 0 | ✅ |

**No discrepancies were found.** The database counts match Phase 2.2.5 exactly.

### Unmapped categories

1,614 unmapped records imported and available for future category-mapping expansion (not discarded).

---

## Deliverables

| # | Deliverable | File |
|---|-------------|------|
| 1 | Updated storage/import modules | `business_finder/storage.py` (schema migration + upsert), `business_finder/overture_importer.py` (import pipeline), `business_finder/models.py` (Overture provenance fields) |
| 2 | Database migration | `BusinessStore.migrate_database()` (idempotent, runs on open) |
| 3 | Tests | `tests/test_overture_importer.py` (17 tests: idempotency, provenance, transaction safety, deduplication, dry-run, integration) |
| 4 | Dry-run report | `dry_run_overture_snapshot()` — reports 2,263 would-insert, 0 updates, 35,154 skipped |
| 5 | Actual import report | `import_overture_snapshot()` / `print_import_report()` — inserted 2,263 |
| 6 | Phase report | `PHASE226_REPORT.md` (this document) |

---

## Test results

Full test suite run: **149 tests, all OK** (including the 17 new importer tests).

| Test file | Tests | Status |
|-----------|-------|--------|
| tests/test_overture_importer.py | 17 | ✅ OK |
| Full suite | 149 | ✅ OK |

---

## Restrictions honored

- No dashboard, no AI scoring, no outreach or messaging.
- No Google Maps scraping, no paid APIs, no Foursquare integration.
- No automatic business verification.
- Original snapshot **not overwritten**.
- Existing OSM records **not deleted or modified**.
- No production SQLite import before this phase — this is the first import.

---

## Final result

**Records successfully imported: 2,263** (all Overture records assigned to the five target localities).

**Does the database match the Phase 2.2.5 expected counts? Yes.** All locality, assignment, confidence-band, and contact-availability counts match Phase 2.2.5 exactly, with zero discrepancies.

- Imported: 2,263 (inserted 2,263, updated 0 on first run)
- Skipped (unassigned, correctly excluded): 35,154
- Rejected: 0
- Duplicate candidates flagged for review: 20 (not merged, not deleted)
- OSM records in database: unchanged (0 existing)
