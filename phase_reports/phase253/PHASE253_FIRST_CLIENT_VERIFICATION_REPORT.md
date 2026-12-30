# Phase 2.5.3 — Targeted First-Client Prospect Verification

## Objective

Independently validate the five first-client prospects selected in Phase 2.3.3.1 using the existing Google Places Live Search interface (Phase 2.4) for individual, interactive lookups.

## Methodology

For each prospect:
1. Retrieved the original Overture record from `data/businesses.db` (read-only).
2. Performed an individual Google Places Live Search using `live_search.py` with the appropriate locality, category, 800 m radius, and 20-result limit.
3. Compared the displayed Google result with the original Overture record.
4. Checked name, locality, address, business category, and publicly displayed contact information.
5. Recorded whether the identity appears to match, partially match, or cannot be established.

No Google Places content was persisted to SQLite, CSV, or any external dataset. The original database was not modified.

---

## Prospect 1 — AM's Fitness (Aundh, Gyms)

### Original Overture record

| Field | Value |
|-------|-------|
| Name | AM's Fitness |
| Category | Gyms |
| Locality | Aundh |
| Address | Sr.No-13/1, opposite Shitole Petrol Pump |
| Phone | +919823219092 |
| Website | None |
| Overture confidence | 0.924 |
| Overture basic_category | gym |
| Source record ID | overture:5b619540-d802-430f-a7ca-8d1fe96c02d5 |

### Google Places live search result

Searched: Locality="Aundh", Category="Gyms", Radius=800 m, Limit=20

Result #8 of 12:

| Field | Value |
|-------|-------|
| Name | AM's Fitness Unisex Gym |
| Category | Gyms |
| Locality (Google) | Aundh |
| Address | Sr.No-13/1, opposite Shitole Petrol Pump, Shitole Nagar, Old Sangvi, Pune, Pimpri-Chinchwad, Maharashtra 411027, India |
| Phone | 09823219092 |
| Website | https://instagram.com/ams_fitness_?igshid=YWJhMjlhZTc= |
| Place ID | ChIJl6oNcTW_wjsRGr-cQbV83wY |
| Distance from centre | 742 m |

### Comparison

| Field | Overture | Google Places | Match? |
|-------|----------|---------------|--------|
| Name | AM's Fitness | AM's Fitness Unisex Gym | ✅ Yes (same business, "Unisex Gym" is a descriptor) |
| Address | Sr.No-13/1, opposite Shitole Petrol Pump | Sr.No-13/1, opposite Shitole Petrol Pump, Shitole Nagar, Old Sangvi, Pune... | ✅ Yes (exact address match; Google adds locality detail) |
| Phone | +919823219092 | 09823219092 | ✅ Yes (same number, different formatting) |
| Website | None | Instagram profile | ✅ Additional contact channel found |
| Category | Gyms | Gyms | ✅ Yes |

**Locality note:** Google Places lists the address locality as "Old Sangvi" while Overture lists "Aundh". This is a known boundary overlap between Aundh and Old Sangvi (both localities are adjacent). The address itself (`Sr.No-13/1, opposite Shitole Petrol Pump`) is identical in both records, confirming they refer to the same physical location.

### Verification assessment

**Status: CONFIRMED MATCH**

- Identity verified: name, address, and phone all correspond between Overture and Google Places.
- Additional evidence: Instagram presence (`instagram.com/ams_fitness_`) confirms an active online presence.
- No evidence of closure, name change, or duplicate branch.

---

## Prospect 2 — Zunzunwala Dental Clinic (Pimple Gurav, Unmapped)

### Original Overture record

| Field | Value |
|-------|-------|
| Name | Zunzunwala dental clinic |
| Category | Unmapped |
| Locality | Pimple Gurav |
| Address | Sai chouk ,pimpri, pune |
| Phone | None |
| Website | None |
| Overture confidence | Not available in summary |
| Source record ID | overture record found via partial name match |

### Google Places live search

Searched: Locality="Pimple Gurav", Category="Professional services", Radius=800 m, Limit=20 — **No match**

Searched: Locality="Pimple Gurav", Category="Retail shops", Radius=800 m, Limit=20 — **No match**

None of the 40 results across both searches contained "Zunzunwala", "Dental", or "Clinic" in the name.

### Verification assessment

**Status: CANNOT BE ESTABLISHED**

