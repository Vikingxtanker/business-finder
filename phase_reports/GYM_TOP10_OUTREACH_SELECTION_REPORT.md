# Gym Top-10 Outreach Selection — Pimple Guram & Sangvi, Pune

**Date:** 2026-12-30  
**Source:** Previous live Google Places API (New) session — read in-memory only  
**Session capture:** `/tmp/opencode/qualification_output.txt` (session-only, not part of this repo)  
**Selection script:** `select_top10.py` (in-memory only, no persistence)

---

## Scope

Selected the best 10 prospects for a first WhatsApp outreach campaign from the 32 high-priority gym/fitness records previously qualified across:

- **A. Pimple Gurav**
- **B. Sangvi** (including Old Sangvi and New Sangvi/New Sanghavi variants)
- **C. Nearby localities within ~3 km** (Pimple Saudagar, Dapodi, Pimpri)

5 backup prospects were also identified in case any of the top 10 are unavailable.

---

## Selection results (aggregate counts only)

| Metric | Count |
|---|---|
| High-priority prospects parsed from session | 32 |
| Contactable (phone number available) | 32 |
| **Top 10 selected for outreach** | **10** |
| **Backup prospects identified** | **5** |
| Recommended first contact | 1 |

---

## Selection criteria (applied to the 32 high-priority prospects)

1. **Valid phone number** — required for WhatsApp outreach (all 32 high-priority prospects had one)
2. **Independent gym, not franchise/chain** — name-based check against known chains (indicative only)
3. **Strong Google rating and meaningful review count** — rating ≥ 4.0 with ≥ 50 reviews scored highest
4. **No proper business website, or only Instagram/social-media presence** — website development opportunity
5. **Clearly relevant gym/fitness category** — pure "Gym" category scored higher than yoga/dance-only
6. **Correct locality and reasonable proximity** — address locality confirmed as Pimple Gurav / Sangvi; distance from target-area centre ≤ 1.5 km scored higher
7. **Potential suitability for a small-business website** — no website or social-only presence
8. **Potential suitability for custom gym-management software** — independent + contactable + website/online-presence gap

**Ranking formula (higher = better):**
- Independent: +2
- Strong rating (≥4.0, ≥50 reviews): +3; good rating (≥4.0): +2; decent (≥3.5): +1
- Reviews ≥ 100: +2; ≥ 50: +1
- No website at all: +4; social/aggregator only: +2
- Close proximity (≤1.5 km): +2
- Confirmed target locality: +1
- Pure "Gym" category: +1
- Locality mismatch (address differs from searched): −1

**All recommended offers were "Both"** — every selected prospect showed a website gap (no proper website or social-only) and was independent and contactable, making both website development and gym-management software relevant.

---

## Verification concerns flagged (summary)

- **Shared phone number:** Two prospects (ranked 4 and 5 in the top 10) share the same phone number — likely the same owner or duplicate branch. Treat as one prospect until verified on the ground.
- **Dance + fitness name:** One prospect's name suggests dance studio + fitness; confirm it is genuinely a gym before pitching gym-management software.
- **Missing website field:** Not treated as proof of no website — the business may have one not returned by the Places API.
- **Locality:** From Google's `formattedAddress` — evidence only, not administrative boundary verification.
- **Franchise/chain:** Name-based and indicative only; verify independently before contact.

---

## Data handling & compliance

- Results were held **in memory only** during this selection run; nothing was written to SQLite, CSV, JSON, Excel, or Markdown from the selector script.
- No Google Places business names, addresses, phone numbers, websites, ratings, or other Places content was merged into the persistent Overture prospect database.
- Only Place IDs may be retained per Google Places policy; all other Places fields are session-only.
- Required Google attribution and Maps links were preserved in the terminal display only.

---

## Caveats

- Ratings and review counts reflect Google's listing at the time of the original live search; operational status was not inferred.
- Results are session-only and are **not** persistently available. They cannot be reconstructed from this report.
- No outreach was initiated as part of this selection.

---

**Next step:** Review the full per-record details (displayed in the terminal and saved at `/tmp/opencode/top10_output.txt`) before any manual outreach. Verify each prospect on the ground before contacting.
