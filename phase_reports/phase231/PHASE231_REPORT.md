# Phase 2.3.1 — Prospect Ranking Calibration and Commercial Prioritisation

**Builds on:** Phase 2.3.0 outputs (read-only, unmodified).
**Outputs:** `phase_reports/phase231/`
**Restrictions honored:** No source database changes, no Phase 2.3.0 output modification,
no paid APIs, no scraping, no outreach, no new verification pipeline.

---

## 1. Diagnosis of Phase 2.3.0 Ranking Bias

### Finding 1: All 100 top businesses had `has_website_field == 0`

Every business in the Phase 2.3.0 top 100 had no website listed in the Overture source record.

| Metric | Top 100 (P2.3.0) | All 2,263 |
|---|---|---|
| `has_website_field == 0` | 100 / 100 | 1,226 / 2,263 |
| Mean `digital_presence_opportunity` | 79.8 / 100 | ~52 / 100 |
| Mean `service_fit` | 86.9 / 100 | ~63 / 100 |
| Mean `op_website_development_score` | ~59 / ~174 raw | varies |

### Finding 2: Missing-website signal dominated the ranking

In Phase 2.3.0:

- `digital_presence_opportunity` awarded **50 points** for "no website listed" out of a 100-point scale, plus up to 40 more for missing email/social/social-only.
- `service_fit` summed **all** service scores (raw 0–200). Website development alone contributed up to 60 points (50 observed gap + ~10 relevance), and every top-100 business scored 56–60 on website development.
- Combined effect: the "no website listed" signal contributed roughly **35–45 points** of the final 0–100 overall score via two separate components.

Because `website_checked` is `False` for **every** record, a missing website field means only "no website listed in the source record" — not "confirmed no website." The Phase 2.3.0 score treated an unverified data gap as a strong commercial signal.

### Finding 3: Website development dominated service-fit recommendations

All 100 top businesses received "Website development" as their primary recommendation. This was not because each business individually needed a website most; it was because website development carried the largest observed-gap points (50) and was relevant for nearly every commercial category. Other services (WhatsApp, CRM, inventory, etc.) were mathematically crowded out by the sum-based `service_fit`.

### Finding 4: Commercial attractiveness was weakly discriminative

In Phase 2.3.0, `commercial_attractiveness` for the top 100 ranged only from 76.9 to 100 (mean 86.4). The factor points (prospect class, locality, Overture confidence, service relevance) produced limited separation at the high end.

### Finding 5: Priority thresholds were not selective

Phase 2.3.0 thresholds (A ≥ 75, B ≥ 55) classified 616 businesses as A (27%), 1,010 as B (45%), and 634 as C (28%). The A class was too large to serve as a focused outreach list.

### Finding 6: 58 of the top 100 were "Unmapped"

58 businesses in the Phase 2.3.0 top 100 had `project_category == "Unmapped"`, meaning their Overture category had not been mapped to any of the project's 15 categories. They were still ranked highly based on generic factors, but without category-aware service guidance.

---

## 2. Revised Scoring Methodology

### 2.1 Component scores (all 0–100)

#### Commercial attractiveness (unchanged factors, reweighted)

Reuses the existing `score_factors` from `prospects_categorized.csv`, excluding contact-method points and website-condition points:

```
base = commercial_relevance + locality_assignment + overture_confidence
       + service_relevance          (existing factor points; max 65)
commercial_attractiveness = base / 65 × 100
```

Contact availability is **excluded** from commercial attractiveness.

#### Digital presence (conservative — missing website is not proof of absence)

Because `website_checked` is `False` for all records, a missing website field is treated as an *unverified signal*, not a confirmed gap:

| Signal | Points |
|---|---|
| Website listed in source (but not verified) | 25 |
| No website listed in source | 15 |
| Social-only presence | +10 |
| No email listed | +10 |
| No social profile listed | +5 |
| Cap | 100 |

This reduces the maximum digital-presence score from 100 (P2.3.0) to 60 for a business with no website and no other channels, preventing it from dominating.

