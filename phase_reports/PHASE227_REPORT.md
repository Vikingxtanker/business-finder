# Phase 2.2.7 — Business Prospecting Quality and Opportunity Analysis

**Date:** 2026-12-29  
**Scope:** Data-quality and opportunity analysis of the existing SQLite business
database — read-only, no records deleted or merged, no outreach.  
**Database:** `data/businesses.db` (2,263 records, all from the Overture Maps
2026-12-16.0 snapshot imported in Phase 2.2.6)  
**Snapshot (untouched):** `data/overture_snapshots/overture_2026-12-16.0_712261f1f068.parquet`  
**Target localities:** Aundh, Pimple Gurav, Pimple Saudagar, Sangvi, Dapodi (Pune, Maharashtra, India)  
**Code:** `business_finder/prospect_rules.py`, `business_finder/prospect_analyzer.py`,
`tests/test_prospect_analyzer.py`  
**Exports:** `data/analysis/prospects_categorized.csv`,
`data/analysis/records_requiring_manual_verification.csv`,
`data/analysis/highest_priority_discovery_candidates_top100.csv`

---

## 1. Database audit (read-only; no records modified)

The audit was produced entirely with SQL queries against `data/businesses.db`.
No insert, update, delete or merge operations were performed.

### 1.1 Total records by source

| Source | Records |
|--------|---------|
| Overture Maps | 2,263 |
| OpenStreetMap | 0 |
| **Total** | **2,263** |

All 2,263 records are Overture Maps Places records imported in Phase 2.2.6;
each carries a distinct GERS ID (`overture_gers_id`) and source record ID
(`source_record_id = overture:<gers_id>`), so OSM and Overture records remain
independently identifiable and no two source records are conflated.

### 1.2 Records by locality

| Locality | Records |
|----------|---------|
| Aundh | 822 |
| Pimple Saudagar | 583 |
| Pimple Gurav | 431 |
| Sangvi | 257 |
| Dapodi | 170 |
| **Total** | **2,263** |

### 1.3 Records by project category (Phase 2.2.6 mapping, preserved)

| Project category | Records |
|------------------|---------|
| Unmapped | 1,614 |
| Professional services | 143 |
| Clothing stores | 111 |
| Restaurants and cafes | 101 |
| Real estate agencies | 80 |
| Salons and beauty parlours | 54 |
| Electronics shops | 45 |
| Coaching classes | 36 |
| Gyms | 22 |
| Hardware stores | 17 |
| Grocery stores | 12 |
| Automobile garages | 9 |
| Retail shops | 8 |
| Repair services | 7 |
| Furniture stores | 4 |
| **Total** | **2,263** |

The original Overture `basic_category` and full `taxonomy` JSON are preserved on
every record and were not altered by this phase.

### 1.4 Records by confidence band (Overture confidence — existence likelihood only, not operating status)

| Band | Records |
|------|---------|
| High (>= 0.90) | 241 |
| Medium (0.70–0.89) | 604 |
| Low (0.50–0.69) | 613 |
| Very low (< 0.50) | 805 |
| **Total** | **2,263** |

### 1.5 Records by locality assignment quality

| Assignment | Records |
|------------|---------|
| Approximate (bounding box, near edge) | 1,200 |
| Strong (bounding box, clear of edges) | 1,063 |
| Unassigned | 0 |
| **Total** | **2,263** |

All imported records were assigned to exactly one locality (strong or
approximate); unassigned records (35,154 in the snapshot) were correctly not
imported.

### 1.6 Contact availability (Overture contact fields)

| Field | Records |
|-------|---------|
| Has phone | 1,780 |
| Has website | 1,037 |
| Has email | 905 |
| Has social profile | 1,861 |
| Address complete | 2,263 |
| At least one usable contact method | 2,238 |
| **No usable contact method** (no phone, website, email or social) | **25** |

### 1.7 Records with missing or incomplete addresses

| Metric | Records |
|--------|---------|
| Missing address (empty/NULL) | 0 |
| Incomplete address (`address_complete = 0`) | 189 |

All 2,263 records have at least address components stored; 189 records were
flagged at import as having incomplete meaningful address components.

### 1.8 Duplicate candidates

| Metric | Records |
|--------|---------|
| Exact-duplicate candidates flagged (same normalized name\|address\|phone) | 20 |
| Records deleted | 0 |
| Records merged | 0 |

