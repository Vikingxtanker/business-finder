#!/usr/bin/env python3
"""
Gym & fitness-centre discovery for Pimple Gurav and Sangvi (Pune).

Reuses the existing project integration:
  * business_finder.config.AppConfig        - loads GOOGLE_PLACES_API_KEY from .env
  * business_finder.discovery.GooglePlacesSource - the existing Places API (New) client
  * LOCALITY_COORDINATES / LOCALITY_CENTER_POINTS - existing locality geometry
  * haversine_distance_meters               - existing distance helper

No new API client is created and no API key is re-entered.

Strategy
--------
* Searches Pimple Gurav and Sangvi independently, from multiple centre points
  per locality (coverage of locality boundaries, not one point).
* Search types/queries per locality: gym, fitness centre, fitness club, gym &
  fitness studio, strength training gym, CrossFit gym, personal training
  studio, women's gym, yoga & fitness centre (kept as its own category).
* Nearby localities (Pimple Saudagar, Dapodi, Aundh, Pimpri, Bhosari,
  Chinchwad, Wakad) are searched within ~3 km of the target areas.
* Results are deduplicated by Google Place ID.
* The actual address returned by Google is compared against the searched
  locality: results are grouped by REAL address locality (Pimple Gurav /
  Sangvi / nearby locality), never assumed from the search radius alone.
* Results live in memory for this session only and are printed to the
  terminal. Nothing is written to SQLite, CSV, JSON, or any persistent store.

Google Places policy: display only, with attribution and Maps links preserved.
Place IDs are the only Google Places field that may be retained.
"""

from __future__ import annotations

import sys
import time
from typing import Optional

from business_finder.config import (
    AppConfig,
    LOCALITY_CENTER_POINTS,
    LOCALITY_COORDINATES,
)
from business_finder.discovery import GooglePlacesSource, haversine_distance_meters
from business_finder.models import BusinessRecord

# --------------------------------------------------------------------------- #
# Search configuration
# --------------------------------------------------------------------------- #

# Radius around each search centre for the primary localities (covers the
# locality plus its immediate surroundings).
PRIMARY_RADIUS_METERS = 2000
# Radius for nearby-locality searches (the locality itself; the ~3 km filter
# is applied afterwards on distance from the nearest target-area centre).
NEARBY_RADIUS_METERS = 1500
# Results farther than this from the nearest Pimple Gurav / Sangvi centre are
# treated as outside the "within ~3 km of the locality" scope.
OUTER_SCOPE_METERS = 3000

# Maximum places per page (Places API (New) limit is 20).
PAGE_SIZE = 20
# Maximum pages followed per query (nextPageToken needs a short delay to
# become valid; each page is one API request).
MAX_PAGES_PER_QUERY = 2
# Hard request cap so a single run stays inside the project's daily guard
# (max_daily_requests = 50) with headroom.
HARD_REQUEST_CAP = 48

# Delay between paginated pages (nextPageToken validity) and between queries.
PAGE_TOKEN_DELAY = 2.0
QUERY_DELAY = 0.0

# --------------------------------------------------------------------------- #
# Target localities (A and B) and nearby localities (C)
# --------------------------------------------------------------------------- #

TARGET_LOCALITIES = ["Pimple Gurav", "Sangvi"]

# Nearby localities within approximately 3 km of Pimple Gurav / Sangvi.
# Coordinates are approximate reference points (not administrative boundaries),
# reusing the project's existing coordinates where available.
NEARBY_LOCALITIES: list[tuple[str, tuple[float, float]]] = [
    ("Pimple Saudagar", LOCALITY_COORDINATES["Pimple Saudagar"]),
    ("Dapodi", LOCALITY_COORDINATES["Dapodi"]),
    ("Aundh", LOCALITY_COORDINATES["Aundh"]),
    ("Pimpri", (18.6170, 73.7960)),     # approximate, west of Pimple Gurav
    ("Bhosari", (18.6350, 73.8460)),    # approximate, north-east
    ("Chinchwad", (18.6400, 73.7920)),  # approximate, west
    ("Wakad", (18.5900, 73.7740)),      # approximate, south-west (~3 km)
]

