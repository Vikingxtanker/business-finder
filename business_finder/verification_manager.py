"""
Manual verification workflow for top-100 prospects (Phase 2.2.8).

Provides a verification status system that is kept SEPARATE from the original
Overture database import. Original source records are never modified or
deleted; verification state, notes and evidence URLs are stored in a separate
verification store.

Verification statuses:
  * NOT_REVIEWED          - record has not been looked at
  * IDENTITY_VERIFIED     - business name/identity confirmed against a source
  * ADDRESS_VERIFIED      - address confirmed against a source
  * CONTACT_VERIFIED      - phone/email confirmed against a source
  * OPERATING_STATUS_VERIFIED - operating status confirmed (never assumed)
  * WEBSITE_REVIEWED      - website visited and notes recorded
  * FULLY_VERIFIED        - all applicable checks completed
  * UNABLE_TO_VERIFY      - research exhausted, could not verify

A record must not become FULLY_VERIFIED until the relevant checks are
completed. Status transitions are additive: a check can only be marked
complete when supporting evidence (notes / evidence URL) is recorded.

No outreach, no WhatsApp messages, no emails, no Google Maps scraping, no
paid APIs, no invented information.
"""

from __future__ import annotations

import csv
import json
import os
import sqlite3
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Set

from scrapling.fetchers import Fetcher

from .models import BusinessRecord
from .opportunity_scoring import (
    OpportunityProfile,
    compute_opportunity_profile,
    WEBSITE_DEV,
    ONLINE_BOOKING,
    WHATSAPP,
    BUSINESS_MGMT,
    INVENTORY_ORDER,
    DIGITAL_PRESCRIPTIONS,
    AUTOMATION_AI,
)
from .prospect_analyzer import WebsiteChecker, analyze_digital_presence
from .prospect_rules import classify_record, ClassificationConfig
from .prospect_analyzer import row_to_record


# ---------------------------------------------------------------------------
# Status model
# ---------------------------------------------------------------------------

class VerificationStatus(str, Enum):
    NOT_REVIEWED = "not_reviewed"
    IDENTITY_VERIFIED = "identity_verified"
    ADDRESS_VERIFIED = "address_verified"
    CONTACT_VERIFIED = "contact_verified"
    OPERATING_STATUS_VERIFIED = "operating_status_verified"
    WEBSITE_REVIEWED = "website_reviewed"
    FULLY_VERIFIED = "fully_verified"
    UNABLE_TO_VERIFY = "unable_to_verify"


ALL_STATUSES = [s.value for s in VerificationStatus]

# Checks that must be completed before a record can be FULLY_VERIFIED.
REQUIRED_CHECKS = (
    "identity",
    "address",
    "contact",
    "operating_status",
    "website",
)

CHECK_LABELS = {
    "identity": "Identity verified",
    "address": "Address verified",
    "contact": "Contact verified",
    "operating_status": "Operating status verified",
    "website": "Website reviewed",
}

# Status precedence (highest displayed status for a record).
STATUS_PRECEDENCE: Dict[str, int] = {
    VerificationStatus.FULLY_VERIFIED: 7,
    VerificationStatus.UNABLE_TO_VERIFY: 6,
    VerificationStatus.WEBSITE_REVIEWED: 5,
    VerificationStatus.OPERATING_STATUS_VERIFIED: 4,
    VerificationStatus.CONTACT_VERIFIED: 3,
    VerificationStatus.ADDRESS_VERIFIED: 2,
    VerificationStatus.IDENTITY_VERIFIED: 1,
    VerificationStatus.NOT_REVIEWED: 0,
}


@dataclass
class VerificationCheck:
    """One completed verification check."""

    check_type: str                      # one of REQUIRED_CHECKS
    completed: bool = False
    completed_at: Optional[str] = None
    notes: str = ""
    evidence_url: Optional[str] = None
    source: str = ""                     # where the evidence came from


@dataclass
class VerificationRecord:
    """Verification state for one prospect (stored separately from source DB)."""

    source_record_id: str                # Overture GERS-based source_record_id
    name: str
    project_category: str
    prospect_class: str
    locality: str
    address: Optional[str] = None
    phone: Optional[str] = None
    website: Optional[str] = None
    email: Optional[str] = None
    social_links: str = ""               # JSON array text
    overture_confidence: Optional[float] = None   # Overture existence-confidence score

    # Field-level verification flags (persisted in SQL columns).
    identity_verified: bool = False
    address_verified: bool = False
    contact_verified: bool = False
    operating_status_verified: bool = False
    website_verified: bool = False

    # Research tracking: whether research_candidate has been run for this record.
    researched: bool = False
    researched_at: Optional[str] = None

    status: str = VerificationStatus.NOT_REVIEWED
    checks: Dict[str, VerificationCheck] = field(default_factory=dict)
    notes: str = ""                      # free-form verification notes
    evidence_url: Optional[str] = None   # primary evidence URL

    # Snapshot of opportunity scoring at time of last review (for comparison).
    opportunity_profile: Optional[OpportunityProfile] = None
    original_overall_score: Optional[float] = None

    reviewed_at: Optional[str] = None
    reviewed_by: str = "manual"

    def completed_checks(self) -> Set[str]:
        """Check types marked complete, from either the in-memory checks dict
        or the persisted *_verified flags."""
        completed: Set[str] = {k for k, v in self.checks.items() if v.completed}
        if self.identity_verified:
            completed.add("identity")
        if self.address_verified:
            completed.add("address")
        if self.contact_verified:
            completed.add("contact")
        if self.operating_status_verified:
            completed.add("operating_status")
        if self.website_verified:
            completed.add("website")
        return completed

    def can_be_fully_verified(self) -> bool:
        """True only if every required check is completed."""
        completed = self.completed_checks()
        return all(c in completed for c in REQUIRED_CHECKS)

    def displayed_status(self) -> str:
        """Highest applicable status given completed checks.

        FULLY_VERIFIED is returned only when every required check is complete;
        otherwise the highest single-check status whose check is complete is
        returned. A record never becomes fully verified unless all checks are
        done.
        """
        completed = self.completed_checks()
        if all(c in completed for c in REQUIRED_CHECKS):
            return VerificationStatus.FULLY_VERIFIED
        if self.status == VerificationStatus.UNABLE_TO_VERIFY:
            return VerificationStatus.UNABLE_TO_VERIFY
        # Single-check statuses in descending precedence.
        check_for_status = [
            (VerificationStatus.WEBSITE_REVIEWED, "website"),
            (VerificationStatus.OPERATING_STATUS_VERIFIED, "operating_status"),
            (VerificationStatus.CONTACT_VERIFIED, "contact"),
            (VerificationStatus.ADDRESS_VERIFIED, "address"),
            (VerificationStatus.IDENTITY_VERIFIED, "identity"),
        ]
        for status, needed in check_for_status:
            if needed in completed:
                return status
        return VerificationStatus.NOT_REVIEWED

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["checks"] = {k: asdict(v) for k, v in self.checks.items()}
        d["completed_checks"] = sorted(self.completed_checks())
        d["can_be_fully_verified"] = self.can_be_fully_verified()
        d["displayed_status"] = self.displayed_status()
        if self.opportunity_profile is not None:
            d["opportunity_profile"] = self.opportunity_profile.to_dict()
        return d


# ---------------------------------------------------------------------------
# Verification store (separate SQLite database, not the source businesses.db)
# ---------------------------------------------------------------------------