Duplicate candidates are flagged for manual review only; none were merged or
deleted, consistent with Phases 2.2.5/2.2.6.

### 1.9 Records with unknown operating status

| Metric | Records |
|--------|---------|
| Operating status = `unknown` | 2,263 |

Operating status defaults to `unknown` for every imported record and was never
invented. No record can be labeled "verified active" on the basis of this data.

---

## 2. Business relevance classification

A configurable, rule-based classifier (`business_finder/prospect_rules.py`)
assigns every record to one of 12 prospect classes:

| # | Class |
|---|-------|
| 1 | Potential commercial businesses |
| 2 | Healthcare providers |
| 3 | Educational businesses |
| 4 | Professional services |
| 5 | Retail and shopping |
| 6 | Food and hospitality |
| 7 | Automotive and repair |
| 8 | Financial services |
| 9 | Public institutions |
| 10 | Religious places |
| 11 | Tourist attractions and landmarks |
| 12 | Other or uncertain |

### 2.1 Rule priority (first match wins)

1. **Project category map** (high confidence) — the evidence-based mapping from
   `business_finder/overture_category_mapping.py` (Phase 2.2.5).
2. **Overture `taxonomy.primary`** — values observed in the 2026-12-16.0 Pune
   extract (hospital, clinic, school, bank, hotel, historic_site, ...).
3. **Overture `taxonomy.hierarchy`** substring match (health_care, education,
   financial_service, lodging, cultural_and_historic, religious_place).
4. **Overture `taxonomy.alternates`** substring match.
5. **Strong name keywords** (medium confidence) — hospital, clinic, dental,
   school, college, academy, coaching, tuition, bank, temple, mandir, church,
   mosque, gurudwara. Checked *before* `basic_category` because a business name
   is a stronger signal than a vague basic category such as "shopping"
   (e.g. "Ayushri Multispeciality Hospital" with `basic_category=shopping` is
   classified healthcare, not retail).
6. **Overture `basic_category`** map — government_office, real_estate_service,
   supermarket, restaurant, cafe, pharmacy, shopping, manufacturer, etc.
7. **Generic name keywords** (low confidence) — mart, shop, store, gym, salon,
   garage, restaurant, cafe, hotel, ...
8. **Other or uncertain** (low confidence, default) — no rule matched.

### 2.2 Classification results

| Prospect class | Records | Confidence high | Confidence medium | Confidence low |
|----------------|---------|-----------------|-------------------|----------------|
| Potential commercial businesses | 445 | 445 | 0 | 0 |
| Retail and shopping | 339 | 232 | 106 | 1 |
| Professional services | 284 | 143 | 141 | 0 |
| Food and hospitality | 254 | 102 | 152 | 0 |
| Healthcare providers | 163 | 4 | 155 | 4 |
| Educational businesses | 148 | 38 | 110 | 0 |
| Financial services | 122 | 8 | 113 | 1 |
| Other or uncertain | 303 | 0 | 0 | 303 |
| Tourist attractions and landmarks | 86 | 86 | 0 | 0 |
| Automotive and repair | 67 | 0 | 66 | 1 |
| Religious places | 37 | 37 | 0 | 0 |
| Public institutions | 15 | 15 | 0 | 0 |
| **Total** | **2,263** | **981** | **932** | **350** |

Not every Overture place is a prospect: 303 records (mostly unmapped Overture
categories such as `media_service`, `travel_and_transportation`,
`b2b_industrial_and_machine_service`, `vehicle_dealer`, `social_or_community_service`)
could not be classified beyond "Other or uncertain" and are flagged for manual
review rather than treated as verified prospects.

### 2.3 Originals preserved

The original project category, `overture_basic_category`, `overture_taxonomy`
(full hierarchy + primary + alternates), `overture_confidence`, `source_name`
and `source_record_id` are preserved on every classified result and exported in
`prospects_categorized.csv`. No record is re-categorized in the source database.

---

## 3. Digital presence analysis

Existing contact fields are used first (no network access by default).

| Metric | Records |
|--------|---------|
| Website field present (well-formed URL) | 1,037 |
| No website listed | 1,226 |
| Website URL malformed | 0 |
| Phone available | 1,780 |
| Email available | 905 |
| Social profile available | 1,861 |
| Social media only (no phone/email/website) | 364 |
| No usable contact method | 25 |
| Website accessibility checked | 0 (website checking disabled by default) |

### Website checking policy

