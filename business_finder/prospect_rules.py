"""
Rule-based prospect classification, digital-presence analysis, opportunity
indicators and scoring (Phase 2.2.7).

All logic is deterministic, transparent and rule-based:

  * No AI / LLM calls.
  * No network access unless explicitly enabled, and then only with
    conservative timeouts, sequential (limited-concurrency) requests and
    per-domain caching so the same domain is never requested twice.
  * The original Overture taxonomy and project category are preserved on
    every result; nothing is inferred about operating status.
  * A missing website is an opportunity indicator, not proof that the
    business wants one. Category-based service relevance is a hypothesis,
    not a verified requirement.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from scrapling.fetchers import Fetcher

from .models import BusinessRecord


# ---------------------------------------------------------------------------
# Prospect classes (the 12-way business relevance classification)
# ---------------------------------------------------------------------------

COMMERCIAL = "Potential commercial businesses"
HEALTHCARE = "Healthcare providers"
EDUCATION = "Educational businesses"
PROFESSIONAL = "Professional services"
RETAIL = "Retail and shopping"
FOOD = "Food and hospitality"
AUTOMOTIVE = "Automotive and repair"
FINANCIAL = "Financial services"
PUBLIC = "Public institutions"
RELIGIOUS = "Religious places"
TOURIST = "Tourist attractions and landmarks"
OTHER = "Other or uncertain"

ALL_PROSPECT_CLASSES: List[str] = [
    COMMERCIAL,
    HEALTHCARE,
    EDUCATION,
    PROFESSIONAL,
    RETAIL,
    FOOD,
    AUTOMOTIVE,
    FINANCIAL,
    PUBLIC,
    RELIGIOUS,
    TOURIST,
    OTHER,
]

_CONFIDENCE_ORDER = {"high": 3, "medium": 2, "low": 1}


# ---------------------------------------------------------------------------
# Classification configuration (rule-based, configurable)
# ---------------------------------------------------------------------------

# project_category -> (prospect_class, confidence)
# Derived from the evidence-based Overture category mapping in
# business_finder/overture_category_mapping.py. "Unmapped" is deliberately
# absent: it carries no project-category signal.
PROJECT_CATEGORY_MAP: Dict[str, Tuple[str, str]] = {
    "Professional services": (PROFESSIONAL, "high"),
    "Real estate agencies": (PROFESSIONAL, "high"),
    "Clothing stores": (RETAIL, "high"),
    "Grocery stores": (RETAIL, "high"),
    "Electronics shops": (RETAIL, "high"),
    "Furniture stores": (RETAIL, "high"),
    "Hardware stores": (RETAIL, "high"),
    "Bakeries": (FOOD, "high"),
    "Restaurants and cafes": (FOOD, "high"),
    "Automobile garages": (AUTOMOTIVE, "high"),
    "Repair services": (AUTOMOTIVE, "high"),
    "Salons and beauty parlours": (COMMERCIAL, "high"),
    "Gyms": (COMMERCIAL, "high"),
    "Coaching classes": (EDUCATION, "high"),
    "Retail shops": (RETAIL, "high"),
}

# taxonomy.primary -> (prospect_class, confidence)
# Evidence-based values observed in the Overture 2026-12-16.0 Pune extract
# (see PHASE225_REPORT.md, section 4).
TAXONOMY_MAP: Dict[str, Tuple[str, str]] = {
    # Healthcare
    "hospital": (HEALTHCARE, "high"),
    "dental_clinic": (HEALTHCARE, "high"),
    "clinic": (HEALTHCARE, "high"),
    "primary_care_or_general_clinic": (HEALTHCARE, "high"),
    "pharmacy": (HEALTHCARE, "high"),
    "complementary_and_alternative_medicine": (HEALTHCARE, "medium"),
    "diagnostics_imaging_or_lab_service": (HEALTHCARE, "medium"),
    # Education
    "school": (EDUCATION, "high"),
    "college_university": (EDUCATION, "high"),
    "specialty_school": (EDUCATION, "high"),
    "tutoring_service": (EDUCATION, "high"),
    "language_school": (EDUCATION, "high"),
    "driving_school": (EDUCATION, "medium"),
    # Financial services
    "bank_or_credit_union": (FINANCIAL, "high"),
    "bank": (FINANCIAL, "high"),
    "atm": (FINANCIAL, "medium"),
    # Food and hospitality
    "hotel": (FOOD, "medium"),
    # Tourist attractions and landmarks
    "historic_site": (TOURIST, "high"),
    # Religious places
    "hindu_place_of_worship": (RELIGIOUS, "high"),
    # Automotive and repair
    "auto_dealer": (AUTOMOTIVE, "medium"),
    "used_auto_dealer": (AUTOMOTIVE, "medium"),
    # Public institutions
    "government_office": (PUBLIC, "high"),
    # Professional services
    "software_development": (PROFESSIONAL, "medium"),
    "it_service_and_computer_repair": (PROFESSIONAL, "medium"),
    # Commercial (leisure / events / travel)
    "golf_course": (COMMERCIAL, "medium"),
    "event_or_party_service": (COMMERCIAL, "medium"),
    "travel_service": (COMMERCIAL, "medium"),
}

# basic_category -> (prospect_class, confidence)
BASIC_CATEGORY_MAP: Dict[str, Tuple[str, str]] = {
    "hospital": (HEALTHCARE, "high"),
    "pharmacy": (HEALTHCARE, "high"),
    "school": (EDUCATION, "high"),
    "college_university": (EDUCATION, "high"),
    "bank_or_credit_union": (FINANCIAL, "high"),
    "bank": (FINANCIAL, "high"),
    "atm": (FINANCIAL, "medium"),
    "hotel": (FOOD, "medium"),
    "historic_site": (TOURIST, "high"),
    "hindu_place_of_worship": (RELIGIOUS, "high"),
    "supermarket": (RETAIL, "high"),
    "grocery_store": (RETAIL, "high"),
    "convenience_store": (RETAIL, "high"),
    "restaurant": (FOOD, "high"),
    "cafe": (FOOD, "high"),
    # Additional Overture basic_category values observed in the 2026-12-16.0
    # Pune extract that were not mapped to any of the 15 project categories
    # (see UNMAPPED_CATEGORIES in overture_category_mapping.py).
    "government_office": (PUBLIC, "high"),
    "real_estate_service": (PROFESSIONAL, "high"),
    "hardware_home_and_garden_store": (RETAIL, "medium"),
    "automotive_service": (AUTOMOTIVE, "medium"),
    "home_service": (COMMERCIAL, "medium"),
    "building_or_construction_service": (COMMERCIAL, "medium"),
    "manufacturer": (COMMERCIAL, "medium"),
    "supplier_or_distributor": (COMMERCIAL, "medium"),
    "b2b_service": (COMMERCIAL, "medium"),
    "b2b_office_and_professional_service": (PROFESSIONAL, "medium"),
    "technical_service": (PROFESSIONAL, "medium"),
    "printing_service": (COMMERCIAL, "medium"),
    "shopping": (RETAIL, "medium"),
    "event_or_party_service": (COMMERCIAL, "medium"),
}

# taxonomy.hierarchy substring -> (prospect_class, confidence)
HIERARCHY_MAP: List[Tuple[str, str, str]] = [
    ("health_care", HEALTHCARE, "medium"),
    ("education", EDUCATION, "medium"),
    ("financial_service", FINANCIAL, "medium"),
    ("lodging", FOOD, "medium"),
    ("cultural_and_historic", TOURIST, "medium"),
    ("religious_place", RELIGIOUS, "medium"),
]

# Strong name keywords (medium confidence) - checked before basic_category
# because a business name is a stronger signal than a vague basic_category
# such as "shopping" or "b2b_service".
STRONG_NAME_KEYWORD_MAP: List[Tuple[str, str, str]] = [
    ("hospital", HEALTHCARE, "medium"),
    ("clinic", HEALTHCARE, "medium"),
    ("dental", HEALTHCARE, "medium"),
    ("school", EDUCATION, "medium"),
    ("college", EDUCATION, "medium"),
    ("academy", EDUCATION, "medium"),
    ("coaching", EDUCATION, "medium"),
    ("tuition", EDUCATION, "medium"),
    ("bank", FINANCIAL, "medium"),
    ("temple", RELIGIOUS, "medium"),
    ("mandir", RELIGIOUS, "medium"),
    ("church", RELIGIOUS, "medium"),
    ("mosque", RELIGIOUS, "medium"),
    ("gurudwara", RELIGIOUS, "medium"),
]

# Generic name keywords (low confidence) - checked after basic_category.
WEAK_NAME_KEYWORD_MAP: List[Tuple[str, str, str]] = [
    ("ayurveda", HEALTHCARE, "low"),
    ("pathology", HEALTHCARE, "low"),
    ("laboratory", HEALTHCARE, "low"),
    ("diagnostic", HEALTHCARE, "low"),
    ("hotel", FOOD, "low"),
    ("restaurant", FOOD, "low"),
    ("cafe", FOOD, "low"),
    ("dhaba", FOOD, "low"),
    ("gym", COMMERCIAL, "low"),
    ("fitness", COMMERCIAL, "low"),
    ("salon", COMMERCIAL, "low"),
    ("parlour", COMMERCIAL, "low"),
    ("parlor", COMMERCIAL, "low"),
    ("spa", COMMERCIAL, "low"),
    ("garage", AUTOMOTIVE, "low"),
    ("motors", AUTOMOTIVE, "low"),
    ("automobile", AUTOMOTIVE, "low"),
    ("tyre", AUTOMOTIVE, "low"),
    ("tire", AUTOMOTIVE, "low"),
    ("workshop", AUTOMOTIVE, "low"),
    ("supermarket", RETAIL, "low"),
    ("shop", RETAIL, "low"),
    ("store", RETAIL, "low"),
    ("mart", RETAIL, "low"),
    ("mall", RETAIL, "low"),
    ("atm", FINANCIAL, "low"),
]


@dataclass
class ClassificationConfig:
    """Configuration for the rule-based classifier. All maps are overridable."""

    project_category_map: Dict[str, Tuple[str, str]] = field(
        default_factory=lambda: dict(PROJECT_CATEGORY_MAP)
    )
    taxonomy_map: Dict[str, Tuple[str, str]] = field(
        default_factory=lambda: dict(TAXONOMY_MAP)
    )
    basic_category_map: Dict[str, Tuple[str, str]] = field(
        default_factory=lambda: dict(BASIC_CATEGORY_MAP)
    )
    hierarchy_map: List[Tuple[str, str, str]] = field(
        default_factory=lambda: list(HIERARCHY_MAP)
    )
    strong_name_keyword_map: List[Tuple[str, str, str]] = field(
        default_factory=lambda: list(STRONG_NAME_KEYWORD_MAP)
    )
    weak_name_keyword_map: List[Tuple[str, str, str]] = field(
        default_factory=lambda: list(WEAK_NAME_KEYWORD_MAP)
    )


@dataclass
class ClassificationResult:
    """Result of classifying one record. Originals are always preserved."""

    prospect_class: str                      # one of ALL_PROSPECT_CLASSES
    confidence: str                          # high | medium | low
    rule: str                                # which rule matched
    reason: str                              # human-readable explanation
    details: List[str]                       # all candidate matches considered
    # Preserved originals (never overwritten or inferred away).
    project_category: str
    overture_basic_category: Optional[str]
    overture_taxonomy: Optional[Dict[str, Any]]


def _get_taxonomy_fields(
    taxonomy: Optional[Dict[str, Any]]
) -> Tuple[Optional[str], Optional[List[str]], Optional[List[str]]]:
    """Extract primary, hierarchy and alternates from an Overture taxonomy dict."""
    if not isinstance(taxonomy, dict):
        return None, None, None
    primary = taxonomy.get("primary")
    hierarchy = taxonomy.get("hierarchy")
    alternates = taxonomy.get("alternates")
    if hierarchy is not None and not isinstance(hierarchy, list):
        hierarchy = None
    if alternates is not None and not isinstance(alternates, list):
        alternates = None
    return primary, hierarchy, alternates


def classify_record(
    record: BusinessRecord,
    taxonomy: Optional[Dict[str, Any]] = None,
    config: Optional[ClassificationConfig] = None,
) -> ClassificationResult:
    """
    Classify a single business record into one of the 12 prospect classes.

    Rule priority (first match wins, highest confidence tier first):
      1. Project category map            (evidence-based mapping, high)
      2. taxonomy.primary                (high / medium)
      3. basic_category map              (medium)
      4. taxonomy.hierarchy substring    (medium)
      5. taxonomy.alternates             (medium)
      6. Business name keyword           (low)
      7. Other or uncertain              (low, default)

    The original project category, overture_basic_category and overture
    taxonomy are preserved on the result regardless of the outcome.
    """
    cfg = config or ClassificationConfig()
    details: List[str] = []

    project_category = record.category or "Unmapped"
    basic_category = record.overture_basic_category
    taxonomy = taxonomy or record.overture_taxonomy
    primary, hierarchy, alternates = _get_taxonomy_fields(taxonomy)
    name = (record.name or "").lower()

    def _make_result(cls, conf, rule, reason) -> ClassificationResult:
        return ClassificationResult(
            prospect_class=cls,
            confidence=conf,
            rule=rule,
            reason=reason,
            details=details,
            project_category=project_category,
            overture_basic_category=basic_category,
            overture_taxonomy=taxonomy,
        )

    # 1. Project category (evidence-based mapping from overture_category_mapping.py).
    if project_category != "Unmapped" and project_category in cfg.project_category_map:
        cls, conf = cfg.project_category_map[project_category]
        return _make_result(
            cls, conf, "project_category",
            f"Project category '{project_category}' maps to '{cls}' "
            f"({conf} confidence)",
        )

    # 2. taxonomy.primary
    if primary and primary in cfg.taxonomy_map:
        cls, conf = cfg.taxonomy_map[primary]
        details.append(f"taxonomy.primary='{primary}' -> {cls}")
        return _make_result(
            cls, conf, "taxonomy.primary",
            f"Overture taxonomy.primary '{primary}' indicates {cls} "
            f"({conf} confidence)",
        )

    # 3. taxonomy.hierarchy substring match
    if hierarchy:
        hierarchy_joined = " > ".join(str(h) for h in hierarchy)
        for keyword, cls, conf in cfg.hierarchy_map:
            if keyword in hierarchy_joined.lower():
                details.append(f"taxonomy.hierarchy contains '{keyword}' -> {cls}")
                return _make_result(
                    cls, conf, "taxonomy.hierarchy",
                    f"Overture taxonomy hierarchy contains '{keyword}' "
                    f"indicating {cls} ({conf} confidence)",
                )

    # 4. taxonomy.alternates
    if alternates:
        for alt in alternates:
            alt_keyword = str(alt).lower()
            for keyword, cls, conf in cfg.hierarchy_map:
                if keyword in alt_keyword:
                    details.append(f"taxonomy.alternates '{alt}' -> {cls}")
                    return _make_result(
                        cls, conf, "taxonomy.alternates",
                        f"Overture taxonomy alternate '{alt}' indicates "
                        f"{cls} ({conf} confidence)",
                    )

    # 5. Strong business-name keywords - checked before basic_category because
    #    a name is a stronger signal than a vague basic_category such as
    #    "shopping" or "b2b_service" (e.g. "Ayushri Multispeciality Hospital"
    #    with basic_category=shopping is healthcare, not retail).
    for keyword, cls, conf in cfg.strong_name_keyword_map:
        if keyword in name:
            details.append(f"name contains '{keyword}' -> {cls}")
            return _make_result(
                cls, conf, "name_keyword",
                f"Business name contains '{keyword}' indicating {cls} "
                f"({conf} confidence, strong name-keyword match)",
            )

    # 6. basic_category
    if basic_category and basic_category in cfg.basic_category_map:
        cls, conf = cfg.basic_category_map[basic_category]
        details.append(f"basic_category='{basic_category}' -> {cls}")
        return _make_result(
            cls, conf, "basic_category",
            f"Overture basic_category '{basic_category}' indicates {cls} "
            f"({conf} confidence)",
        )

    # 7. Generic name-keyword fallback
    for keyword, cls, conf in cfg.weak_name_keyword_map:
        if keyword in name:
            details.append(f"name contains '{keyword}' -> {cls}")
            return _make_result(
                cls, conf, "name_keyword",
                f"Business name contains '{keyword}' indicating {cls} "
                f"({conf} confidence, generic name-keyword match)",
            )

    # 8. Default: other or uncertain
    details.append("no classification rule matched")
    return _make_result(
        OTHER, "low", "none",
        "No classification rule matched project category, Overture "
        "taxonomy or business name; treated as 'Other or uncertain'",
    )


# ---------------------------------------------------------------------------
# Digital presence analysis
# ---------------------------------------------------------------------------

@dataclass
class WebsiteCheckResult:
    """Result of checking one website URL. Conservative and cached."""

    url: Optional[str]
    domain: Optional[str]
    checked: bool
    accessible: Optional[bool]        # True / False / None
    status: str                       # not_checked | accessible | inaccessible | unknown | none | invalid
    error: Optional[str]
    checked_at: Optional[str]


class WebsiteChecker:
    """
    Checks website accessibility with conservative bounds:

    * Sequential fetching only (max concurrency = 1).
    * Configurable timeout and inter-request delay.
    * Per-domain caching (in memory, optionally persisted to JSON) so the
      same domain is never requested twice, across runs if cache_path is set.
    * All failures are recorded as "unknown" - never treated as proof that a
      site is absent or broken.
    """

    def __init__(
        self,
        enabled: bool = False,
        timeout: int = 10,
        delay: float = 1.0,
        cache_path: Optional[str] = None,
        user_agent: str = (
            "LocalBusinessOpportunityFinder/1.0 "
            "(educational discovery project; contact via repository)"
        ),
    ) -> None:
        self.enabled = enabled
        self.timeout = timeout
        self.delay = delay
        self.cache_path = cache_path
        self.user_agent = user_agent
        self._cache: Dict[str, dict] = {}
        self._lock = threading.Lock()
        self._last_request = 0.0
        if cache_path and os.path.exists(cache_path):
            try:
                with open(cache_path, "r", encoding="utf-8") as fh:
                    self._cache = json.load(fh)
            except (OSError, json.JSONDecodeError):
                self._cache = {}

    def _persist(self) -> None:
        if not self.cache_path:
            return
        try:
            os.makedirs(os.path.dirname(os.path.abspath(self.cache_path)), exist_ok=True)
            with open(self.cache_path, "w", encoding="utf-8") as fh:
                json.dump(self._cache, fh, ensure_ascii=False, indent=2)
        except OSError:
            pass  # cache persistence is best-effort

    @staticmethod
    def _domain(url: str) -> Optional[str]:
        try:
            parsed = urlparse(url.strip())
        except Exception:
            return None
        return parsed.netloc.lower() if parsed.netloc else None

    def _is_valid_url(self, url: str) -> bool:
        try:
            parsed = urlparse(url.strip())
        except Exception:
            return False
        return parsed.scheme in ("http", "https") and bool(parsed.netloc)

    def check(self, url: Optional[str]) -> WebsiteCheckResult:
        """Check one URL. Returns a WebsiteCheckResult; never raises."""
        checked_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        if not url:
            return WebsiteCheckResult(
                url=None, domain=None, checked=False, accessible=None,
                status="none", error=None, checked_at=checked_at,
            )
        domain = self._domain(url)
        if not self._is_valid_url(url):
            return WebsiteCheckResult(
                url=url, domain=domain, checked=False, accessible=None,
                status="invalid", error="malformed URL", checked_at=checked_at,
            )
        assert domain is not None
        with self._lock:
            cached = self._cache.get(domain)
        if cached is not None:
            return WebsiteCheckResult(
                url=url, domain=domain, checked=True,
                accessible=cached.get("accessible"),
                status=cached.get("status", "unknown"),
                error=cached.get("error"),
                checked_at=cached.get("checked_at", checked_at),
            )
        if not self.enabled:
            return WebsiteCheckResult(
                url=url, domain=domain, checked=False, accessible=None,
                status="not_checked",
                error="website checking disabled", checked_at=checked_at,
            )
        # Rate limit: sequential, one domain at a time.
        with self._lock:
            elapsed = time.time() - self._last_request
            if self.delay > 0 and elapsed < self.delay:
                time.sleep(self.delay - elapsed)
            self._last_request = time.time()
        accessible: Optional[bool] = None
        status = "unknown"
        error: Optional[str] = None
        try:
            page = Fetcher.get(
                url,
                impersonate="chrome",
                stealthy_headers=True,
                timeout=self.timeout,
            )
            http_status = getattr(page, "status", None)
            if http_status is None:
                status = "unknown"
                error = "no status returned"
            elif http_status >= 400:
                status = "inaccessible"
                error = f"http_{http_status}"
            else:
                status = "accessible"
                accessible = True
        except Exception as exc:  # network failure, block, anti-bot, etc.
            status = "unknown"
            accessible = None
            error = f"fetch_failed: {exc}"
        result = WebsiteCheckResult(
            url=url, domain=domain, checked=True, accessible=accessible,
            status=status, error=error, checked_at=checked_at,
        )
        with self._lock:
            self._cache[domain] = {
                "accessible": accessible,
                "status": status,
                "error": error,
                "checked_at": checked_at,
            }
            self._persist()
        return result


@dataclass
class DigitalPresenceResult:
    """Verified observations about a record's digital presence."""

    phone: Optional[str]
    emails: List[str]
    social: List[str]
    website: Optional[str]
    has_phone: bool
    has_email: bool
    has_social: bool
    has_website_field: bool
    website_field_status: str   # none | invalid | available
    website_check: WebsiteCheckResult
    contact_methods: List[str]  # subset of ["phone", "email", "website", "social"]
    social_only: bool
    no_usable_contact: bool
    observations: List[str]     # verified observations only


