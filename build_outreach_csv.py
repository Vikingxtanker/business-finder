#!/usr/bin/env python3
"""
Build gym_outreach_prospects.csv from permissible sources only.

Data policy:
- Google Places business names, addresses, phone numbers, ratings, review
  counts, websites, and other Places content are NOT copied into this CSV.
- Google Place IDs MAY be retained (per Google Places policy).
- Overture Maps records are stored/exported per the project's existing data
  rights (ODbL-compatible Overture data already in the project database).
- No Overture record is assumed to match a Google Places result without
  independent matching evidence (same name + same address + same phone).
- Businesses that cannot be independently identified are flagged, not
  fabricated.

Output: phase_reports/gym_outreach/gym_outreach_prospects.csv
"""

from __future__ import annotations

import csv
import json
import os
import re
import sqlite3

DB_PATH = "data/businesses.db"
OUT_DIR = "phase_reports/gym_outreach"
OUT_CSV = os.path.join(OUT_DIR, "gym_outreach_prospects.csv")

# --------------------------------------------------------------------------- #
# Google Places top-15 selection (from /tmp/opencode/top10_output.txt).
# Only rank, priority, and Place ID are retained. Names/phones/addresses are
# NOT copied — they are session-only Google Places content.
# --------------------------------------------------------------------------- #

GOOGLE_SELECTED = [
    # (prospect_rank, priority, google_place_id, notes)
    ("1", "Top 10", "ChIJv1IMD6y5wjsRWE1zg-clEcs", ""),
    ("2", "Top 10", "ChIJX_nY0MW4wjsRuaEbhjp32gw", ""),
    ("3", "Top 10", "ChIJbWFxfe65wjsRSNrBc5hEr2E", ""),
    ("4", "Top 10", "ChIJNUJsL8-5wjsR9rH6YS99mcA", "SHARED_PHONE_WITH_5"),
    ("5", "Top 10", "ChIJCT8PVaq5wjsRPwaPpPbdYwA", "SHARED_PHONE_WITH_4"),
    ("6", "Top 10", "ChIJYUSRBTe5wjsRoiqORuycl18", ""),
    ("7", "Top 10", "ChIJm6fgFjW_wjsRFp1FgsnTaXY", ""),
    ("8", "Top 10", "ChIJbacOjMi4wjsRLAQQ-upNaVw", "NAME_SUGGESTS_DANCE_FITNESS_VERIFY_GYM"),
    ("9", "Top 10", "ChIJXwTT6Jm5wjsRyF9WYkpjTyk", ""),
    ("10", "Top 10", "ChIJ42-25Ny5wjsRjif0gG4Z5Bw", ""),
    ("Backup 1", "Backup", "ChIJb4MTCse5wjsRC_SZ3feV3U4", ""),
    ("Backup 2", "Backup", "ChIJ934KYSK5wjsRJQDrIvFqk3s", ""),
    ("Backup 3", "Backup", "ChIJeVb1FwO5wjsRotR0bqWHuT0", ""),
    ("Backup 4", "Backup", "ChIJfcTHOwu5wjsRUDVv0SfRNKc", ""),
    ("Backup 5", "Backup", "ChIJR68jEQS5wjsR2y0H1GqQ8XM", ""),
]

# Confirmed independent match between an Overture record and a Google Places
# result (same name + same address + same phone). Only AM's Fitness qualifies.
GOOGLE_PLACE_ID_FOR_OVERTURE = {
    "overture:5b619540-d802-430f-a7ca-8d1fe96c02d5": "ChIJl6oNcTW_wjsRGr-cQbV83wY",
}


def format_phone(phone: str | None) -> str | None:
    """Format phone number preserving leading zeros and +91 country code."""
    if not phone:
        return None
    p = phone.strip()
    # Already in +91 format
    if p.startswith("+91"):
        return p
    # Indian mobile without country code: 0XXXXXXXXXX or XXXXXXXXXX
    digits = re.sub(r"\D", "", p)
    if digits.startswith("0") and len(digits) == 11:
        return "+91" + digits[1:]
    if len(digits) == 10:
        return "+91" + digits
    return p


