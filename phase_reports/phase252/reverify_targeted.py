#!/usr/bin/env python3
"""
Phase 2.5.2 — Targeted OSM reverification for Pimple Gurav, Dapodi, Pimple Saudagar.

Reads data/businesses.db as read-only. Queries OpenStreetMap Overpass API using
data-driven bounding boxes derived from actual Overture record coordinates.
Matches against existing Phase 2.5 matching logic (unchanged thresholds).

Output files:
  phase_reports/phase252/targeted_reverification_results.csv
  phase_reports/phase252/locality_coverage_report.csv
  phase_reports/phase252/before_after_comparison.csv
"""

from __future__ import annotations

import csv
import json
import math
import sqlite3
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import requests
from rapidfuzz import fuzz

DB_PATH = "data/businesses.db"
OUT_DIR = "phase_reports/phase252"
RESULTS_CSV = f"{OUT_DIR}/targeted_reverification_results.csv"
COVERAGE_CSV = f"{OUT_DIR}/locality_coverage_report.csv"
COMPARISON_CSV = f"{OUT_DIR}/before_after_comparison.csv"

TARGET_LOCALITIES = ["Pimple Gurav", "Dapodi", "Pimple Saudagar"]

# Previous Phase 2.5 results (for before/after comparison)
PREVIOUS_RESULTS_CSV = "phase_reports/phase25/overture_verification_results.csv"

OVERPASS_URL = "https://overpass-api.de/api/interpreter"

# Data-driven retrieval boxes derived from Step 1 coordinate analysis.
# These boxes tightly bound the actual Overture record coordinate distributions
# plus a ~300m buffer (~0.003 deg latitude, ~0.004 deg longitude at this latitude).
# Buffer ensures records near box edges are covered and OSM has context.
RETRIEVAL_BOXES: Dict[str, Tuple[float, float, float, float]] = {
    # Pimple Gurav: coords lat[18.6240,18.6389], lon[73.8230,73.8385]
    "Pimple Gurav": (18.6210, 73.8200, 18.6420, 73.8415),
    # Dapodi: coords lat[18.6100,18.6240], lon[73.8260,73.8410]
    "Dapodi": (18.6070, 73.8230, 18.6270, 73.8440),
    # Pimple Saudagar: coords lat[18.6053,18.6200], lon[73.8005,73.8148]
    "Pimple Saudagar": (18.6020, 73.7975, 18.6230, 73.8180),
}

# Category mapping (unchanged from Phase 2.5)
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

OSM_TAG_TO_CATEGORY: Dict[str, List[str]] = {}
for _cat, _tags in CATEGORY_OSM_TAGS.items():
    for _tag in _tags:
        OSM_TAG_TO_CATEGORY.setdefault(_tag, []).append(_cat)

# Classification thresholds (unchanged from Phase 2.5)
CONFIRMED_NAME_SIM = 0.85
CONFIRMED_DIST_1 = 100.0
CONFIRMED_DIST_2 = 200.0
PROBABLE_NAME_SIM = 0.70
PROBABLE_DIST = 500.0
MANUAL_NAME_SIM = 0.50
MANUAL_DIST = 1000.0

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


@dataclass
class OSMBusiness:
    osm_type: str
    osm_id: int
    lat: float
    lon: float
    name: Optional[str]
    tags: Dict[str, str]


@dataclass
class VerificationResult:
    id: int
    name: str
    category: str
    locality: str
    address: Optional[str]
    phone: Optional[str]
    website: Optional[str]
    overture_confidence: Optional[float]
    overture_basic_category: Optional[str]
    overture_lat: Optional[float]
    overture_lon: Optional[float]
    osm_match_name: Optional[str]
    osm_match_type: Optional[str]
    osm_match_id: Optional[int]
    osm_lat: Optional[float]
    osm_lon: Optional[float]
    distance_meters: Optional[float]
    name_similarity: float
    category_match: bool
    address_similarity: float
    classification: str
    classification_reason: str
    previous_classification: Optional[str] = None


def _normalize_name(name: Optional[str]) -> str:
    if not name:
        return ""
    name = name.lower().strip()
    name = __import__("re").sub(r"\b(ltd|limited|pvt|private|llp|llc|inc|corp|corporation|co\b)\b", "", name)
    name = __import__("re").sub(r"[^\w\s]", " ", name)
    name = __import__("re").sub(r"\s+", " ", name).strip()
    return name


