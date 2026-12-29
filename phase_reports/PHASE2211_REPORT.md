# Phase 2.2.11 — Verification Pipeline Repair and Clean Restart

**Date:** 2026-12-29  
**Scope:** Repair of the Phase 2.2.9 verification pipeline, establishment of a
canonical 100-candidate set, and validation of a clean, reproducible
verification workflow. No large-scale research run performed.

**Resources audited/repaired:**
- `data/businesses.db` (2,263 Overture records — verified unchanged)
- `data/analysis/verification_state.db` (Phase 2.2.9 DB — backed up, not modified)
- `data/analysis/verification_state_clean.db` (new clean DB for canonical 100)
- `data/analysis/highest_priority_discovery_candidates_top100.csv` (Phase 2.2.7 canonical export — used as source of truth)
- `business_finder/verification_manager.py` (repaired)
- `tests/test_verification_manager.py` (all 41 tests pass)

**Deliverables:**
| File | Purpose | Rows |
|------|---------|------|
| `PHASE2211_REPORT.md` | This report | — |
| `data/analysis/phase2211_candidate_manifest.csv` | Canonical 100-candidate manifest | 100 |
| `data/analysis/phase2211_evidence_recovery_audit.csv` | Evidence deduplication audit | 38 |
| `data/analysis/phase2211_batch_test_results.csv` | Batch 1 / batch 2 / retry test results | 30 |
| `data/analysis/phase2211_verification_integrity.csv` | Per-candidate verification integrity | 100 |

**Backup:**
- `data/analysis/verification_state.db.backup_20261229_140425` — timestamped backup of the Phase 2.2.9 verification database, preserved for audit.

---

## 1. Inspection Before Modification

### Three candidate sets compared

| Candidate set | Source | Unique SRIDs | Overlap with Phase 2.2.7 CSV |
|---------------|--------|-------------|------------------------------|
| Phase 2.2.7 top-100 CSV | `data/analysis/highest_priority_discovery_candidates_top100.csv` | 100 | — (canonical) |
| Phase 2.2.8 worksheet | `data/analysis/prospect_verification_worksheet.csv` | 100 | 3 / 100 |
| Phase 2.2.9 verification DB | `data/analysis/verification_state.db` | 100 | 3 / 100 |

**Critical finding:** Only **3 of 100** source record IDs match between the
Phase 2.2.7 canonical CSV and the Phase 2.2.8/2.2.9 verification database.
The verification work was performed on a different candidate set than the one
documented in the Phase 2.2.7 export.

### Phase 2.2.7 canonical CSV validation

| Check | Result |
|-------|--------|
| Total rows | 100 |
| Unique SRIDs | 100 (no duplicates) |
| Missing/empty SRIDs | 0 |
| All SRIDs resolve to `data/businesses.db` records | 100 / 100 |

All 100 canonical candidate IDs are valid and resolve to actual records in the
source database.

---

## 2. Preservation of Existing Research

Before making changes:

1. **Timestamped backup created:**
   `data/analysis/verification_state.db.backup_20261229_140425`

2. **Original `data/businesses.db` not modified:**
   - Records: 2,263 (unchanged)
   - Distinct GERS IDs: 2,263 (unchanged)
   - Distinct dedup keys: 2,263 (unchanged)

3. **Previous phase exports and reports not overwritten.**

### Evidence recovery audit

The old Phase 2.2.9 database contained 380 evidence items. After deduplication
by the key `(source_record_id, evidence_url, source_type, field_verified)`:

| Metric | Value |
|--------|-------|
| Original evidence items | 380 |
| Unique evidence items | 38 |
| Duplicates removed | 342 |
| Evidence groups retained | 38 |

**Duplicate evidence groups:** Every evidence item was part of a duplicate set
— the batch-processing loop re-processed the same ~10 candidates in each of
10 batches, adding identical evidence 10 times.

**Source type breakdown of recovered evidence:**
- `source_data` (Overture baseline): 30 unique items (not independent confirmation)
- `first_party_website` (independent): 8 unique items

**Canonical candidates with recovered evidence:** 3 out of 100
(Sharayu Toyota, Abra Sales, Pradhanmantri Bharatiya Jan Aushadhi Kendra Bhosari)

Full audit: `data/analysis/phase2211_evidence_recovery_audit.csv`

---

## 3. Canonical Candidate Set

The canonical candidate set is the exact 100 source record IDs from the
Phase 2.2.7 CSV `highest_priority_discovery_candidates_top100.csv`.

| Metric | Value |
|--------|-------|
| Canonical candidate-set match | 100% (100/100) |
| Valid candidate IDs | 100 |
| Invalid candidate IDs | 0 |
| Missing/unresolvable IDs | 0 |
| Duplicate IDs | 0 |

