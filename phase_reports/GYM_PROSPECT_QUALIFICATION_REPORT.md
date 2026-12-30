# Gym Prospect Qualification — Pimple Gurav & Sangvi, Pune

**Date:** 2026-12-30  
**Source:** Previous live Google Places API (New) session — read in-memory only  
**Session capture:** `/tmp/opencode/gym_discovery_output3.txt` (session-only, not part of this repo)  
**Qualifier script:** `qualify_prospects.py` (in-memory only, no persistence)

---

## Scope

Qualified 117 local gym/fitness records returned by the previous live Google Places discovery run across:

- **A. Pimple Gurav**
- **B. Sangvi** (including Old Sangvi and New Sangvi/New Sanghavi variants)
- **C. Nearby localities within ~3 km** (Pimple Saudagar, Dapodi, Pimpri)

37 records were flagged as outside the ~3 km scope or with unverifiable locality and excluded from qualification.

---

## Qualification results (aggregate counts only)

| Category | Count |
|---|---|
| Local records parsed (A + B + C) | 117 |
| Flagged / outside ~3 km scope (excluded) | 37 |
| **A. High priority** — contact first | **32** |
| **B. Medium priority** — needs more verification | **54** |
| **C. Low priority** — irrelevant / weak / insufficiently verified | **31** |

All high-priority prospects have:
- a phone number returned by Google Places,
- a Google rating ≥ 4.0,
- independent (non-franchise/chain) status by name,
- a website gap (no proper business website returned, or only a social-media/aggregator link).

---

## Qualification criteria (applied per record)

1. **Actual gym/fitness business relevance** — records whose Google category is fitness-related and whose name does not suggest a non-gym business (tailor, salon, clinic, grocery, dance academy, spa, etc.). Yoga-only / medical-therapy / personal-trainer-only listings were classed as low relevance unless corroborated.
2. **Correct locality** — address locality from Google's `formattedAddress` matched the searched locality group (Pimple Gurav / Sangvi / nearby locality). Mismatches were penalised; unidentifiable localities were penalised.
3. **Phone number availability** — presence of a Google-returned phone number.
4. **Website availability** — presence of a Google-returned website. Missing website field is **not** treated as proof of no website; social-only links (Instagram, YouTube, GitHub.io, Linktree, Cult.fit) were treated as a website gap.
5. **Google rating and review count** — rating ≥ 4.0 with ≥ 50 reviews scored highest; rating ≥ 4.0 scored moderately; rating < 3.0 was penalised.
6. **Independent vs franchise** — name-based check against known chains (Gold's Gym, Cult.fit, F45, Anytime Fitness, CrossFit, etc.). Independents scored higher for software opportunity; franchises were noted as likely centralised-software.
7. **Website development opportunity** — no proper business website returned, or only social/aggregator links.
8. **Gym-management software opportunity** — inferred only for independent, contactable (phone) gyms with a website/online-presence gap. **Not** inferred merely from being a gym.

---

## Score-based ranking thresholds

| Adjustment | Points |
|---|---|
| Phone available | +2 |
| No phone | −1 |
| No proper website (dev opportunity) | +2 |
| Proper website present | +1 |
| Rating ≥ 4.0 and ≥ 50 reviews | +2 |
| Rating ≥ 4.0 | +1 |
| Rating < 3.0 | −1 |
| Independent (software opportunity) | +1 |
| Franchise / chain (centralised software likely) | noted |
| Locality not confirmed from address | −1 |
| Beyond 2.5 km of target centre | −1 |
| Address locality differs from searched locality | −1 |

**Thresholds:** High priority (A) = score ≥ 6; Medium priority (B) = score ≥ 3; Low priority (C) = score < 3.

---

## Data handling & compliance

- Results were held **in memory only** during this qualification run; nothing was written to SQLite, CSV, JSON, Excel, or Markdown from the qualifier script.
- No Google Places business names, addresses, phone numbers, websites, ratings, or other Places content was merged into the persistent Overture prospect database.
- Only Place IDs may be retained per Google Places policy; all other Places fields are session-only.
- Required Google attribution and Maps links were preserved in the terminal display only.

---

## Caveats

- Locality assignment is based on the locality name appearing in Google's `formattedAddress`; it is evidence only, **not** administrative boundary verification.
- The ~3 km limit is geometric (haversine distance from the nearest configured locality centre point), not an official boundary.
- Franchise/chain classification is name-based and indicative only; verify independently before any contact.
- Category relevance ("high" vs "query text only" vs "low") is derived from Google's returned types and the business name; manual verification is recommended.
- Ratings and review counts reflect Google's listing at the time of the original live search; operational status was not inferred.
- Results are session-only and are **not** persistently available. They cannot be reconstructed from this report.

---

**Next step:** Review the 32 high-priority prospects (displayed in the terminal and saved at `/tmp/opencode/qualification_output.txt`) for manual outreach prioritisation. No outreach was initiated as part of this qualification.