def _split_comma_string(value: Optional[str]) -> List[str]:
    if not value:
        return []
    return [v.strip() for v in value.split(",") if v.strip()]


def _parse_json_list(value: Any) -> List[str]:
    if not value:
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str):
        try:
            data = json.loads(value)
        except (json.JSONDecodeError, TypeError):
            return _split_comma_string(value)
        if isinstance(data, list):
            return [str(v).strip() for v in data if str(v).strip()]
        if isinstance(data, str):
            return [data] if data.strip() else []
        return []
    return []


_WHATSAPP_DOMAINS = ("wa.me", "whatsapp.com")


def analyze_digital_presence(
    record: BusinessRecord,
    checker: Optional[WebsiteChecker] = None,
) -> DigitalPresenceResult:
    """
    Analyse digital presence using existing contact fields first.

    Website checks are optional (disabled by default). When enabled, the
    WebsiteChecker enforces conservative timeouts, sequential requests and
    per-domain caching.
    """
    checker = checker or WebsiteChecker()
    phone = record.phone
    # emails lives on BusinessRecord.emails for OSM/API records and in
    # raw_data["emails"] for Overture records imported from SQLite.
    emails_value = getattr(record, "emails", None)
    if not emails_value:
        emails_value = record.raw_data.get("emails") if record.raw_data else None
    emails = _parse_json_list(emails_value) if emails_value else []
    social = list(record.social_media_links) if record.social_media_links else []
    website = record.website

    has_phone = bool(record.has_phone or phone)
    has_email = bool(record.has_email or emails)
    has_social = bool(record.has_social or social)
    has_website_field = bool(record.has_website or website)

    if website:
        website_field_status = "available" if checker._is_valid_url(website) else "invalid"
    else:
        website_field_status = "none"

    website_check = checker.check(website)

    contact_methods: List[str] = []
    if has_phone:
        contact_methods.append("phone")
    if has_email:
        contact_methods.append("email")
    if has_website_field:
        contact_methods.append("website")
    if has_social:
        contact_methods.append("social")

    social_only = has_social and not (has_phone or has_email or has_website_field)
    no_usable_contact = not (has_phone or has_email or has_website_field or has_social)

    observations: List[str] = []
    if has_phone:
        observations.append(f"Phone listed: {phone}")
    if has_email:
        observations.append(f"Email listed: {', '.join(emails)}")
    if has_social:
        observations.append(f"Social profile(s) listed: {', '.join(social)}")
    if has_website_field:
        observations.append(f"Website listed: {website}")
    if website_field_status == "invalid":
        observations.append(f"Website URL appears malformed: {website}")
    if no_usable_contact:
        observations.append("No usable contact method listed")

    return DigitalPresenceResult(
        phone=phone,
        emails=emails,
        social=social,
        website=website,
        has_phone=has_phone,
        has_email=has_email,
        has_social=has_social,
        has_website_field=has_website_field,
        website_field_status=website_field_status,
        website_check=website_check,
        contact_methods=contact_methods,
        social_only=social_only,
        no_usable_contact=no_usable_contact,
        observations=observations,
    )


