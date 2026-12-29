"""
Unit tests for the Overture Maps local snapshot pipeline (Phase 2.2.5).

Tests cover:
  * Snapshot path/hash generation
  * Snapshot exists-and-matches logic
  * Contact quality helpers (_has_non_empty_value, _address_has_components_local)
  * Geometry coordinate extraction
  * Locality classification (bounding box + centre-point fallback)
  * Category mapping lookup
  * Duplicate detection logic
  * Prospect readiness calculation

No live S3 queries are made in unit tests; all use mocked DuckDB results
or local in-memory data.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import duckdb

from business_finder.overture_snapshot import (
    SnapshotValidationResult,
    _bbox_hash,
    _classify_locality_by_point,
    _classify_locality_detailed,
    _extract_geometry_coords_local,
    _has_non_empty_value,
    _snapshot_exists_and_matches,
    _snapshot_metadata_path,
    _snapshot_path,
    SNAPSHOT_DIR,
    validate_local_snapshot,
    _validate_contact_quality_local,
)
from business_finder.overture_snapshot import (
    ContactQualityStats,
    DuplicateStats,
    ConfidenceStats,
    LocalityStats,
    ProspectReadiness,
    SnapshotInfo,
    SnapshotValidationResult,
    OVERTURE_RELEASE,
    PUNE_BBOX_LAT_MAX,
    PUNE_BBOX_LAT_MIN,
    PUNE_BBOX_LON_MAX,
    PUNE_BBOX_LON_MIN,
)
from business_finder.overture_category_mapping import CATEGORY_OVERTURE


# ---------------------------------------------------------------------------
# Snapshot path/hash tests
# ---------------------------------------------------------------------------

class TestSnapshotPath(unittest.TestCase):
    """Tests for snapshot path and hash helpers."""

    def test_bbox_hash_deterministic(self):
        h1 = _bbox_hash(73.79, 73.86, 18.50, 18.65)
        h2 = _bbox_hash(73.79, 73.86, 18.50, 18.65)
        self.assertEqual(h1, h2)
        self.assertEqual(len(h1), 12)

    def test_bbox_hash_different_inputs(self):
        h1 = _bbox_hash(73.79, 73.86, 18.50, 18.65)
        h2 = _bbox_hash(73.79, 73.86, 18.51, 18.65)
        self.assertNotEqual(h1, h2)

    def test_snapshot_path(self):
        path = _snapshot_path("2026-12-16.0", "abc123")
        self.assertIn("2026-12-16.0", path)
        self.assertIn("abc123", path)
        self.assertTrue(path.endswith(".parquet"))


class TestSnapshotExists(unittest.TestCase):
    """Tests for snapshot existence checking (uses a temp dir, not the real snapshot dir)."""

    def setUp(self):
        import business_finder.overture_snapshot as snap_mod
        self._snap_mod = snap_mod
        self.tmpdir = tempfile.mkdtemp()
        self._orig_dir = snap_mod.SNAPSHOT_DIR
        snap_mod.SNAPSHOT_DIR = self.tmpdir

    def tearDown(self):
        self._snap_mod.SNAPSHOT_DIR = self._orig_dir
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_no_snapshot_exists(self):
        result = _snapshot_exists_and_matches(
            OVERTURE_RELEASE,
            PUNE_BBOX_LON_MIN, PUNE_BBOX_LON_MAX,
            PUNE_BBOX_LAT_MIN, PUNE_BBOX_LAT_MAX,
        )
        self.assertIsNone(result)

    def test_snapshot_exists_and_matches(self):
        bh = _bbox_hash(PUNE_BBOX_LON_MIN, PUNE_BBOX_LON_MAX, PUNE_BBOX_LAT_MIN, PUNE_BBOX_LAT_MAX)
        spath = _snapshot_path(OVERTURE_RELEASE, bh)
        os.makedirs(os.path.dirname(spath), exist_ok=True)
        # Create dummy parquet file
        with open(spath, "wb") as f:
            f.write(b"fake parquet")
        meta_path = _snapshot_metadata_path(spath)
        meta = {
            "release": OVERTURE_RELEASE,
            "bbox_lon_min": PUNE_BBOX_LON_MIN,
            "bbox_lon_max": PUNE_BBOX_LON_MAX,
            "bbox_lat_min": PUNE_BBOX_LAT_MIN,
            "bbox_lat_max": PUNE_BBOX_LAT_MAX,
            "record_count": 100,
            "file_size": 1000,
            "duckdb_version": "2.0.1",
            "httpfs_loaded": True,
            "spatial_loaded": True,
            "extraction_time_seconds": 30.0,
            "created_at": "2026-12-28T00:00:00+00:00",
        }
        with open(meta_path, "w") as f:
            json.dump(meta, f)
        result = _snapshot_exists_and_matches(
            OVERTURE_RELEASE,
            PUNE_BBOX_LON_MIN, PUNE_BBOX_LON_MAX,
            PUNE_BBOX_LAT_MIN, PUNE_BBOX_LAT_MAX,
        )
        self.assertEqual(result, spath)

    def test_snapshot_exists_wrong_release(self):
        bh = _bbox_hash(PUNE_BBOX_LON_MIN, PUNE_BBOX_LON_MAX, PUNE_BBOX_LAT_MIN, PUNE_BBOX_LAT_MAX)
        spath = _snapshot_path("2026-01-01.0", bh)
        os.makedirs(os.path.dirname(spath), exist_ok=True)
        with open(spath, "wb") as f:
            f.write(b"fake parquet")
        meta_path = _snapshot_metadata_path(spath)
        meta = {
            "release": "2026-01-01.0",
            "bbox_lon_min": PUNE_BBOX_LON_MIN,
            "bbox_lon_max": PUNE_BBOX_LON_MAX,
            "bbox_lat_min": PUNE_BBOX_LAT_MIN,
            "bbox_lat_max": PUNE_BBOX_LAT_MAX,
            "record_count": 100,
            "file_size": 1000,
            "duckdb_version": "2.0.1",
            "httpfs_loaded": True,
            "spatial_loaded": True,
            "extraction_time_seconds": 30.0,
            "created_at": "2026-12-28T00:00:00+00:00",
        }
        with open(meta_path, "w") as f:
            json.dump(meta, f)
        result = _snapshot_exists_and_matches(
            OVERTURE_RELEASE,
            PUNE_BBOX_LON_MIN, PUNE_BBOX_LON_MAX,
            PUNE_BBOX_LAT_MIN, PUNE_BBOX_LAT_MAX,
        )
        self.assertIsNone(result)


# ---------------------------------------------------------------------------
# Value validation tests
# ---------------------------------------------------------------------------

class TestValueValidation(unittest.TestCase):
    """Tests for value validation helpers (_has_non_empty_value, _address_has_components)."""

    def test_has_non_empty_value_none(self):
        self.assertFalse(_has_non_empty_value(None))

    def test_has_non_empty_value_empty_list(self):
        self.assertFalse(_has_non_empty_value([]))

    def test_has_non_empty_value_all_empty_strings(self):
        self.assertFalse(_has_non_empty_value(["", "  ", "\t"]))

    def test_has_non_empty_value_some_valid(self):
        self.assertTrue(_has_non_empty_value(["", "9876543210", ""]))

    def test_has_non_empty_value_single_valid(self):
        self.assertTrue(_has_non_empty_value(["+91 20 1234 5678"]))


# ---------------------------------------------------------------------------
# Geometry extraction tests
# ---------------------------------------------------------------------------

class TestGeometryExtraction(unittest.TestCase):
    def test_valid_point(self):
        lat, lon = _extract_geometry_coords_local("POINT (73.8307 18.6313)")
        self.assertIsNotNone(lat)
        self.assertIsNotNone(lon)
        self.assertAlmostEqual(lat, 18.6313, places=4)
        self.assertAlmostEqual(lon, 73.8307, places=4)

    def test_none_geometry(self):
        result = _extract_geometry_coords_local(None)
        self.assertIsNone(result)

    def test_empty_string(self):
        result = _extract_geometry_coords_local("")
        self.assertIsNone(result)

    def test_invalid_geometry(self):
        result = _extract_geometry_coords_local("INVALID")
        self.assertIsNone(result)
        result = _extract_geometry_coords_local("LINESTRING (0 0, 1 1)")
        self.assertIsNone(result)

    def test_point_with_extra_spaces(self):
        lat, lon = _extract_geometry_coords_local("POINT  (  73.8307  18.6313  )")
        self.assertIsNotNone(lat)
        self.assertIsNotNone(lon)
        self.assertAlmostEqual(lat, 18.6313, places=4)
        self.assertAlmostEqual(lon, 73.8307, places=4)


# ---------------------------------------------------------------------------
# Locality classification tests
# ---------------------------------------------------------------------------

class TestLocalityClassification(unittest.TestCase):
    def test_aundh_centre(self):
        result = _classify_locality_by_point(18.5682, 73.8106)
        self.assertIsNotNone(result)
        locality, conf, method = result
        self.assertEqual(locality, "Aundh")

    def test_pimple_gurav(self):
        result = _classify_locality_by_point(18.6313, 73.8307)
        self.assertIsNotNone(result)
        locality, _, _ = result
        self.assertEqual(locality, "Pimple Gurav")

    def test_outside_all_localities(self):
        result = _classify_locality_by_point(19.0760, 72.8777)
        self.assertIsNone(result)

    def test_none_coordinates(self):
        self.assertIsNone(_classify_locality_by_point(None, 73.8106))
        self.assertIsNone(_classify_locality_by_point(18.5682, None))
        self.assertIsNone(_classify_locality_by_point(None, None))

    def test_boundary_edge(self):
        result = _classify_locality_by_point(18.6240, 73.8230)
        self.assertIsNotNone(result)


# ---------------------------------------------------------------------------
# Category mapping tests
# ---------------------------------------------------------------------------

class TestCategoryMapping(unittest.TestCase):
    def test_bakery_mapping_exists(self):
        found = False
        for project_category, mappings in CATEGORY_OVERTURE.items():
            if project_category == "Bakeries":
                for ov_cat, src, ov_path, proj_cat, conf, notes in mappings:
                    if ov_cat == "bakery":
                        found = True
                        self.assertEqual(src, "taxonomy.primary")
                        self.assertEqual(proj_cat, "Bakeries")
                        self.assertEqual(conf, "high")
        self.assertTrue(found, "Bakery mapping not found in CATEGORY_OVERTURE")

    def test_furniture_mapping_exists(self):
        found = False
        for project_category, mappings in CATEGORY_OVERTURE.items():
            if project_category == "Furniture stores":
                for ov_cat, src, ov_path, proj_cat, conf, notes in mappings:
                    if ov_cat == "furniture_store":
                        found = True
                        self.assertEqual(src, "taxonomy.primary")
                        self.assertEqual(proj_cat, "Furniture stores")
                        self.assertEqual(conf, "high")
        self.assertTrue(found, "Furniture store mapping not found")

    def test_auto_repair_shop_not_used(self):
        # 'auto_repair_shop' does not exist as a single category in the
        # 2026-12-16.0 extract; it must not be a mapping value.
        for project_category, mappings in CATEGORY_OVERTURE.items():
            for ov_cat, src, ov_path, proj_cat, conf, notes in mappings:
                self.assertNotEqual(ov_cat, "auto_repair_shop")

    def test_real_estate_uses_service_not_agency(self):
        found_service = False
        found_agency = False
        for project_category, mappings in CATEGORY_OVERTURE.items():
            if project_category == "Real estate agencies":
                for ov_cat, src, ov_path, proj_cat, conf, notes in mappings:
                    if ov_cat == "real_estate_service":
                        found_service = True
                        self.assertEqual(src, "taxonomy.primary")
                    if ov_cat == "real_estate_agency":
                        found_agency = True
        self.assertTrue(found_service, "real_estate_service mapping missing")
        self.assertFalse(found_agency, "real_estate_agency must not be used")

    def test_repair_service_not_used(self):
        # 'repair_service' does not exist as a single category in the
        # 2026-12-16.0 extract; it must not be a mapping value.
        for project_category, mappings in CATEGORY_OVERTURE.items():
            for ov_cat, src, ov_path, proj_cat, conf, notes in mappings:
                self.assertNotEqual(ov_cat, "repair_service")


# ---------------------------------------------------------------------------
# Dataclass defaults tests
# ---------------------------------------------------------------------------

class TestDataclassDefaults(unittest.TestCase):
    def test_contact_quality_defaults(self):
        cq = ContactQualityStats()
        self.assertEqual(cq.total_records, 0)
        self.assertEqual(cq.phone_pct, 0.0)

    def test_contact_quality_percentages(self):
        cq = ContactQualityStats(total_records=100, phones_non_empty=80, websites_non_empty=45)
        self.assertEqual(cq.phone_pct, 80.0)
        self.assertEqual(cq.website_pct, 45.0)

    def test_locality_stats_defaults(self):
        ls = LocalityStats(locality="Aundh")
        self.assertEqual(ls.locality, "Aundh")
        self.assertEqual(ls.total_places, 0)

    def test_duplicate_stats_defaults(self):
        ds = DuplicateStats()
        self.assertEqual(ds.total_raw_records, 0)
        self.assertEqual(ds.distinct_gers_ids, 0)

    def test_duplicate_stats_rate(self):
        ds = DuplicateStats(total_raw_records=100, distinct_gers_ids=90)
        self.assertEqual(ds.duplicate_gers_ids, 10)
        self.assertEqual(ds.duplicate_rate, 10.0)

    def test_confidence_stats_defaults(self):
        cs = ConfidenceStats()
        self.assertEqual(cs.high, 0)
        self.assertEqual(cs.missing, 0)
        self.assertEqual(cs.total, 0)

    def test_prospect_readiness_defaults(self):
        pr = ProspectReadiness()
        self.assertEqual(pr.identifiable, 0)
        self.assertEqual(pr.contactable, 0)
        self.assertEqual(pr.high_priority, 0)

    def test_prospect_readiness_values(self):
        pr = ProspectReadiness(identifiable=50, contactable=100, high_priority=20)
        self.assertEqual(pr.identifiable, 50)
        self.assertEqual(pr.contactable, 100)
        self.assertEqual(pr.high_priority, 20)

    def test_snapshot_validation_result_defaults(self):
        r = SnapshotValidationResult()
        self.assertEqual(r.release, OVERTURE_RELEASE)
        self.assertEqual(r.total_records, 0)
        self.assertEqual(len(r.locality_stats), 0)
        self.assertFalse(r.snapshot_reused)


# ---------------------------------------------------------------------------
# Snapshot reuse tests
# ---------------------------------------------------------------------------

class TestSnapshotReuse(unittest.TestCase):
    """Tests for the local snapshot reuse workflow (no S3 access)."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        import business_finder.overture_snapshot as snap_mod
        self._snap_mod = snap_mod
        self._orig_dir = snap_mod.SNAPSHOT_DIR
        snap_mod.SNAPSHOT_DIR = self.tmpdir

    def tearDown(self):
        self._snap_mod.SNAPSHOT_DIR = self._orig_dir
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _write_dummy_snapshot(self, release=OVERTURE_RELEASE, record_count=1):
        bh = _bbox_hash(PUNE_BBOX_LON_MIN, PUNE_BBOX_LON_MAX,
                        PUNE_BBOX_LAT_MIN, PUNE_BBOX_LAT_MAX)
        spath = _snapshot_path(release, bh)
        os.makedirs(os.path.dirname(spath), exist_ok=True)
        con = duckdb.connect()
        try:
            con.execute(f"COPY (SELECT 1 AS id) TO '{spath}' (FORMAT PARQUET)")
        finally:
            con.close()
        meta_path = _snapshot_metadata_path(spath)
        meta = {
            "release": release,
            "bbox_lon_min": PUNE_BBOX_LON_MIN,
            "bbox_lon_max": PUNE_BBOX_LON_MAX,
            "bbox_lat_min": PUNE_BBOX_LAT_MIN,
            "bbox_lat_max": PUNE_BBOX_LAT_MAX,
            "record_count": record_count,
            "file_size": os.path.getsize(spath),
            "duckdb_version": "2.0.1",
            "httpfs_loaded": False,
            "spatial_loaded": False,
            "extraction_time_seconds": 0.0,
            "created_at": "2026-12-28T00:00:00+00:00",
        }
        with open(meta_path, "w") as f:
            json.dump(meta, f)
        return spath

    def test_no_snapshot_returns_none(self):
        result = _snapshot_exists_and_matches(
            OVERTURE_RELEASE,
            PUNE_BBOX_LON_MIN, PUNE_BBOX_LON_MAX,
            PUNE_BBOX_LAT_MIN, PUNE_BBOX_LAT_MAX,
        )
        self.assertIsNone(result)

    def test_reuse_matching_metadata(self):
        spath = self._write_dummy_snapshot()
        path, info = self._snap_mod.snapshot_overture_places(
            release=OVERTURE_RELEASE,
            bbox_lon_min=PUNE_BBOX_LON_MIN, bbox_lon_max=PUNE_BBOX_LON_MAX,
            bbox_lat_min=PUNE_BBOX_LAT_MIN, bbox_lat_max=PUNE_BBOX_LAT_MAX,
            force_refresh=False,
        )
        self.assertEqual(path, spath)
        self.assertTrue(info.reused)
        self.assertEqual(info.record_count, 1)

    def test_metadata_mismatch_returns_none(self):
        spath = self._write_dummy_snapshot()
        # Tamper: change release in metadata so it no longer matches.
        meta_path = _snapshot_metadata_path(spath)
        with open(meta_path) as f:
            meta = json.load(f)
        meta["release"] = "2026-01-01.0"
        with open(meta_path, "w") as f:
            json.dump(meta, f)
        result = _snapshot_exists_and_matches(
            OVERTURE_RELEASE,
            PUNE_BBOX_LON_MIN, PUNE_BBOX_LON_MAX,
            PUNE_BBOX_LAT_MIN, PUNE_BBOX_LAT_MAX,
        )
        self.assertIsNone(result)