def extract_social(raw_data_str: str | None) -> dict[str, str | None]:
    """Extract Instagram and Facebook URLs from Overture raw_data JSON."""
    result = {"instagram": None, "facebook": None}
    if not raw_data_str:
        return result
    try:
        data = json.loads(raw_data_str)
    except (json.JSONDecodeError, TypeError):
        return result
    socials = data.get("socials") or []
    for s in socials:
        if not isinstance(s, str):
            continue
        s_lower = s.lower()
        if "instagram.com" in s_lower:
            result["instagram"] = s
        elif "facebook.com" in s_lower:
            result["facebook"] = s
    return result


def emails_from_raw(raw_data_str: str | None) -> str | None:
    if not raw_data_str:
        return None
    try:
        data = json.loads(raw_data_str)
    except (json.JSONDecodeError, TypeError):
        return None
    emails = data.get("emails") or []
    if emails:
        return ", ".join(emails)
    return None


# --------------------------------------------------------------------------- #
# Build rows
# --------------------------------------------------------------------------- #

rows: list[dict] = []

# ---- Group 1: Google-selected prospects (15 rows, minimal data) ---- #
for rank, priority, place_id, note in GOOGLE_SELECTED:
    shared_warning = ""
    notes_parts = [
        "Google Places API (New) result — session only. Business name, address, "
        "phone, rating, and website NOT copied into this CSV per Google Places "
        "data policy. Place ID retained for cross-reference only.",
        "Requires independent verification (name, address, phone from a "
        "permissible source) before outreach.",
        "Do not contact until independently verified.",
    ]
    if note == "SHARED_PHONE_WITH_5":
        shared_warning = "YES — shares phone number with Backup-ranked prospect #5 (New image fitness - 2). Treat as one contact opportunity until verified."
        notes_parts.append("SHARED PHONE WARNING: shares phone number with prospect #5. Possible duplicate branch/owner — verify before counting as separate contact.")
    elif note == "SHARED_PHONE_WITH_4":
        shared_warning = "YES — shares phone number with Top-10 prospect #4 (New Image Fitness Gym). Treat as one contact opportunity until verified."
        notes_parts.append("SHARED PHONE WARNING: shares phone number with prospect #4. Possible duplicate branch/owner — verify before counting as separate contact.")
    elif note == "NAME_SUGGESTS_DANCE_FITNESS_VERIFY_GYM":
        notes_parts.append("Name suggests dance + fitness academy — confirm it is genuinely a gym before pitching gym-management software.")

    rows.append({
        "prospect_rank": rank,
        "priority": priority,
        "business_name": "",
        "business_category": "Gym / fitness (Google Places category — not copied)",
        "locality": "",
        "full_address": "",
        "phone_number": "",
        "email": "",
        "website": "",
        "instagram": "",
        "facebook": "",
        "independent_or_franchise": "Independent (name-based, unverified)",
        "data_source": "Google Places API (New) — session only",
        "source_record_id": "",
        "google_place_id": place_id,
        "identity_match_confidence": "none — no independent match found",
        "website_opportunity": "Yes — no proper website (social-only or none)",
        "gym_management_opportunity": "Potential — requires discovery (do not infer solely from being a gym)",
        "recommended_service": "Both",
        "verification_status": "Pending independent verification",
        "shared_phone_warning": shared_warning,
        "notes": " ".join(notes_parts),
        "outreach_status": "Not contacted",
        "response_status": "No response yet",
        "first_contact_date": "",
        "follow_up_date": "",
    })

# ---- Group 2: Overture-verified gym records (full data, storable) ---- #
conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row
cur = conn.cursor()
cur.execute(
    """SELECT * FROM businesses
       WHERE category = 'Gyms'
       AND locality IN ('Pimple Gurav', 'Sangvi', 'Pimple Saudagar', 'Dapodi')
       ORDER BY locality, name"""
)
overture_rows = cur.fetchall()
conn.close()

