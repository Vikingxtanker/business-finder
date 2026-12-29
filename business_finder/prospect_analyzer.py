"""
Database audit and prospect analysis for Phase 2.2.7.

Reads the existing SQLite business database (data/businesses.db), produces a
comprehensive data-quality audit, classifies every record, analyses digital
presence, computes rule-based opportunity indicators and a prioritization
score, and exports CSV reports.

Nothing here modifies or deletes existing records: this phase is read-only
with respect to the source database. New files are only created under the
configured output directory.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .models import BusinessRecord
from .storage import BusinessStore
from .prospect_rules import (
    ALL_PROSPECT_CLASSES,
    ALL_SERVICE_OPPORTUNITIES,
    ClassificationConfig,
    ClassificationResult,
    DigitalPresenceResult,
    OpportunityIndicators,
    ProspectAnalysis,
    ProspectScore,
    ScoringConfig,
    WebsiteChecker,
    analyze_digital_presence,
    build_opportunity_indicators,
    classify_record,
    compute_opportunity_indicators,
    score_prospect,
)

logger = None  # configured in main()


# ---------------------------------------------------------------------------
# Helpers: convert stored rows back to BusinessRecord (read-only view)
# ---------------------------------------------------------------------------

def _parse_json_list(value: Optional[str]) -> List[str]:
    if not value:
        return []
    try:
        data = json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return [v.strip() for v in value.split(",") if v.strip()]
    if isinstance(data, list):
        return [str(v) for v in data if str(v).strip()]
    if isinstance(data, str):
        return [data] if data.strip() else []
    return []


def _split_comma_string(value: Optional[str]) -> List[str]:
    if not value:
        return []
    return [v.strip() for v in value.split(",") if v.strip()]


def row_to_record(row: Dict[str, Any]) -> BusinessRecord:
    """Rebuild a BusinessRecord from a stored businesses-table row (read-only)."""
    taxonomy = None
    raw_taxonomy = row.get("overture_taxonomy")
    if raw_taxonomy:
        try:
            taxonomy = json.loads(raw_taxonomy)
        except (json.JSONDecodeError, TypeError):
            taxonomy = None
    raw_data = None
    raw_raw = row.get("raw_data")
    if raw_raw:
        try:
            raw_data = json.loads(raw_raw)
        except (json.JSONDecodeError, TypeError):
            raw_data = {"_raw": raw_raw}
    if raw_data is None:
        raw_data = {}
    # The emails column (JSON array text) is not a BusinessRecord field; carry
    # it in raw_data so the analyser can read it without changing the model.
    if row.get("emails") and "emails" not in raw_data:
        try:
            parsed = json.loads(row.get("emails"))
            if isinstance(parsed, list):
                raw_data["emails"] = parsed
        except (json.JSONDecodeError, TypeError):
            pass
    return BusinessRecord(
        name=row.get("name") or "",
        category=row.get("category") or "",
        locality=row.get("locality") or "",
        address=row.get("address"),
        city=row.get("city"),
        state=row.get("state"),
        country=row.get("country"),
        phone=row.get("phone"),
        website=row.get("website"),
        social_media_links=_split_comma_string(row.get("social_media")),
        description=row.get("description"),
        category_confidence=row.get("category_confidence"),
        locality_confidence=row.get("locality_confidence"),
        validation_status=row.get("validation_status"),
        missing_fields=_parse_json_list(row.get("missing_fields")) if row.get("missing_fields") else [],
        website_checked=bool(row.get("website_checked")),
        website_accessible=bool(row.get("website_accessible")) if row.get("website_accessible") is not None else None,
        source_record_id=row.get("source_record_id"),
        overture_gers_id=row.get("overture_gers_id"),
        overture_release=row.get("overture_release"),
        overture_basic_category=row.get("overture_basic_category"),
        overture_taxonomy=taxonomy,
        overture_confidence=row.get("overture_confidence"),
        operating_status=row.get("operating_status") or "unknown",
        has_phone=bool(row.get("has_phone")),
        has_website=bool(row.get("has_website")),
        has_email=bool(row.get("has_email")),
        has_social=bool(row.get("has_social")),
        address_complete=bool(row.get("address_complete")),
        confidence_band=row.get("confidence_band"),
        locality_assignment=row.get("locality_assignment"),
        locality_method=row.get("locality_method"),
        exact_dup_key=row.get("exact_dup_key"),
        duplicate_candidate=bool(row.get("duplicate_candidate")),
        duplicate_resolution=row.get("duplicate_resolution"),
        import_batch_id=row.get("import_batch_id"),
        source_url=row.get("source_url"),
        source_name=row.get("source_name"),
        discovered_at=row.get("discovered_at") or "",
        raw_data=raw_data or {},
    )
    record._db_id = row.get("id")  # read-only row id; not part of BusinessRecord
    return record


def load_all_records(store: BusinessStore) -> List[BusinessRecord]:
    """Load every record from the store as BusinessRecord objects (read-only)."""
    rows = store.list_records(limit=100000)
    return [row_to_record(row) for row in rows]


# ---------------------------------------------------------------------------
# Database audit
# ---------------------------------------------------------------------------

@dataclass
class AuditReport:
    """Comprehensive read-only audit of the business database."""

    total_records: int
    by_source: List[Dict[str, Any]]
    by_locality: List[Dict[str, Any]]
    by_category: List[Dict[str, Any]]
    by_confidence_band: List[Dict[str, Any]]
    by_locality_assignment: List[Dict[str, Any]]
    contact_availability: Dict[str, int]
    missing_address_count: int
    missing_address_records: List[Dict[str, Any]]
    incomplete_address_count: int
    incomplete_address_records: List[Dict[str, Any]]
    duplicate_candidate_count: int
    duplicate_candidate_records: List[Dict[str, Any]]
    unknown_operating_status_count: int
    records_by_locality_and_category: List[Dict[str, Any]]


def audit_database(store: BusinessStore) -> AuditReport:
    """Run the full read-only audit against the database. No records are touched."""
    cur = store._conn

    total_records = store.count()
    by_source = store.count_by_source_name()
    by_locality = store.count_by_locality()
    by_category = store.count_by_category()
    by_confidence_band = store.count_by_confidence_band()
    by_locality_assignment = store.count_by_locality_assignment()

    contact_availability = {
        "has_phone": 0,
        "has_website": 0,
        "has_email": 0,
        "has_social": 0,
        "address_complete": 0,
        "no_usable_contact": 0,
    }
    row = cur.execute(
        """
        SELECT
            SUM(has_phone) AS has_phone,
            SUM(has_website) AS has_website,
            SUM(has_email) AS has_email,
            SUM(has_social) AS has_social,
            SUM(address_complete) AS address_complete
        FROM businesses
        """
    ).fetchone()
    contact_availability = {
        "has_phone": int(row["has_phone"] or 0),
        "has_website": int(row["has_website"] or 0),
        "has_email": int(row["has_email"] or 0),
        "has_social": int(row["has_social"] or 0),
        "address_complete": int(row["address_complete"] or 0),
    }
    no_usable_contact = cur.execute(
        """
        SELECT COUNT(*) AS c FROM businesses
        WHERE (phone IS NULL OR phone = '')
          AND (website IS NULL OR website = '')
          AND (emails IS NULL OR emails = '[]' OR emails = '')
          AND (social_media IS NULL OR social_media = '')
        """
    ).fetchone()["c"]
    contact_availability["no_usable_contact"] = int(no_usable_contact)

    # Missing / incomplete addresses.
    missing_address_rows = cur.execute(
        """
        SELECT id, name, category, locality, address, source_name, source_record_id
        FROM businesses
        WHERE address IS NULL OR address = ''
        ORDER BY locality, name
        """
    ).fetchall()
    missing_address_count = len(missing_address_rows)
    missing_address_records = [dict(r) for r in missing_address_rows]

    incomplete_address_rows = cur.execute(
        """
        SELECT id, name, category, locality, address, address_complete, source_name
        FROM businesses
        WHERE address_complete = 0
        ORDER BY locality, name
        """
    ).fetchall()
    incomplete_address_count = len(incomplete_address_rows)
    incomplete_address_records = [dict(r) for r in incomplete_address_rows]

    # Duplicate candidates (flagged for review, never merged).
    dup_rows = cur.execute(
        """
        SELECT id, name, category, locality, exact_dup_key, duplicate_resolution,
               source_name, source_record_id, overture_gers_id
        FROM businesses
        WHERE duplicate_candidate = 1
        ORDER BY exact_dup_key, name
        """
    ).fetchall()
    duplicate_candidate_count = len(dup_rows)
    duplicate_candidate_records = [dict(r) for r in dup_rows]

    # Unknown operating status (default; never invented).
    unknown_status_count = cur.execute(
        "SELECT COUNT(*) AS c FROM businesses WHERE operating_status = 'unknown'"
    ).fetchone()["c"]

    by_locality_and_category = store.count_by_category_and_locality()

    return AuditReport(
        total_records=total_records,
        by_source=by_source,
        by_locality=by_locality,
        by_category=by_category,
        by_confidence_band=by_confidence_band,
        by_locality_assignment=by_locality_assignment,
        contact_availability=contact_availability,
        missing_address_count=missing_address_count,
        missing_address_records=missing_address_records,
        incomplete_address_count=incomplete_address_count,
        incomplete_address_records=incomplete_address_records,
        duplicate_candidate_count=duplicate_candidate_count,
        duplicate_candidate_records=duplicate_candidate_records,
        unknown_operating_status_count=unknown_status_count,
        records_by_locality_and_category=by_locality_and_category,
    )


# ---------------------------------------------------------------------------
# Analysis pipeline
# ---------------------------------------------------------------------------

@dataclass
class AnalysisResult:
    """Outcome of analysing the full store."""

    audit: AuditReport
    analyses: List[ProspectAnalysis]
    output_files: Dict[str, str] = field(default_factory=dict)


def analyse_records(
    records: List[BusinessRecord],
    classification_config: Optional[ClassificationConfig] = None,
    scoring_config: Optional[ScoringConfig] = None,
    website_checker: Optional[WebsiteChecker] = None,
) -> List[ProspectAnalysis]:
    """
    Run classification, digital-presence analysis, opportunity indicators
    and scoring over every record. No record is dropped or filtered out.
    """
    classification_config = classification_config or ClassificationConfig()
    scoring_config = scoring_config or ScoringConfig()
    checker = website_checker or WebsiteChecker()

    analyses: List[ProspectAnalysis] = []
    for record in records:
        classification = classify_record(
            record,
            taxonomy=record.overture_taxonomy,
            config=classification_config,
        )
        presence = analyze_digital_presence(record, checker=checker)
        indicators = compute_opportunity_indicators(record, presence, classification)
        opportunity_indicators = build_opportunity_indicators(indicators)
        score = score_prospect(record, presence, classification, opportunity_indicators,
                               config=scoring_config)
        analyses.append(ProspectAnalysis(
            record=record,
            classification=classification,
            presence=presence,
            indicators=opportunity_indicators,
            score=score,
        ))
    return analyses


# ---------------------------------------------------------------------------
# CSV exports
# ---------------------------------------------------------------------------

CSV_COLUMNS: List[str] = [
    "id", "name", "project_category", "locality", "address", "city", "state",
    "country", "source_name", "source_record_id", "overture_gers_id",
    "overture_release", "overture_basic_category", "overture_taxonomy",
    "overture_confidence",
    "confidence_band", "locality_assignment", "locality_method",
    "exact_dup_key", "duplicate_candidate", "duplicate_resolution",
    "import_batch_id", "operating_status", "phone", "emails", "social_media",
    "website", "discovered_at",
    "prospect_class", "classification_confidence", "classification_rule",
    "classification_reason",
    "has_phone", "has_email", "has_social", "has_website_field",
    "contact_methods", "website_field_status", "website_checked",
    "website_accessible", "website_status", "social_only", "no_usable_contact",
    "digital_observations",
]


def _opportunity_columns() -> List[str]:
    cols: List[str] = []
    for service in ALL_SERVICE_OPPORTUNITIES:
        slug = service.lower().replace(" ", "_").replace("&", "")
        cols += [
            f"op_{slug}_relevant",
            f"op_{slug}_basis",
            f"op_{slug}_confidence",
            f"op_{slug}_observed",
        ]
    cols += ["opportunity_relevant_count", "opportunity_observed_services"]
    return cols


def _score_columns() -> List[str]:
    return ["score_total", "score_tier", "score_factors", "score_reasons"]


def PROSPECT_CSV_COLUMNS() -> List[str]:
    return CSV_COLUMNS + _opportunity_columns() + _score_columns()


def write_prospects_csv(
    path: str, analyses: List[ProspectAnalysis]
) -> int:
    """CSV export of all categorized prospects."""
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=PROSPECT_CSV_COLUMNS())
        writer.writeheader()
        count = 0
        for analysis in analyses:
            row = analysis.to_dict()
            writer.writerow({col: row.get(col, "") for col in PROSPECT_CSV_COLUMNS()})
            count += 1
    return count


def _requires_manual_verification(analysis: ProspectAnalysis) -> Tuple[bool, List[str]]:
    """
    Decide whether a record requires manual verification, with reasons.

    Never removes or suppresses records; only flags them for human review.
    """
    reasons: List[str] = []
    rec = analysis.record
    cls = analysis.classification
    pres = analysis.presence

    if rec.duplicate_candidate:
        reasons.append("Duplicate candidate flagged in import (name|address|phone match)")

    # operating_status == "unknown" applies to every Overture record by
    # design (never invented), so it is not a verification trigger on its own.
    if cls.prospect_class == "Other or uncertain" and cls.confidence == "low":
        reasons.append("No classification rule matched - category uncertain")

    if rec.category == "Unmapped":
        reasons.append("Overture category not mapped to any project category")

    if pres.website_field_status == "invalid":
        reasons.append("Website URL appears malformed")

    if pres.no_usable_contact:
        reasons.append("No usable contact method listed")

    if rec.confidence_band == "very_low" and pres.no_usable_contact:
        reasons.append("Very low Overture confidence and no contact method")

    if rec.locality_assignment == "unassigned":
        reasons.append("Locality assignment unassigned")

    if rec.address_complete is False or not rec.address:
        reasons.append("Incomplete or missing address")

    return (len(reasons) > 0, reasons)


def write_manual_verification_csv(
    path: str, analyses: List[ProspectAnalysis]
) -> int:
    """CSV export of records requiring manual verification."""
    rows: List[Tuple[ProspectAnalysis, List[str]]] = []
    for analysis in analyses:
        requires, reasons = _requires_manual_verification(analysis)
        if requires:
            rows.append((analysis, reasons))

    rows.sort(
        key=lambda item: (
            -item[0].score.total,
            item[0].record.name or "",
            item[0].record.source_record_id or "",
        )
    )

    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow([
            "id", "name", "project_category", "prospect_class",
            "classification_confidence", "locality", "score_total", "score_tier",
            "duplicate_candidate", "operating_status", "confidence_band",
            "locality_assignment", "no_usable_contact",
            "website_field_status", "verification_reasons",
        ])
        for analysis, reasons in rows:
            rec = analysis.record
            writer.writerow([
                getattr(rec, "_db_id", None), rec.name, rec.category,
                analysis.classification.prospect_class,
                analysis.classification.confidence, rec.locality,
                analysis.score.total, analysis.score.tier,
                int(rec.duplicate_candidate), rec.operating_status,
                rec.confidence_band, rec.locality_assignment,
                int(analysis.presence.no_usable_contact),
                analysis.presence.website_field_status,
                "; ".join(reasons),
            ])
    return len(rows)


def write_priority_candidates_csv(
    path: str, analyses: List[ProspectAnalysis], top_n: int = 100
) -> int:
    """CSV export of the highest-priority discovery candidates (top N by score)."""
    ordered = sorted(
        analyses,
        key=lambda a: (
            -a.score.total,
            a.record.name or "",
            a.record.source_record_id or "",
        ),
    )
    top = ordered[: max(0, top_n)]

    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow([
            "rank", "id", "name", "project_category", "prospect_class",
            "classification_rule", "classification_confidence", "locality",
            "score_total", "score_tier", "has_phone", "has_website",
            "has_email", "has_social", "no_usable_contact",
            "duplicate_candidate", "confidence_band", "locality_assignment",
            "opportunity_relevant_count", "opportunity_observed_services",
            "phone", "website", "emails", "source_record_id",
        ])
        for rank, analysis in enumerate(top, start=1):
            rec = analysis.record
            pres = analysis.presence
            writer.writerow([
                rank, getattr(rec, "_db_id", None), rec.name, rec.category,
                analysis.classification.prospect_class,
                analysis.classification.rule,
                analysis.classification.confidence, rec.locality,
                analysis.score.total, analysis.score.tier,
                int(pres.has_phone), int(pres.has_website_field),
                int(pres.has_email), int(pres.has_social),
                int(pres.no_usable_contact),
                int(rec.duplicate_candidate),
                rec.confidence_band, rec.locality_assignment,
                analysis.indicators.relevant_count,
                ",".join(analysis.indicators.observed_opportunities),
                rec.phone, rec.website, ",".join(pres.emails), rec.source_record_id,
            ])
    return len(top)


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------

def run_analysis(
    db_path: str,
    output_dir: str,
    check_websites: bool = False,
    website_timeout: int = 10,
    website_delay: float = 1.0,
    cache_path: Optional[str] = None,
    top_n: int = 100,
) -> AnalysisResult:
    """
    Load the database, run the audit + analysis pipeline, and export CSVs.

    Read-only with respect to the database. All outputs are written to
    output_dir (created if needed).
    """
    os.makedirs(output_dir, exist_ok=True)

    checker = None
    if check_websites:
        checker = WebsiteChecker(
            enabled=True,
            timeout=website_timeout,
            delay=website_delay,
            cache_path=cache_path or os.path.join(output_dir, "website_check_cache.json"),
        )

    store = BusinessStore(db_path)
    try:
        records = load_all_records(store)
        audit = audit_database(store)
    finally:
        store.close()

    analyses = analyse_records(
        records,
        classification_config=ClassificationConfig(),
        scoring_config=ScoringConfig(),
        website_checker=checker,
    )

    # Deterministic ordering for exports: by score, then name, then id.
    ordered = sorted(
        analyses,
        key=lambda a: (
            -a.score.total,
            a.record.name or "",
            str(getattr(a.record, "_db_id", "") or ""),
        ),
    )

    prospects_path = os.path.join(output_dir, "prospects_categorized.csv")
    manual_path = os.path.join(output_dir, "records_requiring_manual_verification.csv")
    priority_path = os.path.join(
        output_dir, f"highest_priority_discovery_candidates_top{top_n}.csv"
    )

    n_prospects = write_prospects_csv(prospects_path, ordered)
    n_manual = write_manual_verification_csv(manual_path, analyses)
    n_priority = write_priority_candidates_csv(priority_path, analyses, top_n=top_n)

    return AnalysisResult(
        audit=audit,
        analyses=analyses,
        output_files={
            "prospects_categorized": prospects_path,
            "manual_verification": manual_path,
            "priority_candidates": priority_path,
        },
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Phase 2.2.7: business database audit and prospect analysis"
    )
    parser.add_argument(
        "--db", default="data/businesses.db",
        help="Path to the SQLite business database (default: data/businesses.db)",
    )
    parser.add_argument(
        "--output-dir", default="data/analysis",
        help="Directory for CSV exports (default: data/analysis)",
    )
    parser.add_argument(
        "--check-websites", action="store_true", default=False,
        help="Probe website accessibility (conservative, sequential, cached)",
    )
    parser.add_argument(
        "--website-timeout", type=int, default=10,
        help="Per-request timeout in seconds for website checks (default: 10)",
    )
    parser.add_argument(
        "--website-delay", type=float, default=1.0,
        help="Delay between website checks in seconds (default: 1.0)",
    )
    parser.add_argument(
        "--cache-path", default=None,
        help="Path to the website check cache JSON (default: <output-dir>/website_check_cache.json)",
    )
    parser.add_argument(
        "--top-n", type=int, default=100,
        help="Number of highest-priority candidates to export (default: 100)",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    import logging
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    global logger
    logger = logging.getLogger("business_finder.prospect_analyzer")

    args = _build_arg_parser().parse_args(argv)

    result = run_analysis(
        db_path=args.db,
        output_dir=args.output_dir,
        check_websites=args.check_websites,
        website_timeout=args.website_timeout,
        website_delay=args.website_delay,
        cache_path=args.cache_path,
        top_n=args.top_n,
    )

    audit = result.audit
    print("\n" + "=" * 62)
    print("PHASE 2.2.7 - PROSPECT ANALYSIS SUMMARY")
    print("=" * 62)
    print(f"Database           : {args.db}")
    print(f"Total records      : {audit.total_records}")
    print(f"Output directory   : {args.output_dir}")
    print()
    print("Records by source:")
    for item in audit.by_source:
        print(f"  - {item['source_name']}: {item['c']}")
    print()
    print("Records by locality:")
    for item in audit.by_locality:
        print(f"  - {item['locality']}: {item['c']}")
    print()
    print("Records by project category:")
    for item in audit.by_category:
        print(f"  - {item['category']}: {item['c']}")
    print()
    print("Records by confidence band:")
    for item in audit.by_confidence_band:
        print(f"  - {item['confidence_band'] or 'missing'}: {item['c']}")
    print()
    print("Records by locality assignment:")
    for item in audit.by_locality_assignment:
        print(f"  - {item['locality_assignment'] or 'missing'}: {item['c']}")
    print()
    print("Contact availability:")
    for key, value in audit.contact_availability.items():
        print(f"  - {key}: {value}")
    print()
    print(f"Records with missing address       : {audit.missing_address_count}")
    print(f"Records with incomplete address    : {audit.incomplete_address_count}")
    print(f"Duplicate candidates flagged       : {audit.duplicate_candidate_count}")
    print(f"Records with unknown operating status: {audit.unknown_operating_status_count}")
    print()
    print("Exports:")
    for label, path in result.output_files.items():
        print(f"  - {label}: {path}")
    print("=" * 62)
    return 0


if __name__ == "__main__":
    sys.exit(main())
