#!/usr/bin/env python3
"""
Fetch Place Details (opening hours, status) for top beginner gym candidates.

Reuses the existing GooglePlacesSource client (place_details method) - no second client created.
Reads candidates from discovery_results.csv and appends Place Details fields.
"""

from __future__ import annotations

import csv
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from business_finder.config import AppConfig
from business_finder.discovery import GooglePlacesSource

OUTPUT_DIR = "phase_reports/beginner_gym_research"
DISCOVERY_CSV = os.path.join(OUTPUT_DIR, "discovery_results.csv")
DETAILS_CSV = os.path.join(OUTPUT_DIR, "discovery_with_details.csv")

# Top candidates for Place Details - prioritize high ratings, review counts,
# personal training mention, websites, and proximity
CANDIDATE_PLACE_IDS = [
    "ChIJkSSK1XG5wjsRcij6RrJUuCQ",   # JV Fitness Studio - 122m, 4.9/120
    "ChIJUb7CTc-4wjsRJTCavJgzSC8",   # My Fitness Gym - 137m, 3.8/33
    "ChIJv1IMD6y5wjsRWE1zg-clEcs",   # The Focus Fitness - 178m, 4.8/116
    "ChIJX_nY0MW4wjsRuaEbhjp32gw",   # Bhairavnath Gym - 186m, 4.4/134
    "ChIJCU0u7Mi4wjsRD8L6Pna2qec",   # Ritu Singh Fitness - 255m, 5/11
    "ChIJCf5e7si4wjsRfdHZ-e-9n94",   # HighFit Fitness Club - 271m, 4.5/236
    "ChIJrTFCoui5wjsRuSl2WXSVaec",   # Sai Fitness Club - 307m, 4.9/27
    "ChIJbWFxfe65wjsRSNrBc5hEr2E",   # Harshal More Fitness Studio - 361m, 4.3/197
    "ChIJzyPeL8a5wjsRCJcXm00inII",   # Yes2HealthyLife - 374m, 4.9/50
    "ChIJObJnZQC5wjsRzVgPenbxSFE",   # Mighty Muscle - 470m, 5/12
    "ChIJgVBd3L-5wjsRQEe2kzuQzo0",   # THE GYM (NEW SANGVI) - 513m, 4.5/288
    "ChIJq6qqGre4wjsRRdKk6JQyM7c",   # Transformers Fitness Club - 613m, 4.3/268
    "ChIJ0bynuoC5wjsRDPDdEVuzKww",   # Krishna's Gym - 663m, 4.5/133
    "ChIJYUSRBTe5wjsRoiqORuycl18",   # 2N Sports And Fitness - 943m, 4.2/176
    "ChIJkZmWpVe5wjsRQHW05_nQP98",   # THE GYM (PIMPLE GURAV) - 967m, 4.5/417
    "ChIJWx2gUBa5wjsRKDOUJzmpnDA",   # Muscle Time Fitness - 1040m, 4.6/262
    "ChIJ5QWPxbC4wjsRFcX9lgLx3MQ",   # Core Fitness Club - 1283m, 4.7/454
    "ChIJTfTOTmy5wjsRVEjCrZVXK0o",   # Personal Trainer Center | Pratik - 1308m, 5/2
    "ChIJq1mxj_m_wjsRR2ejL3Sl5Vw",   # Gymholics - 1389m, 4.7/240
    "ChIJFWN53vC5wjsRDGJtTMgoPfY",   # Indian fitness club - 1643m, 4.9/638
    "ChIJH1nKJaW5wjsR5FtZOnfjE1E",   # HFI fitness - 1681m, 4.7/256
    "ChIJeVb1FwO5wjsRotR0bqWHuT0",   # Elite Fitness Studio - 1792m, 4.7/198
    "ChIJGw1h4K-4wjsRKdoDQP1XU2k",   # Powerline Gym - 1819m, 4.8/209
    "ChIJhdmBWRm5wjsRIcY10dWiv58",   # 1 Repp Gyym - 1853m, 4.7/216
    "ChIJowP7yjy5wjsRujHWqNdqAEg",   # ABS FITNESS - 1969m, 4.4/103
]

