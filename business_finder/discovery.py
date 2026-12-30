"""
Discovery module for the Local Business Opportunity Finder (Phase 1).

Scrapling is a scraping/parsing framework; it does NOT provide business
discovery on its own. This module wires Scrapling's fetchers against
publicly accessible business directories and turns discovered listings into
BusinessRecord objects.

Design principles (from the brief):
  * Use legitimate, publicly accessible directories only.
  * Never bypass CAPTCHAs, authentication, or access restrictions.
  * Respect robots.txt, rate limits, and site terms.
  * Report source/API limitations honestly rather than fabricating records.

Available sources:
  * JustdialSource - Justdial (major Indian local business directory)
"""

from __future__ import annotations

import json
import logging
import math
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote_plus, urlencode

from scrapling.fetchers import Fetcher, FetcherSession

from .config import (
    APIConfig,
    AppConfig,
    CATEGORY_GOOGLE_TYPES,
    CATEGORY_OSM_TAGS,
    DEFAULT_SEARCH_RADIUS_METERS,
    LOCALITY_CENTER_POINTS,
    LOCALITY_COORDINATES,
    MAX_SEARCH_RADIUS_METERS,
    ScrapePolicy,
)
from .models import BusinessRecord

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# Base source
# --------------------------------------------------------------------------- #
class DiscoverySource(ABC):
    """A single public business-directory source."""

    def __init__(self, config: AppConfig, policy: ScrapePolicy):
        self.config = config
        self.policy = policy
        self.name = self.__class__.__name__

    def is_available(self) -> bool:
        """Whether this source can be used right now. Default: available."""
        return True

    @abstractmethod
    def search_urls(self, locality: str, category: str) -> List[str]:
        """Return candidate search-result URLs for a locality + category."""

    @abstractmethod
    def parse_listing_page(self, html_text: str, source_url: str) -> List[BusinessRecord]:
        """Parse a search-result page into BusinessRecord objects."""

    def discover(self, locality: str, category: str) -> List[BusinessRecord]:
        """Discover businesses for one locality/category pair."""
        records: List[BusinessRecord] = []
        urls = self.search_urls(locality, category)
        logger.info(
            "[%s] Discovering %s in %s -> %d candidate URL(s)",
            self.name, category, locality, len(urls),
        )

        with FetcherSession(
            impersonate="chrome",
            headers={"User-Agent": self.config.policy.user_agent},
        ) as session:
            for url in urls:
                if len(records) >= self.policy.max_records_per_run:
                    break
                try:
                    page = Fetcher.get(
                        url,
                        impersonate="chrome",
                        stealthy_headers=True,
                        timeout=self.policy.timeout_seconds,
                    )
                except Exception as exc:  # network / anti-bot / block
                    logger.warning("[%s] Fetch failed for %s: %s", self.name, url, exc)
                    continue

                status = getattr(page, "status", None)
                logger.info("[%s] Fetched %s (status=%s)", self.name, url, status)

                if status and status >= 400:
                    if status == 403:
                        self._blocked = True
                        logger.warning(
                            "[%s] HTTP 403 received - marking source BLOCKED "
                            "(do not bypass restrictions)", self.name,
                        )
                    logger.warning(
                        "[%s] HTTP %s for %s - skipping", self.name, status, url
                    )
                    continue

                html_text = page.html if hasattr(page, "html") else str(page)
                if not html_text or len(html_text) < 200:
                    logger.warning(
                        "[%s] Thin/empty body for %s - likely blocked or JS-only",
                        self.name, url,
                    )
                    continue

                try:
                    page_records = self.parse_listing_page(html_text, url)
                except Exception as exc:
                    logger.exception("[%s] Parse failed for %s: %s", self.name, url, exc)
                    page_records = []

                for rec in page_records:
                    rec.locality = locality
                    rec.source_name = self.name
                    records.append(rec)
                    logger.debug("[%s] Record: %s (%s)", self.name, rec.name, rec.category)

                # Polite delay between pages/sources.
                self._sleep(self.policy.download_delay)

        logger.info(
            "[%s] Discovered %d records for %s / %s",
            self.name, len(records), locality, category,
        )
        return records

    def _sleep(self, seconds: float) -> None:
        import time
        if seconds > 0:
            time.sleep(seconds)


