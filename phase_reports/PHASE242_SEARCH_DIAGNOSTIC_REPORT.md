# Phase 2.4.2 — Google Places Geographic Search Diagnostic

## 1. Exact API Request Behaviour

### Endpoint selection

Both `GooglePlacesSource.discover()` and `GooglePlacesSource.search_page()` use this logic to pick the endpoint:

```python
path = self.api.nearby_search_path if coords else self.api.text_search_path
```

Where:
- `nearby_search_path = ":searchNearby"` → full URL: `https://places.googleapis.com/v1/places:searchNearby`
- `text_search_path = ":searchText"` → full URL: `https://places.googleapis.com/v1/places:searchText`

**Finding:** All five test localities (Aundh, Pimple Gurav, Pimple Saudagar, Sangvi, Dapodi) exist in `LOCALITY_COORDINATES`, so `coords` is never `None`. Every search uses `places:searchNearby` — **never** `places:searchText`. No fallback to Text Search occurs for these localities.

### Request body structure (Nearby Search)

For every search, the POST body sent to `places:searchNearby` is:

```json
{
  "maxResultCount": 20,
  "includedTypes": ["<first mapped Google type>"],
  "locationRestriction": {
    "circle": {
      "center": {"latitude": <lat>, "longitude": <lon>},
      "radius": <radius_meters>
    }
  }
}
```

Where `<radius_meters>` comes from:
- `live_search.py --radius` flag (default 800) → passed to `search_page(radius_meters=...)`
- `search_page()` resolves it as `radius = float(radius_meters or self.api.radius_meters)`
- `self.api.radius_meters` defaults to `2000` (from `GooglePlacesConfig`)

**Verification checklist:**

| Check | Result |
|-------|--------|
| `locationRestriction` used (not `locationBias`) | ✅ Yes — line 521-525 of `discovery.py` |
| Circle centre uses requested locality's coordinates | ✅ Yes — `LOCALITY_COORDINATES.get(locality)` |
| `--radius 800` reaches the API request | ✅ Yes — `radius = float(radius_meters or ...)` = 800.0 |
| Radius expressed in metres | ✅ Yes — Places API expects metres |
| No silent fallback to unrestricted Text Search | ✅ Yes — `if coords` always true for these 5 localities |

### Text Search behaviour (not used for these 5 localities)

When `coords` is `None` (locality not in `LOCALITY_COORDINATES`), the code falls back to:

```python
body["textQuery"] = f"{category} in {locality}, {self.config.city}"
```

**Finding:** In this fallback path, the locality is included **only as text** in the query string. **No geographic restriction is applied.** This is a limitation for unknown localities but does not affect the five test localities.

---

## 2. Locality Coordinates

### `LOCALITY_COORDINATES` (single centre point used by search)

| Locality | Latitude | Longitude |
|----------|----------|-----------|
| Pimple Gurav | 18.6313 | 73.8307 |
| Pimple Saudagar | 18.6123 | 73.8078 |
| Sangvi | 18.5936 | 73.8283 |
| Dapodi | 18.6167 | 73.8333 |
| Aundh | 18.5682 | 73.8106 |

### `LOCALITY_CENTER_POINTS` (5 offset points per locality, not currently used by live search)

Each locality has centre + north/south/east/west points spaced ~0.005° (~550 m) apart.

### Geographic appropriateness assessment

I cannot verify exact ground-truth coordinates without external map data. However, the **pairwise distances** between centres are revealing:

| Pair | Approx. distance |
|------|-----------------|
| Pimple Gurav ↔ Dapodi | ~1.6 km |
| Pimple Gurav ↔ Pimple Saudagar | ~2.8 km |
| Sangvi ↔ Dapodi | ~2.5 km |
| Pimple Saudagar ↔ Dapodi | ~3.3 km |
| Pimple Gurav ↔ Sangvi | ~4.4 km |
| Aundh ↔ Pimple Gurav | ~7.0 km |

**Key observation:** Pimple Gurav and Dapodi centres are only ~1.6 km apart. An 800 m radius around each creates a 1.6 km diameter search zone — the two zones just touch at the midpoint. This means a business located between the two centres could legitimately appear in both searches. More importantly, Google Places `locationRestriction` is a **soft** restriction — Google may return results slightly outside the requested radius, especially when results are sparse within it. This explains why Pimple Gurav searches returned businesses from Bhosari/MIDC (which is northeast of Pimple Gurav, likely beyond 800 m but still returned by Google).

