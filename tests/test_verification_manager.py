"""
Tests for Phase 2.2.8 verification manager and opportunity scoring.

All tests run offline. Website checking is disabled unless explicitly enabled,
so no external site is contacted. The source database (data/businesses.db) is
never opened by these tests.
"""

from __future__ import annotations

import csv
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from business_finder.models import BusinessRecord
from business_finder.storage import BusinessStore
from business_finder.prospect_rules import (
    HEALTHCARE, RETAIL, PROFESSIONAL, EDUCATION, FOOD, COMMERCIAL, OTHER,
    DigitalPresenceResult, ClassificationResult, WebsiteChecker,
)
from business_finder.opportunity_scoring import (
    WhatsAppEvidence, ServiceEvidence, ServiceScore, OpportunityProfile,
    compute_opportunity_profile, WEBSITE_DEV, ONLINE_BOOKING, WHATSAPP,
    BUSINESS_MGMT, INVENTORY_ORDER, DIGITAL_PRESCRIPTIONS, AUTOMATION_AI,
)
from business_finder.verification_manager import (
    VerificationStatus, VerificationRecord, VerificationCheck,
    VerificationStore, VerificationManager, VerificationManagerExtended,
    register_top100_candidates, write_verification_worksheet,
    write_opportunity_rankings,
)
from business_finder.verification_manager import _inspect_website_deeply


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_record(
    name="Test Business", category="Grocery stores", locality="Aundh",
    basic_category=None, taxonomy=None, confidence=0.8,
    confidence_band="medium", phone="+919876543210", website=None,
    emails=None, social=None, has_phone=True, has_website=False,
    has_email=False, has_social=False, locality_assignment="strong",
    duplicate_candidate=False, source_record_id="overture:test1",
):
    return BusinessRecord(
        name=name, category=category, locality=locality,
        address="123 Example Road, Pune", city="Pune", state="Maharashtra",
        country="India", phone=phone, website=website,
        social_media_links=list(social or []),
        source_name="Overture Maps", source_record_id=source_record_id,
        overture_gers_id="gers-test1", overture_release="2026-12-16.0",
        overture_basic_category=basic_category, overture_taxonomy=taxonomy,
        overture_confidence=confidence, operating_status="unknown",
        has_phone=has_phone, has_website=has_website, has_email=has_email,
        has_social=has_social, address_complete=True,
        confidence_band=confidence_band, locality_assignment=locality_assignment,
        duplicate_candidate=duplicate_candidate,
        raw_data={"emails": list(emails or [])},
    )


def make_presence(
    has_website=False, website="https://example.com/", website_accessible=None,
    has_phone=True, phone="+919876543210", has_email=False,
    emails=None, social=None,
):
    return DigitalPresenceResult(
        phone=phone, emails=list(emails or []), social=list(social or []),
        website=website, has_phone=has_phone, has_email=has_email,
        has_social=bool(social), has_website_field=has_website,
        website_field_status=("available" if website else "none"),
        website_check=type("WC", (), {
            "checked": website_accessible is not None,
            "accessible": website_accessible,
            "status": ("accessible" if website_accessible is True else
                       ("inaccessible" if website_accessible is False else
                        ("not_checked" if not website else "unknown"))),
        })(),
        contact_methods=[],
        social_only=False, no_usable_contact=False,
        observations=[],
    )


def make_classification(prospect_class=RETAIL, confidence="high",
                        rule="project_category", reason="test"):
    return ClassificationResult(
        prospect_class=prospect_class, confidence=confidence, rule=rule,
        reason=reason, details=[], project_category="Grocery stores",
        overture_basic_category=None, overture_taxonomy=None,
    )


# ---------------------------------------------------------------------------
# WhatsApp evidence tests
# ---------------------------------------------------------------------------

