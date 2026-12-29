#!/usr/bin/env python3
"""
Live Google Places business discovery — session only, no persistent storage.

Searches for businesses by locality and category using the Google Places API (New),
displays results live in the terminal with locality-accuracy validation, and does
NOT write anything to SQLite, CSV, JSON, or the prospect-ranking pipeline.

Usage:
    python live_search.py --locality "Aundh" --category "Grocery stores" --limit 20
    python live_search.py --locality "Aundh" --category "Grocery stores" --limit 20 --radius 800
    python live_search.py --locality "Aundh" --category "Grocery stores" --limit 20 --page-token <token>

Results are held in memory for the current session only. Overture Maps remains
the persistent prospect database.
"""

from __future__ import annotations

import argparse
import sys
from typing import List, Optional, Tuple

from business_finder.config import (
    AppConfig,
    DEFAULT_SEARCH_RADIUS_METERS,
    LOCALITY_COORDINATES,
    ScrapePolicy,
)
from business_finder.discovery import (
    GooglePlacesSource,
    haversine_distance_meters,
)

# Google Maps / Places attribution notice (required by Google Maps/ToS).
ATTRIBUTION_NOTICE = (
    "Data sourced from Google Places API (New). "
    "© Google. This display is subject to the Google Maps Platform Terms of "
    "Service and requires proper attribution. Do not republish without "
    "attribution."
)

# Default search radius — unified with config.DEFAULT_SEARCH_RADIUS_METERS so
# live search and bulk discovery behave consistently.
DEFAULT_RADIUS_METERS = DEFAULT_SEARCH_RADIUS_METERS


def validate_locality_address(
    address: Optional[str], requested_locality: str
) -> Tuple[bool, str]:
    """Check whether an address appears to belong to the requested locality.

    Returns (is_match, reason).

    Matching is done by checking if the requested locality name (case-insensitive)
    appears anywhere in the address string. When it does not, the reason explains
    what locality name was found instead (if any other configured locality name
    appears) or simply that the requested locality name is absent.
    """
    if not address:
        return False, "No address returned by Google Places"

    addr_lower = address.lower()
    loc_lower = requested_locality.lower()

    if loc_lower in addr_lower:
        return True, f"Address contains '{requested_locality}'"

    # Check whether another configured locality name appears in the address.
    other_localities = [
        "Aundh",
        "Pimple Gurav",
        "Pimple Saudagar",
        "Sangvi",
        "Dapodi",
    ]
    for other in other_localities:
        if other.lower() == loc_lower:
            continue
        if other.lower() in addr_lower:
            return (
                False,
                f"Address mentions '{other}' instead of requested locality "
                f"'{requested_locality}'",
            )

    return (
        False,
        f"Address does not contain '{requested_locality}'",
    )


def classify_records(
    records: List, requested_locality: str
) -> Tuple[List, List]:
    """Split records into 'in locality' and 'nearby/outside' lists.

    Returns (in_locality_records, nearby_outside_records).
    Each record gains a ``_locality_match`` and ``_locality_reason`` attribute
    used by the display layer.
    """
    in_locality: List = []
    nearby_outside: List = []

    for rec in records:
        is_match, reason = validate_locality_address(rec.address, requested_locality)
        rec._locality_match = is_match
        rec._locality_reason = reason
        if is_match:
            in_locality.append(rec)
        else:
            nearby_outside.append(rec)

    return in_locality, nearby_outside


def classify_by_distance(
    records: List,
    centre_coords: Optional[Tuple[float, float]] = None,
    request_radius_meters: Optional[float] = None,
) -> Tuple[List, List]:
    """Split records into 'within radius' and 'outside radius' lists.

    Uses the geodesic distance returned by the Places API (via
    ``haversine_distance_meters`` in discovery), not the address text.
    Records with no location data are treated as outside radius.

    Returns (within_radius_records, outside_radius_records).
    Each record gains ``_distance_meters`` and ``_within_radius`` attributes.
    """
    within: List = []
    outside: List = []

    for rec in records:
        raw = rec.raw_data or {}
        distance = raw.get("distance_from_centre_meters")
        within_flag = raw.get("within_requested_radius")

        rec._distance_meters = distance
        rec._within_radius = within_flag

        if within_flag is True:
            within.append(rec)
        else:
            outside.append(rec)

    return within, outside


