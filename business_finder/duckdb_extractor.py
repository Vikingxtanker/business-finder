"""
Production DuckDB Spatial extractor for OSM PBF files.

Extracts business nodes and ways from OSM PBF extracts using DuckDB's
ST_ReadOSM() function. Resolves way coordinates from referenced nodes
(ways store node ID references, not direct coordinates).

Integrates with the existing BusinessRecord model, BusinessStore SQLite
storage, validation, and ODbL provenance tracking.

Retires the custom pure-Python PBF parser from the active extraction path;
the parser code is preserved in business_finder/osm_processor.py.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import duckdb

from .config import AppConfig, CATEGORY_OSM_TAGS
from .geography import LOCALITY_BOUNDING_BOXES
from .models import BusinessRecord, _normalize
from .pbf_acquisition import ExtractInfo
from .storage import BusinessStore
from .validation import validate_record

logger = logging.getLogger("business_finder.duckdb_extractor")


# ---------------------------------------------------------------------------
# Result dataclass
# ---------------------------------------------------------------------------


@dataclass
class DuckDBExtractResult:
    """Statistics from a DuckDB extraction run."""

    total_nodes_examined: int = 0
    total_ways_examined: int = 0
    business_nodes: int = 0
    business_ways: int = 0
    ways_resolved: int = 0
    ways_unresolved: int = 0
    total_elements: int = 0
    records_inserted: int = 0
    records_updated: int = 0
    records_skipped: int = 0
    unnamed_records: int = 0
    named_records: int = 0
    by_category: Dict[str, int] = field(default_factory=dict)
    by_locality: Dict[str, int] = field(default_factory=dict)
    with_phone: int = 0
    with_website: int = 0
    with_opening_hours: int = 0
    with_email: int = 0
    unassigned_localities: int = 0
    processing_time_seconds: float = 0.0


# ---------------------------------------------------------------------------
# SQL helpers
# ---------------------------------------------------------------------------


def _build_tag_filter_sql() -> str:
    """Build SQL OR clause matching all 15 category tag mappings."""
    conditions: List[str] = []
    for _cat, tags in CATEGORY_OSM_TAGS.items():
        for tag_key, tag_value, _conf in tags:
            conditions.append(f"tags['{tag_key}'] = '{tag_value}'")
    return " OR ".join(conditions)


def _build_locality_filter_sql() -> str:
    """Build SQL OR clause for all 5 locality bounding boxes."""
    conditions: List[str] = []
    for _name, (mlat, mlon, xlat, xlon) in LOCALITY_BOUNDING_BOXES.items():
        conditions.append(
            f"lat BETWEEN {mlat} AND {xlat} AND lon BETWEEN {mlon} AND {xlon}"
        )
    return " OR ".join(conditions)


# ---------------------------------------------------------------------------
# Tag / category / locality helpers
# ---------------------------------------------------------------------------


def _categorize_tags(tags: Dict[str, str]) -> Optional[Tuple[str, str]]:
    """Return (category, confidence) from OSM tags, or None if no match."""
    for cat, tag_list in CATEGORY_OSM_TAGS.items():
        for tag_key, tag_value, conf in tag_list:
            if tags.get(tag_key) == tag_value:
                return cat, conf
    return None


def _classify_locality(
    lat: Optional[float], lon: Optional[float]
) -> Optional[Tuple[str, str, str]]:
    """
    Classify a point into a locality using bounding boxes.

    Returns (locality, confidence, method) or None if unassigned.
    """
    if lat is None or lon is None:
        return None
    for name, (mlat, mlon, xlat, xlon) in LOCALITY_BOUNDING_BOXES.items():
        if mlat <= lat <= xlat and mlon <= lon <= xlon:
            return name, "medium", "bounding_box"
    return None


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
    for key in ("phone", "contact:phone", "mobile"):
        if key in tags and tags[key]:
            return tags[key]
    return None


def _extract_website(tags: Dict[str, str]) -> Optional[str]:
    """Extract the first available website URL."""
    for key in ("website", "contact:website", "url"):
        if key in tags and tags[key]:
            return tags[key]
    return None


def _extract_social_links(tags: Dict[str, str]) -> List[str]:
    """Extract social media links from contact:* tags."""
    links: List[str] = []
    for key, value in tags.items():
        if key.startswith("contact:") and value:
            links.append(value)
    return links


def _extract_email(tags: Dict[str, str]) -> Optional[str]:
    """Extract email address from contact tags."""
    for key in ("email", "contact:email"):
        if key in tags and tags[key]:
            return tags[key]
    return None


# ---------------------------------------------------------------------------
# Main extraction
# ---------------------------------------------------------------------------


def extract_businesses(
    pbf_path: str,
    extract_info: ExtractInfo,
    config: AppConfig,
    store: BusinessStore,
    force_reprocess: bool = False,
) -> DuckDBExtractResult:
    """
    Extract business records from an OSM PBF extract using DuckDB Spatial.

    Reads the PBF once into a temp table, then:
      1. Extracts business nodes (have direct lat/lon).
      2. Extracts business ways and resolves coordinates from referenced
         nodes (ways store node ID refs, not direct coordinates).
      3. Classifies each element into a locality using bounding boxes.
      4. Categorizes each element using the 15 category mappings.
      5. Converts to BusinessRecord and upserts into SQLite with
         cross-provider deduplication.

    Returns a DuckDBExtractResult with full statistics.
    """
    result = DuckDBExtractResult()

    # Ensure extract tracking table exists
    store._conn.executescript(
        """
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
    )

    # Repeatability check
    if not force_reprocess and _extract_already_processed(store, extract_info.filename):
        logger.info(
            "Extract %s already processed - skipping (use --force to reprocess)",
            extract_info.filename,
        )
        return result

    t_start = time.time()

    con = duckdb.connect()
    con.execute("LOAD spatial")

    try:
        # Single PBF read into a temp table
        t0 = time.time()
        con.execute(
            f"""
            CREATE TEMP TABLE osm_elements AS
            SELECT kind, id, tags, refs, lat, lon
            FROM ST_ReadOSM('{pbf_path}')
            """
        )
        t1 = time.time()
        logger.info("Loaded PBF into temp table in %.1fs", t1 - t0)

        result.total_nodes_examined = con.execute(
            "SELECT count(*) FROM osm_elements WHERE kind = 'node'"
        ).fetchone()[0]
        result.total_ways_examined = con.execute(
            "SELECT count(*) FROM osm_elements WHERE kind = 'way'"
        ).fetchone()[0]

        tag_filter = _build_tag_filter_sql()
        locality_filter = _build_locality_filter_sql()

        # ---- Business NODES (direct lat/lon) ----
        t0 = time.time()
        node_rows = con.execute(
            f"""
            SELECT id, tags, lat, lon
            FROM osm_elements
            WHERE kind = 'node'
              AND ({tag_filter})
              AND ({locality_filter})
              AND lat IS NOT NULL AND lon IS NOT NULL
            """
        ).fetchall()
        result.business_nodes = len(node_rows)
        logger.info("Found %d business nodes", result.business_nodes)

        # ---- Business WAYS (resolve coords from referenced nodes) ----
        t0 = time.time()

        # Get all business ways with their refs
        way_rows = con.execute(
            f"""
            SELECT id, tags, refs
            FROM osm_elements
            WHERE kind = 'way'
              AND ({tag_filter})
            """
        ).fetchall()

        # Collect all referenced node IDs
        all_node_ids: set = set()
        for _wid, _wtags, wrefs in way_rows:
            if wrefs:
                all_node_ids.update(wrefs)

        # Resolve coordinates for referenced nodes
        node_coords: Dict[int, Tuple[float, float]] = {}
        if all_node_ids:
            con.execute("CREATE TEMP TABLE way_node_ids (node_id BIGINT)")
            con.executemany(
                "INSERT INTO way_node_ids VALUES (?)",
                [(nid,) for nid in all_node_ids],
            )
            node_coord_rows = con.execute(
                """
                SELECT n.id, n.lat, n.lon
                FROM osm_elements n
                JOIN way_node_ids wn ON wn.node_id = n.id
                WHERE n.kind = 'node'
                  AND n.lat IS NOT NULL AND n.lon IS NOT NULL
                """
            ).fetchall()
            for nid, nlat, nlon in node_coord_rows:
                node_coords[nid] = (nlat, nlon)

        # Resolve way coordinates as average of referenced node coordinates
        business_ways: List[Dict[str, Any]] = []
        ways_resolved = 0
        ways_unresolved = 0

        for wid, wtags, wrefs in way_rows:
            td: Dict[str, str] = dict(wtags) if wtags else {}
            lats: List[float] = []
            lons: List[float] = []
            if wrefs:
                for nid in wrefs:
                    if nid in node_coords:
                        nlat, nlon = node_coords[nid]
                        lats.append(nlat)
                        lons.append(nlon)

            if lats and lons:
                lat = sum(lats) / len(lats)
                lon = sum(lons) / len(lons)
                ways_resolved += 1
            else:
                lat = None
                lon = None
                ways_unresolved += 1

            # Classify locality
            classification = _classify_locality(lat, lon)
            if classification is None:
                result.unassigned_localities += 1
                continue
            locality, loc_conf, loc_method = classification

            # Categorize
            cat_result = _categorize_tags(td)
            if cat_result is None:
                continue
            category, cat_conf = cat_result

            business_ways.append(
                {
                    "kind": "way",
                    "id": wid,
                    "tags": td,
                    "lat": lat,
                    "lon": lon,
                    "locality": locality,
                    "category": category,
                    "category_confidence": cat_conf,
                    "locality_confidence": loc_conf,
                    "classification_method": loc_method,
                    "n_resolved_nodes": len(lats),
                }
            )

        result.business_ways = len(business_ways)
        result.ways_resolved = ways_resolved
        result.ways_unresolved = ways_unresolved
        logger.info(
            "Found %d business ways (%d resolved, %d unresolved)",
            result.business_ways, ways_resolved, ways_unresolved,
        )

        # ---- Combine nodes and ways ----
        all_elements: List[Dict[str, Any]] = []

        for nid, ntags, nlat, nlon in node_rows:
            td: Dict[str, str] = dict(ntags) if ntags else {}
            classification = _classify_locality(nlat, nlon)
            if classification is None:
                result.unassigned_localities += 1
                continue
            locality, loc_conf, loc_method = classification

            cat_result = _categorize_tags(td)
            if cat_result is None:
                continue
            category, cat_conf = cat_result

            all_elements.append(
                {
                    "kind": "node",
                    "id": nid,
                    "tags": td,
                    "lat": nlat,
                    "lon": nlon,
                    "locality": locality,
                    "category": category,
                    "category_confidence": cat_conf,
                    "locality_confidence": loc_conf,
                    "classification_method": loc_method,
                }
            )

        all_elements.extend(business_ways)
        result.total_elements = len(all_elements)
        logger.info(
            "Total business elements before dedup: %d", result.total_elements
        )

        # ---- Convert to BusinessRecord and upsert ----
        for elem in all_elements:
            td = elem["tags"]
            name = td.get("name", "")

            # Require a meaningful business name for usable prospects.
            if not name:
                result.unnamed_records += 1
                continue

            result.named_records += 1

            phone = _extract_phone(td)
            website = _extract_website(td)
            social_links = _extract_social_links(td)
            address = _build_address(td)
            email = _extract_email(td)

            # Build description from available tags
            desc_parts: List[str] = []
            if "description" in td:
                desc_parts.append(td["description"])
            if "opening_hours" in td:
                desc_parts.append(f"Hours: {td['opening_hours']}")
            description = " | ".join(desc_parts) if desc_parts else None

            raw_data: Dict[str, Any] = {
                "provider": "OpenStreetMap",
                "osm_type": elem["kind"],
                "osm_id": elem["id"],
                "external_id": f'{elem["kind"]}/{elem["id"]}',
                "lat": elem["lat"],
                "lon": elem["lon"],
                "tags": td,
                "attribution": "© OpenStreetMap contributors, ODbL license "
                               "(https://www.openstreetmap.org/copyright)",
                "extract_source_url": extract_info.url,
                "extract_filename": extract_info.filename,
                "extract_timestamp": extract_info.downloaded_at,
                "extract_processed_at": extract_info.downloaded_at,
                "category_confidence": elem["category_confidence"],
                "locality_confidence": elem["locality_confidence"],
                "classification_method": elem["classification_method"],
            }
            if elem["kind"] == "way":
                raw_data["n_resolved_nodes"] = elem.get("n_resolved_nodes", 0)

            record = BusinessRecord(
                name=name,
                category=elem["category"],
                locality=elem["locality"],
                address=address,
                city="Pune",
                state="Maharashtra",
                country="India",
                phone=phone,
                website=website,
                social_media_links=social_links,
                description=description,
                source_url=f"https://www.openstreetmap.org/{elem['kind']}/{elem['id']}",
                source_name="OpenStreetMap",
                category_confidence=elem["category_confidence"],
                locality_confidence=elem["locality_confidence"],
                raw_data=raw_data,
            )

            # Validate
            validate_record(record)

            # Upsert (cross-provider deduplication, preserves discovered_at)
            db_result = store.upsert(record)
            if db_result["inserted"]:
                result.records_inserted += 1
            else:
                result.records_updated += 1

            # Track statistics
            result.by_category[elem["category"]] = (
                result.by_category.get(elem["category"], 0) + 1
            )
            result.by_locality[elem["locality"]] = (
                result.by_locality.get(elem["locality"], 0) + 1
            )
            if phone:
                result.with_phone += 1
            if website:
                result.with_website += 1
            if td.get("opening_hours"):
                result.with_opening_hours += 1
            if email:
                result.with_email += 1

        result.processing_time_seconds = time.time() - t_start

        # Record extract processing metadata
        _record_extract_processing(store, extract_info, result)

    finally:
        con.close()

    return result


# ---------------------------------------------------------------------------
# Extract tracking (thin wrappers around existing storage helpers)
# ---------------------------------------------------------------------------


def _extract_already_processed(store: BusinessStore, filename: str) -> bool:
    cur = store._conn.execute(
        "SELECT 1 FROM pbf_extracts WHERE filename = ?", (filename,)
    )
    return cur.fetchone() is not None


def _record_extract_processing(
    store: BusinessStore,
    extract_info: ExtractInfo,
    result: DuckDBExtractResult,
) -> None:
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
            extract_info.url,
            extract_info.actual_size,
            extract_info.actual_md5,
            extract_info.downloaded_at,
            extract_info.downloaded_at,
            result.total_elements,
            result.records_inserted,
            result.records_updated,
        ),
    )
    store._conn.commit()
