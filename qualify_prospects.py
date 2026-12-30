#!/usr/bin/env python3
"""
In-memory qualification of gym/fitness prospects from the previous live
Google Places session output (/tmp/opencode/gym_discovery_output3.txt).

NOTHING is persisted: no SQLite, CSV, JSON, Excel, or Markdown export of
Google Places business details is created. This script reads the session
capture file, parses sections A/B/C in memory, qualifies prospects, and
displays the results in the terminal only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

SESSION_FILE = "/tmp/opencode/gym_discovery_output3.txt"

# --------------------------------------------------------------------------- #
# Data model (in-memory only)
# --------------------------------------------------------------------------- #

FRANCHISE_CHAIN_KEYWORDS = (
    "gold's gym", "cult.fit", "cultfit", "fitness first", "anytime fitness",
    "f45", "orangetheory", "snap fitness", "retro fitness", "z fitness",
    "crossfit", "curves", "the gym",
)

NON_GYM_NAME_KEYWORDS = (
    "tailor", "टेलर", "टेलर्स", "कलेक्शन",
    "salon", "parlour", "beauty", "bakery", "sweet",
    "hotel", "restaurant", "cafe", "medical", "chemist",
    "hospital", "clinic", "diagnostic", "grocery",
    "supermarket", "mobile", "electronics", "garage",
    "workshop", "real estate", "school", "college",
    "tuition", "dance academy", "spa", "rowing",
)


@dataclass
class Prospect:
    index: int
    name: str
    category: str
    category_relevance: str  # high | query_only | low
    search_query: str
    searched_locality: str
    address: Optional[str]
    address_locality: Optional[str]
    record_locality: str
    locality_mismatch_warning: bool
    phone: Optional[str]
    website: Optional[str]
    rating: Optional[float]
    review_count: Optional[int]
    maps_url: Optional[str]
    place_id: Optional[str]
    distance_m: Optional[float]
    distance_target_km: Optional[float]
    radius_flag: Optional[str]
    group: str  # A | B | C

    # Computed qualification fields
    is_gym_relevant: bool = False
    is_independent: bool = True
    has_website: bool = False
    has_phone: bool = False
    has_rating: bool = False
    website_opportunity: bool = False
    software_opportunity: bool = False
    priority: str = "C"  # A | B | C
    priority_reason: str = ""


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #

SECTION_HEADERS = {
    "A": "A. PIMPLE GURAV",
    "B": "B. SANGVI",
    "C": "C. NEARBY LOCALITIES",
}


def parse_prospects(path: str) -> tuple[list[Prospect], int]:
    """Parse the session capture file.

    Returns (prospects from sections A/B/C, count of section-D flagged records).
    """
    with open(path, "r", encoding="utf-8") as fh:
        lines = fh.readlines()

    prospects: list[Prospect] = []
    current_group: Optional[str] = None
    current: Optional[dict] = None
    flagged_count = 0

    def flush() -> None:
        nonlocal current
        if current is None:
            return
        name = (current.get("name") or "").strip()
        if name:  # drop spurious empty records (e.g. section-header flushes)
            prospects.append(_build_prospect(current))
        current = None

    for raw in lines:
        line = raw.rstrip("\n")

        # Detect section header
        for group, marker in SECTION_HEADERS.items():
            if line.startswith(marker):
                flush()
                current_group = group
                current = {"group": group}
                break
        else:
            # Section D or EXECUTION REPORT ends parsing of local results
            if line.startswith("D. FLAGGED") or line.startswith("EXECUTION REPORT"):
                flush()
                current_group = None
                current = None
                continue

        if current is None:
            # Still count flagged records appearing in section D.
            if current_group is None:
                m_flag = re.match(r"^\s*\[(\d+)\]\s+", line)
                if m_flag:
                    flagged_count += 1
            continue

        # New record: "[N] Name"
        m = re.match(r"^\s*\[(\d+)\]\s+(.+)$", line)
        if m:
            flush()
            current = {
                "group": current_group,
                "index": int(m.group(1)),
                "name": m.group(2).strip(),
            }
            continue

        if current is None:
            continue

        # Field lines: "    Field        : value"
        if line.startswith("    "):
            stripped = line.strip()
            if stripped.startswith("⚠"):
                # Capture locality-mismatch warnings from ⚠ lines.
                if "locality differs from searched locality" in stripped:
                    current["locality_mismatch_warning"] = True
                continue
            if ": " in stripped:
                key, _, value = stripped.partition(": ")
                key = key.strip().lower()   # field labels have variable spaces before ":"
                value = value.strip()
                current[key] = value if value else None

    flush()
    return prospects, flagged_count


def _build_prospect(d: dict) -> Prospect:
    name = d.get("name") or ""
    category = d.get("category") or ""
    category_raw = d.get("category") or ""
    relevance = "high"
    if "⚠ low relevance" in category_raw:
        relevance = "low"
    elif "⚠ matched by query text only" in category_raw:
        relevance = "query_only"

    phone = d.get("phone")
    website = d.get("website")
    rating_raw = d.get("google rating")
    rating = None
    review_count = None
    if rating_raw:
        m = re.match(r"([\d.]+)(?:\s*\((\d+)\s*review[s]?\))?", rating_raw)
        if m:
            rating = float(m.group(1))
            if m.group(2):
                review_count = int(m.group(2))

    dist_raw = d.get("distance")
    distance_m = None
    if dist_raw:
        m = re.match(r"([\d.]+)\s*m", dist_raw)
        if m:
            distance_m = float(m.group(1))

    dist_target_raw = d.get("")  # placeholder, not used
    distance_target_km = None
    dist_t_raw = d.get("distance")  # not the target one
    # target distance appears as "(X.XX km from nearest ...)" inside distance line
    if dist_raw:
        m2 = re.search(r"\(([\d.]+)\s*km from nearest", dist_raw)
        if m2:
            distance_target_km = float(m2.group(1))

    radius_flag = d.get("radius")
    mismatch = "locality_mismatch_warning" in d

    p = Prospect(
        index=d.get("index", 0),
        name=name,
        category=category,
        category_relevance=relevance,
        search_query=d.get("search query") or "",
        searched_locality=d.get("discovered via") or "",
        address=d.get("address"),
        address_locality=d.get("address locality"),
        record_locality=d.get("locality") or "",
        locality_mismatch_warning=mismatch,
        phone=phone,
        website=website,
        rating=rating,
        review_count=review_count,
        maps_url=d.get("maps url"),
        place_id=d.get("place id"),
        distance_m=distance_m,
        distance_target_km=distance_target_km,
        radius_flag=radius_flag,
        group=d.get("group") or "",
    )
    return p


# --------------------------------------------------------------------------- #
# Qualification logic
# --------------------------------------------------------------------------- #

def qualify(p: Prospect) -> None:
    """Apply qualification rules to a prospect in place."""
    name_lower = p.name.lower()

    # 1. Actual gym/fitness business relevance
    is_non_gym = any(k in name_lower for k in NON_GYM_NAME_KEYWORDS)
    relevance_high = p.category_relevance == "high"
    p.is_gym_relevant = relevance_high and not is_non_gym

    # 6. Independent vs franchise (name-based, where verifiable)
    p.is_independent = not any(k in name_lower for k in FRANCHISE_CHAIN_KEYWORDS)

    # 3 & 4 contact availability
    p.has_phone = bool(p.phone)
    p.has_website = bool(p.website)
    p.has_rating = bool(p.rating)

    # 7. Website development opportunity: no website returned, OR website is
    # a social-only / aggregator link (not a proper business website).
    social_or_agg = (
        p.website
        and any(
            s in p.website
            for s in (
                "facebook.com", "instagram.com", "youtube.com/",
                "cult.fit", "maps.app.goo.gl", "vyaparify.com",
                "github.io/", "evergreen50plus.com",
            )
        )
    )
    p.website_opportunity = (not p.has_website) or social_or_agg

    # 8. Gym-management software opportunity: has phone (contactable), is
    # an independent gym (not a chain with centralised software), and has a
    # website opportunity or at least an online presence gap. Do NOT infer
    # need simply because it is a gym.
    p.software_opportunity = (
        p.is_gym_relevant
        and p.is_independent
        and p.has_phone
        and (p.website_opportunity or not p.has_website)
    )

    # Priority scoring
    score = 0
    reasons: list[str] = []

    if not p.is_gym_relevant:
        p.priority = "C"
        p.priority_reason = "Not a genuine gym/fitness business (low relevance)"
        return

    # Locality correctness
    locality_ok = True
    if p.group == "A" and p.address_locality != "Pimple Gurav":
        locality_ok = False
    if p.group == "B" and p.address_locality != "Sangvi":
        locality_ok = False
    if p.group == "C" and p.address_locality in (None, "Pune", ""):
        locality_ok = False

    if not locality_ok:
        score -= 2
        reasons.append("locality not confirmed from address")

    if p.distance_target_km is not None and p.distance_target_km > 2.5:
        score -= 1
        reasons.append("near edge of ~3 km scope")

    if p.has_phone:
        score += 2
        reasons.append("phone available")
    else:
        score -= 1
        reasons.append("no phone")

    if p.has_website:
        score += 1
        reasons.append("website present")
    else:
        score += 2
        reasons.append("no website -> dev opportunity")

    if p.has_rating and p.review_count is not None:
        if p.rating >= 4.0 and p.review_count >= 50:
            score += 2
            reasons.append("strong rating & reviews")
        elif p.rating >= 4.0:
            score += 1
            reasons.append("good rating")
        elif p.rating < 3.0:
            score -= 1
            reasons.append("low rating")

    if p.is_independent:
        score += 1
        reasons.append("independent -> software opportunity")
    else:
        reasons.append("franchise/chain -> centralised software likely")

    if p.website_opportunity:
        score += 1
        reasons.append("website gap")

    if p.locality_mismatch_warning:
        score -= 1
        reasons.append("address locality differs from searched locality")

    if score >= 6:
        p.priority = "A"
        p.priority_reason = "; ".join(reasons)
    elif score >= 3:
        p.priority = "B"
        p.priority_reason = "; ".join(reasons)
    else:
        p.priority = "C"
        p.priority_reason = "; ".join(reasons) or "weak fit"


# --------------------------------------------------------------------------- #
# Display
# --------------------------------------------------------------------------- #

ATTRIBUTION = (
    "Data sourced from Google Places API (New). "
    "© Google. Subject to the Google Maps Platform Terms of Service. "
    "Place IDs may be retained; other Places fields are session-only."
)


def display_prospect(p: Prospect, idx: int) -> None:
    print(f"[{idx}] {p.name}  [{p.group}]")
    print(f"    Category        : {p.category} ({p.category_relevance} relevance)")
    print(f"    Search query    : {p.search_query}")
    print(f"    Address         : {p.address or 'Not returned'}")
    print(f"    Address locality: {p.address_locality or 'Not identifiable'}")
    if p.locality_mismatch_warning:
        print(f"    ⚠  Address locality differs from searched locality '{p.searched_locality}'")
    print(f"    Phone           : {p.phone or 'Not returned'}")
    print(f"    Website         : {p.website or 'Not returned'}")
    print(f"    Google rating   : {p.rating if p.rating is not None else 'Not returned'}"
          + (f" ({p.review_count} reviews)" if p.review_count is not None else ""))
    print(f"    Maps URL        : {p.maps_url or 'Not returned'}")
    print(f"    Place ID        : {p.place_id or 'Not returned'}")
    if p.distance_target_km is not None:
        print(f"    Distance        : {p.distance_target_km:.2f} km from nearest Pimple Gurav/Sangvi centre")
    print(f"    Priority        : {p.priority} — {p.priority_reason}")
    print()


def main() -> int:
    try:
        prospects, flagged_count = parse_prospects(SESSION_FILE)
    except FileNotFoundError:
        print("ERROR: Previous session output not found at /tmp/opencode/gym_discovery_output3.txt")
        print("Session results have expired. Cannot reconstruct or fabricate prospects.")
        return 1

    local = [p for p in prospects if p.group in ("A", "B", "C")]

    for p in local:
        qualify(p)

    high = [p for p in local if p.priority == "A"]
    medium = [p for p in local if p.priority == "B"]
    low = [p for p in local if p.priority == "C"]

    print("=" * 80)
    print("GYM PROSPECT QUALIFICATION — Pimple Gurav & Sangvi, Pune")
    print("Source: previous live Google Places session (in-memory only)")
    print("=" * 80)
    print(f"Total local records parsed (A+B+C): {len(local)}")
    print(f"Flagged/outside scope excluded:     {flagged_count}")
    print()
    print("QUALIFIED PRIORITY CATEGORIES")
    print("-" * 80)
    print(f"A. High priority  : {len(high)}")
    print(f"B. Medium priority: {len(medium)}")
    print(f"C. Low priority   : {len(low)}")
    print()

    # Sort within each tier by distance (nearest first), then rating desc
    def sort_key(p):
        return (p.distance_target_km if p.distance_target_km is not None else 999,
                -(p.rating if p.rating is not None else 0))

    print("=" * 80)
    print("A. HIGH PRIORITY — worth contacting first")
    print("=" * 80)
    if not high:
        print("  None.\n")
    for i, p in enumerate(sorted(high, key=sort_key), 1):
        display_prospect(p, i)

    print("=" * 80)
    print("B. MEDIUM PRIORITY — potentially useful, needs more verification")
    print("=" * 80)
    if not medium:
        print("  None.\n")
    for i, p in enumerate(sorted(medium, key=sort_key), 1):
        display_prospect(p, i)

    print("=" * 80)
    print("C. LOW PRIORITY — irrelevant / weak / insufficiently verified")
    print("=" * 80)
    if not low:
        print("  None.\n")
    for i, p in enumerate(sorted(low, key=sort_key), 1):
        display_prospect(p, i)

    # Aggregate report
    print("=" * 80)
    print("AGGREGATE REPORT & RANKING CRITERIA")
    print("=" * 80)
    print(f"High priority count : {len(high)}")
    print(f"Medium priority count: {len(medium)}")
    print(f"Low priority count   : {len(low)}")
    print(f"Total local prospects: {len(local)}")
    print()
    print("Contactability of high+medium priority:")
    hm = high + medium
    print(f"  With phone : {sum(1 for p in hm if p.has_phone)} / {len(hm)}")
    print(f"  With website: {sum(1 for p in hm if p.has_website)} / {len(hm)}")
    print(f"  With rating : {sum(1 for p in hm if p.has_rating)} / {len(hm)}")
    print()
    print("Ranking criteria (score-based):")
    print("  +2 phone available        | -1 no phone")
    print("  +2 no website (dev opp)   | +1 website present")
    print("  +2 rating>=4.0 & >=50 reviews | +1 rating>=4.0 | -1 rating<3.0")
    print("  +1 independent (software opp) | franchise noted as centralised-software likely")
    print("  -1 locality not confirmed from address | -1 beyond 2.5 km of target centre")
    print("  -1 address locality differs from searched locality")
    print("  Thresholds: A = score>=6, B = score>=3, C = score<3")
    print()
    print("Non-gym name keywords flagged low relevance: "
          + ", ".join(NON_GYM_NAME_KEYWORDS))
    print()
    print("Notes")
    print("-----")
    print("- Missing Google website field is NOT treated as proof of no website.")
    print("- Gym-management software need is NOT inferred merely from being a gym.")
    print("- Franchise/chain status is name-based and indicative only; verify independently.")
    print("- Results are session-only and held in memory. Nothing was written to")
    print("  SQLite, CSV, JSON, Excel, or Markdown. Place IDs may be retained per")
    print("  Google Places policy.")
    print()
    print(ATTRIBUTION)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
