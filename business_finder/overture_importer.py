"""
Overture Maps Places production importer (Phase 2.2.6).

Imports validated Overture records from the local Parquet snapshot into the
existing SQLite database without losing source provenance, corrupting
existing OSM records, or introducing duplicate businesses.

Key design decisions:
  * Reuses the existing local snapshot (no re-download unless integrity fails).
  * Imports only records assigned to the five target localities (strong or
    approximate assignment). Unassigned records stay in the Parquet snapshot.
  * Uses the Overture GERS ID (source_record_id) as the dedup key so each
    source record is independently identifiable; OSM and Overture records are
    never conflated, and distinct branches of the same brand are kept separate.
  * Idempotent, transactional, restartable. Dry-run mode available.
  * Original Overture taxonomy, confidence, contacts and addresses are
    preserved; operating status defaults to "unknown" (never invented).
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import duckdb

from .config import DEFAULT_LOCALITIES
from .geography import LOCALITY_BOUNDING_BOXES
from .models import BusinessRecord, _normalize
from .overture_category_mapping import CATEGORY_OVERTURE
from .overture_snapshot import (
    OVERTURE_RELEASE,
    OVERTURE_PLACES_URL,
    PUNE_BBOX_LAT_MAX,
    PUNE_BBOX_LAT_MIN,
    PUNE_BBOX_LON_MAX,
    PUNE_BBOX_LON_MIN,
    _classify_locality_detailed,
    _bbox_hash,
    _snapshot_exists_and_matches,
    _snapshot_path,
    _verify_local_parquet,
    SNAPSHOT_DIR,
)
from .storage import BusinessStore

logger = logging.getLogger("business_finder.overture_importer")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DEFAULT_SNAPSHOT_PATH = os.path.join(
    SNAPSHOT_DIR,
    f"overture_{OVERTURE_RELEASE}_{_bbox_hash(PUNE_BBOX_LON_MIN, PUNE_BBOX_LON_MAX, PUNE_BBOX_LAT_MIN, PUNE_BBOX_LAT_MAX)}.parquet",
)

TARGET_LOCALITIES = list(DEFAULT_LOCALITIES)

CONFIDENCE_BAND_ORDER = ["high", "medium", "low", "very_low", "missing"]


# ---------------------------------------------------------------------------
# Result dataclasses
# ---------------------------------------------------------------------------


@dataclass
class ImportAction:
    """Outcome for a single record during import."""

    gers_id: str
    name: str
    locality: Optional[str]
    assignment: str            # strong | approximate
    action: str                # inserted | updated | unchanged | skipped | rejected
    category: str
    mapped: bool
    confidence: Optional[float]
    confidence_band: str
    reason: str = ""


@dataclass
class OvertureImportResult:
    """Summary of an Overture import run."""

    release: str = OVERTURE_RELEASE
    snapshot_path: str = ""
    snapshot_record_count: int = 0
    dry_run: bool = False
    import_batch_id: str = ""

    # Scope
    considered_records: int = 0    # records within the Pune bbox
    assigned_records: int = 0      # strong + approximate (import candidates)
    unassigned_records: int = 0    # outside all locality boxes
    ambiguous_records: int = 0     # inside multiple boxes

    # Import outcome
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    imported_total: int = 0        # inserted + updated
    skipped: int = 0               # unassigned / not imported
    rejected: int = 0              # failed integrity / geometry

    # Timing
    snapshot_check_seconds: float = 0.0
    read_seconds: float = 0.0
    process_seconds: float = 0.0
    write_seconds: float = 0.0
    total_seconds: float = 0.0

    # Breakdowns (computed after write)
    by_locality: Dict[str, int] = field(default_factory=dict)
    by_assignment: Dict[str, int] = field(default_factory=dict)
    by_category: Dict[str, int] = field(default_factory=dict)
    by_confidence_band: Dict[str, int] = field(default_factory=dict)
    contact_availability: Dict[str, int] = field(default_factory=dict)
    unmapped_categories: List[Dict[str, Any]] = field(default_factory=list)
    duplicate_candidates: int = 0

    actions: List[ImportAction] = field(default_factory=list)

    @property
    def success(self) -> bool:
        return self.rejected == 0


# ---------------------------------------------------------------------------
# Snapshot integrity
# ---------------------------------------------------------------------------


def verify_snapshot_integrity(
    snapshot_path: str = DEFAULT_SNAPSHOT_PATH,
    release: str = OVERTURE_RELEASE,
) -> Tuple[bool, int, str]:
    """
    Verify the local snapshot is usable for import.

    Returns (is_valid, record_count, message). Does not re-download.
    """
    if not os.path.exists(snapshot_path):
        return False, 0, "Snapshot file not found: %s" % snapshot_path

    # Check metadata matches release + bbox
    bh = _bbox_hash(PUNE_BBOX_LON_MIN, PUNE_BBOX_LON_MAX, PUNE_BBOX_LAT_MIN, PUNE_BBOX_LAT_MAX)
    expected_path = _snapshot_path(release, bh)
    if os.path.abspath(snapshot_path) != os.path.abspath(expected_path):
        return False, 0, "Snapshot path does not match release/bbox: %s" % snapshot_path

    meta_path = snapshot_path.replace(".parquet", ".meta.json")
    if os.path.exists(meta_path):
        try:
            with open(meta_path, "r") as f:
                meta = json.load(f)
            if meta.get("release") != release:
                return False, 0, "Snapshot release mismatch: %s != %s" % (
                    meta.get("release"), release,
                )
            if meta.get("bbox_lon_min") != PUNE_BBOX_LON_MIN:
                return False, 0, "Snapshot bbox mismatch"
        except (json.JSONDecodeError, OSError):
            pass  # metadata unreadable; fall through to parquet verification

    record_count = _verify_local_parquet(snapshot_path)
    if record_count is None or record_count == 0:
        return False, 0, "Snapshot parquet unreadable or empty: %s" % snapshot_path

    return True, record_count, "Snapshot valid: %d records" % record_count


# ---------------------------------------------------------------------------
# Category mapping
# ---------------------------------------------------------------------------


def _confidence_rank(conf: str) -> int:
    try:
        return CONFIDENCE_BAND_ORDER.index(conf)
    except ValueError:
        return 99


def map_category(
    basic_category: Optional[str],
    taxonomy_primary: Optional[str],
) -> Tuple[str, bool, str, str]:
    """
    Map an Overture record to a project category using CATEGORY_OVERTURE.

    Returns (project_category, is_mapped, matched_overture_category,
             mapping_confidence).

    The original Overture values are preserved separately (in
    overture_basic_category / overture_taxonomy) regardless of the outcome.
    """
    best: Optional[Tuple[str, str, str, str, int]] = None  # (proj, ov_cat, conf, path, rank)
    for _proj_cat, mappings in CATEGORY_OVERTURE.items():
        for (
            ov_cat,
            source_field,
            _ov_path,
            proj_cat,
            map_conf,
            _notes,
        ) in mappings:
            match = False
            if source_field == "basic_category":
                match = basic_category is not None and basic_category == ov_cat
            elif source_field == "taxonomy.primary":
                match = taxonomy_primary is not None and taxonomy_primary == ov_cat
            if not match:
                continue
            cand = (proj_cat, ov_cat, map_conf, _ov_path,
                    _confidence_rank(map_conf))
            if best is None or cand[4] < best[4]:
                best = cand

    if best is None:
        return "Unmapped", False, "", ""
    return best[0], True, best[1], best[2]


# ---------------------------------------------------------------------------
# Data quality
# ---------------------------------------------------------------------------


def _has_non_empty_value(arr: Any) -> bool:
    if arr is None:
        return False
    try:
        items = list(arr)
    except TypeError:
        return False
    for item in items:
        if item is None:
            continue
        if str(item).strip():
            return True
    return False


def _address_has_components(addresses: Any) -> bool:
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
                if v is not None and str(v).strip():
                    return True
        else:
            for attr in ("freeform", "locality", "postcode", "region", "country"):
                v = getattr(item, attr, None)
                if v is not None and str(v).strip():
                    return True
    return False


def _confidence_band(conf: Optional[float]) -> str:
    if conf is None:
        return "missing"
    if conf >= 0.90:
        return "high"
    if conf >= 0.70:
        return "medium"
    if conf >= 0.50:
        return "low"
    return "very_low"


def _first_value(arr: Any) -> str:
    if not arr:
        return ""
    try:
        first = list(arr)[0]
    except TypeError:
        return ""
    return first if first is not None else ""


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


# ---------------------------------------------------------------------------
# Core import logic
# ---------------------------------------------------------------------------


def _read_snapshot_records(
    snapshot_path: str,
) -> List[Dict[str, Any]]:
    """Read all records from the local Parquet snapshot."""
    con = duckdb.connect()
    con.execute("LOAD spatial")
    try:
        rows = con.execute(
            """
            SELECT
                id,
                names.primary AS name,
                ST_X(geometry) AS lon,
                ST_Y(geometry) AS lat,
                confidence,
                basic_category,
                taxonomy.primary AS taxonomy_primary,
                taxonomy.hierarchy AS taxonomy_hierarchy,
                addresses,
                phones,
                websites,
                emails,
                socials,
                sources,
                bbox
            FROM read_parquet(?)
            """,
            [snapshot_path],
        ).fetchall()
    finally:
        con.close()

    columns = [
        "id", "name", "lon", "lat", "confidence", "basic_category",
        "taxonomy_primary", "taxonomy_hierarchy", "addresses", "phones",
        "websites", "emails", "socials", "sources", "bbox",
    ]
    return [dict(zip(columns, row)) for row in rows]


def _process_record(
    rec: Dict[str, Any],
    batch_id: str,
) -> Optional[BusinessRecord]:
    """Convert one snapshot row into a BusinessRecord, or None if unassigned."""
    lat = rec.get("lat")
    lon = rec.get("lon")

    # --- geography ---
    assignment = _classify_locality_detailed(lat, lon)
    if assignment.assignment not in ("strong", "approximate"):
        return None  # unassigned or ambiguous: not imported
    locality = assignment.locality

    # --- category mapping ---
    basic_cat = rec.get("basic_category")
    tax_primary = rec.get("taxonomy_primary")
    project_category, is_mapped, matched_ov, map_conf = map_category(
        basic_cat, tax_primary
    )

    # --- data quality ---
    addresses = rec.get("addresses")
    phones = rec.get("phones")
    websites = rec.get("websites")
    emails = rec.get("emails")
    socials = rec.get("socials")

    has_phone = _has_non_empty_value(phones)
    has_website = _has_non_empty_value(websites)
    has_email = _has_non_empty_value(emails)
    has_social = _has_non_empty_value(socials)
    address_complete = _address_has_components(addresses)

    conf = rec.get("confidence")
    conf_band = _confidence_band(conf)

    gers_id = rec.get("id")
    name = rec.get("name") or ""

    # --- exact-duplicate key (name|address|phone) ---
    exact_dup_key = "%s|%s|%s" % (
        _normalize(name),
        _normalize(_address_freeform(addresses)),
        _normalize(_first_value(phones)),
    )

    # --- raw data (full provenance) ---
    raw_data: Dict[str, Any] = {
        "id": gers_id,
        "names": {"primary": name},
        "basic_category": basic_cat,
        "taxonomy": {
            "primary": tax_primary,
            "hierarchy": rec.get("taxonomy_hierarchy"),
        },
        "confidence": conf,
        "addresses": addresses,
        "phones": phones,
        "websites": websites,
        "emails": emails,
        "socials": socials,
        "sources": rec.get("sources"),
        "bbox": rec.get("bbox"),
    }

    record = BusinessRecord(
        name=name,
        category=project_category,
        locality=locality,
        address=_address_freeform(addresses) or None,
        city="Pune",
        state="Maharashtra",
        country="India",
        phone=_first_value(phones) or None,
        website=_first_value(websites) or None,
        social_media_links=list(socials) if socials else [],
        description=None,
        source_name="Overture Maps",
        source_record_id="overture:%s" % gers_id,
        import_batch_id=batch_id,
        overture_gers_id=gers_id,
        overture_release=OVERTURE_RELEASE,
        overture_basic_category=basic_cat,
        overture_taxonomy={
            "primary": tax_primary,
            "hierarchy": rec.get("taxonomy_hierarchy"),
        },
        overture_confidence=conf,
        operating_status="unknown",
        has_phone=has_phone,
        has_website=has_website,
        has_email=has_email,
        has_social=has_social,
        address_complete=address_complete,
        confidence_band=conf_band,
        locality_assignment=assignment.assignment,
        locality_method="bounding_box",
        exact_dup_key=exact_dup_key,
        duplicate_candidate=False,
        duplicate_resolution=None,
        source_url=OVERTURE_PLACES_URL,
        raw_data=raw_data,
    )
    return record


def _compute_duplicate_candidates(store: BusinessStore) -> int:
    """
    Flag Overture records sharing an exact_dup_key as duplicate candidates.

    Returns the number of records flagged. Does not merge or delete.
    """
    # Find exact_dup_keys shared by more than one Overture record.
    rows = store._conn.execute(
        """
        SELECT exact_dup_key, COUNT(*) AS c
        FROM businesses
        WHERE source_name = 'Overture Maps'
          AND exact_dup_key IS NOT NULL AND exact_dup_key <> ''
        GROUP BY exact_dup_key
        HAVING c > 1
        """
    ).fetchall()
    dup_keys = {r[0] for r in rows}
    if not dup_keys:
        return 0

    # Count records flagged and set the flag.
    total_flagged = 0
    for dk in dup_keys:
        n = store._conn.execute(
            """
            UPDATE businesses
            SET duplicate_candidate = 1
            WHERE source_name = 'Overture Maps'
              AND exact_dup_key = ?
              AND duplicate_candidate = 0
            """,
            (dk,),
        ).rowcount
        total_flagged += n
    # The caller manages the transaction; do not commit here.
    return total_flagged


# ---------------------------------------------------------------------------
# Public import API
# ---------------------------------------------------------------------------


def dry_run_overture_snapshot(
    snapshot_path: str = DEFAULT_SNAPSHOT_PATH,
    db_path: str = "data/businesses.db",
    batch_id: Optional[str] = None,
) -> OvertureImportResult:
    """
    Dry-run import: determine what would be inserted/updated/skipped without
    writing to the database. Checks existing dedup_keys so insert vs update
    counts are accurate. Returns an OvertureImportResult with counts.
    """
    result = OvertureImportResult()
    result.dry_run = True
    result.import_batch_id = batch_id or datetime.now(timezone.utc).isoformat()
    result.snapshot_path = snapshot_path

    t0 = time.time()
    valid, count, message = verify_snapshot_integrity(snapshot_path)
    result.snapshot_check_seconds = time.time() - t0
    if not valid:
        result.rejected = count
        result.actions.append(
            ImportAction(
                gers_id="", name="", locality=None, assignment="rejected",
                action="rejected", category="", mapped=False,
                confidence=None, confidence_band="", reason=message,
            )
        )
        logger.error("Snapshot integrity check failed: %s", message)
        return result
    result.snapshot_record_count = count
    logger.info("Dry-run: %s", message)

    # Existing dedup keys (for insert-vs-update accuracy).
    existing_keys: set = set()
    try:
        probe = BusinessStore(db_path)
        rows = probe._conn.execute(
            "SELECT dedup_key FROM businesses WHERE source_name = 'Overture Maps'"
        ).fetchall()
        existing_keys = {r[0] for r in rows}
        probe.close()
    except Exception:
        existing_keys = set()

    t1 = time.time()
    records = _read_snapshot_records(snapshot_path)
    result.read_seconds = time.time() - t1
    result.considered_records = len(records)

    t2 = time.time()
    batch_id = result.import_batch_id
    would_insert = 0
    would_update = 0
    for rec in records:
        lat = rec.get("lat")
        lon = rec.get("lon")
        assignment = _classify_locality_detailed(lat, lon)
        if assignment.assignment == "unassigned":
            result.unassigned_records += 1
            result.skipped += 1
            continue
        if assignment.assignment == "ambiguous":
            result.ambiguous_records += 1
            result.skipped += 1
            continue
        result.assigned_records += 1

        basic_cat = rec.get("basic_category")
        tax_primary = rec.get("taxonomy_primary")
        project_category, is_mapped, _matched, _conf = map_category(
            basic_cat, tax_primary
        )
        conf = rec.get("confidence")
        conf_band = _confidence_band(conf)

        has_phone = _has_non_empty_value(rec.get("phones"))
        has_website = _has_non_empty_value(rec.get("websites"))
        has_email = _has_non_empty_value(rec.get("emails"))
        has_social = _has_non_empty_value(rec.get("socials"))

        locality = assignment.locality
        result.by_locality[locality] = result.by_locality.get(locality, 0) + 1
        result.by_assignment[assignment.assignment] = (
            result.by_assignment.get(assignment.assignment, 0) + 1
        )
        result.by_category[project_category] = (
            result.by_category.get(project_category, 0) + 1
        )
        result.by_confidence_band[conf_band] = (
            result.by_confidence_band.get(conf_band, 0) + 1
        )
        if has_phone:
            result.contact_availability["has_phone"] = (
                result.contact_availability.get("has_phone", 0) + 1
            )
        if has_website:
            result.contact_availability["has_website"] = (
                result.contact_availability.get("has_website", 0) + 1
            )
        if has_email:
            result.contact_availability["has_email"] = (
                result.contact_availability.get("has_email", 0) + 1
            )
        if has_social:
            result.contact_availability["has_social"] = (
                result.contact_availability.get("has_social", 0) + 1
        )

        if not is_mapped:
            result.unmapped_categories.append(
                {
                    "overture_category": basic_cat or tax_primary or "unknown",
                    "basic_category": basic_cat,
                    "taxonomy_primary": tax_primary,
                    "name": rec.get("name"),
                    "gers_id": rec.get("id"),
                }
            )

        gers_id = rec.get("id")
        dedup_key = "Overture Maps:overture:%s" % gers_id
        if dedup_key in existing_keys:
            would_update += 1
            action = "would_update"
        else:
            would_insert += 1
            action = "would_insert"

        result.actions.append(
            ImportAction(
                gers_id=gers_id or "",
                name=rec.get("name") or "",
                locality=locality,
                assignment=assignment.assignment,
                action=action,
                category=project_category,
                mapped=is_mapped,
                confidence=conf,
                confidence_band=conf_band,
            )
        )
    result.process_seconds = time.time() - t2

    result.inserted = would_insert
    result.updated = would_update
    result.imported_total = would_insert + would_update
    result.total_seconds = time.time() - t0
    return result


def import_overture_snapshot(
    snapshot_path: str = DEFAULT_SNAPSHOT_PATH,
    db_path: str = "data/businesses.db",
    batch_id: Optional[str] = None,
    dry_run: bool = False,
) -> OvertureImportResult:
    """
    Import Overture records from the local Parquet snapshot into SQLite.

    Idempotent: re-importing the same GERS ID updates the existing record.
    Transactional: all writes occur in a single transaction.
    Restartable: safe to run multiple times.

    Parameters
    ----------
    snapshot_path : path to the local Overture Parquet snapshot
    db_path : path to the SQLite database
    batch_id : optional import batch identifier (auto-generated if omitted)
    dry_run : if True, report actions without writing

    Returns
    -------
    OvertureImportResult
    """
    if dry_run:
        return dry_run_overture_snapshot(
            snapshot_path=snapshot_path, batch_id=batch_id
        )

    result = OvertureImportResult()
    result.dry_run = False
    result.import_batch_id = batch_id or datetime.now(timezone.utc).isoformat()
    result.snapshot_path = snapshot_path

    t0 = time.time()
    valid, count, message = verify_snapshot_integrity(snapshot_path)
    result.snapshot_check_seconds = time.time() - t0
    if not valid:
        result.rejected = count
        logger.error("Snapshot integrity check failed: %s", message)
        return result
    result.snapshot_record_count = count

    t1 = time.time()
    records = _read_snapshot_records(snapshot_path)
    result.read_seconds = time.time() - t1
    result.considered_records = len(records)

    batch_id = result.import_batch_id

    # Build BusinessRecords (import candidates only).
    t2 = time.time()
    import_records: List[BusinessRecord] = []
    for rec in records:
        lat = rec.get("lat")
        lon = rec.get("lon")
        assignment = _classify_locality_detailed(lat, lon)
        if assignment.assignment not in ("strong", "approximate"):
            if assignment.assignment == "unassigned":
                result.unassigned_records += 1
                result.skipped += 1
            elif assignment.assignment == "ambiguous":
                result.ambiguous_records += 1
                result.skipped += 1
            continue
        result.assigned_records += 1

        br = _process_record(rec, batch_id)
        if br is None:
            result.rejected += 1
            result.skipped += 1
            continue
        import_records.append(br)

        locality = assignment.locality
        result.by_locality[locality] = result.by_locality.get(locality, 0) + 1
        result.by_assignment[assignment.assignment] = (
            result.by_assignment.get(assignment.assignment, 0) + 1
        )
        result.by_category[br.category] = result.by_category.get(br.category, 0) + 1
        result.by_confidence_band[br.confidence_band] = (
            result.by_confidence_band.get(br.confidence_band, 0) + 1
        )
        if br.has_phone:
            result.contact_availability["has_phone"] = (
                result.contact_availability.get("has_phone", 0) + 1
            )
        if br.has_website:
            result.contact_availability["has_website"] = (
                result.contact_availability.get("has_website", 0) + 1
            )
        if br.has_email:
            result.contact_availability["has_email"] = (
                result.contact_availability.get("has_email", 0) + 1
            )
        if br.has_social:
            result.contact_availability["has_social"] = (
                result.contact_availability.get("has_social", 0) + 1
        )
        if br.category == "Unmapped":
            result.unmapped_categories.append(
                {
                    "overture_category": br.overture_basic_category
                    or br.overture_gers_id,
                    "basic_category": br.overture_basic_category,
                    "taxonomy_primary": (
                        br.overture_taxonomy.get("primary")
                        if br.overture_taxonomy else None
                    ),
                    "name": br.name,
                    "gers_id": br.overture_gers_id,
                }
        )

        result.actions.append(
            ImportAction(
                gers_id=br.overture_gers_id or "",
                name=br.name,
                locality=br.locality,
                assignment=br.locality_assignment,
                action="inserted",
                category=br.category,
                mapped=br.category != "Unmapped",
                confidence=br.overture_confidence,
                confidence_band=br.confidence_band,
            )
        )
    result.process_seconds = time.time() - t2

    # Write in a single transaction.
    t3 = time.time()
    store = BusinessStore(db_path)
    try:
        store._conn.isolation_level = None  # autocommit; we manage BEGIN/COMMIT
        store._conn.execute("BEGIN")
        for br in import_records:
            res = store.upsert(br, commit=False)
            if res["inserted"]:
                result.inserted += 1
            else:
                result.updated += 1
        result.imported_total = result.inserted + result.updated

        # Flag duplicate candidates (exact_dup_key shared by >1 Overture record).
        result.duplicate_candidates = _compute_duplicate_candidates(store)

        store._conn.execute("COMMIT")
    except Exception:
        try:
            store._conn.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        store.close()
    result.write_seconds = time.time() - t3
    result.total_seconds = time.time() - t0

    logger.info(
        "Import complete: inserted=%d updated=%d imported=%d skipped=%d "
        "duplicate_candidates=%d",
        result.inserted, result.updated, result.imported_total, result.skipped,
        result.duplicate_candidates,
    )
    return result


def print_import_report(result: OvertureImportResult) -> None:
    """Print a formatted import report to stdout."""
    print("\n" + "=" * 72)
    print("PHASE 2.2.6 — OVERTURE PRODUCTION IMPORT REPORT")
    print("=" * 72)
    print(f"Release            : {result.release}")
    print(f"Dry run            : {result.dry_run}")
    print(f"Snapshot           : {result.snapshot_path}")
    print(f"Snapshot records   : {result.snapshot_record_count:,}")
    print(f"Import batch       : {result.import_batch_id}")
    print(f"Total time         : {result.total_seconds:.2f}s")
    print()
    print("-" * 72)
    print("SCOPE")
    print("-" * 72)
    print(f"Considered (in bbox): {result.considered_records:,}")
    print(f"Assigned (import):    {result.assigned_records:,}")
    print(f"  strong assignments: {result.by_assignment.get('strong', 0):,}")
    print(f"  approximate:        {result.by_assignment.get('approximate', 0):,}")
    print(f"Unassigned (skipped): {result.unassigned_records:,}")
    print(f"Ambiguous (skipped):  {result.ambiguous_records:,}")
    print(f"Rejected:             {result.rejected:,}")
    print()
    print("-" * 72)
    print("IMPORT OUTCOME")
    print("-" * 72)
    print(f"Inserted : {result.inserted:,}")
    print(f"Updated  : {result.updated:,}")
    print(f"Imported : {result.imported_total:,}")
    print(f"Skipped  : {result.skipped:,}")
    print()
    print("-" * 72)
    print("RECORDS BY LOCALITY")
    print("-" * 72)
    for loc in sorted(result.by_locality):
        print(f"  {loc:<20} {result.by_locality[loc]:,}")
    print()
    print("-" * 72)
    print("RECORDS BY PROJECT CATEGORY (top 15)")
    print("-" * 72)
    for cat, cnt in sorted(result.by_category.items(), key=lambda x: -x[1])[:15]:
        print(f"  {cat:<28} {cnt:,}")
    print()
    print("-" * 72)
    print("RECORDS BY CONFIDENCE BAND")
    print("-" * 72)
    for band in CONFIDENCE_BAND_ORDER:
        print(f"  {band:<12} {result.by_confidence_band.get(band, 0):,}")
    print()
    print("-" * 72)
    print("CONTACT AVAILABILITY (imported Overture records)")
    print("-" * 72)
    for key, cnt in result.contact_availability.items():
        print(f"  {key:<14} {cnt:,}")
    print()
    print("-" * 72)
    print("DUPLICATE CANDIDATES (flagged for review, not merged)")
    print("-" * 72)
    print(f"  {result.duplicate_candidates:,}")
    print()
    print("-" * 72)
    print("UNMAPPED CATEGORIES (top 10)")
    print("-" * 72)
    for item in result.unmapped_categories[:10]:
        print(f"  {item.get('overture_category','?'):<30} "
              f"name={item.get('name','?')} gers={item.get('gers_id','?')}")
    print("=" * 72)
