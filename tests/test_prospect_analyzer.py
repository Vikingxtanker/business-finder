"""
Tests for Phase 2.2.7 prospect analysis.

All tests run offline: no network, no API keys, no modification of the
source database (data/businesses.db is never opened by these tests).
"""

from __future__ import annotations

import csv
import json
import os
import tempfile
from typing import Optional
import unittest

from business_finder.models import BusinessRecord
from business_finder.storage import BusinessStore
from business_finder.prospect_rules import (
    ALL_PROSPECT_CLASSES,
    HEALTHCARE, EDUCATION, PROFESSIONAL, RETAIL, FOOD, AUTOMOTIVE,
    FINANCIAL, PUBLIC, RELIGIOUS, TOURIST, COMMERCIAL, OTHER,
    ClassificationConfig, ClassificationResult,
    DigitalPresenceResult, OpportunityIndicators, ProspectAnalysis,
    ProspectScore, ScoreFactor, ScoringConfig, WebsiteChecker,
    analyze_digital_presence, build_opportunity_indicators,
    classify_record, compute_opportunity_indicators, score_prospect,
)
from business_finder.prospect_analyzer import (
    audit_database, analyse_records, load_all_records, row_to_record,
    run_analysis, write_prospects_csv, write_manual_verification_csv,
    write_priority_candidates_csv, _requires_manual_verification,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_record(
    name: str,
    category: str = "Unmapped",
    locality: str = "Aundh",
    *,
    basic_category: Optional[str] = None,
    taxonomy: Optional[dict] = None,
    confidence: float = 0.8,
    confidence_band: str = "medium",
    phone: Optional[str] = None,
    website: Optional[str] = None,
    emails=None,
    social=None,
    has_phone: bool = False,
    has_website: bool = False,
    has_email: bool = False,
    has_social: bool = False,
    address_complete: bool = True,
    locality_assignment: str = "strong",
    duplicate_candidate: bool = False,
    source_record_id: Optional[str] = None,
    **extra,
) -> BusinessRecord:
    return BusinessRecord(
        name=name,
        category=category,
        locality=locality,
        address="123 Example Road, Pune",
        city="Pune",
        state="Maharashtra",
        country="India",
        phone=phone,
        website=website,
        social_media_links=list(social or []),
        source_name="Overture Maps",
        source_record_id=source_record_id or f"overture:{abs(hash(name)) % 10**6}",
        overture_gers_id=(source_record_id or f"gers-{abs(hash(name)) % 10**6}"),
        overture_release="2026-12-16.0",
        overture_basic_category=basic_category,
        overture_taxonomy=taxonomy,
        overture_confidence=confidence,
        operating_status="unknown",
        has_phone=has_phone,
        has_website=has_website,
        has_email=has_email,
        has_social=has_social,
        address_complete=address_complete,
        confidence_band=confidence_band,
        locality_assignment=locality_assignment,
        duplicate_candidate=duplicate_candidate,
        raw_data={"emails": list(emails or [])},
        **extra,
    )


def temp_store() -> str:
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    return path


# ---------------------------------------------------------------------------
# Classification tests
# ---------------------------------------------------------------------------

class TestClassification(unittest.TestCase):

    def test_taxonomy_primary_healthcare(self):
        rec = make_record(
            "City Clinic", category="Unmapped",
            taxonomy={"primary": "clinic", "hierarchy": ["health_care", "clinic"]},
        )
        result = classify_record(rec)
        self.assertEqual(result.prospect_class, HEALTHCARE)
        self.assertEqual(result.confidence, "high")
        self.assertEqual(result.rule, "taxonomy.primary")
        self.assertEqual(result.project_category, "Unmapped")  # preserved
        self.assertEqual(result.overture_basic_category, None)
        self.assertEqual(result.overture_taxonomy, rec.overture_taxonomy)

    def test_taxonomy_primary_school_education(self):
        rec = make_record(
            "Vidya School", category="Unmapped",
            taxonomy={"primary": "school", "hierarchy": ["education", "school"]},
        )
        result = classify_record(rec)
        self.assertEqual(result.prospect_class, EDUCATION)
        self.assertEqual(result.confidence, "high")

    def test_project_category_food(self):
        rec = make_record("Shiv Sagar", category="Restaurants and cafes")
        result = classify_record(rec)
        self.assertEqual(result.prospect_class, FOOD)
        self.assertEqual(result.confidence, "high")
        self.assertEqual(result.rule, "project_category")

    def test_project_category_professional(self):
        rec = make_record("Rao & Associates", category="Professional services")
        result = classify_record(rec)
        self.assertEqual(result.prospect_class, PROFESSIONAL)
        self.assertEqual(result.rule, "project_category")

    def test_project_category_retail(self):
        rec = make_record("Globus", category="Clothing stores")
        result = classify_record(rec)
        self.assertEqual(result.prospect_class, RETAIL)

    def test_strong_name_keyword_beats_vague_basic_category(self):
        # basic_category='shopping' (vague -> retail) but name says hospital.
        rec = make_record(
            "Ayushri Multispeciality Hospital", category="Unmapped",
            basic_category="shopping",
            taxonomy={"primary": "shopping", "hierarchy": ["shopping"]},
        )
        result = classify_record(rec)
        self.assertEqual(result.prospect_class, HEALTHCARE)
        self.assertEqual(result.rule, "name_keyword")

    def test_basic_category_government_office_public(self):
        rec = make_record(
            "Municipal Office", category="Unmapped",
            basic_category="government_office",
            taxonomy={"primary": "government_office"},
        )
        result = classify_record(rec)
        self.assertEqual(result.prospect_class, PUBLIC)

    def test_basic_category_bank_financial(self):
        rec = make_record(
            "Central Bank Branch", category="Unmapped",
            basic_category="bank",
            taxonomy={"primary": "bank"},
        )
        result = classify_record(rec)
        self.assertEqual(result.prospect_class, FINANCIAL)

    def test_basic_category_historic_site_tourist(self):
        rec = make_record(
            "Shaniwar Wada", category="Unmapped",
            basic_category="historic_site",
            taxonomy={"primary": "historic_site"},
        )
        result = classify_record(rec)
        self.assertEqual(result.prospect_class, TOURIST)

    def test_hierarchy_health_care(self):
        rec = make_record(
            "Imaging Centre", category="Unmapped",
            taxonomy={"primary": "diagnostics_imaging_or_lab_service",
                      "hierarchy": ["health_care", "diagnostics"]},
        )
        result = classify_record(rec)
        # taxonomy.primary maps to healthcare too
        self.assertEqual(result.prospect_class, HEALTHCARE)

    def test_unmapped_vague_falls_back_to_other(self):
        rec = make_record(
            "Acme Industrieworks", category="Unmapped",
            basic_category="b2b_industrial_and_machine_service",
            taxonomy={"primary": "b2b_industrial_and_machine_service"},
        )
        result = classify_record(rec)
        self.assertEqual(result.prospect_class, OTHER)
        self.assertEqual(result.confidence, "low")
        self.assertEqual(result.rule, "none")

    def test_generic_name_keyword_retail(self):
        rec = make_record(
            "Shree Mart", category="Unmapped",
            basic_category="media_service",
            taxonomy={"primary": "media_service"},
        )
        result = classify_record(rec)
        self.assertEqual(result.prospect_class, RETAIL)
        self.assertEqual(result.rule, "name_keyword")
        self.assertEqual(result.confidence, "low")

    def test_original_fields_preserved(self):
        taxonomy = {"primary": "clinic", "hierarchy": ["health_care"]}
        rec = make_record("City Clinic", category="Unmapped",
                          basic_category="shopping", taxonomy=taxonomy)
        result = classify_record(rec)
        self.assertEqual(result.project_category, "Unmapped")
        self.assertEqual(result.overture_basic_category, "shopping")
        self.assertEqual(result.overture_taxonomy, taxonomy)
        # The record itself must not be mutated.
        self.assertEqual(rec.category, "Unmapped")
        self.assertEqual(rec.overture_basic_category, "shopping")

    def test_all_classes_are_strings(self):
        self.assertEqual(len(ALL_PROSPECT_CLASSES), 12)
        self.assertTrue(all(isinstance(c, str) for c in ALL_PROSPECT_CLASSES))


# ---------------------------------------------------------------------------
# Digital presence tests
# ---------------------------------------------------------------------------

class TestDigitalPresence(unittest.TestCase):

    def test_no_usable_contact(self):
        rec = make_record("Quiet Business", category="Grocery stores",
                          phone=None, website=None)
        presence = analyze_digital_presence(rec)
        self.assertFalse(presence.has_phone)
        self.assertFalse(presence.has_email)
        self.assertFalse(presence.has_social)
        self.assertFalse(presence.has_website_field)
        self.assertTrue(presence.no_usable_contact)
        self.assertEqual(presence.contact_methods, [])
        self.assertTrue(any("No usable contact" in o for o in presence.observations))

    def test_phone_only(self):
        rec = make_record("Phone Shop", category="Retail shops",
                          phone="+919876543210", has_phone=True)
        presence = analyze_digital_presence(rec)
        self.assertTrue(presence.has_phone)
        self.assertEqual(presence.contact_methods, ["phone"])
        self.assertFalse(presence.no_usable_contact)
        self.assertFalse(presence.social_only)

    def test_social_only(self):
        rec = make_record("Social Shop", category="Retail shops",
                          social=["https://www.facebook.com/x"],
                          has_social=True)
        presence = analyze_digital_presence(rec)
        self.assertTrue(presence.social_only)
        self.assertEqual(presence.contact_methods, ["social"])

    def test_invalid_website(self):
        rec = make_record("Bad URL", category="Grocery stores",
                          website="ftp://example.com")
        presence = analyze_digital_presence(rec)
        self.assertEqual(presence.website_field_status, "invalid")
        self.assertTrue(any("malformed" in o for o in presence.observations))

    def test_valid_website(self):
        rec = make_record("Online Shop", category="Retail shops",
                          website="https://example.com/", has_website=True)
        presence = analyze_digital_presence(rec)
        self.assertEqual(presence.website_field_status, "available")
        self.assertEqual(presence.website_check.status, "not_checked")

    def test_website_checker_disabled_is_not_checked(self):
        checker = WebsiteChecker(enabled=False)
        rec = make_record("Site", category="Grocery stores",
                          website="https://example.com/")
        presence = analyze_digital_presence(rec, checker=checker)
        self.assertEqual(presence.website_check.status, "not_checked")
        self.assertIsNone(presence.website_check.accessible)


# ---------------------------------------------------------------------------
# Opportunity indicators tests
# ---------------------------------------------------------------------------

class TestOpportunityIndicators(unittest.TestCase):

    def test_website_development_observed_when_no_website(self):
        rec = make_record("No Site", category="Grocery stores",
                          phone="+919876543210", has_phone=True)
        presence = analyze_digital_presence(rec)
        cls = classify_record(rec)
        indicators = compute_opportunity_indicators(rec, presence, cls)
        opp = build_opportunity_indicators(indicators)
        web = next(i for i in opp.indicators if i.service == "Website development")
        self.assertTrue(web.relevant)
        self.assertEqual(web.basis, "observed")
        self.assertIn("No website listed", web.observed)
        self.assertGreaterEqual(opp.relevant_count, 1)

    def test_website_development_not_relevant_when_website_present(self):
        rec = make_record("Site", category="Restaurants and cafes",
                          website="https://example.com/", has_website=True)
        presence = analyze_digital_presence(rec)
        cls = classify_record(rec)
        indicators = compute_opportunity_indicators(rec, presence, cls)
        opp = build_opportunity_indicators(indicators)
        web = next(i for i in opp.indicators if i.service == "Website development")
        self.assertFalse(web.relevant)

    def test_healthcare_gets_digital_prescriptions(self):
        rec = make_record("City Clinic", category="Unmapped",
                          taxonomy={"primary": "clinic"})
        presence = analyze_digital_presence(rec)
        cls = classify_record(rec)
        indicators = compute_opportunity_indicators(rec, presence, cls)
        opp = build_opportunity_indicators(indicators)
        rx = next(i for i in opp.indicators
                  if i.service == "Digital prescriptions and clinic workflows")
        self.assertTrue(rx.relevant)
        self.assertEqual(rx.basis, "category_rule")

    def test_retail_gets_inventory_order_management(self):
        rec = make_record("Shree Mart", category="Grocery stores")
        presence = analyze_digital_presence(rec)
        cls = classify_record(rec)
        indicators = compute_opportunity_indicators(rec, presence, cls)
        opp = build_opportunity_indicators(indicators)
        inv = next(i for i in opp.indicators
                   if i.service == "Inventory or order management")
        self.assertTrue(inv.relevant)

    def test_whatsapp_observed_when_link_present(self):
        rec = make_record("Chat Shop", category="Retail shops",
                          phone="+919876543210", has_phone=True,
                          social=["https://wa.me/919876543210"], has_social=True)
        presence = analyze_digital_presence(rec)
        cls = classify_record(rec)
        indicators = compute_opportunity_indicators(rec, presence, cls)
        opp = build_opportunity_indicators(indicators)
        wa = next(i for i in opp.indicators if i.service == "WhatsApp integration")
        self.assertTrue(wa.relevant)
        self.assertEqual(wa.basis, "observed")

    def test_indicators_distinguish_observed_from_hypothesis(self):
        rec = make_record("Clinic", category="Unmapped",
                          taxonomy={"primary": "clinic"})
        presence = analyze_digital_presence(rec)
        cls = classify_record(rec)
        indicators = compute_opportunity_indicators(rec, presence, cls)
        opp = build_opportunity_indicators(indicators)
        for ind in opp.indicators:
            self.assertIn(ind.basis, ("observed", "category_rule"))
            self.assertIn(ind.confidence, ("high", "medium", "low"))
        # Website dev missing -> observed basis.
        web = next(i for i in opp.indicators if i.service == "Website development")
        self.assertEqual(web.basis, "observed")
        # Booking is category-based hypothesis.
        booking = next(i for i in opp.indicators
                       if i.service == "Online appointment booking")
        self.assertEqual(booking.basis, "category_rule")


# ---------------------------------------------------------------------------
# Scoring tests
# ---------------------------------------------------------------------------

class TestScoring(unittest.TestCase):

    def _full_analysis(self, rec: BusinessRecord) -> ProspectAnalysis:
        cls = classify_record(rec)
        presence = analyze_digital_presence(rec)
        indicators = compute_opportunity_indicators(rec, presence, cls)
        opp = build_opportunity_indicators(indicators)
        score = score_prospect(rec, presence, cls, opp)
        return ProspectAnalysis(record=rec, classification=cls,
                                presence=presence, indicators=opp, score=score)

    def test_score_is_deterministic(self):
        rec = make_record("Deterministic Store", category="Grocery stores",
                          phone="+919876543210", website="https://example.com/",
                          emails=["a@b.com"], social=["https://facebook.com/x"],
                          has_phone=True, has_website=True, has_email=True,
                          has_social=True, confidence=0.92, confidence_band="high",
                          locality_assignment="strong")
        a1 = self._full_analysis(rec)
        a2 = self._full_analysis(rec)
        self.assertEqual(a1.score.total, a2.score.total)
        self.assertEqual(a1.score.tier, a2.score.tier)
        self.assertEqual(
            [f.points for f in a1.score.factors],
            [f.points for f in a2.score.factors],
        )

    def test_score_bounds_and_factors_sum(self):
        rec = make_record("Scored", category="Grocery stores")
        analysis = self._full_analysis(rec)
        self.assertGreaterEqual(analysis.score.total, 0.0)
        self.assertLessEqual(analysis.score.total, 100.0)
        total = round(sum(f.points for f in analysis.score.factors), 1)
        self.assertEqual(total, analysis.score.total)
        self.assertEqual(len(analysis.score.factors), 6)
        self.assertTrue(all(f.max_points > 0 for f in analysis.score.factors))
        self.assertTrue(all(f.points <= f.max_points for f in analysis.score.factors))

    def test_score_without_contacts_is_not_removed(self):
        rec = make_record("Ghost", category="Unmapped",
                          taxonomy={"primary": "b2b_service"},
                          phone=None, website=None)
        analysis = self._full_analysis(rec)
        self.assertIsInstance(analysis.score.total, float)
        # Very low confidence + no contact still yields a score, not None.
        self.assertGreaterEqual(analysis.score.total, 0.0)

    def test_tier_thresholds(self):
        # High tier: retail, strong, high confidence, all contacts, no website.
        rec = make_record("A", category="Grocery stores",
                          phone="+919876543210", website=None,
                          emails=["a@b.com"], social=["https://facebook.com/x"],
                          has_phone=True, has_email=True, has_social=True,
                          confidence=0.95, confidence_band="high",
                          locality_assignment="strong")
        analysis = self._full_analysis(rec)
        self.assertEqual(analysis.score.tier, "high")
        self.assertGreaterEqual(analysis.score.total, 75.0)

    def test_no_contacts_lowers_score_but_record_kept(self):
        with_contacts = make_record("A", category="Grocery stores",
                                    phone="+919876543210", website="https://x.com",
                                    emails=["a@b.com"], social=["https://facebook.com/x"],
                                    has_phone=True, has_website=True,
                                    has_email=True, has_social=True,
                                    confidence=0.95, confidence_band="high",
                                    locality_assignment="strong")
        without_contacts = make_record("B", category="Grocery stores",
                                       phone=None, website=None,
                                       confidence=0.95, confidence_band="high",
                                       locality_assignment="strong")
        s1 = self._full_analysis(with_contacts).score.total
        s2 = self._full_analysis(without_contacts).score.total
        self.assertGreater(s1, s2)
        self.assertGreaterEqual(s2, 0.0)

    def test_score_reasons_are_non_empty(self):
        rec = make_record("A", category="Grocery stores")
        analysis = self._full_analysis(rec)
        self.assertTrue(analysis.score.reasons)
        self.assertTrue(all(isinstance(r, str) for r in analysis.score.reasons))

    def test_score_factor_names(self):
        rec = make_record("A", category="Grocery stores")
        analysis = self._full_analysis(rec)
        names = [f.name for f in analysis.score.factors]
        self.assertEqual(
            names,
            ["commercial_relevance", "locality_assignment", "overture_confidence",
             "contact_methods", "website_condition", "service_relevance"],
        )


# ---------------------------------------------------------------------------
# Store / audit integration tests
# ---------------------------------------------------------------------------

class TestAuditAndAnalysis(unittest.TestCase):

    def setUp(self):
        self.path = temp_store()
        self.store = BusinessStore(self.path)
        self.records = [
            make_record("Cafe Day", category="Restaurants and cafes",
                        locality="Aundh", phone="+919876543210",
                        website="https://cafeday.example.com",
                        has_phone=True, has_website=True,
                        confidence=0.95, confidence_band="high",
                        locality_assignment="strong",
                        source_record_id="overture:aaa"),
            make_record("City Clinic", category="Unmapped",
                        locality="Pimple Gurav",
                        taxonomy={"primary": "clinic"},
                        phone="+919876543211", has_phone=True,
                        confidence=0.5, confidence_band="low",
                        locality_assignment="approximate",
                        source_record_id="overture:bbb"),
            make_record("Ghost Biz", category="Unmapped",
                        locality="Sangvi",
                        taxonomy={"primary": "b2b_service"},
                        confidence_band="very_low",
                        locality_assignment="unassigned",
                        source_record_id="overture:ccc"),
        ]
        for r in self.records:
            self.store.upsert(r)

    def tearDown(self):
        self.store.close()
        os.unlink(self.path)

    def test_load_all_records_returns_all(self):
        loaded = load_all_records(self.store)
        self.assertEqual(len(loaded), 3)
        names = {r.name for r in loaded}
        self.assertEqual(names, {"Cafe Day", "City Clinic", "Ghost Biz"})

    def test_audit_counts(self):
        audit = audit_database(self.store)
        self.assertEqual(audit.total_records, 3)
        by_loc = {i["locality"]: i["c"] for i in audit.by_locality}
        self.assertEqual(by_loc["Aundh"], 1)
        self.assertEqual(by_loc["Pimple Gurav"], 1)
        self.assertEqual(by_loc["Sangvi"], 1)
        by_cat = {i["category"]: i["c"] for i in audit.by_category}
        self.assertEqual(by_cat["Restaurants and cafes"], 1)
        self.assertEqual(by_cat["Unmapped"], 2)
        self.assertEqual(audit.contact_availability["has_phone"], 2)
        self.assertEqual(audit.contact_availability["has_website"], 1)
        self.assertEqual(audit.unknown_operating_status_count, 3)

    def test_analyse_records_keeps_every_record(self):
        analyses = analyse_records(load_all_records(self.store))
        self.assertEqual(len(analyses), 3)
        # No record dropped regardless of missing data / low confidence.
        self.assertEqual({a.record.name for a in analyses},
                         {"Cafe Day", "City Clinic", "Ghost Biz"})

    def test_database_not_modified_by_analysis(self):
        before = self.store.count()
        analyse_records(load_all_records(self.store))
        self.assertEqual(self.store.count(), before)
        # All original records intact.
        loaded = load_all_records(self.store)
        self.assertEqual(len(loaded), 3)

    def test_csv_exports(self):
        out_dir = tempfile.mkdtemp()
        analyses = analyse_records(load_all_records(self.store))
        p = os.path.join(out_dir, "prospects.csv")
        m = os.path.join(out_dir, "manual.csv")
        pri = os.path.join(out_dir, "priority.csv")
        n1 = write_prospects_csv(p, analyses)
        n2 = write_manual_verification_csv(m, analyses)
        n3 = write_priority_candidates_csv(pri, analyses, top_n=2)
        self.assertEqual(n1, 3)
        self.assertEqual(n3, 2)
        with open(pri, newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(rows[0]["rank"], "1")
        self.assertEqual(float(rows[0]["score_total"]),
                         max(float(r["score_total"]) for r in rows))
        # priority file sorted descending by score.
        totals = [float(r["score_total"]) for r in rows]
        self.assertEqual(totals, sorted(totals, reverse=True))
        # Ghost Biz (very low, unassigned, no contacts) should be flagged for
        # manual verification.
        with open(m, newline="", encoding="utf-8") as fh:
            manual = list(csv.DictReader(fh))
        manual_names = {r["name"] for r in manual}
        self.assertIn("Ghost Biz", manual_names)

    def test_run_analysis_end_to_end(self):
        out_dir = tempfile.mkdtemp()
        result = run_analysis(db_path=self.path, output_dir=out_dir, top_n=2)
        self.assertEqual(result.audit.total_records, 3)
        self.assertEqual(len(result.analyses), 3)
        for key in ("prospects_categorized", "manual_verification",
                    "priority_candidates"):
            self.assertIn(key, result.output_files)
            self.assertTrue(os.path.exists(result.output_files[key]))
        # Source database untouched.
        self.assertEqual(self.store.count(), 3)

    def test_manual_verification_flags(self):
        analyses = analyse_records(load_all_records(self.store))
        ghost = next(a for a in analyses if a.record.name == "Ghost Biz")
        requires, reasons = _requires_manual_verification(ghost)
        self.assertTrue(requires)
        self.assertTrue(any("No usable contact" in r for r in reasons))
        self.assertTrue(any("unassigned" in r.lower() or "Incomplete" in r
                            for r in reasons))

        cafe = next(a for a in analyses if a.record.name == "Cafe Day")
        requires_cafe, _ = _requires_manual_verification(cafe)
        self.assertFalse(requires_cafe)


if __name__ == "__main__":
    unittest.main()