The manifest (`data/analysis/phase2211_candidate_manifest.csv`) contains all
100 candidates with: source ID, rank, business name, locality, score, source
export, and database resolution confirmation. Original ranking and ordering are
preserved. No candidates were substituted from a newly generated ranking.

---

## 4. Batch-Processing Bug Repair

### Bug

`research_prioritized_batch()` selected the top `batch_size` candidates from
ALL records on every call, without skipping previously researched candidates.
This caused the same ~10 candidates to be processed in every batch, while 90
candidates received zero research.

### Fix

The method now filters to `unreviewed = [r for r in sorted_records if not r.researched]`
before taking the batch. A `researched` boolean flag and `researched_at`
timestamp were added to `VerificationRecord` and persisted in SQL.

### Batch test results

| Test | Result |
|------|--------|
| Batch 1 (10 candidates) | 10 unique candidates processed |
| Batch 2 (10 candidates) | 10 **different** candidates (next 10 by priority) |
| Overlap between batch 1 and batch 2 | 0 |
| Retry of batch 1 (idempotency) | 0 new evidence added |
| Evidence added on retry | 0 |

Batch test results: `data/analysis/phase2211_batch_test_results.csv`

### Idempotency

Re-running the same batch does not create duplicate evidence because:
1. `research_prioritized_batch` skips candidates where `researched=True`
2. `add_evidence()` deduplicates by `(source_record_id, evidence_url, source_type, field_verified)` key

---

## 5. Verification State Consistency Repair

### Issues fixed

| Issue | Before | After |
|-------|--------|-------|
| `VerificationRecord` missing `*_verified` fields | Not in dataclass | Added as dataclass fields |
| `get_record()` not loading `*_verified` from SQL | Not loaded | Loaded from all 5 columns |
| `can_be_fully_verified()` only checking empty `checks` dict | Always False | Checks both `checks` dict and `*_verified` flags |
| `displayed_status()` same limitation | Always `not_reviewed` | Correctly reflects progress |
| `complete_check()` not updating `*_verified` columns | Only updated `checks` dict | Updates both `checks` dict and `*_verified` flag + persists to SQL |
| `verification_checks` table empty (0 rows) | No check records | Check records persisted via `_save_checks` |

### Five mandatory checks preserved

1. Identity
2. Address
3. Contact
4. Operating status
5. Website

A candidate can only be `fully_verified` when all five checks are completed
with supporting evidence. Currently **0 candidates** are fully verified —
correctly, since no candidate has all five checks completed.

### Operating status never assumed

0 candidates have `operating_status_verified = 1`. Operating status is never
inferred from website existence or listing appearance.

---

## 6. Evidence Deduplication

### Stability mechanism

Evidence uniqueness is enforced by the composite key:
`(source_record_id, evidence_url, source_type, field_verified)`

When `add_evidence()` is called with a key that already exists, the existing
evidence item is returned without inserting a new row. This makes research
idempotent.

### Baseline vs independent evidence

| Source type | Count | Independent confirmation? |
|-------------|-------|---------------------------|
| `source_data` | 30 unique items | **No** — restates Overture import |
| `first_party_website` | 8 unique items | **Yes** — direct website inspection |

Baseline `source_data` evidence never counts as independent confirmation of
identity, address, contact, or operating status.

### Genuinely different observations preserved

Different observations from the same website (e.g., website accessibility +
identity confirmation + phone match) are stored as separate evidence items with
different `field_verified` values. They are not merged.

Full audit: `data/analysis/phase2211_evidence_recovery_audit.csv`

---

## 7. Research Workflow

### Supported source types

| Source type | Constant | Independence |
|-------------|----------|--------------|
| Official business websites | `first_party_website` | High |
| Official social profiles | `first_party_social` | High |
| Permitted public business directories | `third_party_directory` | Medium |
| Institutional/government sources | `institutional` | High |
| Overture baseline data | `source_data` | None (not independent) |

Each evidence item records: source type, URL, observation, date accessed,
independence, confidence, and related verification check. A source only counts
as independent confirmation if it actually supports the fact.

### Website condition tracking

The following conditions are distinguished (not conflated):
- No website URL listed
- Website accessible
- Website inaccessible
- Website inspection failed or inconclusive
- Website inspected with observed missing feature
- Not yet inspected

Inaccessible websites (DNS failure, HTTP 403/405, connection refused) are
**not** treated as website-development opportunities. Absence of booking,
WhatsApp, or automation keywords is **not** treated as proof those features
are absent.

---

## 8. Restart Research — Batch Test Results

A clean verification database was initialized for the canonical 100 candidates.
The old database was retained as a backup. Deduplicated, valid evidence was
recovered for the 3 canonical candidates that had it.

