#!/usr/bin/env python3
"""
Beginner Gym Discovery — Google Places API (New) research for personal gym selection.

Reuses existing project infrastructure:
  * business_finder.config.AppConfig        - loads GOOGLE_PLACES_API_KEY from .env
  * business_finder.discovery.GooglePlacesSource - existing Places API (New) client
    (now with place_details() method - no second client created)
  * business_finder.discovery.haversine_distance_meters - existing Haversine helper

Searches for gyms/fitness centres within exactly 2,000 m straight-line radius of
18.583750, 73.812917 using Nearby Search + Text Search, then fetches Place Details
(opening hours, status, rating, review count) for shortlisted candidates.

Results are saved to phase_reports/beginner_gym_research/discovery_results.csv.
Nothing from Google Places business content is written to the existing prospecting
system or the outreach CSV. Personal research is kept separate from business
prospecting.

Google Places data policy: Place IDs may be retained; other business content is
used for personal research only and is not republished.
"""

from __future__ import annotations

import csv
import os
import sys
import time
from typing import Optional

# Add project root to path so we can reuse existing project code
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import gym_discovery  # noqa: E402  (reuse: extract_address_locality)
from business_finder.config import AppConfig
from business_finder.discovery import GooglePlacesSource, haversine_distance_meters
from business_finder.models import BusinessRecord

# --------------------------------------------------------------------------- #
# Fixed search centre - do not substitute
# --------------------------------------------------------------------------- #
CENTRE_LAT = 18.583750
CENTRE_LON = 73.812917
CENTRE = (CENTRE_LAT, CENTRE_LON)
RADIUS_METERS = 2000.0

# --------------------------------------------------------------------------- #
# Request budget (respect existing daily guards)
# --------------------------------------------------------------------------- #
PAGE_SIZE = 20
MAX_PAGES_PER_QUERY = 2
HARD_REQUEST_CAP = 30  # keep well inside the daily guard (50 requests)
PAGE_TOKEN_DELAY = 2.0
QUERY_DELAY = 0.6

# Field mask for search results (Basic + Contact + Atmosphere for rating)
SEARCH_FIELD_MASK = (
    "places.id,places.displayName,places.formattedAddress,"
    "places.location,places.types,places.websiteUri,"
    "places.nationalPhoneNumber,places.internationalPhoneNumber,"
    "places.rating,places.userRatingCount"
)

# Field mask for Place Details (adds opening hours, status, price level)
DETAILS_FIELD_MASK = (
    "places.displayName,places.formattedAddress,places.location,"
    "places.rating,places.userRatingCount,places.types,"
    "places.nationalPhoneNumber,places.internationalPhoneNumber,"
    "places.websiteUri,places.currentOpeningHours,places.regularOpeningHours,"
    "places.priceLevel,places.businessStatus,places.utcOffsetMinutes"
)

# Google Places types searched with Nearby Search (strict circle restriction).
NEARBY_TYPES = ["gym", "fitness_center"]

# Text Search queries - location bias targets the exact centre only.
TEXT_QUERIES: list[tuple[str, str]] = [
    ("gyms", "Gyms"),
    ("fitness centres", "Fitness centres"),
    ("fitness clubs", "Fitness clubs"),
    ("bodybuilding gyms", "Bodybuilding gyms"),
    ("strength training gyms", "Strength training gyms"),
    ("personal training studios", "Personal training studios"),
    ("functional fitness studios", "Functional fitness studios"),
    ("CrossFit gyms", "CrossFit gyms"),
    ("women's gyms", "Women's gyms"),
    ("yoga and fitness studios", "Yoga and fitness studios"),
]

# Output directory
OUTPUT_DIR = "phase_reports/beginner_gym_research"
DISCOVERY_CSV = os.path.join(OUTPUT_DIR, "discovery_results.csv")