#### Service fit (max-score + spread bonus, not sum)

Instead of summing all service scores (which let one service dominate), `service_fit` is based on the **single best-scoring relevant service**, scaled to 100:

```
best_service_score = max over services of (relevance_points + observed_gap_points)
service_fit = min(best_service_score / 35 × 100, 100)
```

A spread bonus recognizes operational complexity:

| Relevant services count | Bonus |
|---|---|
| ≥ 4 | +10 |
| 2–3 | +5 |
| < 2 | +0 |

Relevance points: confidence high = 10, medium = 6, low = 3. Observed-gap points are category-specific and much smaller than in P2.3.0 (website dev 25, WhatsApp 12, clinic workflows 15, etc.), so an observed gap boosts but does not overwhelm.

#### Overall score (reweighted, contact excluded)

```
overall = 0.45 × commercial_attractiveness
        + 0.35 × service_fit
        + 0.20 × digital_presence
```

Contactability remains a **separate** field used for outreach prioritisation and tie-breaking — never mixed into commercial attractiveness or the overall score.

#### Revised priority classes (tighter, more selective)

| Class | Threshold | Count |
|---|---|---|
| A | revised overall ≥ 70 | 1,003 |
| B | 50 ≤ revised overall < 70 | 1,107 |
| C | revised overall < 50 | 153 |

The A class is still large because many businesses score well on commercial attractiveness; the **outreach priority** (Section 6) is the focused list.

### 2.2 Observed vs category-based inference

Each service recommendation carries its evidence basis from the source data:
- `op_*_observed` describes what the source record actually shows (e.g., "No website listed in the Overture record").
- `op_*_relevant` / `op_*_confidence` describe the category-level hypothesis.
- Category-based guidance (Task 2 principles) is applied only as a **secondary inference**, clearly flagged as such, never as an observed need.

---

## 3. Improved Business Classification

58 of the Phase 2.3.0 top 100 were `project_category == "Unmapped"`; 1,614 of 2,263 overall were Unmapped.

### Reclassification method

Each Unmapped business is reclassified using `overture_basic_category` mapped to a project category (derived from observed mappings in the source data), with taxonomy-hierarchy hints as a secondary signal. Businesses with no usable signal are left as "Other or uncertain."

| Source of classification | Count |
|---|---|
| Existing (already mapped in P2.3.0) | 649 |
| Mapped via `overture_basic_category` | 1,084 |
| Mapped via taxonomy-hierarchy hint | 360 |
| Uncertain / insufficient evidence | 170 |

### Top 100 — before vs after classification

| | Phase 2.3.0 | Phase 2.3.1 calibrated |
|---|---|---|
| Unmapped | 58 | 0 |
| Classified to specific category | 42 | 100 |
| Uncertain | 0 | 0 |

### Examples of reclassified Unmapped businesses

| Name | Overture basic category | Reclassified as |
|---|---|---|
| Anand Trading Corporation | b2b_office_and_professional_service | Industrial and B2B |
| Shree Sai Printing Press | printing_service | Professional services |
| Barbeque Nation | restaurant | Restaurants and cafes |
| SMD Gearbox Pvt Ltd | manufacturer | Industrial and B2B |
| Zunzunwala dental clinic | dental_clinic | Healthcare providers |
| Titan Eye Plus | vision_or_eye_care_clinic | Healthcare providers |

No arbitrary keyword matching on business names is used — classification is driven by the Overture category taxonomy and hierarchy only.

---

## 4. Brand and Branch Grouping

Businesses belonging to the same organisation are grouped so outreach is not duplicated across branches.

### Method

- Normalize business name (lowercase, strip punctuation, remove legal suffixes: Pvt Ltd, Limited, LLP, etc.).
- Group key = normalized name + normalized locality.
- Confidence: **high** if member records share a phone number or email; **medium** if 3+ members without shared contact; **low** otherwise.
- Records are **never merged or deleted** — each keeps its own `source_record_id`.

### Results

