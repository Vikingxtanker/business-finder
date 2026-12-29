"""
Tests for the Local Business Opportunity Finder (Phase 1).

These tests use in-memory/temporary databases and small samples so they run
without hitting any external website.
"""

from __future__ import annotations

import os
import tempfile
import unittest

from business_finder.models import BusinessRecord
from business_finder.storage import BusinessStore
from business_finder.config import AppConfig, ScrapePolicy


class TestBusinessRecordDedup(unittest.TestCase):
    def test_dedup_key_same_record(self):
        r1 = BusinessRecord(
            name="Cafe Mocha",
            category="Restaurants and cafes",
            locality="Aundh",
            address="123 Main St",
            phone="9876543210",
        )
        r2 = BusinessRecord(
            name="Cafe Mocha",
            category="Restaurants and cafes",
            locality="Aundh",
            address="123 Main St",
            phone="9876543210",
        )
        self.assertEqual(r1.dedup_key(), r2.dedup_key())

    def test_dedup_key_differs_on_phone(self):
        r1 = BusinessRecord(
            name="Cafe Mocha", category="Restaurants and cafes",
            locality="Aundh", address="123 Main St", phone="111",
        )
        r2 = BusinessRecord(
            name="Cafe Mocha", category="Restaurants and cafes",
            locality="Aundh", address="123 Main St", phone="222",
        )
        self.assertNotEqual(r1.dedup_key(), r2.dedup_key())

    def test_dedup_key_handles_missing(self):
        r1 = BusinessRecord(name="X", category="Y", locality="Z")
        r2 = BusinessRecord(name="X", category="Y", locality="Z")
        self.assertEqual(r1.dedup_key(), r2.dedup_key())


class TestStorageDedup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.store = BusinessStore(self.tmp.name)

    def tearDown(self):
        self.store.close()
        os.unlink(self.tmp.name)

    def test_insert_then_dedup(self):
        r = BusinessRecord(
            name="Grocery Mart", category="Grocery stores",
            locality="Pimple Gurav", address="A1", phone="9999999999",
            website="https://example.com", source_url="https://justdial.com/x",
        )
        first = self.store.upsert(r)
        self.assertTrue(first["inserted"])
        self.assertEqual(self.store.count(), 1)

        # Same dedup key -> not inserted again.
        r2 = BusinessRecord(
            name="Grocery Mart", category="Grocery stores",
            locality="Pimple Gurav", address="A1", phone="9999999999",
            website="https://example2.com", source_url="https://justdial.com/y",
        )
        second = self.store.upsert(r2)
        self.assertFalse(second["inserted"])
        self.assertEqual(self.store.count(), 1)

    def test_count_by_locality_and_category(self):
        self.store.upsert(BusinessRecord(
            name="A", category="Grocery stores", locality="Pimple Gurav",
            phone="111", source_url="https://example.com/a",
        ))
        self.store.upsert(BusinessRecord(
            name="B", category="Restaurants and cafes", locality="Aundh",
            phone="222", source_url="https://example.com/b",
        ))
        self.store.upsert(BusinessRecord(
            name="C", category="Grocery stores", locality="Pimple Gurav",
            phone="333", source_url="https://example.com/c",
        ))
        loc = {r["locality"]: r["c"] for r in self.store.count_by_locality()}
        self.assertEqual(loc.get("Pimple Gurav"), 2)
        self.assertEqual(loc.get("Aundh"), 1)
        cat = {r["category"]: r["c"] for r in self.store.count_by_category()}
        self.assertEqual(cat.get("Grocery stores"), 2)
        self.assertEqual(cat.get("Restaurants and cafes"), 1)


class TestConfigDefaults(unittest.TestCase):
    def test_default_localities(self):
        cfg = AppConfig()
        self.assertIn("Pimple Gurav", cfg.localities)
        self.assertIn("Aundh", cfg.localities)
        self.assertEqual(cfg.city, "Pune")
        self.assertGreaterEqual(len(cfg.categories), 10)


if __name__ == "__main__":
    unittest.main()