def _normalize_address(addr: Optional[str]) -> str:
    if not addr:
        return ""
    addr = addr.lower().strip()
    addr = __import__("re").sub(r"[^\w\s]", " ", addr)
    addr = __import__("re").sub(r"\s+", " ", addr).strip()
    return addr


def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 6_371_000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (math.sin(d_phi / 2) ** 2
         + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2)
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c


def _extract_osm_tags(el: Dict[str, Any]) -> Dict[str, str]:
    tags = el.get("tags", {}) or {}
    return {k: v for k, v in tags.items() if isinstance(v, str)}


def _extract_osm_location(el: Dict[str, Any]) -> Optional[Tuple[float, float]]:
    if el.get("type") == "node":
        lat = el.get("lat")
        lon = el.get("lon")
        if lat is not None and lon is not None:
            return (float(lat), float(lon))
    center = el.get("center", {})
    lat = center.get("lat")
    lon = center.get("lon")
    if lat is not None and lon is not None:
        return (float(lat), float(lon))
    return None


def fetch_osm_businesses(
    locality: str,
    bbox: Tuple[float, float, float, float],
    session: requests.Session,
) -> List[OSMBusiness]:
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
    seen_ids: set = set()
    for el in data.get("elements", []) or []:
        tags = _extract_osm_tags(el)
        name = tags.get("name")
        if not name:
            continue
        location = _extract_osm_location(el)
        if location is None:
            continue
        uid = f"{el.get('type')}/{el.get('id')}"
        if uid in seen_ids:
            continue
        seen_ids.add(uid)
        businesses.append(OSMBusiness(
            osm_type=el.get("type", "node"),
            osm_id=el.get("id", 0),
            lat=location[0],
            lon=location[1],
            name=name,
            tags=tags,
        ))
    return businesses


def match_record_to_osm(
    overture: Dict[str, Any],
    osm_businesses: List[OSMBusiness],
) -> Tuple[Optional[OSMBusiness], float, Optional[float], bool, float]:
    oname = _normalize_name(overture["name"])
    olat = overture.get("lat")
    olon = overture.get("lon")
    oaddr = _normalize_address(overture.get("address"))
    ocat = overture.get("category", "")

    best: Optional[OSMBusiness] = None
    best_score = 0.0

    for osm in osm_businesses:
        osname = _normalize_name(osm.name)
        if not osname or not oname:
            continue
        name_sim = fuzz.ratio(oname, osname) / 100.0
        if name_sim < 0.4:
            continue

        dist = None
        if olat is not None and olon is not None:
            dist = haversine_meters(float(olat), float(olon), osm.lat, osm.lon)

        cat_match = False
        for ok in ("amenity", "shop", "leisure", "tourism", "office", "healthcare"):
            if ok in osm.tags:
                expected = OSM_TAG_TO_CATEGORY.get(ok, [])
                if ocat in expected or ocat == "Unmapped":
                    cat_match = True
                    break

        addr_sim = 0.0
        if oaddr:
            osm_addr = osm.tags.get("addr:street", "") or ""
            osm_house = osm.tags.get("addr:housenumber", "") or ""
            osm_full = f"{osm_house} {osm_addr}".strip()
            if osm_full:
                addr_sim = fuzz.ratio(oaddr, _normalize_address(osm_full)) / 100.0

        score = name_sim * 0.5
        if dist is not None and dist < 100:
            score += 0.25
        elif dist is not None and dist < 500:
            score += 0.15
        if addr_sim > 0.5:
            score += 0.15
        if cat_match:
            score += 0.1

        if score > best_score:
            best_score = score
            best = osm

    if best is None:
        return None, 0.0, None, False, 0.0

    osname = _normalize_name(best.name)
    name_sim = fuzz.ratio(oname, osname) / 100.0 if osname and oname else 0.0
    dist = None
    if olat is not None and olon is not None:
        dist = haversine_meters(float(olat), float(olon), best.lat, best.lon)
    cat_match = False
    for ok in ("amenity", "shop", "leisure", "tourism", "office", "healthcare"):
        if ok in best.tags:
            expected = OSM_TAG_TO_CATEGORY.get(ok, [])
            if ocat in expected or ocat == "Unmapped":
                cat_match = True
                break
    addr_sim = 0.0
    if oaddr:
        osm_addr = best.tags.get("addr:street", "") or ""
        osm_house = best.tags.get("addr:housenumber", "") or ""
        osm_full = f"{osm_house} {osm_addr}".strip()
        if osm_full:
            addr_sim = fuzz.ratio(oaddr, _normalize_address(osm_full)) / 100.0
    return best, name_sim, dist, cat_match, addr_sim