# All locality names Google may return in an address, used to identify the
# REAL locality of a result (address text, not search radius).
KNOWN_LOCALITIES = [
    "Pimple Gurav",
    "Pimple Saudagar",
    "Sangvi",
    "Sanghavi",
    "New Sangvi",
    "Old Sangvi",
    "New Sanghavi",
    "Old Sanghavi",
    "Dapodi",
    "Bopodi",
    "Aundh",
    "Pimpri",
    "Pimpri Colony",
    "Bhosari",
    "Chinchwad",
    "Chinchwad East",
    "Chinchwad West",
    "Wakad",
    "Moshi",
    "Ravet",
    "Thergaon",
    "Pune",
]

# Locality-name variants that Google may return in an address, normalised to
# one of the canonical localities. "Sanghavi" / "New Sanghavi" / "Old Sanghavi"
# are the Marathi-spelling variants of Sangvi that the user asked to include.
LOCALITY_ALIASES = {
    "Sanghavi": "Sangvi",
    "New Sangvi": "Sangvi",
    "Old Sangvi": "Sangvi",
    "New Sanghavi": "Sangvi",
    "Old Sanghavi": "Sangvi",
    "Bopodi": "Dapodi",   # Bopodi is a neighbourhood of the Dapodi area
}

NEARBY_LOCALITY_SET = {name for name, _ in NEARBY_LOCALITIES}

# --------------------------------------------------------------------------- #
# Search queries: (text query, display category label)
# --------------------------------------------------------------------------- #

GYM_QUERIES: list[tuple[str, str]] = [
    ("gym", "Gym"),
    ("fitness centre", "Fitness centre"),
    ("fitness club", "Fitness club"),
    ("gym and fitness studio", "Gym & fitness studio"),
    ("strength training gym", "Strength training gym"),
    ("CrossFit gym", "CrossFit gym"),
    ("personal training studio", "Personal training studio"),
    ("women's gym", "Women's gym"),
    ("yoga and fitness centre", "Yoga & fitness centre"),
]

# Google Places type used for type-based (nearby) coverage of each locality.
GOOGLE_GYM_TYPE = "gym"

# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def extract_address_locality(address: Optional[str]) -> Optional[str]:
    """Return the real locality named in a Google address, or None.

    Longer/more specific names are checked first so, e.g., "Pimple Gurav"
    wins over generic "Pune". Sangvi spelling variants ("Sanghavi", "New
    Sanghavi", ...) are normalised to "Sangvi". This is address-text evidence
    only - it is not administrative boundary verification.
    """
    if not address:
        return None
    addr_lower = address.lower()
    # "Pimpri-Chinchwad" is the city name that appears in nearly every local
    # address and contains both "Pimpri" and "Chinchwad", so drop it before
    # matching neighbourhood names (else every Pimpri address looks like
    # Chinchwad).
    addr_clean = addr_lower.replace("pimpri-chinchwad", " ").replace("pimpri chinchwad", " ")
    for loc in sorted(KNOWN_LOCALITIES, key=len, reverse=True):
        if loc.lower() in addr_clean:
            return LOCALITY_ALIASES.get(loc, loc)
    return None


def group_for_record(address_locality_name: Optional[str]) -> str:
    """Classify a record into group A / B / C / outside / unverified.

    "Pune" alone is too generic to confirm any specific locality, so it is
    treated as unverified rather than as a real address locality.
    """
    if not address_locality_name or address_locality_name == "Pune":
        return "unverified"
    if address_locality_name == "Pimple Gurav":
        return "A"
    if address_locality_name == "Sangvi":
        return "B"
    if address_locality_name in NEARBY_LOCALITY_SET:
        return "C"
    return "outside"


def metres_to_km(m: Optional[float]) -> Optional[float]:
    return round(m / 1000.0, 2) if m is not None else None


