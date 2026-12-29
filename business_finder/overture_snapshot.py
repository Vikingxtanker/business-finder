"""
Overture Maps Places local snapshot pipeline (Phase 2.2.5).

Downloads the Overture Places extract for the Pune bounding box ONCE,
materializes it to a local Parquet file, and performs all subsequent
validation against the local file. This avoids repeated expensive S3 scans.

If a snapshot already exists with matching release and extraction parameters,
it is reused rather than re-downloaded. A valid snapshot is never
overwritten unnecessarily.

The extracted Parquet retains the full original record (all Overture fields)
so it can be imported into the production store later; validation projects
only the fields it needs.
"""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import os
import resource
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import duckdb

from .geography import LOCALITY_BOUNDING_BOXES, LOCALITY_COORDINATES
from .models import _normalize
from .overture_category_mapping import CATEGORY_OVERTURE, UNMAPPED_CATEGORIES

logger = logging.getLogger("business_finder.overture_snapshot")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

OVERTURE_RELEASE = "2026-12-16.0"
OVERTURE_S3_BASE = "s3://overturemaps-us-west-2/release"
OVERTURE_PLACES_URL = (
    f"{OVERTURE_S3_BASE}/{OVERTURE_RELEASE}/theme=places/type=place/*"
)

# Pune bounding box covering all five localities
PUNE_BBOX_LON_MIN = 73.79
PUNE_BBOX_LON_MAX = 73.86
PUNE_BBOX_LAT_MIN = 18.50
PUNE_BBOX_LAT_MAX = 18.65

# Snapshot directory relative to project root
SNAPSHOT_DIR = "data/overture_snapshots"

# Boundary uncertainty margin (degrees). ~210-222 m at Pune latitude. A record
# inside a locality box but within this distance of an edge is assigned
# "approximate" rather than "strong" because the boundaries themselves are
# approximate (not authoritative polygons).
LOCALITY_EDGE_MARGIN_DEG = 0.002

# Centre points are kept for reference/diagnostics only. Per Phase 2.2.5
# restrictions a record outside all defined boundaries is NOT assigned merely
# because it is close to a locality centre.
LOCALITY_CENTRES = LOCALITY_COORDINATES

# Confidence bands
CONFIDENCE_BANDS = [
    (0.90, None, ">= 0.90"),
    (0.70, 0.8999, "0.70-0.8999"),
    (0.50, 0.6999, "0.50-0.6999"),
    (None, 0.4999, "< 0.50"),
]


# ---------------------------------------------------------------------------
# Snapshot metadata dataclass
# ---------------------------------------------------------------------------


@dataclass
class SnapshotInfo:
    """Metadata about a saved Overture snapshot."""

    release: str
    query_timestamp: str
    source_url: str
    snapshot_path: str
    snapshot_size_bytes: int
    bbox_lon_min: float
    bbox_lon_max: float
    bbox_lat_min: float
    bbox_lat_max: float
    record_count: int
    duckdb_version: str
    httpfs_loaded: bool
    spatial_loaded: bool
    extraction_time_seconds: float
    reused: bool = False


# ---------------------------------------------------------------------------
# Validation result dataclasses
# ---------------------------------------------------------------------------


@dataclass
class ContactQualityStats:
    total_records: int = 0
    phones_non_empty: int = 0
    websites_non_empty: int = 0
    emails_non_empty: int = 0
    socials_non_empty: int = 0
    addresses_with_components: int = 0
    any_contact: int = 0

    @property
    def phone_pct(self) -> float:
        return self.phones_non_empty / self.total_records * 100 if self.total_records else 0.0

    @property
    def website_pct(self) -> float:
        return self.websites_non_empty / self.total_records * 100 if self.total_records else 0.0

    @property
    def email_pct(self) -> float:
        return self.emails_non_empty / self.total_records * 100 if self.total_records else 0.0

    @property
    def social_pct(self) -> float:
        return self.socials_non_empty / self.total_records * 100 if self.total_records else 0.0

    @property
    def address_pct(self) -> float:
        return self.addresses_with_components / self.total_records * 100 if self.total_records else 0.0

    @property
    def any_contact_pct(self) -> float:
        return self.any_contact / self.total_records * 100 if self.total_records else 0.0


@dataclass
class LocalityStats:
    locality: str
    total_places: int = 0           # single-assignment records (strong + approximate)
    strong_assignments: int = 0     # exact/strong: deep inside box
    approximate_assignments: int = 0  # approximate: inside box, near edge
    named_places: int = 0
    valid_coordinates: int = 0
    valid_addresses: int = 0
    valid_phones: int = 0
    valid_websites: int = 0
    confidence_high: int = 0        # >= 0.90
    confidence_medium: int = 0      # 0.70-0.8999
    confidence_low: int = 0         # 0.50-0.6999
    confidence_very_low: int = 0    # < 0.50
    confidence_missing: int = 0
    ambiguous_involvement: int = 0  # records ambiguous involving this locality


@dataclass
class LocalityAssignment:
    """Result of classifying one point into a locality."""

    locality: Optional[str]
    assignment: str  # "strong" | "approximate" | "ambiguous" | "unassigned"
    matched_localities: List[str] = field(default_factory=list)


@dataclass
class DuplicateStats:
    total_raw_records: int = 0
    distinct_gers_ids: int = 0
    exact_duplicate_groups: int = 0   # distinct norm-keys shared by >1 record
    exact_duplicate_records: int = 0  # total records in those groups
    near_duplicate_groups: int = 0    # distinct names shared by >1 record

    @property
    def duplicate_gers_ids(self) -> int:
        return self.total_raw_records - self.distinct_gers_ids

    @property
    def duplicate_rate(self) -> float:
        return self.duplicate_gers_ids / self.total_raw_records * 100 if self.total_raw_records else 0.0


@dataclass
class ConfidenceStats:
    high: int = 0       # >= 0.90
    medium: int = 0     # 0.70-0.8999
    low: int = 0        # 0.50-0.6999
    very_low: int = 0   # < 0.50
    missing: int = 0    # NULL or invalid

    @property
    def total(self) -> int:
        return self.high + self.medium + self.low + self.very_low + self.missing