def classify(
    name_sim: float,
    dist: Optional[float],
    cat_match: bool,
    addr_sim: float,
    nearby_count: int,
) -> Tuple[str, str]:
    if name_sim >= CONFIRMED_NAME_SIM and dist is not None and dist < CONFIRMED_DIST_1 and cat_match:
        return "Confirmed", "Strong name match, within 100m, category consistent"
    if name_sim >= 0.90 and dist is not None and dist < CONFIRMED_DIST_2:
        return "Confirmed", "Very strong name match, within 200m"
    if (name_sim >= PROBABLE_NAME_SIM and dist is not None and dist < PROBABLE_DIST
            and (cat_match or addr_sim > 0.5)):
        return "Probable", "Good name match, within 500m, category/address consistent"
    if name_sim >= CONFIRMED_NAME_SIM and dist is not None and dist < PROBABLE_DIST:
        return "Probable", "Strong name match, within 500m"
    if name_sim >= MANUAL_NAME_SIM and dist is not None and dist < MANUAL_DIST:
        return "Needs manual verification", "Moderate name match, within 1km, needs review"
    if nearby_count > 1 and name_sim >= 0.60:
        return "Potential duplicate", "Multiple nearby OSM matches with similar names"
    return "Could not verify", "No sufficiently close OSM match found"


def parse_overture_location(raw: str) -> Tuple[Optional[float], Optional[float]]:
    if not raw:
        return None, None
    try:
        data = json.loads(raw)
        bbox = data.get("bbox", {})
        xmin, ymin, xmax, ymax = bbox.get("xmin"), bbox.get("ymin"), bbox.get("xmax"), bbox.get("ymax")
        if all(v is not None for v in [xmin, ymin, xmax, ymax]):
            return (float(ymin)+float(ymax))/2, (float(xmin)+float(xmax))/2
    except (json.JSONDecodeError, ValueError, TypeError):
        pass
    return None, None


def load_previous_classifications() -> Dict[int, str]:
    prev: Dict[int, str] = {}
    try:
        with open(PREVIOUS_RESULTS_CSV) as f:
            for r in csv.DictReader(f):
                prev[int(r["id"])] = r["classification"]
    except FileNotFoundError:
        pass
    return prev