def run_live_search(
    locality: str,
    category: str,
    limit: int = 20,
    page_token: Optional[str] = None,
    radius_meters: Optional[int] = None,
) -> dict:
    """Run a single live Google Places search page.

    Returns a dict with the records (in-memory only), next page token, and
    metadata. Nothing is persisted to disk.

    Results are classified by locality accuracy: records whose address contains
    the requested locality name are marked as "in locality"; others are flagged
    as "nearby / outside".
    """
    # Load config (loads GOOGLE_PLACES_API_KEY from .env / environment).
    config = AppConfig.from_env()
    config.localities = [locality]
    config.categories = [category]
    config.policy = ScrapePolicy(
        download_delay=2.0,
        max_records_per_run=limit,
    )

    source = GooglePlacesSource(config, config.policy)

    if not source.is_available():
        return {
            "records": [],
            "next_page_token": None,
            "locality": locality,
            "category": category,
            "source": "Google Places",
            "count": 0,
            "error": "not_available",
            "error_message": (
                "Google Places source is not available. "
                "Ensure GOOGLE_PLACES_API_KEY is set in .env or the environment, "
                "and that daily request/cost limits have not been reached."
            ),
            "radius_meters": radius_meters,
        }

    records, next_page_token = source.search_page(
        locality,
        category,
        page_token=page_token,
        radius_meters=radius_meters,
    )

    # Cap results to the requested limit.
    records = records[:limit]

    # Classify by locality accuracy (address text match).
    in_locality, nearby_outside = classify_records(records, locality)

    # Classify by geometric distance from search centre.
    centre = LOCALITY_COORDINATES.get(locality)
    within_radius, outside_radius = classify_by_distance(
        records, centre_coords=centre, request_radius_meters=radius_meters
    )

    return {
        "records": records,
        "in_locality": in_locality,
        "nearby_outside": nearby_outside,
        "within_radius": within_radius,
        "outside_radius": outside_radius,
        "next_page_token": next_page_token,
        "locality": locality,
        "category": category,
        "source": "Google Places",
        "count": len(records),
        "in_locality_count": len(in_locality),
        "nearby_outside_count": len(nearby_outside),
        "within_radius_count": len(within_radius),
        "outside_radius_count": len(outside_radius),
        "radius_meters": radius_meters,
    }


def display_record(rec, index: int) -> None:
    """Print a single record's details."""
    print(f"[{index}] {rec.name}")
    print(f"    Category : {rec.category}")
    print(f"    Locality : {rec.locality}")
    if rec.address:
        print(f"    Address  : {rec.address}")
    if rec.phone:
        print(f"    Phone    : {rec.phone}")
    if rec.website:
        print(f"    Website  : {rec.website}")
    place_id = rec.raw_data.get("place_id") if rec.raw_data else None
    if place_id:
        print(f"    Place ID : {place_id}")
    print(f"    Source   : {rec.source_name}")
    if rec.source_url:
        print(f"    Maps URL : {rec.source_url}")
    # Geometric distance from search centre.
    distance = getattr(rec, "_distance_meters", None)
    within = getattr(rec, "_within_radius", None)
    if distance is not None:
        print(f"    Distance : {distance:.0f} m from search centre")
        if within is True:
            print(f"    Radius   : ✅ Inside requested radius")
        elif within is False:
            print(f"    Radius   : ⚠️  Outside requested radius")
        else:
            print(f"    Radius   : Unknown")
    else:
        print(f"    Distance : No location data returned")
    # Locality text validation (separate from geometric check).
    match = getattr(rec, "_locality_match", None)
    reason = getattr(rec, "_locality_reason", None)
    if match is True:
        print(f"    Text     : ✅ Address contains '{rec.locality}'")
    elif match is False:
        print(f"    Text     : ⚠️  Address does not confirm '{rec.locality}' ({reason})")
    else:
        print(f"    Text     : Not checked")
    print()