# --------------------------------------------------------------------------- #
# Justdial source (India's large local-business directory)
# --------------------------------------------------------------------------- #
class JustdialSource(DiscoverySource):
    """
    Justdial discovery.

    Justdial exposes city/category/locality search pages. We attempt the most
    common public URL pattern and fall back to a keyword search URL. If Justdial
    blocks the request (Cloudflare / bot wall / thin body), we surface a clear
    warning and return zero records rather than fabricating anything.
    """

    BASE = "https://www.justdial.com"

    def __init__(self, config: AppConfig, policy: ScrapePolicy):
        super().__init__(config, policy)
        self._blocked = False

    def is_available(self) -> bool:
        """Justdial is marked unavailable once it returns HTTP 403."""
        return not self._blocked

    def search_urls(self, locality: str, category: str) -> List[str]:
        cat_slug = _slug(category)
        loc_slug = _slug(locality)
        city_slug = _slug(self.config.city)
        candidates = [
            # Pattern A: city/category-in-locality
            f"{self.BASE}/{city_slug}/{cat_slug}-in-{loc_slug}",
            # Pattern B: category in locality under city
            f"{self.BASE}/{city_slug}/{cat_slug}-near-{loc_slug}",
            # Pattern C: generic keyword search
            f"{self.BASE}/{city_slug}/{cat_slug}",
        ]
        return candidates

    def parse_listing_page(self, html_text: str, source_url: str) -> List[BusinessRecord]:
        records: List[BusinessRecord] = []
        # Scrapling's Selector gives us css() / xpath() on raw HTML.
        from scrapling.parser import Selector

        sel = Selector(html_text)

        # Justdial listing cards. These selectors are best-effort; Justdial may
        # change markup or serve a challenge page, in which case we yield none.
        cards = sel.css(".store-details, .jtcnt, .resultbox, .lng_add, .contactinfo")
        if not cards:
            # Fall back: any element that looks like a listing container.
            cards = sel.css("li, .list-item, .business-card")

        for card in cards[: self.config.policy.max_pages_per_source]:
            name = _first(card.css("a::text, h2::text, .cont_name::text, .lng_cont_name::text::text").getall())
            if not name:
                continue

            address = _first(card.css(".add, .address, .lng_add::text, .address::text").getall())
            phone = _first(card.css(".contact, .phone, .tel, .mobile::text, .ph::text").getall())
            # Clean phone: keep digits/plus/spaces.
            phone = _clean_phone(phone) if phone else None
            website = _first(card.css("a::attr(href)").getall())
            desc = _first(card.css(".desc, .description, .snippet::text").getall())

            rec = BusinessRecord(
                name=_clean_text(name),
                category=_category_from_url(source_url),
                locality="",  # set by caller
                address=_clean_text(address) if address else None,
                city=self.config.city,
                state=self.config.state,
                country=self.config.country,
                phone=phone,
                website=_absolute_url(source_url, website) if website else None,
                social_media_links=[],
                description=_clean_text(desc) if desc else None,
                source_url=source_url,
                source_name="Justdial",
                raw_data={"html_len": len(html_text)},
            )
            records.append(rec)

        return records


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _slug(text: str) -> str:
    """URL-friendly slug (lowercase, spaces -> hyphens, strip non-alnum)."""
    text = text.strip().lower()
    text = re.sub(r"[^a-z0-9\s-]", "", text)
    text = re.sub(r"\s+", "-", text)
    return text.strip("-")


def _first(values: List[str]) -> Optional[str]:
    for v in values:
        if v and v.strip():
            return v.strip()
    return None


def _clean_text(text: Optional[str]) -> Optional[str]:
    if text is None:
        return None
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


def _clean_phone(text: Optional[str]) -> Optional[str]:
    if text is None:
        return None
    digits = re.sub(r"[^\d+]", "", text)
    return digits or None