def main() -> int:
    import os
    os.makedirs(OUT_DIR, exist_ok=True)

    print("=" * 70)
    print("PHASE 2.5.2 — Targeted OSM Reverification")
    print("=" * 70)
    print()

    # Step 1: Load target Overture records
    print("Step 1: Loading target Overture records (read-only)...")
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    all_records: Dict[str, List[Dict[str, Any]]] = {loc: [] for loc in TARGET_LOCALITIES}
    for loc in TARGET_LOCALITIES:
        cur = conn.execute(
            "SELECT * FROM businesses WHERE source_name = 'Overture Maps' AND locality = ? ORDER BY id",
            (loc,),
        )
        all_records[loc] = [dict(r) for r in cur.fetchall()]
    conn.close()

    total_target = sum(len(v) for v in all_records.values())
    print(f"  Target records: {total_target}")
    for loc in TARGET_LOCALITIES:
        print(f"    {loc}: {len(all_records[loc])}")

    # Step 2: Fetch OSM data
    print("\nStep 2: Fetching OpenStreetMap data for corrected retrieval areas...")
    session = requests.Session()
    session.headers.update({"User-Agent": "LocalBusinessOpportunityFinder/1.0 (reverification)"})

    osm_by_locality: Dict[str, List[OSMBusiness]] = {}
    coverage_rows: List[Dict[str, Any]] = []
    for loc in TARGET_LOCALITIES:
        bbox = RETRIEVAL_BOXES[loc]
        print(f"  Querying OSM for {loc} box {bbox}...")
        businesses = fetch_osm_businesses(loc, bbox, session)
        osm_by_locality[loc] = businesses

        # Count records with valid coordinates inside box
        recs = all_records[loc]
        valid_coords = 0
        inside_box = 0
        for r in recs:
            lat, lon = parse_overture_location(r.get("raw_data", "") or "")
            if lat is not None and lon is not None:
                valid_coords += 1
                lat_min, lon_min, lat_max, lon_max = bbox
                if lat_min <= lat <= lat_max and lon_min <= lon <= lon_max:
                    inside_box += 1
        coverage_rows.append({
            "locality": loc,
            "overture_records": len(recs),
            "valid_coordinates": valid_coords,
            "records_inside_retrieval_box": inside_box,
            "osm_elements_retrieved": len(businesses),
            "named_business_elements": len(businesses),
            "retrieval_box_lat_min": bbox[0],
            "retrieval_box_lon_min": bbox[1],
            "retrieval_box_lat_max": bbox[2],
            "retrieval_box_lon_max": bbox[3],
        })
        print(f"    OSM businesses retrieved: {len(businesses)}")
        print(f"    Overture records with valid coords: {valid_coords}, inside box: {inside_box}")
        time.sleep(1)

    # Write coverage report
    with open(COVERAGE_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=[
            "locality", "overture_records", "valid_coordinates",
            "records_inside_retrieval_box", "osm_elements_retrieved",
            "named_business_elements",
            "retrieval_box_lat_min", "retrieval_box_lon_min",
            "retrieval_box_lat_max", "retrieval_box_lon_max",
        ])
        writer.writeheader()
        writer.writerows(coverage_rows)
    print(f"\n  Coverage report written to {COVERAGE_CSV}")

    # Step 3: Verify coverage
    print("\nStep 3: Validating retrieval coverage...")
    all_covered = True
    for row in coverage_rows:
        if row["records_inside_retrieval_box"] < row["valid_coordinates"]:
            all_covered = False
            print(f"  WARNING: {row['locality']} - {row['valid_coordinates'] - row['records_inside_retrieval_box']} records outside retrieval box")
    if all_covered:
        print("  All valid-coordinate records are inside retrieval boxes.")

    # Step 4: Reverify
    print("\nStep 4: Reverifying records...")
    previous = load_previous_classifications()
    results: List[VerificationResult] = []

    for loc in TARGET_LOCALITIES:
        recs = all_records[loc]
        osm_list = osm_by_locality[loc]
        print(f"  Processing {loc} ({len(recs)} records, {len(osm_list)} OSM candidates)...")
        for rec in recs:
            lat, lon = parse_overture_location(rec.get("raw_data", "") or "")
            overture = {
                "name": rec.get("name", ""),
                "category": rec.get("category", ""),
                "locality": rec.get("locality", ""),
                "address": rec.get("address"),
                "phone": rec.get("phone"),
                "website": rec.get("website"),
                "lat": lat,
                "lon": lon,
            }

            best, name_sim, dist, cat_match, addr_sim = match_record_to_osm(overture, osm_list)

            # Nearby count for duplicate detection
            nearby = 0
            if lat is not None and lon is not None:
                for osm in osm_list:
                    d = haversine_meters(lat, lon, osm.lat, osm.lon)
                    if d < 200:
                        nearby += 1

            classification, reason = classify(name_sim, dist, cat_match, addr_sim, nearby)

            results.append(VerificationResult(
                id=rec["id"],
                name=rec.get("name", ""),
                category=rec.get("category", ""),
                locality=rec.get("locality", ""),
                address=rec.get("address"),
                phone=rec.get("phone"),
                website=rec.get("website"),
                overture_confidence=rec.get("overture_confidence"),
                overture_basic_category=rec.get("overture_basic_category"),
                overture_lat=lat,
                overture_lon=lon,
                osm_match_name=best.name if best else None,
                osm_match_type=best.osm_type if best else None,
                osm_match_id=best.osm_id if best else None,
                osm_lat=best.lat if best else None,
                osm_lon=best.lon if best else None,
                distance_meters=dist,
                name_similarity=name_sim,
                category_match=cat_match,
                address_similarity=addr_sim,
                classification=classification,
                classification_reason=reason,
                previous_classification=previous.get(rec["id"]),
            ))

    # Write results CSV
    print(f"\n  Writing {len(results)} results to {RESULTS_CSV}...")
    with open(RESULTS_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "id", "name", "category", "locality", "address", "phone", "website",
            "overture_confidence", "overture_basic_category",
            "overture_lat", "overture_lon",
            "osm_match_name", "osm_match_type", "osm_match_id",
            "osm_lat", "osm_lon", "distance_meters",
            "name_similarity", "category_match", "address_similarity",
            "classification", "classification_reason",
            "previous_classification",
        ])
        for r in results:
            writer.writerow([
                r.id, r.name, r.category, r.locality, r.address or "",
                r.phone or "", r.website or "",
                r.overture_confidence or "", r.overture_basic_category or "",
                f"{r.overture_lat:.6f}" if r.overture_lat is not None else "",
                f"{r.overture_lon:.6f}" if r.overture_lon is not None else "",
                r.osm_match_name or "", r.osm_match_type or "",
                r.osm_match_id if r.osm_match_id is not None else "",
                f"{r.osm_lat:.6f}" if r.osm_lat is not None else "",
                f"{r.osm_lon:.6f}" if r.osm_lon is not None else "",
                f"{r.distance_meters:.0f}" if r.distance_meters is not None else "",
                f"{r.name_similarity:.2f}",
                "yes" if r.category_match else "no",
                f"{r.address_similarity:.2f}",
                r.classification, r.classification_reason,
                r.previous_classification or "",
            ])

    # Step 5: Before/after comparison
    print("\nStep 5: Producing before/after comparison...")
    from collections import Counter

    prev_counts: Dict[str, int] = Counter()
    new_counts: Dict[str, int] = Counter()
    changed = 0
    changed_rows: List[Dict[str, Any]] = []

    for r in results:
        prev = r.previous_classification or "Could not verify"
        new = r.classification
        prev_counts[prev] += 1
        new_counts[new] += 1
        if prev != new:
            changed += 1
            changed_rows.append({
                "id": r.id,
                "name": r.name,
                "category": r.category,
                "locality": r.locality,
                "previous_classification": prev,
                "new_classification": new,
                "osm_match_name": r.osm_match_name or "",
                "distance_meters": f"{r.distance_meters:.0f}" if r.distance_meters is not None else "",
                "name_similarity": f"{r.name_similarity:.2f}",
                "category_match": "yes" if r.category_match else "no",
                "classification_reason": r.classification_reason,
            })

    with open(COMPARISON_CSV, "w", newline="", encoding="utf-8") as f:
        fields = ["id", "name", "category", "locality", "previous_classification",
                  "new_classification", "osm_match_name", "distance_meters",
                  "name_similarity", "category_match", "classification_reason"]
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(changed_rows)

    # Summary
    print("\n" + "=" * 70)
    print("BEFORE / AFTER COMPARISON")
    print("=" * 70)
    all_classes = ["Confirmed", "Probable", "Needs manual verification",
                   "Potential duplicate", "Could not verify"]
    print(f"{'Classification':<32} {'Before':>8} {'After':>8} {'Change':>8}")
    for cls in all_classes:
        b = prev_counts.get(cls, 0)
        a = new_counts.get(cls, 0)
        print(f"{cls:<32} {b:>8} {a:>8} {a-b:>+8}")
    print(f"\nRecords whose classification changed: {changed}")
    print(f"Changed records written to {COMPARISON_CSV}")

    # New plausible matches
    newly_matched = [r for r in results
                     if r.osm_match_name
                     and r.previous_classification == "Could not verify"
                     and r.classification != "Could not verify"]
    print(f"\nNewly classified (were 'Could not verify'): {len(newly_matched)}")
    for r in newly_matched[:10]:
        print(f"  {r.name} ({r.locality}): OSM='{r.osm_match_name}' "
              f"{r.distance_meters:.0f}m, sim={r.name_similarity:.2f}, {r.classification}")

    still_unverified = [r for r in results if r.classification == "Could not verify"]
    print(f"\nStill 'Could not verify': {len(still_unverified)}")

    print("\n" + "=" * 70)
    print("Phase 2.5.2 complete")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(main())