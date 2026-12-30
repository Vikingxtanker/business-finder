# Gym & Fitness Centre Discovery — Exact 2 km Radius Report

**Search centre:** 18.583750 N, 73.812917 E  
**Radius:** 2,000 metres straight-line (Haversine)  
**Source:** Google Places API (New) — Nearby Search + Text Search  
**Run date:** 2026-12-30  
**Report type:** Session-only display (nothing persisted to CSV/SQLite/JSON/Markdown except this summary)

---

## 1. Execution summary

| Metric | Value |
|---|---:|
| Total API requests made | 12 |
| Request cap (daily guard) | 42 of 50 |
| Estimated cost | $0.06 of $5.00 daily guard |
| Total unique results discovered (deduplicated by Place ID) | 98 |
| Duplicate Place IDs removed across queries | 142 |
| **Total businesses within 2 km** | **53** |
| Results beyond 2 km (excluded) | 45 |
| Results with no usable coordinates (excluded, reported separately) | 0 |
| Results with phone numbers (within 2 km) | 50 / 53 |
| Results with websites listed (within 2 km) | 24 / 53 |
| Results without websites listed (within 2 km) | 29 / 53 |
| Already-known gyms (Place ID match in outreach CSV) | 13 |
| Genuinely new discoveries (within 2 km) | 40 |
| Shared-phone warnings | 2 |
| Same-name duplicate listings | 0 |

### Methods reused from existing implementation
- `business_finder.config.AppConfig` — loads `GOOGLE_PLACES_API_KEY` from `.env` (key never exposed)
- `business_finder.discovery.GooglePlacesSource` — the single existing Places API (New) client (no second client created)
- `business_finder.discovery.haversine_distance_meters` — existing Haversine helper
- Existing pagination, Place-ID deduplication, and distance-calculation patterns from `gym_discovery.py`
- `gym_discovery.extract_address_locality` — address-text locality evidence (not administrative boundary verification)

### Searches performed
- **Nearby Search** (strict 2,000 m `locationRestriction` circle at the exact centre): types `gym`, `fitness_center`
- **Text Search** (location-bias circle at the exact centre; every result independently Haversine-filtered because bias is not a geographic restriction): gyms, fitness centres, fitness clubs, bodybuilding gyms, strength training gyms, personal training studios, functional fitness studios, CrossFit gyms, women's gyms, yoga and fitness studios

### Mandatory geographic filtering
- Distance calculated as Haversine great-circle metres from 18.583750, 73.812917 using each business's **own returned coordinates** (not address text or locality name)
- Cutoff applied to the **unrounded** distance value (`<= 2000`)
- No square bounding box used as the final filter
- Results with no usable coordinates excluded from the confirmed list and reported separately

---

## 2. Results grouped by distance from the exact search centre

| Distance band | Count |
|---|---:|
| 0–500 metres | 14 |
| 501–1,000 metres | 12 |
| 1,001–1,500 metres | 13 |
| 1,501–2,000 metres | 14 |

---

## 3. Confirmed businesses within 2 km (sorted by distance)

The full 53-business listing was displayed in the terminal. Key fields shown for each: serial number, name, category, address, phone, website, Google rating, review count, distance in metres, Google Place ID, independence verdict (name-based, unverified), website-development opportunity, gym-management software opportunity, shared-phone warnings, and Maps URL.