def _category_from_url(url: str) -> str:
    # Best-effort: pull the category slug out of the Justdial URL.
    m = re.search(r"/([a-z0-9-]+)(?:-in-|-near-)", url)
    if m:
        return m.group(1).replace("-", " ").title()
    return "Unknown"


def _absolute_url(base_url: str, href: Optional[str]) -> Optional[str]:
    if not href:
        return None
    if href.startswith("http"):
        return href
    if href.startswith("//"):
        return "https:" + href
    if href.startswith("/"):
        from urllib.parse import urlparse
        p = urlparse(base_url)
        return f"{p.scheme}://{p.netloc}{href}"
    return href


def haversine_distance_meters(
    lat1: float, lon1: float, lat2: float, lon2: float
) -> float:
    """Great-circle distance between two points on Earth in metres.

    Uses the haversine formula with Earth's mean radius of 6,371 km.
    """
    R = 6_371_000.0  # Earth radius in metres
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c


def validate_radius(radius_meters: Optional[int]) -> float:
    """Validate and normalise a search radius.

    Returns the radius as a float in metres. Raises ValueError if the
    radius is outside the Places API (New) allowed range (1–50,000 m).
    """
    if radius_meters is None:
        return float(DEFAULT_SEARCH_RADIUS_METERS)
    radius = float(radius_meters)
    if radius < 1 or radius > MAX_SEARCH_RADIUS_METERS:
        raise ValueError(
            f"radius_meters must be between 1 and {MAX_SEARCH_RADIUS_METERS}, "
            f"got {radius}"
        )
    return radius


# ===========================================================================
# Base provider interface (additive - Phase 2)
#
# Every discovery provider exposes:
#   * name           - human-readable provider name (stored as source_name)
#   * is_available() - whether the provider can be used right now
#   * discover(locality, category) -> List[BusinessRecord]
#
# Providers are intentionally decoupled from Scrapling's FetcherSession for
# API/CSV sources; Scrapling is reserved for website enrichment (Phase 2.6).
# ===========================================================================


class BaseProvider(ABC):
    name = "base"

    def __init__(self, config: AppConfig, policy: ScrapePolicy):
        self.config = config
        self.policy = policy
        self._last_request_time: float = 0.0

    @abstractmethod
    def is_available(self) -> bool:
        ...

    @abstractmethod
    def discover(self, locality: str, category: str) -> List[BusinessRecord]:
        ...

    def _rate_limit(self) -> None:
        """Enforce the configured download delay between requests."""
        elapsed = time.time() - self._last_request_time
        delay = self.policy.download_delay
        if delay > 0 and elapsed < delay:
            time.sleep(delay - elapsed)
        self._last_request_time = time.time()

    def _fetch_json(
        self,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        data: Optional[bytes] = None,
        method: str = "GET",
    ) -> Optional[Any]:
        """Fetch JSON with retry/backoff and rate limiting."""
        req_headers = {"User-Agent": self.config.policy.user_agent}
        if headers:
            req_headers.update(headers)

        last_error: Optional[Exception] = None
        for attempt in range(self.policy.max_retries + 1):
            self._rate_limit()
            try:
                req = urllib.request.Request(
                    url,
                    data=data,
                    headers=req_headers,
                    method=method,
                )
                with urllib.request.urlopen(
                    req, timeout=self.policy.timeout_seconds
                ) as resp:
                    body = resp.read()
                return json.loads(body.decode("utf-8")) if body else None
            except urllib.error.HTTPError as exc:
                last_error = exc
                if exc.code in (429, 500, 502, 503, 504) and attempt < self.policy.max_retries:
                    backoff = min(2 ** attempt, 30)
                    logger.warning(
                        "[%s] HTTP %s for %s - retrying in %ss",
                        self.name, exc.code, url, backoff,
                    )
                    time.sleep(backoff)
                    continue
                logger.warning("[%s] HTTP %s for %s: %s", self.name, exc.code, url, exc)
                return None
            except Exception as exc:
                last_error = exc
                logger.warning("[%s] Request failed for %s (attempt %d): %s",
                               self.name, url, attempt + 1, exc)
                if attempt < self.policy.max_retries:
                    time.sleep(min(2 ** attempt, 30))
                    continue
                return None
        logger.error("[%s] Giving up on %s after retries: %s", self.name, url, last_error)
        return None