Optional website checks (`--check-websites`) use `business_finder.prospect_rules.WebsiteChecker`:

* Conservative timeout (default 10 s), one request at a time (concurrency = 1),
  1 s delay between requests.
* Per-domain caching (in-memory, optionally persisted to JSON) — the same
  domain is never requested twice, across runs if a cache path is configured.
* All failures (network, block, anti-bot, HTTP 4xx) are recorded as `unknown`
  — never treated as proof that a site is absent or broken.
* No Google Maps scraping, no bypassing access controls, no claim about
  website functionality unless actually inspected.

In this sandbox outbound network access is unavailable, so website checks are
disabled by default and every website's accessibility is recorded as
`not_checked`; presence of a website URL is a verified observation, its
accessibility is not.

---

## 4. Opportunity indicators

Nine rule-based, transparent service indicators. Each separates the **verified
observation** (what the data shows) from the **hypothesis** (whether the service
may be relevant — never a verified business requirement).

| # | Service | Relevant records | Basis |
|---|---------|------------------|-------|
| 1 | Website development | 1,226 | observed (no website listed) |
| 2 | Online appointment booking | 1,633 | category rule (hypothesis) |
| 3 | WhatsApp integration | 1,520 | observed (link present) + category rule |
| 4 | Digital forms and paperless workflows | 1,056 | category rule (hypothesis) |
| 5 | Business management software | 1,786 | category rule (hypothesis) |
| 6 | Customer relationship management | 1,822 | category rule (hypothesis) |
| 7 | Inventory or order management | 1,105 | category rule (hypothesis) |
| 8 | Digital prescriptions and clinic workflows | 163 | category rule (hypothesis, healthcare only) |
| 9 | Basic automation and AI integration | 1,908 | category rule (hypothesis, low confidence) |

Key caveats applied throughout:

* A missing website is an **opportunity indicator**, not proof the business
  wants one.
* Nothing is inferred about software a business lacks just because Overture
  does not list it.
* Hypotheses are category-based and labeled low/medium confidence accordingly;
  they require manual validation before any outreach.

---

## 5. Prospect prioritization

A configurable, explainable rule-based score (0–100) with per-factor points and
reasons stored for every record. Weights total 100 points:

| Factor | Max points | Basis |
|--------|-----------|-------|
| Commercial relevance | 25 | Prospect class (retail/commercial/food highest; public/religious lowest) |
| Locality assignment | 15 | Strong = 15, approximate = 10, unassigned = 0 |
| Overture confidence band | 15 | High = 15, medium = 10, low = 5, very_low = 2, missing = 3 |
| Contact methods | 20 | 5 points each for phone / website / email / social |
| Website condition | 15 | No website = 15 (development opportunity), malformed = 10, present = 3–8 |
| Service relevance | 10 | Up to 5 hypothesized service fits × 2 points |

Tiers: **high ≥ 75**, **medium 50–74**, **low 25–74... low 25–49**, **review < 25**.

Score distribution (2,263 records):

| Tier | Records | Score range |
|------|---------|-------------|
| High | 881 | 75–90 |
| Medium | 1,239 | 50–74 |
| Low | 143 | 37–49 |
| Review | 0 | — |

Low confidence or missing contacts **reduce** the score but never silently
remove a record — the lowest-scoring record still scores 37.0 and remains in
the exports for review.

Scoring is deterministic: identical inputs produce identical totals, factors and
tiers (verified by re-running the analysis and diffing the CSVs — byte
identical). No AI, no LLM, no randomness.

---

## 6. Deliverables

| # | Deliverable | Path |
|---|-------------|------|
| 1 | Prospect classification engine | `business_finder/prospect_rules.py` |
| 2 | Audit + analysis pipeline + CSV exports + CLI | `business_finder/prospect_analyzer.py` |
| 3 | Unit tests | `tests/test_prospect_analyzer.py` (40 tests) |
| 4 | Phase report | `PHASE227_REPORT.md` |
| 5 | CSV export of categorized prospects | `data/analysis/prospects_categorized.csv` (2,263 rows, 85 columns) |
| 6 | CSV export of records requiring manual verification | `data/analysis/records_requiring_manual_verification.csv` (1,683 rows) |
| 7 | CSV export of highest-priority discovery candidates | `data/analysis/highest_priority_discovery_candidates_top100.csv` (100 rows) |

### 6.1 Categorized prospects (`prospects_categorized.csv`)

