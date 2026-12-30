#!/usr/bin/env python3
"""Helper script to audit Phase 2.5 verification results."""
import csv
import sqlite3
import json
from collections import Counter

DB_PATH = "data/businesses.db"
RESULTS_CSV = "phase_reports/phase25/overture_verification_results.csv"


def load_results():
    with open(RESULTS_CSV) as f:
        return list(csv.DictReader(f))


def load_overture_by_locality():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.execute(
        "SELECT * FROM businesses WHERE source_name = 'Overture Maps' ORDER BY id"
    )
    records = [dict(r) for r in cur.fetchall()]
    conn.close()
    return records


def parse_overture_location(raw_data_str):
    if not raw_data_str:
        return None, None
    try:
        data = json.loads(raw_data_str)
        bbox = data.get("bbox", {})
        xmin = bbox.get("xmin")
        ymin = bbox.get("ymin")
        xmax = bbox.get("xmax")
        ymax = bbox.get("ymax")
        if all(v is not None for v in [xmin, ymin, xmax, ymax]):
            lon = (float(xmin) + float(xmax)) / 2
            lat = (float(ymin) + float(ymax)) / 2
            return lat, lon
    except (json.JSONDecodeError, ValueError, TypeError):
        pass
    return None, None


def main():
    results = load_results()
    records = load_overture_by_locality()
    record_map = {r["id"]: r for r in records}

    print("=" * 70)
    print("PHASE 2.5 AUDIT - Preliminary Findings")
    print("=" * 70)

    # 1. Locality coverage
    print("\n### OSM retrieval coverage by locality")
    loc_osm_counts = {
        "Aundh": 80,
        "Pimple Gurav": 19,
        "Pimple Saudagar": 101,
        "Sangvi": 17,
        "Dapodi": 24,
    }
    for loc in sorted(loc_osm_counts.keys()):
        local = [r for r in results if r["locality"] == loc]
        cls_counts = Counter(r["classification"] for r in local)
        print(f"  {loc}: {len(local)} Overture records, {loc_osm_counts[loc]} OSM businesses retrieved")
        for cls in sorted(cls_counts):
            print(f"    {cls}: {cls_counts[cls]}")

    # 2. Check Overture coordinates vs OSM search boxes
    print("\n### Overture coordinate validation")
    LOCALITY_BBOXES = {
        "Aundh": (18.5625, 73.8040, 18.5740, 73.8170),
        "Pimple Gurav": (18.5835, 73.8065, 18.5950, 73.8190),
        "Pimple Saudagar": (18.5920, 73.7915, 18.6040, 73.8045),
        "Sangvi": (18.5875, 73.8220, 18.5995, 73.8345),
        "Dapodi": (18.5730, 73.8200, 18.5845, 73.8325),
    }
    for loc, (lat_min, lon_min, lat_max, lon_max) in LOCALITY_BBOXES.items():
        local_records = [r for r in records if r["locality"] == loc]
        outside = 0
        no_coords = 0
        inside = 0
        for r in local_records:
            lat, lon = parse_overture_location(r.get("raw_data", ""))
            if lat is None or lon is None:
                no_coords += 1
            elif lat_min <= lat <= lat_max and lon_min <= lon <= lon_max:
                inside += 1
            else:
                outside += 1
        print(f"  {loc}: {inside} inside box, {outside} outside box, {no_coords} no coords (of {len(local_records)})")

    # 3. Name matching issues - look at records with OSM matches but low classification
    print("\n### Records with OSM matches but classified as 'Could not verify'")
    # This shouldn't happen if there's a match - let's check
    could_not_with_osm = [r for r in results if r["classification"] == "Could not verify" and r["osm_match_name"]]
    print(f"  Count: {len(could_not_with_osm)}")
    for r in could_not_with_osm[:10]:
        print(f"  {r['name']} ({r['locality']}): match={r['osm_match_name']} at {r['osm_distance_meters']}m, sim={r['name_similarity']}, cat={r['category_match']}, addr={r['address_similarity']}")

    # 4. Unmapped category analysis
    print("\n### Unmapped category analysis")
    unmapped = [r for r in results if r["category"] == "Unmapped"]
    print(f"  Total Unmapped: {len(unmapped)}")
    unmapped_confirmed = [r for r in unmapped if r["classification"] == "Confirmed"]
    unmapped_probable = [r for r in unmapped if r["classification"] == "Probable"]
    print(f"  Unmapped Confirmed: {len(unmapped_confirmed)}")
    print(f"  Unmapped Probable: {len(unmapped_probable)}")
    print(f"  Unmapped Could not verify: {sum(1 for r in unmapped if r['classification'] == 'Could not verify')}")

    # Look at Overture basic_category for unmapped records
    print("\n### Overture basic_category values for Unmapped records")
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.execute(
        "SELECT overture_basic_category, COUNT(*) as c FROM businesses WHERE source_name = 'Overture Maps' AND category = 'Unmapped' GROUP BY overture_basic_category ORDER BY c DESC LIMIT 20"
    )
    for r in cur.fetchall():
        print(f"  {r['overture_basic_category']}: {r['c']}")
    conn.close()

    # 5. Check Pimple Gurav and Dapodi specifically
    print("\n### Pimple Gurav - Overture records without any OSM match")
    pg_records = [r for r in results if r["locality"] == "Pimple Gurav"]
    pg_no_match = [r for r in pg_records if not r["osm_match_name"]]
    print(f"  Total Pimple Gurav: {len(pg_records)}, No OSM match: {len(pg_no_match)}")
    for r in pg_no_match[:5]:
        print(f"  {r['name']} ({r['category']})")

    print("\n### Dapodi - Overture records without any OSM match")
    dp_records = [r for r in results if r["locality"] == "Dapodi"]
    dp_no_match = [r for r in dp_records if not r["osm_match_name"]]
    print(f"  Total Dapodi: {len(dp_records)}, No OSM match: {len(dp_no_match)}")
    for r in dp_no_match[:5]:
        print(f"  {r['name']} ({r['category']})")


if __name__ == "__main__":
    main()