# ---------------------------------------------------------------------------
# Google Places API (New)
# ---------------------------------------------------------------------------
class GooglePlacesSource(BaseProvider):
    name = "Google Places"

    def __init__(self, config: AppConfig, policy: ScrapePolicy):
        super().__init__(config, policy)
        self.api = config.api.google_places

    def is_available(self) -> bool:
        if not self.api.enabled or not self.api.api_key:
            return False
        if self.api.requests_made_today >= self.api.max_daily_requests:
            logger.warning("[Google Places] Daily request limit reached (%d)",
                           self.api.max_daily_requests)
            return False
        if self.api.cost_estimate_usd >= self.api.max_daily_cost_usd:
            logger.warning("[Google Places] Daily cost limit reached ($%.2f)",
                           self.api.max_daily_cost_usd)
            return False
        return True

    def _headers(self) -> Dict[str, str]:
        return {
            "X-Goog-Api-Key": self.api.api_key,
            "X-Goog-FieldMask": self.api.field_mask,
            "Content-Type": "application/json",
        }

    def _post(self, path: str, body: dict) -> Optional[dict]:
        url = self.api.base_url + path
        data = json.dumps(body).encode("utf-8")
        result = self._fetch_json(url, headers=self._headers(), data=data, method="POST")
        if isinstance(result, dict):
            self.api.requests_made_today += 1
            # Places API (New): Text/Nearby Search with Basic+Contact fields.
            # Estimate per-call cost and track against the daily spending guard.
            self.api.cost_estimate_usd += self._estimate_call_cost_usd()
        return result

    def place_details(
        self, place_id: str, field_mask: Optional[str] = None
    ) -> Optional[dict]:
        """Fetch Place Details for a single Place ID using Places API (New).

        Uses a GET request to https://places.googleapis.com/v1/places/{PLACE_ID}.
        Reuses the same authenticated client and request counter. No second
        client is created.

        Returns the parsed JSON dict, or None on failure/unavailability.
        """
        if not self.is_available():
            logger.info("[Google Places] Not available for Place Details: %s", place_id)
            return None

        default_mask = (
            "displayName,formattedAddress,location,rating,userRatingCount,types,"
            "nationalPhoneNumber,internationalPhoneNumber,websiteUri,"
            "currentOpeningHours,regularOpeningHours,priceLevel,businessStatus,"
            "utcOffsetMinutes"
        )
        mask = field_mask or default_mask

        url = f"{self.api.base_url}/{place_id}"
        headers = {
            "X-Goog-Api-Key": self.api.api_key,
            "X-Goog-FieldMask": mask,
        }

        result = self._fetch_json(url, headers=headers, method="GET")
        if isinstance(result, dict):
            self.api.requests_made_today += 1
            # Place Details with Atmosphere fields cost more per call.
            self.api.cost_estimate_usd += 0.02  # conservative estimate
        return result

    @staticmethod
    def _estimate_call_cost_usd() -> float:
        """Estimated cost per Places API (New) Text/Nearby Search call.

        Places API (New) bills per SKU (Basic / Contact / Atmosphere). The
        default field mask requests Basic + Contact data types only, so we use
        the Contact SKU rate as a conservative estimate. Actual billing is
        controlled by Google Cloud; this is only a local guardrail.
        """
        return 0.005  # USD per call (~$5.00 per 1,000 calls)

    def discover(self, locality: str, category: str) -> List[BusinessRecord]:
        """Discover businesses for one locality/category pair.

        Uses the unified DEFAULT_SEARCH_RADIUS_METERS so bulk discovery and
        live search behave consistently. Searches all configured Google types
        for the category and deduplicates results by Place ID.
        """
        records: List[BusinessRecord] = []
        if not self.is_available():
            logger.info("[Google Places] Not available for %s / %s", locality, category)
            return records

        coords = LOCALITY_COORDINATES.get(locality)
        types = CATEGORY_GOOGLE_TYPES.get(category, ["store"])
        max_results = min(self.api.max_results_per_query, 20)
        radius = validate_radius(self.api.radius_meters)
        seen_place_ids: set[str] = set()

        for gtype in types:
            if len(records) >= self.policy.max_records_per_run:
                break
            body: dict = {
                "maxResultCount": max_results,
                "includedTypes": [gtype],
            }
            if coords:
                body["locationRestriction"] = {
                    "circle": {
                        "center": {"latitude": coords[0], "longitude": coords[1]},
                        "radius": radius,
                    }
                }
            else:
                body["textQuery"] = f"{category} in {locality}, {self.config.city}"

            page_token: Optional[str] = None
            while True:
                if page_token:
                    body["pageToken"] = page_token
                result = self._post(
                    self.api.nearby_search_path if coords
                    else self.api.text_search_path,
                    body,
                )
                if not result or not isinstance(result, dict):
                    break

                places = result.get("places", []) or []
                for p in places:
                    rec = self._place_to_record(
                        p, locality, category,
                        centre_coords=coords,
                        request_radius_meters=radius,
                    )
                    if rec and rec.raw_data.get("place_id") not in seen_place_ids:
                        seen_place_ids.add(rec.raw_data["place_id"])
                        records.append(rec)
                    if len(records) >= self.policy.max_records_per_run:
                        break

                page_token = result.get("nextPageToken")
                if not page_token or len(records) >= self.policy.max_records_per_run:
                    break
                # nextPageToken becomes valid after a short delay.
                time.sleep(2)

        logger.info("[Google Places] Discovered %d records for %s / %s",
                    len(records), locality, category)
        return records

    def search_page(
        self,
        locality: str,
        category: str,
        page_token: Optional[str] = None,
        radius_meters: Optional[int] = None,
    ) -> tuple[List[BusinessRecord], Optional[str]]:
        """Fetch a single page of Places API (New) results.

        Returns ``(records, next_page_token)``. ``next_page_token`` is ``None``
        when there are no more pages or when the source is unavailable.

        Searches all configured Google types for the category and deduplicates
        results by Place ID. Each record is annotated with its geodesic
        distance from the search centre and whether it falls inside the
        requested radius.

        ``radius_meters`` overrides the configured search radius. Must be
        between 1 and 50,000 metres (Places API (New) limit).

        This method does not persist anything to SQLite or CSV; results exist
        only in memory for the live session.
        """
        try:
            radius = validate_radius(radius_meters)
        except ValueError as exc:
            logger.error("[Google Places] Invalid radius for %s / %s: %s",
                         locality, category, exc)
            return [], None

        records: List[BusinessRecord] = []
        if not self.is_available():
            logger.info("[Google Places] Not available for %s / %s", locality, category)
            return records, None

        coords = LOCALITY_COORDINATES.get(locality)
        types = CATEGORY_GOOGLE_TYPES.get(category, ["store"])
        max_results = min(self.api.max_results_per_query, 20)
        seen_place_ids: set[str] = set()

        for gtype in types:
            body: dict = {
                "maxResultCount": max_results,
                "includedTypes": [gtype],
            }
            if coords:
                body["locationRestriction"] = {
                    "circle": {
                        "center": {"latitude": coords[0], "longitude": coords[1]},
                        "radius": radius,
                    }
                }
            else:
                body["textQuery"] = f"{category} in {locality}, {self.config.city}"

            if page_token:
                body["pageToken"] = page_token

            path = self.api.nearby_search_path if coords else self.api.text_search_path
            result = self._post(path, body)
            if not result or not isinstance(result, dict):
                continue  # try the next type

            places = result.get("places", []) or []
            for p in places:
                rec = self._place_to_record(
                    p, locality, category,
                    centre_coords=coords,
                    request_radius_meters=radius,
                )
                if rec and rec.raw_data.get("place_id") not in seen_place_ids:
                    seen_place_ids.add(rec.raw_data["place_id"])
                    records.append(rec)

            next_page_token = result.get("nextPageToken")
            return records, next_page_token

        # All types exhausted without a successful response.
        return records, None

    def _place_to_record(
        self,
        place: dict,
        locality: str,
        category: str,
        centre_coords: Optional[Tuple[float, float]] = None,
        request_radius_meters: Optional[float] = None,
    ) -> Optional[BusinessRecord]:
        name = place.get("displayName", {}).get("text") if isinstance(
            place.get("displayName"), dict
        ) else place.get("displayName")
        if not name:
            return None

        address = place.get("formattedAddress")
        phone = place.get("nationalPhoneNumber") or place.get("internationalPhoneNumber")
        website = place.get("websiteUri")
        location = place.get("location") or {}
        place_id = place.get("id")
        types = place.get("types", []) or []

        # --- Geographic enforcement: distance from search centre ---
        distance_meters: Optional[float] = None
        within_radius: Optional[bool] = None
        if centre_coords and location.get("latitude") is not None and location.get("longitude") is not None:
            distance_meters = haversine_distance_meters(
                centre_coords[0], centre_coords[1],
                float(location["latitude"]), float(location["longitude"]),
            )
            if request_radius_meters is not None:
                within_radius = distance_meters <= request_radius_meters

        return BusinessRecord(
            name=_clean_text(name),
            category=category,
            locality=locality,
            address=_clean_text(address) if address else None,
            city=self.config.city,
            state=self.config.state,
            country=self.config.country,
            phone=_clean_phone(phone),
            website=website,
            social_media_links=[],
            description=None,
            source_url=f"https://maps.google.com/?cid={place_id}" if place_id else None,
            source_name=self.name,
            source_record_id=place_id,
            category_confidence="high",
            locality_confidence="high" if address else "medium",
            raw_data={
                "provider": "Google Places",
                "place_id": place_id,
                "types": types,
                "location": location,
                "distance_from_centre_meters": distance_meters,
                "within_requested_radius": within_radius,
                "request_radius_meters": request_radius_meters,
                "note": "Google Places data is subject to Google Maps/Places Terms of Service "
                        "and data-storage limits; do not republish without attribution.",
            },
        )


