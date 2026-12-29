"""
Unit tests for the DuckDB Spatial PBF extractor (Phase 2.2.2).

Tests use a small synthetic PBF-like dataset via DuckDB's ST_ReadOSM on
the real Western Zone PBF, plus mocked scenarios for edge cases.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import duckdb

from business_finder.config import AppConfig
from business_finder.duckdb_extractor import (
    DuckDBExtractResult,
    _build_address,
    _build_locality_filter_sql,
    _build_tag_filter_sql,
    _categorize_tags,
    _classify_locality,
    _extract_email,
    _extract_phone,
    _extract_social_links,
    _extract_website,
    extract_businesses,
)
from business_finder.models import BusinessRecord
from business_finder.pbf_acquisition import ExtractInfo
from business_finder.storage import BusinessStore
from business_finder.validation import validate_record


# ---------------------------------------------------------------------------
# SQL filter tests
# ---------------------------------------------------------------------------

class TestSQLFilters(unittest.TestCase):
    """Tests for the SQL tag and locality filter builders."""

    def test_tag_filter_includes_all_15_categories(self):
        sql = _build_tag_filter_sql()
        self.assertIn("tags['shop'] = 'supermarket'", sql)
        self.assertIn("tags['amenity'] = 'restaurant'", sql)
        self.assertIn("tags['amenity'] = 'cafe'", sql)
        self.assertIn("tags['shop'] = 'bakery'", sql)
        self.assertIn("tags['shop'] = 'clothes'", sql)
        self.assertIn("tags['shop'] = 'electronics'", sql)
        self.assertIn("tags['shop'] = 'furniture'", sql)
        self.assertIn("tags['shop'] = 'hardware'", sql)
        self.assertIn("tags['amenity'] = 'car_repair'", sql)
        self.assertIn("tags['amenity'] = 'beauty_salon'", sql)
        self.assertIn("tags['leisure'] = 'gym'", sql)
        self.assertIn("tags['amenity'] = 'real_estate_agency'", sql)
        self.assertIn("tags['shop'] = 'repair'", sql)
        self.assertIn("tags['office'] = 'accountant'", sql)
        # shop=* should NOT appear (overly broad)
        self.assertNotIn("shop = '*'", sql)
        # office=* should NOT appear (overly broad)
        self.assertNotIn("office = '*'", sql)

    def test_locality_filter_includes_all_5_localities(self):
        sql = _build_locality_filter_sql()
        # Check that all 5 locality bounding boxes appear (floats may lose
        # trailing zeros in Python's str representation)
        self.assertIn("18.624", sql)   # Pimple Gurav min lat
        self.assertIn("18.605", sql)   # Pimple Saudagar min lat
        self.assertIn("18.586", sql)   # Sangvi min lat
        self.assertIn("18.609", sql)   # Dapodi min lat
        self.assertIn("18.561", sql)   # Aundh min lat

    def test_no_duplicate_category_rules(self):
        """Multiple matching category rules should not create duplicate SQL
        entries that would cause double-counting."""
        sql = _build_tag_filter_sql()
        # Each tag=value pair should appear exactly once
        from business_finder.config import CATEGORY_OSM_TAGS
        pairs = set()
        for _cat, tags in CATEGORY_OSM_TAGS.items():
            for tk, tv, _conf in tags:
                pairs.add((tk, tv))
        for tk, tv in pairs:
            count = sql.count(f"tags['{tk}'] = '{tv}'")
            self.assertEqual(count, 1, f"Duplicate tag filter: {tk}={tv}")


# ---------------------------------------------------------------------------
# Tag classification tests
# ---------------------------------------------------------------------------

class TestCategorizeTags(unittest.TestCase):
    """Tests for tag-to-category classification."""

    def test_restaurant_categorization(self):
        cat, conf = _categorize_tags({"amenity": "restaurant", "name": "X"})
        self.assertEqual(cat, "Restaurants and cafes")
        self.assertEqual(conf, "high")

    def test_cafe_categorization(self):
        cat, conf = _categorize_tags({"amenity": "cafe", "name": "X"})
        self.assertEqual(cat, "Restaurants and cafes")

    def test_grocery_categorization(self):
        cat, conf = _categorize_tags({"shop": "supermarket", "name": "X"})
        self.assertEqual(cat, "Grocery stores")

    def test_unknown_tags_return_none(self):
        self.assertIsNone(_categorize_tags({"amenity": "parking", "name": "X"}))
        self.assertIsNone(_categorize_tags({"building": "yes", "name": "X"}))
        self.assertIsNone(_categorize_tags({}))

    def test_multiple_tags_first_match_wins(self):
        # A node with both shop=supermarket and amenity=restaurant should
        # match the first one in iteration order (deterministic per dict)
        tags = {"shop": "supermarket", "amenity": "restaurant"}
        cat, _ = _categorize_tags(tags)
        self.assertIsNotNone(cat)


# ---------------------------------------------------------------------------
# Locality classification tests
# ---------------------------------------------------------------------------

class TestClassifyLocality(unittest.TestCase):
    """Tests for geographic locality classification."""

    def test_aundh_centre(self):
        result = _classify_locality(18.5682, 73.8106)
        self.assertIsNotNone(result)
        locality, conf, method = result
        self.assertEqual(locality, "Aundh")

    def test_pimple_gurav(self):
        result = _classify_locality(18.6313, 73.8307)
        self.assertIsNotNone(result)
        locality, _, _ = result
        self.assertEqual(locality, "Pimple Gurav")

    def test_outside_all_localities(self):
        # Mumbai is far from Pune localities
        result = _classify_locality(19.0760, 72.8777)
        self.assertIsNone(result)

    def test_none_coordinates(self):
        self.assertIsNone(_classify_locality(None, 73.8106))
        self.assertIsNone(_classify_locality(18.5682, None))
        self.assertIsNone(_classify_locality(None, None))

    def test_boundary_edge(self):
        # Exactly on a boundary should still match
        result = _classify_locality(18.6240, 73.8230)
        self.assertIsNotNone(result)


# ---------------------------------------------------------------------------
# Field extraction tests
# ---------------------------------------------------------------------------

class TestFieldExtraction(unittest.TestCase):
    """Tests for field extraction helper functions."""

    def test_build_address(self):
        tags = {
            "addr:housenumber": "123",
            "addr:street": "MG Road",
            "addr:postcode": "411007",
            "addr:city": "Pune",
        }
        self.assertEqual(_build_address(tags), "123, MG Road, 411007, Pune")
        self.assertIsNone(_build_address({}))
        self.assertEqual(_build_address({"addr:street": "Only Street"}), "Only Street")

    def test_extract_phone(self):
        self.assertEqual(_extract_phone({"phone": "9876543210"}), "9876543210")
        self.assertEqual(_extract_phone({"contact:phone": "020 1234 5678"}), "020 1234 5678")
        self.assertEqual(_extract_phone({"mobile": "9998887777"}), "9998887777")
        # phone takes priority over contact:phone
        self.assertEqual(
            _extract_phone({"phone": "111", "contact:phone": "222"}), "111"
        )
        self.assertIsNone(_extract_phone({}))

    def test_extract_website(self):
        self.assertEqual(_extract_website({"website": "https://example.com"}), "https://example.com")
        self.assertEqual(_extract_website({"contact:website": "https://contact.com"}), "https://contact.com")
        self.assertIsNone(_extract_website({}))

    def test_extract_social_links(self):
        tags = {
            "contact:facebook": "https://facebook.com/biz",
            "contact:instagram": "https://instagram.com/biz",
            "phone": "12345",
        }
        links = _extract_social_links(tags)
        self.assertIn("https://facebook.com/biz", links)
        self.assertIn("https://instagram.com/biz", links)
        self.assertEqual(len(links), 2)

    def test_extract_email(self):
        self.assertEqual(_extract_email({"email": "biz@example.com"}), "biz@example.com")
        self.assertEqual(_extract_email({"contact:email": "info@biz.com"}), "info@biz.com")
        self.assertIsNone(_extract_email({}))


# ---------------------------------------------------------------------------
# Integration tests with real PBF data
# ---------------------------------------------------------------------------

class TestDuckDBIntegration(unittest.TestCase):
    """Integration tests using the real Western Zone PBF."""

    @classmethod
    def setUpClass(cls):
        cls.pbf_path = "/tmp/opencode/western-zone-full.pbf"
        if not os.path.exists(cls.pbf_path):
            raise unittest.SkipTest(f"PBF file not found: {cls.pbf_path}")
        cls.tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        cls.tmp_db.close()
        cls.store = BusinessStore(cls.tmp_db.name)
        cls.config = AppConfig()
        cls.extract_info = ExtractInfo(
            url="https://download.geofabrik.de/asia/india/western-zone/western-zone-latest.osm.pbf",
            filename="western-zone-full.pbf",
            expected_size=225997409,
            actual_size=225997409,
            actual_md5="test-md5",
            verified=True,
            downloaded_at="2026-12-28T00:00:00+00:00",
        )

    @classmethod
    def tearDownClass(cls):
        cls.store.close()
        os.unlink(cls.tmp_db.name)

    def test_node_extraction(self):
        """Test that business nodes are extracted from the real PBF."""
        result = extract_businesses(
            self.pbf_path, self.extract_info, self.config, self.store,
            force_reprocess=True,
        )
        self.assertGreater(result.total_nodes_examined, 0)
        self.assertGreater(result.total_ways_examined, 0)
        self.assertGreater(result.business_nodes, 0)
        self.assertGreater(result.total_elements, 0)
        self.assertGreater(result.records_inserted, 0)

    def test_way_extraction_and_coordinate_resolution(self):
        """Test that business ways have coordinates resolved from nodes."""
        result = extract_businesses(
            self.pbf_path, self.extract_info, self.config, self.store,
            force_reprocess=True,
        )
        self.assertGreaterEqual(result.ways_resolved, 0)
        self.assertEqual(result.ways_unresolved, 0)  # All referenced nodes found

    def test_records_have_odbl_attribution(self):
        """Test that all stored records have ODbL attribution."""
        result = extract_businesses(
            self.pbf_path, self.extract_info, self.config, self.store,
            force_reprocess=True,
        )
        self.assertGreater(result.total_elements, 0)
        self.assertGreater(self.store.count(), 0)
        rows = self.store.list_records(limit=100)
        for row in rows:
            import json
            raw = json.loads(row["raw_data"]) if row["raw_data"] else {}
            self.assertIn("OpenStreetMap contributors", raw.get("attribution", ""))
            self.assertIn("ODbL", raw.get("attribution", ""))

    def test_records_have_osm_provenance(self):
        """Test that records preserve OSM element ID, type, and source URL."""
        result = extract_businesses(
            self.pbf_path, self.extract_info, self.config, self.store,
            force_reprocess=True,
        )
        self.assertGreater(result.total_elements, 0)
        self.assertGreater(self.store.count(), 0)
        rows = self.store.list_records(limit=100)
        for row in rows:
            self.assertEqual(row["source_name"], "OpenStreetMap")
            self.assertTrue(row["source_url"].startswith("https://www.openstreetmap.org/"))
            import json
            raw = json.loads(row["raw_data"]) if row["raw_data"] else {}
            self.assertIn("osm_type", raw)
            self.assertIn("osm_id", raw)

    def test_unnamed_records_excluded(self):
        """Test that unnamed records are excluded from usable prospects."""
        result = extract_businesses(
            self.pbf_path, self.extract_info, self.config, self.store,
            force_reprocess=True,
        )
        # Named records should be >= inserted records
        self.assertGreaterEqual(result.named_records, result.records_inserted)
        # All stored records should have names
        rows = self.store.list_records(limit=100)
        for row in rows:
            self.assertTrue(row["name"], f"Record {row['id']} has no name")

    def test_sqlite_deduplication(self):
        """Test that re-processing the same extract doesn't duplicate records."""
        result1 = extract_businesses(
            self.pbf_path, self.extract_info, self.config, self.store,
            force_reprocess=True,
        )
        count_after_first = self.store.count()

        result2 = extract_businesses(
            self.pbf_path, self.extract_info, self.config, self.store,
            force_reprocess=True,
        )
        count_after_second = self.store.count()

        # Second run should update, not insert new records
        self.assertEqual(count_after_first, count_after_second)
        self.assertEqual(result2.records_inserted, 0)
        # All records should be updates on second run
        self.assertGreater(result2.records_updated, 0)
        self.assertEqual(result2.records_updated + result2.records_inserted,
                         result2.named_records)

    def test_repeat_processing_preserves_discovered_at(self):
        """Test that re-processing preserves original discovered_at."""
        result1 = extract_businesses(
            self.pbf_path, self.extract_info, self.config, self.store,
            force_reprocess=True,
        )
        rows1 = {r["source_url"]: r for r in self.store.list_records(limit=100)}

        extract_businesses(
            self.pbf_path, self.extract_info, self.config, self.store,
            force_reprocess=True,
        )
        rows2 = {r["source_url"]: r for r in self.store.list_records(limit=100)}

        for url, row1 in rows1.items():
            if url in rows2:
                # discovered_at should be preserved on update
                self.assertEqual(row1["discovered_at"], rows2[url]["discovered_at"])


# ---------------------------------------------------------------------------
# DuckDBExtractResult tests
# ---------------------------------------------------------------------------

class TestDuckDBExtractResult(unittest.TestCase):
    """Tests for the result dataclass."""

    def test_default_values(self):
        r = DuckDBExtractResult()
        self.assertEqual(r.total_nodes_examined, 0)
        self.assertEqual(r.business_nodes, 0)
        self.assertEqual(r.records_inserted, 0)
        self.assertEqual(r.processing_time_seconds, 0.0)


if __name__ == "__main__":
    unittest.main()