- The business does not appear in Google Places results for Pimple Gurav under either the Professional services or Retail shops categories.
- Dental clinics may be listed under Google healthcare types (dentist, doctor, clinic, healthcare) that are not covered by any of the 15 project categories used in the live-search interface.
- Possible explanations: not listed on Google Places, closed, renamed, or listed under a different name.
- No name change, closure, alternate listing, or duplicate branch can be confirmed or ruled out based on available evidence.

---

## Prospect 3 — Chirag House of Furniture (Pimple Saudagar, Furniture stores)

### Original Overture record

| Field | Value |
|-------|-------|
| Name | Chirag House of Furniture |
| Category | Furniture stores |
| Locality | Pimple Saudagar |
| Address | A-56 Rented Quarters, Near Sai Chowk Shanni Mandir, Road |
| Phone | +919850690717 |
| Website | None |
| Overture confidence | 0.968 |
| Overture basic_category | hardware_home_and_garden_store |
| Source record ID | overture:05c266bb-2349-4be7-8ebb-cb1d81654e61 |

### Google Places live search

Searched: Locality="Pimple Saudagar", Category="Furniture stores", Radius=800 m, Limit=20 — **No match**

None of the 20 results contained "Chirag", "Furniture", or "House of Furniture" in the name. Results included Wooden Street, Angel Home Decor, KPS Interiors, IFB Point, Sleepwell Gallery, and other furniture retailers — but not Chirag House of Furniture.

### Verification assessment

**Status: CANNOT BE ESTABLISHED**

- The business does not appear in Google Places results for Pimple Saudagar under the Furniture stores category.
- Possible explanations: not listed on Google Places, closed, renamed, or listed under a different name.
- No name change, closure, alternate listing, or duplicate branch can be confirmed or ruled out.

---

## Prospect 4 — Anil Digital Photo Studio (Pimple Saudagar, Unmapped)

### Original Overture record

| Field | Value |
|-------|-------|
| Name | Anil Digital Photo Studio |
| Category | Unmapped |
| Locality | Pimple Saudagar |
| Address | Jn Road |
| Phone | +919021226442 |
| Website | None |
| Overture confidence | 0.722 |
| Overture basic_category | shopping |
| Source record ID | overture:6aaba719-98d0-4113-97fb-ba4197f831b2 |

### Google Places live search

Searched: Locality="Pimple Saudagar", Category="Professional services", Radius=800 m, Limit=20 — **No match**

None of the 20 results contained "Anil", "Digital", "Photo", or "Studio" in the name. Results included Fashion Factory, Westside, Vijay Sales, Reliance Digital, Pantaloons, Starbucks, and other retail/professional businesses — but not Anil Digital Photo Studio.

### Verification assessment

**Status: CANNOT BE ESTABLISHED**

- The business does not appear in Google Places results for Pimple Saudagar under the Professional services category.
- Photo studios may be listed under Google types (photographer, photo studio, camera store) not covered by the 15 project categories.
- Possible explanations: not listed on Google Places, closed, renamed, or listed under a different name.
- No name change, closure, alternate listing, or duplicate branch can be confirmed or ruled out.

---

## Prospect 5 — Sreelaxmi Machine Tools & Gear (Dapodi, Unmapped)

### Original Overture record

| Field | Value |
|-------|-------|
| Name | Sreelaxmi Machine Tools & Gear |
| Category | Unmapped |
| Locality | Dapodi |
| Address | 114, 1/4, Madan Engg, General Block, C/O |
| Phone | +919890885142 |
| Website | None |
| Overture confidence | 0.830 |
| Overture basic_category | manufacturer |
| Source record ID | overture:93d85870-05d0-4ec4-892e-37b84ecb9fa4 |

### Google Places live search

Searched: Locality="Dapodi", Category="Automobile garages", Radius=800 m, Limit=20 — **No match**

None of the 20 results contained "Sreelaxmi", "Machine Tools", or "Gear" in the name. Results included Auto Antariksh, Siddhi Motors, M/S Samrat Automobiles, Indane, Ampere Electric Scooter, and other auto garages — but not Sreelaxmi Machine Tools & Gear.

### Verification assessment

**Status: CANNOT BE ESTABLISHED**