@dataclass
class CategoryMappingResult:
    overture_category: str
    source_field: str            # "taxonomy.primary" or "basic_category"
    overture_taxonomy_path: str
    project_category: str
    matching_records: int        # count in source_field
    other_field_records: int = 0 # count in the other field (transparency)
    mapping_confidence: str = ""
    notes: str = ""


@dataclass
class ProspectReadiness:
    identifiable: int = 0        # named + valid location
    contactable: int = 0         # identifiable + at least one contact
    high_priority: int = 0       # contactable + conf>=0.70 + no exact dup + single locality


@dataclass
class SnapshotValidationResult:
    """Complete validation result from local snapshot."""

    release: str = OVERTURE_RELEASE
    query_timestamp: str = ""
    source_url: str = OVERTURE_PLACES_URL
    snapshot_path: str = ""
    snapshot_size_bytes: int = 0
    duckdb_version: str = ""
    remote_extraction_time_seconds: float = 0.0
    local_validation_time_seconds: float = 0.0
    peak_memory_kb: Optional[float] = None
    snapshot_reused: bool = False

    bbox_lon_min: float = PUNE_BBOX_LON_MIN
    bbox_lon_max: float = PUNE_BBOX_LON_MAX
    bbox_lat_min: float = PUNE_BBOX_LAT_MIN
    bbox_lat_max: float = PUNE_BBOX_LAT_MAX

    total_records: int = 0
    contact_quality: ContactQualityStats = field(default_factory=ContactQualityStats)
    locality_stats: Dict[str, LocalityStats] = field(default_factory=dict)
    duplicate_stats: DuplicateStats = field(default_factory=DuplicateStats)
    confidence_stats: ConfidenceStats = field(default_factory=ConfidenceStats)
    prospect_readiness: ProspectReadiness = field(default_factory=ProspectReadiness)
    category_proposals: List[CategoryMappingResult] = field(default_factory=list)
    unassigned_count: int = 0
    ambiguous_count: int = 0
    unmapped_categories_present: List[Tuple[str, str, int]] = field(default_factory=list)

    snapshot_reused: bool = False
    bbox_filter_validated: bool = False


# ---------------------------------------------------------------------------
# Value validation helpers
# ---------------------------------------------------------------------------


def _has_non_empty_value(arr: Any) -> bool:
    """Check if a list/array contains at least one non-empty string value."""
    if arr is None:
        return False
    try:
        items = list(arr)
    except TypeError:
        return False
    for item in items:
        if item is None:
            continue
        s = str(item).strip()
        if s:
            return True
    return False


def _address_has_components(addresses: Any) -> bool:
    """True if at least one address struct has a non-empty component."""
    if addresses is None:
        return False
    try:
        items = list(addresses)
    except TypeError:
        return False
    for item in items:
        if item is None:
            continue
        if isinstance(item, dict):
            for v in item.values():
                if v is None:
                    continue
                if str(v).strip():
                    return True
        else:
            for attr in ("freeform", "locality", "postcode", "region", "country"):
                v = getattr(item, attr, None)
                if v is None:
                    continue
                if str(v).strip():
                    return True
    return False


# ---------------------------------------------------------------------------
# Snapshot management
# ---------------------------------------------------------------------------


def _snapshot_dir() -> str:
    return SNAPSHOT_DIR


def _snapshot_path(release: str, bbox_hash: str) -> str:
    return os.path.join(SNAPSHOT_DIR, f"overture_{release}_{bbox_hash}.parquet")


def _bbox_hash(lon_min: float, lon_max: float, lat_min: float, lat_max: float) -> str:
    h = hashlib.sha256()
    h.update(f"{lon_min:.6f},{lon_max:.6f},{lat_min:.6f},{lat_max:.6f}".encode())
    return h.hexdigest()[:12]


def _snapshot_metadata_path(snapshot_path: str) -> str:
    return snapshot_path.replace(".parquet", ".meta.json")


def _snapshot_exists_and_matches(
    release: str,
    bbox_lon_min: float,
    bbox_lon_max: float,
    bbox_lat_min: float,
    bbox_lat_max: float,
) -> Optional[str]:
    """Return snapshot path if a valid matching snapshot exists, else None."""
    bh = _bbox_hash(bbox_lon_min, bbox_lon_max, bbox_lat_min, bbox_lat_max)
    path = _snapshot_path(release, bh)
    meta_path = _snapshot_metadata_path(path)
    if not os.path.exists(path) or not os.path.exists(meta_path):
        return None
    try:
        with open(meta_path, "r") as f:
            meta = json.load(f)
        if (
            meta.get("release") == release
            and meta.get("bbox_lon_min") == bbox_lon_min
            and meta.get("bbox_lon_max") == bbox_lon_max
            and meta.get("bbox_lat_min") == bbox_lat_min
            and meta.get("bbox_lat_max") == bbox_lat_max
        ):
            return path
    except (json.JSONDecodeError, OSError):
        pass
    return None