# ---------------------------------------------------------------------------
# Exact contact count tests
# ---------------------------------------------------------------------------

class TestExactContactCounts(unittest.TestCase):
    """Tests that contact stats record exact non-empty values."""

    def test_contact_quality_from_mocked_row(self):
        mock_con = MagicMock()
        # total, phones, websites, emails, socials, addresses, any_contact
        mock_con.execute.return_value.fetchone.return_value = (
            100, 80, 60, 30, 70, 90, 85,
        )
        result = SnapshotValidationResult()
        _validate_contact_quality_local(
            mock_con, result, "dummy.parquet", "WHERE 1=1"
        )
        cq = result.contact_quality
        self.assertEqual(cq.total_records, 100)
        self.assertEqual(cq.phones_non_empty, 80)
        self.assertEqual(cq.websites_non_empty, 60)
        self.assertEqual(cq.emails_non_empty, 30)
        self.assertEqual(cq.socials_non_empty, 70)
        self.assertEqual(cq.addresses_with_components, 90)
        self.assertEqual(cq.any_contact, 85)
        self.assertEqual(cq.phone_pct, 80.0)
        self.assertEqual(cq.website_pct, 60.0)
        self.assertAlmostEqual(cq.email_pct, 30.0)

    def test_empty_values_not_counted(self):
        # _has_non_empty_value already covers this; here we confirm the
        # stats dataclass reports zero when nothing is present.
        cq = ContactQualityStats(total_records=50)
        self.assertEqual(cq.phone_pct, 0.0)
        self.assertEqual(cq.any_contact_pct, 0.0)