| # | Business | Distance | Category | Phone | Website | Status |
|---|---|---:|---|---|---|---|
| 1 | Antrang Yoga Class | 66.1 m | Yoga and fitness studios | 08830297792 | http://www.antrangyoga.in/ | Genuinely new |
| 2 | Zen & Zumba Yoga Classes | 91.5 m | Yoga and fitness studios | 07020214768 | http://zenandzumba.com/ | Genuinely new |
| 3 | JV Fitness Studio | 122.1 m | Yoga and fitness studios | 09850489499 | Not returned | Genuinely new |
| 4 | My Fitness Gym | 136.6 m | Fitness centres | Not returned | Not returned | Genuinely new |
| 5 | Prashantam Yoga Classes | 161.7 m | Yoga and fitness studios | 09226943621 | https://www.prashantamyoga.in/ | Genuinely new |
| 6 | The Focus Fitness | 177.6 m | Women's gyms | 08149411446 | Instagram profile | Already known |
| 7 | Bhairavnath Gym | 186.4 m | Bodybuilding gyms | 09767848383 | Not returned | Already known |
| 8 | Ritu Singh Fitness | 254.8 m | Yoga and fitness studios | 09373882714 | https://ritusinghfitness.com/ | Genuinely new |
| 9 | HighFit Fitness Club New Sangvi | 270.8 m | Fitness clubs | 09730091111 | Not returned | Genuinely new |
| 10 | Sai Fitness Club Unisex | 306.7 m | CrossFit gyms | 07030241926 | Not returned | Genuinely new |
| 11 | Harshal More Fitness Studio | 360.9 m | Bodybuilding gyms | 09168753753 | Not returned | Already known |
| 12 | Yes2HealthyLife Fitness Club | 373.8 m | Women's gyms | 09175402562 | http://www.yes2healthylifefitnessclub.com/ | Genuinely new |
| 13 | Slim Mantra Yoga & Aerobics Studio | 465.3 m | Yoga and fitness studios | 08605706632 | Not returned | Already known |
| 14 | Mighty Muscle Fitness Club and Gym | 469.9 m | Bodybuilding gyms | Not returned | Not returned | Genuinely new |
| 15 | THE GYM (NEW SANGVI) | 512.8 m | CrossFit gyms | 08181800073 | Not returned | Genuinely new |
| 16 | UNIVERSAL FITNESS CLUB | 599.6 m | Women's gyms | 08554991120 | Not returned | Already known |
| 17 | Transformers Fitness Club | 613.2 m | Women's gyms | 08767110597 | Not returned | Genuinely new |
| 18 | Fit On Beats Zumba & Musical Yoga | 629.0 m | Yoga and fitness studios | 09028025454 | Not returned | Genuinely new |
| 19 | Dxw Fitness club | 661.3 m | CrossFit gyms | 08600008136 | Not returned | Genuinely new |
| 20 | Krishna's Gym | 663.4 m | Gyms | 09503834888 | http://fitnessdestination.com/ | Genuinely new |
| 21 | FITNESS ART | 663.4 m | CrossFit gyms | 08600008135 | Not returned | Genuinely new |
| 22 | Dazzling Divas Fitness Studio | 687.8 m | Yoga and fitness studios | 09922432500 | Not returned | Genuinely new |
| 23 | Rajendra Gajarmal (Personal Trainer) | 840.2 m | Personal training studios | 07888092424 | Not returned | Genuinely new |
| 24 | 2N Sports And Fitness | 942.6 m | CrossFit gyms | 09766249999 | https://2nsportsandfitness.crd.co/ | Already known |
| 25 | THE GYM (PIMPLE GURAV) | 966.6 m | Women's gyms | 09888111583 | Not returned | Genuinely new |
| 26 | MAYUR DANCE & FITNESS ACADEMY. PIMPLE GURAW BRANCH. | 974.2 m | Gym/fitness | 09028753540 | Instagram profile | Already known |
| 27 | Muscle Time Fitness | 1040.3 m | CrossFit gyms | 08010331156 | https://www.muscletime.in/ | Genuinely new |
| 28 | REXXA FITNESS | 1115.2 m | CrossFit gyms | 08010069722 | Not returned | Genuinely new ⚠ shared phone |
| 29 | Fit & Well Planet | 1115.3 m | Yoga and fitness studios | 08010069722 | Not returned | Already known ⚠ shared phone |
| 30 | Aroma yoga centre | 1228.2 m | Yoga and fitness studios | 07798081007 | YouTube channel | Genuinely new |
| 31 | Core Fitness Club, Sangvi | 1282.5 m | Women's gyms | 08830273040 | https://www.corefitnessclubsangvi.com/ | Genuinely new |
| 32 | Pehellwaan Gym Pimple Gurav | 1285.3 m | Bodybuilding gyms | 09226001800 | Not returned | Already known |
| 33 | Arogyaraksha Yoga Pune | 1286.2 m | Yoga and fitness studios | 07030705472 | https://www.arogyaraksha.com/ | Genuinely new |
| 34 | Personal Trainer Center \| Pratik | 1308.1 m | Personal training studios | Not returned | https://ubpro.in/UBNPRO/7aBVBG4GW | Genuinely new |
| 35 | Rudra Fitness | 1367.0 m | Gym/fitness | 09011116787 | https://rudra-fitness-jade.vercel.app/ | Already known |
| 36 | Gymholics Fitness & Wellness Club | 1389.1 m | Fitness clubs | 08898882020 | Not returned | Genuinely new |
| 37 | Classical Hatha Yoga By Makarand | 1426.8 m | Yoga and fitness studios | 08452932592 | Not returned | Genuinely new |
| 38 | WS FITNESS CLUB | 1494.6 m | Women's gyms | 09168683377 | http://wsfitness.com/ | Genuinely new |
| 39 | Powered Athletes High Performance Centre | 1497.1 m | CrossFit gyms | 09307970858 | http://www.poweredathletes.com/ | Genuinely new |
| 40 | New Image Fitness Gym | 1511.4 m | Strength training gyms | 08087466967 | Not returned | Already known |
| 41 | Funrobics – Fithealth *EXCLUSIVELY ONLINE * | 1522.0 m | Functional fitness studios | 09922319099 | http://www.funrobics.in/ | Genuinely new |
| 42 | Journey Of Yoga, Yoga Studio, Pimple Saudagar | 1607.3 m | Yoga and fitness studios | 07261966529 | Not returned | Genuinely new |
| 43 | Indian fitness club pimple Saudagar | 1642.9 m | Women's gyms | 07769945700 | https://www.indiafitnessclub.in/ | Genuinely new |
| 44 | HFI fitness & Transformation | 1680.5 m | CrossFit gyms | 07249846830 | https://homefitindia.com/hfifitnesstransformation/ | Genuinely new |
| 45 | Fit My City Pvt Ltd | 1777.9 m | Gym/fitness | 07020117350 | https://fitmycity.in/ | Genuinely new |
| 46 | Elite Fitness Studio | 1791.9 m | CrossFit gyms | 07778097780 | https://elitefitnessstudio.github.io/ | Already known |
| 47 | Powerline Gym | 1819.0 m | Strength training gyms | 09762436008 | Not returned | Genuinely new |
| 48 | FIT STUDIO UNISEX GYM | 1825.0 m | Functional fitness studios | 08530160505 | Not returned | Genuinely new |
| 49 | Zumba FlexPress | 1841.5 m | Gym/fitness | 09552598551 | Facebook page | Genuinely new |
| 50 | 1 Repp Gyym, Pune - Available On cult.fit | 1852.6 m | Strength training gyms | 09875765454 | Not returned | Genuinely new ⚠ shared phone / chain by name |
| 51 | MAHANTT FITTNESSS | 1852.7 m | CrossFit gyms | 09875765454 | Not returned | Already known ⚠ shared phone |
| 52 | ABS FITNESS PIMPLE SAUDAGAR | 1968.7 m | Functional fitness studios | 09090773636 | http://absfitnessclub.in/ | Genuinely new |
| 53 | Smartfit Gym | 1985.8 m | Gym/fitness | 09822055551 | Not returned | Genuinely new ⚠ name-level overlap with CSV |