# ---------------------------------------------------------------------------
# Opportunity indicators (rule-based, transparent)
# ---------------------------------------------------------------------------

WEBSITE_DEV = "Website development"
ONLINE_BOOKING = "Online appointment booking"
WHATSAPP = "WhatsApp integration"
DIGITAL_FORMS = "Digital forms and paperless workflows"
BUSINESS_MGMT = "Business management software"
CRM = "Customer relationship management"
INVENTORY_ORDER = "Inventory or order management"
DIGITAL_PRESCRIPTIONS = "Digital prescriptions and clinic workflows"
AUTOMATION_AI = "Basic automation and AI integration"

ALL_SERVICE_OPPORTUNITIES: List[str] = [
    WEBSITE_DEV,
    ONLINE_BOOKING,
    WHATSAPP,
    DIGITAL_FORMS,
    BUSINESS_MGMT,
    CRM,
    INVENTORY_ORDER,
    DIGITAL_PRESCRIPTIONS,
    AUTOMATION_AI,
]


@dataclass
class ServiceOpportunity:
    """One rule-based opportunity indicator for one service."""

    service: str
    observed: str                 # verified observation from the record data
    relevant: bool                # hypothesis: this service may be relevant
    basis: str                    # "observed" | "category_rule" | "name_keyword"
    confidence: str               # high | medium | low
    notes: str                    # plain-language caveat