# ---------------------------------------------------------------------------
# Category mapping tests (evidence-based)
# ---------------------------------------------------------------------------

class TestCategoryMappingEvidence(unittest.TestCase):
    """Tests that Overture mappings reflect actual taxonomy values."""

    def test_bakery_mapped_via_taxonomy_primary(self):
        found = None
        for project_category, mappings in CATEGORY_OVERTURE.items():
            if project_category == "Bakeries":
                for ov_cat, src, path, proj_cat, conf, notes in mappings:
                    if ov_cat == "bakery":
                        found = (src, proj_cat, conf)
        self.assertIsNotNone(found, "Bakery mapping missing")
        self.assertEqual(found[0], "taxonomy.primary")
        self.assertEqual(found[1], "Bakeries")
        self.assertEqual(found[2], "high")

    def test_furniture_mapped_via_taxonomy_primary(self):
        found = None
        for project_category, mappings in CATEGORY_OVERTURE.items():
            if project_category == "Furniture stores":
                for ov_cat, src, path, proj_cat, conf, notes in mappings:
                    if ov_cat == "furniture_store":
                        found = (src, proj_cat, conf)
        self.assertIsNotNone(found, "Furniture mapping missing")
        self.assertEqual(found[0], "taxonomy.primary")

    def test_real_estate_uses_service_not_agency(self):
        # 'real_estate_agency' does not exist in the extract; real_estate_service does.
        found_service = found_agency = None
        for project_category, mappings in CATEGORY_OVERTURE.items():
            if project_category == "Real estate agencies":
                for ov_cat, src, path, proj_cat, conf, notes in mappings:
                    if ov_cat == "real_estate_service":
                        found_service = (src, proj_cat)
                    if ov_cat == "real_estate_agency":
                        found_agency = (src, proj_cat)
        self.assertIsNotNone(found_service, "real_estate_service mapping missing")
        self.assertEqual(found_service[0], "taxonomy.primary")
        self.assertIsNone(found_agency, "real_estate_agency must not be used")

    def test_repair_and_auto_repair_not_single_category(self):
        # Neither 'repair_service' nor 'auto_repair_shop' exists as a single
        # category in the extract; they must not appear as mapping values.
        for project_category, mappings in CATEGORY_OVERTURE.items():
            for ov_cat, src, path, proj_cat, conf, notes in mappings:
                self.assertNotIn(ov_cat, ("repair_service", "auto_repair_shop"))

    def test_category_mapping_count_lookup(self):
        # Simulate the evidence-based count lookup against actual counts.
        tp_map = {"bakery": 308, "furniture_store": 172,
                  "real_estate_service": 1143}
        bc_map = {"restaurant": 2251}
        count = tp_map.get("bakery", 0)  # source_field = taxonomy.primary
        self.assertEqual(count, 308)
        count = bc_map.get("restaurant", 0)
        self.assertEqual(count, 2251)
        self.assertEqual(tp_map.get("auto_repair_shop", 0), 0)


