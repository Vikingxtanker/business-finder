# Google Places API Compliance Review

**Date:** 2026-12-28  
**Source:** Google Maps Platform Service Specific Terms, Places API Policies  
**Status:** Configured but NOT activated — no API key provided, no live calls made, no charges incurred

---

## Key compliance findings

### 1. What may be stored indefinitely
**Place IDs only.** Google's Places API policies explicitly exempt the place ID from caching restrictions. Place ID values may be stored permanently and used to re-request fresh place details later.

In our implementation: `raw_data.place_id` (and `source_url` = `https://maps.google.com/?cid=<place_id>`) may be stored without restriction.

### 2. What may NOT be permanently stored
The following Google Places response fields are subject to caching/storage limits and must NOT be placed in the unrestricted prospect database unless a suitable agreement authorizes it:

| Field | Restriction |
|-------|-------------|
| Business name (`displayName`) | Not cacheable for persistent storage |
| Address (`formattedAddress`) | Not cacheable for persistent storage |
| Phone (`nationalPhoneNumber`, `internationalPhoneNumber`) | Not cacheable |
| Website (`websiteUri`) | Not cacheable |
| Coordinates (`location`) | May be cached for up to 30 consecutive calendar days only |
| Types, ratings, price level, etc. | Not cacheable |

### 3. Attribution requirements
Google Maps Platform attribution is required when displaying Places data:
- Google Maps logo (preferred) or "Google Maps" text where space is limited
- Author credit on reviews and photos

### 4. Place ID refresh
Stored place IDs should be refreshed every 12 months through a free ID-only Place Details request to keep them valid.

### 5. Pricing implications
Our field mask limits responses to Basic + Contact data types:
```
places.id,places.displayName,places.formattedAddress,
places.location,places.types,places.websiteUri,
places.nationalPhoneNumber,places.internationalPhoneNumber
```
Atmosphere fields (priceLevel, rating, userRatingCount, etc.) cost more and are omitted by default. `max_daily_requests` (default 50) and `max_daily_cost_usd` (default 5.0) provide spending guards.

---

## Our implementation decision

**Google Places is configured but not activated.** Before any key is added and any live call is made:

1. **Do not store name/address/phone/website from Google Places into the unrestricted `businesses` table.** These fields are restricted from persistent storage.
2. **Only store `place_id`** (exempt from caching restrictions) and use it as a reference key.
3. **Use Google Places results for live display with attribution**, not as a permanent prospect source.
4. **Obtain explicit legal review** before exporting any Google Places content into an unrestricted prospect database.

### Recommended architecture if activated

| Data | Storage | Rationale |
|------|---------|-----------|
| `place_id` | `raw_data.place_id` (permanent) | Exempt from caching restrictions |
| `source_url` (maps.google.com link) | `source_url` (permanent) | Reference link to Google |
| name, address, phone, website | NOT stored permanently | Restricted fields |
| coordinates | `raw_data.location` (max 30 days) | 30-day cache limit |
| All other fields | Not stored | Restricted fields |

If the user wants to use Google Places as a discovery source, the compliant approach is:
1. Query Google Places with field mask
2. Extract `place_id` only
3. Store `place_id` as a "lead reference" 
4. Re-fetch fresh details on-demand with attribution when displaying to the user

### Sources
- [Places API Policies](https://developers.google.com/maps/documentation/places/web-service/policies)
- [Google Maps Platform Service Specific Terms](https://cloud.google.com/maps-platform/terms/maps-service-terms)
- [Place IDs guide - save and refresh](https://developers.google.com/maps/documentation/places/web-service/place-id#save-id)
