"""
Orchestrator for the Local Business Opportunity Finder (Phase 1).

Wires together:
  * AppConfig (localities, categories, scrape policy)
  * DiscoverySource implementations (Justdial, ...)
  * BusinessStore (SQLite + dedup)

Usage:
    python -m business_finder.main \
        --localities "Pimple Gurav" "Aundh" \
        --categories "Grocery stores" "Restaurants and cafes" \
        --db data/businesses.db
"""

from __future__ import annotations

import argparse
import logging
import sys
from typing import List, Optional

from .config import (
    AppConfig,
    DEFAULT_LOCALITIES,
    DEFAULT_CATEGORIES,
    ScrapePolicy,
    CATEGORY_OSM_TAGS,
    LOCALITY_COORDINATES,
)
from .discovery import (
    CSVImportSource,
    DiscoverySource,
    FoursquareSource,
    GooglePlacesSource,
    JustdialSource,
    OpenStreetMapSource,
)
from .validation import validate_record, apply_quality
from .models import BusinessRecord
from .storage import BusinessStore
from .pbf_acquisition import PBFAcquisition, ExtractInfo
from .duckdb_extractor import extract_businesses as extract_businesses_duckdb
from .osm_processor import OSMProcessor, OSMExtractInfo  # preserved; not on active path
from .geography import LocalityClassifier
from .pbf_integration import process_pbf_extract  # preserved; not on active path

logger = logging.getLogger("business_finder")

# Registry of available discovery sources. Add new sources here.
# All providers expose: name, is_available(), discover(locality, category).
SOURCE_REGISTRY: dict[str, type] = {
    "justdial": JustdialSource,
    "google_places": GooglePlacesSource,
    "openstreetmap": OpenStreetMapSource,
    "foursquare": FoursquareSource,
}

# Providers that need extra constructor args beyond (config, policy).
EXTRA_ARGS: dict[str, dict] = {}

# Default Geofabrik Western Zone PBF extract (includes Pune/Maharashtra)
DEFAULT_PBF_URL = "https://download.geofabrik.de/asia/india/western-zone/western-zone-latest.osm.pbf"
DEFAULT_PBF_MD5_URL = "https://download.geofabrik.de/asia/india/western-zone/western-zone-latest.osm.pbf.md5"


def build_config(
    localities: Optional[List[str]],
    categories: Optional[List[str]],
    city: str = "Pune",
    state: str = "Maharashtra",
    country: str = "India",
    download_delay: float = 2.0,
    max_records: int = 50,
) -> AppConfig:
    # Load provider API keys from .env / environment first.
    config = AppConfig.from_env()
    # Override discovery scope and policy from the CLI arguments.
    config.localities = list(localities) if localities else list(DEFAULT_LOCALITIES)
    config.categories = list(categories) if categories else list(DEFAULT_CATEGORIES)
    config.city = city
    config.state = state
    config.country = country
    config.policy = ScrapePolicy(
        download_delay=download_delay,
        max_records_per_run=max_records,
    )
    return config


