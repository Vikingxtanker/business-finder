# Phase 2.2.10 — Verification Integrity Audit and Research Workflow Correction

**Date:** 2026-12-29  
**Scope:** Audit of Phase 2.2.9 verification results for internal consistency,
evidence quality, verification-rule consistency, and research coverage.
No new large-scale research run was performed.

**Resources audited:**
- `data/businesses.db` (2,263 Overture records — verified unchanged)
- `data/analysis/verification_state.db` (100 verification records, 380 evidence items)
- `data/analysis/phase2210_reconciliation.csv` (candidate-level reconciliation — new)
- `data/analysis/evidence_quality_audit.csv` (evidence quality audit — new)
- `data/analysis/prospect_verification_worksheet.csv` (Phase 2.2.8 — reviewed, not modified)
- `data/analysis/observed_digital_opportunities.csv` (Phase 2.2.9 — reviewed, not modified)
- `PHASE228_REPORT.md`, `PHASE229_REPORT.md` (reviewed, not modified)

---

## 1. Reconciliation of Website Research Counts

Phase 2.2.8, Phase 2.2.9, and the underlying data report conflicting website
counts. The table below establishes the exact position.

| Metric | Phase 2.2.7 CSV | Phase 2.2.8 Worksheet | Phase 2.2.9 DB | Phase 2.2.9 Actually Inspected |
|--------|----------------|----------------------|----------------|-------------------------------|
| Candidates in set | 100 | 100 | 100 | 100 |
| With website URL in source | 36 | 63 | 63 | 63 |
| Without website URL | 64 | 37 | 37 | 37 |
| Website inspected/accessible | — | 63 checked | 50 evidence items | 5 unique candidates |
| Website accessible (HTTP 200) | — | — | 3 unique candidates | 3 |
| Website inaccessible (403/DNS/conn fail) | — | — | 2 unique candidates | 2 |
| Candidates with zero evidence | — | — | 90 | — |

### Key discrepancy: Phase 2.2.7 vs Phase 2.2.8/2.2.9 candidate sets

Only **3 of 100 source record IDs** match between the Phase 2.2.7
`highest_priority_discovery_candidates_top100.csv` and the Phase 2.2.8/2.2.9
verification database. This means Phase 2.2.8 re-ran `run_analysis()` which
produced a different top-100 set than the CSV exported in Phase 2.2.7. The
verification database contains 97 candidates that were **not** in the Phase
2.2.7 exported top-100, and 97 candidates from the Phase 2.2.7 CSV are
**absent** from the verification database.

This is a significant inconsistency: the verification work was performed on a
different candidate set than the one documented in the Phase 2.2.7 export.

### Candidate-level reconciliation

The file `data/analysis/phase2210_reconciliation.csv` contains one row per
verification-database candidate (100 rows), documenting for each:

- Whether a website URL existed in the original Overture source record
- Whether the website appears in the Phase 2.2.7 CSV
- Whether the website appears in the Phase 2.2.8 worksheet
- Whether the website was actually inspected (request attempted)
- Whether the inspection succeeded (HTTP 200)
- Whether the site was confirmed to belong to the business
- Total evidence records generated
- Whether the candidate was skipped/failed (zero evidence)

**Summary:**
- 63 candidates have a website URL in the source record
- Only **5 unique candidates** had their websites actually inspected
- 3 websites were accessible (HTTP 200), 2 were inaccessible (403 / connection failure)
- 37 candidates have no website URL
- **90 candidates have zero evidence** — they were never researched
- 10 candidates were researched (but with heavily duplicated evidence)

### No manufactured explanations

The count differences (36 vs 63 websites; 63 vs 5 inspected; 50 vs 80 evidence
items) are explained by:
1. Phase 2.2.8 re-ran `run_analysis()` producing a different top-100 than the
   Phase 2.2.7 CSV export (97/100 SRID mismatch).
2. The Phase 2.2.9 batch-processing loop re-processed the same ~10 candidates
   in every batch instead of advancing through the list, so only 10 unique
   candidates received any evidence, and 90 were skipped entirely.

---

## 2. Evidence Quality Audit

The file `data/analysis/evidence_quality_audit.csv` contains one row per
evidence item (380 rows), documenting source type, independence, confidence,
duplicate status, URL validity, and note quality.

### Evidence by source type

| Source type | Count | Independent? | Notes |
|-------------|-------|--------------|-------|
| `source_data` (Overture import) | 300 | **No** | Baseline data from `data/businesses.db`; not independent confirmation |
| `first_party_website` | 80 | **Yes** | Direct inspection of business websites |
| `third_party_directory` | 0 | — | No third-party directories accessed |
| `institutional` | 0 | — | No institutional/government sources accessed |
| Social-profile specific | 0 | — | No social profiles independently verified |

### Independence verification