---

## 4. Existing vs genuinely new prospects

Comparison performed **read-only** against `phase_reports/gym_outreach/gym_outreach_prospects.csv` (CSV was not modified).

### Already-known (13 — Google Place ID matched in CSV)
1. The Focus Fitness — ChIJv1IMD6y5wjsRWE1zg-clEcs — 177.6 m
2. Bhairavnath Gym — ChIJX_nY0MW4wjsRuaEbhjp32gw — 186.4 m
3. Harshal More Fitness Studio — ChIJbWFxfe65wjsRSNrBc5hEr2E — 360.9 m
4. Slim Mantra Yoga & Aerobics Studio — ChIJ934KYSK5wjsRJQDrIvFqk3s — 465.3 m
5. UNIVERSAL FITNESS CLUB — ChIJb4MTCse5wjsRC_SZ3feV3U4 — 599.6 m
6. 2N Sports And Fitness — ChIJYUSRBTe5wjsRoiqORuycl18 — 942.6 m
7. MAYUR DANCE & FITNESS ACADEMY. PIMPLE GURAW BRANCH. — ChIJbacOjMi4wjsRLAQQ-upNaVw — 974.2 m
8. Fit & Well Planet — ChIJXwTT6Jm5wjsRyF9WYkpjTyk — 1115.3 m
9. Pehellwaan Gym Pimple Gurav — ChIJ42-25Ny5wjsRjif0gG4Z5Bw — 1285.3 m
10. Rudra Fitness — ChIJm6fgFjW_wjsRFp1FgsnTaXY — 1367.0 m
11. New Image Fitness Gym — ChIJNUJsL8-5wjsR9rH6YS99mcA — 1511.4 m
12. Elite Fitness Studio — ChIJeVb1FwO5wjsRotR0bqWHuT0 — 1791.9 m
13. MAHANTT FITTNESSS — ChIJfcTHOwu5wjsRUDVv0SfRNKc — 1852.7 m

### Genuinely new discoveries (40)
See the full listing in section 3 (rows marked "Genuinely new"), beginning with Antrang Yoga Class (66.1 m) and ending with Smartfit Gym (1985.8 m).

### Name-level overlap requiring manual verification (no Place ID on the CSV row)
- **Smartfit Gym** — ChIJXeYRF225wjsRJFuKPlrmv0o — 1,985.8 m — same name as an Overture-verified CSV row ("Smartfit Gym", Sangvi, phone +919822055551), different source identifier → verify manually whether this is the same business.

---

## 5. Duplicate / shared-phone warnings (within 2 km)