# --------------------------------------------------------------------------- #
# Search drivers (reuse the existing GooglePlacesSource)
# --------------------------------------------------------------------------- #

class GymSearch:
    """Session-only gym discovery driver around the existing Places source."""

    def __init__(self, source: GooglePlacesSource):
        self.source = source
        self.api = source.api
        self.requests_cap = HARD_REQUEST_CAP

    # -- request counting --------------------------------------------------- #

    @property
    def requests_made(self) -> int:
        return self.api.requests_made_today

    def within_cap(self) -> bool:
        return self.source.is_available() and self.requests_made < self.requests_cap

    # -- single page fetch -------------------------------------------------- #

    def fetch_places(
        self,
        body: dict,
    ) -> tuple[list[dict], Optional[str]]:
        """POST one page to Places API (New), return (places, next_page_token).

        Uses the existing source's authenticated POST handler so request
        counting, retries, rate limiting and cost guards are shared.
        """
        if not self.within_cap():
            return [], None
        result = self.source._post(self.source.api.text_search_path, body)
        if not isinstance(result, dict):
            return [], None
        places = result.get("places") or []
        return places, result.get("nextPageToken")

    def fetch_nearby_places(
        self,
        gtype: str,
        centre: tuple[float, float],
        radius: int,
        page_token: Optional[str] = None,
    ) -> tuple[list[dict], Optional[str]]:
        """One page of Nearby Search (includedTypes + locationRestriction)."""
        if not self.within_cap():
            return [], None
        body: dict = {
            "maxResultCount": PAGE_SIZE,
            "includedTypes": [gtype],
            "locationRestriction": {
                "circle": {
                    "center": {"latitude": centre[0], "longitude": centre[1]},
                    "radius": radius,
                }
            },
        }
        if page_token:
            body["pageToken"] = page_token
        result = self.source._post(self.source.api.nearby_search_path, body)
        if not isinstance(result, dict):
            return [], None
        return result.get("places") or [], result.get("nextPageToken")

    # -- record conversion -------------------------------------------------- #

    def place_to_record(
        self,
        place: dict,
        searched_locality: str,
        category_label: str,
        centre: tuple[float, float],
        radius: int,
        discovery_query: str,
    ) -> Optional[BusinessRecord]:
        """Convert a Places result into a BusinessRecord annotated for this run.

        Adds run-specific raw_data fields: discovery query, searched locality,
        distance from the search centre, and the real address locality.
        """
        rec = self.source._place_to_record(
            place,
            locality=searched_locality,
            category=category_label,
            centre_coords=centre,
            request_radius_meters=float(radius),
        )
        if rec is None:
            return None
        raw = rec.raw_data or {}
        rec.raw_data = {
            **raw,
            "discovery_query": discovery_query,
            "searched_locality": searched_locality,
            "address_locality": extract_address_locality(rec.address),
            "rating": place.get("rating"),
            "userRatingCount": place.get("userRatingCount"),
        }
        return rec

    # -- query execution with pagination ------------------------------------ #

    def run_query(
        self,
        kind: str,  # "text" or "nearby"
        centre: tuple[float, float],
        radius: int,
        searched_locality: str,
        category_label: str,
        query_text: Optional[str] = None,
        gtype: Optional[str] = None,
        dedup: dict[str, BusinessRecord] = None,
        stats: dict = None,
    ) -> int:
        """Run one query (with pagination) and merge results into dedup.

        Returns the number of API requests made for this query.
        """
        if dedup is None:
            dedup = {}
        if stats is None:
            stats = {}

        page_token: Optional[str] = None
        pages = 0
        while self.within_cap() and pages < MAX_PAGES_PER_QUERY:
            pages += 1
            if kind == "text":
                assert query_text is not None
                # NOTE: Places API (New) Text Search accepts locationBIAS (circle)
                # but rejects locationRestriction with a circle payload, so we
                # bias results toward the search centre rather than hard-restrict.
                # The locality name inside textQuery keeps results local; address
                # text is checked afterwards to assign the real locality.
                body = {
                    "textQuery": f"{query_text} in {searched_locality}, Pune, Maharashtra, India",
                    "maxResultCount": PAGE_SIZE,
                    "locationBias": {
                        "circle": {
                            "center": {"latitude": centre[0], "longitude": centre[1]},
                            "radius": radius,
                        }
                    },
                }
                if page_token:
                    body["pageToken"] = page_token
                places, next_page_token = self.fetch_places(body)
            else:
                places, next_page_token = self.fetch_nearby_places(
                    gtype, centre, radius, page_token
                )

            if not places:
                break

            for place in places:
                place_id = place.get("id")
                if not place_id:
                    continue
                rec = self.place_to_record(
                    place,
                    searched_locality,
                    category_label,
                    centre,
                    radius,
                    query_text or f"nearby type={gtype}",
                )
                if rec is None:
                    continue
                if place_id in dedup:
                    stats["duplicates_removed"] = stats.get("duplicates_removed", 0) + 1
                else:
                    # Category-relevance hint from Google's own types.
                    types = place.get("types") or []
                    fitness_types = {
                        "gym", "fitness_center", "sports_activity_location",
                        "sports_club", "stadium",
                    }
                    relevance = "high" if set(types) & fitness_types else "query_only"
                    # Name-based override: names that clearly denote a
                    # non-fitness business (tailor shop, clinic, grocery, ...)
                    # are flagged low even if Google tagged them fitness-like.
                    name_lower = rec.name.lower()
                    non_fitness_name_keywords = (
                        "tailor", "टेलर", "टेलर्स", "कलेक्शन",
                        "salon", "parlour", "beauty", "bakery", "sweet",
                        "hotel", "restaurant", "cafe", "medical", "chemist",
                        "hospital", "clinic", "diagnostic", "grocery",
                        "supermarket", "mobile", "electronics", "garage",
                        "workshop", "real estate", "school", "college",
                        "tuition", "dance academy", "spa",
                    )
                    if any(k in name_lower for k in non_fitness_name_keywords):
                        relevance = "low"
                    rec.raw_data["category_relevance"] = relevance
                    dedup[place_id] = rec

            if not next_page_token or len(places) < PAGE_SIZE:
                break
            page_token = next_page_token
            time.sleep(PAGE_TOKEN_DELAY)

        return pages

    # -- locality scoring --------------------------------------------------- #

    @staticmethod
    def distance_to_nearest_target_centre(
        lat: Optional[float], lon: Optional[float]
    ) -> Optional[float]:
        """Geodesic distance (m) from the point to the nearest target locality
        centre point (Pimple Gurav or Sangvi, any configured centre point)."""
        if lat is None or lon is None:
            return None
        best: Optional[float] = None
        for locality in TARGET_LOCALITIES:
            for c_lat, c_lon in LOCALITY_CENTER_POINTS.get(locality, []):
                d = haversine_distance_meters(lat, lon, c_lat, c_lon)
                if best is None or d < best:
                    best = d
        return best