**300 of 380 evidence items (79%) are `source_data` baseline evidence** — these
are NOT independent confirmation. They simply restate what was already in the
Overture import. They carry `confidence=low` and are correctly not treated as
independent verification of identity, address, contact, or operating status.

**80 of 380 evidence items (21%) are `first_party_website`** — these are
independent observations from direct website inspection.

### Duplicate evidence

**All 380 evidence items are part of duplicate sets.** The batch-processing
loop re-processed the same ~10 candidates in each of 10 batches, resulting in
each evidence item being duplicated 10 times. For example:

- Candidate `overture:1f83bb1a-...` (Vijay Sales): identity/address/contact
  source_data evidence × 10 = 30 duplicate items
- Candidate `overture:6414a846-...` (Sharayu Toyota): website/identity
  first_party_website evidence × 10 = 20 duplicate items, plus source_data × 10 = 30

### Invalid URLs

**0 invalid HTTP URLs.** All first_party_website evidence URLs are valid http/https
URLs. The 300 `source_data` items use `data/businesses.db (Overture import)` as
the evidence URL, which is a data-source reference rather than a web URL — this
is by design for baseline evidence and is not an invalid URL.

### Insufficient notes

**0 evidence items have insufficient notes.** All evidence items have notes of
10+ characters describing what was observed.

### Conflicting evidence

**0 conflicting evidence items.** No conflicts were encountered because only
one source type (besides baseline) was used per candidate.

---

## 3. Verification Rule Consistency

### Current state

| Check type | Required for full verification | Records with flag=1 | Status consistency |
|------------|-------------------------------|---------------------|-------------------|
| Identity | Yes | 3 | Inconsistent — status still `not_reviewed` |
| Address | Yes | 0 | — |
| Contact | Yes | 0 | — |
| Operating status | Yes | 0 | — |
| Website | Yes | 3 | Inconsistent — status still `not_reviewed` |

### Issues identified

1. **All 100 records have `status = not_reviewed`** in the `verification_records`
   table, yet 3 records have `identity_verified=1` and `website_verified=1`
   flags set directly on the table rows. The `status` column was not updated
   to reflect the verification progress.

2. **The `verification_checks` table is empty (0 rows).** No checks were ever
   recorded through the `complete_check()` workflow method. The field
   verification flags were set directly by the evidence-adding code path,
   bypassing the check-recording mechanism entirely.

3. **`can_be_fully_verified()` returns false for all 100 candidates** because
   the `VerificationRecord` dataclass does not read the `*_verified` columns
   back from the database (they are not dataclass fields). The flags exist in
   SQL but are invisible to the Python object model.

4. **No candidate can be fully verified** — correctly, since none have all 5
   checks completed with evidence.

### Correction needed

The verification rules themselves (5 checks: identity, address, contact,
operating status, website) are correct and should be preserved. What needs
correction is:
- The `status` column should reflect actual verification progress
- The `verification_checks` table should be populated when checks are completed
- The `VerificationRecord` dataclass should read `*_verified` columns from SQL
- No candidate should be labeled `fully_verified` until all 5 checks pass

---

## 4. Opportunity Classification Audit

### Current classification (from `observed_digital_opportunities.csv`)

| Classification | Count | Basis |
|---------------|-------|-------|
| Website development opportunity | 37 | 37 observed (no website listed), 0 hypothesis |
| Website development — no opportunity | 63 | 63 category hypothesis (website exists) |
| Booking/workflow opportunity | 0 | — |
| Automation opportunity | 0 | — |

### Issues identified

1. **37 website-development opportunities are correctly classified as observed**
   — these are candidates with no website URL in the source record. This is a
   genuine observation, not a hypothesis.

2. **63 candidates with websites are all classified as `category_hypothesis`**
   for website development. This is correct per the restrictions — we cannot
   claim a business needs website development just because it has a website.

3. **2 candidates have inaccessible websites** (Yog Electro Process — HTTP 403;
   Phoenix Microsystems — connection failure). These are correctly NOT flagged
   as website-development opportunities, per the restriction: "Do not interpret
   a blocked website or DNS failure as proof that a business needs website
   development." However, their website condition (inaccessible) is an observed
   fact that should be recorded separately from the opportunity classification.

4. **No booking/workflow or automation opportunities were observed** — all such
   indicators in Phase 2.2.9 were category-based hypotheses, correctly labeled
   as such.

### Correction needed

No changes needed to the opportunity classifications themselves — they correctly
separate observed facts (no website = observed opportunity) from hypotheses
(category-based fit). The 2 inaccessible websites should have their condition
noted as an observed fact (inaccessible) rather than being silently grouped with
accessible websites under "no opportunity."

---

## 5. Research Workflow Evaluation

### Current workflow limitations

