"""
SQLite storage layer for discovered business records.

Provides:
  - insert with deduplication on (normalized name, address, phone)
  - upsert semantics so re-discovery refreshes provenance without duplicating
  - query helpers for reporting
"""

from __future__ import annotations

import sqlite3
import os
from typing import List, Optional, Dict, Any
from datetime import datetime, timezone

from .models import BusinessRecord

SCHEMA = """
CREATE TABLE IF NOT EXISTS businesses (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    name             TEXT NOT NULL,
    category         TEXT NOT NULL,
    locality         TEXT NOT NULL,
    address          TEXT,
    city             TEXT,
    state            TEXT,
    country          TEXT,
    phone            TEXT,
    website          TEXT,
    social_media     TEXT,          -- JSON array text
    emails           TEXT,          -- JSON array text (Overture)
    description      TEXT,
    source_url       TEXT,
    source_name      TEXT,
    source_record_id TEXT,          -- source-specific record ID (GERS ID for Overture)
    discovered_at    TEXT NOT NULL,
    raw_data         TEXT,          -- JSON text
    dedup_key        TEXT NOT NULL,
    UNIQUE(dedup_key)
);

-- Overture Maps provenance (Phase 2.2.6). Added to existing databases via
-- migrate_database; the businesses_overture_meta table is included here
-- for freshly created databases.
CREATE TABLE IF NOT EXISTS businesses_overture_meta (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    source_record_id TEXT NOT NULL UNIQUE,
    overture_gers_id TEXT NOT NULL,
    overture_release TEXT NOT NULL,
    overture_basic_category TEXT,
    overture_taxonomy TEXT,         -- JSON
    overture_confidence REAL,
    operating_status TEXT DEFAULT 'unknown',
    has_phone        INTEGER DEFAULT 0,
    has_website      INTEGER DEFAULT 0,
    has_email        INTEGER DEFAULT 0,
    has_social       INTEGER DEFAULT 0,
    address_complete INTEGER DEFAULT 0,
    confidence_band  TEXT,
    locality_assignment TEXT,       -- strong | approximate | unassigned
    locality_method  TEXT,
    exact_dup_key    TEXT,
    duplicate_candidate INTEGER DEFAULT 0,
    duplicate_resolution TEXT,
    import_batch_id  TEXT,
    imported_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_businesses_overture_meta_gers ON businesses_overture_meta(overture_gers_id);
CREATE INDEX IF NOT EXISTS idx_businesses_overture_meta_source_record ON businesses_overture_meta(source_record_id);
CREATE INDEX IF NOT EXISTS idx_businesses_overture_meta_batch ON businesses_overture_meta(import_batch_id);
CREATE INDEX IF NOT EXISTS idx_businesses_overture_meta_locality ON businesses_overture_meta(locality_assignment);

CREATE INDEX IF NOT EXISTS idx_businesses_locality ON businesses(locality);
CREATE INDEX IF NOT EXISTS idx_businesses_category ON businesses(category);
CREATE INDEX IF NOT EXISTS idx_businesses_dedup_key ON businesses(dedup_key);
CREATE INDEX IF NOT EXISTS idx_businesses_source_url ON businesses(source_url);
CREATE INDEX IF NOT EXISTS idx_businesses_source_name ON businesses(source_name);
"""

# Columns added to the businesses table by migrate_database() (Phase 2.2.6).
# Kept separate from SCHEMA so already-created tables are altered in place.
OVERTURE_BUSINESS_COLUMNS: Dict[str, str] = {
    "emails": "TEXT",
    "source_record_id": "TEXT",
    "overture_gers_id": "TEXT",
    "overture_release": "TEXT",
    "overture_basic_category": "TEXT",
    "overture_taxonomy": "TEXT",
    "overture_confidence": "REAL",
    "operating_status": "TEXT DEFAULT 'unknown'",
    "has_phone": "INTEGER DEFAULT 0",
    "has_website": "INTEGER DEFAULT 0",
    "has_email": "INTEGER DEFAULT 0",
    "has_social": "INTEGER DEFAULT 0",
    "address_complete": "INTEGER DEFAULT 0",
    "confidence_band": "TEXT",
    "locality_assignment": "TEXT",
    "locality_method": "TEXT",
    "exact_dup_key": "TEXT",
    "duplicate_candidate": "INTEGER DEFAULT 0",
    "duplicate_resolution": "TEXT",
    "import_batch_id": "TEXT",
}