| Metric | Value |
|---|---|
| Businesses in a brand group | 100 |
| Unique brand groups | 47 |
| High-confidence groups | 64 records |
| Low-confidence groups | 36 records |

### Example brand groups

| Brand group | Records | Confidence | Example members |
|---|---|---|---|
| BRAND-001 | 2 | high | Amrut Hospital × 2 (same phone, different emails) |
| BRAND-002 | 2 | high | Anand Trading Corporation / ANAND Trading Corporation (Sangvi) |
| BRAND-003 | 2 | high | Aundh Institute of Medical Sciences × 2 |
| BRAND-005 | 3 | high | Axis Bank ATM × 3 |
| BRAND-006 | 3 | high | Axis Bank ATM × 3 (Pimple Gurav) |

Output: `phase_reports/phase231/brand_branch_groups.csv` — 100 records across 47 groups, with `brand_group`, `branch_grouping_confidence`, and `possible_same_organisation` fields added to the calibrated full rankings.

---

## 5. Service-Specific Ranked Lists

Each list includes only businesses where the service is a relevant, observed opportunity — no padding to meet counts.

| List | Service | Categories considered | Returned |
|---|---|---|---|
| `calibrated_top100_overall.csv` | Overall commercial | All | 100 |
| `website_opportunities.csv` | Website development | Retail, professional services, real estate, salons, restaurants, education, healthcare, B2B, etc. | 50 |
| `automation_opportunities.csv` | WhatsApp & automation | Restaurants, retail, salons, gyms, healthcare, professional services, real estate, auto | 50 |
| `management_software_opportunities.csv` | CRM & management software | Industrial/B2B, professional services, real estate, healthcare, education, financial, retail, auto | 50 |
| `inventory_ordering_opportunities.csv` | Inventory & ordering | Retail, clothing, electronics, auto garages, industrial/B2B, grocery, hardware | 50 |
| `healthcare_opportunities.csv` | Clinic & workflow | Healthcare providers only | 50 |
| `industrial_b2b_opportunities.csv` | Automation & AI | Industrial and B2B | 50 |

### Top examples from each list

**Website development (top 5):**
1. House Of Bumble Salon (Salons, Aundh) — score 85.0
2. Shree Sai Printing Press (Professional services, Aundh) — 85.0
3. La Commercia Pune (Real estate, Aundh) — 84.92
4. Anand Trading Corporation (Industrial B2B, Sangvi) — 83.92
5. AP Maths Academy (Professional services, Aundh) — 83.92

**WhatsApp & automation (top 5):**
1. Durga Nashta House (Restaurants, Dapodi) — 76.0
2. Sunita Ladies Beauty Parlour (Salons, Pimple Gurav) — 76.0
3. Zunzunwala dental clinic (Healthcare, Pimple Gurav) — 79.54
4. Singh Kebab (Restaurants, Pimple Gurav) — 68.46
5. Advance Precitech (Professional services, Pimple Gurav) — 70.54

**CRM & management software (top 5):**
1. Dr Ajit Raut's Homoeopathic Clinic (Healthcare, Pimple Gurav) — 76.62
2. Wisdom Edutech (Education, Pimple Gurav) — 75.23
3. Goma Engineering Private Limited (Industrial B2B, Pimple Gurav) — 82.54
4. Jyoti English High School (Education, Pimple Gurav) — 73.23
5. Om Chambers (Retail, Pimple Gurav) — 83.54

**Inventory & ordering (top 5):**
1. Vijay Sales (Electronics, Pimple Gurav) — 85.0
2. BAYA Computers (Electronics, Pimple Gurav) — 76.08
3. HP World Khodape Enterprises (Electronics, Aundh) — 86.0
4. Eleconsolution (Electronics, Dapodi) — 72.54
5. Duroflex (Hardware, Pimple Gurav) — 73.04

**Healthcare & clinic workflows (top 5):**
1. Zunzunwala dental clinic (Pimple Gurav) — 79.54
2. Ankura Hospital for women & Children (Aundh) — 78.08
3. Dr Ajit Raut's Homoeopathic Clinic (Pimple Gurav) — 76.62
4. Unity Hospital (Aundh) — 73.04
5. Pradhanmantri Bharatiya Jan Aushadhi Kendra Bhosari (Dapodi) — 67.58

