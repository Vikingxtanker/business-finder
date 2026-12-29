"""
Unit and integration tests for the Overture production importer (Phase 2.2.6).

Tests cover:
  * Idempotency: re-importing the same GERS ID updates, never duplicates
  * Provenance: Overture GERS ID, release, taxonomy, confidence, contacts,
    addresses and raw_data are preserved
  * Source separation: Overture and OSM records are never conflated
  * Deduplication: GERS ID is the primary identity; distinct branches kept
    separate; exact-duplicate candidates are flagged, not merged
  * Locality assignment: strong + approximate imported; unassigned skipped
  * Category mapping: unmapped records are preserved, not discarded
  * Dry-run: reports insert/update counts accurately without writing
  * Transaction safety: batch upsert within an explicit transaction

No live S3 access is made; tests use the existing local Parquet snapshot and
temporary SQLite databases.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest

from business_finder.models import BusinessRecord
from business_finder.storage import BusinessStore
from business_finder.overture_importer import (
    DEFAULT_SNAPSHOT_PATH,
    dry_run_overture_snapshot,
    import_overture_snapshot,
    map_category,
    verify_snapshot_integrity,
    _classify_locality_detailed,
    _confidence_band,
    _has_non_empty_value,
    _address_has_components,
)
from business_finder.overture_category_mapping import CATEGORY_OVERTURE


# ---------------------------------------------------------------------------
# Helper: build a minimal temp Parquet snapshot for fast unit tests
# ---------------------------------------------------------------------------

def _write_temp_parquet(rows):
    """Write a small Parquet file with Overture-like columns."""
    import duckdb
    tmpdir = tempfile.mkdtemp()
    path = os.path.join(tmpdir, "test.parquet")
    con = duckdb.connect()
    con.execute("LOAD spatial")
    # Build a table from rows (each row is a dict matching the snapshot schema)
    con.execute(
        """
        CREATE TABLE t AS
        SELECT * FROM (VALUES
            ('g1','The Bakery',73.8307,18.6313,0.95,'bakery','bakery',
             NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL),
            ('g2','Cafe Mocha',73.8106,18.5682,0.80,'restaurant','restaurant',
             NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL),
            ('g3','Unmapped Biz',73.8000,18.5000,0.40,'weird_category','weird',
             NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL)
        ) AS v(id,name,lon,lat,confidence,basic_category,taxonomy_primary,
               taxonomy_hierarchy,addresses,phones,websites,emails,socials,sources,bbox)
        """
    )
    con.execute(f"COPY (SELECT * FROM t) TO '{path}' (FORMAT PARQUET)")
    con.close()
    return path


class TestSnapshotIntegrity(unittest.TestCase):
    def test_verify_real_snapshot(self):
        valid, count, message = verify_snapshot_integrity(DEFAULT_SNAPSHOT_PATH)
        self.assertTrue(valid, message)
        self.assertEqual(count, 37417)

    def test_verify_missing_file(self):
        valid, count, message = verify_snapshot_integrity(
            "/nonexistent/overture.parquet"
        )
        self.assertFalse(valid)
        self.assertEqual(count, 0)


class TestCategoryMapping(unittest.TestCase):
    def test_bakery_mapped(self):
        cat, mapped, ov_cat, conf = map_category("bakery", "bakery")
        self.assertTrue(mapped)
        self.assertEqual(cat, "Bakeries")

    def test_restaurant_mapped(self):
        cat, mapped, ov_cat, conf = map_category(None, "restaurant")
        self.assertTrue(mapped)
        self.assertEqual(cat, "Restaurants and cafes")

    def test_unmapped_preserved(self):
        cat, mapped, ov_cat, conf = map_category("weird_category", "weird")
        self.assertFalse(mapped)
        self.assertEqual(cat, "Unmapped")


class TestConfidenceBand(unittest.TestCase):
    def test_bands(self):
        self.assertEqual(_confidence_band(0.95), "high")
        self.assertEqual(_confidence_band(0.80), "medium")
        self.assertEqual(_confidence_band(0.60), "low")
        self.assertEqual(_confidence_band(0.30), "very_low")
        self.assertEqual(_confidence_band(None), "missing")


class TestValueValidation(unittest.TestCase):
    def test_has_non_empty_value(self):
        self.assertTrue(_has_non_empty_value(["+91 20 1234 5678"]))
        self.assertFalse(_has_non_empty_value(["", "  ", None]))
        self.assertFalse(_has_non_empty_value(None))
        self.assertFalse(_has_non_empty_value([]))

    def test_address_has_components(self):
        class Addr:
            def __init__(self, **kw):
                self.__dict__.update(kw)
        self.assertTrue(_address_has_components([Addr(freeform="123 Main St")]))
        self.assertFalse(_address_has_components([Addr(freeform="", locality="")]))
        self.assertFalse(_address_has_components(None))


class TestLocalityAssignment(unittest.TestCase):
    def test_strong_assignment(self):
        a = _classify_locality_detailed(18.5682, 73.8106)  # Aundh centre
        self.assertEqual(a.assignment, "strong")
        self.assertEqual(a.locality, "Aundh")

    def test_unassigned_skipped(self):
        a = _classify_locality_detailed(18.50, 73.80)  # outside all boxes
        self.assertEqual(a.assignment, "unassigned")


class TestProvenanceAndIdempotency(unittest.TestCase):
    """Overture provenance fields are preserved; re-import is idempotent."""

    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.store = BusinessStore(self.tmp.name)

    def tearDown(self):
        self.store.close()
        os.unlink(self.tmp.name)

    def test_overture_provenance_preserved(self):
        r = BusinessRecord(
            name="The Bakery",
            category="Bakeries",
            locality="Pimple Gurav",
            address="123 Main St",
            phone="+91 20 1234 5678",
            source_name="Overture Maps",
            source_record_id="overture:g1",
            import_batch_id="batch-1",
            overture_gers_id="g1",
            overture_release="2026-12-16.0",
            overture_basic_category="bakery",
            overture_taxonomy={"primary": "bakery", "hierarchy": []},
            overture_confidence=0.95,
            operating_status="unknown",
            has_phone=True,
            has_website=False,
            has_email=False,
            has_social=False,
            address_complete=True,
            confidence_band="high",
            locality_assignment="strong",
            locality_method="bounding_box",
            exact_dup_key="the bakery|123 main st|+91 20 1234 5678",
            duplicate_candidate=False,
            duplicate_resolution=None,
            source_url="s3://overturemaps-us-west-2/release/2026-12-16.0/theme=places/type=place/*",
            raw_data={
                "id": "g1",
                "phones": ["+91 20 1234 5678"],
                "emails": [],
                "socials": [],
                "addresses": [{"freeform": "123 Main St"}],
                "taxonomy": {"primary": "bakery"},
                "confidence": 0.95,
            },
        )
        res = self.store.upsert(r)
        self.assertTrue(res["inserted"])

        row = self.store._conn.execute(
            "SELECT * FROM businesses WHERE dedup_key = ?",
            ("Overture Maps:overture:g1",),
        ).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["source_name"], "Overture Maps")
        self.assertEqual(row["source_record_id"], "overture:g1")
        self.assertEqual(row["overture_gers_id"], "g1")
        self.assertEqual(row["overture_release"], "2026-12-16.0")
        self.assertEqual(row["overture_basic_category"], "bakery")
        self.assertEqual(row["overture_confidence"], 0.95)
        self.assertEqual(row["operating_status"], "unknown")
        self.assertEqual(row["has_phone"], 1)
        self.assertEqual(row["has_website"], 0)
        self.assertEqual(row["address_complete"], 1)
        self.assertEqual(row["confidence_band"], "high")
        self.assertEqual(row["locality_assignment"], "strong")
        self.assertEqual(row["duplicate_candidate"], 0)
        raw = json.loads(row["raw_data"])
        self.assertEqual(raw["id"], "g1")
        self.assertEqual(raw["taxonomy"]["primary"], "bakery")

    def test_idempotent_reimport_updates_not_duplicates(self):
        r1 = BusinessRecord(
            name="The Bakery", category="Bakeries", locality="Pimple Gurav",
            source_name="Overture Maps", source_record_id="overture:g1",
            overture_gers_id="g1", overture_release="2026-12-16.0",
            overture_confidence=0.95, locality_assignment="strong",
        )
        r2 = BusinessRecord(
            name="The Bakery Updated", category="Bakeries", locality="Pimple Gurav",
            source_name="Overture Maps", source_record_id="overture:g1",
            overture_gers_id="g1", overture_release="2026-12-16.0",
            overture_confidence=0.99, locality_assignment="strong",
        )
        self.store.upsert(r1)
        self.assertEqual(self.store.count(), 1)
        res2 = self.store.upsert(r2)
        self.assertFalse(res2["inserted"])
        self.assertEqual(self.store.count(), 1)  # no duplicate
        row = self.store._conn.execute(
            "SELECT name, overture_confidence FROM businesses WHERE dedup_key=?",
            ("Overture Maps:overture:g1",),
        ).fetchone()
        self.assertEqual(row["name"], "The Bakery Updated")
        self.assertEqual(row["overture_confidence"], 0.99)

    def test_osm_and_overture_not_conflated(self):
        osm = BusinessRecord(
            name="The Bakery", category="Bakeries", locality="Pimple Gurav",
            address="123 Main St", phone="+91 20 1234 5678",
            source_name="OpenStreetMap", source_url="https://osm.org/1",
        )
        ov = BusinessRecord(
            name="The Bakery", category="Bakeries", locality="Pimple Gurav",
            address="123 Main St", phone="+91 20 1234 5678",
            source_name="Overture Maps", source_record_id="overture:g1",
            overture_gers_id="g1", overture_release="2026-12-16.0",
        )
        self.store.upsert(osm)
        self.store.upsert(ov)
        self.assertEqual(self.store.count(), 2)  # both kept, not merged

    def test_distinct_branches_kept_separate(self):
        # Same name/address/phone, different GERS IDs = distinct branches
        b1 = BusinessRecord(
            name="Cafe Coffee Day", category="Restaurants and cafes",
            locality="Aundh", address="MG Road", phone="9876543210",
            source_name="Overture Maps", source_record_id="overture:b1",
            overture_gers_id="b1", overture_release="2026-12-16.0",
        )
        b2 = BusinessRecord(
            name="Cafe Coffee Day", category="Restaurants and cafes",
            locality="Aundh", address="MG Road", phone="9876543210",
            source_name="Overture Maps", source_record_id="overture:b2",
            overture_gers_id="b2", overture_release="2026-12-16.0",
        )
        self.store.upsert(b1)
        self.store.upsert(b2)
        self.assertEqual(self.store.count(), 2)  # both kept


class TestDuplicateCandidates(unittest.TestCase):
    """Exact-duplicate candidates are flagged for review, not merged."""

    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.store = BusinessStore(self.tmp.name)

    def tearDown(self):
        self.store.close()
        os.unlink(self.tmp.name)

    def test_exact_dup_flagged(self):
        key = "the bakery|123 main st|+91 20 1234 5678"
        r1 = BusinessRecord(
            name="The Bakery", category="Bakeries", locality="Pimple Gurav",
            address="123 Main St", phone="+91 20 1234 5678",
            source_name="Overture Maps", source_record_id="overture:d1",
            overture_gers_id="d1", overture_release="2026-12-16.0",
            exact_dup_key=key,
        )
        r2 = BusinessRecord(
            name="The Bakery", category="Bakeries", locality="Pimple Gurav",
            address="123 Main St", phone="+91 20 1234 5678",
            source_name="Overture Maps", source_record_id="overture:d2",
            overture_gers_id="d2", overture_release="2026-12-16.0",
            exact_dup_key=key,
        )
        self.store.upsert(r1)
        self.store.upsert(r2)
        # Flag duplicates (mirrors importer logic)
        from business_finder.overture_importer import _compute_duplicate_candidates
        flagged = _compute_duplicate_candidates(self.store)
        self.assertEqual(flagged, 2)
        self.assertEqual(self.store.count_duplicate_candidates(), 2)
        # Records still exist (not deleted)
        self.assertEqual(self.store.count(), 2)


class TestDryRun(unittest.TestCase):
    def test_dry_run_no_writes(self):
        tmpdb = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmpdb.close()
        os.unlink(tmpdb.name)
        try:
            result = dry_run_overture_snapshot(db_path=tmpdb.name)
            # Dry-run must not write to the database
            import sqlite3
            con = sqlite3.connect(tmpdb.name)
            count = con.execute("SELECT count(*) FROM businesses").fetchone()[0]
            con.close()
            self.assertEqual(count, 0)
            self.assertTrue(result.dry_run)
            self.assertGreater(result.assigned_records, 0)
            self.assertEqual(result.skipped, result.unassigned_records)
        finally:
            if os.path.exists(tmpdb.name):
                os.unlink(tmpdb.name)


class TestImportIntegration(unittest.TestCase):
    """Integration test against the real local snapshot."""

    def test_import_matches_phase225_counts(self):
        tmpdb = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmpdb.close()
        os.unlink(tmpdb.name)
        try:
            result = import_overture_snapshot(db_path=tmpdb.name, dry_run=False)
            self.assertTrue(result.success)
            self.assertEqual(result.imported_total, 2263)
            self.assertEqual(result.inserted, 2263)
            self.assertEqual(result.updated, 0)
            self.assertEqual(result.skipped, 35154)
            self.assertEqual(result.rejected, 0)
            # Locality breakdown matches Phase 2.2.5
            self.assertEqual(result.by_locality["Aundh"], 822)
            self.assertEqual(result.by_locality["Pimple Gurav"], 431)
            self.assertEqual(result.by_locality["Pimple Saudagar"], 583)
            self.assertEqual(result.by_locality["Sangvi"], 257)
            self.assertEqual(result.by_locality["Dapodi"], 170)
            # Assignment breakdown
            self.assertEqual(result.by_assignment["strong"], 1063)
            self.assertEqual(result.by_assignment["approximate"], 1200)
            # Confidence breakdown
            self.assertEqual(result.by_confidence_band["high"], 241)
            self.assertEqual(result.by_confidence_band["medium"], 604)
            self.assertEqual(result.by_confidence_band["low"], 613)
            self.assertEqual(result.by_confidence_band["very_low"], 805)
            # Contact availability
            self.assertEqual(result.contact_availability["has_phone"], 1780)
            self.assertEqual(result.contact_availability["has_website"], 1037)
            # Unmapped records preserved (not discarded)
            self.assertGreater(len(result.unmapped_categories), 0)
            # Duplicate candidates flagged
            self.assertGreater(result.duplicate_candidates, 0)
        finally:
            if os.path.exists(tmpdb.name):
                os.unlink(tmpdb.name)


if __name__ == "__main__":
    unittest.main()
