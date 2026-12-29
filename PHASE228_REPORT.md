# Phase 2.2.8 — Top-100 Prospect Verification and Opportunity Research

**Date:** 2026-12-29  
**Scope:** Verification preparation and opportunity research for the top-100
discovery candidates from Phase 2.2.7. No outreach, no messaging, no contact
with businesses.  
**Inputs (read-only):**
- `data/businesses.db` (2,263 Overture records, untouched)
- `data/analysis/prospects_categorized.csv` (Phase 2.2.7, untouched)
- `data/analysis/records_requiring_manual_verification.csv` (Phase 2.2.7, untouched)
- `data/analysis/highest_priority_discovery_candidates_top100.csv` (Phase 2.2.7, untouched)
**Code:** `business_finder/opportunity_scoring.py`,
`business_finder/verification_manager.py`, `tests/test_verification_manager.py`  
**Outputs (new files only; originals not overwritten):**
- `data/analysis/prospect_verification_worksheet.csv` (100 rows)
- `data/analysis/opportunity_rankings.csv` (100 rows)
- `data/analysis/verification_state.db` (separate verification store)
- `PHASE228_REPORT.md` (this document)

---

## 1. Corrected and separated opportunity indicators

The Phase 2.2.7 nine indicators were audited and re-expressed in
`business_finder/opportunity_scoring.py` as **seven separate, explainable
opportunity scores** (each 0–100), with observed facts separated from
category-based hypotheses:

| # | Service area | What it measures |
|---|--------------|------------------|
| 1 | Website development | Missing/malformed/inaccessible website |
| 2 | Online booking and appointment systems | Booking fit (category hypothesis) |
| 3 | WhatsApp and customer communication automation | WhatsApp URL presence / phone-without-WhatsApp gap |
| 4 | Business management and CRM software | Management/CRM fit (category hypothesis) |
| 5 | Inventory and order management | Stock/order fit (retail-weighted) |
| 6 | Healthcare-specific digital workflows | Clinic/digital-prescription fit (healthcare) |
| 7 | General automation and AI integration | Generic automation fit (low confidence) |

### Key corrections vs Phase 2.2.7

* **WhatsApp separated from generic social profiles.** WhatsApp URLs
  (`wa.me`, `whatsapp.com`) are extracted independently from the social-links
  list. Generic social links (Facebook, Twitter, …) are never confused with
  WhatsApp. In the top 100, **0 WhatsApp URLs were detected** and **69 generic
  social links** (68 Facebook, 1 Twitter) were recorded as generic, not
  WhatsApp.
* **Observed facts vs hypotheses clearly separated.** Every service score
  carries `observed_points` (from verified source data / website checks) and
  `hypothesis_points` (category-based guesses), each factor tagged with its
  basis (`observed` or `hypothesis`).
* **Missing information is never proof of lacking a service.** A business with
  no website gets a high website-development *opportunity* score, but its
  general-automation/AI score remains a low-confidence hypothesis — it is not
  declared to lack automation.
* **Original overall Phase 2.2.7 score preserved.** Each candidate's
  `original_overall_score` and `original_score_tier` are stored alongside the
  seven new service scores for comparison. Original scores were **not**
  silently changed.

### Example score breakdown (website development)

| Factor | Points | Basis |
|--------|--------|-------|
| No website listed | +50 | observed |
| Category fit (e.g. retail/commercial) | +~8 | hypothesis |
| **Total** | **~58** | |

---

## 2. Confidence separation

Five distinct confidence dimensions are tracked and stored separately; none is
conflated with another:

| Dimension | Source | Meaning |
|-----------|--------|---------|
| **Overture confidence** | `overture_confidence` / `confidence_band` | Existence likelihood only (not operating status) |
| **Classification confidence** | `high`/`medium`/`low` | Confidence of the 12-way business classification |
| **Locality assignment confidence** | `strong`/`approximate`/`unassigned` | Geographic assignment confidence |
| **Website accessibility confidence** | `accessible`/`inaccessible`/`unknown`/`not_checked` | Result of conservative website check |
| **Business operating-status verification** | `unknown` unless verified | Never assumed; requires a completed check |

The classification method and evidence are stored for every classification
(`classification_method`, `classification_evidence`), e.g.
`taxonomy.primary`, `basic_category`, `name_keyword`, `project_category`,
together with the Overture `basic_category` and full `taxonomy` JSON
(preserved originals, never overwritten).

---

## 3. Manual verification workflow

`business_finder/verification_manager.py` implements a verification status
system kept **separate from the original Overture database import**. The
verification state lives in a dedicated SQLite store
(`data/analysis/verification_state.db`); `data/businesses.db` is never
modified or deleted.

### Verification statuses