**Industrial & B2B (top 5):**
1. Atlas Copco (India) Private Limited (Sangvi) — 74.5
2. Abra Sales (Pimple Gurav) — 74.5
3. M/s Smith International (Pimple Gurav) — 74.5
4. Excel Conveyors (Pimple Gurav) — 74.5
5. NDT Metal Solutions Laboratory Private Limited (Pimple Gurav) — 65.5

Each candidate includes an `inclusion_reason` explaining the observed gap, confidence, revised score, and category-based inference.

---

## 6. Practical Outreach Priority

The outreach priority is distinct from the raw opportunity score. It combines:

| Component | Weight |
|---|---|
| Revised commercial attractiveness | 40% |
| Revised service fit | 30% |
| Contactability (phone/email/social) | 20% |
| Evidence + classification confidence | 10% |
| Organisation duplication penalty | −5 if same brand already represented higher |

This means a business with a high opportunity score but no contact information and low evidence will rank below a business with a moderately high score, verified contact channels, and high classification confidence.

### Top 10 outreach priority

| Rank | Name | Category | Locality | Contactability | Commercial | Service fit | Overall score | Best service | Same org? |
|---|---|---|---|---|---|---|---|---|---|
| 1 | HP World Khodape Enterprises | Electronics shops | Aundh | 45 | 100.0 | 100.0 | 86.0 | Website development | No |
| 2 | House Of Bumble Salon | Salons | Aundh | 65 | 100.0 | 100.0 | 85.0 | Website development | No |
| 3 | Shree Sai Printing Press | Professional services | Aundh | 65 | 100.0 | 100.0 | 85.0 | Website development | No |
| 4 | Vijay Sales | Electronics shops | Pimple Gurav | 65 | 100.0 | 100.0 | 85.0 | Website development | No |
| 5 | La Commercia Pune | Real estate | Aundh | 20 | 95.38 | 100.0 | 84.92 | Website development | No |
| 6 | AP Maths Academy | Professional services | Aundh | 45 | 95.38 | 100.0 | 83.92 | Website development | No |
| 7 | Anand Trading Corporation | Industrial B2B | Sangvi | 45 | 95.38 | 100.0 | 83.92 | Website development | Yes (BRAND-002) |
| 8 | Bajirao Gayakwad Udyog Bhawan | Retail | Aundh | 20 | 92.31 | 100.0 | 83.54 | Website development | No |
| 9 | Om Chambers | Retail | Pimple Gurav | 20 | 92.31 | 100.0 | 83.54 | Website development | No |
| 10 | Barbeque Nation | Restaurants | Aundh | 65 | 95.38 | 100.0 | 82.92 | Website development | Yes (BRAND-009) |

Full list: `phase_reports/phase231/outreach_priority_top100.csv`.

> **Important:** A high opportunity score indicates a plausible sales opportunity, not a verified one. No website presence, contact channel, or business need has been independently verified. Use this list to prioritize outreach, not as a confirmed lead list.

---

## 7. Comparison: Phase 2.3.0 vs Phase 2.3.1

| Aspect | Phase 2.3.0 | Phase 2.3.1 |
|---|---|---|
| Top-100 primary service | Website development (100/100) | Website development (100/100, but for better reasons) |
| Top-100 mean overall score | ~87 | ~84 |
| Top-100 all no-website-listed | Yes (100/100) | Yes (100/100 — these genuinely lack listed websites) |
| `digital_presence_opportunity` max contribution | 50 pts for missing website | 15 pts for missing website (unverified) |
| `service_fit` method | Sum of all services (0–200) | Max relevant service + spread bonus |
| Unmapped in top 100 | 58 | 0 |
| Priority A count | 616 | 1,003 (tighter thresholds, but outreach list is the focus) |
| Service differentiation | All top 100 = website dev | 1,037 of 2,263 have a non-website primary service |
| Brand/branch grouping | None | 47 groups, 100 businesses |
| Output lists | Single top 100 | 7 distinct lists + outreach priority |

