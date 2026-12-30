#!/usr/bin/env python3
"""
Phase 2.5 — Independent verification of Overture Maps businesses.

Reads all Overture records from data/businesses.db (read-only, no modifications),
queries OpenStreetMap Overpass API for independent source data, and classifies
each record as:
  * Confirmed
  * Probable
  * Needs manual verification
  * Potential duplicate
  * Could not verify

Uses only OSM data (ODbL license, permits retention with attribution).
Does NOT use Google Places for bulk verification.
Does NOT modify the original database.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import requests
from rapidfuzz import fuzz, process

DB_PATH = "data/businesses.db"
OUTPUT_CSV = "phase_reports/phase25/overture_verification_results.csv"
REPORT_MD = "phase_reports/phase25/PHASE25_VERIFICATION_REPORT.md"

# Overpass API endpoint (public, respects ODbL)
OVERPASS_URL = "https://overpass-api.de/api/interpreter"

# Locality bounding boxes (lat_min, lon_min, lat_max, lon_max)
# Based on LOCALITY_CENTER_POINTS from config.py with ~1.5km radius
LOCALITY_BBOXES: Dict[str, Tuple[float, float, float, float]] = {
    "Aundh": (18.5625, 73.8040, 18.5740, 73.8170),
    "Pimple Gurav": (18.5835, 73.8065, 18.5950, 73.8190),
    "Pimple Saudagar": (18.5920, 73.7915, 18.6040, 73.8045),
    "Sangvi": (18.5875, 73.8220, 18.5995, 73.8345),
    "Dapodi": (18.5730, 73.8200, 18.5845, 73.8325),
}

# Overpass query: find all businesses (nodes/ways with amenity/shop/leisure/etc.)
OVERPASS_QUERY_TEMPLATE = """
[out:json][timeout:60];
(
  node["amenity"]({lat_min},{lon_min},{lat_max},{lon_max});
  node["shop"]({lat_min},{lon_min},{lat_max},{lon_max});
  node["leisure"]({lat_min},{lon_min},{lat_max},{lon_max});
  node["tourism"]({lat_min},{lon_min},{lat_max},{lon_max});
  node["office"]({lat_min},{lon_min},{lat_max},{lon_max});
  node["healthcare"]({lat_min},{lon_min},{lat_max},{lon_max});
  way["amenity"]({lat_min},{lon_min},{lat_max},{lon_max});
  way["shop"]({lat_min},{lon_min},{lat_max},{lon_max});
  way["leisure"]({lat_min},{lon_min},{lat_max},{lon_max});
  way["tourism"]({lat_min},{lon_min},{lat_max},{lon_max});
  way["office"]({lat_min},{lon_min},{lat_max},{lon_max});
  way["healthcare"]({lat_min},{lon_min},{lat_max},{lon_max});
);
out center tags;
"""

# Category mapping: Overture basic_category -> OSM tags we expect
CATEGORY_OSM_TAGS: Dict[str, List[str]] = {
    "Retail shops": ["shop"],
    "Grocery stores": ["shop"],
    "Restaurants and cafes": ["amenity"],
    "Bakeries": ["shop"],
    "Clothing stores": ["shop"],
    "Electronics shops": ["shop"],
    "Furniture stores": ["shop"],
    "Hardware stores": ["shop"],
    "Automobile garages": ["amenity", "shop"],
    "Salons and beauty parlours": ["amenity", "shop"],
    "Gyms": ["leisure"],
    "Coaching classes": ["amenity"],
    "Real estate agencies": ["office"],
    "Repair services": ["shop"],
    "Professional services": ["office"],
}

# OSM tag -> project category mapping (reverse lookup)
OSM_TAG_TO_CATEGORY: Dict[str, str] = {}
for _cat, _tags in CATEGORY_OSM_TAGS.items():
    for _tag in _tags:
        OSM_TAG_TO_CATEGORY.setdefault(_tag, []).append(_cat)


@dataclass
class OSMBusiness:
    """A business found in OpenStreetMap."""
    osm_type: str  # node or way
    osm_id: int
    lat: float
    lon: float
    name: Optional[str]
    tags: Dict[str, str]
    matched_overture_ids: List[str] = field(default_factory=list)


@dataclass
class VerificationResult:
    """Verification result for one Overture record."""
    id: int
    name: str
    category: str
    locality: str
    address: Optional[str]
    phone: Optional[str]
    website: Optional[str]
    overture_confidence: Optional[float]
    overture_basic_category: Optional[str]
    osm_matches: List[OSMBusiness] = field(default_factory=list)
    best_osm_match: Optional[OSMBusiness] = None
    name_similarity: float = 0.0
    distance_meters: Optional[float] = None
    category_match: bool = False
    address_similarity: float = 0.0
    classification: str = "Could not verify"
    classification_reason: str = ""
    raw_data: Dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _normalize_name(name: Optional[str]) -> str:
    """Normalize a business name for comparison."""
    if not name:
        return ""
    name = name.lower().strip()
    # Remove common business suffixes/prefixes
    name = re.sub(r"\b(ltd|limited|pvt|private|llp|llc|inc|corp|corporation|co\b)\b", "", name)
    # Remove punctuation and extra whitespace
    name = re.sub(r"[^\w\s]", " ", name)
    name = re.sub(r"\s+", " ", name).strip()
    return name


def _normalize_address(addr: Optional[str]) -> str:
    """Normalize an address for comparison."""
    if not addr:
        return ""
    addr = addr.lower().strip()
    addr = re.sub(r"[^\w\s]", " ", addr)
    addr = re.sub(r"\s+", " ", addr).strip()
    return addr


def _haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two points in metres."""
    R = 6_371_000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (math.sin(d_phi / 2) ** 2
         + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2)
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c


