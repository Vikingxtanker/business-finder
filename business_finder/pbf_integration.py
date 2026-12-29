"""
Database integration for PBF-derived business records.

Converts OSMElement objects into BusinessRecord objects and upserts them
into the SQLite store. Supports repeatable processing of new PBF extracts
without duplicating existing businesses.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from .config import AppConfig
from .discovery import BusinessRecord
from .geography import LocalityClassifier, classify_element
from .models import BusinessRecord as BR
from .osm_processor import OSMExtractInfo, OSMElement
from .storage import BusinessStore

logger = logging.getLogger("business_finder.pbf_integration")


# ---------------------------------------------------------------------------
# OSM tag -> BusinessRecord field mapping
# ---------------------------------------------------------------------------

# OSM address tag keys we extract
ADDR_TAGS = [
    "addr:housenumber",
    "addr:street",
    "addr:postcode",
    "addr:city",
    "addr:state",
    "addr:country",
]

# OSM phone/contact tag keys
PHONE_TAGS = ["phone", "contact:phone", "mobile"]

# OSM website/contact tag keys
WEBSITE_TAGS = ["website", "contact:website", "url"]

# Social media tag keys
SOCIAL_TAG_PREFIXES = ["contact:facebook", "contact:twitter", "contact:instagram", "contact:linkedin"]


def _build_address(tags: Dict[str, str]) -> Optional[str]:
    """Build a formatted address from OSM addr:* tags."""
    parts = [
        tags.get("addr:housenumber"),
        tags.get("addr:street"),
        tags.get("addr:postcode"),
        tags.get("addr:city"),
        tags.get("addr:state"),
        tags.get("addr:country"),
    ]
    parts = [p for p in parts if p]
    return ", ".join(parts) if parts else None


def _extract_phone(tags: Dict[str, str]) -> Optional[str]:
    """Extract the first available phone number."""
    for key in PHONE_TAGS:
        if key in tags and tags[key]:
            return tags[key]
    return None


def _extract_website(tags: Dict[str, str]) -> Optional[str]:
    """Extract the first available website URL."""
    for key in WEBSITE_TAGS:
        if key in tags and tags[key]:
            return tags[key]
    return None


def _extract_social_links(tags: Dict[str, str]) -> List[str]:
    """Extract social media links from contact:* tags."""
    links: List[str] = []
    for key, value in tags.items():
        if key.startswith("contact:") and value:
            links.append(value)
    # Also check for direct social media URLs in website tags
    for key in ["website", "contact:website"]:
        if key in tags and tags[key]:
            url = tags[key]
            for platform in ["facebook", "twitter", "instagram", "linkedin"]:
                if platform in url.lower():
                    links.append(url)
                    break
    return links


def osm_element_to_record(
    elem: OSMElement,
    classification: Optional[Any],
    extract_info: OSMExtractInfo,
    category: str,
    category_confidence: str,
) -> BR:
    """
    Convert an OSMElement into a BusinessRecord.

    Preserves OSM provenance: element ID, type, source URL, extract version,
    raw tags, coordinates, and ODbL attribution.
    """
    address = _build_address(elem.tags)
    phone = _extract_phone(elem.tags)
    website = _extract_website(elem.tags)
    social_links = _extract_social_links(elem.tags)

    # Build description from tags if available (e.g., description=*, opening_hours=*)
    desc_parts: List[str] = []
    if "description" in elem.tags:
        desc_parts.append(elem.tags["description"])
    if "opening_hours" in elem.tags:
        desc_parts.append(f"Hours: {elem.tags['opening_hours']}")
    description = " | ".join(desc_parts) if desc_parts else None

    locality = classification.locality if classification else ""
    locality_confidence = classification.confidence if classification else "low"

    raw_data: Dict[str, Any] = {
        "provider": "OpenStreetMap",
        "osm_type": elem.elem_type,
        "osm_id": elem.elem_id,
        "external_id": elem.external_id,
        "lat": elem.lat,
        "lon": elem.lon,
        "tags": dict(elem.tags),
        "attribution": "© OpenStreetMap contributors, ODbL license "
                       "(https://www.openstreetmap.org/copyright)",
        "extract_source_url": extract_info.source_url,
        "extract_filename": extract_info.filename,
        "extract_timestamp": extract_info.extract_timestamp,
        "extract_processed_at": extract_info.processed_at,
        "category_confidence": category_confidence,
        "locality_confidence": locality_confidence,
        "classification_method": classification.method if classification else "unknown",
    }

    return BR(
        name=elem.tags.get("name", ""),
        category=category,
        locality=locality,
        address=address,
        city="Pune",
        state="Maharashtra",
        country="India",
        phone=phone,
        website=website,
        social_media_links=social_links,
        description=description,
        source_url=f"https://www.openstreetmap.org/{elem.elem_type}/{elem.elem_id}",
        source_name="OpenStreetMap",
        category_confidence=category_confidence,
        locality_confidence=locality_confidence,
        raw_data=raw_data,
    )


# ---------------------------------------------------------------------------
# Extract tracking
# ---------------------------------------------------------------------------

EXTRACT_META_SCHEMA = """
CREATE TABLE IF NOT EXISTS pbf_extracts (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    filename       TEXT NOT NULL UNIQUE,
    source_url     TEXT NOT NULL,
    file_size      INTEGER NOT NULL,
    md5            TEXT,
    extract_timestamp TEXT,
    processed_at   TEXT NOT NULL,
    elements_found INTEGER DEFAULT 0,
    records_inserted INTEGER DEFAULT 0,
    records_updated INTEGER DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_pbf_extracts_filename ON pbf_extracts(filename);
CREATE INDEX IF NOT EXISTS idx_pbf_extracts_source_url ON pbf_extracts(source_url);
"""


def ensure_extract_tracking(store: BusinessStore) -> None:
    """Ensure the pbf_extracts tracking table exists."""
    store._conn.executescript(EXTRACT_META_SCHEMA)
    store._conn.commit()


def extract_already_processed(store: BusinessStore, filename: str) -> bool:
    """Check if a PBF extract has already been processed."""
    cur = store._conn.execute(
        "SELECT 1 FROM pbf_extracts WHERE filename = ?", (filename,)
    )
    return cur.fetchone() is not None


def record_extract_processing(
    store: BusinessStore,
    extract_info: OSMExtractInfo,
    elements_found: int,
    records_inserted: int,
    records_updated: int,
) -> None:
    """Record that a PBF extract has been processed."""
    store._conn.execute(
        """
        INSERT INTO pbf_extracts
        (filename, source_url, file_size, md5, extract_timestamp,
         processed_at, elements_found, records_inserted, records_updated)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(filename) DO UPDATE SET
            source_url = excluded.source_url,
            file_size = excluded.file_size,
            md5 = excluded.md5,
            extract_timestamp = excluded.extract_timestamp,
            processed_at = excluded.processed_at,
            elements_found = excluded.elements_found,
            records_inserted = excluded.records_inserted,
            records_updated = excluded.records_updated
        """,
        (
            extract_info.filename,
            extract_info.source_url,
            extract_info.file_size,
            extract_info.md5,
            extract_info.extract_timestamp,
            extract_info.processed_at,
            elements_found,
            records_inserted,
            records_updated,
        ),
    )
    store._conn.commit()


# ---------------------------------------------------------------------------
# Main integration
# ---------------------------------------------------------------------------


def process_pbf_extract(
    store: BusinessStore,
    config: AppConfig,
    processor: Any,  # OSMProcessor
    classifier: LocalityClassifier,
    force_reprocess: bool = False,
) -> Dict[str, int]:
    """
    Process a PBF extract and integrate businesses into the SQLite store.

    Returns a stats dict with elements_found, records_inserted,
    records_updated, records_skipped.
    """
    extract_info = processor.extract_info
    filename = extract_info.filename

    # Repeatability check
    if not force_reprocess and extract_already_processed(store, filename):
        logger.info(
            "Extract %s already processed - skipping (use --force to reprocess)",
            filename,
        )
        return {
            "elements_found": 0,
            "records_inserted": 0,
            "records_updated": 0,
            "records_skipped": 0,
            "skipped_already_processed": True,
        }

    ensure_extract_tracking(store)

    stats = {
        "elements_found": 0,
        "records_inserted": 0,
        "records_updated": 0,
        "records_skipped": 0,
        "skipped_already_processed": False,
        "by_category": {},
        "by_locality": {},
        "by_confidence": {},
    }

    # Build a tag->category lookup for classification
    tag_to_category: Dict[Tuple[str, str], str] = {}
    tag_to_confidence: Dict[Tuple[str, str], str] = {}
    for cat, tags in config.api.openstreetmap.__dict__.items():
        pass  # CATEGORY_OSM_TAGS is imported directly

    from .config import CATEGORY_OSM_TAGS

    for cat, tags in CATEGORY_OSM_TAGS.items():
        for tag_key, tag_value, conf in tags:
            tag_to_category[(tag_key, tag_value)] = cat
            tag_to_confidence[(tag_key, tag_value)] = conf

    elements = processor.extract_businesses()
    stats["elements_found"] = len(elements)

    for elem in elements:
        # Determine category from tags
        matched_category: Optional[str] = None
        matched_confidence: str = "medium"
        for tag_key, tag_value in elem.tags.items():
            if (tag_key, tag_value) in tag_to_category:
                matched_category = tag_to_category[(tag_key, tag_value)]
                matched_confidence = tag_to_confidence[(tag_key, tag_value)]
                break

        if not matched_category:
            stats["records_skipped"] += 1
            continue

        # Classify geographically
        classification = classify_element(elem, classifier)
        if classification is None:
            # No locality match - skip with low confidence or assign "unknown"
            logger.debug(
                "Element %s/%s outside all localities - skipping",
                elem.elem_type, elem.elem_id,
            )
            stats["records_skipped"] += 1
            continue

        # Convert to BusinessRecord
        record = osm_element_to_record(
            elem, classification, extract_info, matched_category, matched_confidence
        )

        # Validate
        from .validation import validate_record
        validate_record(record)

        # Upsert
        result = store.upsert(record)
        if result["inserted"]:
            stats["records_inserted"] += 1
        else:
            stats["records_updated"] += 1

        # Track by category/locality/confidence
        cat = record.category
        loc = record.locality
        conf = record.category_confidence or "unknown"
        stats["by_category"][cat] = stats["by_category"].get(cat, 0) + 1
        stats["by_locality"][loc] = stats["by_locality"].get(loc, 0) + 1
        stats["by_confidence"][conf] = stats["by_confidence"].get(conf, 0) + 1

    # Record extract processing metadata
    record_extract_processing(
        store,
        extract_info,
        stats["elements_found"],
        stats["records_inserted"],
        stats["records_updated"],
    )

    logger.info(
        "PBF extract %s: %d elements, %d inserted, %d updated, %d skipped",
        filename,
        stats["elements_found"],
        stats["records_inserted"],
        stats["records_updated"],
        stats["records_skipped"],
    )

    return stats
