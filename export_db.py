#!/usr/bin/env python3
"""Export the SQLite business database to CSV files. Read-only; no DB modification."""
import csv
import json
import os
import sqlite3
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE, "data", "businesses.db")
EXPORT_DIR = os.path.join(BASE, "data", "exports")

ALL_CSV = os.path.join(EXPORT_DIR, "all_local_businesses.csv")
CONTACTABLE_CSV = os.path.join(EXPORT_DIR, "contactable_businesses.csv")
SUMMARY_CSV = os.path.join(EXPORT_DIR, "business_database_summary.csv")

# Every useful field from the businesses table, in a stable, sensible order.
ALL_COLUMNS = [
    "id",
    "name",
    "category",
    "locality",
    "address",
    "city",
    "state",
    "country",
    "full_address",
    "phone",
    "emails",
    "email",
    "website",
    "social_media",
    "social_media_urls",
    "description",
    "source_url",
    "source_name",
    "discovered_at",
    "source_record_id",
    "overture_gers_id",
    "overture_release",
    "overture_basic_category",
    "overture_taxonomy",
    "overture_confidence",
    "operating_status",
    "has_phone",
    "has_website",
    "has_email",
    "has_social",
    "address_complete",
    "confidence_score",
    "confidence_band",
    "locality_assignment",
    "locality_method",
    "exact_dup_key",
    "duplicate_candidate",
    "duplicate_resolution",
    "import_batch_id",
    "dedup_key",
]


def norm_json_list(val):
    """Return a JSON-array string or None for a raw stored value."""
    if val is None:
        return None
    s = str(val).strip()
    if s == "":
        return None
    return s


def parse_json_list(val):
    """Parse a stored JSON-array string into a Python list, or None."""
    if val is None:
        return None
    s = str(val).strip()
    if s == "":
        return None
    try:
        parsed = json.loads(s)
    except (json.JSONDecodeError, ValueError):
        # Not JSON (e.g. a bare URL string); treat as a single value.
        return [s]
    if isinstance(parsed, list):
        return [str(x) for x in parsed if str(x).strip() != ""]
    return [str(parsed)]


def build_full_address(row):
    """Reconstruct a full address from components, preserving original values."""
    parts = []
    for c in ("address", "city", "state", "country"):
        v = row[c]
        if v is not None and str(v).strip() != "":
            parts.append(str(v).strip())
    return ", ".join(parts)