OVERTURE_META_TABLE_SCHEMA = """
CREATE TABLE IF NOT EXISTS businesses_overture_meta (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    source_record_id TEXT NOT NULL UNIQUE,
    overture_gers_id TEXT NOT NULL,
    overture_release TEXT NOT NULL,
    overture_basic_category TEXT,
    overture_taxonomy TEXT,             -- JSON
    overture_confidence REAL,
    operating_status TEXT DEFAULT 'unknown',
    has_phone        INTEGER DEFAULT 0,
    has_website      INTEGER DEFAULT 0,
    has_email        INTEGER DEFAULT 0,
    has_social       INTEGER DEFAULT 0,
    address_complete INTEGER DEFAULT 0,
    confidence_band  TEXT,
    locality_assignment TEXT,           -- strong | approximate | unassigned
    locality_method  TEXT,
    exact_dup_key    TEXT,
    duplicate_candidate INTEGER DEFAULT 0,
    duplicate_resolution TEXT,
    import_batch_id  TEXT,
    imported_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_businesses_overture_meta_gers ON businesses_overture_meta(overture_gers_id);
CREATE INDEX IF NOT EXISTS idx_businesses_overture_meta_source_record ON businesses_overture_meta(source_record_id);
CREATE INDEX IF NOT EXISTS idx_businesses_overture_meta_batch ON businesses_overture_meta(import_batch_id);
CREATE INDEX IF NOT EXISTS idx_businesses_overture_meta_locality ON businesses_overture_meta(locality_assignment);
"""