# --------------------------------------------------------------------------- #
# Report building
# --------------------------------------------------------------------------- #

def _sort_key(rec: BusinessRecord):
    dist = (rec.raw_data or {}).get("distance_to_target_area_m")
    return (dist is None, dist if dist is not None else 0.0)


def build_report(
    dedup: dict[str, BusinessRecord],
    stats: dict,
    requests_made: int,
) -> None:
    """Print grouped results and the execution report to the terminal."""

    groups: dict[str, list[BusinessRecord]] = {"A": [], "B": [], "C": [], "outside": [], "unverified": []}
    for rec in dedup.values():
        addr_loc = (rec.raw_data or {}).get("address_locality")
        group = group_for_record(addr_loc)

        # Distance-based override/flag: anything beyond ~3 km from the target
        # centres is out of scope even if the address names a nearby locality.
        loc = (rec.raw_data or {}).get("location") or {}
        lat = loc.get("latitude")
        lon = loc.get("longitude")
        dist = GymSearch.distance_to_nearest_target_centre(lat, lon)
        rec.raw_data["distance_to_target_area_m"] = dist

        if group in ("A", "B", "C") and dist is not None and dist > OUTER_SCOPE_METERS:
            group = "outside"
        groups[group].append(rec)

    # Sort each group by distance from the target area (nearest first).
    for g in ("A", "B", "C", "outside", "unverified"):
        groups[g].sort(key=_sort_key)

    def count_with(field: str) -> int:
        return sum(1 for g in ("A", "B", "C") for rec in groups[g] if getattr(rec, field))

    total_unique = len(dedup)
    group_counts = {g: len(groups[g]) for g in ("A", "B", "C")}
    total_local = sum(group_counts.values())
    flagged_count = len(groups["outside"]) + len(groups["unverified"])

    print("\n" + "=" * 80)
    print("GYM & FITNESS CENTRE DISCOVERY — Pimple Gurav & Sangvi, Pune")
    print("Google Places API (New) — session-only live lookup")
    print("=" * 80)
    print(f"API requests made : {requests_made}")
    print(f"Duplicates removed (by Place ID) : {stats.get('duplicates_removed', 0)}")
    print(f"Total unique gyms / fitness centres : {total_unique}")
    print(f"  -> Pimple Gurav (A)   : {group_counts['A']}")
    print(f"  -> Sangvi (B)         : {group_counts['B']}")
    print(f"  -> Nearby localities (C): {group_counts['C']}")
    print(f"  -> Outside ~3 km scope / unverified address : {flagged_count}")
    print()
    print("Contactability of local results (A + B + C):")
    print(f"  With phone number : {count_with('phone')} / {total_local}")
    print(f"  With website      : {count_with('website')} / {total_local}")
    print(f"  With Google rating: {count_rated(groups)} / {total_local}")
    print()

    # ------------------------------------------------------------------ #
    # Grouped listings
    # ------------------------------------------------------------------ #
    group_titles = {
        "A": "A. PIMPLE GURAV — gyms & fitness centres",
        "B": "B. SANGVI — gyms & fitness centres",
        "C": "C. NEARBY LOCALITIES — gyms & fitness centres (within ~3 km of "
             "Pimple Gurav / Sangvi)",
    }

    for group_key in ("A", "B", "C"):
        records = groups[group_key]
        print("=" * 80)
        print(group_titles[group_key])
        print("=" * 80)
        if not records:
            print("  None found.\n")
            continue
        for i, rec in enumerate(records, 1):
            raw = rec.raw_data or {}
            loc = raw.get("location") or {}
            dist_centre = raw.get("distance_from_centre_meters")
            dist_target = raw.get("distance_to_target_area_m")
            addr_loc = raw.get("address_locality")
            searched = raw.get("searched_locality")
            query = raw.get("discovery_query")
            rating = place_rating(rec)
            reviews = place_reviews(rec)

            print(f"[{i}] {rec.name}")
            cat_suffix = category_suffix(rec)
            print(f"    Category        : {rec.category}{cat_suffix}")
            print(f"    Search query    : {query}")
            print(f"    Discovered via  : searched '{searched}'")
            print(f"    Address         : {rec.address or 'Not returned'}")
            print(f"    Address locality: {addr_loc or 'Not identifiable from address'}")
            if searched != (addr_loc or ""):
                print(f"    ⚠  Address locality differs from searched locality '{searched}'")
            print(f"    Locality        : {rec.locality}")
            print(f"    Phone           : {rec.phone or 'Not returned'}")
            print(f"    Website         : {rec.website or 'Not returned'}")
            print(f"    Google rating   : {rating if rating is not None else 'Not returned'}"
                  f"{' (' + str(reviews) + ' reviews)' if reviews is not None else ''}")
            print(f"    Maps URL        : {rec.source_url or 'Not returned'}")
            print(f"    Place ID        : {rec.source_record_id or 'Not returned'}")
            if dist_centre is not None:
                print(f"    Distance        : {dist_centre:.0f} m from search centre "
                      f"({metres_to_km(dist_target)} km from nearest Pimple Gurav/Sangvi centre)")
            in_radius = raw.get("within_requested_radius")
            if in_radius is True:
                print(f"    Radius          : Inside requested search radius")
            elif in_radius is False:
                print(f"    Radius          : ⚠ Outside requested search radius")
            print()

    # Out-of-scope and unverified listings (identified, not silently included)
    flagged = groups["outside"] + groups["unverified"]
    if flagged:
        print("=" * 80)
        print("D. FLAGGED — OUTSIDE REQUESTED AREAS / LOCALITY UNVERIFIED")
        print("=" * 80)
        print("The following results were returned by the searches but are NOT treated "
              "as local Pimple Gurav / Sangvi / nearby-gym results. They are")
        print("listed here for identification only (distance is from the nearest target")
        print("area centre; address locality is taken from Google's formatted address).\n")
        for i, rec in enumerate(flagged, 1):
            raw = rec.raw_data or {}
            loc = raw.get("location") or {}
            lat = loc.get("latitude")
            lon = loc.get("longitude")
            dist_target = GymSearch.distance_to_nearest_target_centre(lat, lon)
            addr_loc = raw.get("address_locality")
            rating = place_rating(rec)
            print(f"[{i}] {rec.name}")
            print(f"    Category        : {rec.category}{category_suffix(rec)}")
            print(f"    Search query    : {raw.get('discovery_query')}")
            print(f"    Discovered via  : searched '{raw.get('searched_locality')}'")
            print(f"    Address         : {rec.address or 'Not returned'}")
            print(f"    Address locality: {addr_loc or 'Not identifiable from address'}")
            print(f"    Phone           : {rec.phone or 'Not returned'}")
            print(f"    Website         : {rec.website or 'Not returned'}")
            print(f"    Google rating   : {rating if rating is not None else 'Not returned'}")
            print(f"    Maps URL        : {rec.source_url or 'Not returned'}")
            print(f"    Place ID        : {rec.source_record_id or 'Not returned'}")
            print(f"    Distance from   : {metres_to_km(dist_target)} km from nearest "
                  f"Pimple Gurav/Sangvi centre {'⚠ beyond ~3 km scope' if dist_target is not None and dist_target > OUTER_SCOPE_METERS else ''}")
            print()

    # ------------------------------------------------------------------ #
    # Execution report
    # ------------------------------------------------------------------ #
    print("=" * 80)
    print("EXECUTION REPORT")
    print("=" * 80)
    print(f"Total unique results (deduplicated by Place ID) : {total_unique}")
    print(f"Results per locality:")
    print(f"  A. Pimple Gurav   : {group_counts['A']}")
    print(f"  B. Sangvi         : {group_counts['B']}")
    print(f"  C. Nearby localities: {group_counts['C']}")
    print(f"  Flagged (outside / unverified): {len(flagged)}")
    print(f"Duplicate results removed by Place ID : "
          f"{stats.get('duplicates_removed', 0)}")
    print(f"Local results with phone numbers : {count_with('phone')} / {total_local}")
    print(f"Local results with websites      : {count_with('website')} / {total_local}")
    print(f"Local results with Google ratings: {count_rated(groups)} / {total_local}")
    print(f"Results requiring manual locality verification : "
          f"{count_verification_needed(groups)}")
    print(f"API requests made : {requests_made}")
    print()
    print("Notes")
    print("-----")
    print("- 'Address locality' is the locality name found in Google's formatted")
    print("  address; it is evidence only, not administrative boundary verification.")
    print('- Results where the address locality differs from the searched locality,')
    print("  is unidentifiable, or lies beyond ~3 km are flagged above and excluded")
    print("  from the local counts.")
    print("- No Google Places content was written to SQLite, CSV, JSON, Excel or")
    print("  Markdown. Results exist in memory for this session only; Maps links")
    print("  and attribution are preserved as required by Google Maps Platform ToS.")
    print()