def run_discovery(
    config: AppConfig,
    store: BusinessStore,
    sources: Optional[List[str]] = None,
    csv_path: Optional[str] = None,
) -> dict:
    """
    Run discovery across all configured localities x categories x sources.

    Returns a summary dict with counts per source/locality/category.
    """
    providers = []
    for src_name in (sources or ["justdial"]):
        cls = SOURCE_REGISTRY.get(src_name)
        if cls is None:
            logger.warning("Unknown source '%s' - skipping", src_name)
            continue
        kwargs = EXTRA_ARGS.get(src_name, {})
        providers.append(cls(config, config.policy, **kwargs))

    if csv_path:
        providers.append(CSVImportSource(config, config.policy, csv_path))

    if not providers:
        logger.error("No discovery sources configured.")
        return {"total_inserted": 0, "total_seen": 0, "by_provider": {}}

    summary: dict = {
        "total_inserted": 0,
        "total_seen": 0,
        "by_provider": {},
        "skipped_unavailable": [],
    }

    for provider in providers:
        if not provider.is_available():
            summary["skipped_unavailable"].append(provider.name)
            logger.info(
                "Skipping unavailable provider '%s' (no credentials / no file / blocked)",
                provider.name,
            )
            continue

        provider_inserted = 0
        provider_seen = 0
        for locality in config.localities:
            for category in config.categories:
                try:
                    records = provider.discover(locality, category)
                except Exception as exc:
                    logger.exception(
                        "Provider %s failed for %s / %s: %s",
                        provider.name, locality, category, exc,
                    )
                    continue

                provider_seen += len(records)
                for rec in records:
                    result = store.upsert(rec)
                    if result["inserted"]:
                        provider_inserted += 1
                        summary["total_inserted"] += 1

                # Respect the per-run cap.
                if summary["total_inserted"] >= config.policy.max_records_per_run:
                    logger.info(
                        "Reached max_records_per_run (%d) - stopping early.",
                        config.policy.max_records_per_run,
                    )
                    break
            if summary["total_inserted"] >= config.policy.max_records_per_run:
                break
        if summary["total_inserted"] >= config.policy.max_records_per_run:
            break

        summary["by_provider"][provider.name] = {
            "inserted": provider_inserted,
            "seen": provider_seen,
        }
        summary["total_seen"] += provider_seen

    return summary