def display_results(result: dict) -> None:
    """Print live results to the terminal with Google Places attribution.

    Results are shown in two sections:
      1. "WITHIN REQUESTED RADIUS" — geodesic distance from search centre
         is within the requested radius (geometric enforcement).
      2. "OUTSIDE REQUESTED RADIUS" — geodesic distance exceeds the radius.

    For each record, both geometric distance and address-text validation
    are shown separately.
    """
    records: List = result["records"]
    within_radius: List = result.get("within_radius", [])
    outside_radius: List = result.get("outside_radius", [])

    print("\n" + "=" * 80)
    print("GOOGLE PLACES — LIVE BUSINESS DISCOVERY")
    print("=" * 80)
    print(f"Locality : {result['locality']}")
    print(f"Category : {result['category']}")
    print(f"Source   : {result['source']}")
    radius = result.get("radius_meters")
    print(f"Radius   : {radius} m" if radius else "Radius   : default")
    print(f"Results  : {result['count']} total "
          f"({len(within_radius)} within radius, {len(outside_radius)} outside radius)")
    if result.get("next_page_token"):
        print("More pages : Yes — use --page-token to fetch the next page")
    print("=" * 80 + "\n")

    if not records:
        print("No results found.\n")
        if result.get("error_message"):
            print(result["error_message"])
        return

    # Section 1: Within requested radius (geometric enforcement).
    if within_radius:
        print("-" * 80)
        print(f"WITHIN REQUESTED RADIUS — {result['locality']} ({len(within_radius)})")
        print("-" * 80)
        for i, rec in enumerate(within_radius, 1):
            display_record(rec, i)

    # Section 2: Outside requested radius (geometric enforcement).
    if outside_radius:
        print("-" * 80)
        print(
            f"OUTSIDE REQUESTED RADIUS — beyond {radius} m from search centre "
            f"({len(outside_radius)})"
        )
        print("-" * 80)
        offset = len(within_radius)
        for i, rec in enumerate(outside_radius, offset + 1):
            display_record(rec, i)

    print("-" * 80)
    print(ATTRIBUTION_NOTICE)
    print("-" * 80)
    print(
        "Session-only: results are in memory only. Nothing written to SQLite, CSV, "
        "JSON, or the prospect-ranking pipeline."
    )
    print()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Live Google Places business discovery (session-only, no storage)"
    )
    parser.add_argument(
        "--locality",
        required=True,
        help="Locality to search (e.g. Aundh, Pimple Gurav, Pimple Saudagar, Sangvi, Dapodi)",
    )
    parser.add_argument(
        "--category",
        required=True,
        help="Business category to search (e.g. Grocery stores, Restaurants and cafes)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum results per page (default: 20, API max: 20)",
    )
    parser.add_argument(
        "--radius",
        type=int,
        default=DEFAULT_RADIUS_METERS,
        help=f"Search radius in meters around the locality centre "
             f"(default: {DEFAULT_RADIUS_METERS}, smaller improves locality precision)",
    )
    parser.add_argument(
        "--page-token",
        default=None,
        help="Page token for fetching the next page of results",
    )
    args = parser.parse_args(argv)

    if args.limit < 1 or args.limit > 20:
        print("ERROR: --limit must be between 1 and 20 (Places API maximum).")
        return 1

    if args.radius < 1 or args.radius > 50000:
        print("ERROR: --radius must be between 1 and 50000 meters.")
        return 1

    result = run_live_search(
        locality=args.locality,
        category=args.category,
        limit=args.limit,
        page_token=args.page_token,
        radius_meters=args.radius,
    )

    display_results(result)

    if result.get("error"):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())