def main():
    if not os.path.exists(DB_PATH):
        print(f"Database not found: {DB_PATH}", file=sys.stderr)
        return 1

    os.makedirs(EXPORT_DIR, exist_ok=True)

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    # --- Verify total count via SQL ---
    cur.execute("SELECT COUNT(*) FROM businesses")
    total_db = cur.fetchone()[0]
    cur.execute("SELECT COUNT(DISTINCT dedup_key) FROM businesses")
    distinct_keys = cur.fetchone()[0]
    print(f"Database rows: {total_db} | distinct dedup_key: {distinct_keys}")

    # --- Export 1: All businesses ---
    cur.execute(
        "SELECT id, name, category, locality, address, city, state, country, "
        "phone, website, social_media, description, source_url, source_name, "
        "discovered_at, raw_data, dedup_key, emails, source_record_id, "
        "overture_gers_id, overture_release, overture_basic_category, "
        "overture_taxonomy, overture_confidence, operating_status, has_phone, "
        "has_website, has_email, has_social, address_complete, confidence_band, "
        "locality_assignment, locality_method, exact_dup_key, duplicate_candidate, "
        "duplicate_resolution, import_batch_id "
        "FROM businesses ORDER BY id"
    )
    rows = cur.fetchall()
    assert len(rows) == total_db, f"Fetched {len(rows)} rows, expected {total_db}"

    with open(ALL_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(ALL_COLUMNS)
        for r in rows:
            social_raw = r["social_media"]
            social_list = parse_json_list(social_raw)
            emails_raw = r["emails"]
            emails_list = parse_json_list(emails_raw)
            writer.writerow(
                [
                    r["id"],
                    r["name"],
                    r["category"],
                    r["locality"],
                    r["address"],
                    r["city"],
                    r["state"],
                    r["country"],
                    build_full_address(r),
                    r["phone"],
                    norm_json_list(emails_raw),
                    (emails_list[0] if emails_list else None),
                    r["website"],
                    norm_json_list(social_raw),
                    "; ".join(social_list) if social_list else None,
                    r["description"],
                    r["source_url"],
                    r["source_name"],
                    r["discovered_at"],
                    r["source_record_id"],
                    r["overture_gers_id"],
                    r["overture_release"],
                    r["overture_basic_category"],
                    norm_json_list(r["overture_taxonomy"]),
                    r["overture_confidence"],
                    r["operating_status"],
                    r["has_phone"],
                    r["has_website"],
                    r["has_email"],
                    r["has_social"],
                    r["address_complete"],
                    r["overture_confidence"],
                    r["confidence_band"],
                    r["locality_assignment"],
                    r["locality_method"],
                    r["exact_dup_key"],
                    r["duplicate_candidate"],
                    r["duplicate_resolution"],
                    r["import_batch_id"],
                    r["dedup_key"],
                ]
            )
    all_count = len(rows)
    print(f"Wrote {ALL_CSV} ({all_count} rows, {len(ALL_COLUMNS)} columns)")

    # --- Export 2: Contactable businesses ---
    cur.execute(
        "SELECT id, name, category, locality, address, city, state, country, "
        "phone, website, social_media, description, source_url, source_name, "
        "discovered_at, raw_data, dedup_key, emails, source_record_id, "
        "overture_gers_id, overture_release, overture_basic_category, "
        "overture_taxonomy, overture_confidence, operating_status, has_phone, "
        "has_website, has_email, has_social, address_complete, confidence_band, "
        "locality_assignment, locality_method, exact_dup_key, duplicate_candidate, "
        "duplicate_resolution, import_batch_id "
        "FROM businesses "
        "WHERE (phone IS NOT NULL AND phone!='') "
        "   OR (website IS NOT NULL AND website!='') "
        "   OR (emails IS NOT NULL AND emails!='') "
        "   OR (social_media IS NOT NULL AND social_media!='') "
        "ORDER BY locality, category, name"
    )
    crows = cur.fetchall()
    with open(CONTACTABLE_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(ALL_COLUMNS)
        for r in crows:
            social_raw = r["social_media"]
            social_list = parse_json_list(social_raw)
            emails_raw = r["emails"]
            emails_list = parse_json_list(emails_raw)
            writer.writerow(
                [
                    r["id"],
                    r["name"],
                    r["category"],
                    r["locality"],
                    r["address"],
                    r["city"],
                    r["state"],
                    r["country"],
                    build_full_address(r),
                    r["phone"],
                    norm_json_list(emails_raw),
                    (emails_list[0] if emails_list else None),
                    r["website"],
                    norm_json_list(social_raw),
                    "; ".join(social_list) if social_list else None,
                    r["description"],
                    r["source_url"],
                    r["source_name"],
                    r["discovered_at"],
                    r["source_record_id"],
                    r["overture_gers_id"],
                    r["overture_release"],
                    r["overture_basic_category"],
                    norm_json_list(r["overture_taxonomy"]),
                    r["overture_confidence"],
                    r["operating_status"],
                    r["has_phone"],
                    r["has_website"],
                    r["has_email"],
                    r["has_social"],
                    r["address_complete"],
                    r["overture_confidence"],
                    r["confidence_band"],
                    r["locality_assignment"],
                    r["locality_method"],
                    r["exact_dup_key"],
                    r["duplicate_candidate"],
                    r["duplicate_resolution"],
                    r["import_batch_id"],
                    r["dedup_key"],
                ]
            )
    contactable_count = len(crows)
    print(f"Wrote {CONTACTABLE_CSV} ({contactable_count} rows)")

    # --- Export 3: Summary ---
    # Counts by locality
    cur.execute("SELECT locality, COUNT(*) FROM businesses GROUP BY locality ORDER BY locality")
    by_locality = cur.fetchall()
    # Counts by category
    cur.execute("SELECT category, COUNT(*) FROM businesses GROUP BY category ORDER BY category")
    by_category = cur.fetchall()
    # Contact availability
    cur.execute(
        "SELECT "
        "SUM(CASE WHEN phone IS NOT NULL AND phone!='' THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN emails IS NOT NULL AND emails!='' THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN website IS NOT NULL AND website!='' THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN social_media IS NOT NULL AND social_media!='' THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN (phone IS NOT NULL AND phone!='') OR (website IS NOT NULL AND website!='') "
        "             OR (emails IS NOT NULL AND emails!='') OR (social_media IS NOT NULL AND social_media!='') "
        "THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN (phone IS NULL OR phone='') AND (website IS NULL OR website='') "
        "             AND (emails IS NULL OR emails='') AND (social_media IS NULL OR social_media='') "
        "THEN 1 ELSE 0 END) "
        "FROM businesses"
    )
    contact_stats = cur.fetchone()
    # Website availability
    cur.execute(
        "SELECT SUM(CASE WHEN website IS NOT NULL AND website!='' THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN website IS NULL OR website='' THEN 1 ELSE 0 END) FROM businesses"
    )
    web_stats = cur.fetchone()
    # Confidence band
    cur.execute("SELECT confidence_band, COUNT(*) FROM businesses GROUP BY confidence_band ORDER BY confidence_band")
    by_band = cur.fetchall()
    # Address completeness
    cur.execute("SELECT address_complete, COUNT(*) FROM businesses GROUP BY address_complete ORDER BY address_complete")
    by_addr_complete = cur.fetchall()
    # Operating status
    cur.execute("SELECT operating_status, COUNT(*) FROM businesses GROUP BY operating_status ORDER BY operating_status")
    by_status = cur.fetchall()
    # Duplicate candidates
    cur.execute("SELECT duplicate_candidate, COUNT(*) FROM businesses GROUP BY duplicate_candidate ORDER BY duplicate_candidate")
    by_dup = cur.fetchall()

    with open(SUMMARY_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)

        writer.writerow(["business_database_summary"])
        writer.writerow(["total_records", total_db])
        writer.writerow(["distinct_dedup_keys", distinct_keys])
        writer.writerow(["contactable_records", contactable_count])
        writer.writerow(["non_contactable_records", total_db - contactable_count])
        writer.writerow([])

        writer.writerow(["counts_by_locality"])
        writer.writerow(["locality", "record_count"])
        for loc, cnt in by_locality:
            writer.writerow([loc, cnt])
        writer.writerow([])

        writer.writerow(["counts_by_category"])
        writer.writerow(["category", "record_count"])
        for cat, cnt in by_category:
            writer.writerow([cat, cnt])
        writer.writerow([])

        writer.writerow(["contact_availability"])
        writer.writerow(["metric", "record_count"])
        labels = [
            "has_phone",
            "has_email",
            "has_website",
            "has_social_media",
            "contactable_any_channel",
            "no_contact_channel",
        ]
        for label, cnt in zip(labels, contact_stats):
            writer.writerow([label, cnt])
        writer.writerow([])

        writer.writerow(["website_availability"])
        writer.writerow(["metric", "record_count"])
        writer.writerow(["has_website", web_stats[0]])
        writer.writerow(["no_website", web_stats[1]])
        writer.writerow([])

        writer.writerow(["counts_by_confidence_band"])
        writer.writerow(["confidence_band", "record_count"])
        for band, cnt in by_band:
            writer.writerow([band, cnt])
        writer.writerow([])

        writer.writerow(["counts_by_address_completeness"])
        writer.writerow(["address_complete", "record_count"])
        for flag, cnt in by_addr_complete:
            writer.writerow([flag, cnt])
        writer.writerow([])

        writer.writerow(["counts_by_operating_status"])
        writer.writerow(["operating_status", "record_count"])
        for status, cnt in by_status:
            writer.writerow([status, cnt])
        writer.writerow([])

        writer.writerow(["counts_by_duplicate_candidate"])
        writer.writerow(["duplicate_candidate", "record_count"])
        for flag, cnt in by_dup:
            writer.writerow([flag, cnt])

    print(f"Wrote {SUMMARY_CSV}")

    # --- Verification: re-count exported files ---
    for path, expected in ((ALL_CSV, total_db), (CONTACTABLE_CSV, contactable_count)):
        with open(path, newline="", encoding="utf-8") as f:
            reader = csv.reader(f)
            header = next(reader, None)
            data_rows = sum(1 for _ in reader)
        status = "OK" if data_rows == expected else "MISMATCH"
        print(f"Verify {path}: header cols={len(header) if header else 0}, data rows={data_rows}, expected={expected} [{status}]")

    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