def _save_snapshot_metadata(
    snapshot_path: str,
    release: str,
    bbox_lon_min: float,
    bbox_lon_max: float,
    bbox_lat_min: float,
    bbox_lat_max: float,
    record_count: int,
    file_size: int,
    duckdb_version: str,
    httpfs_loaded: bool,
    spatial_loaded: bool,
    extraction_time_seconds: float,
) -> None:
    meta = {
        "release": release,
        "bbox_lon_min": bbox_lon_min,
        "bbox_lon_max": bbox_lon_max,
        "bbox_lat_min": bbox_lat_min,
        "bbox_lat_max": bbox_lat_max,
        "record_count": record_count,
        "file_size": file_size,
        "duckdb_version": duckdb_version,
        "httpfs_loaded": httpfs_loaded,
        "spatial_loaded": spatial_loaded,
        "extraction_time_seconds": extraction_time_seconds,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    meta_path = _snapshot_metadata_path(snapshot_path)
    with open(meta_path, "w") as f:
        json.dump(meta, f, indent=2)


def _verify_local_parquet(snapshot_path: str) -> Optional[int]:
    """Return row count of a local parquet file, or None if unreadable."""
    try:
        con = duckdb.connect()
        try:
            return con.execute(
                f"SELECT count(*) FROM read_parquet('{snapshot_path}')"
            ).fetchone()[0]
        finally:
            con.close()
    except Exception as exc:
        logger.warning("Could not verify local parquet %s: %s", snapshot_path, exc)
        return None


def snapshot_overture_places(
    release: str = OVERTURE_RELEASE,
    bbox_lon_min: float = PUNE_BBOX_LON_MIN,
    bbox_lon_max: float = PUNE_BBOX_LON_MAX,
    bbox_lat_min: float = PUNE_BBOX_LAT_MIN,
    bbox_lat_max: float = PUNE_BBOX_LAT_MAX,
    force_refresh: bool = False,
) -> Tuple[str, SnapshotInfo]:
    """
    Materialize the Overture Places extract for the Pune bounding box to a
    local Parquet file, reusing an existing valid snapshot when possible.

    Returns (snapshot_path, SnapshotInfo).
    """
    os.makedirs(SNAPSHOT_DIR, exist_ok=True)

    existing = _snapshot_exists_and_matches(
        release, bbox_lon_min, bbox_lon_max, bbox_lat_min, bbox_lat_max
    )
    reused = False

    if existing and not force_refresh:
        logger.info("Reusing existing snapshot: %s", existing)
        meta_path = _snapshot_metadata_path(existing)
        with open(meta_path, "r") as f:
            meta = json.load(f)
        info = SnapshotInfo(
            release=meta["release"],
            query_timestamp=meta.get("created_at", ""),
            source_url=OVERTURE_PLACES_URL,
            snapshot_path=existing,
            snapshot_size_bytes=meta["file_size"],
            bbox_lon_min=meta["bbox_lon_min"],
            bbox_lon_max=meta["bbox_lon_max"],
            bbox_lat_min=meta["bbox_lat_min"],
            bbox_lat_max=meta["bbox_lat_max"],
            record_count=meta["record_count"],
            duckdb_version=meta.get("duckdb_version", ""),
            httpfs_loaded=meta.get("httpfs_loaded", False),
            spatial_loaded=meta.get("spatial_loaded", False),
            extraction_time_seconds=meta.get("extraction_time_seconds", 0.0),
            reused=True,
        )
        return existing, info

    # No valid metadata-backed snapshot. If the parquet file exists without
    # metadata (e.g. from an earlier run), verify it locally and reuse it
    # instead of re-downloading.
    bh = _bbox_hash(bbox_lon_min, bbox_lon_max, bbox_lat_min, bbox_lat_max)
    snapshot_path = _snapshot_path(release, bh)
    if os.path.exists(snapshot_path) and not force_refresh:
        row_count = _verify_local_parquet(snapshot_path)
        if row_count is not None and row_count > 0:
            logger.info(
                "Reusing existing parquet snapshot without metadata: %s (%d rows)",
                snapshot_path, row_count,
            )
            file_size = os.path.getsize(snapshot_path)
            con = duckdb.connect()
            try:
                duckdb_version = str(con.execute("SELECT version()").fetchone()[0])
            finally:
                con.close()
            _save_snapshot_metadata(
                snapshot_path, release, bbox_lon_min, bbox_lon_max,
                bbox_lat_min, bbox_lat_max, row_count, file_size,
                duckdb_version, False, False, 0.0,
            )
            info = SnapshotInfo(
                release=release,
                query_timestamp=datetime.now(timezone.utc).isoformat(),
                source_url=OVERTURE_PLACES_URL,
                snapshot_path=snapshot_path,
                snapshot_size_bytes=file_size,
                bbox_lon_min=bbox_lon_min,
                bbox_lon_max=bbox_lon_max,
                bbox_lat_min=bbox_lat_min,
                bbox_lat_max=bbox_lat_max,
                record_count=row_count,
                duckdb_version=duckdb_version,
                httpfs_loaded=False,
                spatial_loaded=False,
                extraction_time_seconds=0.0,
                reused=True,
            )
            return snapshot_path, info

    # Fresh extraction from S3 (happens at most once per release+bbox).
    t0 = time.time()
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("LOAD httpfs")
    con.execute("SET s3_region='us-west-2'")
    con.execute("SET allow_asterisks_in_http_paths = true")

    try:
        snapshot_path = _snapshot_path(release, bh)

        bbox_filter = (
            f"bbox.xmin BETWEEN {bbox_lon_min} AND {bbox_lon_max} "
            f"AND bbox.ymin BETWEEN {bbox_lat_min} AND {bbox_lat_max}"
        )

        logger.info("Extracting Overture Places extract to %s", snapshot_path)
        # SELECT * retains the full original record (raw data) for later import.
        con.execute(
            f"""
            COPY (
                SELECT *
                FROM read_parquet('{OVERTURE_PLACES_URL}')
                WHERE {bbox_filter}
            ) TO '{snapshot_path}' (FORMAT PARQUET)
            """
        )

        record_count = con.execute(
            f"SELECT count(*) FROM read_parquet('{snapshot_path}')"
        ).fetchone()[0]

        file_size = os.path.getsize(snapshot_path)
        duckdb_version = con.execute("SELECT version()").fetchone()[0]

        httpfs_loaded = bool(
            con.execute(
                "SELECT extension_version FROM duckdb_extensions() WHERE extension_name='httpfs'"
            ).fetchone()
        )
        spatial_loaded = bool(
            con.execute(
                "SELECT extension_version FROM duckdb_extensions() WHERE extension_name='spatial'"
            ).fetchone()
        )

        t1 = time.time()

        info = SnapshotInfo(
            release=release,
            query_timestamp=datetime.now(timezone.utc).isoformat(),
            source_url=OVERTURE_PLACES_URL,
            snapshot_path=snapshot_path,
            snapshot_size_bytes=file_size,
            bbox_lon_min=bbox_lon_min,
            bbox_lon_max=bbox_lon_max,
            bbox_lat_min=bbox_lat_min,
            bbox_lat_max=bbox_lat_max,
            record_count=record_count,
            duckdb_version=str(duckdb_version),
            httpfs_loaded=httpfs_loaded,
            spatial_loaded=spatial_loaded,
            extraction_time_seconds=t1 - t0,
            reused=False,
        )

        _save_snapshot_metadata(
            snapshot_path,
            release,
            bbox_lon_min,
            bbox_lon_max,
            bbox_lat_min,
            bbox_lat_max,
            record_count,
            file_size,
            str(duckdb_version),
            httpfs_loaded,
            spatial_loaded,
            t1 - t0,
        )

        logger.info(
            "Snapshot saved: %s (%d records, %d bytes, %.1fs)",
            snapshot_path, record_count, file_size, t1 - t0,
        )
        return snapshot_path, info

    finally:
        con.close()


# ---------------------------------------------------------------------------
# Geographic classification (4-way, no centre-point assignment)
# ---------------------------------------------------------------------------


def _box_contains(box: Tuple[float, float, float, float], lat: float, lon: float) -> bool:
    mlat, mlon, xlat, xlon = box
    return mlat <= lat <= xlat and mlon <= lon <= xlon


def _deep_inside(
    box: Tuple[float, float, float, float], lat: float, lon: float, margin: float
) -> bool:
    mlat, mlon, xlat, xlon = box
    return (
        mlat + margin <= lat <= xlat - margin
        and mlon + margin <= lon <= xlon - margin
    )


def _classify_locality_detailed(
    lat: Optional[float], lon: Optional[float]
) -> LocalityAssignment:
    """
    Classify a point into a locality using documented approximate boundaries.

    Returns a LocalityAssignment with one of:
      * "strong"       - inside one box, well clear of its edges
      * "approximate"  - inside one box but within the edge margin
      * "ambiguous"    - inside multiple boxes
      * "unassigned"   - inside no box

    Centre-point proximity is deliberately NOT used to assign records outside
    the boundaries (Phase 2.2.5 restriction).
    """
    if lat is None or lon is None:
        return LocalityAssignment(None, "unassigned")

    matched = [
        name
        for name, box in LOCALITY_BOUNDING_BOXES.items()
        if _box_contains(box, lat, lon)
    ]

    if len(matched) == 0:
        return LocalityAssignment(None, "unassigned")
    if len(matched) > 1:
        return LocalityAssignment(None, "ambiguous", matched)

    loc = matched[0]
    kind = (
        "strong"
        if _deep_inside(LOCALITY_BOUNDING_BOXES[loc], lat, lon, LOCALITY_EDGE_MARGIN_DEG)
        else "approximate"
    )
    return LocalityAssignment(loc, kind, [loc])


# Legacy helper kept for backward compatibility with existing tests.
def _classify_locality_by_point(
    lat: Optional[float], lon: Optional[float]
) -> Optional[Tuple[str, str, str]]:
    if lat is None or lon is None:
        return None
    for name, (mlat, mlon, xlat, xlon) in LOCALITY_BOUNDING_BOXES.items():
        if mlat <= lat <= xlat and mlon <= lon <= xlon:
            return name, "medium", "bounding_box"
    return None


def _extract_geometry_coords_local(geometry: Any) -> Optional[Tuple[float, float]]:
    """Parse a WKT POINT string into (lat, lon). Kept for legacy tests."""
    if geometry is None:
        return None
    try:
        wkt = str(geometry)
    except Exception:
        return None
    wkt = wkt.strip()
    if not wkt.upper().startswith("POINT"):
        return None
    start = wkt.find("(")
    end = wkt.rfind(")")
    if start < 0 or end < 0:
        return None
    inner = wkt[start + 1:end].strip()
    parts = inner.split()
    if len(parts) < 2:
        return None
    try:
        lon = float(parts[0])
        lat = float(parts[1])
        return lat, lon
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Validation against local snapshot
# ---------------------------------------------------------------------------


def validate_local_snapshot(
    snapshot_path: str,
    release: str = OVERTURE_RELEASE,
    bbox_lon_min: float = PUNE_BBOX_LON_MIN,
    bbox_lon_max: float = PUNE_BBOX_LON_MAX,
    bbox_lat_min: float = PUNE_BBOX_LAT_MIN,
    bbox_lat_max: float = PUNE_BBOX_LAT_MAX,
) -> SnapshotValidationResult:
    """
    Run all validation checks against a local Overture Parquet snapshot.
    No S3 access is required.
    """
    result = SnapshotValidationResult()
    result.release = release
    result.query_timestamp = datetime.now(timezone.utc).isoformat()
    result.source_url = snapshot_path
    result.snapshot_path = snapshot_path
    result.snapshot_size_bytes = os.path.getsize(snapshot_path)
    result.bbox_lon_min = bbox_lon_min
    result.bbox_lon_max = bbox_lon_max
    result.bbox_lat_min = bbox_lat_min
    result.bbox_lat_max = bbox_lat_max

    con = duckdb.connect()
    con.execute("LOAD spatial")  # needed for ST_X / ST_Y on geometry
    try:
        result.duckdb_version = str(con.execute("SELECT version()").fetchone()[0])
    except Exception:
        result.duckdb_version = "unknown"

    bbox_filter = (
        f"bbox.xmin BETWEEN {bbox_lon_min} AND {bbox_lon_max} "
        f"AND bbox.ymin BETWEEN {bbox_lat_min} AND {bbox_lat_max}"
    )
    url = snapshot_path

    # ---- 1. Total record count ----
    t0 = time.time()
    result.total_records = con.execute(
        f"SELECT count(*) FROM read_parquet('{url}') WHERE {bbox_filter}"
    ).fetchone()[0]
    logger.info("Total records: %d", result.total_records)

    # ---- 2. Contact information quality (exact non-empty values) ----
    _validate_contact_quality_local(con, result, url, bbox_filter)

    # ---- 3-7. Per-record pass: geography, contacts, prospect readiness,
    #           exact duplicates, category support data ----
    _validate_records_local(con, result, url, bbox_filter)

    # ---- 8. Confidence score distribution ----
    _validate_confidence_local(con, result, url, bbox_filter)

    # ---- 9. Category mapping (evidence-based, actual taxonomy values) ----
    _validate_category_mappings_local(con, result, url, bbox_filter)

    result.local_validation_time_seconds = time.time() - t0
    result.bbox_filter_validated = True

    return result


def _validate_contact_quality_local(
    con: duckdb.DuckDBPyConnection, result: SnapshotValidationResult, url: str, bbox_filter: str
) -> None:
    row = con.execute(
        f"""
        SELECT
            count(*) AS total,
            count(*) FILTER (
                length(phones) > 0 AND
                EXISTS (SELECT 1 FROM unnest(phones) AS p WHERE trim(p) <> '')
            ) AS phones_non_empty,
            count(*) FILTER (
                length(websites) > 0 AND
                EXISTS (SELECT 1 FROM unnest(websites) AS w WHERE trim(w) <> '')
            ) AS websites_non_empty,
            count(*) FILTER (
                length(emails) > 0 AND
                EXISTS (SELECT 1 FROM unnest(emails) AS e WHERE trim(e) <> '')
            ) AS emails_non_empty,
            count(*) FILTER (
                length(socials) > 0 AND
                EXISTS (SELECT 1 FROM unnest(socials) AS s WHERE trim(s) <> '')
            ) AS socials_non_empty,
            count(*) FILTER (
                length(addresses) > 0 AND
                EXISTS (
                    SELECT 1 FROM unnest(addresses) AS a
                    WHERE trim(coalesce(a.freeform, '')) <> ''
                       OR trim(coalesce(a.locality, '')) <> ''
                       OR trim(coalesce(a.postcode, '')) <> ''
                       OR trim(coalesce(a.region, '')) <> ''
                       OR trim(coalesce(a.country, '')) <> '')
            ) AS addresses_with_components,
            count(*) FILTER (
                (length(phones) > 0 AND EXISTS (SELECT 1 FROM unnest(phones) AS p WHERE trim(p) <> ''))
                OR (length(websites) > 0 AND EXISTS (SELECT 1 FROM unnest(websites) AS w WHERE trim(w) <> ''))
                OR (length(emails) > 0 AND EXISTS (SELECT 1 FROM unnest(emails) AS e WHERE trim(e) <> ''))
                OR (length(socials) > 0 AND EXISTS (SELECT 1 FROM unnest(socials) AS s WHERE trim(s) <> ''))
            ) AS any_contact
        FROM read_parquet('{url}')
        WHERE {bbox_filter}
        """
    ).fetchone()

    cq = result.contact_quality
    cq.total_records = row[0]
    cq.phones_non_empty = row[1]
    cq.websites_non_empty = row[2]
    cq.emails_non_empty = row[3]
    cq.socials_non_empty = row[4]
    cq.addresses_with_components = row[5]
    cq.any_contact = row[6]


def _validate_records_local(
    con: duckdb.DuckDBPyConnection, result: SnapshotValidationResult, url: str, bbox_filter: str
) -> None:
    """Single per-record pass: geography, contacts, duplicates, readiness."""
    rows = con.execute(
        f"""
        SELECT
            id,
            names.primary AS name,
            ST_X(geometry) AS lon,
            ST_Y(geometry) AS lat,
            confidence,
            addresses,
            phones,
            websites,
            emails,
            socials,
            basic_category,
            taxonomy.primary AS taxonomy_primary
        FROM read_parquet('{url}')
        WHERE {bbox_filter}
        """
    ).fetchall()

    # Distinct GERS IDs (duplicate GERS analysis)
    distinct_gers = con.execute(
        f"SELECT count(DISTINCT id) FROM read_parquet('{url}') WHERE {bbox_filter}"
    ).fetchone()[0]
    result.duplicate_stats.distinct_gers_ids = distinct_gers

    locality_stats: Dict[str, LocalityStats] = {
        name: LocalityStats(locality=name) for name in LOCALITY_BOUNDING_BOXES
    }

    norm_key_to_records: Dict[str, List[Dict[str, Any]]] = {}
    name_to_count: Dict[str, int] = {}

    identifiable = 0
    contactable = 0
    high_priority = 0
    unassigned = 0
    ambiguous = 0
    hp_candidates: List[str] = []

    for row in rows:
        (
            oid, name, lon, lat, conf, addresses, phones, websites,
            emails, socials, basic_cat, tax_primary,
        ) = row

        # --- geography ---
        assignment = _classify_locality_detailed(lat, lon)
        if assignment.assignment == "unassigned":
            unassigned += 1
        elif assignment.assignment == "ambiguous":
            ambiguous += 1
            for loc in assignment.matched_localities:
                if loc in locality_stats:
                    locality_stats[loc].ambiguous_involvement += 1
        else:
            stats = locality_stats[assignment.locality]
            stats.total_places += 1
            if assignment.assignment == "strong":
                stats.strong_assignments += 1
            else:
                stats.approximate_assignments += 1

        # --- identity / contact ---
        has_name = bool(name and str(name).strip())
        has_location = lat is not None and lon is not None
        is_identifiable = has_name and has_location
        has_contact = _has_contact(phones, websites, emails, socials)

        if is_identifiable:
            identifiable += 1
        if is_identifiable and has_contact:
            contactable += 1

        if assignment.locality is not None:
            stats = locality_stats[assignment.locality]
            if has_name:
                stats.named_places += 1
            if has_location:
                stats.valid_coordinates += 1
            if _address_has_components(addresses):
                stats.valid_addresses += 1
            if _has_non_empty_value(phones):
                stats.valid_phones += 1
            if _has_non_empty_value(websites):
                stats.valid_websites += 1

            if conf is None:
                stats.confidence_missing += 1
            elif conf >= 0.90:
                stats.confidence_high += 1
            elif conf >= 0.70:
                stats.confidence_medium += 1
            elif conf >= 0.50:
                stats.confidence_low += 1
            else:
                stats.confidence_very_low += 1

        # --- duplicate keys ---
        norm_key = _build_norm_key(name, addresses, phones)
        norm_key_to_records.setdefault(norm_key, []).append(
            {
                "id": oid,
                "name": name,
                "locality": assignment.locality,
                "assignment": assignment.assignment,
                "lat": lat,
                "lon": lon,
                "confidence": conf,
                "address_freeform": _address_freeform(addresses),
                "phone": _first_value(phones),
            }
        )
        if has_name:
            nm = _normalize(name)
            name_to_count[nm] = name_to_count.get(nm, 0) + 1

        # Collect high-priority candidates (identifiable + contactable +
        # conf >= 0.70 + single locality). Exact-duplicate exclusion is
        # applied in a second pass after the full duplicate map is built,
        # so the result is not dependent on record processing order.
        if is_identifiable and has_contact:
            if conf is not None and conf >= 0.70:
                if assignment.assignment in ("strong", "approximate"):
                    hp_candidates.append(norm_key)

    result.locality_stats = locality_stats
    result.unassigned_count = unassigned
    result.ambiguous_count = ambiguous

    # duplicate stats
    ds = result.duplicate_stats
    ds.total_raw_records = result.total_records
    exact_groups = 0
    exact_records = 0
    for key, recs in norm_key_to_records.items():
        if len(recs) > 1:
            exact_groups += 1
            exact_records += len(recs)
    ds.exact_duplicate_groups = exact_groups
    ds.exact_duplicate_records = exact_records
    ds.near_duplicate_groups = sum(1 for c in name_to_count.values() if c > 1)

    # High-priority: contactable + conf>=0.70 + single locality + not part
    # of a confirmed exact duplicate group (group size == 1).
    high_priority = sum(
        1 for k in hp_candidates if len(norm_key_to_records[k]) == 1
    )

    pr = result.prospect_readiness
    pr.identifiable = identifiable
    pr.contactable = contactable
    pr.high_priority = high_priority

    # Save duplicate candidates for review
    _save_duplicate_candidates(norm_key_to_records)

    logger.info(
        "Records: identifiable=%d contactable=%d high_priority=%d "
        "unassigned=%d ambiguous=%d exact_dup_groups=%d exact_dup_records=%d "
        "near_dup_groups=%d",
        identifiable, contactable, high_priority, unassigned, ambiguous,
        exact_groups, exact_records, ds.near_duplicate_groups,
    )


def _build_norm_key(name: Any, addresses: Any, phones: Any) -> str:
    n = _normalize(name or "")
    af = _address_freeform(addresses)
    ph = _first_value(phones)
    return f"{n}|{_normalize(af)}|{_normalize(ph)}"


def _address_freeform(addresses: Any) -> str:
    if not addresses:
        return ""
    try:
        items = list(addresses)
    except TypeError:
        return ""
    if not items:
        return ""
    a0 = items[0]
    if isinstance(a0, dict):
        v = a0.get("freeform")
    else:
        v = getattr(a0, "freeform", None)
    return v if v is not None else ""


def _first_value(arr: Any) -> str:
    if not arr:
        return ""
    try:
        first = list(arr)[0]
    except TypeError:
        return ""
    return first if first is not None else ""


def _has_contact(phones, websites, emails, socials) -> bool:
    """True if at least one contact method has a non-empty value."""
    return (
        _has_non_empty_value(phones)
        or _has_non_empty_value(websites)
        or _has_non_empty_value(emails)
        or _has_non_empty_value(socials)
    )


def _save_duplicate_candidates(
    norm_key_to_records: Dict[str, List[Dict[str, Any]]],
) -> None:
    """Write exact-duplicate candidate records to a CSV for review."""
    candidates = [
        rec
        for recs in norm_key_to_records.values()
        if len(recs) > 1
        for rec in recs
    ]
    if not candidates:
        return
    os.makedirs(SNAPSHOT_DIR, exist_ok=True)
    path = os.path.join(SNAPSHOT_DIR, "duplicate_candidates.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "name", "locality", "assignment", "lat", "lon",
                "confidence", "address_freeform", "phone",
            ],
        )
        writer.writeheader()
        for rec in candidates:
            writer.writerow(rec)
    logger.info("Saved %d duplicate candidate records to %s", len(candidates), path)