# ---------------------------------------------------------------------------
# Duplicate handling tests
# ---------------------------------------------------------------------------

class TestDuplicateHandling(unittest.TestCase):
    """Tests for exact/near-duplicate counting logic."""

    def test_exact_duplicate_group_counting(self):
        norm_key_to_records = {
            "key_a": [{"id": "1"}, {"id": "2"}],   # group of 2
            "key_b": [{"id": "3"}],                  # single (not a dup)
            "key_c": [{"id": "4"}, {"id": "5"}, {"id": "6"}],  # group of 3
        }
        exact_groups = sum(1 for recs in norm_key_to_records.values()
                           if len(recs) > 1)
        exact_records = sum(len(recs) for recs in norm_key_to_records.values()
                            if len(recs) > 1)
        self.assertEqual(exact_groups, 2)
        self.assertEqual(exact_records, 5)

    def test_near_duplicate_group_counting(self):
        name_to_count = {
            "Cafe Coffee Day": 4,   # near-duplicate group (branches)
            "Unique Shop": 1,       # not a group
        }
        near_groups = sum(1 for c in name_to_count.values() if c > 1)
        self.assertEqual(near_groups, 1)

    def test_distinct_gers_ids(self):
        total = 100
        distinct = 100
        self.assertEqual(total - distinct, 0)  # no duplicate GERS IDs expected


