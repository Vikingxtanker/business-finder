#!/usr/bin/env python3
"""Find the 5 first-client prospects in the Overture database (read-only)."""
import sqlite3

DB_PATH = "data/businesses.db"

PROSPECTS = [
    "AM's Fitness",
    "Zunzunwala Dental Clinic",
    "Chirag House of Furniture",
    "Anil Digital Photo Studio",
    "Sreelaxmi Machine Tools & Gear",
]

conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
conn.row_factory = sqlite3.Row

for name in PROSPECTS:
    cur = conn.execute(
        "SELECT * FROM businesses WHERE source_name = 'Overture Maps' AND name = ?",
        (name,),
    )
    rows = cur.fetchall()
    print(f"\n{'='*70}")
    print(f"PROSPECT: {name}")
    print(f"{'='*70}")
    if not rows:
        print("  NOT FOUND in database (exact name match)")
        # Try partial match
        cur2 = conn.execute(
            "SELECT * FROM businesses WHERE source_name = 'Overture Maps' AND name LIKE ? LIMIT 5",
            (f"%{name.split()[0]}%",),
        )
        partial = cur2.fetchall()
        if partial:
            print("  Partial matches (first word):")
            for r in partial:
                print(f"    - {r['name']} | {r['locality']} | {r['category']} | {r['address']}")
        continue
    for r in rows:
        print(f"  ID: {r['id']}")
        print(f"  Name: {r['name']}")
        print(f"  Category: {r['category']}")
        print(f"  Locality: {r['locality']}")
        print(f"  Address: {r['address']}")
        print(f"  Phone: {r['phone']}")
        print(f"  Website: {r['website']}")
        print(f"  Overture confidence: {r['overture_confidence']}")
        print(f"  Overture basic_category: {r['overture_basic_category']}")
        print(f"  Source record ID: {r['source_record_id']}")
        print(f"  Raw data keys: {list(__import__('json').loads(r['raw_data']).keys()) if r['raw_data'] else 'none'}")

conn.close()