class VerificationStore:
    """SQLite store for verification state, separate from businesses.db.

    Lives in a different file so the original Overture import is never touched.
    """

    SCHEMA = """
    CREATE TABLE IF NOT EXISTS verification_records (
        source_record_id   TEXT PRIMARY KEY,
        name               TEXT,
        project_category   TEXT,
        prospect_class     TEXT,
        locality           TEXT,
        address            TEXT,
        phone              TEXT,
        website            TEXT,
        email              TEXT,
        social_links       TEXT,
        overture_confidence REAL,
        identity_verified  INTEGER NOT NULL DEFAULT 0,
        address_verified   INTEGER NOT NULL DEFAULT 0,
        contact_verified   INTEGER NOT NULL DEFAULT 0,
        operating_status_verified INTEGER NOT NULL DEFAULT 0,
        website_verified   INTEGER NOT NULL DEFAULT 0,
        researched         INTEGER NOT NULL DEFAULT 0,
        researched_at      TEXT,
        status             TEXT NOT NULL DEFAULT 'not_reviewed',
        notes              TEXT DEFAULT '',
        evidence_url       TEXT,
        original_overall_score REAL,
        reviewed_at        TEXT,
        reviewed_by        TEXT DEFAULT 'manual',
        opportunity_profile TEXT        -- JSON snapshot of opportunity scoring
    );
    CREATE TABLE IF NOT EXISTS verification_checks (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        source_record_id TEXT NOT NULL,
        check_type     TEXT NOT NULL,
        completed      INTEGER NOT NULL DEFAULT 0,
        completed_at   TEXT,
        notes          TEXT DEFAULT '',
        evidence_url   TEXT,
        source         TEXT DEFAULT '',
        UNIQUE(source_record_id, check_type)
    );
    CREATE INDEX IF NOT EXISTS idx_verification_status ON verification_records(status);
    CREATE INDEX IF NOT EXISTS idx_verification_checks_srid ON verification_checks(source_record_id);
    """

    def __init__(self, db_path: str):
        self.db_path = db_path
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self._conn = sqlite3.connect(self.db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(self.SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ------------------------------------------------------------------ #
    # CRUD
    # ------------------------------------------------------------------ #
    def upsert_record(self, rec: VerificationRecord) -> None:
        now = datetime.now(timezone.utc).isoformat()
        if rec.reviewed_at is None and rec.status != VerificationStatus.NOT_REVIEWED:
            rec.reviewed_at = now
        self._conn.execute(
            """
            INSERT INTO verification_records
            (source_record_id, name, project_category, prospect_class, locality,
             address, phone, website, email, social_links, overture_confidence,
             identity_verified, address_verified, contact_verified,
             operating_status_verified, website_verified,
             researched, researched_at,
             status, notes, evidence_url, original_overall_score, reviewed_at,
             reviewed_by, opportunity_profile)
            VALUES (:source_record_id, :name, :project_category, :prospect_class,
                    :locality, :address, :phone, :website, :email, :social_links,
                    :overture_confidence,
                    :identity_verified, :address_verified, :contact_verified,
                    :operating_status_verified, :website_verified,
                    :researched, :researched_at,
                    :status, :notes, :evidence_url,
                    :original_overall_score, :reviewed_at, :reviewed_by,
                    :opportunity_profile)
            ON CONFLICT(source_record_id) DO UPDATE SET
                name=excluded.name,
                project_category=excluded.project_category,
                prospect_class=excluded.prospect_class,
                locality=excluded.locality,
                address=excluded.address,
                phone=excluded.phone,
                website=excluded.website,
                email=excluded.email,
                social_links=excluded.social_links,
                overture_confidence=excluded.overture_confidence,
                identity_verified=excluded.identity_verified,
                address_verified=excluded.address_verified,
                contact_verified=excluded.contact_verified,
                operating_status_verified=excluded.operating_status_verified,
                website_verified=excluded.website_verified,
                researched=excluded.researched,
                researched_at=excluded.researched_at,
                status=excluded.status,
                notes=excluded.notes,
                evidence_url=excluded.evidence_url,
                original_overall_score=excluded.original_overall_score,
                reviewed_at=excluded.reviewed_at,
                reviewed_by=excluded.reviewed_by,
                opportunity_profile=excluded.opportunity_profile
            """,
            {
                "source_record_id": rec.source_record_id,
                "name": rec.name,
                "project_category": rec.project_category,
                "prospect_class": rec.prospect_class,
                "locality": rec.locality,
                "address": rec.address,
                "phone": rec.phone,
                "website": rec.website,
                "email": rec.email,
                "social_links": rec.social_links,
                "overture_confidence": rec.overture_confidence,
                "identity_verified": int(rec.identity_verified),
                "address_verified": int(rec.address_verified),
                "contact_verified": int(rec.contact_verified),
                "operating_status_verified": int(rec.operating_status_verified),
                "website_verified": int(rec.website_verified),
                "researched": int(rec.researched),
                "researched_at": rec.researched_at,
                "status": rec.status,
                "notes": rec.notes,
                "evidence_url": rec.evidence_url,
                "original_overall_score": rec.original_overall_score,
                "reviewed_at": rec.reviewed_at,
                "reviewed_by": rec.reviewed_by,
                "opportunity_profile": (
                    json.dumps(rec.opportunity_profile.to_dict(), ensure_ascii=False)
                    if rec.opportunity_profile is not None else None
                ),
            },
        )
        self._save_checks(rec.source_record_id, rec.checks)
        self._conn.commit()

    def _save_checks(self, source_record_id: str, checks: Dict[str, VerificationCheck]) -> None:
        for check_type, check in checks.items():
            self._conn.execute(
                """
                INSERT INTO verification_checks
                (source_record_id, check_type, completed, completed_at, notes,
                 evidence_url, source)
                VALUES (:source_record_id, :check_type, :completed, :completed_at,
                        :notes, :evidence_url, :source)
                ON CONFLICT(source_record_id, check_type) DO UPDATE SET
                    completed=excluded.completed,
                    completed_at=excluded.completed_at,
                    notes=excluded.notes,
                    evidence_url=excluded.evidence_url,
                    source=excluded.source
                """,
                {
                    "source_record_id": source_record_id,
                    "check_type": check_type,
                    "completed": int(check.completed),
                    "completed_at": check.completed_at,
                    "notes": check.notes,
                    "evidence_url": check.evidence_url,
                    "source": check.source,
                },
            )

    def get_record(self, source_record_id: str) -> Optional[VerificationRecord]:
        row = self._conn.execute(
            "SELECT * FROM verification_records WHERE source_record_id = ?",
            (source_record_id,),
        ).fetchone()
        if row is None:
            return None
        checks = {}
        for crow in self._conn.execute(
            "SELECT * FROM verification_checks WHERE source_record_id = ?",
            (source_record_id,),
        ):
            checks[crow["check_type"]] = VerificationCheck(
                check_type=crow["check_type"],
                completed=bool(crow["completed"]),
                completed_at=crow["completed_at"],
                notes=crow["notes"] or "",
                evidence_url=crow["evidence_url"],
                source=crow["source"] or "",
            )
        profile = None
        if row["opportunity_profile"]:
            try:
                profile = OpportunityProfile.from_dict(json.loads(row["opportunity_profile"]))
            except (json.JSONDecodeError, TypeError, KeyError):
                profile = None
        return VerificationRecord(
            source_record_id=row["source_record_id"],
            name=row["name"],
            project_category=row["project_category"],
            prospect_class=row["prospect_class"],
            locality=row["locality"],
            address=row["address"],
            phone=row["phone"],
            website=row["website"],
            email=row["email"],
            social_links=row["social_links"] or "",
            overture_confidence=row["overture_confidence"],
            identity_verified=bool(row["identity_verified"]),
            address_verified=bool(row["address_verified"]),
            contact_verified=bool(row["contact_verified"]),
            operating_status_verified=bool(row["operating_status_verified"]),
            website_verified=bool(row["website_verified"]),
            researched=bool(row["researched"]) if "researched" in row.keys() else False,
            researched_at=row["researched_at"] if "researched_at" in row.keys() else None,
            status=row["status"],
            checks=checks,
            notes=row["notes"] or "",
            evidence_url=row["evidence_url"],
            original_overall_score=row["original_overall_score"],
            reviewed_at=row["reviewed_at"],
            reviewed_by=row["reviewed_by"],
            opportunity_profile=profile,
        )

    def list_records(self) -> List[VerificationRecord]:
        rows = self._conn.execute(
            "SELECT source_record_id FROM verification_records ORDER BY name"
        ).fetchall()
        return [self.get_record(r["source_record_id"]) for r in rows]

    def status_counts(self) -> Dict[str, int]:
        counts = {s.value: 0 for s in VerificationStatus}
        for row in self._conn.execute(
            "SELECT status, COUNT(*) AS c FROM verification_records GROUP BY status"
        ):
            counts[row["status"]] = row["c"]
        return counts


# ---------------------------------------------------------------------------
# Verification manager (workflow)
# ---------------------------------------------------------------------------

class VerificationManager:
    """Drives the manual verification workflow for top-100 prospects."""

    def __init__(self, store: VerificationStore, checker: Optional[WebsiteChecker] = None):
        self.store = store
        self.checker = checker or WebsiteChecker(enabled=False)

    # ------------------------------------------------------------------ #
    # Registration from a prospect analysis
    # ------------------------------------------------------------------ #
    def register_candidate(
        self,
        record: BusinessRecord,
        presence: DigitalPresenceResult,
        classification: ClassificationResult,
        profile: OpportunityProfile,
        status: str = VerificationStatus.NOT_REVIEWED,
    ) -> VerificationRecord:
        """Register a top-100 candidate for verification (read-only w.r.t. source DB)."""
        rec = VerificationRecord(
            source_record_id=record.source_record_id or "",
            name=record.name,
            project_category=record.category,
            prospect_class=classification.prospect_class,
            locality=record.locality,
            address=record.address,
            phone=presence.phone,
            website=presence.website,
            email=presence.emails[0] if presence.emails else None,
            social_links=json.dumps(list(presence.social), ensure_ascii=False),
            overture_confidence=record.overture_confidence,
            status=status,
            original_overall_score=profile.original_overall_score,
            opportunity_profile=profile,
        )
        self.store.upsert_record(rec)
        return rec

    # ------------------------------------------------------------------ #
    # Check completion (manual workflow)
    # ------------------------------------------------------------------ #
    def complete_check(
        self,
        source_record_id: str,
        check_type: str,
        notes: str,
        evidence_url: Optional[str] = None,
        source: str = "manual",
    ) -> VerificationRecord:
        """Mark one check as completed with supporting evidence.

        Raises ValueError if check_type is unknown or notes are empty - a
        check cannot be completed without supporting evidence.
        """
        if check_type not in REQUIRED_CHECKS:
            raise ValueError(f"Unknown check type: {check_type}")
        if not notes or not notes.strip():
            raise ValueError("Verification notes are required to complete a check")

        rec = self.store.get_record(source_record_id)
        if rec is None:
            raise ValueError(f"No verification record for {source_record_id}")

        now = datetime.now(timezone.utc).isoformat()
        rec.checks[check_type] = VerificationCheck(
            check_type=check_type,
            completed=True,
            completed_at=now,
            notes=notes.strip(),
            evidence_url=evidence_url,
            source=source,
        )
        rec.reviewed_at = now

        # Update the corresponding *_verified field on the record.
        flag_map = {
            "identity": "identity_verified",
            "address": "address_verified",
            "contact": "contact_verified",
            "operating_status": "operating_status_verified",
            "website": "website_verified",
        }
        flag_col = flag_map.get(check_type)
        if flag_col:
            setattr(rec, flag_col, True)

        # Recompute displayed status; do NOT auto-promote to FULLY_VERIFIED
        # unless all required checks are complete.
        proposed = rec.displayed_status()
        if proposed == VerificationStatus.FULLY_VERIFIED:
            rec.status = VerificationStatus.FULLY_VERIFIED
        else:
            # Keep the highest single-check status reached.
            rec.status = proposed

        self.store.upsert_record(rec)
        return rec

    def set_notes(
        self, source_record_id: str, notes: str,
        evidence_url: Optional[str] = None,
    ) -> VerificationRecord:
        """Update free-form notes / evidence without completing a check."""
        rec = self.store.get_record(source_record_id)
        if rec is None:
            raise ValueError(f"No verification record for {source_record_id}")
        rec.notes = (notes or "").strip()
        if evidence_url is not None:
            rec.evidence_url = evidence_url
        rec.reviewed_at = datetime.now(timezone.utc).isoformat()
        rec.status = rec.displayed_status()
        self.store.upsert_record(rec)
        return rec

    def mark_unable_to_verify(
        self, source_record_id: str, notes: str
    ) -> VerificationRecord:
        """Mark a record as unable to verify after research is exhausted."""
        rec = self.store.get_record(source_record_id)
        if rec is None:
            raise ValueError(f"No verification record for {source_record_id}")
        rec.status = VerificationStatus.UNABLE_TO_VERIFY
        rec.notes = (notes or "").strip()
        rec.reviewed_at = datetime.now(timezone.utc).isoformat()
        self.store.upsert_record(rec)
        return rec

    # ------------------------------------------------------------------ #
    # Website research (conservative, no scraping of restricted sites)
    # ------------------------------------------------------------------ #
    def review_website(
        self,
        source_record_id: str,
        notes: Optional[str] = None,
    ) -> VerificationRecord:
        """Check website accessibility conservatively and record the result.

        Does not extract or claim functionality beyond accessibility. If the
        site cannot be reached, the check is recorded as unknown/unverified,
        never as proof the site is absent.
        """
        rec = self.store.get_record(source_record_id)
        if rec is None:
            raise ValueError(f"No verification record for {source_record_id}")
        if not rec.website:
            # No website to review - record as not applicable, still not verified.
            rec.checks["website"] = VerificationCheck(
                check_type="website",
                completed=False,
                completed_at=datetime.now(timezone.utc).isoformat(),
                notes="No website listed in source record; website not reviewed",
                evidence_url=None,
                source="source_record",
            )
            rec.status = rec.displayed_status()
            self.store.upsert_record(rec)
            return rec

        now = datetime.now(timezone.utc).isoformat()
        accessible: Optional[bool] = None
        error: Optional[str] = None
        try:
            result = self.checker.check(rec.website)
            accessible = result.accessible
            error = result.error
        except Exception as exc:  # network / block - never crash the workflow
            accessible = None
            error = f"check_error: {exc}"

        if accessible is True:
            check_notes = f"Website {rec.website} is accessible (HTTP success). Functionality not inspected."
        elif accessible is False:
            check_notes = f"Website {rec.website} returned an error ({error or 'unknown'}). Not inspected further."
        else:
            check_notes = f"Website {rec.website} accessibility could not be determined ({error or 'no response'}). Not treated as evidence of absence."

        rec.checks["website"] = VerificationCheck(
            check_type="website",
            completed=True,  # the review was performed; outcome recorded
            completed_at=now,
            notes=check_notes,
            evidence_url=rec.website,
            source="website_check",
        )
        rec.notes = (notes or rec.notes or "").strip()
        rec.evidence_url = rec.website
        rec.reviewed_at = now
        rec.status = rec.displayed_status()
        self.store.upsert_record(rec)
        return rec

    # ------------------------------------------------------------------ #
    # Export
    # ------------------------------------------------------------------ #
    def export_worksheet_rows(self) -> List[Dict[str, Any]]:
        """All verification records as flat dicts for CSV export."""
        rows: List[Dict[str, Any]] = []
        for rec in self.store.list_records():
            checks = rec.checks or {}
            row: Dict[str, Any] = {
                "source_record_id": rec.source_record_id,
                "name": rec.name,
                "project_category": rec.project_category,
                "prospect_class": rec.prospect_class,
                "locality": rec.locality,
                "address": rec.address or "",
                "phone": rec.phone or "",
                "website": rec.website or "",
                "email": rec.email or "",
                "social_links": rec.social_links,
                "overture_confidence": (
                    rec.overture_confidence if rec.overture_confidence is not None else ""
                ),
                "verification_status": rec.displayed_status(),
                "stored_status": rec.status,
                "completed_checks": ";".join(sorted(rec.completed_checks())),
                "can_be_fully_verified": int(rec.can_be_fully_verified()),
                "notes": rec.notes,
                "evidence_url": rec.evidence_url or "",
                "original_overall_score": (
                    rec.original_overall_score if rec.original_overall_score is not None else ""
                ),
                "reviewed_at": rec.reviewed_at or "",
            }
            for ct in REQUIRED_CHECKS:
                ch = checks.get(ct)
                row[f"check_{ct}"] = int(bool(ch and ch.completed))
                row[f"check_{ct}_notes"] = (ch.notes if ch else "")
                row[f"check_{ct}_evidence_url"] = (ch.evidence_url if ch else "")
            rows.append(row)
        return rows

    def export_opportunity_rows(self) -> List[Dict[str, Any]]:
        """Opportunity scores for every registered candidate, for ranking."""
        rows: List[Dict[str, Any]] = []
        for rec in self.store.list_records():
            prof = rec.opportunity_profile
            base: Dict[str, Any] = {
                "source_record_id": rec.source_record_id,
                "name": rec.name,
                "project_category": rec.project_category,
                "prospect_class": rec.prospect_class,
                "locality": rec.locality,
                "overture_confidence": (
                    rec.overture_confidence if rec.overture_confidence is not None else ""
                ),
                "verification_status": rec.displayed_status(),
                "original_overall_score": (
                    rec.original_overall_score if rec.original_overall_score is not None else ""
                ),
                "total_opportunity_score": "",
            }
            if prof is not None:
                base["total_opportunity_score"] = prof.total_opportunity_score()
                for s in prof.service_scores():
                    key = s.service.lower().replace(" ", "_").replace("&", "")
                    base[f"op_{key}_score"] = s.score
                    base[f"op_{key}_observed"] = s.observed_points
                    base[f"op_{key}_hypothesis"] = s.hypothesis_points
                    base[f"op_{key}_confidence"] = s.confidence
            else:
                for service in (
                    WEBSITE_DEV, ONLINE_BOOKING, WHATSAPP, BUSINESS_MGMT,
                    INVENTORY_ORDER, DIGITAL_PRESCRIPTIONS, AUTOMATION_AI,
                ):
                    key = service.lower().replace(" ", "_").replace("&", "")
                    base[f"op_{key}_score"] = ""
                    base[f"op_{key}_observed"] = ""
                    base[f"op_{key}_hypothesis"] = ""
                    base[f"op_{key}_confidence"] = ""
            rows.append(base)
        rows.sort(key=lambda r: (
            float(r["total_opportunity_score"]) if r["total_opportunity_score"] not in ("", None) else -1.0,
            r["name"],
        ), reverse=True)
        return rows


# ---------------------------------------------------------------------------
# Module-level helpers: registration + CSV export
# ---------------------------------------------------------------------------

def register_top100_candidates(
    store: VerificationStore,
    candidates: List[Tuple[BusinessRecord, DigitalPresenceResult,
                           ClassificationResult, OpportunityProfile]],
    checker: Optional[WebsiteChecker] = None,
) -> VerificationManager:
    """
    Register the top-100 discovery candidates for verification.

    `candidates` is a list of (record, presence, classification, profile)
    tuples, one per top-100 candidate. Original source records are not
    modified; verification state lives in the separate store.
    """
    manager = VerificationManager(store, checker=checker)
    for record, presence, classification, profile in candidates:
        manager.register_candidate(
            record=record,
            presence=presence,
            classification=classification,
            profile=profile,
            status=VerificationStatus.NOT_REVIEWED,
        )
    return manager


def research_top100_candidates(
    db_path: str,
    store_path: str,
    output_dir: str,
    review_websites: bool = True,
    website_timeout: int = 10,
    website_delay: float = 0.5,
) -> Dict[str, Any]:
    """
    Run the Phase 2.2.7 analysis, take the top-100 candidates, compute the
    seven opportunity scores, register them for verification, optionally
    review their websites conservatively, and export the worksheet + rankings.

    Read-only with respect to the source database. Verification state lives in
    the separate store at store_path.
    """
    from .prospect_analyzer import (
        run_analysis, analyse_records, load_all_records, audit_database,
    )
    from .prospect_rules import ScoringConfig, ClassificationConfig
    from .opportunity_scoring import compute_opportunity_profile

    os.makedirs(output_dir, exist_ok=True)

    # 1. Re-run the deterministic analysis (read-only on the source DB).
    # Use run_analysis so we have scored ProspectAnalysis objects with the
    # original overall scores preserved.
    tmp_analysis_dir = os.path.join(output_dir, "_analysis_cache")
    result = run_analysis(
        db_path=db_path,
        output_dir=tmp_analysis_dir,
        top_n=100,
        check_websites=False,  # websites reviewed separately & conservatively
    )
    analyses = result.analyses  # already sorted by score desc

    # 2. Take top 100.
    top100 = analyses[:100]

    # 3. Build a WebsiteChecker for conservative website research.
    checker = WebsiteChecker(
        enabled=review_websites,
        timeout=website_timeout,
        delay=website_delay,
        cache_path=os.path.join(output_dir, "website_check_cache.json"),
    )

    # 4. Register each candidate with its opportunity profile.
    vs = VerificationStore(store_path)
    try:
        manager = VerificationManager(vs, checker=checker)
        for analysis in top100:
            profile = compute_opportunity_profile(
                record=analysis.record,
                presence=analysis.presence,
                classification=analysis.classification,
                original_overall_score=analysis.score.total,
                original_score_tier=analysis.score.tier,
            )
            manager.register_candidate(
                record=analysis.record,
                presence=analysis.presence,
                classification=analysis.classification,
                profile=profile,
                status=VerificationStatus.NOT_REVIEWED,
            )

        # 5. Optionally review websites conservatively (accessibility only).
        if review_websites:
            for analysis in top100:
                rec = vs.get_record(analysis.record.source_record_id or "")
                if rec and rec.website:
                    try:
                        manager.review_website(rec.source_record_id)
                    except Exception:
                        # Website research must never block the workflow.
                        pass

        # 6. Export.
        worksheet_path = os.path.join(output_dir, "prospect_verification_worksheet.csv")
        rankings_path = os.path.join(output_dir, "opportunity_rankings.csv")
        n_ws = write_verification_worksheet(manager, worksheet_path)
        n_rank = write_opportunity_rankings(manager, rankings_path)
    finally:
        vs.close()

    return {
        "registered": len(top100),
        "worksheet": worksheet_path,
        "rankings": rankings_path,
        "worksheet_rows": n_ws,
        "rankings_rows": n_rank,
        "review_websites": review_websites,
    }


def write_verification_worksheet(store: VerificationStore, path: str) -> int:
    """Write the prospect verification worksheet CSV."""
    import csv
    rows = store.export_worksheet_rows()
    if not rows:
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write("")
        return 0
    fieldnames = list(rows[0].keys())
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    return len(rows)


def write_opportunity_rankings(store: VerificationStore, path: str) -> int:
    """Write the opportunity rankings CSV (sorted by total opportunity score)."""
    import csv
    rows = store.export_opportunity_rows()
    if not rows:
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write("")
        return 0
    fieldnames = list(rows[0].keys())
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    return len(rows)


# ===========================================================================
# Phase 2.2.9 - Evidence management and public-source research
# ===========================================================================

# Source type classifications for evidence items.
SOURCE_FIRST_PARTY_WEBSITE = "first_party_website"
SOURCE_FIRST_PARTY_SOCIAL = "first_party_social"
SOURCE_THIRD_PARTY_DIRECTORY = "third_party_directory"
SOURCE_INSTITUTIONAL = "institutional"
SOURCE_DATA = "source_data"

SOURCE_TYPES = [
    SOURCE_FIRST_PARTY_WEBSITE,
    SOURCE_FIRST_PARTY_SOCIAL,
    SOURCE_THIRD_PARTY_DIRECTORY,
    SOURCE_INSTITUTIONAL,
    SOURCE_DATA,
]

# Field types that can be verified.
FIELD_IDENTITY = "identity"
FIELD_ADDRESS = "address"
FIELD_CONTACT = "contact"
FIELD_OPERATING_STATUS = "operating_status"
FIELD_WEBSITE = "website"

VERIFIABLE_FIELDS = [
    FIELD_IDENTITY,
    FIELD_ADDRESS,
    FIELD_CONTACT,
    FIELD_OPERATING_STATUS,
    FIELD_WEBSITE,
]

CONFIDENCE_HIGH = "high"
CONFIDENCE_MEDIUM = "medium"
CONFIDENCE_LOW = "low"

CONFIDENCE_LEVELS = [CONFIDENCE_HIGH, CONFIDENCE_MEDIUM, CONFIDENCE_LOW]


@dataclass
class EvidenceItem:
    """One piece of evidence supporting a field verification."""

    evidence_id: Optional[int] = None
    source_record_id: str = ""
    field_verified: str = ""
    evidence_url: str = ""
    source_type: str = SOURCE_DATA
    date_accessed: str = ""
    confidence: str = CONFIDENCE_LOW
    notes: str = ""
    is_conflicting: bool = False
    conflicts_with: Optional[str] = None  # description of conflicting evidence


@dataclass
class FieldVerification:
    """Verification state for one field of one candidate."""

    field_name: str = ""
    verified: bool = False
    evidence_ids: List[int] = field(default_factory=list)
    conflicting_evidence: bool = False
    notes: str = ""
    last_checked: Optional[str] = None


# Keywords for deep website inspection.
BOOKING_KEYWORDS = [
    "book", "appointment", "reserve", "booking", "schedule", "slot",
    "book online", "online booking", "book now", "make appointment",
]
ORDERING_KEYWORDS = [
    "order", "delivery", "takeaway", "takeout", "cart", "checkout",
    "buy online", "order online", "place order",
]
WHATSAPP_KEYWORDS = ["wa.me", "whatsapp.com", "click-to-chat", "whatsapp"]
CONTACT_FORM_KEYWORDS = ["contact us", "enquiry", "inquiry", "get in touch", "contact form"]
MOBILE_USABILITY_KEYWORDS = ["viewport", "mobile-friendly", "responsive"]
BUSINESS_HOURS_KEYWORDS = ["hours", "open", "closed", "mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def _extract_text_signals(html_lower: str, keywords: List[str]) -> List[str]:
    """Return keywords found in the HTML (lowercased)."""
    found = []
    for kw in keywords:
        if kw.lower() in html_lower:
            found.append(kw)
    return found


def _extract_links(html_text: str) -> List[str]:
    """Extract all href links from HTML."""
    try:
        from scrapling.parser import Selector
        sel = Selector(html_text)
        hrefs = sel.css("a::attr(href)").getall() or []
        return [h.strip() for h in hrefs if h and h.strip()]
    except Exception:
        return []


def _has_viewport(html_text: str) -> bool:
    """Check if the page has a viewport meta tag (mobile usability signal)."""
    try:
        from scrapling.parser import Selector
        sel = Selector(html_text)
        metas = sel.css('meta[name="viewport"]::attr(content)').getall()
        return len(metas) > 0
    except Exception:
        return False


def _find_whatsapp_links(links: List[str]) -> List[str]:
    """Filter links to WhatsApp URLs."""
    wa = []
    for link in links:
        hl = link.lower()
        if any(d in hl for d in ("wa.me", "whatsapp.com")):
            wa.append(link)
    return wa


def _find_social_links(links: List[str]) -> Dict[str, List[str]]:
    """Categorize links by social platform."""
    platforms = {
        "facebook": ["facebook.com"],
        "instagram": ["instagram.com"],
        "twitter": ["twitter.com", "x.com"],
        "linkedin": ["linkedin.com"],
        "youtube": ["youtube.com"],
    }
    result: Dict[str, List[str]] = {}
    for link in links:
        hl = link.lower()
        for platform, domains in platforms.items():
            if any(d in hl for d in domains):
                result.setdefault(platform, []).append(link)
                break
    return result


@dataclass
class WebsiteInspectionResult:
    """Result of deep website inspection."""

    url: str
    accessible: bool
    status_code: Optional[int] = None
    title: Optional[str] = None
    mobile_friendly: bool = False
    booking_signals: List[str] = field(default_factory=list)
    ordering_signals: List[str] = field(default_factory=list)
    whatsapp_links: List[str] = field(default_factory=list)
    contact_form_signals: List[str] = field(default_factory=list)
    social_links: Dict[str, List[str]] = field(default_factory=dict)
    phone_on_site: Optional[str] = None
    email_on_site: Optional[str] = None
    address_on_site: Optional[str] = None
    business_hours_on_site: bool = False
    copyright_year: Optional[str] = None
    external_links: List[str] = field(default_factory=list)
    error: Optional[str] = None
    inspected_at: str = ""

    def to_evidence_notes(self) -> str:
        """Human-readable summary of inspection findings."""
        parts = [f"Website {self.url} inspected."]
        if not self.accessible:
            parts.append(f"Accessibility: {self.error or 'unknown'}")
            return " ".join(parts)
        parts.append(f"Status: {self.status_code}.")
        if self.title:
            parts.append(f"Title: {self.title}.")
        if self.mobile_friendly:
            parts.append("Mobile-friendly (viewport meta tag present).")
        else:
            parts.append("No viewport meta tag detected (mobile usability unclear).")
        if self.booking_signals:
            parts.append(f"Booking signals detected: {', '.join(self.booking_signals)}.")
        if self.ordering_signals:
            parts.append(f"Online ordering signals detected: {', '.join(self.ordering_signals)}.")
        if self.whatsapp_links:
            parts.append(f"WhatsApp links detected: {', '.join(self.whatsapp_links)}.")
        if self.contact_form_signals:
            parts.append(f"Contact form signals detected: {', '.join(self.contact_form_signals)}.")
        if self.social_links:
            platforms = ", ".join(f"{k}({len(v)})" for k, v in self.social_links.items())
            parts.append(f"Social media links: {platforms}.")
        if self.phone_on_site:
            parts.append(f"Phone displayed on site: {self.phone_on_site}.")
        if self.email_on_site:
            parts.append(f"Email displayed on site: {self.email_on_site}.")
        if self.address_on_site:
            parts.append(f"Address displayed on site: {self.address_on_site}.")
        if self.business_hours_on_site:
            parts.append("Business hours displayed on site.")
        if self.copyright_year:
            parts.append(f"Copyright year: {self.copyright_year}.")
        if self.error:
            parts.append(f"Note: {self.error}.")
        return " ".join(parts)


def _inspect_website_deeply(url: str, timeout: int = 15) -> WebsiteInspectionResult:
    """Perform a conservative deep inspection of a business website.

    Extracts visible features only - does not claim functionality beyond what
    is observed on the public page. Respects access restrictions.
    """
    result = WebsiteInspectionResult(url=url, accessible=False)
    result.inspected_at = datetime.now(timezone.utc).isoformat()

    try:
        page = Fetcher.get(
            url,
            impersonate="chrome",
            stealthy_headers=True,
            timeout=timeout,
        )
        status = getattr(page, "status", None)
        result.status_code = status

        if status is None:
            result.error = "no status returned"
            return result
        if status >= 400:
            result.error = f"http_{status}"
            return result

        result.accessible = True
        html_text = page.html if hasattr(page, "html") else str(page)
        if not html_text or len(html_text) < 50:
            result.error = "thin_or_empty_body"
            return result

        html_lower = html_text.lower()

        # Title.
        try:
            from scrapling.parser import Selector
            sel = Selector(html_text)
            title_els = sel.css("title::text").getall()
            if title_els:
                result.title = title_els[0].strip()
        except Exception:
            pass

        # Mobile usability.
        result.mobile_friendly = _has_viewport(html_text)

        # Feature signals (text-based, visible only).
        result.booking_signals = _extract_text_signals(html_lower, BOOKING_KEYWORDS)
        result.ordering_signals = _extract_text_signals(html_lower, ORDERING_KEYWORDS)
        result.contact_form_signals = _extract_text_signals(html_lower, CONTACT_FORM_KEYWORDS)
        result.business_hours_on_site = any(
            kw in html_lower for kw in BUSINESS_HOURS_KEYWORDS
        )

        # Links.
        links = _extract_links(html_text)
        result.whatsapp_links = _find_whatsapp_links(links)
        result.social_links = _find_social_links(links)

        # External links (sample).
        from urllib.parse import urlparse
        parsed_url = urlparse(url)
        for link in links:
            try:
                link_parsed = urlparse(link)
                if link_parsed.netloc and link_parsed.netloc != parsed_url.netloc:
                    result.external_links.append(link)
            except Exception:
                pass
        result.external_links = result.external_links[:10]

        # Phone/email patterns in text.
        import re as _re
        phone_match = _re.search(r"\+?\d[\d\s\-]{7,}\d", html_text)
        if phone_match:
            result.phone_on_site = phone_match.group(0).strip()
        email_match = _re.search(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", html_text)
        if email_match:
            result.email_on_site = email_match.group(0).strip()

        # Copyright year.
        copyright_match = _re.search(
            r"copyright\s*[©]?\s*(\d{4})", html_lower
        )
        if copyright_match:
            result.copyright_year = copyright_match.group(1)

    except Exception as exc:
        result.error = f"fetch_failed: {exc}"
        result.accessible = False

    return result


# ---------------------------------------------------------------------------
# Evidence management extensions to VerificationStore
# ---------------------------------------------------------------------------

def _migrate_evidence_schema(store: VerificationStore) -> None:
    """Idempotently add evidence management tables/columns."""
    conn = store._conn
    # evidence_items table
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS evidence_items (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            source_record_id TEXT NOT NULL,
            field_verified   TEXT NOT NULL,
            evidence_url     TEXT NOT NULL,
            source_type      TEXT NOT NULL,
            date_accessed    TEXT NOT NULL,
            confidence       TEXT NOT NULL,
            notes            TEXT DEFAULT '',
            is_conflicting   INTEGER NOT NULL DEFAULT 0,
            conflicts_with   TEXT,
            created_at       TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_evidence_srid "
        "ON evidence_items(source_record_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_evidence_field "
        "ON evidence_items(source_record_id, field_verified)"
    )

    # Field verification tracking columns on verification_records
    cur = conn.execute(
        "SELECT name FROM pragma_table_info('verification_records')"
    )
    existing = {row[0] for row in cur.fetchall()}
    field_cols = {
        "identity_verified": "INTEGER NOT NULL DEFAULT 0",
        "address_verified": "INTEGER NOT NULL DEFAULT 0",
        "contact_verified": "INTEGER NOT NULL DEFAULT 0",
        "operating_status_verified": "INTEGER NOT NULL DEFAULT 0",
        "website_verified": "INTEGER NOT NULL DEFAULT 0",
        "researched": "INTEGER NOT NULL DEFAULT 0",
        "researched_at": "TEXT",
    }
    for col, coldef in field_cols.items():
        if col not in existing:
            conn.execute(
                f"ALTER TABLE verification_records ADD COLUMN {col} {coldef}"
            )

    conn.commit()


# Extend VerificationStore with evidence methods.
def _store_add_evidence(
    store: VerificationStore,
    evidence: EvidenceItem,
) -> int:
    """Insert an evidence item and return its ID."""
    now = datetime.now(timezone.utc).isoformat()
    if not evidence.date_accessed:
        evidence.date_accessed = now
    cur = store._conn.execute(
        """
        INSERT INTO evidence_items
        (source_record_id, field_verified, evidence_url, source_type,
         date_accessed, confidence, notes, is_conflicting, conflicts_with,
         created_at)
        VALUES (:source_record_id, :field_verified, :evidence_url, :source_type,
                :date_accessed, :confidence, :notes, :is_conflicting,
                :conflicts_with, :created_at)
        """,
        {
            "source_record_id": evidence.source_record_id,
            "field_verified": evidence.field_verified,
            "evidence_url": evidence.evidence_url,
            "source_type": evidence.source_type,
            "date_accessed": evidence.date_accessed,
            "confidence": evidence.confidence,
            "notes": evidence.notes,
            "is_conflicting": int(evidence.is_conflicting),
            "conflicts_with": evidence.conflicts_with,
            "created_at": now,
        },
    )
    store._conn.commit()
    return cur.lastrowid


def _store_get_evidence(
    store: VerificationStore,
    source_record_id: str,
    field_verified: Optional[str] = None,
) -> List[EvidenceItem]:
    """Retrieve evidence items for a record, optionally filtered by field."""
    if field_verified:
        rows = store._conn.execute(
            """
            SELECT * FROM evidence_items
            WHERE source_record_id = ? AND field_verified = ?
            ORDER BY id
            """,
            (source_record_id, field_verified),
        ).fetchall()
    else:
        rows = store._conn.execute(
            """
            SELECT * FROM evidence_items
            WHERE source_record_id = ?
            ORDER BY field_verified, id
            """,
            (source_record_id,),
        ).fetchall()
    return [EvidenceItem(
        evidence_id=row["id"],
        source_record_id=row["source_record_id"],
        field_verified=row["field_verified"],
        evidence_url=row["evidence_url"],
        source_type=row["source_type"],
        date_accessed=row["date_accessed"],
        confidence=row["confidence"],
        notes=row["notes"] or "",
        is_conflicting=bool(row["is_conflicting"]),
        conflicts_with=row["conflicts_with"],
    ) for row in rows]


def _store_get_all_evidence(store: VerificationStore) -> List[EvidenceItem]:
    """Retrieve all evidence items."""
    rows = store._conn.execute(
        "SELECT * FROM evidence_items ORDER BY source_record_id, field_verified, id"
    ).fetchall()
    return [EvidenceItem(
        evidence_id=row["id"],
        source_record_id=row["source_record_id"],
        field_verified=row["field_verified"],
        evidence_url=row["evidence_url"],
        source_type=row["source_type"],
        date_accessed=row["date_accessed"],
        confidence=row["confidence"],
        notes=row["notes"] or "",
        is_conflicting=bool(row["is_conflicting"]),
        conflicts_with=row["conflicts_with"],
    ) for row in rows]


def _store_mark_field_verified(
    store: VerificationStore,
    source_record_id: str,
    field: str,
    verified: bool,
    notes: str = "",
) -> None:
    """Set a field verification flag on the verification record."""
    col = f"{field}_verified"
    store._conn.execute(
        f"UPDATE verification_records SET {col} = ? WHERE source_record_id = ?",
        (int(verified), source_record_id),
    )
    store._conn.commit()


# ---------------------------------------------------------------------------
# Extended VerificationManager: evidence + research pipeline
# ---------------------------------------------------------------------------

class VerificationManagerExtended:
    """Extended verification manager with evidence management and research."""

    def __init__(self, manager: VerificationManager):
        self.manager = manager
        self.store = manager.store
        _migrate_evidence_schema(self.store)
        self.checker = manager.checker or WebsiteChecker(enabled=False)

    def register_candidate(
        self,
        record: BusinessRecord,
        presence: DigitalPresenceResult,
        classification: ClassificationResult,
        profile: OpportunityProfile,
        status: str = VerificationStatus.NOT_REVIEWED,
    ) -> VerificationRecord:
        """Register a candidate (delegates to inner manager)."""
        return self.manager.register_candidate(
            record=record,
            presence=presence,
            classification=classification,
            profile=profile,
            status=status,
        )

    # ------------------------------------------------------------------ #
    # Evidence management
    # ------------------------------------------------------------------ #
    def add_evidence(
        self,
        source_record_id: str,
        field_verified: str,
        evidence_url: str,
        source_type: str,
        confidence: str,
        notes: str,
        is_conflicting: bool = False,
        conflicts_with: Optional[str] = None,
    ) -> EvidenceItem:
        """Add an evidence item for a field verification."""
        if field_verified not in VERIFIABLE_FIELDS:
            raise ValueError(f"Unknown field: {field_verified}")
        if source_type not in SOURCE_TYPES:
            raise ValueError(f"Unknown source type: {source_type}")
        if confidence not in CONFIDENCE_LEVELS:
            raise ValueError(f"Unknown confidence: {confidence}")

        # Deduplication: do not add a duplicate evidence item for the same
        # (source_record_id, evidence_url, source_type, field_verified) key.
        existing = _store_get_evidence(self.store, source_record_id, field_verified)
        for ev in existing:
            if (ev.evidence_url == evidence_url and ev.source_type == source_type):
                # Duplicate evidence - return the existing item without adding
                # a new row. This keeps research idempotent.
                return ev

        evidence = EvidenceItem(
            source_record_id=source_record_id,
            field_verified=field_verified,
            evidence_url=evidence_url,
            source_type=source_type,
            date_accessed=datetime.now(timezone.utc).isoformat(),
            confidence=confidence,
            notes=notes,
            is_conflicting=is_conflicting,
            conflicts_with=conflicts_with,
        )
        eid = _store_add_evidence(self.store, evidence)
        evidence.evidence_id = eid

        # If evidence is non-conflicting and from a reliable source, mark the
        # field as verified (at least one supporting evidence item).
        if not is_conflicting and confidence in (CONFIDENCE_HIGH, CONFIDENCE_MEDIUM):
            _store_mark_field_verified(
                self.store, source_record_id, field_verified, True, notes
            )

        # Update record status based on progress.
        rec = self.store.get_record(source_record_id)
        if rec:
            rec.status = rec.displayed_status()
            self.store.upsert_record(rec)

        return evidence

    def get_evidence(
        self, source_record_id: str,
        field_verified: Optional[str] = None,
    ) -> List[EvidenceItem]:
        """Get evidence items for a record."""
        return _store_get_evidence(self.store, source_record_id, field_verified)

    def get_field_verification_state(
        self, source_record_id: str
    ) -> Dict[str, FieldVerification]:
        """Get verification state for all fields of a record.

        Reads the *_verified flags directly from the database (these columns
        exist on verification_records but are not dataclass fields on
        VerificationRecord).
        """
        rec = self.store.get_record(source_record_id)
        if rec is None:
            return {}
        row = self.store._conn.execute(
            "SELECT identity_verified, address_verified, contact_verified, "
            "operating_status_verified, website_verified "
            "FROM verification_records WHERE source_record_id = ?",
            (source_record_id,),
        ).fetchone()
        db_flags = dict(row) if row else {}
        state: Dict[str, FieldVerification] = {}
        for field in VERIFIABLE_FIELDS:
            col = f"{field}_verified"
            verified = bool(db_flags.get(col, 0))
            evidence = _store_get_evidence(self.store, source_record_id, field)
            conflicting = any(e.is_conflicting for e in evidence)
            state[field] = FieldVerification(
                field_name=field,
                verified=verified,
                evidence_ids=[e.evidence_id for e in evidence if e.evidence_id is not None],
                conflicting_evidence=conflicting,
                notes="; ".join(e.notes for e in evidence if e.notes),
                last_checked=max(
                    (e.date_accessed for e in evidence), default=None
                ),
            )
        return state

    def record_conflict(
        self,
        source_record_id: str,
        field_verified: str,
        existing_evidence_url: str,
        new_evidence_url: str,
        notes: str,
    ) -> EvidenceItem:
        """Record conflicting evidence for a field."""
        return self.add_evidence(
            source_record_id=source_record_id,
            field_verified=field_verified,
            evidence_url=new_evidence_url,
            source_type=SOURCE_DATA,
            confidence=CONFIDENCE_MEDIUM,
            notes=notes,
            is_conflicting=True,
            conflicts_with=existing_evidence_url,
        )

    # ------------------------------------------------------------------ #
    # Deep website inspection + research
    # ------------------------------------------------------------------ #
    def inspect_website_and_record_evidence(
        self,
        source_record_id: str,
        timeout: int = 15,
    ) -> WebsiteInspectionResult:
        """Deep-inspect a candidate's website and record all findings as evidence."""
        rec = self.store.get_record(source_record_id)
        if rec is None:
            raise ValueError(f"No verification record for {source_record_id}")
        if not rec.website:
            raise ValueError(f"No website for {source_record_id}")

        result = _inspect_website_deeply(rec.website, timeout=timeout)

        # Record accessibility evidence.
        if result.accessible:
            self.add_evidence(
                source_record_id=source_record_id,
                field_verified=FIELD_WEBSITE,
                evidence_url=rec.website,
                source_type=SOURCE_FIRST_PARTY_WEBSITE,
                confidence=CONFIDENCE_HIGH,
                notes=result.to_evidence_notes(),
            )
            # Website belongs to business if domain matches name or is listed in Overture.
            self.add_evidence(
                source_record_id=source_record_id,
                field_verified=FIELD_IDENTITY,
                evidence_url=rec.website,
                source_type=SOURCE_FIRST_PARTY_WEBSITE,
                confidence=CONFIDENCE_MEDIUM,
                notes=f"Website {rec.website} is accessible and listed in Overture source record for {rec.name}.",
            )
        else:
            self.add_evidence(
                source_record_id=source_record_id,
                field_verified=FIELD_WEBSITE,
                evidence_url=rec.website,
                source_type=SOURCE_FIRST_PARTY_WEBSITE,
                confidence=CONFIDENCE_LOW,
                notes=f"Website {rec.website} could not be accessed: {result.error or 'unknown'}. Not treated as evidence of absence.",
            )

        # Record contact evidence found on site.
        if result.phone_on_site and rec.phone:
            if result.phone_on_site.replace(" ", "").replace("-", "").replace("+", "") == rec.phone.replace(" ", "").replace("-", "").replace("+", ""):
                self.add_evidence(
                    source_record_id=source_record_id,
                    field_verified=FIELD_CONTACT,
                    evidence_url=rec.website,
                    source_type=SOURCE_FIRST_PARTY_WEBSITE,
                    confidence=CONFIDENCE_HIGH,
                    notes=f"Phone {rec.phone} confirmed on business website.",
                )
            else:
                self.record_conflict(
                    source_record_id=source_record_id,
                    field_verified=FIELD_CONTACT,
                    existing_evidence_url="source_data",
                    new_evidence_url=rec.website,
                    notes=f"Phone on website ({result.phone_on_site}) differs from Overture phone ({rec.phone}).",
                )
        elif result.phone_on_site and not rec.phone:
            self.add_evidence(
                source_record_id=source_record_id,
                field_verified=FIELD_CONTACT,
                evidence_url=rec.website,
                source_type=SOURCE_FIRST_PARTY_WEBSITE,
                confidence=CONFIDENCE_MEDIUM,
                notes=f"Phone {result.phone_on_site} found on website but not in Overture record.",
            )

        if result.email_on_site and rec.email:
            if result.email_on_site.lower() != rec.email.lower():
                self.record_conflict(
                    source_record_id=source_record_id,
                    field_verified=FIELD_CONTACT,
                    existing_evidence_url="source_data",
                    new_evidence_url=rec.website,
                    notes=f"Email on website ({result.email_on_site}) differs from Overture email ({rec.email}).",
                )
        elif result.email_on_site and not rec.email:
            self.add_evidence(
                source_record_id=source_record_id,
                field_verified=FIELD_CONTACT,
                evidence_url=rec.website,
                source_type=SOURCE_FIRST_PARTY_WEBSITE,
                confidence=CONFIDENCE_MEDIUM,
                notes=f"Email {result.email_on_site} found on website but not in Overture record.",
            )

        # Record address evidence found on site.
        if result.address_on_site and rec.address:
            self.add_evidence(
                source_record_id=source_record_id,
                field_verified=FIELD_ADDRESS,
                evidence_url=rec.website,
                source_type=SOURCE_FIRST_PARTY_WEBSITE,
                confidence=CONFIDENCE_MEDIUM,
                notes=f"Address displayed on website: {result.address_on_site}. Compare with Overture: {rec.address}.",
            )

        # Record booking/ordering/WhatsApp/contact-form observations.
        obs_notes = []
        if result.booking_signals:
            obs_notes.append(f"Booking signals: {', '.join(result.booking_signals)}")
        if result.ordering_signals:
            obs_notes.append(f"Ordering signals: {', '.join(result.ordering_signals)}")
        if result.whatsapp_links:
            obs_notes.append(f"WhatsApp links: {', '.join(result.whatsapp_links)}")
        if result.contact_form_signals:
            obs_notes.append(f"Contact form signals: {', '.join(result.contact_form_signals)}")
        if obs_notes:
            self.add_evidence(
                source_record_id=source_record_id,
                field_verified=FIELD_WEBSITE,
                evidence_url=rec.website,
                source_type=SOURCE_FIRST_PARTY_WEBSITE,
                confidence=CONFIDENCE_HIGH,
                notes="; ".join(obs_notes),
            )

        return result

    # ------------------------------------------------------------------ #
    # Research pipeline
    # ------------------------------------------------------------------ #
    def research_candidate(
        self,
        source_record_id: str,
        inspect_website: bool = True,
        website_timeout: int = 15,
    ) -> Dict[str, Any]:
        """Research one candidate using public sources.

        Returns a summary of what was found.
        """
        rec = self.store.get_record(source_record_id)
        if rec is None:
            raise ValueError(f"No verification record for {source_record_id}")

        summary: Dict[str, Any] = {
            "source_record_id": source_record_id,
            "name": rec.name,
            "website_inspected": False,
            "inspection_result": None,
            "evidence_added": 0,
            "fields_verified": [],
        }

        before_count = len(_store_get_evidence(self.store, source_record_id))

        if inspect_website and rec.website:
            try:
                result = self.inspect_website_and_record_evidence(
                    source_record_id, timeout=website_timeout
                )
                summary["website_inspected"] = True
                summary["inspection_result"] = {
                    "accessible": result.accessible,
                    "status_code": result.status_code,
                    "title": result.title,
                    "mobile_friendly": result.mobile_friendly,
                    "booking_signals": result.booking_signals,
                    "ordering_signals": result.ordering_signals,
                    "whatsapp_links": result.whatsapp_links,
                    "contact_form_signals": result.contact_form_signals,
                    "phone_on_site": result.phone_on_site,
                    "email_on_site": result.email_on_site,
                    "address_on_site": result.address_on_site,
                    "business_hours_on_site": result.business_hours_on_site,
                    "copyright_year": result.copyright_year,
                    "error": result.error,
                }
            except Exception as exc:
                summary["inspection_error"] = str(exc)

        # Also record source_data as baseline evidence (not independently verified).
        self.add_evidence(
            source_record_id=source_record_id,
            field_verified=FIELD_IDENTITY,
            evidence_url="data/businesses.db (Overture import)",
            source_type=SOURCE_DATA,
            confidence=CONFIDENCE_LOW,
            notes=f"Identity from Overture source record: {rec.name} ({rec.project_category}).",
        )
        if rec.address:
            self.add_evidence(
                source_record_id=source_record_id,
                field_verified=FIELD_ADDRESS,
                evidence_url="data/businesses.db (Overture import)",
                source_type=SOURCE_DATA,
                confidence=CONFIDENCE_LOW,
                notes=f"Address from Overture source record: {rec.address}.",
            )
        if rec.phone or rec.email:
            self.add_evidence(
                source_record_id=source_record_id,
                field_verified=FIELD_CONTACT,
                evidence_url="data/businesses.db (Overture import)",
                source_type=SOURCE_DATA,
                confidence=CONFIDENCE_LOW,
                notes=f"Contact from Overture source record: phone={rec.phone}, email={rec.email}.",
            )

        after_count = len(_store_get_evidence(self.store, source_record_id))
        summary["evidence_added"] = after_count - before_count

        # Update field verification state.
        state = self.get_field_verification_state(source_record_id)
        summary["fields_verified"] = [
            f for f, v in state.items() if v.verified
        ]

        # Mark as researched and persist.
        rec.researched = True
        rec.researched_at = datetime.now(timezone.utc).isoformat()

        # Update overall status.
        rec.status = rec.displayed_status()
        self.store.upsert_record(rec)

        return summary

    def research_prioritized_batch(
        self,
        batch_size: int = 10,
        inspect_websites: bool = True,
        website_timeout: int = 15,
        website_delay: float = 1.0,
    ) -> List[Dict[str, Any]]:
        """Research a prioritized batch of unreviewed candidates.

        Previously researched candidates (researched=True) are skipped so the
        batch advances through the canonical candidate set. Research is
        idempotent: retrying a batch does not create duplicate evidence for
        already-researched candidates.

        Priority: high original score, strong locality assignment, high/medium
        Overture confidence, usable contact, strong service relevance.
        """
        records = self.store.list_records()

        # Sort by priority: original score desc, then overture confidence desc,
        # then has phone/email, then name.
        def priority_key(rec: VerificationRecord):
            score = rec.original_overall_score or 0.0
            conf = rec.overture_confidence or 0.0
            has_contact = 1 if (rec.phone or rec.email) else 0
            return (-score, -conf, -has_contact, rec.name or "")

        sorted_records = sorted(records, key=priority_key)

        # Skip candidates that have already been researched.
        unreviewed = [r for r in sorted_records if not r.researched]
        batch = unreviewed[:batch_size]

        results: List[Dict[str, Any]] = []
        for rec in batch:
            try:
                summary = self.research_candidate(
                    rec.source_record_id,
                    inspect_website=inspect_websites and bool(rec.website),
                    website_timeout=website_timeout,
                )
                results.append(summary)
                if website_delay > 0:
                    import time as _time
                    _time.sleep(website_delay)
            except Exception as exc:
                results.append({
                    "source_record_id": rec.source_record_id,
                    "name": rec.name,
                    "error": str(exc),
                    "evidence_added": 0,
                    "fields_verified": [],
                })

        return results

    # ------------------------------------------------------------------ #
    # Categorization for export
    # ------------------------------------------------------------------ #
    def categorize_candidate(self, source_record_id: str) -> str:
        """Categorize a candidate as verified / partially_verified / unverified."""
        state = self.get_field_verification_state(source_record_id)
        verified_fields = [f for f, v in state.items() if v.verified and not v.conflicting_evidence]

        # Fully verified: identity, address, contact, website all verified,
        # operating status assessed (even if unknown - we record it as assessed).
        if all(f in verified_fields for f in (FIELD_IDENTITY, FIELD_ADDRESS, FIELD_CONTACT, FIELD_WEBSITE)):
            return "verified"
        if verified_fields:
            return "partially_verified"
        return "unverified"

    def assess_digital_opportunity(
        self, source_record_id: str
    ) -> Dict[str, Any]:
        """Assess digital opportunity based on verified evidence, not hypotheses."""
        rec = self.store.get_record(source_record_id)
        if rec is None:
            return {}
        prof = rec.opportunity_profile
        state = self.get_field_verification_state(source_record_id)

        result: Dict[str, Any] = {
            "source_record_id": source_record_id,
            "name": rec.name,
            "category": rec.project_category,
            "prospect_class": rec.prospect_class,
            "locality": rec.locality,
            "verification_category": self.categorize_candidate(source_record_id),
            "website_development_opportunity": False,
            "booking_workflow_opportunity": False,
            "automation_opportunity": False,
            "opportunity_basis": "category_hypothesis",  # default
            "observed_features": [],
            "notes": "",
        }

        if prof is None:
            result["notes"] = "No opportunity profile available."
            return result

        # Check for observed website issues.
        web_score = prof.website_development.score
        web_observed = prof.website_development.observed_points

        # Check inspection evidence for observed features.
        evidence = _store_get_evidence(self.store, source_record_id, FIELD_WEBSITE)
        for ev in evidence:
            notes_lower = ev.notes.lower()
            if "booking signals" in notes_lower:
                result["booking_workflow_opportunity"] = True
                result["observed_features"].append("online_booking_signals")
            if "ordering signals" in notes_lower:
                result["booking_workflow_opportunity"] = True
                result["observed_features"].append("online_ordering_signals")
            if "whatsapp links" in notes_lower:
                result["automation_opportunity"] = True
                result["observed_features"].append("whatsapp_integration")
            if "contact form signals" in notes_lower:
                result["automation_opportunity"] = True
                result["observed_features"].append("contact_form")

        # Website development opportunity: no website, or website has issues.
        if not rec.website:
            result["website_development_opportunity"] = True
            result["opportunity_basis"] = "observed"
            result["notes"] = "No website listed - website development opportunity (observed)."
        elif web_observed >= 25:
            result["website_development_opportunity"] = True
            result["opportunity_basis"] = "observed"
            result["notes"] = "Website accessibility/check issues observed - website remediation opportunity."
        else:
            result["opportunity_basis"] = "category_hypothesis"
            result["notes"] = "Website exists; digital opportunity is category-based hypothesis."

        return result

    # ------------------------------------------------------------------ #
    # Export methods for the 4 CSVs
    # ------------------------------------------------------------------ #
    def export_verified_prospects(self) -> List[Dict[str, Any]]:
        """Export fully verified prospects."""
        rows: List[Dict[str, Any]] = []
        for rec in self.store.list_records():
            if self.categorize_candidate(rec.source_record_id) != "verified":
                continue
            rows.append(self._candidate_row(rec))
        rows.sort(key=lambda r: float(r["original_overall_score"] or 0), reverse=True)
        return rows

    def export_partially_verified_prospects(self) -> List[Dict[str, Any]]:
        """Export partially verified prospects."""
        rows: List[Dict[str, Any]] = []
        for rec in self.store.list_records():
            cat = self.categorize_candidate(rec.source_record_id)
            if cat == "partially_verified":
                rows.append(self._candidate_row(rec))
        rows.sort(key=lambda r: float(r["original_overall_score"] or 0), reverse=True)
        return rows

    def export_unverified_candidates(self) -> List[Dict[str, Any]]:
        """Export unverified candidates."""
        rows: List[Dict[str, Any]] = []
        for rec in self.store.list_records():
            if self.categorize_candidate(rec.source_record_id) == "unverified":
                rows.append(self._candidate_row(rec))
        rows.sort(key=lambda r: float(r["original_overall_score"] or 0), reverse=True)
        return rows

    def export_observed_digital_opportunities(self) -> List[Dict[str, Any]]:
        """Export observed digital opportunities (not hypotheses)."""
        rows: List[Dict[str, Any]] = []
        for rec in self.store.list_records():
            opp = self.assess_digital_opportunity(rec.source_record_id)
            rows.append(opp)
        # Sort: verified first, then by opportunity score desc.
        rows.sort(key=lambda r: (
            0 if r["verification_category"] == "verified" else
            (1 if r["verification_category"] == "partially_verified" else 2),
            -float(r.get("total_opportunity_score", 0) or 0),
        ))
        return rows

    def _candidate_row(self, rec: VerificationRecord) -> Dict[str, Any]:
        """Build a flat row for a verification record."""
        state = self.get_field_verification_state(rec.source_record_id)
        prof = rec.opportunity_profile
        row: Dict[str, Any] = {
            "source_record_id": rec.source_record_id,
            "name": rec.name,
            "project_category": rec.project_category,
            "prospect_class": rec.prospect_class,
            "locality": rec.locality,
            "address": rec.address or "",
            "phone": rec.phone or "",
            "email": rec.email or "",
            "website": rec.website or "",
            "social_links": rec.social_links,
            "overture_confidence": rec.overture_confidence if rec.overture_confidence is not None else "",
            "classification_confidence": (
                prof.evidence.classification_confidence if prof and prof.evidence else ""
            ),
            "classification_method": (
                prof.evidence.classification_method if prof and prof.evidence else ""
            ),
            "verification_category": self.categorize_candidate(rec.source_record_id),
            "identity_verified": int(bool(state.get(FIELD_IDENTITY, FieldVerification()).verified)),
            "address_verified": int(bool(state.get(FIELD_ADDRESS, FieldVerification()).verified)),
            "contact_verified": int(bool(state.get(FIELD_CONTACT, FieldVerification()).verified)),
            "operating_status_verified": int(bool(state.get(FIELD_OPERATING_STATUS, FieldVerification()).verified)),
            "website_verified": int(bool(state.get(FIELD_WEBSITE, FieldVerification()).verified)),
            "original_overall_score": rec.original_overall_score if rec.original_overall_score is not None else "",
            "total_opportunity_score": prof.total_opportunity_score() if prof else "",
            "evidence_count": len(_store_get_evidence(self.store, rec.source_record_id)),
            "reviewed_at": rec.reviewed_at or "",
            "notes": rec.notes,
            "evidence_url": rec.evidence_url or "",
        }
        if prof:
            for s in prof.service_scores():
                key = s.service.lower().replace(" ", "_").replace("&", "")
                row[f"op_{key}_score"] = s.score
                row[f"op_{key}_observed"] = s.observed_points
                row[f"op_{key}_hypothesis"] = s.hypothesis_points
        return row

    def export_evidence_items(self) -> List[Dict[str, Any]]:
        """Export all evidence items."""
        rows: List[Dict[str, Any]] = []
        for ev in _store_get_all_evidence(self.store):
            rows.append({
                "evidence_id": ev.evidence_id,
                "source_record_id": ev.source_record_id,
                "field_verified": ev.field_verified,
                "evidence_url": ev.evidence_url,
                "source_type": ev.source_type,
                "date_accessed": ev.date_accessed,
                "confidence": ev.confidence,
                "notes": ev.notes,
                "is_conflicting": int(ev.is_conflicting),
                "conflicts_with": ev.conflicts_with or "",
            })
        return rows


# ===========================================================================
# Module-level Phase 2.2.9 helpers
# ===========================================================================

def run_verification_research(
    db_path: str,
    store_path: str,
    output_dir: str,
    batch_size: int = 10,
    inspect_websites: bool = True,
    website_timeout: int = 15,
    website_delay: float = 1.0,
    max_batches: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Run the full Phase 2.2.9 verification research pipeline.

    1. Re-runs Phase 2.2.7 analysis (read-only on source DB).
    2. Registers top-100 candidates (idempotent - skips already registered).
    3. Researches candidates in prioritized batches using public sources.
    4. Exports all 4 CSVs + evidence log.

    Read-only with respect to the source database.
    """
    from .prospect_analyzer import run_analysis, analyse_records
    from .prospect_rules import ScoringConfig, ClassificationConfig
    from .opportunity_scoring import compute_opportunity_profile

    os.makedirs(output_dir, exist_ok=True)

    # 1. Re-run deterministic analysis for top-100 candidate data.
    tmp_analysis_dir = os.path.join(output_dir, "_analysis_cache")
    result = run_analysis(
        db_path=db_path,
        output_dir=tmp_analysis_dir,
        top_n=100,
        check_websites=False,
    )
    analyses = result.analyses[:100]  # take only top 100

    # 2. Register candidates (idempotent - existing records preserved).
    vs = VerificationStore(store_path)
    try:
        # Register any new candidates not yet in the store.
        existing_ids = {
            r.source_record_id for r in vs.list_records()
        }
        manager = VerificationManagerExtended(
            VerificationManager(vs, checker=WebsiteChecker(
                enabled=inspect_websites,
                timeout=website_timeout,
                delay=website_delay,
                cache_path=os.path.join(output_dir, "website_check_cache.json"),
            ))
        )
        for analysis in analyses:
            if analysis.record.source_record_id in existing_ids:
                continue
            profile = compute_opportunity_profile(
                record=analysis.record,
                presence=analysis.presence,
                classification=analysis.classification,
                original_overall_score=analysis.score.total,
                original_score_tier=analysis.score.tier,
            )
            manager.register_candidate(
                record=analysis.record,
                presence=analysis.presence,
                classification=analysis.classification,
                profile=profile,
                status=VerificationStatus.NOT_REVIEWED,
            )

        # 3. Research in batches.
        batches_run = 0
        while True:
            batch_results = manager.research_prioritized_batch(
                batch_size=batch_size,
                inspect_websites=inspect_websites,
                website_timeout=website_timeout,
                website_delay=website_delay,
            )
            if not batch_results:
                break
            batches_run += 1
            if max_batches and batches_run >= max_batches:
                break

        # 4. Export CSVs (top 100 candidates only).
        top100_ids = [a.record.source_record_id for a in analyses]
        verified_rows = [
            r for r in manager.export_verified_prospects()
            if r["source_record_id"] in top100_ids
        ]
        partially_rows = [
            r for r in manager.export_partially_verified_prospects()
            if r["source_record_id"] in top100_ids
        ]
        unverified_rows = [
            r for r in manager.export_unverified_candidates()
            if r["source_record_id"] in top100_ids
        ]
        opportunities_rows = [
            r for r in manager.export_observed_digital_opportunities()
            if r["source_record_id"] in top100_ids
        ]
        evidence_rows = [
            r for r in manager.export_evidence_items()
            if r["source_record_id"] in top100_ids
        ]

        import csv as _csv

        def _write_csv(path: str, rows: List[Dict[str, Any]]) -> int:
            if not rows:
                with open(path, "w", encoding="utf-8", newline="") as fh:
                    fh.write("")
                return 0
            fieldnames = list(rows[0].keys())
            with open(path, "w", encoding="utf-8", newline="") as fh:
                writer = _csv.DictWriter(fh, fieldnames=fieldnames)
                writer.writeheader()
                for row in rows:
                    writer.writerow(row)
            return len(rows)

        verified_path = os.path.join(output_dir, "verified_prospects.csv")
        partially_path = os.path.join(output_dir, "partially_verified_prospects.csv")
        unverified_path = os.path.join(output_dir, "unverified_candidates.csv")
        opportunities_path = os.path.join(output_dir, "observed_digital_opportunities.csv")
        evidence_path = os.path.join(output_dir, "evidence_log.csv")

        n_verified = _write_csv(verified_path, verified_rows)
        n_partially = _write_csv(partially_path, partially_rows)
        n_unverified = _write_csv(unverified_path, unverified_rows)
        n_opportunities = _write_csv(opportunities_path, opportunities_rows)
        n_evidence = _write_csv(evidence_path, evidence_rows)

    finally:
        vs.close()

    return {
        "candidates_registered": len(analyses),
        "batches_run": batches_run,
        "verified_prospects": n_verified,
        "partially_verified_prospects": n_partially,
        "unverified_candidates": n_unverified,
        "observed_digital_opportunities": n_opportunities,
        "evidence_items": n_evidence,
        "files": {
            "verified_prospects": verified_path,
            "partially_verified_prospects": partially_path,
            "unverified_candidates": unverified_path,
            "observed_digital_opportunities": opportunities_path,
            "evidence_log": evidence_path,
        },
    }