def _validate_confidence_local(
    con: duckdb.DuckDBPyConnection, result: SnapshotValidationResult, url: str, bbox_filter: str
) -> None:
    rows = con.execute(
        f"""
        SELECT
            count(*) FILTER (confidence IS NULL OR confidence < 0) AS missing,
            count(*) FILTER (confidence >= 0.90) AS high,
            count(*) FILTER (confidence >= 0.70 AND confidence < 0.90) AS medium,
            count(*) FILTER (confidence >= 0.50 AND confidence < 0.70) AS low,
            count(*) FILTER (confidence < 0.50) AS very_low
        FROM read_parquet('{url}')
        WHERE {bbox_filter}
        """
    ).fetchone()

    cs = result.confidence_stats
    cs.missing = rows[0]
    cs.high = rows[1]
    cs.medium = rows[2]
    cs.low = rows[3]
    cs.very_low = rows[4]


def _validate_category_mappings_local(
    con: duckdb.DuckDBPyConnection, result: SnapshotValidationResult, url: str, bbox_filter: str
) -> None:
    """Evidence-based category mapping using actual taxonomy.values."""
    bc_counts = con.execute(
        f"""
        SELECT basic_category, count(*)
        FROM read_parquet('{url}')
        WHERE {bbox_filter}
        GROUP BY basic_category
        """
    ).fetchall()
    tp_counts = con.execute(
        f"""
        SELECT taxonomy.primary, count(*)
        FROM read_parquet('{url}')
        WHERE {bbox_filter} AND taxonomy.primary IS NOT NULL
        GROUP BY taxonomy.primary
        """
    ).fetchall()
    bc_map = {row[0]: row[1] for row in bc_counts}
    tp_map = {row[0]: row[1] for row in tp_counts}

    all_basic = set(bc_map)
    all_tax = set(tp_map)
    covered = set()

    proposals: List[CategoryMappingResult] = []
    for project_category, mappings in CATEGORY_OVERTURE.items():
        for (
            ov_cat,
            source_field,
            ov_path,
            proj_cat,
            conf,
            notes,
        ) in mappings:
            if proj_cat != project_category:
                continue
            covered.add(ov_cat)
            if source_field == "taxonomy.primary":
                count = tp_map.get(ov_cat, 0)
                other = bc_map.get(ov_cat, 0)
            else:
                count = bc_map.get(ov_cat, 0)
                other = tp_map.get(ov_cat, 0)
            proposals.append(
                CategoryMappingResult(
                    overture_category=ov_cat,
                    source_field=source_field,
                    overture_taxonomy_path=ov_path,
                    project_category=proj_cat,
                    matching_records=count,
                    other_field_records=other,
                    mapping_confidence=conf,
                    notes=notes,
                )
            )

    # Unmapped categories present in the extract (useful local businesses not
    # in the 15 project categories). Report the largest ones.
    unmapped_present: List[Tuple[str, str, int]] = []
    for v in all_tax:
        if v not in covered:
            unmapped_present.append(("taxonomy.primary", v, tp_map[v]))
    for v in all_basic:
        if v not in covered:
            unmapped_present.append(("basic_category", v, bc_map[v]))
    unmapped_present.sort(key=lambda x: -x[2])
    result.unmapped_categories_present = unmapped_present[:40]

    result.category_proposals = proposals