- The business does not appear in Google Places results for Dapodi under the Automobile garages category.
- Machine tools/gear manufacturing may be listed under Google types (hardware store, industrial goods, machinery) not covered by the 15 project categories. The Overture basic_category is "manufacturer" which has no direct project-category equivalent.
- Possible explanations: not listed on Google Places, closed, renamed, or listed under a different name.
- No name change, closure, alternate listing, or duplicate branch can be confirmed or ruled out.

---

## Five-Business Comparison Table

| # | Prospect | Locality | Overture Category | Google Places Found? | Match Status | Key Evidence |
|---|----------|----------|-------------------|---------------------|--------------|--------------|
| 1 | AM's Fitness | Aundh | Gyms | ✅ Yes | **Confirmed match** | Address: Sr.No-13/1, opposite Shitole Petrol Pump (exact); Phone: 09823219092 (exact); Instagram: ams_fitness_ |
| 2 | Zunzunwala Dental Clinic | Pimple Gurav | Unmapped | ❌ No | Cannot be established | Not found in Google Places (Professional services, Retail shops) |
| 3 | Chirag House of Furniture | Pimple Saudagar | Furniture stores | ❌ No | Cannot be established | Not found in Google Places (Furniture stores) |
| 4 | Anil Digital Photo Studio | Pimple Saudagar | Unmapped | ❌ No | Cannot be established | Not found in Google Places (Professional services) |
| 5 | Sreelaxmi Machine Tools & Gear | Dapodi | Unmapped | ❌ No | Cannot be established | Not found in Google Places (Automobile garages) |

---

## Evidence Summary

### Verified observations (fact-checked against Google Places)

1. **AM's Fitness** exists at `Sr.No-13/1, opposite Shitole Petrol Pump` with phone `09823219092` and an Instagram profile (`instagram.com/ams_fitness_`). The Overture record and Google Places listing refer to the same business.

### Unresolved questions

2. **Zunzunwala Dental Clinic** — Not found in Google Places. May not be listed, may be closed, may be renamed, or may be listed under a healthcare Google type not covered by the 15 project categories. No phone or website in Overture record to aid independent search.

3. **Chirag House of Furniture** — Not found in Google Places Furniture stores results for Pimple Saudagar (20 results checked). Overture phone `+919850690717` could not be independently verified.

4. **Anil Digital Photo Studio** — Not found in Google Places Professional services results for Pimple Saudagar (20 results checked). Overture phone `+919021226442` could not be independently verified.

5. **Sreelaxmi Machine Tools & Gear** — Not found in Google Places Automobile garages results for Dapodi (20 results checked). Overture phone `+919890885142` could not be independently verified.

---

## Recommendation

**AM's Fitness (Aundh) is the strongest candidate for first contact.**

### Rationale

| Criterion | AM's Fitness | Other 4 prospects |
|-----------|-------------|-------------------|
| Identity confirmed via Google Places | ✅ Yes | ❌ No (none found) |
| Address verified | ✅ Yes (exact match) | ❌ No |
| Phone verified | ✅ Yes (exact match) | ❌ No |
| Website/social media | ✅ Yes (Instagram) | ❌ No |
| Category alignment | ✅ Gyms → Gyms | ⚠️ Unmapped / unclear |
| Overture confidence | 0.924 (high) | 0.722–0.968 (mixed) |
| Evidence of active operation | ✅ Instagram presence | ❌ No online presence found |

AM's Fitness is the only prospect with independent confirmation that the business exists, operates at the listed address, and has a reachable phone number and social media presence. The other four prospects could not be located in Google Places, which means their existence, current operation, and contact details cannot be verified from available public sources.

### Recommended first-contact approach

Contact AM's Fitness at phone `09823219092` or via Instagram `@ams_fitness_`. Reference the verified address (`Sr.No-13/1, opposite Shitole Petrol Pump, Aundh/Old Sangvi boundary area`) to confirm you have the correct location before discussing any service offering.

---

## Restrictions Honored

- ✅ `data/businesses.db` treated as read-only — no records modified
- ✅ No Google Places content persisted to SQLite, CSV, JSON, or any external dataset
- ✅ Individual interactive lookups only — no bulk database search
- ✅ No business contact or outreach performed
- ✅ No missing information invented
- ✅ Existing prospect rankings and records preserved
- ✅ Original Phase 2.5, 2.5.1, and 2.5.2 files preserved unchanged