def _extract_osm_tags(osm_element: Dict[str, Any]) -> Dict[str, str]:
    """Extract tags from an OSM element."""
    tags = osm_element.get("tags", {}) or {}
    return {k: v for k, v in tags.items() if isinstance(v, str)}


def _extract_osm_location(osm_element: Dict[str, Any]) -> Optional[Tuple[float, float]]:
    """Extract lat/lon from an OSM element."""
    if osm_element.get("type") == "node":
        lat = osm_element.get("lat")
        lon = osm_element.get("lon")
        if lat is not None and lon is not None:
            return (float(lat), float(lon))
    # For ways, look for center
    center = osm_element.get("center", {})
    lat = center.get("lat")
    lon = center.get("lon")
    if lat is not None and lon is not None:
        return (float(lat), float(lon))
    return None


# ---------------------------------------------------------------------------
# OSM querying
# ---------------------------------------------------------------------------

def fetch_osm_businesses_for_locality(
    locality: str,
    bbox: Tuple[float, float, float, float],
    session: requests.Session,
) -> List[OSMBusiness]:
    """Query Overpass API for all businesses in a locality bounding box."""
    lat_min, lon_min, lat_max, lon_max = bbox
    query = OVERPASS_QUERY_TEMPLATE.format(
        lat_min=lat_min, lon_min=lon_min, lat_max=lat_max, lon_max=lon_max,
    )

    try:
        resp = session.post(OVERPASS_URL, data={"data": query}, timeout=90)
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:
        print(f"  WARNING: Overpass query failed for {locality}: {exc}")
        return []

    businesses: List[OSMBusiness] = []
    elements = data.get("elements", []) or []
    for el in elements:
        tags = _extract_osm_tags(el)
        name = tags.get("name")
        if not name:
            continue  # Skip unnamed elements
        location = _extract_osm_location(el)
        if location is None:
            continue
        osm_bus = OSMBusiness(
            osm_type=el.get("type", "node"),
            osm_id=el.get("id", 0),
            lat=location[0],
            lon=location[1],
            name=name,
            tags=tags,
        )
        businesses.append(osm_bus)

    return businesses


# ---------------------------------------------------------------------------
# Matching logic
# ---------------------------------------------------------------------------