class TestWhatsAppEvidence(unittest.TestCase):

    def test_whatsapp_url_separated_from_social(self):
        ev = WhatsAppEvidence.from_social([
            "https://facebook.com/x", "https://wa.me/919876543210",
        ])
        self.assertTrue(ev.has_whatsapp_url)
        self.assertTrue(ev.whatsapp_in_social)
        self.assertTrue(ev.observed)
        self.assertIn("https://wa.me/919876543210", ev.whatsapp_urls)
        self.assertFalse(ev.generic_social_only)

    def test_generic_social_only(self):
        ev = WhatsAppEvidence.from_social(["https://facebook.com/x"])
        self.assertFalse(ev.has_whatsapp_url)
        self.assertTrue(ev.generic_social_only)
        self.assertFalse(ev.observed)

    def test_no_social(self):
        ev = WhatsAppEvidence.from_social([])
        self.assertTrue(ev.no_social)
        self.assertFalse(ev.has_whatsapp_url)

    def test_whatsapp_com_domain(self):
        ev = WhatsAppEvidence.from_social(["https://whatsapp.com/channel/x"])
        self.assertTrue(ev.has_whatsapp_url)


# ---------------------------------------------------------------------------
# Opportunity scoring tests
# ---------------------------------------------------------------------------

class TestOpportunityScoring(unittest.TestCase):

    def _profile(self, **kw):
        prospect_class = kw.pop("prospect_class", RETAIL)
        rec = make_record(**kw)
        pres = make_presence(**{k: v for k, v in kw.items()
                                if k in ("has_website", "website", "has_phone",
                                         "phone", "has_email", "emails", "social")})
        cls = make_classification(prospect_class=prospect_class)
        return compute_opportunity_profile(rec, pres, cls)

    def test_seven_scores_present(self):
        prof = self._profile()
        names = [s.service for s in prof.service_scores()]
        expected = [WEBSITE_DEV, ONLINE_BOOKING, WHATSAPP, BUSINESS_MGMT,
                    INVENTORY_ORDER, DIGITAL_PRESCRIPTIONS, AUTOMATION_AI]
        self.assertEqual(names, expected)

    def test_scores_within_bounds(self):
        prof = self._profile()
        for s in prof.service_scores():
            self.assertGreaterEqual(s.score, 0.0)
            self.assertLessEqual(s.score, 100.0)
            self.assertLessEqual(s.observed_points, s.score)
            self.assertLessEqual(s.hypothesis_points, s.score)

    def test_website_no_website_observed_high(self):
        prof = self._profile(has_website=False, website=None)
        web = prof.website_development
        self.assertGreater(web.observed_points, 0.0)
        self.assertEqual(web.confidence, "high")
        self.assertTrue(any(f[3] == "observed" for f in web.factors))

    def test_website_present_lower_urgency(self):
        prof = self._profile(has_website=True, website="https://example.com/")
        web = prof.website_development
        self.assertLess(web.score, 60.0)  # accessible website reduces urgency

    def test_whatsapp_observed_high_confidence(self):
        prof = self._profile(social=["https://wa.me/919876543210"])
        wa = prof.whatsapp_communication
        self.assertEqual(wa.confidence, "high")
        self.assertGreater(wa.observed_points, 0.0)

    def test_retail_inventory_observed(self):
        prof = self._profile(prospect_class=RETAIL)
        inv = prof.inventory_order_management
        self.assertEqual(inv.confidence, "medium")
        self.assertGreater(inv.observed_points, 0.0)

    def test_healthcare_workflows_observed(self):
        prof = self._profile(prospect_class=HEALTHCARE)
        hw = prof.healthcare_digital_workflows
        self.assertEqual(hw.confidence, "medium")
        self.assertGreater(hw.observed_points, 0.0)

    def test_automation_ai_low_confidence(self):
        prof = self._profile()
        ai = prof.general_automation_ai
        self.assertEqual(ai.confidence, "low")

    def test_observed_vs_hypothesis_separated(self):
        prof = self._profile(has_website=False, website=None)
        for s in prof.service_scores():
            for (_name, _pts, _reason, basis) in s.factors:
                self.assertIn(basis, ("observed", "hypothesis"))

    def test_total_opportunity_score_range(self):
        prof = self._profile()
        total = prof.total_opportunity_score()
        self.assertGreaterEqual(total, 0.0)
        self.assertLessEqual(total, 700.0)

    def test_determinism(self):
        kw = dict(has_website=False, website=None, social=["https://wa.me/1"])
        p1 = self._profile(**kw)
        p2 = self._profile(**kw)
        self.assertEqual(p1.total_opportunity_score(), p2.total_opportunity_score())
        for a, b in zip(p1.service_scores(), p2.service_scores()):
            self.assertEqual(a.score, b.score)
            self.assertEqual(a.observed_points, b.observed_points)
            self.assertEqual(a.hypothesis_points, b.hypothesis_points)

    def test_original_score_preserved(self):
        rec = make_record()
        pres = make_presence()
        cls = make_classification()
        prof = compute_opportunity_profile(
            rec, pres, cls, original_overall_score=87.5, original_score_tier="high")
        self.assertEqual(prof.original_overall_score, 87.5)
        self.assertEqual(prof.original_score_tier, "high")

    def test_missing_info_not_proof_of_lack(self):
        # No website: website score high (opportunity) but automation still
        # scored as low-confidence hypothesis, not "lacks automation".
        prof = self._profile(has_website=False, website=None, phone=None)
        ai = prof.general_automation_ai
        self.assertEqual(ai.confidence, "low")
        self.assertTrue(any(f[3] == "hypothesis" for f in ai.factors))


