"""
Separate, explainable opportunity scoring (Phase 2.2.8).

Computes seven independent, rule-based opportunity scores for freelance
digitalization / software-development services:

  1. Website development
  2. Online booking and appointment systems
  3. WhatsApp and customer communication automation
  4. Business management and CRM software
  5. Inventory and order management
  6. Healthcare-specific digital workflows
  7. General automation and AI integration

Design principles:
  * No AI / LLM calls. Pure rule-based scoring with explicit factor points.
  * WhatsApp URLs are separated from generic social profiles.
  * Observed facts (from source data / website checks) are separated from
    category-based hypotheses. Missing information is never treated as proof
    that a business lacks a service.
  * The original overall Phase 2.2.7 score is preserved for comparison and
    is never silently changed.
  * All scores are deterministic for identical inputs.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Tuple

from .models import BusinessRecord
from .prospect_rules import (
    HEALTHCARE, EDUCATION, PROFESSIONAL, RETAIL, FOOD, AUTOMOTIVE,
    FINANCIAL, COMMERCIAL, OTHER, PUBLIC, RELIGIOUS, TOURIST,
    DigitalPresenceResult, ClassificationResult,
    WEBSITE_DEV, ONLINE_BOOKING, WHATSAPP, DIGITAL_FORMS,
    BUSINESS_MGMT, CRM, INVENTORY_ORDER, DIGITAL_PRESCRIPTIONS,
    AUTOMATION_AI,
)
from .prospect_analyzer import WebsiteChecker

# WhatsApp-specific domains (distinct from generic social profiles).
WHATSAPP_DOMAINS = ("wa.me", "whatsapp.com", "whatsapp.com/channel")

# ---------------------------------------------------------------------------
# Evidence extraction
# ---------------------------------------------------------------------------

@dataclass
class WhatsAppEvidence:
    """Evidence about WhatsApp presence, separated from generic social links."""

    has_whatsapp_url: bool = False
    whatsapp_urls: List[str] = field(default_factory=list)
    whatsapp_in_social: bool = False          # wa.me / whatsapp.com in social list
    generic_social_only: bool = False         # social links exist but none are WhatsApp
    no_social: bool = False                   # no social links at all
    observed: bool = False                    # True only if a WhatsApp URL was actually seen

    @classmethod
    def from_social(cls, social: List[str]) -> "WhatsAppEvidence":
        wa_urls = [s for s in social if any(d in s.lower() for d in WHATSAPP_DOMAINS)]
        has_wa = bool(wa_urls)
        return cls(
            has_whatsapp_url=has_wa,
            whatsapp_urls=list(wa_urls),
            whatsapp_in_social=has_wa,
            generic_social_only=(len(social) > 0 and not has_wa),
            no_social=(len(social) == 0),
            observed=has_wa,
        )


@dataclass
class ServiceEvidence:
    """All observed evidence relevant to one service area."""

    service: str
    has_website: bool
    website_accessible: Optional[bool]   # True / False / None (unknown)
    website_url: Optional[str]
    has_phone: bool
    phone: Optional[str]
    has_email: bool
    email: Optional[str]
    whatsapp: WhatsAppEvidence
    social_links: List[str]
    prospect_class: str
    classification_confidence: str
    classification_method: str
    classification_evidence: str
    observations: List[str] = field(default_factory=list)   # verified observations only
    hypotheses: List[str] = field(default_factory=list)     # category-based guesses


# ---------------------------------------------------------------------------
# Per-service score
# ---------------------------------------------------------------------------

@dataclass
class ServiceScore:
    """One explainable opportunity score for one service area."""

    service: str
    score: float = 0.0              # 0-100
    max_score: float = 100.0
    observed_points: float = 0.0    # points from verified observations
    hypothesis_points: float = 0.0  # points from category-based hypotheses
    factors: List[Tuple[str, float, str, str]] = field(default_factory=list)
    # each factor: (name, points, reason, basis) where basis is "observed" or "hypothesis"
    confidence: str = "low"         # high / medium / low
    notes: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "service": self.service,
            "score": round(self.score, 1),
            "max_score": self.max_score,
            "observed_points": round(self.observed_points, 1),
            "hypothesis_points": round(self.hypothesis_points, 1),
            "confidence": self.confidence,
            "notes": self.notes,
            "factors": [
                {"name": n, "points": p, "reason": r, "basis": b}
                for (n, p, r, b) in self.factors
            ],
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ServiceScore":
        return cls(
            service=d["service"],
            score=float(d.get("score", 0.0)),
            max_score=float(d.get("max_score", 100.0)),
            observed_points=float(d.get("observed_points", 0.0)),
            hypothesis_points=float(d.get("hypothesis_points", 0.0)),
            factors=[(f["name"], float(f["points"]), f["reason"], f["basis"])
                     for f in d.get("factors", [])],
            confidence=d.get("confidence", "low"),
            notes=d.get("notes", ""),
        )


# ---------------------------------------------------------------------------
# Overall opportunity profile (7 services + original score)
# ---------------------------------------------------------------------------

@dataclass
class OpportunityProfile:
    """Complete opportunity picture for one business."""

    source_record_id: Optional[str]
    name: str
    project_category: str
    prospect_class: str
    locality: str

    # Original Phase 2.2.7 overall score (preserved, never modified).
    original_overall_score: Optional[float] = None
    original_score_tier: Optional[str] = None

    # Seven service-specific scores.
    website_development: ServiceScore = field(default_factory=lambda: ServiceScore(WEBSITE_DEV, 0.0))
    online_booking: ServiceScore = field(default_factory=lambda: ServiceScore(ONLINE_BOOKING, 0.0))
    whatsapp_communication: ServiceScore = field(default_factory=lambda: ServiceScore(WHATSAPP, 0.0))
    business_management_crm: ServiceScore = field(default_factory=lambda: ServiceScore(BUSINESS_MGMT, 0.0))
    inventory_order_management: ServiceScore = field(default_factory=lambda: ServiceScore(INVENTORY_ORDER, 0.0))
    healthcare_digital_workflows: ServiceScore = field(default_factory=lambda: ServiceScore(DIGITAL_PRESCRIPTIONS, 0.0))
    general_automation_ai: ServiceScore = field(default_factory=lambda: ServiceScore(AUTOMATION_AI, 0.0))

    # Evidence
    evidence: Optional[ServiceEvidence] = None

    def service_scores(self) -> List[ServiceScore]:
        return [
            self.website_development,
            self.online_booking,
            self.whatsapp_communication,
            self.business_management_crm,
            self.inventory_order_management,
            self.healthcare_digital_workflows,
            self.general_automation_ai,
        ]

    def total_opportunity_score(self) -> float:
        """Sum of the seven service scores (0-700). For ranking only."""
        return round(sum(s.score for s in self.service_scores()), 1)

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "source_record_id": self.source_record_id,
            "name": self.name,
            "project_category": self.project_category,
            "prospect_class": self.prospect_class,
            "locality": self.locality,
            "original_overall_score": self.original_overall_score,
            "original_score_tier": self.original_score_tier,
            "total_opportunity_score": self.total_opportunity_score(),
        }
        for s in self.service_scores():
            key = s.service.lower().replace(" ", "_").replace("&", "")
            d[f"op_{key}_score"] = s.score
            d[f"op_{key}_observed"] = s.observed_points
            d[f"op_{key}_hypothesis"] = s.hypothesis_points
            d[f"op_{key}_confidence"] = s.confidence
        if self.evidence:
            e = self.evidence
            d["ev_has_website"] = int(e.has_website)
            d["ev_website_accessible"] = (
                "" if e.website_accessible is None else int(e.website_accessible)
            )
            d["ev_website_url"] = e.website_url or ""
            d["ev_has_phone"] = int(e.has_phone)
            d["ev_phone"] = e.phone or ""
            d["ev_has_email"] = int(e.has_email)
            d["ev_email"] = e.email or ""
            d["ev_whatsapp_urls"] = ";".join(e.whatsapp.whatsapp_urls)
            d["ev_whatsapp_observed"] = int(e.whatsapp.observed)
            d["ev_generic_social_only"] = int(e.whatsapp.generic_social_only)
            d["ev_no_social"] = int(e.whatsapp.no_social)
            d["ev_social_links"] = ";".join(e.social_links)
            d["ev_classification_method"] = e.classification_method
            d["ev_classification_evidence"] = e.classification_evidence
            d["ev_observations"] = "; ".join(e.observations)
            d["ev_hypotheses"] = "; ".join(e.hypotheses)
        return d

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "OpportunityProfile":
        # to_dict() stores each service under flat keys:
        #   op_<slug>_score, op_<slug>_observed, op_<slug>_hypothesis,
        #   op_<slug>_confidence   (slug = service.lower().replace(" ","_"))
        def _slug(service: str) -> str:
            return service.lower().replace(" ", "_").replace("&", "")

        service_fields = [
            (WEBSITE_DEV, "website_development"),
            (ONLINE_BOOKING, "online_booking"),
            (WHATSAPP, "whatsapp_communication"),
            (BUSINESS_MGMT, "business_management_crm"),
            (INVENTORY_ORDER, "inventory_order_management"),
            (DIGITAL_PRESCRIPTIONS, "healthcare_digital_workflows"),
            (AUTOMATION_AI, "general_automation_ai"),
        ]
        scores = {}
        for service, field_name in service_fields:
            key = _slug(service)
            scores[field_name] = ServiceScore(
                service=service,
                score=float(d.get(f"op_{key}_score", 0.0) or 0.0),
                observed_points=float(d.get(f"op_{key}_observed", 0.0) or 0.0),
                hypothesis_points=float(d.get(f"op_{key}_hypothesis", 0.0) or 0.0),
                confidence=d.get(f"op_{key}_confidence", "low") or "low",
            )
        return cls(
            source_record_id=d.get("source_record_id"),
            name=d.get("name", ""),
            project_category=d.get("project_category", ""),
            prospect_class=d.get("prospect_class", ""),
            locality=d.get("locality", ""),
            original_overall_score=d.get("original_overall_score"),
            original_score_tier=d.get("original_score_tier"),
            **scores,
        )


# ---------------------------------------------------------------------------
# Scoring engine
# ---------------------------------------------------------------------------

_SERVICE_WEIGHTS: Dict[str, Dict[str, float]] = {
    # Observed evidence carries more weight than category hypotheses.
    WEBSITE_DEV: {"observed": 1.0, "hypothesis": 0.4},
    ONLINE_BOOKING: {"observed": 1.0, "hypothesis": 0.5},
    WHATSAPP: {"observed": 1.0, "hypothesis": 0.5},
    BUSINESS_MGMT: {"observed": 1.0, "hypothesis": 0.5},
    INVENTORY_ORDER: {"observed": 1.0, "hypothesis": 0.5},
    DIGITAL_PRESCRIPTIONS: {"observed": 1.0, "hypothesis": 0.6},
    AUTOMATION_AI: {"observed": 1.0, "hypothesis": 0.3},
}

# Per-service category hypothesis points (transparent, configurable).
# These are hypotheses only - never verified claims about a business.
CATEGORY_HYPOTHESIS_POINTS: Dict[str, Dict[str, float]] = {
    WEBSITE_DEV: {
        RETAIL: 20.0, COMMERCIAL: 20.0, FOOD: 18.0, PROFESSIONAL: 15.0,
        HEALTHCARE: 15.0, AUTOMOTIVE: 15.0, EDUCATION: 12.0, FINANCIAL: 12.0,
        TOURIST: 10.0, OTHER: 8.0, RELIGIOUS: 5.0, PUBLIC: 3.0,
    },
    ONLINE_BOOKING: {
        HEALTHCARE: 25.0, FOOD: 25.0, EDUCATION: 22.0, PROFESSIONAL: 20.0,
        BUSINESS_MGMT if False else COMMERCIAL: 15.0,
        RETAIL: 10.0, AUTOMOTIVE: 10.0, FINANCIAL: 8.0, TOURIST: 8.0,
        OTHER: 5.0, RELIGIOUS: 3.0, PUBLIC: 2.0,
    },
    WHATSAPP: {
        RETAIL: 20.0, FOOD: 20.0, COMMERCIAL: 18.0, HEALTHCARE: 15.0,
        EDUCATION: 15.0, AUTOMOTIVE: 12.0, PROFESSIONAL: 10.0, FINANCIAL: 8.0,
        TOURIST: 8.0, OTHER: 5.0, RELIGIOUS: 3.0, PUBLIC: 2.0,
    },
    BUSINESS_MGMT: {
        PROFESSIONAL: 22.0, HEALTHCARE: 20.0, EDUCATION: 20.0, RETAIL: 18.0,
        COMMERCIAL: 18.0, FINANCIAL: 16.0, AUTOMOTIVE: 15.0, FOOD: 14.0,
        TOURIST: 10.0, OTHER: 8.0, RELIGIOUS: 5.0, PUBLIC: 3.0,
    },
    INVENTORY_ORDER: {
        RETAIL: 30.0, COMMERCIAL: 22.0, FOOD: 20.0, AUTOMOTIVE: 18.0,
        HEALTHCARE: 12.0, EDUCATION: 10.0, PROFESSIONAL: 8.0, FINANCIAL: 6.0,
        TOURIST: 6.0, OTHER: 5.0, RELIGIOUS: 3.0, PUBLIC: 2.0,
    },
    DIGITAL_PRESCRIPTIONS: {
        HEALTHCARE: 35.0, OTHER: 2.0, RETAIL: 2.0, FOOD: 2.0,
        PROFESSIONAL: 2.0, EDUCATION: 2.0, AUTOMOTIVE: 2.0, FINANCIAL: 2.0,
        COMMERCIAL: 2.0, TOURIST: 2.0, RELIGIOUS: 1.0, PUBLIC: 1.0,
    },
    AUTOMATION_AI: {
        PROFESSIONAL: 15.0, FINANCIAL: 14.0, HEALTHCARE: 12.0, RETAIL: 10.0,
        COMMERCIAL: 10.0, EDUCATION: 10.0, FOOD: 8.0, AUTOMOTIVE: 8.0,
        TOURIST: 6.0, OTHER: 6.0, RELIGIOUS: 4.0, PUBLIC: 3.0,
    },
}


def _cap(value: float, maximum: float) -> float:
    return max(0.0, min(value, maximum))


def _whatsapp_urls(social: List[str]) -> List[str]:
    return [s for s in social if any(d in s.lower() for d in WHATSAPP_DOMAINS)]


def _build_evidence(
    record: BusinessRecord,
    presence: DigitalPresenceResult,
    classification: ClassificationResult,
    whatsapp: WhatsAppEvidence,
) -> ServiceEvidence:
    obs: List[str] = []
    hyp: List[str] = []

    if presence.has_website_field:
        obs.append(f"Website listed: {presence.website}")
        if presence.website_check.accessible is True:
            obs.append("Website is accessible (checked)")
        elif presence.website_check.accessible is False:
            obs.append("Website check failed / inaccessible")
        else:
            obs.append("Website accessibility not checked / unknown")
    else:
        obs.append("No website listed in source record")

    if presence.has_phone:
        obs.append(f"Phone listed: {presence.phone}")
    else:
        obs.append("No phone listed")

    if presence.has_email:
        obs.append(f"Email listed: {presence.emails[0] if presence.emails else 'yes'}")

    if whatsapp.has_whatsapp_url:
        obs.append(f"WhatsApp URL(s) in social profiles: {', '.join(whatsapp.whatsapp_urls)}")
    elif whatsapp.generic_social_only:
        obs.append("Generic social profile(s) present, no WhatsApp URL detected")
    elif whatsapp.no_social:
        obs.append("No social profiles listed")

    # Category-based hypotheses (explicitly labelled).
    cls = classification.prospect_class
    hyp.append(
        f"Prospect class '{cls}' ({classification.confidence} confidence via "
        f"{classification.rule}) - service fit is a category-based hypothesis"
    )
    hyp.append(
        f"Original project category '{record.category}' - service fit inferred "
        "from category, not verified"
    )

    return ServiceEvidence(
        service="all",
        has_website=presence.has_website_field,
        website_accessible=presence.website_check.accessible,
        website_url=presence.website,
        has_phone=presence.has_phone,
        phone=presence.phone,
        has_email=presence.has_email,
        email=presence.emails[0] if presence.emails else None,
        whatsapp=whatsapp,
        social_links=list(presence.social),
        prospect_class=cls,
        classification_confidence=classification.confidence,
        classification_method=classification.rule,
        classification_evidence=classification.reason,
        observations=obs,
        hypotheses=hyp,
    )


# ---------------------------------------------------------------------------
# Per-service scorers
# ---------------------------------------------------------------------------

def _score_website_development(
    ev: ServiceEvidence,
) -> ServiceScore:
    s = ServiceScore(service=WEBSITE_DEV)
    points = 0.0

    if not ev.has_website:
        # Observed: no website listed - concrete development opportunity.
        points += 50.0
        s.factors.append(
            ("no_website_listed", 50.0,
             "No website listed in the Overture source record", "observed")
        )
        ev.observations.append("Confirmed: no website field in source record")
    else:
        if ev.website_accessible is False:
            points += 25.0
            s.factors.append(
                ("website_inaccessible", 25.0,
                 "Website listed but accessibility check failed", "observed")
            )
        elif ev.website_accessible is None:
            points += 15.0
            s.factors.append(
                ("website_unchecked", 15.0,
                 "Website listed but accessibility not verified", "observed")
            )
        else:
            points += 5.0
            s.factors.append(
                ("website_accessible", 5.0,
                 "Website listed and accessible - lower development urgency",
                 "observed")
            )

    # Category hypothesis (lower weight).
    cls = ev.prospect_class
    hyp_pts = CATEGORY_HYPOTHESIS_POINTS[WEBSITE_DEV].get(cls, 8.0)
    points += hyp_pts * _SERVICE_WEIGHTS[WEBSITE_DEV]["hypothesis"]
    s.factors.append(
        ("category_fit", round(hyp_pts * _SERVICE_WEIGHTS[WEBSITE_DEV]["hypothesis"], 1),
         f"'{cls}' businesses commonly benefit from a website", "hypothesis")
    )
    ev.hypotheses.append(f"Website development hypothesized for class '{cls}'")

    s.observed_points = round(_cap(points - s.factors[-1][1], s.max_score), 1)
    s.hypothesis_points = round(s.factors[-1][1], 1)
    s.score = round(_cap(points, s.max_score), 1)
    s.confidence = "high" if not ev.has_website else "medium"
    s.notes = (
        "Missing website is an opportunity indicator, not proof the business "
        "wants one. Hypothesis component is category-based, not verified."
    )
    return s


def _score_online_booking(ev: ServiceEvidence) -> ServiceScore:
    s = ServiceScore(service=ONLINE_BOOKING)
    points = 0.0

    # Observed signals.
    if ev.has_website and ev.website_accessible is True:
        # We cannot inspect page content without enrichment; treat accessible
        # site as unverified for booking - hypothesis only, noted.
        points += 5.0
        s.factors.append(
            ("website_accessible_unverified_booking", 5.0,
             "Website accessible but online-booking capability not inspected",
             "observed")
        )
    elif not ev.has_website:
        points += 10.0
        s.factors.append(
            ("no_website", 10.0,
             "No website listed - no online booking channel evident", "observed")
        )

    # Category hypothesis.
    cls = ev.prospect_class
    hyp_pts = CATEGORY_HYPOTHESIS_POINTS[ONLINE_BOOKING].get(cls, 5.0)
    points += hyp_pts * _SERVICE_WEIGHTS[ONLINE_BOOKING]["hypothesis"]
    s.factors.append(
        ("category_fit", round(hyp_pts * _SERVICE_WEIGHTS[ONLINE_BOOKING]["hypothesis"], 1),
         f"'{cls}' businesses often take appointments by phone/walk-in",
         "hypothesis")
    )
    ev.hypotheses.append(
        f"Online booking hypothesized for class '{cls}' - not verified "
        "(booking capability not inspected on site)"
    )

    s.observed_points = round(points - s.factors[-1][1], 1)
    s.hypothesis_points = round(s.factors[-1][1], 1)
    s.score = round(_cap(points, s.max_score), 1)
    s.confidence = "low"
    s.notes = (
        "Booking capability was not inspected on the business website. This is "
        "a category-based hypothesis, not evidence that the business lacks or "
        "wants online booking."
    )
    return s


def _score_whatsapp_communication(ev: ServiceEvidence) -> ServiceScore:
    s = ServiceScore(service=WHATSAPP)
    points = 0.0

    wa = ev.whatsapp
    if wa.has_whatsapp_url:
        # Observed: WhatsApp already in use - communication channel present.
        points += 30.0
        s.factors.append(
            ("whatsapp_url_observed", 30.0,
             f"WhatsApp URL detected: {', '.join(wa.whatsapp_urls)}", "observed")
        )
    elif ev.has_phone and not wa.has_whatsapp_url:
        points += 25.0
        s.factors.append(
            ("phone_no_whatsapp", 25.0,
             "Phone listed but no WhatsApp URL detected - automation opportunity",
             "observed")
        )
    elif wa.generic_social_only:
        points += 10.0
        s.factors.append(
            ("generic_social_no_whatsapp", 10.0,
             "Generic social profile(s) present but no WhatsApp URL", "observed")
        )
    else:
        points += 5.0
        s.factors.append(
            ("no_contact_signal", 5.0,
             "No phone or WhatsApp signal detected", "observed")
        )

    # Category hypothesis.
    cls = ev.prospect_class
    hyp_pts = CATEGORY_HYPOTHESIS_POINTS[WHATSAPP].get(cls, 5.0)
    points += hyp_pts * _SERVICE_WEIGHTS[WHATSAPP]["hypothesis"]
    s.factors.append(
        ("category_fit", round(hyp_pts * _SERVICE_WEIGHTS[WHATSAPP]["hypothesis"], 1),
         f"'{cls}' businesses commonly use WhatsApp for customer communication",
         "hypothesis")
    )
    ev.hypotheses.append(
        f"WhatsApp communication hypothesized for class '{cls}' - not verified"
    )

    s.observed_points = round(points - s.factors[-1][1], 1)
    s.hypothesis_points = round(s.factors[-1][1], 1)
    s.score = round(_cap(points, s.max_score), 1)
    s.confidence = "high" if wa.has_whatsapp_url else "medium"
    s.notes = (
        "WhatsApp URLs are separated from generic social profiles. A missing "
        "WhatsApp link is not proof the business does not use WhatsApp offline."
    )
    return s


def _score_business_management_crm(ev: ServiceEvidence) -> ServiceScore:
    s = ServiceScore(service=BUSINESS_MGMT)
    points = 0.0

    if not ev.has_website and not ev.has_email:
        points += 15.0
        s.factors.append(
            ("no_digital_channel", 15.0,
             "No website or email listed - business management likely manual",
             "observed")
        )
    elif ev.has_email:
        points += 5.0
        s.factors.append(
            ("email_present", 5.0,
             "Email listed - some digital communication exists", "observed")
        )

    cls = ev.prospect_class
    hyp_pts = CATEGORY_HYPOTHESIS_POINTS[BUSINESS_MGMT].get(cls, 8.0)
    points += hyp_pts * _SERVICE_WEIGHTS[BUSINESS_MGMT]["hypothesis"]
    s.factors.append(
        ("category_fit", round(hyp_pts * _SERVICE_WEIGHTS[BUSINESS_MGMT]["hypothesis"], 1),
         f"'{cls}' businesses may benefit from business management / CRM software",
         "hypothesis")
    )
    ev.hypotheses.append(
        f"Business management / CRM hypothesized for class '{cls}' - not verified"
    )

    s.observed_points = round(points - s.factors[-1][1], 1)
    s.hypothesis_points = round(s.factors[-1][1], 1)
    s.score = round(_cap(points, s.max_score), 1)
    s.confidence = "low"
    s.notes = (
        "No evidence about internal software. Hypothesis is category-based only."
    )
    return s


def _score_inventory_order_management(ev: ServiceEvidence) -> ServiceScore:
    s = ServiceScore(service=INVENTORY_ORDER)
    points = 0.0

    cls = ev.prospect_class
    if cls == RETAIL:
        points += 20.0
        s.factors.append(
            ("retail_class", 20.0,
             "Retail class - stocked goods imply inventory tracking needs",
             "observed")
        )
        ev.observations.append("Retail class observed - inventory likely relevant")

    hyp_pts = CATEGORY_HYPOTHESIS_POINTS[INVENTORY_ORDER].get(cls, 5.0)
    points += hyp_pts * _SERVICE_WEIGHTS[INVENTORY_ORDER]["hypothesis"]
    s.factors.append(
        ("category_fit", round(hyp_pts * _SERVICE_WEIGHTS[INVENTORY_ORDER]["hypothesis"], 1),
         f"'{cls}' businesses may use inventory / order management software",
         "hypothesis")
    )
    ev.hypotheses.append(
        f"Inventory / order management hypothesized for class '{cls}' - not verified"
    )

    s.observed_points = round(points - s.factors[-1][1], 1)
    s.hypothesis_points = round(s.factors[-1][1], 1)
    s.score = round(_cap(points, s.max_score), 1)
    s.confidence = "medium" if cls == RETAIL else "low"
    s.notes = (
        "No evidence about stock or ordering processes. Hypothesis is "
        "category-based only."
    )
    return s


def _score_healthcare_digital_workflows(ev: ServiceEvidence) -> ServiceScore:
    s = ServiceScore(service=DIGITAL_PRESCRIPTIONS)
    points = 0.0

    if ev.prospect_class == HEALTHCARE:
        points += 30.0
        s.factors.append(
            ("healthcare_class", 30.0,
             "Healthcare provider - digital prescriptions/clinic workflows may apply",
             "observed")
        )
        ev.observations.append("Healthcare class observed - clinic workflows potentially relevant")

    hyp_pts = CATEGORY_HYPOTHESIS_POINTS[DIGITAL_PRESCRIPTIONS].get(ev.prospect_class, 2.0)
    points += hyp_pts * _SERVICE_WEIGHTS[DIGITAL_PRESCRIPTIONS]["hypothesis"]
    s.factors.append(
        ("category_fit", round(hyp_pts * _SERVICE_WEIGHTS[DIGITAL_PRESCRIPTIONS]["hypothesis"], 1),
         "Healthcare-specific digital workflows hypothesized", "hypothesis")
    )
    ev.hypotheses.append(
        "Digital prescriptions / clinic workflows hypothesized - not verified "
        "(no clinic software observed)"
    )

    s.observed_points = round(points - s.factors[-1][1], 1)
    s.hypothesis_points = round(s.factors[-1][1], 1)
    s.score = round(_cap(points, s.max_score), 1)
    s.confidence = "medium" if ev.prospect_class == HEALTHCARE else "low"
    s.notes = (
        "Healthcare-specific workflows apply only to healthcare providers. "
        "Not verified that any particular clinic uses or needs digital tools."
    )
    return s


def _score_general_automation_ai(ev: ServiceEvidence) -> ServiceScore:
    s = ServiceScore(service=AUTOMATION_AI)
    points = 0.0

    if ev.has_phone or ev.has_email or ev.has_website:
        points += 5.0
        s.factors.append(
            ("has_some_contact", 5.0,
             "At least one contact method listed - basic automation possible",
             "observed")
        )

    cls = ev.prospect_class
    hyp_pts = CATEGORY_HYPOTHESIS_POINTS[AUTOMATION_AI].get(cls, 6.0)
    points += hyp_pts * _SERVICE_WEIGHTS[AUTOMATION_AI]["hypothesis"]
    s.factors.append(
        ("category_fit", round(hyp_pts * _SERVICE_WEIGHTS[AUTOMATION_AI]["hypothesis"], 1),
         f"'{cls}' businesses could benefit from general automation/AI integration",
         "hypothesis")
    )
    ev.hypotheses.append(
        f"General automation / AI hypothesized for class '{cls}' - highly speculative"
    )

    s.observed_points = round(points - s.factors[-1][1], 1)
    s.hypothesis_points = round(s.factors[-1][1], 1)
    s.score = round(_cap(points, s.max_score), 1)
    s.confidence = "low"
    s.notes = (
        "General automation / AI integration is speculative for all classes. "
        "No evidence of current automation or specific AI use cases."
    )
    return s


_SCORERS: Dict[str, callable] = {
    WEBSITE_DEV: _score_website_development,
    ONLINE_BOOKING: _score_online_booking,
    WHATSAPP: _score_whatsapp_communication,
    BUSINESS_MGMT: _score_business_management_crm,
    INVENTORY_ORDER: _score_inventory_order_management,
    DIGITAL_PRESCRIPTIONS: _score_healthcare_digital_workflows,
    AUTOMATION_AI: _score_general_automation_ai,
}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def compute_opportunity_profile(
    record: BusinessRecord,
    presence: DigitalPresenceResult,
    classification: ClassificationResult,
    original_overall_score: Optional[float] = None,
    original_score_tier: Optional[str] = None,
) -> OpportunityProfile:
    """
    Compute the seven service opportunity scores plus the preserved original
    overall Phase 2.2.7 score.

    Observed facts and category hypotheses are tracked separately. Missing
    information never counts as proof that a business lacks a service.
    """
    whatsapp = WhatsAppEvidence.from_social(list(presence.social))
    ev = _build_evidence(record, presence, classification, whatsapp)

    scores: Dict[str, ServiceScore] = {}
    for service, scorer in _SCORERS.items():
        # Each scorer mutates `ev` (adds observations/hypotheses) and returns a score.
        score = scorer(ev)
        scores[service] = score

    profile = OpportunityProfile(
        source_record_id=record.source_record_id,
        name=record.name,
        project_category=record.category,
        prospect_class=classification.prospect_class,
        locality=record.locality,
        original_overall_score=original_overall_score,
        original_score_tier=original_score_tier,
        evidence=ev,
    )
    # Assign computed scores into the profile fields.
    profile.website_development = scores[WEBSITE_DEV]
    profile.online_booking = scores[ONLINE_BOOKING]
    profile.whatsapp_communication = scores[WHATSAPP]
    profile.business_management_crm = scores[BUSINESS_MGMT]
    profile.inventory_order_management = scores[INVENTORY_ORDER]
    profile.healthcare_digital_workflows = scores[DIGITAL_PRESCRIPTIONS]
    profile.general_automation_ai = scores[AUTOMATION_AI]
    return profile