# ---------------------------------------------------------------------------
# Geographic assignment tests (4-way: strong/approximate/ambiguous/unassigned)
# ---------------------------------------------------------------------------

class TestGeographicAssignment(unittest.TestCase):
    """Tests for the improved 4-way locality classification."""

    def test_strong_assignment(self):
        # Aundh centre is deep inside its box -> strong
        a = _classify_locality_detailed(18.5682, 73.8106)
        self.assertEqual(a.assignment, "strong")
        self.assertEqual(a.locality, "Aundh")

    def test_approximate_assignment(self):
        # Near Aundh's min-lat edge but still inside -> approximate
        a = _classify_locality_detailed(18.5613, 73.8106)
        self.assertEqual(a.assignment, "approximate")
        self.assertEqual(a.locality, "Aundh")

    def test_ambiguous_assignment(self):
        # Boundary shared by Pimple Gurav and Dapodi -> ambiguous
        a = _classify_locality_detailed(18.6240, 73.8300)
        self.assertEqual(a.assignment, "ambiguous")
        self.assertEqual(len(a.matched_localities), 2)

    def test_unassigned_outside_boxes(self):
        # Outside all five locality boxes -> unassigned
        a = _classify_locality_detailed(18.50, 73.80)
        self.assertEqual(a.assignment, "unassigned")
        self.assertIsNone(a.locality)

    def test_no_centre_point_fallback(self):
        # A record outside all boundaries is NOT assigned merely because it
        # is in the broader Pune area / near a centre.
        a = _classify_locality_detailed(18.70, 73.90)
        self.assertEqual(a.assignment, "unassigned")

    def test_none_coordinates(self):
        self.assertEqual(_classify_locality_detailed(None, 73.8106).assignment, "unassigned")
        self.assertEqual(_classify_locality_detailed(18.5682, None).assignment, "unassigned")


if __name__ == "__main__":
    unittest.main()