def _match_overture_to_osm(
    overture: Dict[str, Any],
    osm_businesses: List[OSMBusiness],
) -> Tuple[Optional[OSMBusiness], float, float, bool, float]:
    """
    Match an Overture record against OSM businesses.

    Returns (best_match, name_similarity, distance_meters, category_match, address_similarity).
    """
    overture_name_norm = _normalize_name(overture["name"])
    overture_lat = overture.get("lat")
    overture_lon = overture.get("lon")
    overture_addr_norm = _normalize_address(overture.get("address"))
    overture_cat = overture.get("category", "")

    best_match: Optional[OSMBusiness] = None
    best_score = 0.0

    for osm_bus in osm_businesses:
        # Name similarity
        osm_name_norm = _normalize_name(osm_bus.name)
        if not osm_name_norm or not overture_name_norm:
            name_sim = 0.0
        else:
            name_sim = fuzz.ratio(overture_name_norm, osm_name_norm) / 100.0

        # Skip if name similarity is too low
        if name_sim < 0.4:
            continue

        # Geographic distance
        distance = None
        if overture_lat is not None and overture_lon is not None:
            distance = _haversine_meters(
                float(overture_lat), float(overture_lon),
                osm_bus.lat, osm_bus.lon,
            )

        # Category match
        cat_match = False
        osm_tags = osm_bus.tags
        for osm_key in ("amenity", "shop", "leisure", "tourism", "office", "healthcare"):
            if osm_key in osm_tags:
                expected_cats = OSM_TAG_TO_CATEGORY.get(osm_key, [])
                if overture_cat in expected_cats or overture_cat == "Unmapped":
                    cat_match = True
                    break

        # Address similarity
        addr_sim = 0.0
        if overture_addr_norm:
            osm_addr = osm_tags.get("addr:street", "") or ""
            osm_house = osm_tags.get("addr:housenumber", "") or ""
            osm_full = f"{osm_house} {osm_addr}".strip()
            if osm_full:
                addr_sim = fuzz.ratio(overture_addr_norm, _normalize_address(osm_full)) / 100.0

        # Combined score: weight name heavily, then distance and address
        score = name_sim * 0.5
        if distance is not None and distance < 100:
            score += 0.25
        elif distance is not None and distance < 500:
            score += 0.15
        if addr_sim > 0.5:
            score += 0.15
        if cat_match:
            score += 0.1

        if score > best_score:
            best_score = score
            best_match = osm_bus

    if best_match is None:
        return None, 0.0, None, False, 0.0

    # Recompute detailed metrics for best match
    osm_name_norm = _normalize_name(best_match.name)
    name_sim = fuzz.ratio(overture_name_norm, osm_name_norm) / 100.0 if osm_name_norm and overture_name_norm else 0.0

    distance = None
    if overture_lat is not None and overture_lon is not None:
        distance = _haversine_meters(
            float(overture_lat), float(overture_lon),
            best_match.lat, best_match.lon,
        )

    cat_match = False
    osm_tags = best_match.tags
    for osm_key in ("amenity", "shop", "leisure", "tourism", "office", "healthcare"):
        if osm_key in osm_tags:
            expected_cats = OSM_TAG_TO_CATEGORY.get(osm_key, [])
            if overture_cat in expected_cats or overture_cat == "Unmapped":
                cat_match = True
                break

    addr_sim = 0.0
    if overture_addr_norm:
        osm_addr = osm_tags.get("addr:street", "") or ""
        osm_house = osm_tags.get("addr:housenumber", "") or ""
        osm_full = f"{osm_house} {osm_addr}".strip()
        if osm_full:
            addr_sim = fuzz.ratio(overture_addr_norm, _normalize_address(osm_full)) / 100.0

    return best_match, name_sim, distance, cat_match, addr_sim