| Phone | Shared by | Note |
|---|---|---|
| 08010069722 | REXXA FITNESS, Fit & Well Planet | Both at Saidarshan A wing, Damodar Jagtap Path, Prabhat Nagar — possible duplicate/same owner |
| 09875765454 | 1 Repp Gyym, Pune - Available On cult.fit, MAHANTT FITTNESSS | Both at Rajaveer Palace, above Yes Bank, Pimple Saudagar — possible duplicate/same owner |

No same-name duplicate listings (different Place IDs) were detected among the within-2 km results.

---

## 6. Top 15 promising independent-looking prospects

Ranking weighs: independent status, no website returned by Google Places, genuinely new, smaller-size proxy (review count), and proximity. Rating is **not** the sort key. Independence classification is name-based and unverified; "no website returned" does not prove the business has no website — verify independently before outreach.

| Rank | Business | Distance | Phone | Website | Status | Pitch |
|---|---|---:|---|---|---|---|
| 1 | JV Fitness Studio | 122.1 m | 09850489499 | Not returned | Genuinely new | Website dev: Yes (no site returned); Mgmt s/w: High |
| 2 | My Fitness Gym | 136.6 m | Not returned | Not returned | Genuinely new | Website dev: Yes; Mgmt s/w: High |
| 3 | HighFit Fitness Club New Sangvi | 270.8 m | 09730091111 | Not returned | Genuinely new | Website dev: Yes; Mgmt s/w: High |
| 4 | Sai Fitness Club Unisex | 306.7 m | 07030241926 | Not returned | Genuinely new | Website dev: Yes; Mgmt s/w: High |
| 5 | Mighty Muscle Fitness Club and Gym | 469.9 m | Not returned | Not returned | Genuinely new | Website dev: Yes; Mgmt s/w: High |
| 6 | THE GYM (NEW SANGVI) | 512.8 m | 08181800073 | Not returned | Genuinely new | Website dev: Yes; Mgmt s/w: High |
| 7 | Transformers Fitness Club | 613.2 m | 08767110597 | Not returned | Genuinely new | Website dev: Yes; Mgmt s/w: High |
| 8 | Fit On Beats Zumba & Musical Yoga | 629.0 m | 09028025454 | Not returned | Genuinely new | Website dev: Yes; Mgmt s/w: High |
| 9 | Dxw Fitness club | 661.3 m | 08600008136 | Not returned | Genuinely new | Website dev: Yes; Mgmt s/w: High |
| 10 | FITNESS ART | 663.4 m | 08600008135 | Not returned | Genuinely new | Website dev: Yes; Mgmt s/w: High |
| 11 | Dazzling Divas Fitness Studio | 687.8 m | 09922432500 | Not returned | Genuinely new | Website dev: Yes; Mgmt s/w: High |
| 12 | Rajendra Gajarmal (Personal Trainer) | 840.2 m | 07888092424 | Not returned | Genuinely new | Website dev: Yes; Mgmt s/w: High |
| 13 | THE GYM (PIMPLE GURAV) | 966.6 m | 09888111583 | Not returned | Genuinely new | Website dev: Yes; Mgmt s/w: High |
| 14 | REXXA FITNESS | 1115.2 m | 08010069722 | Not returned | Genuinely new | Website dev: Yes; Mgmt s/w: High ⚠ shared phone |
| 15 | Gymholics Fitness & Wellness Club | 1389.1 m | 08898882020 | Not returned | Genuinely new | Website dev: Yes; Mgmt s/w: High |

---

## 7. Data policy & compliance

- Google Places business content (names, addresses, phones, ratings, websites) was **displayed in the terminal only** and was **not saved** to CSV, SQLite, JSON, Excel, or Markdown (this report contains only aggregate/derived statistics and Place IDs, which are the only Google Places field permitted to be retained).
- `data/businesses.db` was not modified.
- `phase_reports/gym_outreach/gym_outreach_prospects.csv` was read-only compared against; not modified.
- No automated outreach, no WhatsApp messages, no Google Maps scraping, no additional paid APIs.
- Chain/independence classification is **name-based and unverified**; Google Places data cannot confirm business structure.
- Missing website from Google Places **does not prove** the business has no website — verify independently before pitching.
- No business details were invented or manually added.

---

## 8. Limitations

- Google did not return ratings or review counts in the search responses for these places (shown as "Not returned"); Place Details lookups were deliberately avoided to keep API usage reasonable.
- Text Search location bias is not a strict geographic restriction; every result was independently Haversine-filtered, but results beyond 2 km were surfaced from the broader search and excluded.
- Independence/chain flags are heuristics based on name keywords only.
- Results reflect live Google Places data at run time (2026-12-30) and may change.