**Note:** I have not independently verified that each coordinate pair sits at the true geographic centre of its named locality. A coordinate error of even 300–500 m could shift results into a neighbouring locality. This should be verified against a map before relying on these coordinates for production use.

---

## 3. Category Handling

### Category → Google type mapping

From `CATEGORY_GOOGLE_TYPES` in `config.py`:

| Category | Mapped Google types (in order) |
|----------|-------------------------------|
| Grocery stores | `grocery_or_supermarket`, `convenience_store` |
| Restaurants and cafes | `restaurant`, `cafe`, `bakery` |
| Clothing stores | `clothing_store`, `shoe_store` |
| Electronics shops | `electronics_store` |
| Automobile garages | `car_repair`, `car_dealer` |

### Search behaviour

`search_page()` iterates through the mapped types:

```python
for gtype in types:
    body = {"maxResultCount": max_results, "includedTypes": [gtype], ...}
    result = self._post(path, body)
    if not result or not isinstance(result, dict):
        continue  # try the next type
    # ... process places ...
    return records, next_page_token  # returns after FIRST successful type
```

**Findings:**

1. **`includedTypes` is used** — not free-text queries. The category is translated to Google's type taxonomy.
2. **First-successful-type returns immediately.** If `grocery_or_supermarket` returns results (even 0 places), the method returns immediately without trying `convenience_store`. If the first type returns HTTP 400 (as happened with `grocery_or_supermarket` for Aundh in the initial test), it falls through to the next type.
3. **Type fallback does NOT change geographic behaviour.** All types use the same `locationRestriction` (same centre, same radius). Only `includedTypes` differs.
4. **No text-query fallback for categories.** Even when a Google type returns 0 results, the code does not fall back to `textQuery` — it simply tries the next type or returns empty.

---

## 4. Locality Validation Review

### `validate_locality_address()` implementation

```python
def validate_locality_address(address, requested_locality):
    addr_lower = address.lower()
    loc_lower = requested_locality.lower()
    if loc_lower in addr_lower:
        return True, f"Address contains '{requested_locality}'"
    # ... check other localities ...
    return False, f"Address does not contain '{requested_locality}'"
```

### False positive analysis

| Concern | Analysis | Risk |
|---------|----------|------|
| **Sangvi vs Sanghvi Nagar** | `"sangvi"` is NOT a substring of `"sanghvi"` (s-a-n-g-v-i vs s-a-n-g-h-v-i). Position 4 differs: 'v' vs 'h'. | ✅ No false positive |
| **Pimple Gurav vs Pimple Saudagar** | `"pimple gurav"` is not a substring of `"pimple saudagar"` — "gurav" ≠ "saudagar". | ✅ No false positive |
| **Locality name as substring of another word** | e.g., "Aundh" appearing inside "XaundhY" — theoretically possible but unlikely in Pune addresses. | ⚠️ Low risk |
| **Two-word locality split across address components** | e.g., "Pimple" in street name, "Gurav" in area — substring match on full "pimple gurav" requires both words adjacent. | ✅ Safe |

### False negative analysis (more significant)

The validator returns `False` whenever the requested locality name is **absent from the address string**. This produces false negatives for:

1. **Businesses geographically within the locality but whose Google-formatted address uses a landmark, pincode, or neighbouring area name instead.** Example: a business in Pimple Gurav with address "MIDC, Bhosari, Pimpri-Chinchwad, 411026" would be marked "outside Pimple Gurav" even if it's physically within Pimple Gurav boundaries.

2. **Addresses in Hindi/Marathi script or abbreviated forms** that don't contain the English locality name.

3. **Businesses near locality boundaries** whose Google address references the adjacent, better-known locality.

### Observed impact

In the Phase 2.4.1 tests, 4 of 5 searches returned **0% in-locality** results. All results were flagged "outside" because none of the returned addresses contained the requested locality name. This is consistent with the validator working as designed — the issue is that Google is returning businesses from Bhosari/MIDC/Pimpri Colony rather than from the requested localities, AND the validator has no way to know whether those businesses are actually inside or outside the locality boundary (it only checks address text).

---

## 5. Implementation Bugs Found

### Bug 1: No hard geographic enforcement (API limitation, not compensated in code)