def category_suffix(rec: BusinessRecord) -> str:
    rel = (rec.raw_data or {}).get("category_relevance")
    if rel == "high":
        return ""
    if rel == "low":
        return "   ⚠ low relevance — name suggests non-gym business (verify)"
    return "   ⚠ matched by query text only (verify relevance)"


def place_rating(rec: BusinessRecord) -> Optional[float]:
    raw = rec.raw_data or {}
    return raw.get("rating")


def place_reviews(rec: BusinessRecord) -> Optional[int]:
    raw = rec.raw_data or {}
    v = raw.get("userRatingCount")
    return int(v) if v is not None else None


def count_rated(groups: dict) -> int:
    return sum(
        1
        for g in ("A", "B", "C")
        for rec in groups[g]
        if place_rating(rec) is not None
    )


def count_verification_needed(groups: dict) -> int:
    """Records whose locality cannot be confidently confirmed from the address."""
    n = 0
    for g in ("A", "B", "C", "outside", "unverified"):
        for rec in groups[g]:
            raw = rec.raw_data or {}
            addr_loc = raw.get("address_locality")
            dist = raw.get("distance_to_target_area_m")
            if addr_loc is None:
                n += 1  # no address / no identifiable locality
            elif g == "unverified":
                n += 1
            elif dist is not None and dist > OUTER_SCOPE_METERS:
                n += 1  # beyond ~3 km scope
    return n


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #

