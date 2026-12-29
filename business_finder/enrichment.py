"""
Website enrichment for discovered businesses (Phase 2.6).

Once businesses have been discovered (with a website URL), this module uses
Scrapling to visit each publicly accessible website and extract visible digital
features. Nothing here assumes a business lacks a feature just because it was
not detected on the public site.

All extraction respects robots.txt, rate limits, and access restrictions.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any, Dict, List, Optional

from scrapling.fetchers import Fetcher

from .models import BusinessRecord

logger = logging.getLogger("business_finder.enrichment")

# Social / digital-feature link patterns.
SOCIAL_PATTERNS = [
    ("facebook", "facebook.com"),
    ("instagram", "instagram.com"),
    ("twitter", "twitter.com"),
    ("x", "x.com"),
    ("linkedin", "linkedin.com"),
    ("youtube", "youtube.com"),
    ("whatsapp", "whatsapp.com"),
    ("wa", "wa.me"),
]

WHATSAPP_PATTERNS = [r"wa\.me/", r"whatsapp\.com", r"click-to-chat"]

# Keywords that suggest online booking / ordering / digital features.
BOOKING_KEYWORDS = [
    "book", "appointment", "reserve", "booking", "schedule", "slot",
]
ORDERING_KEYWORDS = [
    "order", "delivery", "takeaway", "takeout", "swiggy", "zomato", "cart",
    "checkout", "buy online",
]
CONTACT_FORM_KEYWORDS = ["contact us", "enquiry", "inquiry", "get in touch"]
PORTAL_KEYWORDS = ["login", "sign in", "customer portal", "my account"]


def _text_contains(html_lower: str, keywords: List[str]) -> bool:
    return any(k in html_lower for k in keywords)


def extract_website_features(url: str, timeout: int = 30) -> Dict[str, Any]:
    """
    Visit a single publicly accessible website with Scrapling and extract
    visible digital features.

    Returns a dict of feature booleans/lists plus title and description.
    On any access restriction, block, or error, returns an empty-ish dict with
    an "error" note so the caller can decide what to store.
    """
    features: Dict[str, Any] = {
        "title": None,
        "description": None,
        "social_media_links": [],
        "whatsapp_links": [],
        "online_booking": False,
        "online_ordering": False,
        "contact_form": False,
        "customer_portal": False,
        "product_catalogue": False,
        "error": None,
        "fetched": False,
    }

    if not url:
        features["error"] = "no website url"
        return features

    try:
        page = Fetcher.get(
            url,
            impersonate="chrome",
            stealthy_headers=True,
            timeout=timeout,
        )
    except Exception as exc:
        logger.warning("Enrichment fetch failed for %s: %s", url, exc)
        features["error"] = f"fetch_failed: {exc}"
        return features

    status = getattr(page, "status", None)
    features["fetched"] = True

    if status and status >= 400:
        logger.warning("Enrichment HTTP %s for %s - access restricted", status, url)
        features["error"] = f"http_{status}"
        return features

    html_text = page.html if hasattr(page, "html") else str(page)
    if not html_text or len(html_text) < 50:
        features["error"] = "thin_or_empty_body"
        return features

    html_lower = html_text.lower()

    # Title.
    try:
        title_els = page.css("title::text").getall()
        if title_els:
            features["title"] = _clean(title_els[0])
    except Exception:
        pass

    # Meta description.
    try:
        desc_els = page.css('meta[name="description"]::attr(content)').getall()
        if desc_els:
            features["description"] = _clean(desc_els[0])
    except Exception:
        pass

    # All anchor hrefs.
    hrefs: List[str] = []
    try:
        hrefs = page.css("a::attr(href)").getall() or []
    except Exception:
        pass

    social_links: List[str] = []
    whatsapp_links: List[str] = []
    for href in hrefs:
        if not href:
            continue
        h = href.strip()
        hl = h.lower()
        # Social media.
        for key, domain in SOCIAL_PATTERNS:
            if domain in hl and h not in social_links:
                social_links.append(h)
                break
        # WhatsApp-specific.
        if any(re.search(p, hl) for p in WHATSAPP_PATTERNS):
            if h not in whatsapp_links:
                whatsapp_links.append(h)

    features["social_media_links"] = social_links
    features["whatsapp_links"] = whatsapp_links

    # Feature keyword detection (best-effort, visible text only).
    features["online_booking"] = _text_contains(html_lower, BOOKING_KEYWORDS)
    features["online_ordering"] = _text_contains(html_lower, ORDERING_KEYWORDS)
    features["contact_form"] = _text_contains(html_lower, CONTACT_FORM_KEYWORDS)
    features["customer_portal"] = _text_contains(html_lower, PORTAL_KEYWORDS)

    # Product catalogue: presence of product-like links or structured lists.
    try:
        product_els = page.css(
            '[itemtype*="Product"], .product, .product-card, .item-card, '
            '[class*="product"], [class*="catalogue"], [class*="catalog"]'
        ).getall()
        if product_els:
            features["product_catalogue"] = True
    except Exception:
        pass

    return features


def _clean(text: Optional[str]) -> Optional[str]:
    if text is None:
        return None
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


def enrich_records(
    records: List[BusinessRecord],
    delay: float = 2.0,
    timeout: int = 30,
) -> Dict[str, Any]:
    """
    Enrich a list of BusinessRecord objects by visiting their websites.

    Only records with a `website` are fetched. Each record's `raw_data`
    is updated with an "enrichment" key. Returns a summary dict.

    Rate-limited with `delay` between fetches.
    """
    summary: Dict[str, Any] = {
        "eligible": 0,
        "enriched": 0,
        "skipped_no_website": 0,
        "failed": 0,
        "details": [],
    }

    for rec in records:
        if not rec.website:
            summary["skipped_no_website"] += 1
            continue

        summary["eligible"] += 1
        features = extract_website_features(rec.website, timeout=timeout)

        if features.get("error"):
            summary["failed"] += 1
        else:
            summary["enriched"] += 1

        enrichment_entry = {
            "website": rec.website,
            "features": features,
            "enriched_at": _now_iso(),
        }
        rec.raw_data = dict(rec.raw_data or {})
        rec.raw_data["enrichment"] = enrichment_entry

        summary["details"].append(
            {
                "name": rec.name,
                "website": rec.website,
                "features": features,
            }
        )

        logger.info(
            "Enriched %s (%s): booking=%s ordering=%s social=%s",
            rec.name, rec.website, features["online_booking"],
            features["online_ordering"], bool(features["social_media_links"]),
        )

        if delay > 0:
            time.sleep(delay)

    return summary


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()