# Class -> service -> (confidence, hypothesis reason)
# These are hypotheses keyed to prospect class only - never verified claims
# about what software a business actually uses or needs.
CLASS_SERVICE_RULES: Dict[str, Dict[str, Tuple[str, str]]] = {
    COMMERCIAL: {
        ONLINE_BOOKING: ("medium", "Personal-services businesses often take appointments by phone/walk-in; online booking may add value."),
        WHATSAPP: ("medium", "Consumer-facing business with a phone; WhatsApp is a common customer channel in India."),
        BUSINESS_MGMT: ("medium", "Retail/service business; billing, staff and expense management are typically manual."),
        CRM: ("low", "Repeat-customer business; a customer list may be kept in registers or phone memory."),
        INVENTORY_ORDER: ("medium", "Sells goods or services; stock and order tracking may be paper-based."),
        AUTOMATION_AI: ("low", "Speculative; no evidence of current automation."),
    },
    RETAIL: {
        ONLINE_BOOKING: ("low", "Not a typical appointment business."),
        WHATSAPP: ("medium", "Consumer-facing retail; WhatsApp ordering is common locally."),
        DIGITAL_FORMS: ("low", "Limited paperwork expected beyond billing."),
        BUSINESS_MGMT: ("medium", "Retail operations are often managed on paper or simple spreadsheets."),
        CRM: ("low", "Loyalty is usually informal."),
        INVENTORY_ORDER: ("high", "Stocked goods imply inventory and supplier-order tracking."),
        AUTOMATION_AI: ("low", "Speculative."),
    },
    FOOD: {
        ONLINE_BOOKING: ("medium", "Restaurants/cafes take table reservations; many still use phone only."),
        WHATSAPP: ("medium", "Food businesses commonly take orders by WhatsApp."),
        BUSINESS_MGMT: ("medium", "Kitchen inventory and staff scheduling are often manual."),
        CRM: ("low", "Regular customers are often known personally."),
        INVENTORY_ORDER: ("medium", "Perishable stock implies inventory tracking."),
        AUTOMATION_AI: ("low", "Speculative."),
    },
    PROFESSIONAL: {
        ONLINE_BOOKING: ("medium", "Consultations/appointments are frequently booked by phone."),
        WHATSAPP: ("medium", "Client communication may already use WhatsApp informally."),
        DIGITAL_FORMS: ("medium", "Client intake and enquiry forms are often paper-based."),
        BUSINESS_MGMT: ("low", "Office practices vary widely."),
        CRM: ("medium", "Client relationship tracking is core to professional services."),
        AUTOMATION_AI: ("low", "Speculative."),
    },
    HEALTHCARE: {
        ONLINE_BOOKING: ("medium", "Clinics typically book appointments by phone."),
        WHATSAPP: ("medium", "Patient reminders and reports are commonly shared by WhatsApp."),
        DIGITAL_FORMS: ("medium", "Patient intake and consent forms are often paper-based."),
        CRM: ("medium", "Patient records are central to clinic operations."),
        BUSINESS_MGMT: ("low", "Clinic management practices vary widely."),
        DIGITAL_PRESCRIPTIONS: ("medium", "Prescriptions are often handwritten; digital workflows may add value."),
        AUTOMATION_AI: ("low", "Speculative."),
    },
    EDUCATION: {
        ONLINE_BOOKING: ("medium", "Class enrolment and trial sessions are often handled by phone."),
        WHATSAPP: ("medium", "Parent/student communication commonly uses WhatsApp."),
        DIGITAL_FORMS: ("medium", "Enquiry and enrolment forms are often paper-based."),
        CRM: ("medium", "Student records and fee tracking are central."),
        BUSINESS_MGMT: ("low", "Varies by institute size."),
        AUTOMATION_AI: ("low", "Speculative."),
    },
    AUTOMOTIVE: {
        WHATSAPP: ("medium", "Service updates and quotes are often exchanged by phone/WhatsApp."),
        BUSINESS_MGMT: ("medium", "Job cards and parts stock are often paper-based."),
        INVENTORY_ORDER: ("medium", "Parts inventory and supplier orders are common needs."),
        CRM: ("low", "Vehicle service history may be kept in registers."),
        AUTOMATION_AI: ("low", "Speculative."),
    },
    FINANCIAL: {
        WHATSAPP: ("low", "Client communication may use WhatsApp informally."),
        DIGITAL_FORMS: ("medium", "Applications and KYC-style forms are often paper-based."),
        CRM: ("medium", "Client portfolios are central to financial services."),
        AUTOMATION_AI: ("low", "Speculative."),
    },
    PUBLIC: {},
    RELIGIOUS: {},
    TOURIST: {
        WHATSAPP: ("low", "Visitor enquiries may arrive by phone."),
        BUSINESS_MGMT: ("low", "Speculative."),
        AUTOMATION_AI: ("low", "Speculative."),
    },
    OTHER: {},
}

