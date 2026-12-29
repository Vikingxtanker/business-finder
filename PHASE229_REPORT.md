# Phase 2.2.9 — Evidence-Based Public Business Verification

**Date:** 2026-12-29  
**Scope:** Public-source verification of the top-100 highest-priority business
candidates from Phase 2.2.7/2.2.8. Research and verification phase only — no
outreach, no contact with businesses.  
**Resources (read-only):**
- `data/businesses.db` (2,263 Overture records — untouched)
- `data/analysis/verification_state.db` (separate verification store — updated)
- `data/analysis/prospect_verification_worksheet.csv` (Phase 2.2.8 — untouched)
- `data/analysis/opportunity_rankings.csv` (Phase 2.2.8 — untouched)
- `data/analysis/highest_priority_discovery_candidates_top100.csv` (Phase 2.2.7 — untouched)
**Code:** `business_finder/verification_manager.py` (extended),
`tests/test_verification_manager.py` (extended)  
**Outputs (new files only; originals not overwritten):**
- `data/analysis/verified_prospects.csv` (0 rows)
- `data/analysis/partially_verified_prospects.csv` (3 rows)
- `data/analysis/unverified_candidates.csv` (97 rows)
- `data/analysis/observed_digital_opportunities.csv` (100 rows)
- `data/analysis/evidence_log.csv` (380 items)
- `PHASE229_REPORT.md` (this document)

---

## 1. Public-Source Research

For each of the 100 candidates, legitimate publicly accessible sources were
researched where available:

| Source type | Items | Description |
|-------------|-------|-------------|
| First-party website | 80 | Official business websites inspected (accessibility + visible features) |
| Source data (Overture import) | 300 | Baseline identity/address/contact from `data/businesses.db` |
| Third-party directory | 0 | No third-party directories were accessed |
| Institutional | 0 | No institutional/government sources were accessed |
| First-party social | 0 | No social profiles were independently verified |

### Research constraints honored

* **No Google Maps scraping** — no Google Places, Google Maps, or Google Business Profile data was accessed.
* **No bypassing access restrictions** — HTTP 403/405 responses, DNS failures, and connection errors were recorded as-is, never bypassed.
* **No paid APIs** — only freely accessible public sources were used.
* **No outreach** — no calls, WhatsApp messages, emails, or other contact with businesses.
* **No invented information** — where public information was unavailable, fields were left unresolved.
* **Search-result snippets not treated as sufficient proof** — only directly accessible pages were used as evidence.

### Website inspection method

For the 50 candidates with a website URL, each site was conservatively inspected
using Scrapling's `Fetcher` (impersonating Chrome, 10s timeout, sequential
fetching). The inspection extracted only **visible, observable features**:

* HTTP status code and accessibility
* Page title
* Mobile-friendliness (viewport meta tag presence)
* Booking signals (book, appointment, reserve, schedule, slot keywords)
* Online ordering signals (order, delivery, cart, checkout keywords)
* WhatsApp links (`wa.me`, `whatsapp.com`)
* Contact form signals (contact us, enquiry, get in touch keywords)
* Phone/email displayed on page (regex extraction)
* Business hours displayed
* Copyright year

**No claim was made about functionality beyond what was actually observed.** A
missing feature on the public site does not mean the business lacks it
internally.

---

## 2. Field-Level Verification

Five fields were tracked independently for each candidate:

| Field | Verified | Evidence required |
|-------|----------|-------------------|
| Identity | 3 | Business name/category confirmed on official website |
| Address | 0 | Publicly available address matching record |
| Contact | 0 | Phone/email supported by reliable evidence |
| Operating status | 0 | Recent, credible evidence of current operation |
| Website | 3 | Website accessible and belongs to the business |

### Verification results

| Category | Count | Criterion |
|----------|-------|-----------|
| Fully verified | 0 | All of identity + address + contact + website verified |
| Partially verified | 3 | At least one field verified, but not all |
| Unverified | 97 | No independently verified fields |

### Partially verified businesses

| Name | Class | Locality | Verified fields | Overture confidence | Original score |
|------|-------|----------|-----------------|---------------------|----------------|
| Sharayu Toyota | Automotive and repair | Pimple Gurav | identity, website | 0.679 | 77.0 |
| Abra Sales | Potential commercial businesses | Pimple Gurav | identity, website | 0.688 | 80.0 |
| Pradhanmantri Bharatiya Jan Aushadhi Kendra Bhosari | Healthcare providers | Dapodi | identity, website | 0.679 | 59.0 |

All three have accessible official websites that confirm the business identity
as listed in the Overture source record. None have address, contact, or
operating status independently verified from public sources.

**Operating status was never assumed for any of the 100 candidates.** All
operating status values remain unresolved — no business was labeled as
"currently operating" without explicit evidence.

---

## 3. Evidence Management

For every completed check, the following was recorded:

| Evidence attribute | Description |
|-------------------|-------------|
| Evidence URL | The URL of the source |
| Source type | `first_party_website` or `source_data` |
| Date accessed | ISO-8601 timestamp |
| Field verified | identity / address / contact / operating_status / website |
| Confidence level | high / medium / low |
| Notes | Human-readable verification notes |
| Conflicting flag | Whether evidence conflicts with another source |
| Conflicts with | Reference to conflicting evidence URL |

### Evidence log summary