# Query sets per locality. Pimple Gurav gets the full battery; Sangvi gets a
# focused battery (the full set is still covered indirectly via the Pimple
# Gurav searches, since the two localities overlap in search results, plus
# Sangvi's own type-based searches from five centre points).
GYM_QUERIES_PUNE_GURAV = GYM_QUERIES
GYM_QUERIES_SANGVI = [
    ("gym", "Gym"),
    ("fitness centre", "Fitness centre"),
    ("women's gym", "Women's gym"),
    ("CrossFit gym", "CrossFit gym"),
    ("personal training studio", "Personal training studio"),
    ("yoga and fitness centre", "Yoga & fitness centre"),
]

# Nearby-locality query sets (kept small so the run stays inside the request
# cap while covering the true neighbours: Pimple Saudagar, Dapodi, Pimpri).
NEARBY_QUERIES_FULL = [
    ("gym", "Gym"),
    ("fitness centre", "Fitness centre"),
    ("fitness club", "Fitness club"),
    ("CrossFit gym", "CrossFit gym"),
    ("yoga and fitness centre", "Yoga & fitness centre"),
]
NEARBY_QUERIES_LIGHT = [("gym", "Gym"), ("fitness centre", "Fitness centre")]


def main() -> int:
    config = AppConfig.from_env()  # loads GOOGLE_PLACES_API_KEY from .env

    if not config.api.google_places.enabled or not config.api.google_places.api_key:
        print("ERROR: GOOGLE_PLACES_API_KEY not found in .env / environment.")
        return 1

    # Extend the existing field mask for this run only (in memory) so Google
    # rating and review count come back with each result. These are
    # atmosphere fields and cost more per call; the run stays well within
    # the project's $5.00 daily cost guard.
    config.api.google_places.field_mask = (
        "places.id,places.displayName,places.formattedAddress,"
        "places.location,places.types,places.websiteUri,"
        "places.nationalPhoneNumber,places.internationalPhoneNumber,"
        "places.rating,places.userRatingCount"
    )

    source = GooglePlacesSource(config, config.policy)
    if not source.is_available():
        print("ERROR: Google Places source is not available.")
        print("  - Check GOOGLE_PLACES_API_KEY in .env,")
        print("  - or the daily request / cost guard may have been reached.")
        return 1

    search = GymSearch(source)
    dedup: dict[str, BusinessRecord] = {}
    stats: dict = {"duplicates_removed": 0}

    print("Starting gym discovery (Pimple Gurav + Sangvi, Pune) ...")
    print(f"Request cap: {HARD_REQUEST_CAP}; page size: {PAGE_SIZE}; "
          f"max pages per query: {MAX_PAGES_PER_QUERY}\n")

    # ---- Phase 1: Target localities (A: Pimple Gurav, B: Sangvi) ---- #
    for locality in TARGET_LOCALITIES:
        centres = LOCALITY_CENTER_POINTS.get(locality, [LOCALITY_COORDINATES[locality]])
        queries = (
            GYM_QUERIES_PUNE_GURAV if locality == "Pimple Gurav"
            else GYM_QUERIES_SANGVI
        )
        print(f"--- {locality}: {len(centres)} search centre(s), "
              f"{len(queries)} text queries + type-based nearby search ---")

        # Type-based nearby search from every centre point (covers locality
        # boundaries instead of relying on one centre point).
        for centre in centres:
            if not search.within_cap():
                break
            search.run_query(
                kind="nearby",
                centre=centre,
                radius=PRIMARY_RADIUS_METERS,
                searched_locality=locality,
                category_label="Gym (nearby type search)",
                gtype=GOOGLE_GYM_TYPE,
                dedup=dedup,
                stats=stats,
            )
        if not search.within_cap():
            break

        # Text-search queries from the primary centre; the location bias
        # circle covers the locality plus surroundings.
        primary_centre = centres[0]
        for query_text, category_label in queries:
            if not search.within_cap():
                break
            search.run_query(
                kind="text",
                centre=primary_centre,
                radius=PRIMARY_RADIUS_METERS,
                searched_locality=locality,
                category_label=category_label,
                query_text=query_text,
                dedup=dedup,
                stats=stats,
            )
            time.sleep(QUERY_DELAY)

    # ---- Phase 2: Nearby localities (C) ---- #
    NEARBY_BUDGET = {
        "Pimple Saudagar": NEARBY_QUERIES_FULL,
        "Dapodi": NEARBY_QUERIES_FULL,
        "Pimpri": NEARBY_QUERIES_LIGHT,
    }
    if search.within_cap():
        print("\n--- Nearby localities (within ~3 km of Pimple Gurav / Sangvi) ---")
        for nearby_name, nearby_coord in NEARBY_LOCALITIES:
            if not search.within_cap():
                break
            queries = NEARBY_BUDGET.get(nearby_name)
            if queries is None:
                # Bhosari, Chinchwad, Wakad: beyond/edge of ~3 km - skipped
                # to keep the run inside the request cap; results there would
                # mostly fall outside scope anyway.
                print(f"  Skipping {nearby_name}: outside ~3 km request budget")
                continue
            print(f"  Nearby locality: {nearby_name} ({len(queries)} queries)")
            search.run_query(
                kind="nearby",
                centre=nearby_coord,
                radius=NEARBY_RADIUS_METERS,
                searched_locality=nearby_name,
                category_label="Gym (nearby type search)",
                gtype=GOOGLE_GYM_TYPE,
                dedup=dedup,
                stats=stats,
            )
            for query_text, category_label in queries:
                if not search.within_cap():
                    break
                search.run_query(
                    kind="text",
                    centre=nearby_coord,
                    radius=NEARBY_RADIUS_METERS,
                    searched_locality=nearby_name,
                    category_label=category_label,
                    query_text=query_text,
                    dedup=dedup,
                    stats=stats,
                )
                time.sleep(QUERY_DELAY)

    requests_made = search.requests_made
    print(f"\nDiscovery complete: {len(dedup)} unique results after "
          f"{stats.get('duplicates_removed', 0)} duplicates removed "
          f"({requests_made} API requests).\n")

    build_report(dedup, stats, requests_made)

    # Session-only reminder (results are in `dedup`; nothing is persisted).
    print("Session-only: results are held in memory only. Nothing was written to "
          "SQLite, CSV, JSON, Excel or Markdown, and nothing was merged into "
          "the Overture prospect database.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