class BusinessStore:
    def __init__(self, db_path: str):
        self.db_path = db_path
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self._conn = sqlite3.connect(self.db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)
        self._conn.executescript(OVERTURE_META_TABLE_SCHEMA)
        self._conn.commit()
        self.migrate_database()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ------------------------------------------------------------------ #
    # Schema migration (Phase 2.2.6)
    # ------------------------------------------------------------------ #
    def migrate_database(self) -> None:
        """Add Overture provenance columns to existing databases in place.

        Idempotent: columns that already exist are skipped. Safe to run on
        every store open.
        """
        cur = self._conn.execute(
            "SELECT name FROM pragma_table_info('businesses')"
        )
        existing = {row[0] for row in cur.fetchall()}
        for column, coldef in OVERTURE_BUSINESS_COLUMNS.items():
            if column in existing:
                continue
            self._conn.execute(
                "ALTER TABLE businesses ADD COLUMN %s %s" % (column, coldef)
            )
        # Indexes on the newly added columns (idempotent).
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_businesses_source_record_id "
            "ON businesses(source_record_id)"
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_businesses_exact_dup_key "
            "ON businesses(exact_dup_key)"
        )
        self._conn.commit()

    # ------------------------------------------------------------------ #
    # Insert / deduplicate
    # ------------------------------------------------------------------ #
    def upsert(self, record: BusinessRecord, commit: bool = True) -> Dict[str, Any]:
        """
        Insert a record, or update the existing one if its dedup_key already
        exists. Returns a dict with 'inserted' (bool) and 'id' (int).

        For Overture records the dedup_key is ``source_name:source_record_id``
        (e.g. ``overture:<gers_id>``) so each source record is independently
        identifiable; re-importing the same GERS ID updates rather than
        duplicating.

        When ``commit`` is False the caller is responsible for transaction
        management (used for batch imports in a single transaction).
        """
        key = record.dedup_key()
        social = ",".join(record.social_media_links)
        emails = _json(record.raw_data.get("emails")) if record.raw_data else None

        cur = self._conn.execute(
            "SELECT id, discovered_at FROM businesses WHERE dedup_key = ?",
            (key,),
        )
        row = cur.fetchone()

        payload = {
            "name": record.name,
            "category": record.category,
            "locality": record.locality,
            "address": record.address,
            "city": record.city,
            "state": record.state,
            "country": record.country,
            "phone": record.phone,
            "website": record.website,
            "emails": emails,
            "social_media": social,
            "description": record.description,
            "source_url": record.source_url,
            "source_name": record.source_name,
            "source_record_id": record.source_record_id,
            "discovered_at": record.discovered_at,
            "raw_data": _json(record.raw_data),
            "dedup_key": key,
            "overture_gers_id": record.overture_gers_id,
            "overture_release": record.overture_release,
            "overture_basic_category": record.overture_basic_category,
            "overture_taxonomy": _json(record.overture_taxonomy),
            "overture_confidence": record.overture_confidence,
            "operating_status": record.operating_status,
            "has_phone": int(record.has_phone),
            "has_website": int(record.has_website),
            "has_email": int(record.has_email),
            "has_social": int(record.has_social),
            "address_complete": int(record.address_complete),
            "confidence_band": record.confidence_band,
            "locality_assignment": record.locality_assignment,
            "locality_method": record.locality_method,
            "exact_dup_key": record.exact_dup_key,
            "duplicate_candidate": int(record.duplicate_candidate),
            "duplicate_resolution": record.duplicate_resolution,
            "import_batch_id": record.import_batch_id,
        }

        if row is None:
            cur = self._conn.execute(
                """
                INSERT INTO businesses
                (name, category, locality, address, city, state, country,
                 phone, website, emails, social_media, description, source_url,
                 source_name, source_record_id, discovered_at, raw_data,
                 dedup_key, overture_gers_id, overture_release,
                 overture_basic_category, overture_taxonomy, overture_confidence,
                 operating_status, has_phone, has_website, has_email, has_social,
                 address_complete, confidence_band, locality_assignment,
                 locality_method, exact_dup_key, duplicate_candidate,
                 duplicate_resolution, import_batch_id)
                VALUES (:name, :category, :locality, :address, :city, :state,
                        :country, :phone, :website, :emails, :social_media,
                        :description, :source_url, :source_name,
                        :source_record_id, :discovered_at, :raw_data,
                        :dedup_key, :overture_gers_id, :overture_release,
                        :overture_basic_category, :overture_taxonomy,
                        :overture_confidence, :operating_status, :has_phone,
                        :has_website, :has_email, :has_social,
                        :address_complete, :confidence_band,
                        :locality_assignment, :locality_method, :exact_dup_key,
                        :duplicate_candidate, :duplicate_resolution,
                        :import_batch_id)
                """,
                payload,
            )
            new_id = cur.lastrowid
            if commit:
                self._conn.commit()
            return {"inserted": True, "id": new_id, "key": key}

        # Existing: refresh provenance fields, keep original discovered_at.
        self._conn.execute(
            """
            UPDATE businesses
            SET name=:name, category=:category, locality=:locality,
                address=:address, city=:city, state=:state, country=:country,
                phone=:phone, website=:website, emails=:emails,
                social_media=:social_media, description=:description,
                source_url=:source_url, source_name=:source_name,
                source_record_id=:source_record_id, raw_data=:raw_data,
                overture_gers_id=:overture_gers_id,
                overture_release=:overture_release,
                overture_basic_category=:overture_basic_category,
                overture_taxonomy=:overture_taxonomy,
                overture_confidence=:overture_confidence,
                operating_status=:operating_status, has_phone=:has_phone,
                has_website=:has_website, has_email=:has_email,
                has_social=:has_social, address_complete=:address_complete,
                confidence_band=:confidence_band,
                locality_assignment=:locality_assignment,
                locality_method=:locality_method,
                exact_dup_key=:exact_dup_key,
                duplicate_candidate=:duplicate_candidate,
                duplicate_resolution=:duplicate_resolution,
                import_batch_id=:import_batch_id
            WHERE id = :id
            """,
            {**payload, "id": row["id"]},
        )
        if commit:
            self._conn.commit()
        return {"inserted": False, "id": row["id"], "key": key,
                "original_discovered_at": row["discovered_at"]}

    # ------------------------------------------------------------------ #
    # Query helpers
    # ------------------------------------------------------------------ #
    def count(self) -> int:
        cur = self._conn.execute("SELECT COUNT(*) AS c FROM businesses")
        return cur.fetchone()["c"]

    def count_by_locality(self) -> List[Dict[str, Any]]:
        cur = self._conn.execute(
            "SELECT locality, COUNT(*) AS c FROM businesses GROUP BY locality ORDER BY c DESC"
        )
        return [dict(r) for r in cur.fetchall()]

    def count_by_category(self) -> List[Dict[str, Any]]:
        cur = self._conn.execute(
            "SELECT category, COUNT(*) AS c FROM businesses GROUP BY category ORDER BY c DESC"
        )
        return [dict(r) for r in cur.fetchall()]

    def list_records(self, limit: int = 100, offset: int = 0) -> List[Dict[str, Any]]:
        cur = self._conn.execute(
            """
            SELECT * FROM businesses
            ORDER BY discovered_at DESC
            LIMIT ? OFFSET ?
            """,
            (limit, offset),
        )
        return [dict(r) for r in cur.fetchall()]

    def find_by_locality(self, locality: str, limit: int = 50) -> List[Dict[str, Any]]:
        cur = self._conn.execute(
            "SELECT * FROM businesses WHERE locality = ? ORDER BY discovered_at DESC LIMIT ?",
            (locality, limit),
        )
        return [dict(r) for r in cur.fetchall()]

    def all_source_urls(self) -> List[str]:
        cur = self._conn.execute(
            "SELECT DISTINCT source_url FROM businesses WHERE source_url IS NOT NULL"
        )
        return [r[0] for r in cur.fetchall()]

    # ------------------------------------------------------------------ #
    # Reporting helpers (Phase 2.2.6)
    # ------------------------------------------------------------------ #
    def count_by_source_name(self) -> List[Dict[str, Any]]:
        cur = self._conn.execute(
            "SELECT source_name, COUNT(*) AS c FROM businesses "
            "GROUP BY source_name ORDER BY c DESC"
        )
        return [dict(r) for r in cur.fetchall()]

    def count_by_confidence_band(self) -> List[Dict[str, Any]]:
        cur = self._conn.execute(
            "SELECT confidence_band, COUNT(*) AS c FROM businesses "
            "GROUP BY confidence_band ORDER BY c DESC"
        )
        return [dict(r) for r in cur.fetchall()]

    def count_by_locality_assignment(self) -> List[Dict[str, Any]]:
        cur = self._conn.execute(
            "SELECT locality_assignment, COUNT(*) AS c FROM businesses "
            "GROUP BY locality_assignment ORDER BY c DESC"
        )
        return [dict(r) for r in cur.fetchall()]

    def count_by_category_and_locality(self) -> List[Dict[str, Any]]:
        cur = self._conn.execute(
            "SELECT category, locality, COUNT(*) AS c FROM businesses "
            "GROUP BY category, locality ORDER BY c DESC"
        )
        return [dict(r) for r in cur.fetchall()]

    def count_duplicate_candidates(self) -> int:
        cur = self._conn.execute(
            "SELECT COUNT(*) AS c FROM businesses WHERE duplicate_candidate = 1"
        )
        return cur.fetchone()["c"]

    def count_overture_by_contact(self) -> Dict[str, int]:
        cur = self._conn.execute(
            """
            SELECT
                SUM(has_phone) AS has_phone,
                SUM(has_website) AS has_website,
                SUM(has_email) AS has_email,
                SUM(has_social) AS has_social,
                SUM(address_complete) AS address_complete
            FROM businesses WHERE source_name = 'Overture Maps'
            """
        )
        row = cur.fetchone()
        return {
            "has_phone": row[0] or 0,
            "has_website": row[1] or 0,
            "has_email": row[2] or 0,
            "has_social": row[3] or 0,
            "address_complete": row[4] or 0,
        }

    def count_unmapped_categories(self) -> List[Dict[str, Any]]:
        """Categories not part of the 15 project categories (overture_basic_category)."""
        cur = self._conn.execute(
            """
            SELECT overture_basic_category AS category, COUNT(*) AS c
            FROM businesses
            WHERE source_name = 'Overture Maps'
              AND category = 'Unmapped'
            GROUP BY overture_basic_category
            ORDER BY c DESC
            """
        )
        return [dict(r) for r in cur.fetchall()]


def _json(obj: Any) -> str:
    import json
    return json.dumps(obj, ensure_ascii=False) if obj is not None else None