# ---------------------------------------------------------------------------
# Pipeline: snapshot + validation + reports
# ---------------------------------------------------------------------------


def _measure_remote_extraction_time(
    bbox_lon_min: float = PUNE_BBOX_LON_MIN,
    bbox_lon_max: float = PUNE_BBOX_LON_MAX,
    bbox_lat_min: float = PUNE_BBOX_LAT_MIN,
    bbox_lat_max: float = PUNE_BBOX_LAT_MAX,
) -> float:
    """
    Measure remote (S3) extraction time by extracting to a temporary Parquet
    file in /tmp/opencode. The temporary file is deleted afterwards and the
    valid local snapshot is never overwritten. Returns seconds.
    """
    tmp_path = os.path.join("/tmp/opencode", f"overture_remote_{_bbox_hash(bbox_lon_min,bbox_lon_max,bbox_lat_min,bbox_lat_max)}.parquet")
    bbox_filter = (
        f"bbox.xmin BETWEEN {bbox_lon_min} AND {bbox_lon_max} "
        f"AND bbox.ymin BETWEEN {bbox_lat_min} AND {bbox_lat_max}"
    )
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("LOAD httpfs")
    con.execute("SET s3_region='us-west-2'")
    con.execute("SET allow_asterisks_in_http_paths = true")
    try:
        t0 = time.time()
        con.execute(
            f"""
            COPY (
                SELECT *
                FROM read_parquet('{OVERTURE_PLACES_URL}')
                WHERE {bbox_filter}
            ) TO '{tmp_path}' (FORMAT PARQUET)
            """
        )
        t1 = time.time()
        return t1 - t0
    finally:
        con.close()
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass


def run_phase225_pipeline(
    force_refresh: bool = False, measure_remote: bool = True
) -> SnapshotValidationResult:
    """
    Run the full Phase 2.2.5 pipeline:
      1. Ensure/refresh the local snapshot (reused when valid).
      2. Measure remote extraction time (fresh S3 extraction to temp, optional).
      3. Validate against the local snapshot (measured, peak memory tracked).
      4. Write the machine-readable JSON report and duplicate-candidate CSV.

    Returns the SnapshotValidationResult.
    """
    # 1. Snapshot (reuse when valid)
    snapshot_path, info = snapshot_overture_places(
        release=OVERTURE_RELEASE,
        bbox_lon_min=PUNE_BBOX_LON_MIN,
        bbox_lon_max=PUNE_BBOX_LON_MAX,
        bbox_lat_min=PUNE_BBOX_LAT_MIN,
        bbox_lat_max=PUNE_BBOX_LAT_MAX,
        force_refresh=force_refresh,
    )

    # 2. Remote extraction time (informational; snapshot is reused when valid)
    remote_time = 0.0
    if measure_remote:
        logger.info("Measuring remote S3 extraction time (to temp file)...")
        remote_time = _measure_remote_extraction_time(
            PUNE_BBOX_LON_MIN, PUNE_BBOX_LON_MAX,
            PUNE_BBOX_LAT_MIN, PUNE_BBOX_LAT_MAX,
        )
        logger.info("Remote extraction time: %.1fs", remote_time)

    # 3. Local validation (measured, peak memory tracked)
    mem_before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    t1 = time.time()
    result = validate_local_snapshot(
        snapshot_path,
        release=OVERTURE_RELEASE,
        bbox_lon_min=PUNE_BBOX_LON_MIN,
        bbox_lon_max=PUNE_BBOX_LON_MAX,
        bbox_lat_min=PUNE_BBOX_LAT_MIN,
        bbox_lat_max=PUNE_BBOX_LAT_MAX,
    )
    result.local_validation_time_seconds = time.time() - t1
    mem_after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    result.peak_memory_kb = float(mem_after)
    result.remote_extraction_time_seconds = remote_time
    result.snapshot_reused = info.reused

    # 4. Reports
    _write_json_report(result, info)
    _write_locality_report(result)

    return result