def _classify(
    name_sim: float,
    distance_meters: Optional[float],
    category_match: bool,
    address_sim: float,
    num_osm_matches_nearby: int,
) -> Tuple[str, str]:
    """
    Classify a verification result.

    Returns (classification, reason).
    """
    # Confirmed: strong name match + close distance + category match
    if (name_sim >= 0.85 and
            distance_meters is not None and distance_meters < 100 and
            category_match):
        return "Confirmed", "Strong name match, within 100m, category consistent"

    # Confirmed: very strong name match + close distance
    if name_sim >= 0.90 and distance_meters is not None and distance_meters < 200:
        return "Confirmed", "Very strong name match, within 200m"

    # Probable: good name match + reasonable distance
    if (name_sim >= 0.70 and
            distance_meters is not None and distance_meters < 500 and
            (category_match or address_sim > 0.5)):
        return "Probable", "Good name match, within 500m, category/address consistent"

    # Probable: strong name match alone
    if name_sim >= 0.85 and distance_meters is not None and distance_meters < 500:
        return "Probable", "Strong name match, within 500m"

    # Needs manual verification: moderate name match
    if name_sim >= 0.50 and distance_meters is not None and distance_meters < 1000:
        return "Needs manual verification", "Moderate name match, within 1km, needs review"

    # Potential duplicate: multiple OSM matches nearby with similar names
    if num_osm_matches_nearby > 1 and name_sim >= 0.60:
        return "Potential duplicate", "Multiple nearby OSM matches with similar names"

    # Could not verify: weak or no match
    if name_sim < 0.50 or (distance_meters is not None and distance_meters > 1000):
        return "Could not verify", "No sufficiently close OSM match found"

    return "Needs manual verification", "Insufficient evidence for confident classification"


# ---------------------------------------------------------------------------
# Main verification
# ---------------------------------------------------------------------------