_WHATSAPP_OBSERVED = "WhatsApp social link detected"
_WHATSAPP_NOT_OBSERVED = "No WhatsApp link detected in listed social profiles"


def compute_opportunity_indicators(
    record: BusinessRecord,
    presence: DigitalPresenceResult,
    classification: ClassificationResult,
) -> List[ServiceOpportunity]:
    """
    Compute rule-based opportunity indicators for the nine service areas.

    Each indicator separates the verified observation (what the data shows)
    from the hypothesis (whether the service may be relevant). Missing data
    never suppresses an indicator; it is recorded as an observation.
    """
    indicators: List[ServiceOpportunity] = []
    cls = classification.prospect_class
    class_rules = CLASS_SERVICE_RULES.get(cls, {})

    # 1. Website development - observation-driven.
    if not presence.has_website_field:
        observed = "No website listed in the Overture record"
        indicators.append(ServiceOpportunity(
            service=WEBSITE_DEV,
            observed=observed,
            relevant=True,
            basis="observed",
            confidence="high",
            notes=(
                "Missing website is an opportunity indicator, not proof the "
                "business wants one."
            ),
        ))
    else:
        observed = f"Website listed: {presence.website}"
        relevant = presence.website_field_status == "invalid"
        indicators.append(ServiceOpportunity(
            service=WEBSITE_DEV,
            observed=observed,
            relevant=relevant,
            basis="observed" if relevant else "category_rule",
            confidence="medium" if relevant else "low",
            notes=(
                "A listed website reduces website-development urgency; "
                "functionality was not inspected unless the site was checked."
            ) if not relevant else (
                "Website URL appears malformed; a working website may be needed."
            ),
        ))

    # 2-9. Category-rule hypotheses, plus observed WhatsApp signal.
    for service in (
        ONLINE_BOOKING, WHATSAPP, DIGITAL_FORMS, BUSINESS_MGMT, CRM,
        INVENTORY_ORDER, DIGITAL_PRESCRIPTIONS, AUTOMATION_AI,
    ):
        rule = class_rules.get(service)
        observed: str
        relevant: bool
        basis: str
        confidence: str
        notes: str

        if service == WHATSAPP:
            if any(_WHATSAPP_DOMAINS[0] in s.lower() or _WHATSAPP_DOMAINS[1] in s.lower()
                   for s in presence.social):
                observed = _WHATSAPP_OBSERVED
                relevant = True
                basis = "observed"
                confidence = "high"
                notes = "WhatsApp integration already present."
            elif presence.has_phone:
                observed = _WHATSAPP_NOT_OBSERVED
                if rule:
                    relevant = True
                    basis = "category_rule"
                    confidence = rule[0]
                    notes = rule[1] + " Phone is listed; WhatsApp usage not confirmed."
                else:
                    relevant = False
                    basis = "category_rule"
                    confidence = "low"
                    notes = "Phone is listed but this service is not a typical fit for this business class."
            else:
                observed = _WHATSAPP_NOT_OBSERVED
                relevant = False
                basis = "category_rule"
                confidence = "low"
                notes = "No phone listed; WhatsApp integration requires a phone number."
            indicators.append(ServiceOpportunity(
                service=service, observed=observed, relevant=relevant,
                basis=basis, confidence=confidence, notes=notes,
            ))
            continue

        if not rule:
            observed = f"No data indicates a need for {service.lower()}"
            indicators.append(ServiceOpportunity(
                service=service, observed=observed, relevant=False,
                basis="category_rule", confidence="low",
                notes="Not a typical service need for this business class.",
            ))
            continue

        confidence, reason = rule
        observed = f"No evidence from source data regarding {service.lower()}"
        indicators.append(ServiceOpportunity(
            service=service, observed=observed, relevant=True,
            basis="category_rule", confidence=confidence,
            notes=(
                reason + " This is a category-based hypothesis, not a verified "
                "business requirement."
            ),
        ))

    return indicators


