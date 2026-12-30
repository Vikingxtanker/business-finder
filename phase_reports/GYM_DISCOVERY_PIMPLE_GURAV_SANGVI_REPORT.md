# Gym & Fitness Centre Discovery — Pimple Gurav & Sangvi, Pune

**Date:** 2026-12-30  
**Source:** Google Places API (New) — live session-only lookup  
**Script:** `gym_discovery.py` (reuses existing `business_finder` integration: `AppConfig`, `GooglePlacesSource`, `LOCALITY_COORDINATES`/`LOCALITY_CENTER_POINTS`, `haversine_distance_meters`)  
**API key:** Loaded from existing `.env` (`GOOGLE_PLACES_API_KEY`) — no new client created, no key re-entry  
**Full terminal output:** `/tmp/opencode/gym_discovery_output3.txt` (session-only capture; not part of this repo)

---

## Scope

Searched independently for gyms / fitness centres in:

- **A. Pimple Gurav** — 5 search centre points × type-based "gym" nearby search + 9 text queries
  (gym, fitness centre, fitness club, gym & fitness studio, strength training gym, CrossFit gym,
  personal training studio, women's gym, yoga & fitness centre).
- **B. Sangvi** — 5 search centre points × type-based "gym" nearby search + 6 focused text queries
  (gym, fitness centre, women's gym, CrossFit gym, personal training studio, yoga & fitness centre).
  Sangvi spelling variants ("Sanghavi", "New Sanghavi", "Old Sanghavi") are normalised to "Sangvi".
- **C. Nearby localities within ~3 km** — Pimple Saudagar, Dapodi, Pimpri searched (type search +
  text queries). Aundh, Bhosari, Chinchwad, Wakad were skipped to stay inside the request budget;
  results there would mostly fall outside the ~3 km scope.

A location-bias circle was used for text searches (Places API (New) Text Search accepts `locationBias`
but rejects `locationRestriction` with a circle payload). The locality name is embedded in each text
query, and the real address locality is taken from Google's `formattedAddress` afterwards — results are
grouped by the **actual address locality**, never assumed from the search radius alone.

---

## Execution report (aggregate statistics only)

| Metric | Value |
|---|---|
| API requests made | 40 |
| Run request cap | 48 (project daily guard: 50 requests / $5.00) |
| Total unique results (deduplicated by Place ID) | 154 |
| Duplicate results removed (by Place ID) | 646 |
| Results per locality — A. Pimple Gurav | 35 |
| Results per locality — B. Sangvi | 31 |
| Results per locality — C. Nearby localities | 51 |
| Flagged — outside ~3 km scope / locality unverified | 37 |
| Local results (A+B+C) with phone numbers | 103 / 117 |
| Local results (A+B+C) with websites | 46 / 117 |
| Local results (A+B+C) with Google ratings | 116 / 117 |
| Results requiring manual locality verification | 37 |

35 + 31 + 51 = 117 local results; 117 + 37 flagged = 154 total unique.

---

## Data handling & compliance

- Results were held **in memory only** and displayed in the terminal; nothing was written to SQLite,
  CSV, JSON, Excel, or Markdown from the script itself.
- No Google Places business names, addresses, phone numbers, ratings, or other Places content was
  merged into the persistent Overture prospect database.
- Only Place IDs (exempt from Google Places caching restrictions) and source Maps links may be retained.
- Required Google attribution and Maps links are preserved in the terminal output.
- This report contains **aggregate execution statistics only** — no business names, addresses, phones,
  or ratings — to remain within Google Places data-storage limits.

---

## Caveats

- Locality assignment is based on the locality name appearing in Google's `formattedAddress`; it is
  evidence only, **not** administrative boundary verification.
- The ~3 km limit is geometric (haversine distance from the nearest configured locality centre point),
  not an official boundary.
- Category labels derive from the search query; records flagged "matched by query text only" or
  "low relevance" (e.g. a non-gym business returned by a "gym" type search) should be treated as
  unverified leads.
- Ratings/review counts reflect Google's listing at time of search; operational status was not inferred.
- Results are session-only and were not persisted.