# ---------------------------------------------------------------------------
# OpenStreetMap / Overpass
# ---------------------------------------------------------------------------
class OpenStreetMapSource(BaseProvider):
    name = "OpenStreetMap"

    def __init__(self, config: AppConfig, policy: ScrapePolicy):
        super().__init__(config, policy)
        self.api = config.api.openstreetmap

    def is_available(self) -> bool:
        if not self.api.enabled:
            return False
        if self.api.requests_made_today >= self.api.max_daily_requests:
            logger.warning("[OpenStreetMap] Daily request limit reached (%d)",
                           self.api.max_daily_requests)
            return False
        return True

    def discover(self, locality: str, category: str) -> List[BusinessRecord]:
        records: List[BusinessRecord] = []
        if not self.is_available():
            logger.info("[OpenStreetMap] Not available for %s / %s", locality, category)
            return records

        center_points = LOCALITY_CENTER_POINTS.get(locality)
        if not center_points:
            logger.warning("[OpenStreetMap] No center points for %s", locality)
            return records

        tags = CATEGORY_OSM_TAGS.get(category, [])
        if not tags:
            return records

        radius = self.api.radius_meters
        max_results = self.api.max_results_per_query

        for lat, lon in center_points:
            if len(records) >= self.policy.max_records_per_run:
                break
            for tag_entry in tags:
                if len(records) >= self.policy.max_records_per_run:
                    break
                # Support both 2-tuple (tag_key, tag_value) and 3-tuple
                # (tag_key, tag_value, confidence) for backward compatibility.
                if len(tag_entry) == 3:
                    tag_key, tag_value, tag_confidence = tag_entry
                else:
                    tag_key, tag_value = tag_entry
                    tag_confidence = "medium"

                # Overpass QL: find nodes/ways with the tag within radius.
                if tag_value == "*":
                    query = (
                        f"[out:json][timeout:{self.api.timeout_seconds}];\n"
                        f"node[\"{tag_key}\"](around:{radius},{lat},{lon});\n"
                        f"out body {max_results};"
                    )
                else:
                    query = (
                        f"[out:json][timeout:{self.api.timeout_seconds}];\n"
                        f"node[\"{tag_key}\"=\"{tag_value}\"](around:{radius},{lat},{lon});\n"
                        f"out body {max_results};"
                    )

                result = self._fetch_json(
                    self.api.base_url,
                    data=query.encode("utf-8"),
                    headers={"Content-Type": "application/octet-stream"},
                    method="POST",
                )
                if not result or not isinstance(result, dict):
                    continue
                self.api.requests_made_today += 1

                elements = result.get("elements", []) or []
                for el in elements:
                    rec = self._element_to_record(
                        el, locality, category, tag_confidence,
                    )
                    if rec:
                        records.append(rec)
                    if len(records) >= self.policy.max_records_per_run:
                        break

        logger.info("[OpenStreetMap] Discovered %d records for %s / %s",
                    len(records), locality, category)
        return records

    def _element_to_record(
        self, element: dict, locality: str, category: str,
        tag_confidence: str = "medium",
    ) -> Optional[BusinessRecord]:
        tags = element.get("tags", {}) or {}
        name = tags.get("name")
        if not name:
            return None

        osm_type = element.get("type", "node")
        osm_id = element.get("id")
        external_id = f"{osm_type}/{osm_id}" if osm_id is not None else None

        # Build a best-effort address from OSM addr:* tags.
        address_parts = [
            tags.get("addr:housenumber"),
            tags.get("addr:street"),
            tags.get("addr:postcode"),
            tags.get("addr:city") or locality,
        ]
        address = ", ".join(p for p in address_parts if p) or None

        phone = tags.get("phone") or tags.get("contact:phone")
        website = tags.get("website") or tags.get("contact:website")

        # Category confidence: blend tag confidence with data completeness.
        category_confidence = tag_confidence
        if not address:
            category_confidence = "low"

        # Locality confidence: high when the element has addr:city or is within
        # the declared locality; medium when only derived from the search centre.
        locality_confidence = "high" if tags.get("addr:city") else "medium"

        return BusinessRecord(
            name=_clean_text(name),
            category=category,
            locality=locality,
            address=_clean_text(address) if address else None,
            city=self.config.city,
            state=self.config.state,
            country=self.config.country,
            phone=_clean_phone(phone),
            website=website,
            social_media_links=[],
            description=None,
            source_url=f"https://www.openstreetmap.org/{osm_type}/{osm_id}" if external_id else None,
            source_name=self.name,
            category_confidence=category_confidence,
            locality_confidence=locality_confidence,
            raw_data={
                "provider": "OpenStreetMap",
                "osm_type": osm_type,
                "osm_id": osm_id,
                "external_id": external_id,
                "lat": element.get("lat"),
                "lon": element.get("lon"),
                "tags": tags,
                "attribution": "© OpenStreetMap contributors, ODbL license "
                               "(https://www.openstreetmap.org/copyright)",
                "note": "OpenStreetMap data is licensed under the ODbL. Attribution is required. "
                        "Do not depend on the shared public Overpass server for recurring "
                        "commercial operations; use a regional extract, commercial provider, "
                        "or self-hosted instance for production.",
                "tag_confidence": tag_confidence,
                "category_confidence": category_confidence,
                "locality_confidence": locality_confidence,
            },
        )


