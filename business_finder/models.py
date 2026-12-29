"""
Data model for a discovered business record.

Every record carries its source URL and discovery timestamp so the provenance
of each lead is auditable (Phase 1 requirement #10).
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import List, Optional, Dict, Any


@dataclass
class BusinessRecord:
    """A single discovered local business.

    Supports both OpenStreetMap records (Phase 1) and Overture Maps Places
    records (Phase 2.2.6). Overture records carry a source_record_id equal to
    the Overture GERS ID so each source record is independently identifiable
    and never conflated with OSM records or with other Overture records that
    merely share a name/address/phone.
    """

    # Core identity
    name: str
    category: str
    locality: str
    address: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    country: Optional[str] = None

    # Contact / online presence
    phone: Optional[str] = None
    website: Optional[str] = None
    social_media_links: List[str] = field(default_factory=list)

    # Content
    description: Optional[str] = None

    # Quality & confidence (additive - Phase 2.1)
    category_confidence: Optional[str] = None   # high | medium | low
    locality_confidence: Optional[str] = None   # high | medium | low
    validation_status: Optional[str] = None     # valid | warning | invalid
    missing_fields: List[str] = field(default_factory=list)
    website_checked: bool = False
    website_accessible: Optional[bool] = None

    # --- Overture Maps provenance (Phase 2.2.6) ---
    # Source-specific record ID (Overture GERS ID for Overture records).
    source_record_id: Optional[str] = None
    overture_gers_id: Optional[str] = None
    overture_release: Optional[str] = None
    overture_basic_category: Optional[str] = None
    overture_taxonomy: Optional[Dict[str, Any]] = None
    overture_confidence: Optional[float] = None

    # Data quality flags (computed at import time)
    operating_status: str = "unknown"   # unknown by default; never invented
    has_phone: bool = False
    has_website: bool = False
    has_email: bool = False
    has_social: bool = False
    address_complete: bool = False
    confidence_band: Optional[str] = None

    # Locality assignment (Phase 2.2.5 4-way classification)
    locality_assignment: Optional[str] = None   # strong | approximate | unassigned
    locality_method: Optional[str] = None       # bounding_box

    # Duplicate handling
    exact_dup_key: Optional[str] = None         # normalized name|address|phone
    duplicate_candidate: bool = False           # flagged for review, not merged
    duplicate_resolution: Optional[str] = None  # e.g. "confirmed_duplicate" / "distinct_branch"
    import_batch_id: Optional[str] = None       # import batch identifier (Overture import)

    # Provenance (audit trail)
    source_url: Optional[str] = None
    source_name: Optional[str] = None
    discovered_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    raw_data: Dict[str, Any] = field(default_factory=dict)

    def dedup_key(self) -> str:
        """
        Stable key used for deduplication.

        For Overture records (source_record_id set), the key is
        ``source_name:source_record_id`` (e.g. ``overture:<gers_id>``), which
        makes every source record independently identifiable and prevents
        merging across sources or conflating distinct branches that share a
        name/address/phone.

        For OSM records (no source_record_id), the key is the normalized
        ``name|address|phone`` used historically.
        """
        if self.source_record_id and self.source_name:
            return "%s:%s" % (self.source_name, self.source_record_id)
        parts = [
            _normalize(self.name),
            _normalize(self.address),
            _normalize(self.phone),
        ]
        return "|".join(parts)

    def missing_field_report(self) -> List[str]:
        """Return a list of semantically important fields that are missing."""
        missing: List[str] = []
        if not self.name:
            missing.append("name")
        if not self.address:
            missing.append("address")
        if not self.phone:
            missing.append("phone")
        if not self.website:
            missing.append("website")
        if not self.category:
            missing.append("category")
        if not self.locality:
            missing.append("locality")
        return missing

    def is_valid(self) -> bool:
        """A record is valid if it has at least a name and a category."""
        return bool(self.name and self.category)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["discovered_at"] = self.discovered_at
        return d


def _normalize(value: Optional[str]) -> str:
    if value is None:
        return "__missing__"
    return " ".join(value.strip().lower().split())