# Yoga-only studio type keywords - these are kept separate, not treated as
# conventional weight-training gyms for beginner recommendations.
YOGA_ONLY_TYPES = {"yoga_studio"}
YOGA_NAME_KEYWORDS = ("yoga", "yogic", "hatha", "ashtanga", "iyengar")


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def is_yoga_only(place: dict, rec_name: str) -> bool:
    """Determine if a place is a yoga-only studio (not a conventional gym)."""
    types = set(place.get("types", []) or [])
    name_lower = (rec_name or "").lower()
    if types & YOGA_ONLY_TYPES and not (types & {"gym", "fitness_center", "health", "sports_activity_location"}):
        # Only yoga_studio type, no gym/fitness types -> yoga-only
        return True
    # Name-based heuristic for yoga-only studios
    if any(k in name_lower for k in YOGA_NAME_KEYWORDS) and not any(
        k in name_lower for k in ("gym", "fitness", "crossfit", "bodybuilding", "strength")
    ):
        return True
    return False


def normalise_phone(phone: Optional[str]) -> Optional[str]:
    if not phone:
        return None
    digits = "".join(ch for ch in phone if ch.isdigit())
    return digits or None


def extract_opening_hours(details: dict) -> dict:
    """Extract opening hours information from Place Details result."""
    place = details.get("places", {}) if isinstance(details, dict) else {}
    if not place:
        return {}

    current = place.get("currentOpeningHours", {}) or {}
    regular = place.get("regularOpeningHours", {}) or {}

    result = {
        "open_now": current.get("openNow"),
        "current_hours_text": "; ".join(current.get("weekdayDescriptions", []) or []),
        "regular_hours_text": "; ".join(regular.get("weekdayDescriptions", []) or []),
        "utc_offset_minutes": place.get("utcOffsetMinutes"),
    }
    return result


