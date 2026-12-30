#!/usr/bin/env python3
"""
Phase 2.5.2 Step 1 — Analyze actual Overture coordinate distribution
for Pimple Gurav, Dapodi, and Pimple Saudagar.
Reads data/businesses.db as read-only. No modifications.
"""
import sqlite3
import json
import statistics
from collections import Counter

DB_PATH = "data/businesses.db"
TARGET_LOCALITIES = ["Pimple Gurav", "Dapodi", "Pimple Saudagar"]

# Previous Phase 2.5 OSM search boxes (from verify_overture.py)
PREVIOUS_OSM_BOXES = {
    "Pimple Gurav": (18.5835, 73.8065, 18.5950, 73.8190),
    "Dapodi": (18.5730, 73.8200, 18.5845, 73.8325),
    "Pimple Saudagar": (18.5920, 73.7915, 18.6040, 73.8045),
}

# Phase 2.4.3 corrected coordinates
CORRECTED_COORDS = {
    "Pimple Gurav": (18.5893, 73.8128),
    "Dapodi": (18.5788, 73.8263),
    "Pimple Saudagar": (18.5980, 73.7980),
}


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


def percentile(sorted_vals, p):
    if not sorted_vals:
        return None
    k = (len(sorted_vals) - 1) * (p / 100.0)
    f = int(k)
    c = min(f + 1, len(sorted_vals) - 1)
    if f == c:
        return sorted_vals[f]
    d0 = sorted_vals[f] * (c - k)
    d1 = sorted_vals[c] * (k - f)
    return d0 + d1


def main():
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row

    for locality in TARGET_LOCALITIES:
        print(f"\n{'='*70}")
        print(f"LOCALITY: {locality}")
        print(f"{'='*70}")

        cur = conn.execute(
            "SELECT id, name, raw_data FROM businesses WHERE source_name = 'Overture Maps' AND locality = ? ORDER BY id",
            (locality,),
        )
        rows = cur.fetchall()

        lats = []
        lons = []
        missing_coords = 0
        records = []

        for row in rows:
            lat, lon = parse_overture_location(row["raw_data"] or "")
            if lat is None or lon is None:
                missing_coords += 1
                records.append((row["id"], row["name"], None, None))
            else:
                lats.append(lat)
                lons.append(lon)
                records.append((row["id"], row["name"], lat, lon))

        total = len(rows)
        valid = len(lats)
        print(f"Total records: {total}")
        print(f"Records with valid coordinates: {valid}")
        print(f"Records with missing/invalid coordinates: {missing_coords}")

        if valid > 0:
            lats_sorted = sorted(lats)
            lons_sorted = sorted(lons)

            print(f"\nLatitude:")
            print(f"  Min: {min(lats):.6f}, Max: {max(lats):.6f}")
            print(f"  Centroid (mean): {statistics.mean(lats):.6f}")
            print(f"  Median: {statistics.median(lats):.6f}")
            print(f"  10th pct: {percentile(lats_sorted, 10):.6f}, 90th pct: {percentile(lats_sorted, 90):.6f}")

            print(f"\nLongitude:")
            print(f"  Min: {min(lons):.6f}, Max: {max(lons):.6f}")
            print(f"  Centroid (mean): {statistics.mean(lons):.6f}")
            print(f"  Median: {statistics.median(lons):.6f}")
            print(f"  10th pct: {percentile(lons_sorted, 10):.6f}, 90th pct: {percentile(lons_sorted, 90):.6f}")

            # Check against previous OSM box
            lat_min, lon_min, lat_max, lon_max = PREVIOUS_OSM_BOXES[locality]
            inside_prev = sum(
                1 for lat, lon in zip(lats, lons)
                if lat_min <= lat <= lat_max and lon_min <= lon <= lon_max
            )
            outside_prev = valid - inside_prev
            print(f"\nPrevious OSM box: lat[{lat_min},{lat_max}], lon[{lon_min},{lon_max}]")
            print(f"Records inside previous OSM box: {inside_prev}")
            print(f"Records outside previous OSM box: {outside_prev} ({100.0*outside_prev/valid:.1f}%)")

            # Check against corrected coordinates
            cc_lat, cc_lon = CORRECTED_COORDS[locality]
            print(f"\nPhase 2.4.3 corrected center: ({cc_lat:.4f}, {cc_lon:.4f})")
            # Distance from corrected center to records
            import math
            dists_from_cc = []
            for lat, lon in zip(lats, lons):
                d = math.sqrt((lat-cc_lat)**2 + (lon-cc_lon)**2) * 111000  # rough meters
                dists_from_cc.append(d)
            print(f"  Mean distance from corrected center: {statistics.mean(dists_from_cc):.0f} m")
            print(f"  Max distance from corrected center: {max(dists_from_cc):.0f} m")

            # Simple clustering check - show some extreme records
            print(f"\nRecords furthest from corrected center:")
            indexed = list(zip(dists_from_cc, records))
            indexed.sort(key=lambda x: -x[0])
            for dist, (rid, name, lat, lon) in indexed[:5]:
                print(f"  {name} (id={rid}): {dist:.0f}m from center, coords=({lat:.6f},{lon:.6f})")

    conn.close()


if __name__ == "__main__":
    main()