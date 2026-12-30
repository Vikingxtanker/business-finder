#!/usr/bin/env python3
"""Detailed audit of Phase 2.5 matching issues."""
import csv
import sqlite3
import json
from collections import Counter, defaultdict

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


def haversine_meters(lat1, lon1, lat2, lon2):
    import math
    R = 6_371_000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (math.sin(d_phi / 2) ** 2
         + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2)
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c


def main():
    results = load_results()
    records = load_overture_by_locality()
    record_map = {r["id"]: r for r in records}

    print("=" * 70)
    print("DETAILED AUDIT FINDINGS")
    print("=" * 70)

    # 1. Check distance calculation accuracy for confirmed matches
    print("\n### Distance calculation spot check (Confirmed matches)")
    confirmed = [r for r in results if r["classification"] == "Confirmed"]
    for r in confirmed[:5]:
        rec = record_map[int(r["id"])]
        lat, lon = parse_overture_location(rec.get("raw_data", ""))
        print(f"  {r['name']}: reported_dist={r['osm_distance_meters']}m, "
              f"overture_coords=({lat},{lon}), match={r['osm_match_name']}")

    # 2. Name matching false positives - look at low-sim matches that were considered
    print("\n### False positive matches (low similarity, wrong business type)")
    low_sim = [r for r in results if r["osm_match_name"] and 
               float(r["name_similarity"]) < 0.6 and 
               r["classification"] == "Could not verify"]
    print(f"  Low-sim matches considered but rejected: {len(low_sim)}")
    for r in low_sim[:8]:
        print(f"  Overture: '{r['name']}' -> OSM: '{r['osm_match_name']}' "
              f"at {r['osm_distance_meters']}m, sim={r['name_similarity']}")

    # 3. Check if there are OSM matches with good name similarity but wrong category
    print("\n### Good name match but category mismatch")
    good_name_bad_cat = [r for r in results if r["osm_match_name"] and 
                         float(r["name_similarity"]) >= 0.8 and 
                         r["category_match"] == "no" and
                         r["classification"] in ("Could not verify", "Needs manual verification")]
    print(f"  Count: {len(good_name_bad_cat)}")
    for r in good_name_bad_cat[:8]:
        print(f"  '{r['name']}' ({r['category']}) -> '{r['osm_match_name']}' "
              f"at {r['osm_distance_meters']}m, sim={r['name_similarity']}")

    # 4. Check distances - how many matches are beyond 1km
    print("\n### Distance distribution of OSM matches")
    with_dist = [r for r in results if r["osm_match_name"] and r["osm_distance_meters"]]
    if with_dist:
        dists = [float(r["osm_distance_meters"]) for r in with_dist]
        print(f"  Min: {min(dists):.0f}m, Max: {max(dists):.0f}m")
        within_100 = sum(1 for d in dists if d <= 100)
        within_200 = sum(1 for d in dists if d <= 200)
        within_500 = sum(1 for d in dists if d <= 500)
        within_1km = sum(1 for d in dists if d <= 1000)
        over_1km = sum(1 for d in dists if d > 1000)
        print(f"  Within 100m: {within_100}, Within 200m: {within_200}, "
              f"Within 500m: {within_500}, Within 1km: {within_1km}, Over 1km: {over_1km}")

    # 5. Check Pimple Gurav and Dapodi - are Overture coordinates within OSM boxes?
    print("\n### Coordinate box mismatch detail")
    LOCALITY_BBOXES = {
        "Aundh": (18.5625, 73.8040, 18.5740, 73.8170),
        "Pimple Gurav": (18.5835, 73.8065, 18.5950, 73.8190),
        "Pimple Saudagar": (18.5920, 73.7915, 18.6040, 73.8045),
        "Sangvi": (18.5875, 73.8220, 18.5995, 73.8345),
        "Dapodi": (18.5730, 73.8200, 18.5845, 73.8325),
    }
    CORRECTED_COORDS = {
        "Pimple Gurav": (18.5893, 73.8128),
        "Dapodi": (18.5788, 73.8263),
        "Pimple Saudagar": (18.5980, 73.7980),
    }
    for loc in ["Pimple Gurav", "Dapodi", "Pimple Saudagar"]:
        lat_min, lon_min, lat_max, lon_max = LOCALITY_BBOXES[loc]
        cc_lat, cc_lon = CORRECTED_COORDS[loc]
        inside_box = lat_min <= cc_lat <= lat_max and lon_min <= cc_lon <= lon_max
        print(f"  {loc}: corrected center ({cc_lat},{cc_lon}) inside OSM box: {inside_box}")
        print(f"    OSM box: lat[{lat_min},{lat_max}], lon[{lon_min},{lon_max}]")

    # 6. Check basic_category distribution for all records
    print("\n### Top Overture basic_category values (all records)")
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.execute(
        "SELECT overture_basic_category, COUNT(*) as c FROM businesses WHERE source_name = 'Overture Maps' GROUP BY overture_basic_category ORDER BY c DESC LIMIT 30"
    )
    for r in cur.fetchall():
        print(f"  {r['overture_basic_category']}: {r['c']}")
    conn.close()

    # 7. Check for duplicate names within same locality
    print("\n### Potential duplicate names within same locality (Overture)")
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.execute(
        "SELECT locality, name, COUNT(*) as c FROM businesses WHERE source_name = 'Overture Maps' GROUP BY locality, name HAVING c > 1 ORDER BY c DESC LIMIT 15"
    )
    dups = cur.fetchall()
    print(f"  Duplicate name groups: {len(dups)}")
    for r in dups:
        print(f"  {r['locality']}: '{r['name']}' x{r['c']}")
    conn.close()


if __name__ == "__main__":
    main()