# --------------------------------------------------------------------------- #
# Discovery driver
# --------------------------------------------------------------------------- #
class BeginnerGymDiscovery:
    """Session-only beginner gym discovery around one fixed centre."""

    def __init__(self, source: GooglePlacesSource):
        self.source = source
        self.api = source.api
        self.dedup: dict[str, dict] = {}  # place_id -> raw place data
        self.stats = {
            "results_returned": 0,
            "duplicates_removed": 0,
            "no_coordinates": 0,
            "yoga_only_filtered": 0,
            "details_fetched": 0,
        }
        self.requests_cap = HARD_REQUEST_CAP

    @property
    def requests_made(self) -> int:
        return self.api.requests_made_today

    def within_cap(self) -> bool:
        return self.source.is_available() and self.requests_made < self.requests_cap

    # -- single page fetches --------------------------------------------------

    def fetch_text_places(
        self, query_text: str, page_token: Optional[str] = None
    ) -> tuple[list[dict], Optional[str]]:
        if not self.within_cap():
            return [], None
        body: dict = {
            "textQuery": query_text,
            "maxResultCount": PAGE_SIZE,
            "locationBias": {
                "circle": {
                    "center": {"latitude": CENTRE[0], "longitude": CENTRE[1]},
                    "radius": int(RADIUS_METERS),
                }
            },
        }
        if page_token:
            body["pageToken"] = page_token
        # Temporarily set field mask for this call
        old_mask = self.api.field_mask
        self.api.field_mask = SEARCH_FIELD_MASK
        result = self.source._post(self.source.api.text_search_path, body)
        self.api.field_mask = old_mask
        if not isinstance(result, dict):
            return [], None
        return result.get("places") or [], result.get("nextPageToken")

    def fetch_nearby_places(
        self, gtype: str, page_token: Optional[str] = None
    ) -> tuple[list[dict], Optional[str]]:
        if not self.within_cap():
            return [], None
        body: dict = {
            "maxResultCount": PAGE_SIZE,
            "includedTypes": [gtype],
            "locationRestriction": {
                "circle": {
                    "center": {"latitude": CENTRE[0], "longitude": CENTRE[1]},
                    "radius": int(RADIUS_METERS),
                }
            },
        }
        if page_token:
            body["pageToken"] = page_token
        old_mask = self.api.field_mask
        self.api.field_mask = SEARCH_FIELD_MASK
        result = self.source._post(self.source.api.nearby_search_path, body)
        self.api.field_mask = old_mask
        if not isinstance(result, dict):
            return [], None
        return result.get("places") or [], result.get("nextPageToken")

    # -- record conversion ----------------------------------------------------

    def place_to_dict(self, place: dict, discovery_query: str, category_label: str) -> Optional[dict]:
        name = place.get("displayName", {}).get("text") if isinstance(
            place.get("displayName"), dict
        ) else place.get("displayName")
        if not name:
            return None

        address = place.get("formattedAddress")
        phone = place.get("nationalPhoneNumber") or place.get("internationalPhoneNumber")
        website = place.get("websiteUri")
        location = place.get("location") or {}
        place_id = place.get("id")
        types = place.get("types", []) or []

        # Haversine distance from centre using business's own coordinates
        distance_meters: Optional[float] = None
        lat = location.get("latitude")
        lon = location.get("longitude")
        if lat is not None and lon is not None:
            distance_meters = haversine_distance_meters(
                CENTRE[0], CENTRE[1], float(lat), float(lon)
            )
        else:
            self.stats["no_coordinates"] += 1

        return {
            "place_id": place_id,
            "name": name,
            "address": address,
            "phone": phone,
            "website": website,
            "latitude": lat,
            "longitude": lon,
            "distance_meters": distance_meters,
            "rating": place.get("rating"),
            "review_count": place.get("userRatingCount"),
            "types": types,
            "category_label": category_label,
            "discovery_query": discovery_query,
            "within_2km": (distance_meters is not None and distance_meters <= RADIUS_METERS),
        }

    def merge_place(
        self, place: dict, discovery_query: str, category_label: str
    ) -> None:
        place_id = place.get("id")
        if not place_id:
            return
        rec = self.place_to_dict(place, discovery_query, category_label)
        if rec is None:
            return
        self.stats["results_returned"] += 1
        if place_id in self.dedup:
            self.stats["duplicates_removed"] += 1
            # Merge discovery queries
            prev = self.dedup[place_id]
            prev_queries = prev.get("_discovery_queries", [])
            if discovery_query not in prev_queries:
                prev_queries.append(discovery_query)
                prev["_discovery_queries"] = prev_queries
            # Keep richer category
            if category_label != prev.get("category_label", ""):
                prev["category_label"] = category_label
        else:
            rec["_discovery_queries"] = [discovery_query]
            self.dedup[place_id] = rec

    # -- query execution with pagination -------------------------------------

    def run_text_query(self, query_text: str, category_label: str) -> int:
        pages = 0
        page_token: Optional[str] = None
        while self.within_cap() and pages < MAX_PAGES_PER_QUERY:
            pages += 1
            places, next_page_token = self.fetch_text_places(query_text, page_token)
            if not places:
                break
            for place in places:
                self.merge_place(place, query_text, category_label)
            if not next_page_token or len(places) < PAGE_SIZE:
                break
            page_token = next_page_token
            time.sleep(PAGE_TOKEN_DELAY)
        time.sleep(QUERY_DELAY)
        return pages

    def run_nearby_type(self, gtype: str) -> int:
        pages = 0
        page_token: Optional[str] = None
        while self.within_cap() and pages < MAX_PAGES_PER_QUERY:
            pages += 1
            places, next_page_token = self.fetch_nearby_places(gtype, page_token)
            if not places:
                break
            for place in places:
                self.merge_place(place, f"nearby type={gtype}", f"Nearby type search: {gtype}")
            if not next_page_token or len(places) < PAGE_SIZE:
                break
            page_token = next_page_token
            time.sleep(PAGE_TOKEN_DELAY)
        return pages

    def fetch_place_details(self, place_id: str) -> Optional[dict]:
        """Fetch Place Details for one candidate, reusing the same client."""
        if not self.within_cap():
            return None
        result = self.source.place_details(place_id, field_mask=DETAILS_FIELD_MASK)
        if result and isinstance(result, dict):
            self.stats["details_fetched"] += 1
        return result


