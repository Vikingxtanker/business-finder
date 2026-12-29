"""
Unit tests for Phase 2.2 PBF regional extract pipeline.

Tests use mocked data - no external network or large downloads required.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from business_finder.config import AppConfig, CATEGORY_OSM_TAGS, LOCALITY_COORDINATES
from business_finder.models import BusinessRecord
from business_finder.storage import BusinessStore
from business_finder.osm_processor import (
    OSMElement,
    OSMExtractInfo,
    _tags_from_sids,
    _parse_info,
    _parse_primitive_block,
    PrimitiveBlock,
    StringTable,
    Node,
    Way,
    Relation,
)
from business_finder.geography import (
    LocalityClassifier,
    _point_in_ring,
    _point_in_polygons,
    LOCALITY_BOUNDING_BOXES,
    classify_element,
)
from business_finder.pbf_integration import (
    osm_element_to_record,
    _build_address,
    _extract_phone,
    _extract_website,
)
from business_finder.validation import validate_record


# ---------------------------------------------------------------------------
# PBF parser tests (extend existing)
# ---------------------------------------------------------------------------

class TestPBFParserExtended(unittest.TestCase):
    """Extended tests for the pure-Python PBF parser."""

    def test_way_with_building_tag(self):
        """A way with building=shop should be extracted as a business."""
        from business_finder.osm_processor import _parse_primitive_block, PrimitiveBlock, StringTable, Way, PrimitiveGroup

        st = StringTable()
        st.s.extend(['building', 'shop', 'name', 'Mart'])

        way = Way()
        way.id = 42
        way.keys.extend([0, 2])
        way.vals.extend([1, 3])
        way.refs.extend([10, 11, 12])

        pg = PrimitiveGroup()
        pg.ways.add().CopyFrom(way)

        pb = PrimitiveBlock()
        pb.stringtable.CopyFrom(st)
        pb.granularity = 100
        pb.lat_offset = 0
        pb.lon_offset = 0
        pb.primitivegroup.add().CopyFrom(pg)

        elements = _parse_primitive_block(pb.SerializeToString())
        assert len(elements) == 1
        assert elements[0].elem_type == 'way'
        assert elements[0].elem_id == 42
        assert elements[0].tags == {'building': 'shop', 'name': 'Mart'}
        assert elements[0].refs == [10, 11, 12]

    def test_relation_multipolygon(self):
        """A multipolygon relation should be extracted."""
        from business_finder.osm_processor import _parse_primitive_block, PrimitiveBlock, StringTable, Relation, PrimitiveGroup

        st = StringTable()
        st.s.extend(['type', 'multipolygon', 'landuse', 'retail', 'name', 'Mall'])

        rel = Relation()
        rel.id = 777
        rel.keys.extend([0, 2, 4])
        rel.vals.extend([1, 3, 5])
        rel.refs.extend([300, 301])

        pg = PrimitiveGroup()
        pg.relations.add().CopyFrom(rel)

        pb = PrimitiveBlock()
        pb.stringtable.CopyFrom(st)
        pb.granularity = 100
        pb.lat_offset = 0
        pb.lon_offset = 0
        pb.primitivegroup.add().CopyFrom(pg)

        elements = _parse_primitive_block(pb.SerializeToString())
        assert len(elements) == 1
        assert elements[0].elem_type == 'relation'
        assert elements[0].elem_id == 777
        assert elements[0].tags == {'type': 'multipolygon', 'landuse': 'retail', 'name': 'Mall'}

    def test_empty_primitive_block(self):
        """An empty PrimitiveBlock yields no elements."""
        from business_finder.osm_processor import _parse_primitive_block, PrimitiveBlock, StringTable, PrimitiveGroup

        st = StringTable()
        st.s.extend(['amenity', 'restaurant'])

        pg = PrimitiveGroup()  # empty

        pb = PrimitiveBlock()
        pb.stringtable.CopyFrom(st)
        pb.granularity = 100
        pb.lat_offset = 0
        pb.lon_offset = 0
        pb.primitivegroup.add().CopyFrom(pg)

        elements = _parse_primitive_block(pb.SerializeToString())
        assert len(elements) == 0


# ---------------------------------------------------------------------------
# Geography tests
# ---------------------------------------------------------------------------

class TestGeography(unittest.TestCase):
    """Tests for geographic classification."""

    def test_point_in_ring(self):
        """Ray-casting point-in-polygon."""
        # Square ring: (0,0), (10,0), (10,10), (0,10)
        ring = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        assert _point_in_ring(5.0, 5.0, ring) is True   # inside
        assert _point_in_ring(15.0, 5.0, ring) is False  # outside
        assert _point_in_ring(5.0, 15.0, ring) is False  # outside
        assert _point_in_ring(0.0, 0.0, ring) is True    # on boundary

    def test_point_in_polygons_with_hole(self):
        """Polygons with holes: point in hole is outside."""
        outer = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        hole = [(3.0, 3.0), (7.0, 3.0), (7.0, 7.0), (3.0, 7.0)]
        rings = [outer, hole]

        assert _point_in_polygons(5.0, 5.0, rings) is False   # in hole
        assert _point_in_polygons(1.0, 1.0, rings) is True    # in outer, not hole
        assert _point_in_polygons(15.0, 5.0, rings) is False  # outside outer

    def test_classifier_bounding_box(self):
        """Classifier uses bounding boxes as fallback."""
        classifier = LocalityClassifier(LOCALITY_COORDINATES)

        # Aundh centre point
        result = classifier.classify(18.5682, 73.8106)
        assert result is not None
        assert result.locality == "Aundh"
        assert result.confidence in ("high", "medium", "low")
        assert result.method in ("boundary_polygon", "bounding_box", "center_proximity")

    def test_classifier_outside_all_localities(self):
        """Point far from all localities returns None."""
        classifier = LocalityClassifier(LOCALITY_COORDINATES)
        # Mumbai is far from Pune
        result = classifier.classify(19.0760, 72.8777)
        assert result is None

    def test_classifier_no_coordinates(self):
        """None coordinates return None."""
        classifier = LocalityClassifier(LOCALITY_COORDINATES)
        result = classifier.classify(None, 73.8106)
        assert result is None
        result = classifier.classify(18.5682, None)
        assert result is None

    def test_classify_element(self):
        """classify_element works with OSMElement."""
        from business_finder.osm_processor import OSMElement

        classifier = LocalityClassifier(LOCALITY_COORDINATES)
        elem = OSMElement(elem_type="node", elem_id=1, lat=18.5682, lon=73.8106)
        result = classify_element(elem, classifier)
        assert result is not None
        assert result.locality == "Aundh"

        # Element without coordinates
        elem2 = OSMElement(elem_type="node", elem_id=2)
        result2 = classify_element(elem2, classifier)
        assert result2 is None


# ---------------------------------------------------------------------------
# OSM element -> BusinessRecord conversion tests
# ---------------------------------------------------------------------------

class MockClassification:
    def __init__(self, locality="Aundh", confidence="high", method="bounding_box"):
        self.locality = locality
        self.confidence = confidence
        self.method = method

class TestOSMToRecord(unittest.TestCase):
    """Tests for converting OSM elements to BusinessRecords."""

    def setUp(self):
        self.extract_info = OSMExtractInfo(
            source_url="https://download.geofabrik.de/asia/india/western-zone/western-zone-latest.osm.pbf",
            filename="western-zone-latest.osm.pbf",
            file_size=225997409,
            md5="abc123",
            extract_timestamp="20261227",
            processed_at="2026-12-28T13:00:00+00:00",
        )

    def _make_classification(self, locality="Aundh", confidence="high", method="bounding_box"):
        return MockClassification(locality, confidence, method)

    def test_basic_conversion(self):
        """Convert a simple OSM node to BusinessRecord."""
        elem = OSMElement(
            elem_type="node",
            elem_id=12345,
            lat=18.5682,
            lon=73.8106,
            tags={
                "name": "Shiv Sagar",
                "amenity": "restaurant",
                "addr:housenumber": "123",
                "addr:street": "MG Road",
                "phone": "+91 20 2588 7891",
                "website": "https://shivsagar.com",
            },
        )
        classification = self._make_classification("Aundh", "high", "bounding_box")

        record = osm_element_to_record(
            elem, classification, self.extract_info, "Restaurants and cafes", "high"
        )

        assert record.name == "Shiv Sagar"
        assert record.category == "Restaurants and cafes"
        assert record.locality == "Aundh"
        assert record.address == "123, MG Road"
        assert record.phone == "+91 20 2588 7891"
        assert record.website == "https://shivsagar.com"
        assert record.source_name == "OpenStreetMap"
        assert record.source_url == "https://www.openstreetmap.org/node/12345"
        assert record.raw_data["provider"] == "OpenStreetMap"
        assert record.raw_data["osm_type"] == "node"
        assert record.raw_data["osm_id"] == 12345
        assert record.raw_data["external_id"] == "node/12345"
        assert record.raw_data["lat"] == 18.5682
        assert record.raw_data["lon"] == 73.8106
        assert "© OpenStreetMap contributors" in record.raw_data["attribution"]
        assert record.raw_data["extract_source_url"] == self.extract_info.source_url
        assert record.category_confidence == "high"
        assert record.locality_confidence == "high"

    def test_address_building(self):
        """Address is built from addr:* tags."""
        elem = OSMElement(
            elem_type="node",
            elem_id=1,
            lat=18.5682,
            lon=73.8106,
            tags={
                "name": "Test Shop",
                "shop": "clothes",
                "addr:housenumber": "456",
                "addr:street": "Pimple Saudagar Road",
                "addr:postcode": "411027",
                "addr:city": "Pune",
            },
        )
        classification = self._make_classification("Pimple Saudagar", "medium", "bounding_box")
        record = osm_element_to_record(
            elem, classification, self.extract_info, "Clothing stores", "medium"
        )
        assert record.address == "456, Pimple Saudagar Road, 411027, Pune"
        assert record.locality == "Pimple Saudagar"

    def test_phone_extraction(self):
        """Phone is extracted from contact:* tags."""
        elem = OSMElement(
            elem_type="node",
            elem_id=1,
            lat=18.5682,
            lon=73.8106,
            tags={
                "name": "Test",
                "amenity": "cafe",
                "contact:phone": "+91 98765 43210",
            },
        )
        classification = self._make_classification("Aundh", "medium", "bounding_box")
        record = osm_element_to_record(
            elem, classification, self.extract_info, "Restaurants and cafes", "medium"
        )
        assert record.phone == "+91 98765 43210"

    def test_website_extraction(self):
        """Website is extracted from website/contact:website tags."""
        elem = OSMElement(
            elem_type="node",
            elem_id=1,
            lat=18.5682,
            lon=73.8106,
            tags={
                "name": "Test",
                "shop": "supermarket",
                "contact:website": "https://example.com",
            },
        )
        classification = self._make_classification("Aundh", "medium", "bounding_box")
        record = osm_element_to_record(
            elem, classification, self.extract_info, "Grocery stores", "medium"
        )
        assert record.website == "https://example.com"

    def test_social_links_extraction(self):
        """Social media links are extracted from contact:* tags."""
        elem = OSMElement(
            elem_type="node",
            elem_id=1,
            lat=18.5682,
            lon=73.8106,
            tags={
                "name": "Test",
                "amenity": "restaurant",
                "contact:facebook": "https://facebook.com/test",
                "contact:instagram": "https://instagram.com/test",
            },
        )
        classification = self._make_classification("Aundh", "medium", "bounding_box")
        record = osm_element_to_record(
            elem, classification, self.extract_info, "Restaurants and cafes", "medium"
        )
        assert "https://facebook.com/test" in record.social_media_links
        assert "https://instagram.com/test" in record.social_media_links

    def test_no_name_still_creates_record(self):
        """Element without name still creates a record (empty name)."""
        elem = OSMElement(
            elem_type="node",
            elem_id=1,
            lat=18.5682,
            lon=73.8106,
            tags={"shop": "supermarket"},
        )
        classification = self._make_classification("Aundh", "medium", "bounding_box")
        record = osm_element_to_record(
            elem, classification, self.extract_info, "Grocery stores", "medium"
        )
        assert record.name == ""  # empty string, not None

    def test_extract_info_preserved(self):
        """Extract metadata is preserved in raw_data."""
        elem = OSMElement(
            elem_type="node",
            elem_id=1,
            lat=18.5682,
            lon=73.8106,
            tags={"name": "Test", "shop": "supermarket"},
        )
        classification = self._make_classification("Aundh", "medium", "bounding_box")
        record = osm_element_to_record(
            elem, classification, self.extract_info, "Grocery stores", "medium"
        )
        assert record.raw_data["extract_source_url"] == self.extract_info.source_url
        assert record.raw_data["extract_filename"] == self.extract_info.filename
        assert record.raw_data["extract_timestamp"] == "20261227"
        assert record.raw_data["extract_processed_at"] == self.extract_info.processed_at


# ---------------------------------------------------------------------------
# Helper function tests
# ---------------------------------------------------------------------------

class TestHelpers(unittest.TestCase):
    """Tests for helper functions."""

    def test_build_address(self):
        assert _build_address({
            "addr:housenumber": "123",
            "addr:street": "Main St",
            "addr:postcode": "411027",
        }) == "123, Main St, 411027"
        assert _build_address({}) is None
        assert _build_address({"addr:street": "Only Street"}) == "Only Street"

    def test_extract_phone(self):
        assert _extract_phone({"phone": "12345"}) == "12345"
        assert _extract_phone({"contact:phone": "67890"}) == "67890"
        assert _extract_phone({"phone": "12345", "contact:phone": "67890"}) == "12345"
        assert _extract_phone({}) is None

    def test_extract_website(self):
        assert _extract_website({"website": "https://example.com"}) == "https://example.com"
        assert _extract_website({"contact:website": "https://contact.com"}) == "https://contact.com"
        assert _extract_website({}) is None


# ---------------------------------------------------------------------------
# Storage integration tests
# ---------------------------------------------------------------------------

class TestStorageIntegration(unittest.TestCase):
    """Tests for storing PBF-derived records in SQLite."""

    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.store = BusinessStore(self.tmp.name)

    def tearDown(self):
        self.store.close()
        os.unlink(self.tmp.name)

    def test_store_osm_record(self):
        """Store a PBF-derived BusinessRecord in SQLite."""
        record = BusinessRecord(
            name="Test Cafe",
            category="Restaurants and cafes",
            locality="Aundh",
            address="123 Main St",
            phone="+91 20 1234 5678",
            website="https://cafe.example.com",
            source_url="https://www.openstreetmap.org/node/12345",
            source_name="OpenStreetMap",
            category_confidence="high",
            locality_confidence="high",
            raw_data={
                "provider": "OpenStreetMap",
                "osm_type": "node",
                "osm_id": 12345,
                "external_id": "node/12345",
                "attribution": "© OpenStreetMap contributors, ODbL license",
            },
        )
        result = self.store.upsert(record)
        assert result["inserted"] is True
        assert self.store.count() == 1

    def test_dedup_across_pbf_extracts(self):
        """Same business from two PBF extracts dedups."""
        r1 = BusinessRecord(
            name="Shiv Sagar",
            category="Restaurants and cafes",
            locality="Aundh",
            address="123 MG Road",
            phone="+91 20 2588 7891",
            source_url="https://www.openstreetmap.org/node/12345",
            source_name="OpenStreetMap",
        )
        r2 = BusinessRecord(
            name="Shiv Sagar",
            category="Restaurants and cafes",
            locality="Aundh",
            address="123 MG Road",
            phone="+91 20 2588 7891",
            source_url="https://www.openstreetmap.org/node/67890",
            source_name="OpenStreetMap",
        )
        first = self.store.upsert(r1)
        second = self.store.upsert(r2)
        assert first["inserted"] is True
        assert second["inserted"] is False
        assert self.store.count() == 1

    def test_query_by_locality_and_category(self):
        """Query records by locality and category."""
        self.store.upsert(BusinessRecord(
            name="Cafe A", category="Restaurants and cafes",
            locality="Aundh", phone="111",
            source_url="https://osm.org/node/1", source_name="OpenStreetMap",
        ))
        self.store.upsert(BusinessRecord(
            name="Mart B", category="Grocery stores",
            locality="Pimple Gurav", phone="222",
            source_url="https://osm.org/node/2", source_name="OpenStreetMap",
        ))
        self.store.upsert(BusinessRecord(
            name="Cafe C", category="Restaurants and cafes",
            locality="Aundh", phone="333",
            source_url="https://osm.org/node/3", source_name="OpenStreetMap",
        ))

        aundh = self.store.find_by_locality("Aundh")
        assert len(aundh) == 2

        cafes = self.store.count_by_category()
        cat_map = {r["category"]: r["c"] for r in cafes}
        assert cat_map.get("Restaurants and cafes") == 2
        assert cat_map.get("Grocery stores") == 1


if __name__ == "__main__":
    unittest.main()