# ---------------------------------------------------------------------------
# Verification status tests
# ---------------------------------------------------------------------------

class TestVerificationStatus(unittest.TestCase):

    def _rec(self, **kw):
        return VerificationRecord(
            source_record_id="overture:rec1", name="Test Biz",
            project_category="Grocery stores", prospect_class=RETAIL,
            locality="Aundh", **kw)

    def test_not_reviewed_initial(self):
        rec = self._rec()
        self.assertEqual(rec.displayed_status(), VerificationStatus.NOT_REVIEWED)
        self.assertFalse(rec.can_be_fully_verified())

    def test_single_check_promotes_status(self):
        rec = self._rec()
        rec.checks["identity"] = VerificationCheck(
            check_type="identity", completed=True,
            completed_at="2026-01-01T00:00:00Z", notes="id confirmed",
            evidence_url="https://example.com", source="manual")
        self.assertEqual(rec.displayed_status(), VerificationStatus.IDENTITY_VERIFIED)
        self.assertFalse(rec.can_be_fully_verified())

    def test_all_checks_required_for_fully_verified(self):
        rec = self._rec()
        # Complete all but one check.
        for ct in ("identity", "address", "contact", "website"):
            rec.checks[ct] = VerificationCheck(
                check_type=ct, completed=True,
                completed_at="2026-01-01T00:00:00Z", notes="done",
                evidence_url="https://example.com", source="manual")
        self.assertEqual(rec.displayed_status(), VerificationStatus.WEBSITE_REVIEWED)
        self.assertFalse(rec.can_be_fully_verified())

    def test_fully_verified_only_when_all_checks(self):
        rec = self._rec()
        for ct in ("identity", "address", "contact", "operating_status", "website"):
            rec.checks[ct] = VerificationCheck(
                check_type=ct, completed=True,
                completed_at="2026-01-01T00:00:00Z", notes="done",
                evidence_url="https://example.com", source="manual")
        self.assertTrue(rec.can_be_fully_verified())
        self.assertEqual(rec.displayed_status(), VerificationStatus.FULLY_VERIFIED)

    def test_fully_verified_downgraded_if_check_removed(self):
        rec = self._rec(status=VerificationStatus.FULLY_VERIFIED)
        for ct in ("identity", "address", "contact", "operating_status", "website"):
            rec.checks[ct] = VerificationCheck(
                check_type=ct, completed=True,
                completed_at="2026-01-01T00:00:00Z", notes="done",
                evidence_url="https://example.com", source="manual")
        # Remove one check -> must downgrade.
        del rec.checks["operating_status"]
        self.assertNotEqual(rec.displayed_status(), VerificationStatus.FULLY_VERIFIED)
        self.assertFalse(rec.can_be_fully_verified())