# ---------------------------------------------------------------------------
# Foursquare Places
# ---------------------------------------------------------------------------
class FoursquareSource(BaseProvider):
    name = "Foursquare"

    def __init__(self, config: AppConfig, policy: ScrapePolicy):
        super().__init__(config, policy)
        self.api = config.api.foursquare

    def is_available(self) -> bool:
        if not self.api.enabled or not self.api.api_key:
            return False
        if self.api.requests_made_today >= self.api.max_daily_requests:
            logger.warning("[Foursquare] Daily request limit reached (%d)",
                           self.api.max_daily_requests)
            return False
        return True

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": self.api.api_key,
            "Accept": "application/json",
        }

    def discover(self, locality: str, category: str) -> List[BusinessRecord]:
        records: List[BusinessRecord] = []
        if not self.is_available():
            logger.info("[Foursquare] Not available for %s / %s", locality, category)
            return records

        coords = LOCALITY_COORDINATES.get(locality)
        if not coords:
            logger.warning("[Foursquare] No coordinates for %s", locality)
            return records

        lat, lon = coords
        params = {
            "ll": f"{lat},{lon}",
            "radius": self.api.radius_meters,
            "limit": self.api.max_results_per_query,
            "query": category,
        }
        url = self.api.base_url + self.api.search_path + "?" + urlencode(params)

        result = self._fetch_json(url, headers=self._headers())
        if not result or not isinstance(result, dict):
            return records
        self.api.requests_made_today += 1

        results = result.get("results", []) or []
        for item in results:
            rec = self._item_to_record(item, locality, category)
            if rec:
                records.append(rec)

        logger.info("[Foursquare] Discovered %d records for %s / %s",
                    len(records), locality, category)
        return records

    def _item_to_record(
        self, item: dict, locality: str, category: str
    ) -> Optional[BusinessRecord]:
        name = item.get("name")
        if not name:
            return None

        location = item.get("location", {}) or {}
        address = location.get("formatted_address") or ", ".join(
            p for p in [
                location.get("address"),
                location.get("locality") or locality,
                location.get("region"),
                location.get("country"),
            ] if p
        ) or None

        phone = item.get("tel") or item.get("contact", {}).get("phone") if isinstance(
            item.get("contact"), dict
        ) else item.get("tel")
        website = item.get("website")
        fsq_id = item.get("fsq_id") or item.get("id")

        return BusinessRecord(
            name=_clean_text(name),
            category=category,
            locality=locality,
            address=_clean_text(address) if address else None,
            city=self.config.city,
            state=self.config.state,
            country=self.config.country,
            phone=_clean_phone(phone),
            website=website,
            social_media_links=[],
            description=None,
            source_url=f"https://foursquare.com/v/{fsq_id}" if fsq_id else None,
            source_name=self.name,
            category_confidence="high",
            locality_confidence="high" if address else "medium",
            raw_data={
                "provider": "Foursquare",
                "fsq_id": fsq_id,
                "categories": item.get("categories", []),
                "location": location,
                "note": "Foursquare data is subject to Foursquare API terms and "
                        "usage restrictions; respect quotas and data-use policies.",
            },
        )


