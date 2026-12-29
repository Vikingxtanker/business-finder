#!/usr/bin/env python3
"""
Live Google Places business discovery — session only, no persistent storage.

Searches for businesses by locality and category using the Google Places API (New),
displays results live in the terminal, and does NOT write anything to SQLite or CSV.

Usage:
    python live_search.py --locality "Aundh" --category "Grocery stores" --limit 20
    python live_search.py --locality "Aundh" --category "Grocery stores" --limit 20 --page-token <token>

Results are held in memory for the current session only. No records are written
to the SQLite database, no CSV is exported, and nothing is fed into the
prospect-ranking pipeline. Overture Maps remains the persistent prospect database.
"""

from __future__ import annotations

import argparse
import sys
from typing import List, Optional

from business_finder.config import AppConfig, ScrapePolicy
from business_finder.discovery import GooglePlacesSource

# Google Maps / Places attribution notice (required by Google Maps/ToS).
ATTRIBUTION_NOTICE = (
    "Data sourced from Google Places API (New). "
    "© Google. This display is subject to the Google Maps Platform Terms of "
    "Service and requires proper attribution. Do not republish without "
    "attribution."
)


def run_live_search(
    locality: str,
    category: str,
    limit: int = 20,
    page_token: Optional[str] = None,
) -> dict:
    """Run a single live Google Places search page.

    Returns a dict with the records (in-memory only), next page token, and
    metadata. Nothing is persisted to disk.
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
        }

    records, next_page_token = source.search_page(
        locality, category, page_token=page_token
    )

    # Cap results to the requested limit.
    records = records[:limit]

    return {
        "records": records,
        "next_page_token": next_page_token,
        "locality": locality,
        "category": category,
        "source": "Google Places",
        "count": len(records),
    }


def display_results(result: dict) -> None:
    """Print live results to the terminal with Google Places attribution."""
    records: List = result["records"]

    print("\n" + "=" * 80)
    print("GOOGLE PLACES — LIVE BUSINESS DISCOVERY")
    print("=" * 80)
    print(f"Locality : {result['locality']}")
    print(f"Category : {result['category']}")
    print(f"Source   : {result['source']}")
    print(f"Results  : {result['count']}")
    if result.get("next_page_token"):
        print("More pages : Yes — use --page-token to fetch the next page")
    print("=" * 80 + "\n")

    if not records:
        print("No results found.\n")
        if result.get("error_message"):
            print(result["error_message"])
        return

    for i, rec in enumerate(records, 1):
        print(f"[{i}] {rec.name}")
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
        print()

    print("-" * 80)
    print(ATTRIBUTION_NOTICE)
    print("-" * 80)
    print(
        "Session-only: results are in memory only. Nothing written to SQLite, CSV, "
        "or the prospect-ranking pipeline."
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
        "--page-token",
        default=None,
        help="Page token for fetching the next page of results",
    )
    args = parser.parse_args(argv)

    if args.limit < 1 or args.limit > 20:
        print("ERROR: --limit must be between 1 and 20 (Places API maximum).")
        return 1

    result = run_live_search(
        locality=args.locality,
        category=args.category,
        limit=args.limit,
        page_token=args.page_token,
    )

    display_results(result)

    if result.get("error"):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())