| Status | Meaning |
|--------|---------|
| `not_reviewed` | Record not yet looked at |
| `identity_verified` | Identity check completed with evidence |
| `address_verified` | Address check completed with evidence |
| `contact_verified` | Phone/email check completed with evidence |
| `operating_status_verified` | Operating status confirmed (never assumed) |
| `website_reviewed` | Website accessibility checked (functionality not inspected) |
| `fully_verified` | **All five** required checks completed |
| `unable_to_verify` | Research exhausted, could not verify |

### Rule: a record is not fully verified until all checks are complete

The five required checks are: identity, address, contact, operating status,
website. `can_be_fully_verified()` returns true only when **all five** are
completed. `displayed_status()` downgrades `fully_verified` automatically if a
check is removed. A check cannot be completed without supporting notes
(evidence URL optional but encouraged).

### Verification record fields

Each record stores: source record ID, name, project category, prospect class,
locality, address, phone, website, email, social links, status, per-check
notes and evidence URLs, free-form notes, primary evidence URL, the original
overall score, and a snapshot of the opportunity profile. Verification notes
and evidence URLs are stored separately from the source record.

---

## 4. Research on the top 100 candidates

The top-100 candidates (from `highest_priority_discovery_candidates_top100.csv`)
were registered for verification. For each, the worksheet records:

* Business name
* Original category and classified category
* Locality
* Address
* Phone
* Website
* Email
* Social profiles
* Overture confidence
* Original priority score
* Suggested service opportunities (7 service scores)
* Verification status
* Evidence URL
* Notes

No information was invented. Where public information was unavailable, fields
are left blank / marked `unknown`.

### External research performed

Website accessibility was checked conservatively (sequential fetching,
10 s timeout, per-domain caching, no domain requested twice) for the 63
candidates with a website URL. Outcomes were recorded honestly:

* Accessible (HTTP success) — functionality **not** inspected
* Inaccessible (HTTP 403/404/405, DNS failure, connection failure) — **not**
  treated as evidence that the site is absent
* Not checked — for the 37 candidates with no website listed

No Google Maps scraping, no access-control bypassing, no paid APIs, no
outreach, no WhatsApp/email messages.

---

## 5. Deliverables

| # | Deliverable | Path |
|---|-------------|------|
| 1 | Opportunity scoring engine | `business_finder/opportunity_scoring.py` |
| 2 | Verification manager + workflow | `business_finder/verification_manager.py` |
| 3 | Unit tests | `tests/test_verification_manager.py` (32 tests) |
| 4 | Phase report | `PHASE228_REPORT.md` |
| 5 | Verification worksheet | `data/analysis/prospect_verification_worksheet.csv` (100 rows) |
| 6 | Opportunity rankings | `data/analysis/opportunity_rankings.csv` (100 rows) |

Original Phase 2.2.7 exports were **not overwritten** and remain available.

---

## 6. Validation

| Check | Result |
|-------|--------|
| Full test suite (incl. new) | **231 tests OK** (1 skipped, pre-existing) |
| Verification tests | 32 tests OK |
| Scoring determinism | Rankings byte-identical across re-runs (substantive worksheet content identical; only `reviewed_at` timestamp changes) |
| Source data unchanged | `data/businesses.db`: 2,263 records, 2,263 distinct GERS IDs |
| Original exports untouched | Phase 2.2.7 CSVs retain original timestamps/content |
| WhatsApp not confused with social | 0 WhatsApp URLs; 69 generic social links correctly separated |
| Unreviewed not labeled verified | 0 candidates `fully_verified`; all 100 have `can_be_fully_verified = 0` |
| All statuses/evidence exportable | Worksheet CSV exports every status, check, note and evidence URL |

---

## 7. Verification outcome: how many are verified?

Of the 100 top-priority candidates:

| Outcome | Count |
|---------|-------|
| Fully verified (all 5 checks complete) | **0** |
| Website reviewed (accessibility checked) | 63 |
| Not reviewed (no website to review / no checks done) | 37 |
| Require manual investigation | **100** |

**No candidate is yet a verified prospect.** Operating status was never
assumed for any record; identity, address and contact were not independently
verified. All 100 candidates require manual investigation before they can be
treated as verified prospects.

Of those 100, the 63 with a website have at least had website accessibility
checked (recorded as accessible/inaccessible/unknown). The 37 without a
website have no website to review and represent a clear website-development
opportunity (observed, not hypothesized).

### Recommended next step (manual, outside this phase)

A researcher should work through the 100-row
`prospect_verification_worksheet.csv`, completing the identity, address,
contact and operating-status checks against legitimate public sources (the
business's own website, where accessible) and recording notes + evidence URLs
in the separate verification store. Only once all five checks are complete
should a candidate be marked `fully_verified`. No outreach or contact with
businesses is part of this phase.