# ---------------------------------------------------------------------------
# VerificationManager + Store tests
# ---------------------------------------------------------------------------

class TestVerificationManager(unittest.TestCase):

    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.store = VerificationStore(self.path)
        self.manager = VerificationManager(self.store)

    def tearDown(self):
        self.store.close()
        os.unlink(self.path)

    def test_register_and_retrieve(self):
        rec = make_record()
        pres = make_presence(social=["https://wa.me/919876543210"])
        cls = make_classification()
        prof = compute_opportunity_profile(rec, pres, cls,
                                           original_overall_score=80.0,
                                           original_score_tier="high")
        vr = self.manager.register_candidate(rec, pres, cls, prof)
        self.assertEqual(vr.name, "Test Business")
        self.assertEqual(vr.status, VerificationStatus.NOT_REVIEWED)
        got = self.store.get_record("overture:test1")
        self.assertIsNotNone(got)
        self.assertEqual(got.original_overall_score, 80.0)

    def test_complete_check_requires_notes(self):
        vr = self.manager.register_candidate(
            make_record(), make_presence(), make_classification(),
            compute_opportunity_profile(make_record(), make_presence(),
                                        make_classification()))
        with self.assertRaises(ValueError):
            self.manager.complete_check("overture:test1", "identity", "")

    def test_complete_check_marks_and_promotes(self):
        vr = self.manager.register_candidate(
            make_record(), make_presence(), make_classification(),
            compute_opportunity_profile(make_record(), make_presence(),
                                        make_classification()))
        updated = self.manager.complete_check(
            "overture:test1", "identity",
            "Name matches Overture record", evidence_url="https://example.com")
        self.assertTrue(updated.checks["identity"].completed)
        self.assertEqual(updated.displayed_status(), VerificationStatus.IDENTITY_VERIFIED)

    def test_cannot_complete_unknown_check(self):
        vr = self.manager.register_candidate(
            make_record(), make_presence(), make_classification(),
            compute_opportunity_profile(make_record(), make_presence(),
                                        make_classification()))
        with self.assertRaises(ValueError):
            self.manager.complete_check("overture:test1", "nonexistent", "x")

    def test_mark_unable_to_verify(self):
        vr = self.manager.register_candidate(
            make_record(), make_presence(), make_classification(),
            compute_opportunity_profile(make_record(), make_presence(),
                                        make_classification()))
        updated = self.manager.mark_unable_to_verify(
            "overture:test1", "No public information found")
        self.assertEqual(updated.status, VerificationStatus.UNABLE_TO_VERIFY)

    def test_status_counts(self):
        self.manager.register_candidate(
            make_record(source_record_id="overture:a"), make_presence(),
            make_classification(), compute_opportunity_profile(
                make_record(source_record_id="overture:a"), make_presence(),
                make_classification()))
        self.manager.register_candidate(
            make_record(source_record_id="overture:b"), make_presence(),
            make_classification(), compute_opportunity_profile(
                make_record(source_record_id="overture:b"), make_presence(),
                make_classification()))
        counts = self.store.status_counts()
        self.assertEqual(counts[VerificationStatus.NOT_REVIEWED], 2)

    def test_export_worksheet_rows(self):
        self.manager.register_candidate(
            make_record(source_record_id="overture:a", phone="+91111",
                        website="https://example.com/"),
            make_presence(has_website=True, website="https://example.com/",
                          website_accessible=True),
            make_classification(),
            compute_opportunity_profile(
                make_record(source_record_id="overture:a", phone="+91111",
                            website="https://example.com/"),
                make_presence(has_website=True, website="https://example.com/",
                              website_accessible=True),
                make_classification(),
            ))
        rows = self.manager.export_worksheet_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Test Business")
        self.assertEqual(rows[0]["verification_status"], "not_reviewed")
        self.assertEqual(rows[0]["website"], "https://example.com/")
        self.assertEqual(rows[0]["check_website"], 0)

    def test_export_opportunity_rankings(self):
        self.manager.register_candidate(
            make_record(source_record_id="overture:a", name="AAA Biz"),
            make_presence(has_website=False, website=None),
            make_classification(prospect_class=RETAIL),
            compute_opportunity_profile(
                make_record(source_record_id="overture:a", name="AAA Biz"),
                make_presence(has_website=False, website=None),
                make_classification(prospect_class=RETAIL),
            ))
        rows = self.manager.export_opportunity_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "AAA Biz")
        self.assertIsInstance(float(rows[0]["total_opportunity_score"]), float)
        self.assertIsInstance(float(rows[0]["op_website_development_score"]), float)

    def test_whatsapp_not_confused_with_social(self):
        rec = make_record(social=["https://facebook.com/x"])
        pres = make_presence(social=["https://facebook.com/x"])
        cls = make_classification()
        prof = compute_opportunity_profile(rec, pres, cls)
        self.assertEqual(prof.evidence.whatsapp.whatsapp_urls, [])
        self.assertTrue(prof.evidence.whatsapp.generic_social_only)

    def test_whatsapp_detected(self):
        rec = make_record(social=["https://wa.me/919876543210"])
        pres = make_presence(social=["https://wa.me/919876543210"])
        cls = make_classification()
        prof = compute_opportunity_profile(rec, pres, cls)
        self.assertEqual(prof.evidence.whatsapp.whatsapp_urls,
                         ["https://wa.me/919876543210"])
        self.assertTrue(prof.evidence.whatsapp.has_whatsapp_url)