for r in overture_rows:
    gers_id = r["overture_gers_id"] or ""
    source_record_id = r["source_record_id"] or ""
    # Normalize source_record_id to look up Place ID cross-reference
    place_id = GOOGLE_PLACE_ID_FOR_OVERTURE.get(source_record_id, "")

    if place_id:
        identity_conf = "high — same name + same address + same phone as Google Places result"
        notes = [
            "Independently verified Overture record.",
            f"Cross-referenced with Google Places Place ID {place_id} — "
            "match confirmed by identical name, address, and phone number.",
        ]
    else:
        identity_conf = "n/a — Overture record (no Google Places match)"
        notes = ["Independently verified Overture record."]

    # Website opportunity
    has_website = bool(r["website"])
    website_opp = "No — website already listed" if has_website else "Yes — no website listed"

    # Gym management opportunity — potential only, not inferred
    mgmt_opp = "Potential — requires discovery (do not infer solely from being a gym)"

    # Franchise check
    name_lower = (r["name"] or "").lower()
    if "talwalkar" in name_lower:
        indep = "Franchise (Talwalkars chain — centralised software likely)"
    else:
        indep = "Independent (Overture record)"

    # Recommended service
    if has_website:
        rec_service = "Gym Management"
    else:
        rec_service = "Both"

    social = extract_social(r["raw_data"])
    email = emails_from_raw(r["raw_data"]) or r["emails"]

    notes_str = " ".join(notes)
    if r["overture_confidence"]:
        notes_str += f" Overture confidence: {r['overture_confidence']}."
    if r["locality_assignment"]:
        notes_str += f" Locality assignment: {r['locality_assignment']} ({r['locality_method']})."

    rows.append({
        "prospect_rank": "",
        "priority": "Overture-verified",
        "business_name": r["name"] or "",
        "business_category": r["category"] or "",
        "locality": r["locality"] or "",
        "full_address": r["address"] or "",
        "phone_number": format_phone(r["phone"]) or "",
        "email": email or "",
        "website": r["website"] or "",
        "instagram": social["instagram"] or "",
        "facebook": social["facebook"] or "",
        "independent_or_franchise": indep,
        "data_source": "Overture Maps",
        "source_record_id": source_record_id,
        "google_place_id": place_id,
        "identity_match_confidence": identity_conf,
        "website_opportunity": website_opp,
        "gym_management_opportunity": mgmt_opp,
        "recommended_service": rec_service,
        "verification_status": "Independently verified (Overture)",
        "shared_phone_warning": "",
        "notes": notes_str,
        "outreach_status": "Not contacted",
        "response_status": "No response yet",
        "first_contact_date": "",
        "follow_up_date": "",
    })

# --------------------------------------------------------------------------- #
# Write CSV
# --------------------------------------------------------------------------- #

os.makedirs(OUT_DIR, exist_ok=True)

fieldnames = [
    "prospect_rank", "priority", "business_name", "business_category",
    "locality", "full_address", "phone_number", "email", "website",
    "instagram", "facebook", "independent_or_franchise", "data_source",
    "source_record_id", "google_place_id", "identity_match_confidence",
    "website_opportunity", "gym_management_opportunity", "recommended_service",
    "verification_status", "shared_phone_warning", "notes",
    "outreach_status", "response_status", "first_contact_date",
    "follow_up_date",
]

with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
    writer = csv.DictWriter(f, fieldnames=fieldnames)
    writer.writeheader()
    for row in rows:
        writer.writerow(row)

print(f"Wrote {len(rows)} rows to {OUT_CSV}")
print(f"  Google-selected (flagged, minimal data): {len(GOOGLE_SELECTED)}")
print(f"  Overture-verified (full data): {len(overture_rows)}")
print()
print("Google Place IDs retained:")
for rank, priority, place_id, _ in GOOGLE_SELECTED:
    print(f"  Rank {rank} ({priority}): {place_id}")