def _to_dict(obj: Any) -> Any:
    if isinstance(obj, list):
        return [_to_dict(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _to_dict(v) for k, v in obj.items()}
    if hasattr(obj, "__dataclass_fields__"):
        return {k: _to_dict(getattr(obj, k)) for k in obj.__dataclass_fields__}
    return obj


def _write_json_report(result: SnapshotValidationResult, info: SnapshotInfo) -> None:
    os.makedirs(SNAPSHOT_DIR, exist_ok=True)
    path = os.path.join(SNAPSHOT_DIR, "validation_report.json")
    report = {
        "phase": "2.2.5",
        "release": result.release,
        "query_timestamp": result.query_timestamp,
        "source_url": result.source_url,
        "snapshot": {
            "path": info.snapshot_path,
            "size_bytes": info.snapshot_size_bytes,
            "record_count": info.record_count,
            "release": info.release,
            "bbox": {
                "lon_min": info.bbox_lon_min,
                "lon_max": info.bbox_lon_max,
                "lat_min": info.bbox_lat_min,
                "lat_max": info.bbox_lat_max,
            },
            "reused": info.reused,
            "duckdb_version": info.duckdb_version,
        },
        "measurement": {
            "remote_extraction_time_seconds": result.remote_extraction_time_seconds,
            "local_validation_time_seconds": result.local_validation_time_seconds,
            "peak_memory_kb": result.peak_memory_kb,
            "snapshot_reused": result.snapshot_reused,
        },
        "total_records": result.total_records,
        "contact_quality": _to_dict(result.contact_quality),
        "locality_stats": {
            k: _to_dict(v) for k, v in result.locality_stats.items()
        },
        "unassigned_count": result.unassigned_count,
        "ambiguous_count": result.ambiguous_count,
        "duplicate_stats": _to_dict(result.duplicate_stats),
        "confidence_stats": _to_dict(result.confidence_stats),
        "prospect_readiness": _to_dict(result.prospect_readiness),
        "category_mapping": [
            _to_dict(p) for p in result.category_proposals
        ],
        "unmapped_categories_present": result.unmapped_categories_present,
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    logger.info("Wrote machine-readable validation report to %s", path)


def _write_locality_report(result: SnapshotValidationResult) -> None:
    os.makedirs(SNAPSHOT_DIR, exist_ok=True)
    path = os.path.join(SNAPSHOT_DIR, "locality_statistics.json")
    data = {
        "release": result.release,
        "query_timestamp": result.query_timestamp,
        "boundary_margin_deg": LOCALITY_EDGE_MARGIN_DEG,
        "note": "strong = deep inside documented box; approximate = inside box within edge margin; "
                "ambiguous = inside multiple boxes; unassigned = inside no box (centre proximity not used)",
        "localities": {
            k: _to_dict(v) for k, v in result.locality_stats.items()
        },
        "totals": {
            "unassigned": result.unassigned_count,
            "ambiguous": result.ambiguous_count,
            "assigned_single": sum(v.total_places for v in result.locality_stats.values()),
        },
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    logger.info("Wrote locality statistics to %s", path)


def print_validation_report(result: SnapshotValidationResult) -> None:
    print("\n" + "=" * 72)
    print("PHASE 2.2.5 — OVERTURE LOCAL SNAPSHOT VALIDATION")
    print("=" * 72)
    print(f"Release           : {result.release}")
    print(f"Snapshot reused   : {result.snapshot_reused}")
    print(f"Snapshot path     : {result.snapshot_path}")
    print(f"Snapshot size     : {result.snapshot_size_bytes:,} bytes")
    print(f"Remote extract    : {result.remote_extraction_time_seconds:.1f}s")
    print(f"Local validation  : {result.local_validation_time_seconds:.1f}s")
    print(f"Peak memory (RSS) : {result.peak_memory_kb:,.0f} KB")
    print(f"Bbox (lon/lat)    : {result.bbox_lon_min}-{result.bbox_lon_max} / "
          f"{result.bbox_lat_min}-{result.bbox_lat_max}")
    print()

    cq = result.contact_quality
    print("-" * 72)
    print("CONTACT INFORMATION QUALITY (exact non-empty values)")
    print("-" * 72)
    print(f"Total records          : {cq.total_records:,}")
    print(f"  Phones               : {cq.phones_non_empty:,} ({cq.phone_pct:.1f}%)")
    print(f"  Websites             : {cq.websites_non_empty:,} ({cq.website_pct:.1f}%)")
    print(f"  Emails               : {cq.emails_non_empty:,} ({cq.email_pct:.1f}%)")
    print(f"  Social profiles      : {cq.socials_non_empty:,} ({cq.social_pct:.1f}%)")
    print(f"  Addresses w/ comp.   : {cq.addresses_with_components:,} ({cq.address_pct:.1f}%)")
    print(f"  Any contact method   : {cq.any_contact:,} ({cq.any_contact_pct:.1f}%)")
    print()

    print("-" * 72)
    print("GEOGRAPHIC LOCALITY ASSIGNMENT (documented boxes, no centre fallback)")
    print("-" * 72)
    print(f"Margin for strong/approx split: {LOCALITY_EDGE_MARGIN_DEG} deg (~220 m)")
    for loc, stats in sorted(result.locality_stats.items()):
        print(f"\n  {loc}:")
        print(f"    Total assigned       : {stats.total_places:,}")
        print(f"      strong             : {stats.strong_assignments:,}")
        print(f"      approximate        : {stats.approximate_assignments:,}")
        print(f"    Named                : {stats.named_places:,}")
        print(f"    Valid coordinates    : {stats.valid_coordinates:,}")
        print(f"    Valid addresses      : {stats.valid_addresses:,}")
        print(f"    Valid phones         : {stats.valid_phones:,}")
        print(f"    Valid websites       : {stats.valid_websites:,}")
        print(f"    Conf >=0.90          : {stats.confidence_high:,}")
        print(f"    Conf 0.70-0.89       : {stats.confidence_medium:,}")
        print(f"    Conf 0.50-0.69       : {stats.confidence_low:,}")
        print(f"    Conf <0.50           : {stats.confidence_very_low:,}")
        print(f"    Conf missing         : {stats.confidence_missing:,}")
        print(f"    Ambiguous involvement: {stats.ambiguous_involvement:,}")
    print(f"\n  Unassigned (outside all boxes): {result.unassigned_count:,}")
    print(f"  Ambiguous (multiple boxes):     {result.ambiguous_count:,}")
    print()

    ds = result.duplicate_stats
    print("-" * 72)
    print("DUPLICATE ANALYSIS")
    print("-" * 72)
    print(f"Total raw records          : {ds.total_raw_records:,}")
    print(f"Distinct GERS IDs          : {ds.distinct_gers_ids:,}")
    print(f"Duplicate GERS IDs         : {ds.duplicate_gers_ids:,} ({ds.duplicate_rate:.1f}%)")
    print(f"Exact duplicate groups     : {ds.exact_duplicate_groups:,}")
    print(f"Exact duplicate records    : {ds.exact_duplicate_records:,}")
    print(f"Near-duplicate groups      : {ds.near_duplicate_groups:,}")
    print()

    cs = result.confidence_stats
    print("-" * 72)
    print("CONFIDENCE SCORE DISTRIBUTION")
    print("-" * 72)
    print(f"High (>=0.90)     : {cs.high:,}")
    print(f"Medium (0.70-0.89): {cs.medium:,}")
    print(f"Low (0.50-0.69)   : {cs.low:,}")
    print(f"Very low (<0.50)  : {cs.very_low:,}")
    print(f"Missing/invalid   : {cs.missing:,}")
    print()

    print("-" * 72)
    print("CATEGORY MAPPING (evidence-based, actual taxonomy values)")
    print("-" * 72)
    for p in result.category_proposals:
        print(
            f"  {p.project_category:<24} <- {p.overture_category:<26} [{p.source_field}] "
            f"{p.matching_records:,} records ({p.mapping_confidence})"
        )
        print(f"    Path: {p.overture_taxonomy_path}")
        if p.notes:
            print(f"    {p.notes}")
    print()

    pr = result.prospect_readiness
    print("-" * 72)
    print("PROSPECT READINESS (discovery candidates, not verified active)")
    print("-" * 72)
    print(f"A. Identifiable (named + valid location): {pr.identifiable:,}")
    print(f"B. Contactable  (identifiable + contact): {pr.contactable:,}")
    print(f"C. High-priority (contactable + conf>=0.70 + no exact dup + single locality): {pr.high_priority:,}")
    print("=" * 72)