DETAILS_FIELD_MASK = (
    "displayName,formattedAddress,location,rating,userRatingCount,types,"
    "nationalPhoneNumber,internationalPhoneNumber,websiteUri,"
    "currentOpeningHours,regularOpeningHours,priceLevel,businessStatus,"
    "utcOffsetMinutes"
)


def main() -> int:
    config = AppConfig.from_env()
    if not config.api.google_places.enabled or not config.api.google_places.api_key:
        print("ERROR: GOOGLE_PLACES_API_KEY not found in .env / environment.")
        return 1

    source = GooglePlacesSource(config, config.policy)
    if not source.is_available():
        print("ERROR: Google Places source is not available.")
        return 1

    # Read discovery CSV to get existing data
    existing = {}
    with open(DISCOVERY_CSV, "r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            existing[row["place_id"]] = row

    results = []
    requests_before = source.api.requests_made_today

    for i, place_id in enumerate(CANDIDATE_PLACE_IDS, 1):
        if not source.is_available():
            print(f"  [{i}/{len(CANDIDATE_PLACE_IDS)}] {place_id} - source unavailable, stopping")
            break
        print(f"  [{i}/{len(CANDIDATE_PLACE_IDS)}] Fetching Place Details: {place_id} ...", end=" ", flush=True)
        details = source.place_details(place_id, field_mask=DETAILS_FIELD_MASK)
        if details and isinstance(details, dict):
            # Place Details response: place object is at the top level
            # (not wrapped in a "places" key like search responses).
            place = details
            current_hours = place.get("currentOpeningHours", {}) or {}
            regular_hours = place.get("regularOpeningHours", {}) or {}
            result = {
                "place_id": place_id,
                "name": (place.get("displayName", {}) or {}).get("text", ""),
                "address": place.get("formattedAddress", ""),
                "phone": place.get("nationalPhoneNumber") or place.get("internationalPhoneNumber", ""),
                "website": place.get("websiteUri", ""),
                "rating": place.get("rating", ""),
                "review_count": place.get("userRatingCount", ""),
                "business_status": place.get("businessStatus", ""),
                "price_level": place.get("priceLevel", ""),
                "open_now": current_hours.get("openNow", ""),
                "current_hours": "; ".join(current_hours.get("weekdayDescriptions", []) or []),
                "regular_hours": "; ".join(regular_hours.get("weekdayDescriptions", []) or []),
                "utc_offset_minutes": place.get("utcOffsetMinutes", ""),
                "types": "; ".join(place.get("types", []) or []),
                "maps_url": f"https://maps.google.com/?cid={place_id}",
            }
            # Merge with existing discovery data
            if place_id in existing:
                for k, v in existing[place_id].items():
                    if k not in result or not result[k]:
                        result[k] = v
            results.append(result)
            print(f"OK - {result['name']} | open_now={result['open_now']} | status={result['business_status']}")
        else:
            print("FAILED")
        time.sleep(1.0)  # polite delay between Place Details calls

    requests_after = source.api.requests_made_today
    print(f"\nPlace Details requests made: {requests_after - requests_before}")

    # Write details CSV
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    fieldnames = [
        "place_id", "name", "address", "phone", "website", "rating", "review_count",
        "business_status", "price_level", "open_now", "current_hours", "regular_hours",
        "utc_offset_minutes", "types", "maps_url",
        "category_label", "discovery_query", "distance_meters", "distance_km",
        "latitude", "longitude", "within_2km", "yoga_only", "outside_2km",
    ]

    with open(DETAILS_CSV, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for r in results:
            # Fill in missing fields from existing data
            for f in fieldnames:
                if f not in r or not r[f]:
                    r[f] = existing.get(r["place_id"], {}).get(f, "")
            writer.writerow(r)

    print(f"\nDetails CSV written: {DETAILS_CSV} ({len(results)} entries)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