@dataclass
class OpportunityIndicators:
    """All opportunity indicators for one record."""

    indicators: List[ServiceOpportunity]
    relevant_count: int
    observed_opportunities: List[str]   # services where relevant=True and basis="observed"

    def __post_init__(self) -> None:
        self.relevant_count = sum(1 for i in self.indicators if i.relevant)
        self.observed_opportunities = [
            i.service for i in self.indicators if i.relevant and i.basis == "observed"
        ]


def build_opportunity_indicators(
    indicators: List[ServiceOpportunity],
) -> OpportunityIndicators:
    return OpportunityIndicators(
        indicators=list(indicators),
        relevant_count=sum(1 for i in indicators if i.relevant),
        observed_opportunities=[
            i.service for i in indicators if i.relevant and i.basis == "observed"
        ],
    )


# ---------------------------------------------------------------------------
# Rule-based prioritization scoring
# ---------------------------------------------------------------------------

# Maximum points per factor (total = 100).
FACTOR_MAX_POINTS: Dict[str, float] = {
    "commercial_relevance": 25.0,
    "locality_assignment": 15.0,
    "overture_confidence": 15.0,
    "contact_methods": 20.0,
    "website_condition": 15.0,
    "service_relevance": 10.0,
}

# Prospect class -> commercial relevance points (of 25).
CLASS_COMMERCIAL_POINTS: Dict[str, float] = {
    RETAIL: 25.0,
    COMMERCIAL: 25.0,
    FOOD: 22.0,
    PROFESSIONAL: 22.0,
    HEALTHCARE: 20.0,
    AUTOMOTIVE: 20.0,
    EDUCATION: 18.0,
    FINANCIAL: 18.0,
    TOURIST: 10.0,
    OTHER: 10.0,
    RELIGIOUS: 8.0,
    PUBLIC: 5.0,
}