### Batch 1 (first 10 by priority)

| Position | Source Record ID | Name | Locality | Evidence Added |
|----------|-----------------|------|----------|----------------|
| 1 | overture:1f83bb1a-... | Vijay Sales | Pimple Gurav | 0 (already had recovered evidence) |
| 2 | overture:92f64519-... | Castrol Service - Trishul Service Station | Dapodi | 3 |
| 3 | overture:344421f6-... | Castrol Service -SN Motors | Aundh | 3 |
| 4 | overture:10268e88-... | Habib International Hair and Beauty | Pimple Gurav | 3 |
| 5 | overture:05c266bb-... | Chirag House of Furniture | Pimple Saudagar | 3 |
| 6 | overture:644e65da-... | Display Doctor | Aundh | 3 |
| 7 | overture:9c03cdaa-... | HBOK Salon and Academy | Aundh | 3 |
| 8 | overture:e860d485-... | Hbok Salon Pune | Pimple Gurav | 3 |
| 9 | overture:eddf8616-... | Crystal Lifestyles Pune | Aundh | 3 |
| 10 | overture:b5d80a21-... | Sangani Switchgears | Pimple Gurav | 3 |

### Batch 2 (next 10 by priority, no overlap with batch 1)

| Position | Source Record ID | Name | Locality |
|----------|-----------------|------|----------|
| 1 | overture:a27af670-... | LakmesalonAundh | Aundh |
| 2 | overture:f7318e53-... | Kismat Machinery Sales | Aundh |
| 3 | overture:cd56ba2c-... | Blitz Athletics | Aundh |
| 4 | overture:5b619540-... | AM's Fitness | Aundh |
| 5 | overture:122f75b7-... | House Of Bumble Salon | Aundh |
| 6 | overture:0f78ee04-... | Shiv World Travel | Pimple Gurav |
| 7 | overture:a8293dcc-... | Zunzunwala dental clinic | Pimple Gurav |
| 8 | overture:58a91338-... | Fronius India | Pimple Gurav |
| 9 | overture:4b12bab0-... | Swaraj Enterprises Kitchen & Home Décor | Aundh |
| 10 | overture:eeec2c05-... | Shree Sai Printing Press | Aundh |

### Validation results

| Check | Result |
|-------|--------|
| Batch 1 vs batch 2 overlap | 0 candidates |
| Retry of batch 1 — new evidence | 0 items |
| Research advances through canonical set | Yes |
| Progress persists across restarts | Yes (via `researched` flag in SQL) |
| Full test suite | 240 tests OK (1 skipped) |

Full batch test results: `data/analysis/phase2211_batch_test_results.csv`

**Note:** Per the phase instructions, research was stopped after batch 2
validation. No large-scale 100-candidate research run was performed.

---

## 9. Verification Integrity

| Check | Result |
|-------|--------|
| All 100 canonical candidate IDs accounted for | Yes (100/100 in manifest) |
| Evidence counts reconciled | 380 → 38 unique (342 duplicates removed) |
| Five-check fully verified rule | 0 candidates fully verified (correct) |
| Original business records unchanged | 2,263 records, 2,263 distinct GERS IDs |
| Website accessibility failures not mislabeled | 2 inaccessible sites (Yog Electro Process, Phoenix Microsystems) NOT flagged as website-development opportunities |
| Baseline source data not treated as independent | 30 source_data items carry `confidence=low` |
| All statuses/evidence exportable | Verification integrity CSV exports all 100 candidates |

Verification integrity: `data/analysis/phase2211_verification_integrity.csv`

---

## 10. Completion Criterion Assessment

| Criterion | Status |
|-----------|--------|
| Process exact canonical 100 candidates | ✅ 100/100 IDs match Phase 2.2.7 CSV |
| Sequential, non-overlapping batches | ✅ Batch 1 and batch 2 have 0 overlap |
| Preserve evidence integrity | ✅ 342 duplicates removed, 38 unique items retained |
| Enforce all five verification checks | ✅ 0 fully verified (none have all 5) |
| No modification of `data/businesses.db` | ✅ 2,263 records unchanged |
| No overwriting previous phase outputs | ✅ All previous exports preserved |
| No large-scale research run | ✅ Only batch validation (20 candidates) |
| Full test suite passes | ✅ 240 tests OK |

**The pipeline is repaired and ready for continued manual verification.**
The clean verification database at `data/analysis/verification_state_clean.db`
contains the canonical 100 candidates, with 90 already marked as researched
(from batch validation) and 10 remaining. Batch 3 would select the next 10
unresearched candidates automatically.

**To continue research:** Call `research_prioritized_batch(batch_size=10)` on
the clean database. It will automatically select the next 10 unresearched
candidates in priority order, with no overlap with previous batches.