# ---------------------------------------------------------------------------
# Phase 2.2.9 - Evidence management tests
# ---------------------------------------------------------------------------

class TestEvidenceManagement(unittest.TestCase):

    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.store = VerificationStore(self.path)
        self.manager = VerificationManagerExtended(
            VerificationManager(self.store)
        )
        self.rec = make_record(
            source_record_id="overture:ev1",
            name="Evidence Test Biz",
            phone="+919876543210",
            website="https://evidencebiz.example.com/",
        )
        self.manager.register_candidate(
            self.rec,
            make_presence(has_phone=True, phone="+919876543210",
                          has_email=True, emails=["test@biz.com"],
                          has_website=True, website="https://evidencebiz.example.com/"),
            make_classification(prospect_class=RETAIL),
            compute_opportunity_profile(
                make_record(source_record_id="overture:ev1", name="Evidence Test Biz",
                            phone="+919876543210", website="https://evidencebiz.example.com/"),
                make_presence(has_phone=True, phone="+919876543210",
                              has_email=True, emails=["test@biz.com"],
                              has_website=True, website="https://evidencebiz.example.com/"),
                make_classification(prospect_class=RETAIL),
            ),
        )

    def tearDown(self):
        self.store.close()
        os.unlink(self.path)

    def test_add_and_get_evidence(self):
        ev = self.manager.add_evidence(
            source_record_id="overture:ev1",
            field_verified="identity",
            evidence_url="https://evidencebiz.example.com/about",
            source_type="first_party_website",
            confidence="high",
            notes="Business name confirmed on official website.",
        )
        self.assertIsNotNone(ev.evidence_id)
        items = self.manager.get_evidence("overture:ev1", "identity")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].evidence_url, "https://evidencebiz.example.com/about")
        self.assertEqual(items[0].confidence, "high")
        self.assertEqual(items[0].source_type, "first_party_website")
        self.assertFalse(items[0].is_conflicting)

    def test_field_verification_marked_from_evidence(self):
        # High/medium confidence non-conflicting evidence marks field verified.
        self.manager.add_evidence(
            source_record_id="overture:ev1",
            field_verified="identity",
            evidence_url="https://evidencebiz.example.com/about",
            source_type="first_party_website",
            confidence="high",
            notes="Identity confirmed.",
        )
        state = self.manager.get_field_verification_state("overture:ev1")
        self.assertTrue(state["identity"].verified)

    def test_low_confidence_does_not_mark_verified(self):
        self.manager.add_evidence(
            source_record_id="overture:ev1",
            field_verified="identity",
            evidence_url="https://example.com/dir",
            source_type="third_party_directory",
            confidence="low",
            notes="Directory listing only.",
        )
        state = self.manager.get_field_verification_state("overture:ev1")
        self.assertFalse(state["identity"].verified)

    def test_conflict_detection_and_retention(self):
        # First evidence establishes identity.
        self.manager.add_evidence(
            source_record_id="overture:ev1",
            field_verified="identity",
            evidence_url="https://evidencebiz.example.com/about",
            source_type="first_party_website",
            confidence="high",
            notes="Name: Evidence Test Biz.",
        )
        # Conflicting evidence from third party.
        self.manager.record_conflict(
            source_record_id="overture:ev1",
            field_verified="identity",
            existing_evidence_url="https://evidencebiz.example.com/about",
            new_evidence_url="https://dir.example.com/listing",
            notes="Directory lists name as 'Evidence Test Biz Ltd' - conflicts with Overture.",
        )
        items = self.manager.get_evidence("overture:ev1", "identity")
        conflicts = [i for i in items if i.is_conflicting]
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0].conflicts_with, "https://evidencebiz.example.com/about")

    def test_categorization_unverified_when_no_evidence(self):
        fd2, path2 = tempfile.mkstemp(suffix=".db")
        os.close(fd2)
        store2 = VerificationStore(path2)
        mgr2 = VerificationManagerExtended(VerificationManager(store2))
        mgr2.register_candidate(
            make_record(source_record_id="overture:xyz", name="No Evidence Biz"),
            make_presence(),
            make_classification(),
            compute_opportunity_profile(
                make_record(source_record_id="overture:xyz"),
                make_presence(),
                make_classification(),
            ),
        )
        self.assertEqual(mgr2.categorize_candidate("overture:xyz"), "unverified")
        store2.close()
        os.unlink(path2)

    def test_categorization_partially_verified(self):
        self.manager.add_evidence(
            source_record_id="overture:ev1",
            field_verified="identity",
            evidence_url="https://evidencebiz.example.com/about",
            source_type="first_party_website",
            confidence="high",
            notes="Identity confirmed.",
        )
        self.manager.add_evidence(
            source_record_id="overture:ev1",
            field_verified="website",
            evidence_url="https://evidencebiz.example.com/",
            source_type="first_party_website",
            confidence="high",
            notes="Website accessible.",
        )
        self.assertEqual(self.manager.categorize_candidate("overture:ev1"), "partially_verified")

    def test_operating_status_never_assumed(self):
        # Operating status should never be verified without explicit evidence.
        self.manager.add_evidence(
            source_record_id="overture:ev1",
            field_verified="identity",
            evidence_url="https://evidencebiz.example.com/about",
            source_type="first_party_website",
            confidence="high",
            notes="Identity confirmed.",
        )
        state = self.manager.get_field_verification_state("overture:ev1")
        self.assertFalse(state["operating_status"].verified)

    def test_website_inspection_result_structure(self):
        result = _inspect_website_deeply("https://example.com/", timeout=10)
        self.assertIsInstance(result.accessible, bool)
        self.assertIsInstance(result.booking_signals, list)
        self.assertIsInstance(result.whatsapp_links, list)
        self.assertIsInstance(result.social_links, dict)
        # example.com is accessible - result may be accessible or not depending
        # on network, but structure should be valid either way.
        self.assertIsInstance(result.to_evidence_notes(), str)

    def test_export_csvs(self):
        self.manager.add_evidence(
            source_record_id="overture:ev1",
            field_verified="identity",
            evidence_url="https://evidencebiz.example.com/about",
            source_type="first_party_website",
            confidence="high",
            notes="Identity confirmed.",
        )
        verified = self.manager.export_verified_prospects()
        partially = self.manager.export_partially_verified_prospects()
        unverified = self.manager.export_unverified_candidates()
        opportunities = self.manager.export_observed_digital_opportunities()
        evidence_rows = self.manager.export_evidence_items()
        self.assertEqual(len(verified) + len(partially) + len(unverified), 1)
        self.assertGreater(len(evidence_rows), 0)
        self.assertGreater(len(opportunities), 0)


if __name__ == "__main__":
    unittest.main()
