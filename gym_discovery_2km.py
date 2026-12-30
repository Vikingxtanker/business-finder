#!/usr/bin/env python3
"""
Gym & fitness-centre discovery within an EXACT 2 km straight-line radius of
18.583750 N, 73.812917 E using the existing Google Places API (New) integration.

Reuses the existing project implementation:
  * business_finder.config.AppConfig            - loads GOOGLE_PLACES_API_KEY from .env
  * business_finder.discovery.GooglePlacesSource - the existing Places API (New) client
  * business_finder.discovery.haversine_distance_meters - existing Haversine helper
  * gym_discovery.extract_address_locality      - existing address-text locality helper
  * gym_discovery                               - existing pagination / Place-ID dedup patterns

No second Google Places client is created and the API key is never re-entered.

Strategy
--------
* Nearby Search: Google types "gym" and "fitness_center" at the exact centre,
  2,000 m circular locationRestriction, paginated.
* Text Search: ten gym/fitness queries with a location-bias circle at the exact
  centre, 2,000 m, paginated. Text Search bias is NOT a strict geographic
  restriction, so every result is independently filtered by Haversine distance
  from the exact centre using its own coordinates.
* Mandatory filter: include only distance_meters <= 2,000 (raw, unrounded).
  Results with no usable coordinates are excluded from the confirmed list and
  reported separately.
* Results are deduplicated by Google Place ID. Nothing is written to SQLite,
  CSV, JSON, Excel or Markdown - results exist in memory for this session only
  and are displayed in the terminal.

Google Places data policy: business content from Google Places is displayed in
the terminal only and is not persisted. Only Place IDs may be retained.
"""

from __future__ import annotations

import csv
import re
import sys
import time
from typing import Optional

# Reuse existing project code (gym_discovery.py is at the project root).
import gym_discovery  # noqa: E402  (reuse: extract_address_locality + dedup patterns)
from business_finder.config import AppConfig
from business_finder.discovery import GooglePlacesSource, haversine_distance_meters
from business_finder.models import BusinessRecord

# --------------------------------------------------------------------------- #
# Fixed search centre - do not substitute a locality centroid or GPS location
# --------------------------------------------------------------------------- #
CENTRE_LAT = 18.583750
CENTRE_LON = 73.812917
CENTRE = (CENTRE_LAT, CENTRE_LON)
RADIUS_METERS = 2000.0

# --------------------------------------------------------------------------- #
# Request budget (reuses the project's existing pagination guardrails)
# --------------------------------------------------------------------------- #
PAGE_SIZE = 20                      # Places API (New) maximum per page
MAX_PAGES_PER_QUERY = 3             # up to 60 places per query when paginated
HARD_REQUEST_CAP = 42               # stay inside the daily guard (50 requests)
PAGE_TOKEN_DELAY = 2.0              # nextPageToken needs a short delay to become valid
QUERY_DELAY = 0.6                   # polite gap between queries