Google Places `locationRestriction` is documented as a restriction, but Google may return results **outside** the requested radius, particularly when results are sparse within it. The code does not:
- Check the returned `location` (lat/lng) of each place against the locality centre
- Filter out results beyond a strict distance threshold

This means an 800 m radius request can still return businesses from Bhosari MIDC (likely 2–3 km from Pimple Gurav centre).

### Bug 2: `validate_locality_address()` is text-based, not geography-based

It checks whether the locality name string appears in the address. It cannot:
- Confirm a business is actually within locality boundaries
- Reject a business that is geographically outside but whose address happens to mention the locality
- Accept a business that is geographically inside but whose address doesn't mention the locality

### Bug 3: Inconsistent default radius between code paths

| Code path | Default radius |
|-----------|---------------|
| `discover()` (used by `main.py` bulk discovery) | 2000 m (`GooglePlacesConfig.radius_meters`) |
| `search_page()` (used by `live_search.py`) | 800 m (`DEFAULT_RADIUS_METERS`) |

Same API, different default radii. This means `python -m business_finder.main --sources google_places ...` and `python live_search.py ...` can return different results for the same locality/category.

### Bug 4: First-successful-type returns immediately, limiting result diversity

`search_page()` returns after the first type that produces any response (even an empty `places` list). For "Restaurants and cafes", if `restaurant` returns results, `cafe` and `bakery` are never tried. This doesn't affect geographic accuracy but limits result variety.

### Bug 5: No radius validation in `search_page()` method itself

The `radius_meters` parameter is passed directly to the API without bounds checking. Places API Nearby Search has a maximum radius of 50,000 m. The CLI validates 1–50,000 but the method does not, so direct API usage could pass invalid values.

---

## 6. Recommended Correction

### Immediate (no code change, operational)

1. **Verify coordinates against a map.** Confirm each `LOCALITY_COORDINATES` entry sits at the true centre of its named locality. Adjust if any are off by more than ~200 m.

2. **Use Text Search for locality-targeted queries.** Instead of (or in addition to) Nearby Search, use `places:searchText` with `textQuery=f"{category} in {locality}, Pune, Maharashtra, India"`. Text Search with a specific locality name often returns more geographically relevant results than a proximity circle.

3. **Increase radius for sparsely-mapped localities.** Aundh returned only 1 result at 800 m. Consider 1500–2000 m for localities with fewer mapped businesses, accepting some locality leakage.

### Code changes (deferred per user instruction)

1. **Add coordinate-based post-filtering.** After receiving results, calculate the great-circle distance from each place's `location.lat/lng` to the locality centre. Filter out results beyond a strict threshold (e.g., 1000 m). This compensates for Google's soft radius enforcement.

2. **Enhance `validate_locality_address()` with coordinate distance.** Use the returned `location` coordinates as the primary geographic check, with address-text matching as a secondary signal.

3. **Unify default radius.** Make `discover()` and `search_page()` use the same default (e.g., 1000 m).

4. **Add radius validation in `search_page()`.** Clamp `radius_meters` to Places API limits (1–50,000 m).

5. **Consider multiple centre points.** Use `LOCALITY_CENTER_POINTS` to run multiple smaller-radius searches per locality, improving boundary coverage without excessive overlap.

---

## 7. Summary

| Aspect | Status |
|--------|--------|
| Endpoint | `places:searchNearby` (correct, colon-prefixed path) |
| Geographic restriction | `locationRestriction` circle (soft — Google may return outside radius) |
| Radius enforcement | Not hard-enforced; no post-filtering by returned coordinates |
| Coordinates | 5 locality centres defined; pairwise distances as close as 1.6 km (Pimple Gurav ↔ Dapodi) |
| Category search | `includedTypes` with first-successful-type return; no geographic impact from type fallback |
| Locality validation | Substring match on address text only; false negatives likely |
| Radius consistency | `discover()` = 2000 m, `search_page()` = 800 m (inconsistent) |
| Test results (5 searches) | 68 total results, 1 in locality (~1.5% accuracy) |

The core problem is not a single code bug but a combination of: (a) Google's soft geographic restriction, (b) adjacent localities being very close together, and (c) a text-based validator that cannot confirm actual geographic membership. Addressing this requires coordinate-based post-filtering and/or Text Search with locality-scoped queries.