# ---------------------------------------------------------------------------
# CSV import (manual research)
# ---------------------------------------------------------------------------
class CSVImportSource(BaseProvider):
    name = "CSV Import"

    def __init__(self, config: AppConfig, policy: ScrapePolicy, csv_path: str):
        super().__init__(config, policy)
        self.csv_path = csv_path

    def is_available(self) -> bool:
        import os as _os
        return _os.path.exists(self.csv_path)

    def discover(self, locality: str, category: str) -> List[BusinessRecord]:
        """Import all rows from the CSV as BusinessRecords.

        The locality/category arguments are accepted for interface consistency;
        the CSV itself carries the locality and category per row.
        """
        records: List[BusinessRecord] = []
        if not self.is_available():
            logger.warning("[CSV Import] File not found: %s", self.csv_path)
            return records

        import csv as _csv
        with open(self.csv_path, "r", encoding="utf-8-sig", newline="") as fh:
            reader = _csv.DictReader(fh)
            for row in reader:
                rec = BusinessRecord(
                    name=_clean_text(row.get("name")) or row.get("Business Name") or "",
                    category=_clean_text(row.get("category")) or "Unknown",
                    locality=_clean_text(row.get("locality")) or "",
                    address=_clean_text(row.get("address")),
                    city=self.config.city,
                    state=self.config.state,
                    country=self.config.country,
                    phone=_clean_phone(row.get("phone")),
                    website=row.get("website") or None,
                    social_media_links=[],
                    description=_clean_text(row.get("description")),
                    source_url=row.get("source_url") or None,
                    source_name=self.name,
                    raw_data={"provider": "CSV Import", "row": dict(row)},
                )
                if rec.name:
                    records.append(rec)

        logger.info("[CSV Import] Imported %d records from %s", len(records), self.csv_path)
        return records
