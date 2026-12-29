"""
Unit tests for Phase 2 providers with mocked API responses.

No external network or API credentials are required. Each provider is fed
canned JSON/CSV responses to verify parsing, mapping, and dedup behaviour.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import unittest
from unittest.mock import patch

from business_finder.config import AppConfig, ScrapePolicy
from business_finder.discovery import (
    CSVImportSource,
    FoursquareSource,
    GooglePlacesSource,
    JustdialSource,
    OpenStreetMapSource,
)
from business_finder.models import BusinessRecord
from business_finder.storage import BusinessStore


class MockUrlopen:
    """Context-manager-style mock for urllib.request.urlopen."""

    def __init__(self, payload: dict, status: int = 200):
        self._body = json.dumps(payload).encode("utf-8")
        self.status = status

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def make_config() -> AppConfig:
    return AppConfig(localities=["Aundh"], city="Pune", state="Maharashtra",
                     country="India", categories=["Grocery stores"])


class TestGooglePlacesSource(unittest.TestCase):
    def setUp(self):
        self.cfg = make_config()
        self.cfg.api.google_places.api_key = "test-key"
        self.cfg.api.google_places.enabled = True

    @patch("business_finder.discovery.urllib.request.urlopen")
    def test_discover_parses_places(self, mock_urlopen):
        mock_urlopen.return_value = MockUrlopen({
            "places": [
                {
                    "id": "ChIJabc123",
                    "displayName": {"text": "Cafe Mocha"},
                    "formattedAddress": "123 Main St, Aundh, Pune",
                    "location": {"latitude": 18.5682, "longitude": 73.8106},
                    "types": ["bakery"],
                    "websiteUri": "https://cafemocha.example.com",
                    "nationalPhoneNumber": "020 1234 5678",
                }
            ]
        })
        src = GooglePlacesSource(self.cfg, self.cfg.policy)
        self.assertTrue(src.is_available())
        records = src.discover("Aundh", "Bakeries")
        self.assertEqual(len(records), 1)
        rec = records[0]
        self.assertEqual(rec.name, "Cafe Mocha")
        self.assertEqual(rec.category, "Bakeries")
        self.assertEqual(rec.address, "123 Main St, Aundh, Pune")
        self.assertEqual(rec.phone, "02012345678")
        self.assertEqual(rec.website, "https://cafemocha.example.com")
        self.assertEqual(rec.source_name, "Google Places")
        self.assertEqual(rec.raw_data["provider"], "Google Places")
        self.assertEqual(rec.raw_data["place_id"], "ChIJabc123")
        # With source_record_id set, dedup_key is source_name:source_record_id.
        self.assertEqual(rec.dedup_key(), "Google Places:ChIJabc123")

    @patch("business_finder.discovery.urllib.request.urlopen")
    def test_unavailable_without_key(self, mock_urlopen):
        cfg = make_config()
        cfg.api.google_places.enabled = False
        src = GooglePlacesSource(cfg, cfg.policy)
        self.assertFalse(src.is_available())
        self.assertEqual(src.discover("Aundh", "Bakeries"), [])


class TestFoursquareSource(unittest.TestCase):
    def setUp(self):
        self.cfg = make_config()
        self.cfg.api.foursquare.api_key = "test-key"
        self.cfg.api.foursquare.enabled = True

    @patch("business_finder.discovery.urllib.request.urlopen")
    def test_discover_parses_foursquare(self, mock_urlopen):
        mock_urlopen.return_value = MockUrlopen({
            "results": [
                {
                    "fsq_id": "fsq456",
                    "name": "Reliance Mart",
                    "location": {"formatted_address": "123 Market Road, Aundh, Pune"},
                    "tel": "020 9876 5432",
                    "website": "https://reliancemart.example.com",
                    "categories": [{"name": "Grocery Store"}],
                }
            ]
        })
        src = FoursquareSource(self.cfg, self.cfg.policy)
        self.assertTrue(src.is_available())
        records = src.discover("Aundh", "Grocery stores")
        self.assertEqual(len(records), 1)
        rec = records[0]
        self.assertEqual(rec.name, "Reliance Mart")
        self.assertEqual(rec.phone, "02098765432")
        self.assertEqual(rec.website, "https://reliancemart.example.com")
        self.assertEqual(rec.source_name, "Foursquare")
        self.assertEqual(rec.raw_data["provider"], "Foursquare")
        self.assertEqual(rec.raw_data["fsq_id"], "fsq456")

    def test_unavailable_without_key(self):
        cfg = make_config()
        src = FoursquareSource(cfg, cfg.policy)
        self.assertFalse(src.is_available())


class TestOpenStreetMapSource(unittest.TestCase):
    def setUp(self):
        self.cfg = make_config()

    @patch("business_finder.discovery.urllib.request.urlopen")
    def test_discover_parses_overpass(self, mock_urlopen):
        mock_urlopen.return_value = MockUrlopen({
            "elements": [
                {
                    "type": "node",
                    "id": 123456,
                    "lat": 18.5682,
                    "lon": 73.8106,
                    "tags": {
                        "name": "Fine Foods",
                        "shop": "bakery",
                        "addr:street": "Shankarao Gaikwad path",
                        "addr:postcode": "411007",
                        "addr:city": "Pune",
                        "phone": "020 1111 2222",
                        "website": "https://finefoods.example.com",
                    },
                }
            ]
        })
        src = OpenStreetMapSource(self.cfg, self.cfg.policy)
        self.assertTrue(src.is_available())
        records = src.discover("Aundh", "Bakeries")
        self.assertGreaterEqual(len(records), 1)
        rec = records[0]
        self.assertEqual(rec.name, "Fine Foods")
        self.assertEqual(rec.category, "Bakeries")
        self.assertEqual(rec.source_name, "OpenStreetMap")
        self.assertEqual(rec.raw_data["provider"], "OpenStreetMap")
        self.assertEqual(rec.raw_data["osm_type"], "node")
        self.assertEqual(rec.raw_data["osm_id"], 123456)
        self.assertEqual(rec.raw_data["external_id"], "node/123456")
        self.assertIn("© OpenStreetMap contributors", rec.raw_data["attribution"])
        self.assertEqual(rec.source_url,
                         "https://www.openstreetmap.org/node/123456")
        # Category and locality confidence should be set.
        self.assertIn(rec.category_confidence, ["high", "medium", "low"])
        self.assertIn(rec.locality_confidence, ["high", "medium", "low"])


class TestCSVImportSource(unittest.TestCase):
    def test_discover_imports_csv(self):
        csv_content = (
            "name,category,locality,address,phone,website,source_url,source_name\n"
            "KG Grocery,Grocery stores,Pimple Gurav,\"56, Road, Pune\",9876543210,"
            "https://kg.example.com,https://kg.example.com,Manual Research\n"
        )
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False,
                                         encoding="utf-8") as fh:
            fh.write(csv_content)
            path = fh.name
        try:
            cfg = make_config()
            src = CSVImportSource(cfg, cfg.policy, path)
            self.assertTrue(src.is_available())
            records = src.discover("Pimple Gurav", "Grocery stores")
            self.assertEqual(len(records), 1)
            rec = records[0]
            self.assertEqual(rec.name, "KG Grocery")
            self.assertEqual(rec.locality, "Pimple Gurav")
            self.assertEqual(rec.phone, "9876543210")
            self.assertEqual(rec.website, "https://kg.example.com")
            self.assertEqual(rec.source_name, "CSV Import")
        finally:
            os.unlink(path)

    def test_missing_file_unavailable(self):
        cfg = make_config()
        src = CSVImportSource(cfg, cfg.policy, "/tmp/does_not_exist.csv")
        self.assertFalse(src.is_available())


class TestJustdialBlocked(unittest.TestCase):
    def test_blocked_when_403(self):
        cfg = make_config()
        src = JustdialSource(cfg, cfg.policy)
        self.assertTrue(src.is_available())
        src._blocked = True
        self.assertFalse(src.is_available())


class TestCrossProviderDedup(unittest.TestCase):
    def test_same_business_from_two_providers_dedups(self):
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        store = BusinessStore(tmp.name)
        try:
            r1 = BusinessRecord(
                name="Cafe Mocha", category="Restaurants and cafes",
                locality="Aundh", address="123 Main St", phone="02012345678",
                website="https://cafemocha.example.com",
                source_url="https://maps.google.com/?cid=ChIJabc123",
                source_name="Google Places",
            )
            r2 = BusinessRecord(
                name="Cafe Mocha", category="Restaurants and cafes",
                locality="Aundh", address="123 Main St", phone="02012345678",
                website="https://cafemocha.example.com",
                source_url="https://www.openstreetmap.org/node/123456",
                source_name="OpenStreetMap",
            )
            first = store.upsert(r1)
            second = store.upsert(r2)
            self.assertTrue(first["inserted"])
            self.assertFalse(second["inserted"])
            self.assertEqual(store.count(), 1)
        finally:
            store.close()
            os.unlink(tmp.name)


class MockSelectorList:
    def __init__(self, values):
        self._values = values

    def getall(self):
        return list(self._values)


class MockPage:
    def __init__(self, html: str, status: int = 200):
        self.status = status
        self.html = html

    def css(self, selector: str):
        if selector == "title::text":
            m = re.search(r"<title>(.*?)</title>", self.html, re.I | re.S)
            return MockSelectorList([m.group(1).strip()] if m else [])
        if selector == 'meta[name="description"]::attr(content)':
            m = re.search(r'name="description"\s+content="([^"]+)"',
                          self.html, re.I | re.S)
            return MockSelectorList([m.group(1).strip()] if m else [])
        if selector == "a::attr(href)":
            return MockSelectorList(re.findall(r'href=["\']([^"\']+)["\']',
                                               self.html))
        if selector in (
            '[itemtype*="Product"], .product, .product-card, .item-card, '
            '[class*="product"], [class*="catalogue"], [class*="catalog"]'
        ):
            return MockSelectorList(
                re.findall(r'<div[^>]*class="([^"]*product[^"]*)"', self.html,
                           re.I)
            )
        return MockSelectorList([])


class TestEnrichment(unittest.TestCase):
    @patch("business_finder.enrichment.Fetcher.get")
    def test_extract_website_features(self, mock_get):
        html = (
            "<html><head><title>Test Cafe</title>"
            '<meta name="description" content="A great cafe in Aundh.">'
            "</head><body>"
            "<a href='https://facebook.com/testcafe'>Facebook</a>"
            "<a href='https://instagram.com/testcafe'>Instagram</a>"
            "<a href='https://wa.me/9876543210'>WhatsApp</a>"
            "<p>Book your appointment online</p>"
            "<p>Order food for delivery</p>"
            "<p>Contact us today</p>"
            "<p>Login to customer portal</p>"
            "<div class=\"product\">Coffee</div>"
            "</body></html>"
        )
        mock_get.return_value = MockPage(html, status=200)

        from business_finder.enrichment import extract_website_features
        feats = extract_website_features("https://testcafe.example.com")

        self.assertEqual(feats["title"], "Test Cafe")
        self.assertEqual(feats["description"], "A great cafe in Aundh.")
        self.assertTrue(any("facebook.com" in s for s in feats["social_media_links"]))
        self.assertTrue(any("instagram.com" in s for s in feats["social_media_links"]))
        self.assertTrue(any("wa.me" in s for s in feats["whatsapp_links"]))
        self.assertTrue(feats["online_booking"])
        self.assertTrue(feats["online_ordering"])
        self.assertTrue(feats["contact_form"])
        self.assertTrue(feats["customer_portal"])
        self.assertTrue(feats["product_catalogue"])
        self.assertIsNone(feats["error"])

    @patch("business_finder.enrichment.Fetcher.get")
    def test_extract_access_restricted(self, mock_get):
        mock_get.return_value = MockPage("<html>blocked</html>", status=403)

        from business_finder.enrichment import extract_website_features
        feats = extract_website_features("https://blocked.example.com")
        self.assertIsNotNone(feats["error"])


if __name__ == "__main__":
    unittest.main()