1. **Batch processing bug:** `research_prioritized_batch()` does not track which
   candidates have already been researched. Each batch re-selects the same
   top-priority candidates, so all 10 batches processed the same ~10 candidates.
   90 candidates received zero research.

2. **Only two source types used:** `source_data` (baseline) and
   `first_party_website`. No third-party directories, institutional sources, or
   social profiles were independently researched.

3. **No Google Maps scraping** — correctly avoided per restrictions.

4. **No paid APIs** — correctly avoided.

### Recommended workflow improvements

For future manual research, the workflow should:

1. **Track researched candidates** — skip those already processed in prior
   batches so the pipeline advances through the full list.

2. **Support multiple source types:**
   - Official business websites (first-party, high independence)
   - Official social profiles (first-party, medium independence)
   - Public business directories where permitted (third-party, medium-low independence)
   - Institutional/government websites (institutional, high independence)
   - Public business registration sources where applicable

3. **Record each source's type and independence explicitly** — already
   supported by the `source_type` field on `EvidenceItem`.

4. **Prioritize by score, confidence, and contact availability** — already
   implemented in `research_prioritized_batch()` but needs the tracking fix.

5. **Never assume operating status** — already correctly implemented (0
   candidates have `operating_status_verified=1`).

---

## 6. Corrected Exports

No existing Phase 2.2.7 or Phase 2.2.8 exports were overwritten. The following
new files are created as part of this audit:

| File | Purpose | Rows |
|------|---------|------|
| `data/analysis/phase2210_reconciliation.csv` | Candidate-level reconciliation of website research, evidence counts, and verification status | 100 |
| `data/analysis/evidence_quality_audit.csv` | Per-evidence-item quality audit (source type, independence, duplicates, URL validity, notes) | 380 |

The existing Phase 2.2.9 exports (`verified_prospects.csv`,
`partially_verified_prospects.csv`, `unverified_candidates.csv`,
`observed_digital_opportunities.csv`, `evidence_log.csv`) are preserved as-is.
No corrected versions are produced because the underlying data in
`verification_state.db` has not been modified — this phase is an audit only.

---

## 7. Validation

| Check | Result |
|-------|--------|
| Full test suite | **240 tests OK** (1 skipped, pre-existing) |
| All 100 candidate IDs accounted for | Yes — `phase2210_reconciliation.csv` has 100 rows |
| Evidence counts reconciled | 380 total (300 source_data + 80 first_party_website) |
| Five-check fully verified rule | Correct — 0 candidates fully verified; none have all 5 checks |
| Original business records unchanged | `data/businesses.db`: 2,263 records, 2,263 distinct GERS IDs, 2,263 distinct dedup keys |
| Website accessibility failures not mislabeled | 2 inaccessible websites (Yog Electro Process, Phoenix Microsystems) are NOT flagged as website-development opportunities |
| Baseline source data not treated as independent | 300 source_data items carry `confidence=low` and `is_independent=N` |

---

## 8. Assessment: Is the Phase 2.2.9 Evidence Reliable Enough to Continue?

**No — not in its current state.**

### Blocker issues

1. **90 of 100 candidates have zero evidence** — the research pipeline failed to
   advance past the first ~10 candidates due to the batch-tracking bug. The
   verification database is 90% empty.

2. **Only 3 of 100 SRIDs match** between the Phase 2.2.7 top-100 CSV and the
   verification database — the verification work was performed on a different
   candidate set than documented.

3. **All evidence is duplicated 10×** — the batch loop re-processed the same
   candidates in every batch, making the evidence volume (380 items) misleading.

4. **Verification status is inconsistent** — all 100 records show `not_reviewed`
   despite 3 having verification flags set; the `verification_checks` table is
   empty.

### What must be fixed before continuing

1. Fix `research_prioritized_batch()` to skip already-researched candidates so
   the pipeline advances through all 100.

2. Re-run research on the correct candidate set (aligned with the Phase 2.2.7
   top-100 CSV, or clearly document the new set).

3. Deduplicate or remove the 10× duplicated evidence items.

4. Update the `status` column to reflect actual verification progress, and
   populate `verification_checks` through the proper workflow method.

5. Ensure `VerificationRecord` reads `*_verified` columns from SQL so that
   `can_be_fully_verified()` and `displayed_status()` work correctly.

### What is sound

- The five-check verification rule (identity, address, contact, operating
  status, website) is correct and should be preserved.
- The opportunity classification correctly separates observed facts (no website)
  from category-based hypotheses.
- Operating status is never assumed — 0 candidates are marked as verified
  operating.
- No Google Maps scraping, no paid APIs, no outreach was performed.
- Original `data/businesses.db` is completely unchanged.

**Recommendation:** Fix the workflow bugs listed above, then re-run research on
a clearly documented candidate set. Do not treat the current 380 evidence items
as representative of the full 100-candidate set.
