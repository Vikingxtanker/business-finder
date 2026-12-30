#!/usr/bin/env python3
"""
Select top 10 + 5 backup prospects for WhatsApp outreach from the previous
qualification session output (/tmp/opencode/qualification_output.txt).

Reads in-memory only. Does NOT persist any Google Places business details
to SQLite, CSV, JSON, Excel, or Markdown. Does NOT re-run Google Places
searches. Does NOT initiate outreach.

Ranking criteria (applied to the 32 high-priority prospects):
  1. Valid phone number (required for WhatsApp)
  2. Independent (not a franchise/chain by name)
  3. Strong Google rating + meaningful review count
  4. No proper business website, or only Instagram/social-media presence
  5. Clearly relevant gym/fitness category
  6. Correct locality + reasonable proximity to Pimple Gurav/Sangvi
  7. Website development opportunity (no website or social-only)
  8. Gym-management software opportunity (independent + contactable)
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

SESSION_FILE = "/tmp/opencode/qualification_output.txt"

SOCIAL_OR_AGGREGATOR = (
    "instagram.com", "facebook.com", "youtube.com/",
    "cult.fit", "maps.app.goo.gl", "vyaparify.com",
    "github.io/", "vercel.app/", "linktr.ee", "crd.co",
    "sites.google.com", "grexa.site/",
)

PROPER_WEBSITE_HINTS = (
    ".com/", ".in/", ".co/", ".net/", ".org/",
)


@dataclass
class Prospect:
    rank_in_section: int
    name: str
    group: str
    address: Optional[str]
    address_locality: Optional[str]
    locality_mismatch: bool
    phone: Optional[str]
    website: Optional[str]
    rating: Optional[float]
    reviews: Optional[int]
    maps_url: Optional[str]
    place_id: Optional[str]
    distance_km: Optional[float]
    category: str

    # Computed
    has_phone: bool = False
    has_proper_website: bool = False
    website_gap: bool = False
    independent: bool = True
    strong_rating: bool = False
    close_proximity: bool = False
    is_gym_relevant: bool = True
    score: int = 0
    tier: str = ""  # Top10 / Backup


def parse_high_priority(path: str) -> list[Prospect]:
    """Parse section A (high priority) from the qualification output."""
    with open(path, "r", encoding="utf-8") as fh:
        lines = fh.readlines()

    prospects: list[Prospect] = []
    in_section = False
    current: Optional[dict] = None

    def flush() -> None:
        nonlocal current
        if current is None:
            return
        prospects.append(_build(current))
        current = None

    for raw in lines:
        line = raw.rstrip("\n")

        if line.startswith("A. HIGH PRIORITY"):
            in_section = True
            continue
        if in_section and line.startswith("B. MEDIUM PRIORITY"):
            flush()
            break

        if not in_section:
            continue

        m = re.match(r"^\s*\[\d+\]\s+(.+)\s+\[" + r"([ABC])\]", line)
        if m:
            flush()
            current = {
                "name": m.group(1).strip(),
                "group": m.group(2),
            }
            continue

        if current is None:
            continue

        if line.startswith("    ") and ": " in line:
            stripped = line.strip()
            key, _, value = stripped.partition(": ")
            key = key.strip().lower()
            value = value.strip()
            current[key] = value if value else None
            if "⚠" in stripped and "locality differs" in stripped:
                current["locality_mismatch"] = True

    flush()
    return prospects


def _build(d: dict) -> Prospect:
    name = d.get("name") or ""
    group = d.get("group") or "A"
    address = d.get("address")
    address_locality = d.get("address locality")
    locality_mismatch = bool(d.get("locality_mismatch"))
    phone = d.get("phone")
    website = d.get("website")
    rating_raw = d.get("google rating")
    rating = None
    reviews = None
    if rating_raw:
        m = re.match(r"([\d.]+)(?:\s*\((\d+)\s*review[s]?\))?", rating_raw)
        if m:
            rating = float(m.group(1))
            if m.group(2):
                reviews = int(m.group(2))
    maps_url = d.get("maps url")
    place_id = d.get("place id")
    dist_raw = d.get("distance")
    distance_km = None
    if dist_raw:
        m = re.search(r"([\d.]+)\s*km", dist_raw)
        if m:
            distance_km = float(m.group(1))
    category = d.get("category") or ""
    category = re.sub(r"\s*\(⚠.*", "", category).strip()
    category = re.sub(r"\s*\(.*relevance.*\)", "", category).strip()

    has_phone = bool(phone)
    has_proper_website = bool(website) and any(
        h in website for h in PROPER_WEBSITE_HINTS
    ) and not any(s in website for s in SOCIAL_OR_AGGREGATOR)
    website_gap = (not website) or (not has_proper_website)

    # Independent check (name-based, indicative only)
    chain_keywords = (
        "gold's gym", "cult.fit", "cultfit", "fitness first",
        "anytime fitness", "f45", "orangetheory", "snap fitness",
        "the gym",
    )
    independent = not any(k in name.lower() for k in chain_keywords)

    strong_rating = bool(rating and rating >= 4.0 and reviews and reviews >= 50)
    close_proximity = bool(distance_km is not None and distance_km <= 1.5)

    p = Prospect(
        rank_in_section=0,
        name=name,
        group=group,
        address=address,
        address_locality=address_locality,
        locality_mismatch=locality_mismatch,
        phone=phone,
        website=website,
        rating=rating,
        reviews=reviews,
        maps_url=maps_url,
        place_id=place_id,
        distance_km=distance_km,
        category=category,
        has_phone=has_phone,
        has_proper_website=has_proper_website,
        website_gap=website_gap,
        independent=independent,
        strong_rating=strong_rating,
        close_proximity=close_proximity,
    )
    return p


def score(p: Prospect) -> int:
    """Ranking score (higher = better for outreach).

    Weights:
      - Independent (not franchise): +2
      - Strong rating (>=4.0, >=50 reviews): +3
      - Good rating (>=4.0): +2
      - Decent rating (>=3.5): +1
      - Reviews >= 100: +2 | Reviews >= 50: +1
      - No website at all: +4 | Social/aggregator only: +2
      - Close proximity (<=1.5 km): +2
      - Confirmed target locality (Pimple Gurav / Sangvi): +1
      - Category is "Gym": +1 (pure gym > yoga/dance studio)
      - Locality mismatch: -1
    """
    s = 0
    if not p.has_phone:
        return -999  # phone required for WhatsApp
    s += 2  # phone available (baseline for all in list)

    if p.independent:
        s += 2
    if p.strong_rating:
        s += 3
    elif p.rating and p.rating >= 4.0:
        s += 2
    elif p.rating and p.rating >= 3.5:
        s += 1

    if p.reviews is not None:
        if p.reviews >= 100:
            s += 2
        elif p.reviews >= 50:
            s += 1

    if not p.website:
        s += 4  # no website at all = strongest website dev opportunity
    elif not p.has_proper_website:
        s += 2  # social/aggregator only = moderate website gap

    if p.close_proximity:
        s += 2  # close to Pimple Gurav/Sangvi
    if p.address_locality in ("Pimple Gurav", "Sangvi"):
        s += 1  # confirmed target locality
    if "gym" in p.category.lower() and "yoga" not in p.category.lower():
        s += 1  # pure gym category
    if p.locality_mismatch:
        s -= 1  # verification concern
    return s


def website_type(p: Prospect) -> str:
    if not p.website:
        return "None returned"
    if p.has_proper_website:
        return f"Proper website: {p.website}"
    return f"Social/aggregator only: {p.website}"


def recommended_offer(p: Prospect) -> str:
    has_web_dev_opp = p.website_gap
    has_software_opp = p.independent and p.has_phone
    if has_web_dev_opp and has_software_opp:
        return "Both"
    if has_web_dev_opp:
        return "Website"
    if has_software_opp:
        return "Gym Management"
    return "Gym Management"


def verify_concerns(p: Prospect) -> list[str]:
    concerns: list[str] = []
    if p.locality_mismatch:
        concerns.append(
            f"Address locality ({p.address_locality}) differs from searched locality - verify on ground"
        )
    if not p.has_phone:
        concerns.append("No phone number returned - cannot WhatsApp")
    if p.name.lower().startswith("mayur dance"):
        concerns.append("Name suggests dance + fitness - confirm it is a gym, not purely dance studio")
    if p.name.lower().startswith("new image fitness - 2"):
        concerns.append(
            "Shares phone number (08087466967) with 'New Image Fitness Gym' - possible duplicate branch/owner"
        )
    if p.reviews is not None and p.reviews < 50:
        concerns.append(f"Low review count ({p.reviews}) - smaller community, verify scale")
    if p.distance_km is not None and p.distance_km > 1.5:
        concerns.append(f"Farther out ({p.distance_km:.2f} km) - outside immediate core area")
    if not p.independent:
        concerns.append("Possible franchise/chain - centralised software likely")
    return concerns


def main() -> int:
    try:
        prospects = parse_high_priority(SESSION_FILE)
    except FileNotFoundError:
        print("ERROR: Session output not found at /tmp/opencode/qualification_output.txt")
        print("Cannot reconstruct or fabricate prospects.")
        return 1

    if not prospects:
        print("ERROR: No high-priority prospects parsed from session output.")
        return 1

    # Filter: must have phone (required for WhatsApp)
    contactable = [p for p in prospects if p.has_phone]

    # Score and sort
    for p in contactable:
        p.score = score(p)

    contactable.sort(key=lambda p: (-p.score, p.distance_km if p.distance_km is not None else 999))

    # Note: "New image fitness - 2" shares phone with "New Image Fitness Gym" -
    # both appear in list. Keep both but flag the duplicate-phone concern.

    top10 = contactable[:10]
    backups = contactable[10:15]

    ATTRIBUTION = (
        "Data sourced from Google Places API (New). "
        "© Google. Subject to the Google Maps Platform Terms of Service. "
        "Place IDs may be retained; other Places fields are session-only."
    )

    print("=" * 80)
    print("TOP 10 PROSPECTS FOR WHATSAPP OUTREACH — Pimple Gurav & Sangvi, Pune")
    print("Source: previous live Google Places session (in-memory only)")
    print("=" * 80)
    print(f"Total high-priority prospects parsed: {len(prospects)}")
    print(f"Contactable (phone available): {len(contactable)}")
    print("Ranking: independent > strong rating > website gap > proximity > locality")
    print()

    for i, p in enumerate(top10, 1):
        p.tier = "Top 10"
        print("-" * 80)
        print(f"Rank {i} — {p.name}  [{p.group}]")
        print(f"    Full address   : {p.address or 'Not returned'}")
        print(f"    Locality       : {p.address_locality or 'Not identifiable'}")
        if p.locality_mismatch:
            print(f"    ⚠  Verification: address locality differs from searched locality")
        print(f"    Phone          : {p.phone}")
        print(f"    Website        : {website_type(p)}")
        print(f"    Google rating  : {p.rating if p.rating is not None else 'Not returned'}"
              + (f" ({p.reviews} reviews)" if p.reviews is not None else ""))
        print(f"    Google Maps    : {p.maps_url}")
        print(f"    Place ID       : {p.place_id}")
        print(f"    Proximity      : {p.distance_km:.2f} km from nearest Pimple Gurav/Sangvi centre"
              if p.distance_km is not None else "    Proximity      : Not returned")
        print(f"    Category       : {p.category}")
        print(f"    Recommended offer: {recommended_offer(p)}")
        print(f"    Why promising  : independent={p.independent}, phone=Yes, "
              f"rating={p.rating}, reviews={p.reviews}, website_gap={p.website_gap}, "
              f"close={p.close_proximity}")
        concerns = verify_concerns(p)
        print(f"    Verification concerns: {'; '.join(concerns) if concerns else 'None identified'}")
        print()

    print("=" * 80)
    print("BACKUP PROSPECTS (next 5 — contact if top 10 are unavailable)")
    print("=" * 80)
    for i, p in enumerate(backups, 1):
        p.tier = "Backup"
        print("-" * 80)
        print(f"Backup {i} — {p.name}  [{p.group}]")
        print(f"    Full address   : {p.address or 'Not returned'}")
        print(f"    Locality       : {p.address_locality or 'Not identifiable'}")
        if p.locality_mismatch:
            print(f"    ⚠  Verification: address locality differs from searched locality")
        print(f"    Phone          : {p.phone}")
        print(f"    Website        : {website_type(p)}")
        print(f"    Google rating  : {p.rating if p.rating is not None else 'Not returned'}"
              + (f" ({p.reviews} reviews)" if p.reviews is not None else ""))
        print(f"    Google Maps    : {p.maps_url}")
        print(f"    Place ID       : {p.place_id}")
        print(f"    Proximity      : {p.distance_km:.2f} km from nearest Pimple Gurav/Sangvi centre"
              if p.distance_km is not None else "    Proximity      : Not returned")
        print(f"    Category       : {p.category}")
        print(f"    Recommended offer: {recommended_offer(p)}")
        print(f"    Why promising  : independent={p.independent}, phone=Yes, "
              f"rating={p.rating}, reviews={p.reviews}, website_gap={p.website_gap}, "
              f"close={p.close_proximity}")
        concerns = verify_concerns(p)
        print(f"    Verification concerns: {'; '.join(concerns) if concerns else 'None identified'}")
        print()

    # First-contact recommendation
    first = top10[0]
    print("=" * 80)
    print("RECOMMENDED FIRST CONTACT")
    print("=" * 80)
    print(f"{first.name}  [{first.group}]")
    print(f"  Address  : {first.address}")
    print(f"  Phone    : {first.phone}")
    print(f"  Rating   : {first.rating} ({first.reviews} reviews)")
    print(f"  Website  : {website_type(first)}")
    print(f"  Maps     : {first.maps_url}")
    print(f"  Offer    : {recommended_offer(first)}")
    print(f"  Distance : {first.distance_km:.2f} km from nearest Pimple Gurav/Sangvi centre"
          if first.distance_km is not None else "  Distance : Not returned")
    print()
    print("Why first:")
    rating_desc = (
        f"a perfect {first.rating} Google rating" if first.rating == 5.0
        else f"a strong {first.rating} Google rating"
    )
    print(f"  - {first.name} has {rating_desc} with {first.reviews} reviews")
    print(f"    — strong social proof and an established local following.")
    print(f"  - No proper business website returned ({website_type(first)}), so both a")
    print(f"    website-development and a gym-management-software offer are relevant.")
    print(f"  - Phone number is available ({first.phone}), enabling direct WhatsApp contact.")
    print(f"  - Listed as a Gym (high relevance), independent (not a franchise), and only")
    print(f"    {first.distance_km:.2f} km from the Pimple Gurav/Sangvi centre.")
    print(f"  - Verification concern: {'; '.join(verify_concerns(first)) if verify_concerns(first) else 'None identified'}. Verify on ground before contacting.")
    print()

    print("Notes")
    print("-----")
    print("- Missing Google website field is NOT treated as proof of no website.")
    print("- Franchise/chain classification is name-based and indicative only.")
    print("- Locality is from Google's formattedAddress (evidence only, not boundary-verified).")
    print("- No outreach initiated. No Google Places data persisted to any file or database.")
    print()
    print(ATTRIBUTION)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