def main(argv: Optional[List[str]] = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="Local Business Opportunity Finder - Phase 1 (discovery only)"
    )
    parser.add_argument(
        "--localities",
        nargs="*",
        default=None,
        help="Localities to search (default: all configured)",
    )
    parser.add_argument(
        "--categories",
        nargs="*",
        default=None,
        help="Business categories to search (default: all configured)",
    )
    parser.add_argument(
        "--city",
        default="Pune",
        help="City (default: Pune)",
    )
    parser.add_argument(
        "--db",
        default="data/businesses.db",
        help="Path to SQLite database (default: data/businesses.db)",
    )
    parser.add_argument(
        "--sources",
        nargs="*",
        default=["openstreetmap"],
        help=(
            "Discovery sources to use (default: openstreetmap). "
            "Options: justdial, google_places, openstreetmap, foursquare. "
            "API-key sources require credentials in .env."
        ),
    )
    parser.add_argument(
        "--import-csv",
        default=None,
        help="Path to a CSV file of businesses to import (manual research).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=2.0,
        help="Delay between requests in seconds (default: 2.0)",
    )
    parser.add_argument(
        "--max-records",
        type=int,
        default=50,
        help="Max new records to insert in this run (default: 50)",
    )
    parser.add_argument(
        "--check-websites",
        action="store_true",
        default=False,
        help="Probe website accessibility for discovered records (adds delay)",
    )
    parser.add_argument(
        "--website-delay",
        type=float,
        default=1.0,
        help="Delay between website checks in seconds (default: 1.0)",
    )
    # --- PBF regional extract options ---
    parser.add_argument(
        "--pbf-url",
        default=DEFAULT_PBF_URL,
        help="OSM PBF extract URL (default: Geofabrik Western Zone)",
    )
    parser.add_argument(
        "--pbf-md5-url",
        default=DEFAULT_PBF_MD5_URL,
        help="MD5 checksum URL for the PBF extract",
    )
    parser.add_argument(
        "--pbf-download-dir",
        default="data/osm_extracts",
        help="Directory to store downloaded PBF extracts (default: data/osm_extracts)",
    )
    parser.add_argument(
        "--pbf-path",
        default=None,
        help="Use an existing local PBF file path directly (skip download)",
    )
    parser.add_argument(
        "--process-pbf",
        action="store_true",
        default=False,
        help=("Process a local OSM PBF extract using the custom parser "
              "(preserved; not on active extraction path)"),
    )
    parser.add_argument(
        "--process-pbf-duckdb",
        action="store_true",
        default=False,
        help=("Process a local OSM PBF extract using DuckDB Spatial "
              "(production extraction backend)"),
    )
    parser.add_argument(
        "--pbf-force",
        action="store_true",
        default=False,
        help="Force reprocessing of PBF extract even if already processed",
    )
    args = parser.parse_args(argv)

    config = build_config(
        localities=args.localities,
        categories=args.categories,
        city=args.city,
        download_delay=args.delay,
        max_records=args.max_records,
    )

    logger.info("Configuration: %d localities, %d categories, city=%s",
                len(config.localities), len(config.categories), config.city)
    logger.info("Database: %s", args.db)
    logger.info("Sources: %s", args.sources)
    if args.import_csv:
        logger.info("CSV import: %s", args.import_csv)
    if args.check_websites:
        logger.info("Website availability checks: enabled")

    # Report provider availability up front.
    for src_name in args.sources:
        cls = SOURCE_REGISTRY.get(src_name)
        if cls is None:
            continue
        provider = cls(config, config.policy)
        status = "available" if provider.is_available() else "unavailable"
        logger.info("Provider %s: %s", provider.name, status)

    store = BusinessStore(args.db)
    try:
        # Only run web directory discovery when not doing PBF-only processing.
        if args.process_pbf_duckdb or args.process_pbf:
            summary = {
                "total_inserted": 0,
                "total_seen": 0,
                "by_provider": {},
                "skipped_unavailable": [],
            }
            logger.info(
                "Skipping web directory discovery - PBF extraction mode active",
            )
        else:
            summary = run_discovery(
                config, store, sources=args.sources, csv_path=args.import_csv
            )

        # Quality reporting: validate all records in the store.
        all_rows = store.list_records(limit=10000)
        records = []
        for row in all_rows:
            rec = BusinessRecord(
                name=row["name"] or "",
                category=row["category"],
                locality=row["locality"],
                address=row["address"],
                city=row["city"],
                state=row["state"],
                country=row["country"],
                phone=row["phone"],
                website=row["website"],
                social_media_links=[],
                description=row["description"],
                source_url=row["source_url"],
                source_name=row["source_name"],
                raw_data={},
            )
            records.append(rec)

        quality = apply_quality(
            records,
            check_websites=args.check_websites,
            website_timeout=15,
            website_delay=args.website_delay,
        )
        summary["quality"] = quality

        # --- PBF regional extract processing ---
        pbf_summary = None
        if args.process_pbf:
            logger.info("Starting PBF extract processing: %s", args.pbf_url)
            acquisition = PBFAcquisition(download_dir=args.pbf_download_dir)

            # Plan/download the extract
            dl_result = acquisition.download(
                args.pbf_url,
                md5_url=args.pbf_md5_url,
                force=args.pbf_force,
            )
            if not dl_result.success:
                logger.error("PBF download failed: %s", dl_result.message)
                pbf_summary = {"error": dl_result.message}
            else:
                ei = dl_result.extract_info

                # Build OSMExtractInfo from acquisition result
                extract_info = OSMExtractInfo(
                    source_url=ei.url,
                    filename=ei.filename,
                    file_size=ei.actual_size or 0,
                    md5=ei.actual_md5,
                    extract_timestamp=None,
                    processed_at=ei.downloaded_at or "",
                )

                # Process the PBF file
                pbf_path = acquisition.extract_path(ei.filename)
                processor = OSMProcessor(
                    pbf_path, extract_info, CATEGORY_OSM_TAGS
                )
                classifier = LocalityClassifier(LOCALITY_COORDINATES)

                pbf_summary = process_pbf_extract(
                    store, config, processor, classifier,
                    force_reprocess=args.pbf_force,
                )

        # --- PBF regional extract processing (DuckDB Spatial - production) ---
        pbf_duckdb_summary = None
        if args.process_pbf_duckdb:
            logger.info("Starting DuckDB PBF extract processing")
            
            # Determine PBF path: use --pbf-path if provided, otherwise download
            if args.pbf_path:
                import os as _os
                pbf_path = args.pbf_path
                if not _os.path.exists(pbf_path):
                    logger.error("PBF path does not exist: %s", pbf_path)
                    pbf_duckdb_summary = {"error": f"PBF path not found: {pbf_path}"}
                else:
                    # Build ExtractInfo from local file
                    import hashlib
                    file_size = _os.path.getsize(pbf_path)
                    # Compute MD5
                    md5_hash = hashlib.md5()
                    with open(pbf_path, "rb") as f:
                        for chunk in iter(lambda: f.read(1024 * 1024), b""):
                            md5_hash.update(chunk)
                    extract_info = ExtractInfo(
                        url=args.pbf_url,
                        filename=_os.path.basename(pbf_path),
                        expected_size=file_size,
                        actual_size=file_size,
                        actual_md5=md5_hash.hexdigest(),
                        verified=True,
                        downloaded_at=__import__("datetime", fromlist=["datetime"]).datetime.now(
                            __import__("datetime", fromlist=["timezone"]).timezone.utc
                        ).isoformat(),
                    )
                    logger.info("Using local PBF: %s (%d bytes)", pbf_path, file_size)
                    pbf_duckdb_summary = extract_businesses_duckdb(
                        pbf_path, extract_info, config, store,
                        force_reprocess=args.pbf_force,
                    )
            else:
                acquisition = PBFAcquisition(download_dir=args.pbf_download_dir)

                # Plan/download the extract
                dl_result = acquisition.download(
                    args.pbf_url,
                    md5_url=args.pbf_md5_url,
                    force=args.pbf_force,
                )
                if not dl_result.success:
                    logger.error("PBF download failed: %s", dl_result.message)
                    pbf_duckdb_summary = {"error": dl_result.message}
                else:
                    ei = dl_result.extract_info

                    # Build ExtractInfo from acquisition result
                    extract_info = ExtractInfo(
                        source_url=ei.url,
                        filename=ei.filename,
                        file_size=ei.actual_size or 0,
                        md5=ei.actual_md5,
                        extract_timestamp=None,
                        processed_at=ei.downloaded_at or "",
                    )

                    # Process the PBF file with DuckDB Spatial
                    pbf_path = acquisition.extract_path(ei.filename)
                    pbf_duckdb_summary = extract_businesses_duckdb(
                        pbf_path, extract_info, config, store,
                        force_reprocess=args.pbf_force,
                    )

        # Re-save validation results back to the store is not needed for
        # read-only reporting; validation_status lives in memory for this run.
    finally:
        store.close()

    # Add PBF summaries to the overall summary
    if pbf_summary:
        summary["pbf"] = pbf_summary
    if pbf_duckdb_summary:
        summary["pbf_duckdb"] = pbf_duckdb_summary

    print("\n" + "=" * 60)
    print("PHASE 2.1 DISCOVERY SUMMARY")
    print("=" * 60)
    print(f"Localities : {', '.join(config.localities)}")
    print(f"Categories : {len(config.categories)} configured")
    print(f"Sources    : {', '.join(args.sources)}")
    if args.import_csv:
        print(f"CSV import : {args.import_csv}")
    print(f"Providers skipped (unavailable): {', '.join(summary['skipped_unavailable']) or 'none'}")
    print(f"Records seen (raw): {summary['total_seen']}")
    print(f"Records inserted (new, deduped): {summary['total_inserted']}")
    print("By provider:")
    for prov, info in summary["by_provider"].items():
        print(f"  - {prov}: seen={info['seen']}, inserted={info['inserted']}")
    print()
    print("QUALITY REPORT")
    print("-" * 60)
    q = summary.get("quality", {})
    print(f"  Valid      : {q.get('valid', 0)}")
    print(f"  Warning    : {q.get('warning', 0)}")
    print(f"  Invalid    : {q.get('invalid', 0)}")
    print(f"  Website checked : {q.get('website_checked', 0)}")
    print(f"  Website accessible: {q.get('website_accessible', 0)}")
    print(f"  Website inaccessible: {q.get('website_inaccessible', 0)}")
    print(f"  Website unknown : {q.get('website_unknown', 0)}")
    print("  Missing-field tally:")
    for field, count in q.get("missing_field_tally", {}).items():
        print(f"    - {field}: {count}")
    print("=" * 60)

    # PBF report
    pbf = summary.get("pbf")
    if pbf:
        if "error" in pbf:
            print("\nPBF EXTRACT PROCESSING")
            print("-" * 60)
            print(f"  Error: {pbf['error']}")
        else:
            print("\nPBF EXTRACT PROCESSING")
            print("-" * 60)
            print(f"  Elements found : {pbf.get('elements_found', 0)}")
            print(f"  Records inserted : {pbf.get('records_inserted', 0)}")
            print(f"  Records updated : {pbf.get('records_updated', 0)}")
            print(f"  Records skipped : {pbf.get('records_skipped', 0)}")
            if pbf.get("by_category"):
                print("  By category:")
                for cat, count in sorted(pbf["by_category"].items()):
                    print(f"    - {cat}: {count}")
            if pbf.get("by_locality"):
                print("  By locality:")
                for loc, count in sorted(pbf["by_locality"].items()):
                    print(f"    - {loc}: {count}")
        print("=" * 60)

    # DuckDB PBF report
    pbf_ddb = summary.get("pbf_duckdb")
    if pbf_ddb:
        if isinstance(pbf_ddb, dict) and "error" in pbf_ddb:
            print("\nDUCKDB PBF EXTRACT PROCESSING")
            print("-" * 60)
            print(f"  Error: {pbf_ddb['error']}")
        elif pbf_ddb:
            print("\nDUCKDB PBF EXTRACT PROCESSING")
            print("-" * 60)
            print(f"  Total nodes examined   : {pbf_ddb.total_nodes_examined:,}")
            print(f"  Total ways examined    : {pbf_ddb.total_ways_examined:,}")
            print(f"  Business nodes found   : {pbf_ddb.business_nodes:,}")
            print(f"  Business ways found    : {pbf_ddb.business_ways:,}")
            print(f"  Ways resolved          : {pbf_ddb.ways_resolved:,}")
            print(f"  Ways unresolved        : {pbf_ddb.ways_unresolved:,}")
            print(f"  Total elements         : {pbf_ddb.total_elements:,}")
            print(f"  Records inserted       : {pbf_ddb.records_inserted:,}")
            print(f"  Records updated        : {pbf_ddb.records_updated:,}")
            print(f"  Records skipped        : {pbf_ddb.records_skipped:,}")
            print(f"  Named records          : {pbf_ddb.named_records:,}")
            print(f"  Unnamed records        : {pbf_ddb.unnamed_records:,}")
            print(f"  Unassigned localities  : {pbf_ddb.unassigned_localities:,}")
            print(f"  With phone             : {pbf_ddb.with_phone:,}")
            print(f"  With website           : {pbf_ddb.with_website:,}")
            print(f"  With opening hours     : {pbf_ddb.with_opening_hours:,}")
            print(f"  With email             : {pbf_ddb.with_email:,}")
            print(f"  Processing time        : {pbf_ddb.processing_time_seconds:.1f}s")
            if pbf_ddb.by_category:
                print("  By category:")
                for cat, count in sorted(pbf_ddb.by_category.items()):
                    print(f"    - {cat}: {count}")
            if pbf_ddb.by_locality:
                print("  By locality:")
                for loc, count in sorted(pbf_ddb.by_locality.items()):
                    print(f"    - {loc}: {count}")
        print("=" * 60)

    if summary["total_inserted"] == 0 and summary["total_seen"] == 0:
        print(
            "\nNOTE: No records were discovered. This typically means the target "
            "directory blocked automated access (CAPTCHA/bot wall) or requires "
            "JavaScript. See the log above for per-source details. No records "
            "were fabricated."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