def load_overture_records(db_path: str) -> List[Dict[str, Any]]:
    """Load all Overture records from the database (read-only)."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    cur = conn.execute(
        "SELECT * FROM businesses WHERE source_name = 'Overture Maps' ORDER BY id"
    )
    records = [dict(r) for r in cur.fetchall()]
    conn.close()
    return records


def parse_overture_location(raw_data_str: str) -> Tuple[Optional[float], Optional[float]]:
    """Extract lat/lon from Overture raw_data JSON bbox."""
    if not raw_data_str:
        return None, None
    try:
        data = json.loads(raw_data_str)
        bbox = data.get("bbox", {})
        xmin = bbox.get("xmin")
        ymin = bbox.get("ymin")
        xmax = bbox.get("xmax")
        ymax = bbox.get("ymax")
        if xmin is not None and xmax is not None and ymin is not None and ymax is not None:
            # Return center of bbox
            lon = (float(xmin) + float(xmax)) / 2
            lat = (float(ymin) + float(ymax)) / 2
            return lat, lon
    except (json.JSONDecodeError, ValueError, TypeError):
        pass
    return None, None


def main() -> int:
    print("=" * 70)
    print("PHASE 2.5 — Overture Business Verification")
    print("=" * 70)
    print()

    # Stage 1: Load records
    print("Stage 1: Loading Overture records from database...")
    records = load_overture_records(DB_PATH)
    print(f"  Loaded {len(records)} Overture records (read-only, no modifications)")
    print()

    # Stage 2: Fetch OSM data per locality
    print("Stage 2: Fetching OpenStreetMap data per locality...")
    session = requests.Session()
    session.headers.update({"User-Agent": "LocalBusinessOpportunityFinder/1.0 (verification)"})

    osm_by_locality: Dict[str, List[OSMBusiness]] = {}
    for locality in LOCALITY_BBOXES:
        bbox = LOCALITY_BBOXES[locality]
        print(f"  Querying OSM for {locality}...")
        businesses = fetch_osm_businesses_for_locality(locality, bbox, session)
        osm_by_locality[locality] = businesses
        print(f"    Found {len(businesses)} named OSM businesses")
        time.sleep(1)  # Be polite to Overpass API

    print()

    # Stage 3: Match and classify
    print("Stage 3: Matching Overture records to OSM and classifying...")
    results: List[VerificationResult] = []

    for i, rec in enumerate(records):
        locality = rec["locality"]
        osm_businesses = osm_by_locality.get(locality, [])

        # Parse location from raw_data
        lat, lon = parse_overture_location(rec.get("raw_data", ""))

        # Build overture dict for matching
        overture_dict = {
            "name": rec.get("name", ""),
            "category": rec.get("category", ""),
            "locality": rec.get("locality", ""),
            "address": rec.get("address"),
            "phone": rec.get("phone"),
            "website": rec.get("website"),
            "lat": lat,
            "lon": lon,
        }

        # Match against OSM
        best_match, name_sim, distance, cat_match, addr_sim = _match_overture_to_osm(
            overture_dict, osm_businesses
        )

        # Count nearby OSM matches for duplicate detection
        nearby_count = 0
        if lat is not None and lon is not None:
            for osm_bus in osm_businesses:
                d = _haversine_meters(lat, lon, osm_bus.lat, osm_bus.lon)
                if d < 200:
                    nearby_count += 1

        # Classify
        classification, reason = _classify(
            name_sim, distance, cat_match, addr_sim, nearby_count
        )

        result = VerificationResult(
            id=rec["id"],
            name=rec.get("name", ""),
            category=rec.get("category", ""),
            locality=rec.get("locality", ""),
            address=rec.get("address"),
            phone=rec.get("phone"),
            website=rec.get("website"),
            overture_confidence=rec.get("overture_confidence"),
            overture_basic_category=rec.get("overture_basic_category"),
            osm_matches=[best_match] if best_match else [],
            best_osm_match=best_match,
            name_similarity=name_sim,
            distance_meters=distance,
            category_match=cat_match,
            address_similarity=addr_sim,
            classification=classification,
            classification_reason=reason,
            raw_data={
                "overture_gers_id": rec.get("source_record_id"),
                "osm_match_name": best_match.name if best_match else None,
                "osm_match_type": best_match.osm_type if best_match else None,
                "osm_match_id": best_match.osm_id if best_match else None,
                "osm_tags": best_match.tags if best_match else {},
            },
        )
        results.append(result)

        if (i + 1) % 200 == 0:
            print(f"  Processed {i + 1}/{len(records)} records...")

    print(f"  Processed {len(results)} records")
    print()

    # Stage 4: Summary statistics
    print("Stage 4: Computing summary statistics...")
    classification_counts: Dict[str, int] = {}
    for r in results:
        classification_counts[r.classification] = classification_counts.get(r.classification, 0) + 1

    print("\nClassification summary:")
    for cls in ["Confirmed", "Probable", "Needs manual verification",
                "Potential duplicate", "Could not verify"]:
        count = classification_counts.get(cls, 0)
        pct = (count / len(results) * 100) if results else 0
        print(f"  {cls}: {count} ({pct:.1f}%)")

    # Locality-wise distribution
    print("\nBy locality:")
    for locality in sorted(LOCALITY_BBOXES.keys()):
        local_results = [r for r in results if r.locality == locality]
        if not local_results:
            continue
        local_counts: Dict[str, int] = {}
        for r in local_results:
            local_counts[r.classification] = local_counts.get(r.classification, 0) + 1
        print(f"  {locality}: {len(local_results)} total")
        for cls in ["Confirmed", "Probable", "Needs manual verification",
                    "Potential duplicate", "Could not verify"]:
            c = local_counts.get(cls, 0)
            if c > 0:
                print(f"    {cls}: {c}")

    # Category-wise distribution
    print("\nBy category (top 10):")
    cat_counts: Dict[str, int] = {}
    for r in results:
        cat_counts[r.category] = cat_counts.get(r.category, 0) + 1
    for cat, count in sorted(cat_counts.items(), key=lambda x: -x[1])[:10]:
        confirmed = sum(1 for r in results if r.category == cat and r.classification == "Confirmed")
        print(f"  {cat}: {count} total, {confirmed} confirmed")

    # Data quality problems
    print("\nData quality problems:")
    no_phone = sum(1 for r in results if not r.phone)
    no_website = sum(1 for r in results if not r.website)
    no_address = sum(1 for r in results if not r.address)
    unmapped = sum(1 for r in results if r.category == "Unmapped")
    very_low_conf = sum(1 for r in results if r.overture_confidence is not None and r.overture_confidence < 0.3)
    print(f"  Records without phone: {no_phone}")
    print(f"  Records without website: {no_website}")
    print(f"  Records without address: {no_address}")
    print(f"  Records with 'Unmapped' category: {unmapped}")
    print(f"  Records with Overture confidence < 0.3: {very_low_conf}")

    # Write CSV
    print(f"\nWriting verification results to {OUTPUT_CSV}...")
    import csv
    with open(OUTPUT_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "id", "name", "category", "locality", "address", "phone", "website",
            "overture_confidence", "overture_basic_category",
            "osm_match_name", "osm_match_type", "osm_match_id", "osm_distance_meters",
            "name_similarity", "category_match", "address_similarity",
            "classification", "classification_reason"
        ])
        for r in results:
            writer.writerow([
                r.id, r.name, r.category, r.locality, r.address or "",
                r.phone or "", r.website or "",
                r.overture_confidence or "", r.overture_basic_category or "",
                r.best_osm_match.name if r.best_osm_match else "",
                r.best_osm_match.osm_type if r.best_osm_match else "",
                r.best_osm_match.osm_id if r.best_osm_match else "",
                f"{r.distance_meters:.0f}" if r.distance_meters is not None else "",
                f"{r.name_similarity:.2f}",
                "yes" if r.category_match else "no",
                f"{r.address_similarity:.2f}",
                r.classification, r.classification_reason,
            ])
    print(f"  Wrote {len(results)} rows to CSV")

    # Write report
    print(f"Writing report to {REPORT_MD}...")
    write_report(results, classification_counts, REPORT_MD)
    print("  Report written")

    print("\n" + "=" * 70)
    print("Phase 2.5 verification complete")
    print("=" * 70)
    return 0


def write_report(
    results: List[VerificationResult],
    classification_counts: Dict[str, int],
    report_path: str,
) -> None:
    total = len(results)
    lines: List[str] = []

    lines.append("# Phase 2.5 — Overture Business Verification Report")
    lines.append("")
    lines.append("## Overview")
    lines.append("")
    lines.append("Independent verification of all 2,263 Overture Maps business records")
    lines.append("in `data/businesses.db` using OpenStreetMap (ODbL) as the")
    lines.append("independent verification source. The original database was not")
    lines.append("modified. No Google Places data was bulk-downloaded or persisted.")
    lines.append("")
    lines.append(f"**Total businesses assessed:** {total}")
    lines.append("")

    lines.append("## Classification Summary")
    lines.append("")
    lines.append("| Classification | Count | Percentage |")
    lines.append("|----------------|-------|------------|")
    for cls in ["Confirmed", "Probable", "Needs manual verification",
                "Potential duplicate", "Could not verify"]:
        count = classification_counts.get(cls, 0)
        pct = (count / total * 100) if total else 0
        lines.append(f"| {cls} | {count} | {pct:.1f}% |")
    lines.append("")

    lines.append("## Classification Definitions")
    lines.append("")
    lines.append("- **Confirmed:** Strong name match (≥85%), within 100–200m, category consistent")
    lines.append("- **Probable:** Good name match (≥70%), within 500m, category/address consistent")
    lines.append("- **Needs manual verification:** Moderate name match (≥50%), within 1km, needs review")
    lines.append("- **Potential duplicate:** Multiple nearby OSM matches with similar names")
    lines.append("- **Could not verify:** No sufficiently close OSM match found")
    lines.append("")

    lines.append("## Locality-wise Distribution")
    lines.append("")
    lines.append("| Locality | Total | Confirmed | Probable | Manual Review | Potential Duplicate | Could Not Verify |")
    lines.append("|----------|-------|-----------|----------|---------------|---------------------|------------------|")
    for locality in sorted(LOCALITY_BBOXES.keys()):
        local_results = [r for r in results if r.locality == locality]
        if not local_results:
            continue
        local_counts: Dict[str, int] = {}
        for r in local_results:
            local_counts[r.classification] = local_counts.get(r.classification, 0) + 1
        lines.append(
            f"| {locality} | {len(local_results)} | "
            f"{local_counts.get('Confirmed', 0)} | {local_counts.get('Probable', 0)} | "
            f"{local_counts.get('Needs manual verification', 0)} | "
            f"{local_counts.get('Potential duplicate', 0)} | "
            f"{local_counts.get('Could not verify', 0)} |"
        )
    lines.append("")

    lines.append("## Category-wise Distribution")
    lines.append("")
    lines.append("| Category | Total | Confirmed | Probable | Manual Review | Could Not Verify |")
    lines.append("|----------|-------|-----------|----------|---------------|------------------|")
    cat_counts: Dict[str, int] = {}
    for r in results:
        cat_counts[r.category] = cat_counts.get(r.category, 0) + 1
    for cat in sorted(cat_counts.keys()):
        cat_results = [r for r in results if r.category == cat]
        confirmed = sum(1 for r in cat_results if r.classification == "Confirmed")
        probable = sum(1 for r in cat_results if r.classification == "Probable")
        manual = sum(1 for r in cat_results if r.classification == "Needs manual verification")
        could_not = sum(1 for r in cat_results if r.classification == "Could not verify")
        lines.append(
            f"| {cat} | {len(cat_results)} | {confirmed} | {probable} | "
            f"{manual} | {could_not} |"
        )
    lines.append("")

    lines.append("## Data Quality Problems")
    lines.append("")
    no_phone = sum(1 for r in results if not r.phone)
    no_website = sum(1 for r in results if not r.website)
    no_address = sum(1 for r in results if not r.address)
    unmapped = sum(1 for r in results if r.category == "Unmapped")
    very_low_conf = sum(1 for r in results if r.overture_confidence is not None and r.overture_confidence < 0.3)
    lines.append(f"- Records without phone: {no_phone}")
    lines.append(f"- Records without website: {no_website}")
    lines.append(f"- Records without address: {no_address}")
    lines.append(f"- Records with 'Unmapped' category: {unmapped}")
    lines.append(f"- Records with Overture confidence < 0.3: {very_low_conf}")
    lines.append("")

    lines.append("## Recommended Next Steps")
    lines.append("")
    lines.append("1. **Manual review of 'Needs manual verification' records** — These have")
    lines.append("   moderate OSM name matches but need human confirmation of name, address,")
    lines.append("   and category consistency.")
    lines.append("")
    lines.append("2. **Investigate 'Could not verify' records** — These have no close OSM")
    lines.append("   match. They may be genuinely missing from OSM, newly opened, or")
    lines.append("   incorrectly located in the Overture data.")
    lines.append("")
    lines.append("3. **Resolve 'Potential duplicate' records** — Multiple Overture records")
    lines.append("   may refer to the same physical business. Review and merge where appropriate.")
    lines.append("")
    lines.append("4. **Improve 'Unmapped' category records** — 1,614 records lack a project")
    lines.append("   category. Consider additional Overture taxonomy mapping.")
    lines.append("")
    lines.append("5. **Use Google Places for targeted spot checks** — For individual records")
    lines.append("   where verification is critical, use the existing Google Places live search")
    lines.append("   (Phase 2.4) for one-off lookups, respecting API quota limits.")
    lines.append("")
    lines.append("## Data Sources")
    lines.append("")
    lines.append("- **Primary dataset:** Overture Maps Places (release 2026-12-16.0)")
    lines.append("  - License: CDLA-Permissive-2.0")
    lines.append("  - Stored in: `data/businesses.db` (read-only, unmodified)")
    lines.append("- **Verification source:** OpenStreetMap (Overpass API)")
    lines.append("  - License: ODbL (Open Data Commons Open Database License)")
    lines.append("  - Attribution: © OpenStreetMap contributors")
    lines.append("")
    lines.append("## Output Files")
    lines.append("")
    lines.append("- `phase_reports/phase25/overture_verification_results.csv` —")
    lines.append("  Per-record verification results with OSM match details")
    lines.append("- `phase_reports/phase25/PHASE25_VERIFICATION_REPORT.md` — This report")
    lines.append("")

    with open(report_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


if __name__ == "__main__":
    sys.exit(main())