# Overture confidence band -> points (of 15).
CONFIDENCE_BAND_POINTS: Dict[str, float] = {
    "high": 15.0,
    "medium": 10.0,
    "low": 5.0,
    "very_low": 2.0,
    None: 3.0,
    "": 3.0,
    "missing": 3.0,
}

# Locality assignment -> points (of 15).
LOCALITY_ASSIGNMENT_POINTS: Dict[str, float] = {
    "strong": 15.0,
    "approximate": 10.0,
    "unassigned": 0.0,
    None: 0.0,
    "": 0.0,
}

# Website condition -> points (of 15).
WEBSITE_CONDITION_POINTS: Dict[str, float] = {
    "none": 15.0,          # website development opportunity
    "invalid": 10.0,       # malformed URL needs fixing
    "not_checked": 5.0,
    "unknown": 5.0,
    "available": 5.0,
    "accessible": 3.0,
    "inaccessible": 8.0,   # repair opportunity
}


@dataclass
class ScoreFactor:
    """One scored factor with its points and explanation."""

    name: str
    points: float
    max_points: float
    reason: str


@dataclass
class ProspectScore:
    """Total prioritization score (0-100) with explainable factor breakdown."""

    total: float
    tier: str
    factors: List[ScoreFactor]
    reasons: List[str]


@dataclass
class ScoringConfig:
    """Weights and thresholds for the prioritization score. Configurable."""

    factor_max_points: Dict[str, float] = field(
        default_factory=lambda: dict(FACTOR_MAX_POINTS)
    )
    class_commercial_points: Dict[str, float] = field(
        default_factory=lambda: dict(CLASS_COMMERCIAL_POINTS)
    )
    # Tier thresholds on the 0-100 total.
    tier_high: float = 75.0
    tier_medium: float = 50.0
    tier_low: float = 25.0


def _tier(total: float, cfg: ScoringConfig) -> str:
    if total >= cfg.tier_high:
        return "high"
    if total >= cfg.tier_medium:
        return "medium"
    if total >= cfg.tier_low:
        return "low"
    return "review"


def score_prospect(
    record: BusinessRecord,
    presence: DigitalPresenceResult,
    classification: ClassificationResult,
    indicators: OpportunityIndicators,
    config: Optional[ScoringConfig] = None,
) -> ProspectScore:
    """
    Compute an explainable, rule-based prioritization score (0-100).

    Every factor awards points independently; low confidence or missing
    contact information reduces the score but never removes the record.
    The result is deterministic for identical inputs.
    """
    cfg = config or ScoringConfig()
    factors: List[ScoreFactor] = []
    reasons: List[str] = []

    # 1. Commercial relevance (class-based).
    max_pts = cfg.factor_max_points["commercial_relevance"]
    class_pts = cfg.class_commercial_points.get(
        classification.prospect_class, cfg.class_commercial_points[OTHER]
    )
    points = min(class_pts, max_pts)
    factors.append(ScoreFactor(
        name="commercial_relevance", points=points, max_points=max_pts,
        reason=(
            f"Prospect class '{classification.prospect_class}' "
            f"({classification.confidence} confidence via "
            f"{classification.rule}) -> {points}/{max_pts} points"
        ),
    ))
    reasons.append(
        f"Commercial relevance: {classification.prospect_class} worth "
        f"{points:.0f}/{max_pts:.0f} points."
    )

    # 2. Locality assignment confidence.
    max_pts = cfg.factor_max_points["locality_assignment"]
    points = LOCALITY_ASSIGNMENT_POINTS.get(record.locality_assignment, 0.0)
    factors.append(ScoreFactor(
        name="locality_assignment", points=points, max_points=max_pts,
        reason=(
            f"Locality assignment '{record.locality_assignment or 'missing'}' "
            f"-> {points}/{max_pts} points"
        ),
    ))
    reasons.append(
        f"Locality assignment: {record.locality_assignment or 'missing'} "
        f"({points:.0f}/{max_pts:.0f} points)."
    )

    # 3. Overture confidence band.
    max_pts = cfg.factor_max_points["overture_confidence"]
    points = CONFIDENCE_BAND_POINTS.get(record.confidence_band, 3.0)
    factors.append(ScoreFactor(
        name="overture_confidence", points=points, max_points=max_pts,
        reason=(
            f"Overture confidence band '{record.confidence_band or 'missing'}' "
            f"(score {record.overture_confidence}) -> {points}/{max_pts} points"
        ),
    ))
    reasons.append(
        f"Overture confidence: band {record.confidence_band or 'missing'} "
        f"(score {record.overture_confidence}) worth {points:.0f}/{max_pts:.0f} points."
    )

    # 4. Available contact methods (5 points each, max 20).
    max_pts = cfg.factor_max_points["contact_methods"]
    method_points: Dict[str, float] = {
        "phone": 5.0, "website": 5.0, "email": 5.0, "social": 5.0,
    }
    earned = 0.0
    method_reasons: List[str] = []
    for method in ("phone", "website", "email", "social"):
        available = method in presence.contact_methods
        if available:
            earned += method_points[method]
            method_reasons.append(f"{method} available")
        else:
            method_reasons.append(f"{method} missing")
    points = min(earned, max_pts)
    factors.append(ScoreFactor(
        name="contact_methods", points=points, max_points=max_pts,
        reason=(
            f"Contact methods: {', '.join(method_reasons)} -> "
            f"{points:.0f}/{max_pts:.0f} points"
        ),
    ))
    reasons.append(
        f"Contact methods: {', '.join(method_reasons)} "
        f"({points:.0f}/{max_pts:.0f} points)."
    )

    # 5. Website condition and check result.
    max_pts = cfg.factor_max_points["website_condition"]
    ws = presence.website_field_status
    check_status = presence.website_check.status
    if check_status in ("accessible", "inaccessible", "unknown"):
        condition_key = check_status  # a conclusive check overrides the field status
    elif ws == "available":
        condition_key = "not_checked"
    else:
        condition_key = ws
    points = WEBSITE_CONDITION_POINTS.get(condition_key, 5.0)
    condition_reason_map = {
        "none": "No website listed - website development opportunity.",
        "invalid": "Website URL malformed - needs correction.",
        "not_checked": "Website listed but not checked.",
        "unknown": "Website check inconclusive.",
        "available": "Website listed (accessibility not verified).",
        "accessible": "Website listed and accessible.",
        "inaccessible": "Website listed but check failed - repair opportunity.",
    }
    factors.append(ScoreFactor(
        name="website_condition", points=points, max_points=max_pts,
        reason=(
            f"Website condition '{condition_key}' "
            f"({condition_reason_map.get(condition_key, '')}) "
            f"-> {points:.0f}/{max_pts:.0f} points"
        ),
    ))
    reasons.append(
        f"Website: {condition_reason_map.get(condition_key, '')} "
        f"({points:.0f}/{max_pts:.0f} points)."
    )

    # 6. Service relevance (hypothesized services, max 10).
    max_pts = cfg.factor_max_points["service_relevance"]
    points = min(indicators.relevant_count, 5) * 2.0
    service_names = ", ".join(
        i.service for i in indicators.indicators if i.relevant
    ) or "none"
    factors.append(ScoreFactor(
        name="service_relevance", points=points, max_points=max_pts,
        reason=(
            f"{indicators.relevant_count} relevant service hypothesis(es): "
            f"{service_names} -> {points:.0f}/{max_pts:.0f} points"
        ),
    ))
    reasons.append(
        f"Service relevance: {indicators.relevant_count} hypothesized "
        f"service(s) ({points:.0f}/{max_pts:.0f} points)."
    )

    total = round(sum(f.points for f in factors), 1)
    tier = _tier(total, cfg)

    return ProspectScore(
        total=total, tier=tier, factors=factors, reasons=reasons,
    )