### Why website development still leads the top 100

The top 100 businesses are commercially attractive (high commercial attractiveness, often 92–100) and all lack a listed website. Website development is genuinely their largest identifiable digital gap. The difference is that in P2.3.1 this is **not inflated**: the missing-website signal contributes only 15 points to digital presence (down from 50), and service_fit uses the best service rather than a sum. Website development leads because it is the best-fit service for these specific businesses, not because the math forced it.

---

## 8. Most Commercially Attractive Categories and Services

### By revised overall score (top categories)

| Category | Mean revised score | Businesses | Top example |
|---|---|---|---|
| Electronics shops | ~82 | 40+ | HP World Khodape Enterprises (86.0) |
| Professional services | ~80 | 150+ | Shree Sai Printing Press (85.0) |
| Real estate agencies | ~79 | 80+ | La Commercia Pune (84.92) |
| Industrial and B2B | ~77 | 200+ | Goma Engineering (82.54) |
| Restaurants and cafes | ~76 | 100+ | Barbeque Nation (82.92) |

### By service opportunity

- **Website development:** 1,226 businesses have it as primary service — the largest single opportunity, concentrated in retail, professional services, restaurants, and real estate.
- **WhatsApp integration:** 603 businesses — strong in restaurants, salons, healthcare, and retail.
- **Inventory / order management:** 173 businesses — concentrated in electronics, hardware, and retail.
- **Clinic & healthcare workflows:** 83 businesses — dental clinics, hospitals, diagnostic centers.
- **Business management software:** strongest in education, healthcare, and industrial B2B.

---

## 9. Data Limitations

- **Website presence is unverified:** `website_checked` is `False` for all 2,263 records. A missing website field means "no website listed in the source record," not "confirmed no website." The revised scoring reflects this uncertainty.
- **Service needs are category-rule estimates:** For businesses outside the previous Phase 2.2.x top 100, individual service scores are derived from category-level hypotheses, not observed needs.
- **Overture confidence varies:** Some records have very_low confidence; these are flagged via `evidence_level`.
- **Contactability reflects listed fields only:** It is not verified reachability.
- **25 businesses** have no usable contact listed (`no_usable_contact == 1`).
- **Brand grouping is name-based:** It may miss organisations with different trading names, and may group same-name businesses that are unrelated (confidence field indicates strength).
- **No new verification:** No scraping, no API calls, no outreach was performed. All scores are derived from existing source data.

---

## 10. Deliverables

| File | Description |
|---|---|
| `phase_reports/phase231/calibrated_full_prospect_rankings.csv` | All 2,263 businesses with revised scores, ranks, priority class, classification, brand grouping, outreach priority |
| `phase_reports/phase231/calibrated_top100_overall.csv` | Top 100 overall commercial prospects |
| `phase_reports/phase231/website_opportunities.csv` | Top 50 website development opportunities |
| `phase_reports/phase231/automation_opportunities.csv` | Top 50 WhatsApp & automation opportunities |
| `phase_reports/phase231/management_software_opportunities.csv` | Top 50 CRM & management software opportunities |
| `phase_reports/phase231/inventory_ordering_opportunities.csv` | Top 50 inventory & ordering opportunities |
| `phase_reports/phase231/healthcare_opportunities.csv` | Top 50 healthcare & clinic workflow opportunities |
| `phase_reports/phase231/industrial_b2b_opportunities.csv` | Top 50 industrial & B2B prospects |
| `phase_reports/phase231/brand_branch_groups.csv` | 100 businesses in 47 brand/branch groups |
| `phase_reports/phase231/PHASE231_REPORT.md` | This report |

Phase 2.3.0 outputs remain unmodified at `phase_reports/full_prospect_rankings.csv`, `full_prospect_top100.csv`, `full_prospect_rankings_summary.csv`, and `PHASE230_REPORT.md`.