FIELD_MASK = (
    "places.id,places.displayName,places.formattedAddress,"
    "places.location,places.types,places.websiteUri,"
    "places.nationalPhoneNumber,places.internationalPhoneNumber,"
    "places.rating,places.userRatingCount"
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

# Known gym/fitness chain name hints (unverifiable from Google data alone -
# every classification below is therefore marked "unverified").
CHAIN_NAME_HINTS = (
    "talwalkar", "gold's gym", "gold gym", "anytime fitness", "fitness first",
    "cult.fit", "cultfit", "snap fitness", "ezfit", "retro fitness",
    "powerhouse gym", "world gym", "world's gym",
)

# --------------------------------------------------------------------------- #
# CSV used for existing-prospect comparison (read-only, never modified)
# --------------------------------------------------------------------------- #
EXISTING_CSV = "phase_reports/gym_outreach/gym_outreach_prospects.csv"


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def normalise_phone(phone: Optional[str]) -> Optional[str]:
    if not phone:
        return None
    digits = re.sub(r"\D", "", phone)
    return digits or None


def normalise_name(name: Optional[str]) -> str:
    return " ".join((name or "").strip().lower().split())


def classify_independence(name: Optional[str]) -> str:
    """Independent vs chain - unverified; Google Places data cannot confirm it."""
    if not name:
        return "Uncertain (no name)"
    lowered = name.lower()
    for hint in CHAIN_NAME_HINTS:
        if hint in lowered:
            return "Chain (name match - unverified)"
    return "Independent (likely - unverified)"


def website_opportunity(has_website: bool) -> str:
    if has_website:
        return ("No - website returned by Google Places "
                "(verify independently before pitching; Google data may be incomplete)")
    return ("Yes - no website returned by Google Places "
            "(do NOT assume the business has no website - verify independently)")


def gym_management_opportunity(independence: str, has_website: bool) -> str:
    if independence.startswith("Chain"):
        return "Lower - chain; centralised management software likely"
    if independence.startswith("Uncertain"):
        return "Uncertain - verify business model before pitching"
    if not has_website:
        return "High - independent gym, no website returned by Google Places"
    return "Potential - independent gym with an existing website"


def distance_bucket(distance_meters: Optional[float]) -> str:
    if distance_meters is None:
        return "No coordinates"
    if distance_meters <= 500:
        return "0-500 m"
    if distance_meters <= 1000:
        return "501-1,000 m"
    if distance_meters <= 1500:
        return "1,001-1,500 m"
    return "1,501-2,000 m"


# --------------------------------------------------------------------------- #
# Discovery driver (reuses the existing GooglePlacesSource client)
# --------------------------------------------------------------------------- #
class RadiusDiscovery:
    """Session-only discovery around one fixed centre, reusing GooglePlacesSource."""

    def __init__(self, source: GooglePlacesSource):
        self.source = source
        self.api = source.api
        self.dedup: dict[str, BusinessRecord] = {}
        self.discovery_queries: dict[str, list[str]] = {}
        self.stats = {
            "results_returned": 0,   # total places returned by the API (pre-dedup)
            "duplicates_removed": 0, # repeat Place IDs across queries/pages
            "no_coordinates": 0,
        }
        self.requests_cap = HARD_REQUEST_CAP

    @property
    def requests_made(self) -> int:
        return self.api.requests_made_today

    def within_cap(self) -> bool:
        return self.source.is_available() and self.requests_made < self.requests_cap

    # -- single page fetches (reuse the existing authenticated POST handler) --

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
        result = self.source._post(self.source.api.text_search_path, body)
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
        result = self.source._post(self.source.api.nearby_search_path, body)
        if not isinstance(result, dict):
            return [], None
        return result.get("places") or [], result.get("nextPageToken")

    # -- record conversion (reuse _place_to_record, which computes Haversine) --

    def place_to_record(
        self, place: dict, discovery_query: str, category_label: str
    ) -> Optional[BusinessRecord]:
        rec = self.source._place_to_record(
            place,
            locality="2 km radius search",
            category=category_label,
            centre_coords=CENTRE,
            request_radius_meters=float(RADIUS_METERS),
        )
        if rec is None:
            return None
        raw = rec.raw_data or {}
        # Recompute the Haversine distance from the business's own coordinates
        # (raw float, never rounded before the 2,000 m cutoff is applied).
        location = raw.get("location") or {}
        lat = location.get("latitude")
        lon = location.get("longitude")
        if lat is not None and lon is not None:
            raw["distance_from_centre_meters"] = haversine_distance_meters(
                CENTRE[0], CENTRE[1], float(lat), float(lon)
            )
            raw["within_requested_radius"] = raw["distance_from_centre_meters"] <= RADIUS_METERS
        else:
            raw["distance_from_centre_meters"] = None
            raw["within_requested_radius"] = None
            self.stats["no_coordinates"] += 1
        raw["discovery_query"] = discovery_query
        raw["discovery_category"] = category_label
        raw["address_locality"] = gym_discovery.extract_address_locality(rec.address)
        rec.raw_data = raw
        return rec

    def merge_place(
        self, place: dict, discovery_query: str, category_label: str
    ) -> None:
        place_id = place.get("id")
        if not place_id:
            return
        rec = self.place_to_record(place, discovery_query, category_label)
        if rec is None:
            return
        self.stats["results_returned"] += 1
        if place_id in self.dedup:
            self.stats["duplicates_removed"] += 1
            prev = self.dedup[place_id]
            prev_queries = self.discovery_queries.setdefault(place_id, [])
            if discovery_query not in prev_queries:
                prev_queries.append(discovery_query)
            # Keep the richer category label when types-based coverage found it.
            if category_label != prev.category and category_label not in (
                "Gym (nearby type search)", "Fitness centre (nearby type search)"
            ):
                prev.category = category_label
        else:
            self.discovery_queries[place_id] = [discovery_query]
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
                self.merge_place(place, f"nearby type={gtype}",
                                 f"Gym/fitness (nearby type search: {gtype})")
            if not next_page_token or len(places) < PAGE_SIZE:
                break
            page_token = next_page_token
            time.sleep(PAGE_TOKEN_DELAY)
        return pages


# --------------------------------------------------------------------------- #
# Reporting (terminal only)
# --------------------------------------------------------------------------- #
def load_csv_comparison(csv_path: str) -> tuple[set[str], set[str]]:
    """Read-only comparison: Google Place IDs and business names in the outreach CSV.

    Returns (known_place_ids, known_business_names). Names are normalised for
    comparison only; no CSV content is modified or persisted.
    """
    known_ids: set[str] = set()
    known_names: set[str] = set()
    try:
        with open(csv_path, "r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                pid = (row.get("google_place_id") or "").strip()
                if pid and pid not in (
                    "n/a",
                    "n/a — Overture record (no Google Places match)",
                ):
                    known_ids.add(pid)
                name = (row.get("business_name") or "").strip()
                if name:
                    known_names.add(normalise_name(name))
    except FileNotFoundError:
        print(f"NOTE: existing prospects CSV not found at {csv_path} - skipping comparison.")
    return known_ids, known_names


def display_record(idx: int, rec: BusinessRecord, known_ids: set[str],
                   phone_groups: dict[str, list[str]],
                   name_groups: dict[str, list[str]]) -> None:
    raw = rec.raw_data or {}
    dist = raw.get("distance_from_centre_meters")
    rating = raw.get("rating")
    reviews = raw.get("userRatingCount")
    phone = rec.phone or None
    norm = normalise_phone(phone)

    print(f"[{idx}] {rec.name}")
    print(f"    Business category : {rec.category}")
    types = raw.get("types") or []
    if types:
        print(f"    Google types      : {', '.join(types)}")
    queries = ", ".join(raw.get("_queries", [raw.get("discovery_query", "")]))
    print(f"    Discovered via    : {queries}")
    print(f"    Full address      : {rec.address or 'Not returned'}")
    addr_loc = raw.get("address_locality")
    if addr_loc:
        print(f"    Address locality  : {addr_loc} (from Google address text - evidence only)")
    print(f"    Phone             : {phone or 'Not returned'}")
    print(f"    Website           : {rec.website or 'Not returned'}")
    if rating is not None:
        review_txt = f" ({reviews} review{'s' if reviews and reviews != 1 else ''})" if reviews is not None else ""
        print(f"    Google rating     : {rating}{review_txt}")
    else:
        print(f"    Google rating     : Not returned")
    print(f"    Distance from centre: {dist:.1f} m ({dist/1000:.3f} km)" if dist is not None
          else "    Distance from centre: No location data")
    print(f"    Google Place ID   : {rec.source_record_id or 'Not returned'}")
    known = "ALREADY KNOWN (in gym_outreach_prospects.csv)" if rec.source_record_id in known_ids else "Genuinely new discovery"
    print(f"    Prospect status   : {known}")
    print(f"    Independence      : {classify_independence(rec.name)}")
    print(f"    Website opportunity: {website_opportunity(rec.website is not None)}")
    indep = classify_independence(rec.name)
    print(f"    Mgmt s/w opportunity: {gym_management_opportunity(indep, rec.website is not None)}")
    # Shared-phone warning.
    if norm:
        siblings = [p for p in phone_groups.get(norm, []) if p != rec.name]
        if siblings:
            print(f"    ⚠ SHARED PHONE: same phone as {', '.join(siblings)} - possible duplicate/same owner")
    # Name collision warning (possible duplicate listing / branch).
    same_name = [p for p in name_groups.get(normalise_name(rec.name), []) if p != rec.name]
    if same_name:
        print(f"    ⚠ POSSIBLE DUPLICATE/BRANCH: same name as {', '.join(same_name)} (different Place ID)")
    print(f"    Maps URL          : {rec.source_url or 'Not returned'}")
    print()


def print_section(title: str) -> None:
    print("\n" + "=" * 80)
    print(title)
    print("=" * 80)


def main() -> int:
    config = AppConfig.from_env()  # loads GOOGLE_PLACES_API_KEY from .env

    if not config.api.google_places.enabled or not config.api.google_places.api_key:
        print("ERROR: GOOGLE_PLACES_API_KEY not found in .env / environment.")
        return 1

    # Extend the field mask for this run only (in memory) so rating and review
    # count come back with each result. Nothing is written to disk.
    config.api.google_places.field_mask = FIELD_MASK
    # Keep this run polite but timely (in-memory change only).
    config.policy.download_delay = 1.0

    source = GooglePlacesSource(config, config.policy)
    if not source.is_available():
        print("ERROR: Google Places source is not available.")
        print("  - Check GOOGLE_PLACES_API_KEY in .env,")
        print("  - or the daily request / cost guard may have been reached.")
        return 1

    discovery = RadiusDiscovery(source)

    print(f"Google Places (New) gym discovery - exact 2 km radius")
    print(f"Search centre : {CENTRE_LAT}, {CENTRE_LON}")
    print(f"Radius        : {int(RADIUS_METERS)} m (straight-line / Haversine)")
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

    # ---- Split results (mandatory geographic filtering) ----
    within_radius = []
    outside_radius = []
    no_coords = []
    for rec in discovery.dedup.values():
        dist = (rec.raw_data or {}).get("distance_from_centre_meters")
        if dist is None:
            no_coords.append(rec)
        elif dist <= RADIUS_METERS:
            within_radius.append(rec)
        else:
            outside_radius.append(rec)

    within_radius.sort(key=lambda r: (r.raw_data or {}).get("distance_from_centre_meters") or 0.0)
    outside_radius.sort(key=lambda r: (r.raw_data or {}).get("distance_from_centre_meters") or 0.0)
    no_coords.sort(key=lambda r: r.name or "")

    # Attach discovery queries to records for display.
    for rec in discovery.dedup.values():
        rec.raw_data.setdefault("_queries", discovery.discovery_queries.get(rec.source_record_id, []))

    # Known-place comparison (read-only).
    known_ids, known_names = load_csv_comparison(EXISTING_CSV)

    # Shared-phone / name-collision groups (within the confirmed 2 km list).
    phone_groups: dict[str, list[str]] = {}
    name_groups: dict[str, list[str]] = {}
    for rec in within_radius:
        norm = normalise_phone(rec.phone)
        if norm:
            phone_groups.setdefault(norm, []).append(rec.name)
        name_groups.setdefault(normalise_name(rec.name), []).append(rec.name)

    # ------------------------------------------------------------------ #
    # Report
    # ------------------------------------------------------------------ #
    print_section("GOOGLE PLACES (New) - GYM & FITNESS DISCOVERY (SESSION ONLY)")
    print(f"Search centre : {CENTRE_LAT}, {CENTRE_LON}")
    print(f"Radius        : {int(RADIUS_METERS)} m straight-line (Haversine), unrounded cutoff")
    print(f"Source        : Google Places API (New) - Nearby Search + Text Search")
    print(f"API requests  : {requests_made} / {HARD_REQUEST_CAP} cap "
          f"(est. cost ${requests_made * 0.005:.2f} of $5.00 daily guard)")
    print()

    total_unique = len(discovery.dedup)
    total_within = len(within_radius)
    print(f"Total unique results discovered (all queries, deduplicated by Place ID): {total_unique}")
    print(f"Total businesses within 2 km of {CENTRE_LAT}, {CENTRE_LON}: {total_within}")
    print(f"Results beyond 2 km (Haversine, own coordinates): {len(outside_radius)}")
    print(f"Results with no usable coordinates (excluded, reported separately): {len(no_coords)}")
    print(f"Duplicate Place IDs removed across queries: {discovery.stats['duplicates_removed']}")

    buckets = {"0-500 m": 0, "501-1,000 m": 0, "1,001-1,500 m": 0, "1,501-2,000 m": 0}
    for rec in within_radius:
        buckets[distance_bucket((rec.raw_data or {}).get("distance_from_centre_meters"))] += 1
    print("\nResults grouped by distance from the exact search centre:")
    for bucket in ("0-500 m", "501-1,000 m", "1,001-1,500 m", "1,501-2,000 m"):
        print(f"  {bucket}: {buckets[bucket]}")

    with_phone = sum(1 for r in within_radius if r.phone)
    with_website = sum(1 for r in within_radius if r.website)
    print(f"\nResults with phone numbers : {with_phone} / {total_within}")
    print(f"Results with websites      : {with_website} / {total_within}")
    print(f"Results without websites   : {total_within - with_website} / {total_within}")

    known_within = [r for r in within_radius if r.source_record_id in known_ids]
    new_within = [r for r in within_radius if r.source_record_id not in known_ids]
    print(f"\nAlready-known gyms (Place ID in outreach CSV): {len(known_within)}")
    print(f"Genuinely new discoveries                    : {len(new_within)}")

    # ------------------------------------------------------------------ #
    # Shared-phone warnings
    # ------------------------------------------------------------------ #
    shared_phone_warnings = {p: names for p, names in phone_groups.items() if len(names) > 1}
    print_section("DUPLICATE / SHARED-PHONE WARNINGS (within 2 km)")
    if shared_phone_warnings:
        for phone, names in shared_phone_warnings.items():
            print(f"  ⚠ Phone {phone}: shared by {len(names)} listing(s) -> {', '.join(names)}")
    else:
        print("  No shared phone numbers detected among the within-2 km results.")
    name_collisions = {n: names for n, names in name_groups.items() if len(names) > 1 and n}
    if name_collisions:
        print("\n  Possible duplicate listings / same-name branches (different Place IDs):")
        for norm_name, names in name_collisions.items():
            print(f"  ⚠ '{names[0]}': {len(names)} listing(s) -> {', '.join(names)}")
    else:
        print("\n  No same-name duplicate listings detected among the within-2 km results.")

    # ------------------------------------------------------------------ #
    # Full within-2 km listing
    # ------------------------------------------------------------------ #
    print_section(f"CONFIRMED WITHIN 2 KM - {total_within} BUSINESSES (sorted by distance)")
    for i, rec in enumerate(within_radius, 1):
        display_record(i, rec, known_ids, phone_groups, name_groups)

    # ------------------------------------------------------------------ #
    # Out-of-radius and no-coordinate results (reported separately)
    # ------------------------------------------------------------------ #
    if outside_radius:
        print_section(f"OUTSIDE 2 KM RADIUS - {len(outside_radius)} RESULTS (excluded from confirmed list)")
        for i, rec in enumerate(outside_radius, 1):
            raw = rec.raw_data or {}
            dist = raw.get("distance_from_centre_meters")
            print(f"  [{i}] {rec.name} - {dist:.1f} m from centre - {rec.address or 'No address'} - {rec.source_record_id}")
    if no_coords:
        print_section(f"NO USABLE COORDINATES - {len(no_coords)} RESULTS (excluded from confirmed list)")
        for i, rec in enumerate(no_coords, 1):
            print(f"  [{i}] {rec.name} - {rec.address or 'No address'} - {rec.source_record_id or 'No Place ID'}")

    # ------------------------------------------------------------------ #
    # Known vs new summary
    # ------------------------------------------------------------------ #
    print_section("EXISTING VS GENUINELY NEW PROSPECTS (within 2 km)")
    print(f"Already-known (Place ID matched in {EXISTING_CSV}): {len(known_within)}")
    for rec in known_within:
        print(f"  - {rec.name} ({rec.source_record_id}) - {(rec.raw_data or {}).get('distance_from_centre_meters', 0):.1f} m")
    print(f"Genuinely new discoveries: {len(new_within)}")
    for rec in new_within:
        print(f"  - {rec.name} ({rec.source_record_id}) - {(rec.raw_data or {}).get('distance_from_centre_meters', 0):.1f} m")

    # Name-level overlap with CSV rows that carry no Google Place ID
    # (e.g. Overture-verified rows): same name, different identifier -> verify.
    name_only_overlap = [
        rec
        for rec in new_within
        if normalise_name(rec.name) and normalise_name(rec.name) in known_names
    ]
    if name_only_overlap:
        print("\n  Name-level overlap with CSV (no Place ID on the CSV row - verify manually):")
        for rec in name_only_overlap:
            print(f"  - {rec.name} ({rec.source_record_id}) - "
                  f"{(rec.raw_data or {}).get('distance_from_centre_meters', 0):.1f} m "
                  f"- same name as a listed prospect, different source identifier")

    # ------------------------------------------------------------------ #
    # Top 15 independent-looking prospects
    # ------------------------------------------------------------------ #
    print_section("TOP 15 PROMISING INDEPENDENT-LOOKING PROSPECTS (web-dev + gym-management)")
    print("Ranking weighs: independent status, no website returned, genuinely new,")
    print("smaller-review-count proxy for size, and proximity. Rating is NOT the sort key.\n")

    def prospect_score(rec: BusinessRecord) -> float:
        raw = rec.raw_data or {}
        dist = raw.get("distance_from_centre_meters") or RADIUS_METERS
        reviews = raw.get("userRatingCount")
        independence = classify_independence(rec.name)
        has_website = bool(rec.website)
        is_new = rec.source_record_id not in known_ids
        score = 0.0
        if independence.startswith("Independent"):
            score += 50
        elif independence.startswith("Uncertain"):
            score += 20
        if not has_website:
            score += 40
        if is_new:
            score += 25
        if reviews is None:
            score += 8
        elif reviews < 30:
            score += 20
        elif reviews < 100:
            score += 10
        score += (1.0 - dist / RADIUS_METERS) * 15
        return score

    ranked = sorted(
        within_radius,
        key=lambda r: (-prospect_score(r), (r.raw_data or {}).get("distance_from_centre_meters") or 0.0),
    )
    top = ranked[:15]
    for i, rec in enumerate(top, 1):
        raw = rec.raw_data or {}
        dist = raw.get("distance_from_centre_meters")
        independence = classify_independence(rec.name)
        print(f"  {i:2}. {rec.name}")
        print(f"      Distance: {dist:.1f} m | Rating: {raw.get('rating') or 'n/a'} | "
              f"Reviews: {raw.get('userRatingCount') or 'n/a'} | {independence}")
        print(f"      Address : {rec.address or 'Not returned'}")
        print(f"      Phone   : {rec.phone or 'Not returned'} | Website: {rec.website or 'Not returned'}")
        print(f"      Status  : {'Already known' if rec.source_record_id in known_ids else 'Genuinely new'}")
        print(f"      Pitch   : {website_opportunity(rec.website is not None)}; "
              f"{gym_management_opportunity(independence, rec.website is not None)}")
        print()

    # ------------------------------------------------------------------ #
    # Execution report
    # ------------------------------------------------------------------ #
    print_section("EXECUTION REPORT")
    print(f"Total API requests made : {requests_made}")
    print(f"Total unique results discovered : {total_unique}")
    print(f"Total businesses within 2 km    : {total_within}")
    print(f"Duplicate Place IDs removed     : {discovery.stats['duplicates_removed']}")
    print(f"Results with no coordinates     : {discovery.stats['no_coordinates']}")
    print(f"Results with phone numbers      : {with_phone}")
    print(f"Results with websites           : {with_website}")
    print(f"Results without websites listed : {total_within - with_website}")
    print(f"Already-known prospects         : {len(known_within)}")
    print(f"Genuinely new discoveries       : {len(new_within)}")
    print(f"Shared-phone warnings           : {len(shared_phone_warnings)}")
    print(f"Same-name listings              : {len(name_collisions)}")
    print()
    print("Notes")
    print("-----")
    print("- Distances are Haversine great-circle metres from 18.583750, 73.812917,")
    print("  calculated on each business's own returned coordinates (not address text).")
    print("- The 2,000 m cutoff was applied to the unrounded distance value.")
    print("- Text Search location bias is not a geographic restriction; every Text")
    print("  Search result was independently Haversine-filtered.")
    print("- Chain/independence classification is name-based and UNVERIFIED; Google")
    print("  Places data cannot confirm business structure.")
    print("- Missing website from Google Places does NOT prove the business has no")
    print("  website - verify independently before outreach.")
    print("- No Google Places business content was saved to SQLite, CSV, JSON, Excel")
    print("  or Markdown. Results exist in memory for this session only; Place IDs are")
    print("  the only Google Places field retained. Google Maps/Places attribution")
    print("  applies to this display.")
    print()
    print(GOOGLE_ATTRIBUTION)
    return 0


GOOGLE_ATTRIBUTION = (
    "Data sourced from Google Places API (New). \u00A9 Google. "
    "This display is subject to the Google Maps Platform Terms of Service and "
    "requires proper attribution. Do not republish without attribution."
)


if __name__ == "__main__":
    sys.exit(main())