# ---------------------------------------------------------------------------
# Combined analysis result
# ---------------------------------------------------------------------------

@dataclass
class ProspectAnalysis:
    """Full analysis of one business record."""

    record: BusinessRecord
    classification: ClassificationResult
    presence: DigitalPresenceResult
    indicators: OpportunityIndicators
    score: ProspectScore

    @property
    def name(self) -> str:
        return self.record.name

    @property
    def locality(self) -> str:
        return self.record.locality

    @property
    def project_category(self) -> str:
        return self.record.category

    @property
    def score_total(self) -> float:
        return self.score.total

    @property
    def score_tier(self) -> str:
        return self.score.tier

    def to_dict(self) -> Dict[str, Any]:
        """Flattened dict suitable for CSV export."""

        def opp_row(service: str) -> Dict[str, str]:
            for ind in self.indicators.indicators:
                if ind.service == service:
                    return {
                        "relevant": "yes" if ind.relevant else "no",
                        "basis": ind.basis,
                        "confidence": ind.confidence,
                        "observed": ind.observed,
                    }
            return {"relevant": "no", "basis": "category_rule", "confidence": "low",
                    "observed": "No data available"}

        d: Dict[str, Any] = {
            # Identity / provenance
            "id": getattr(self.record, "_db_id", None),
            "name": self.record.name,
            "project_category": self.record.category,
            "locality": self.record.locality,
            "address": self.record.address,
            "city": self.record.city,
            "state": self.record.state,
            "country": self.record.country,
            "source_name": self.record.source_name,
            "source_record_id": self.record.source_record_id,
            "overture_gers_id": self.record.overture_gers_id,
            "overture_release": self.record.overture_release,
            "overture_basic_category": self.record.overture_basic_category,
            "overture_taxonomy": json.dumps(self.classification.overture_taxonomy)
            if self.classification.overture_taxonomy is not None
            else "",
            "overture_confidence": self.record.overture_confidence,
            "confidence_band": self.record.confidence_band,
            "locality_assignment": self.record.locality_assignment,
            "locality_method": self.record.locality_method,
            "exact_dup_key": self.record.exact_dup_key,
            "duplicate_candidate": self.record.duplicate_candidate,
            "duplicate_resolution": self.record.duplicate_resolution,
            "import_batch_id": self.record.import_batch_id,
            "operating_status": self.record.operating_status,
            "phone": self.record.phone,
            "emails": ",".join(self.presence.emails),
            "social_media": ",".join(self.presence.social),
            "website": self.record.website,
            "discovered_at": self.record.discovered_at,
            # Classification
            "prospect_class": self.classification.prospect_class,
            "classification_confidence": self.classification.confidence,
            "classification_rule": self.classification.rule,
            "classification_reason": self.classification.reason,
            # Digital presence
            "has_phone": int(self.presence.has_phone),
            "has_email": int(self.presence.has_email),
            "has_social": int(self.presence.has_social),
            "has_website_field": int(self.presence.has_website_field),
            "contact_methods": ",".join(self.presence.contact_methods),
            "website_field_status": self.presence.website_field_status,
            "website_checked": self.presence.website_check.checked,
            "website_accessible": (
                "" if self.presence.website_check.accessible is None
                else int(self.presence.website_check.accessible)
            ),
            "website_status": self.presence.website_check.status,
            "social_only": int(self.presence.social_only),
            "no_usable_contact": int(self.presence.no_usable_contact),
            "digital_observations": "; ".join(self.presence.observations),
        }
        for service in ALL_SERVICE_OPPORTUNITIES:
            slug = service.lower().replace(" ", "_").replace("&", "")
            row = opp_row(service)
            d[f"op_{slug}_relevant"] = row["relevant"]
            d[f"op_{slug}_basis"] = row["basis"]
            d[f"op_{slug}_confidence"] = row["confidence"]
            d[f"op_{slug}_observed"] = row["observed"]
        d["opportunity_relevant_count"] = self.indicators.relevant_count
        d["opportunity_observed_services"] = ",".join(
            self.indicators.observed_opportunities
        )
        # Score
        d["score_total"] = self.score.total
        d["score_tier"] = self.score.tier
        d["score_factors"] = json.dumps(
            [asdict(f) for f in self.score.factors], ensure_ascii=False
        )
        d["score_reasons"] = "; ".join(self.score.reasons)
        return d