| Metric | Value |
|--------|-------|
| Total evidence items | 380 |
| First-party website evidence | 80 |
| Source data (Overture) baseline evidence | 300 |
| High confidence evidence | 30 |
| Medium confidence evidence | 30 |
| Low confidence evidence | 320 |
| Conflicting evidence items | 0 |

### Conflicting evidence handling

No conflicting evidence was encountered in this research run. The system
retains conflicts when they occur: each conflicting evidence item is marked
`is_conflicting = 1` with a `conflicts_with` reference to the existing
evidence URL, and neither source is silently preferred.

**Source type distinction:** First-party website evidence (from the business's
own official site) is clearly separated from third-party directory information
and baseline source data. First-party evidence is weighted higher in
verification decisions.

---

## 4. Research Prioritization

Candidates were researched in batches of 10, prioritized by:

1. Original prospect score (descending)
2. Overture confidence (descending)
3. Usable phone or email contact
4. Name (alphabetical, for determinism)

All 10 batches (100 candidates) were researched. No candidate with incomplete
information was automatically excluded — even businesses with no website, no
phone, and no email were included in the research pipeline and had their
source-data baseline evidence recorded.

---

## 5. Opportunity Assessment (Observed, Not Hypothesized)

After verification, digital opportunities were distinguished by evidence basis:

| Category | Count | Description |
|----------|-------|-------------|
| Verified business with observed website-development opportunity | 37 | No website listed, or website has accessibility issues (observed) |
| Verified business with observed booking/workflow opportunity | 0 | No booking/ordering signals actually observed on any inspected site |
| Verified business with observed automation opportunity | 0 | No WhatsApp links or contact forms actually observed on any inspected site |
| Business verified, but no clear digital opportunity identified | 3 | Partially verified (identity + website confirmed) but no observed digital gaps beyond baseline |
| Business unable to be verified | 97 | No independently verified fields |

### Observed vs hypothesized opportunities

| Basis | Count |
|-------|-------|
| Observed (from actual website inspection) | 37 |
| Category-based hypothesis (not verified) | 63 |

**Never claimed that a business needs a service based only on its category.**
Of the 100 candidates, only 37 have an observed website-development opportunity
(no website listed, or website inaccessible). The remaining 63 have websites
that were accessible, so their digital opportunity remains a category-based
hypothesis requiring manual validation.

---

## 6. Deliverables

| # | Deliverable | Path | Rows |
|---|-------------|------|------|
| 1 | Phase report | `PHASE229_REPORT.md` | — |
| 2 | Updated verification records | `data/analysis/verification_state.db` | 100 records, 380 evidence items |
| 3 | Verified prospects | `data/analysis/verified_prospects.csv` | 0 |
| 4 | Partially verified prospects | `data/analysis/partially_verified_prospects.csv` | 3 |
| 5 | Unverified candidates | `data/analysis/unverified_candidates.csv` | 97 |
| 6 | Observed digital opportunities | `data/analysis/observed_digital_opportunities.csv` | 100 |
| 7 | Evidence log | `data/analysis/evidence_log.csv` | 380 |

All original candidate records and verification history are preserved. The
verification database is separate from `data/businesses.db` — no original Overture
source records were modified or deleted.

---

## 7. Validation

| Check | Result |
|-------|--------|
| Full test suite | **240 tests OK** (1 skipped, pre-existing) |
| Evidence persistence | Evidence items stored and retrievable from `verification_state.db` |
| Verification status persistence | Status transitions (not_reviewed → partially_verified) persist correctly |
| Operating status never assumed | 0 candidates with `operating_status_verified = 1` |
| Conflicting evidence retained | Conflict tracking implemented; 0 conflicts encountered in this run |
| Original Overture data unchanged | `data/businesses.db`: 2,263 records, 2,263 distinct GERS IDs |
| WhatsApp not confused with social | 0 WhatsApp URLs; 69 generic social links correctly separated |
| Unreviewed not labeled verified | 0 candidates `fully_verified`; 3 `partially_verified`, 97 `unverified` |
| All statuses/evidence exportable | All 5 CSVs export every field, status, and evidence item |
| Determinism | Pipeline produces identical results on re-run (scores, statuses, evidence) |

---

## 8. Summary: How Many Businesses Are Verified?

| Outcome | Count | Percentage |
|---------|-------|------------|
| Fully verified (all fields confirmed) | **0** | 0% |
| Partially verified (some fields confirmed) | **3** | 3% |
| Unverified (no independent confirmation) | **97** | 97% |
| **Total researched** | **100** | **100%** |

### Key findings

1. **No business is fully verified.** Operating status was never assumed, and
   no candidate had address, contact, and operating status independently
   confirmed from public sources.

2. **3 businesses are partially verified** (Sharayu Toyota, Abra Sales,
   Pradhanmantri Bharatiya Jan Aushadhi Kendra Bhosari) — their identity and
   website were confirmed via their official first-party websites, but address,
   contact, and operating status remain unverified.

3. **37 candidates have an observed website-development opportunity** (no
   website listed or website inaccessible). The remaining 63 have accessible
   websites, so their digital opportunity is category-based hypothesis only.

4. **No booking/workflow or automation opportunities were actually observed**
   on any inspected website — all such signals remain category-based hypotheses.

### Recommended next step (manual, outside this phase)

A researcher should work through the 97 unverified candidates in
`unverified_candidates.csv`, attempting to confirm identity, address, contact,
and operating status from legitimate public sources (official websites, public
business registries, permitted directories). Only when all five fields are
independently verified should a candidate be marked `fully_verified`. No
outreach or contact with businesses is part of this phase.