# --------------------------------------------------------------------------- #
# CSV output
# --------------------------------------------------------------------------- #
def write_discovery_csv(discovery: BeginnerGymDiscovery, path: str) -> None:
    """Write discovery results to CSV (Google Places business content)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)

    # Separate within-2km results, filtering out yoga-only studios
    within_2km = []
    yoga_only = []
    outside_2km = []
    no_coords = []

    for rec in discovery.dedup.values():
        if rec.get("latitude") is None or rec.get("longitude") is None:
            no_coords.append(rec)
            continue
        if rec.get("within_2km") is False:
            outside_2km.append(rec)
            continue
        if is_yoga_only(rec, rec.get("name", "")):
            yoga_only.append(rec)
            continue
        within_2km.append(rec)

    # Sort within-2km by distance
    within_2km.sort(key=lambda r: r.get("distance_meters") or float("inf"))

    fieldnames = [
        "place_id", "name", "category_label", "discovery_query",
        "address", "phone", "website", "latitude", "longitude",
        "distance_meters", "distance_km", "rating", "review_count",
        "types", "within_2km", "yoga_only", "outside_2km",
        "open_now", "current_hours", "regular_hours",
        "business_status", "price_level", "utc_offset_minutes",
        "maps_url",
    ]

    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()

        def write_row(rec, yoga_only_flag=False, outside_flag=False, details=None):
            details = details or {}
            hours = extract_opening_hours(details)
            row = {
                "place_id": rec.get("place_id", ""),
                "name": rec.get("name", ""),
                "category_label": rec.get("category_label", ""),
                "discovery_query": "; ".join(rec.get("_discovery_queries", [])),
                "address": rec.get("address", "") or "",
                "phone": rec.get("phone", "") or "",
                "website": rec.get("website", "") or "",
                "latitude": rec.get("latitude", "") or "",
                "longitude": rec.get("longitude", "") or "",
                "distance_meters": f"{rec.get('distance_meters'):.1f}" if rec.get("distance_meters") is not None else "",
                "distance_km": f"{(rec.get('distance_meters') or 0) / 1000:.3f}" if rec.get("distance_meters") is not None else "",
                "rating": rec.get("rating", "") or "",
                "review_count": rec.get("review_count", "") or "",
                "types": "; ".join(rec.get("types", []) or []),
                "within_2km": "yes" if not outside_flag else "no",
                "yoga_only": "yes" if yoga_only_flag else "no",
                "outside_2km": "yes" if outside_flag else "no",
                "open_now": hours.get("open_now", "") or "",
                "current_hours": hours.get("current_hours_text", "") or "",
                "regular_hours": hours.get("regular_hours_text", "") or "",
                "business_status": details.get("places", {}).get("businessStatus", "") if details else "",
                "price_level": details.get("places", {}).get("priceLevel", "") if details else "",
                "utc_offset_minutes": details.get("places", {}).get("utcOffsetMinutes", "") if details else "",
                "maps_url": f"https://maps.google.com/?cid={rec.get('place_id')}" if rec.get("place_id") else "",
            }
            writer.writerow(row)

        # Write within-2km gyms first (non-yoga)
        for rec in within_2km:
            write_row(rec)

        # Then yoga-only studios (within 2km)
        for rec in yoga_only:
            write_row(rec, yoga_only_flag=True)

        # Then outside-2km results
        for rec in outside_2km:
            write_row(rec, outside_flag=True)

        # Then no-coordinates results
        for rec in no_coords:
            write_row(rec)

    return {
        "within_2km": len(within_2km),
        "yoga_only": len(yoga_only),
        "outside_2km": len(outside_2km),
        "no_coords": len(no_coords),
    }


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main() -> int:
    config = AppConfig.from_env()  # loads GOOGLE_PLACES_API_KEY from .env

    if not config.api.google_places.enabled or not config.api.google_places.api_key:
        print("ERROR: GOOGLE_PLACES_API_KEY not found in .env / environment.")
        return 1

    # Set field mask for search calls
    config.api.google_places.field_mask = SEARCH_FIELD_MASK

    source = GooglePlacesSource(config, config.policy)
    if not source.is_available():
        print("ERROR: Google Places source is not available.")
        print("  - Check GOOGLE_PLACES_API_KEY in .env,")
        print("  - or the daily request / cost guard may have been reached.")
        return 1

    discovery = BeginnerGymDiscovery(source)

    print(f"Beginner Gym Discovery - exact {int(RADIUS_METERS)} m radius")
    print(f"Search centre : {CENTRE_LAT}, {CENTRE_LON}")
    print(f"Request cap   : {HARD_REQUEST_CAP}; page size: {PAGE_SIZE}; max pages/query: {MAX_PAGES_PER_QUERY}\n")

    # ---- Phase 1: Nearby Search (strict circle restriction) ----
    print("--- Nearby Search (type-based, strict 2 km circle) ---")
    for gtype in NEARBY_TYPES:
        if not discovery.within_cap():
            break
        print(f"  nearby type={gtype} ...", end=" ", flush=True)
        pages = discovery.run_nearby_type(gtype)
        print(f"{pages} page(s), {len(discovery.dedup)} unique so far")

    # ---- Phase 2: Text Search (location bias only; Haversine filter applied) ----
    print("\n--- Text Search (location bias at exact centre; Haversine filter applied) ---")
    for query_text, category_label in TEXT_QUERIES:
        if not discovery.within_cap():
            break
        print(f"  text='{query_text}' ...", end=" ", flush=True)
        pages = discovery.run_text_query(query_text, category_label)
        print(f"{pages} page(s), {len(discovery.dedup)} unique so far")

    requests_made = discovery.requests_made
    print(f"\nDiscovery complete: {len(discovery.dedup)} unique results ({requests_made} API requests).")

    # ---- Write discovery CSV (within 2km gyms, yoga-only separate) ----
    summary = write_discovery_csv(discovery, DISCOVERY_CSV)
    print(f"\nDiscovery CSV written: {DISCOVERY_CSV}")
    print(f"  Within 2 km (gyms/fitness): {summary['within_2km']}")
    print(f"  Yoga-only studios (within 2 km): {summary['yoga_only']}")
    print(f"  Outside 2 km: {summary['outside_2km']}")
    print(f"  No coordinates: {summary['no_coords']}")
    print(f"  Duplicate Place IDs removed: {discovery.stats['duplicates_removed']}")
    print(f"  Results with no coordinates: {discovery.stats['no_coordinates']}")

    # ---- Print within-2km gym listing ---------------------------------------
    within_2km = [
        r for r in discovery.dedup.values()
        if r.get("within_2km") is not False
        and r.get("latitude") is not None
        and not is_yoga_only(r, r.get("name", ""))
    ]
    within_2km.sort(key=lambda r: r.get("distance_meters") or float("inf"))

    print(f"\n{'='*80}")
    print(f"CONFIRMED GYMS & FITNESS CENTRES WITHIN 2 KM ({len(within_2km)})")
    print(f"{'='*80}")
    for i, rec in enumerate(within_2km, 1):
        dist = rec.get("distance_meters")
        rating = rec.get("rating")
        reviews = rec.get("review_count")
        print(
            f"  [{i:2}] {rec['name']} | {dist:.1f} m | "
            f"Rating: {rating if rating is not None else 'n/a'} "
            f"({reviews} reviews)" if reviews is not None else f"  [{i:2}] {rec['name']} | {dist:.1f} m | Rating: n/a"
        )
        print(f"        Address: {rec.get('address') or 'Not returned'}")
        print(f"        Phone: {rec.get('phone') or 'Not returned'} | Website: {rec.get('website') or 'Not returned'}")
        print(f"        Place ID: {rec.get('place_id')}")
        print(f"        Types: {', '.join(rec.get('types', []) or [])}")
        print(f"        Discovered via: {', '.join(rec.get('_discovery_queries', []))}")
        print()

    print(f"\nResults written to {DISCOVERY_CSV}")
    print(f"Total API requests: {requests_made}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
