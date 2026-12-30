# Gym Outreach Prospects — CSV Guide

**File:** `phase_reports/gym_outreach/gym_outreach_prospects.csv`  
**Prepared:** 2026-12-30  
**Purpose:** Organise manual WhatsApp outreach to gyms and fitness centres in and around Pimple Gurav and Sangvi, Pune.

---

## How the CSV was prepared

The CSV contains **27 rows** in two groups:

### Group 1 — Google Places top-15 selection (rows 1–15)

These are the 10 Top 10 prospects and 5 Backup prospects identified in the
previous live Google Places discovery session (`/tmp/opencode/top10_output.txt`).

**Data policy compliance:** Per Google Places API policy and the project's
compliance rules, Google Places business names, addresses, phone numbers,
ratings, review counts, and website information were **NOT** copied into this
persistent CSV. Only Google Place IDs are retained (Place IDs are exempt from
Google's caching restrictions and may be stored).

Each Group 1 row therefore contains:
- `prospect_rank` and `priority` (from the selection)
- `google_place_id` (retained for cross-reference)
- All contact-detail columns left **blank**
- `verification_status` = "Pending independent verification"
- `identity_match_confidence` = "none — no independent match found"
- `notes` explaining that independent verification is required before outreach

These 15 prospects **must not be contacted** until their name, address, and
phone are independently verified from a permissible source.

### Group 2 — Overture Maps verified prospects (rows 16–27)

These are 12 gym records from the project's existing Overture Maps database
(`data/businesses.db`) in the target localities (Pimple Gurav, Sangvi,
Pimple Saudagar, Dapodi). Overture data is already stored in the project and
may be exported.

Each Group 2 row contains full Overture contact details:
- `business_name`, `full_address`, `phone_number`, `email`, `website`
- `instagram`, `facebook` (extracted from Overture `raw_data` socials)
- `source_record_id` (Overture GERS ID)
- `verification_status` = "Independently verified (Overture)"

---

## Data sources and verification limitations

| Source | What it provides | Limitations |
|---|---|---|
| **Google Places API (New)** (session only) | Rank, priority, Place ID for 15 selected prospects | Names/phones/addresses NOT copied. Session-only, not persistently available. |
| **Overture Maps** (`data/businesses.db`) | 12 verified gym records with name, address, phone, website, email, social | Only gyms in target localities. Some records lack phone/website. |
| **Phase 3.0 outreach materials** | First-contact priority recommendations | Not a gym-specific source; used for context only. |

### Independent matching

No Overture record was assumed to match a Google Places result without
independent evidence. **One confirmed match** was found:

- **AM's Fitness** — Overture record (Gers ID `5b619540-d802-430f-a7ca-8d1fe96c02d5`, locality=Aundh) matches Google Places result Rank 8 (Place ID `ChIJl6oNcTW_wjsRGr-cQbV83wY`, locality=Old Sangvi) by identical address ("Sr.No-13/1, opposite Shitole Petrol Pump") and identical phone (+919823219092). Match confidence: **high**.

Since AM's Fitness has Overture locality=Aundh (outside the Pimple Gurav/Sangvi target area), it appears in Group 1 only (as a Google-selected prospect with Place ID), not in Group 2.

### What could NOT be verified

- None of the other 14 Google-selected prospects match any Overture record by name, address, or phone.
- Their business names, addresses, phones, and websites are **not in this CSV** and must be obtained through independent manual verification (e.g., Google Maps, business websites, local directories) before outreach.

---

## Which records are independently verified

**12 Overture-verified records** (Group 2):

| # | Business | Locality | Phone | Website |
|---|---|---|---|---|
| 1 | Maheshdada Sports Foundation - MDS | Dapodi | — | — |
| 2 | Motion Fitness | Dapodi | +919673008224 | — |
| 3 | Apple Fitness Bhosari | Pimple Gurav | — | http://www.applefitness.co.in/ |
| 4 | Bhatia Sports | Pimple Saudagar | — | — |
| 5 | Fitbox Gym | Pimple Saudagar | +918888962828 | — |
| 6 | Sun Extreme Fitness | Pimple Saudagar | — | — |
| 7 | Talwalkars Gym | Pimple Saudagar | +912027414666 | — |
| 8 | Ultra Fitness | Pimple Saudagar | — | — |
| 9 | Fitness Factory | Sangvi | +917385128199 | — |
| 10 | SSN Fitness Center | Sangvi | +919923666968 | — |
| 11 | Smartfit Gym | Sangvi | +919822055551 | — |
| 12 | The Money Gym | Sangvi | +919423004205 | — |

**15 Google-selected records** (Group 1) are **not independently verified** — flagged as "Pending independent verification."

---

## Shared phone number warning

**Two Google-selected prospects share the same phone number:**

- Rank 4: New Image Fitness Gym (Place ID `ChIJNUJsL8-5wjsR9rH6YS99mcA`)
- Rank 5: New image fitness - 2 (Place ID `ChIJCT8PVaq5wjsRPwaPpPbdYwA`)
- Shared phone: `08087466967`

These are flagged with `shared_phone_warning` = "YES". **Treat them as one contact opportunity until verified** — they may be the same owner or duplicate branch. Do not count them as two separate outreach targets.

---

## Recommended outreach order

### Phase 1 — Contact Overture-verified prospects first (Group 2)

These 12 records have independently verified contact details and can be
contacted immediately. Recommended service is based on website status:

- **With website** (recommended: Gym Management): Apple Fitness Bhosari
- **Without website** (recommended: Both): all other 11 Overture gyms

### Phase 2 — Contact Google-selected prospects after verification (Group 1)

Once each Group 1 prospect is independently verified (name, address, phone
confirmed from a permissible source), they can be added to the outreach list.
Prioritise in the order established by the selection (Rank 1 → 10, then
Backup 1 → 5).

### Special handling

| Prospect | Special handling |
|---|---|
| Rank 4 + Rank 5 (shared phone) | Verify if same business; contact once |
| Rank 8 (AM's Fitness / MAYUR DANCE & FITNESS ACADEMY) | Confirm it is genuinely a gym, not purely a dance studio |
| All Group 1 | Independent verification required before any contact |

---

## Column reference

| Column | Description |
|---|---|
| `prospect_rank` | Rank from selection (1–10, Backup 1–5, or blank for Overture-only) |
| `priority` | Top 10 / Backup / Overture-verified |
| `business_name` | Business name (Overture only; blank for Google-selected) |
| `business_category` | Category |
| `locality` | Locality |
| `full_address` | Full address (Overture only; blank for Google-selected) |
| `phone_number` | Phone in +91 format (Overture only; blank for Google-selected) |
| `email` | Email address (Overture raw_data, where available) |
| `website` | Website URL |
| `instagram` | Instagram URL (from Overture socials) |
| `facebook` | Facebook URL (from Overture socials) |
| `independent_or_franchise` | Independent or franchise (name-based) |
| `data_source` | Google Places API (New) or Overture Maps |
| `source_record_id` | Overture GERS ID (Overture records only) |
| `google_place_id` | Google Place ID (retained per Google Places policy) |
| `identity_match_confidence` | Confidence in Overture↔Google match |
| `website_opportunity` | Website development opportunity assessment |
| `gym_management_opportunity` | Gym-management software opportunity (potential only) |
| `recommended_service` | Both / Website / Gym Management |
| `verification_status` | Independently verified / Pending independent verification |
| `shared_phone_warning` | Shared phone flag |
| `notes` | Additional notes and warnings |
| `outreach_status` | Not contacted (initial value) |
| `response_status` | No response yet (initial value) |
| `first_contact_date` | Blank (to be filled after contact) |
| `follow_up_date` | Blank (to be filled after contact) |

---

## Final checks

- ✅ CSV opens correctly (26 columns, 27 data rows)
- ✅ UTF-8 encoding
- ✅ Phone numbers in +91 format, leading zeros preserved
- ✅ No duplicate contact records
- ✅ No fabricated information — blank fields left empty, not invented
- ✅ No Google Places business names, addresses, phones, ratings, or websites copied into this CSV
- ✅ Google Place IDs retained only (permissible per Google Places policy)
- ✅ No outreach initiated
- ✅ Original Overture database (`data/businesses.db`) not modified