All 2,263 records with identity/provenance, 12-way classification, digital
presence, all nine opportunity indicators, score, tier and factor breakdown.

### 6.2 Records requiring manual verification (`records_requiring_manual_verification.csv`)

1,683 records flagged with reasons. A record is flagged if any of:

* Overture category not mapped to any project category (1,614)
* No classification rule matched — "Other or uncertain", low confidence (303)
* Incomplete or missing address (189)
* No usable contact method listed (25)
* Duplicate candidate flagged at import (20)

Records may match multiple reasons; counts above are per-reason, not additive.
Flagging is a review trigger, not an exclusion — all records remain in the
prospects export.

### 6.3 Highest-priority discovery candidates (`highest_priority_discovery_candidates_top100.csv`)

Top 100 records by score (deterministic tie-break: name, then source record ID).

| Statistic | Value |
|-----------|-------|
| Score range | 85.0 – 90.0 |
| All tier "high" | 100 / 100 |
| Top classes | Potential commercial businesses (39), Retail and shopping (31), Food and hospitality (10), Automotive and repair (7), Healthcare providers (7), Professional services (4), Educational businesses (2) |
| Duplicate candidates included | 4 (flagged for review, not auto-merged) |
| Records without any usable contact | 0 |

---

## 7. Validation

### 7.1 Test suite

| Suite | Result |
|-------|--------|
| New `tests/test_prospect_analyzer.py` | 40 tests OK |
| Full existing suite (+ new) | 199 tests OK, 1 skipped (pre-existing) |

Tests cover: classification by taxonomy/basic_category/name keywords, strong
keyword overriding vague basic category, preservation of originals,
digital presence (no contacts, phone only, social only, invalid website,
checker disabled), opportunity indicators (observed vs category-rule basis,
healthcare/retail-specific services), scoring determinism, bounds, factor sum,
tier thresholds, records without contacts still scored, audit counts, no
record loss during analysis, manual-verification flags, priority CSV sorting
and capping, end-to-end `run_analysis`, and database immutability.

### 7.2 Determinism

The analysis was run twice on `data/businesses.db`; `prospects_categorized.csv`
was byte-identical between runs.

### 7.3 No records deleted or merged

| Check | Value |
|-------|-------|
| Records before analysis | 2,263 |
| Records after analysis | 2,263 |
| Distinct `dedup_key` values | 2,263 |
| Distinct Overture GERS IDs | 2,263 |
| Records changed by analysis | 0 (read-only queries only) |

The original Parquet snapshot was not overwritten or modified.

---

## 8. How many records are genuinely worth manually reviewing?

**Approximately 100 records are genuine first-round manual-review candidates:**
the top-100 priority export (scores 85–90, all tier "high"). These combine:

* high commercial-relevance classes (retail, commercial services, food, automotive, healthcare),
* strong or approximate single-locality assignment,
* high/medium Overture confidence,
* at least one usable contact method (phone in nearly all cases),
* no website listed — a concrete website-development opportunity — plus
  several category-hypothesized service fits (booking, WhatsApp, CRM, etc.).

They are **discovery candidates, not verified active businesses**: operating
status is unknown for all 2,263 records, confidence indicates existence
likelihood only, and all service-fit hypotheses require manual validation
before any approach.

**Beyond the top 100, 1,683 records require manual verification** before they
can be treated as prospects — chiefly the 1,614 unmapped Overture records and
303 "Other or uncertain" classifications (category research), 189 records with
incomplete addresses, 25 records with no usable contact method, and 20
duplicate candidates. These should be reviewed (and category-mapped where
possible) to expand the priority list toward the target of ~100
well-understood prospects.

**Bottom line:** start manual review with the 100 highest-priority candidates
in `highest_priority_discovery_candidates_top100.csv`; work the 1,683
verification-flagged records next to refine category, address and contact
quality. No outreach, messaging, or automated application is part of this
phase.

---

## 9. Restrictions honored

* No AI scoring or LLM API calls — all classification and scoring is
  rule-based and configurable.
* No Google Maps scraping; no bypassing of website access controls.
* No paid APIs; no API keys required.
* No outreach, messaging or automated applications.
* No dashboard or frontend.
* No automatic duplicate merging — duplicates flagged for review only.
* No automatic operating-status verification — all statuses remain `unknown`.
* Original Overture snapshot and raw source data not overwritten.
* Existing database records not modified or deleted.
<tool_call>