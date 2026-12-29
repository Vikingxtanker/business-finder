"""
Record validation and website availability checks (Phase 2.1).

Provides:
  - validate_record(): computes validation_status, missing_fields, confidence
  - check_website_availability(): probes a website URL with Scrapling and
    reports accessibility without extracting content
  - apply_quality(): runs validation on a list of records
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

from scrapling.fetchers import Fetcher

from .models import BusinessRecord

logger = logging.getLogger("business_finder.validation")

# Fields considered semantically important for a business lead.
IMPORTANT_FIELDS = ["name", "category", "locality", "address", "phone", "website"]


def validate_record(record: BusinessRecord) -> BusinessRecord:
    """
    Validate a single BusinessRecord in place and return it.

    Sets:
      * validation_status: "valid" | "warning" | "invalid"
      * missing_fields: list of important fields that are absent
    """
    missing = record.missing_field_report()
    record.missing_fields = missing

    # Invalid: no name or no category (core identity missing).
    if not record.name or not record.category:
        record.validation_status = "invalid"
    # Warning: missing contact or location detail but has identity.
    elif missing:
        record.validation_status = "warning"
    else:
        record.validation_status = "valid"

    return record


def check_website_availability(url: str, timeout: int = 15) -> Optional[bool]:
    """
    Probe whether a website is publicly accessible without extracting content.

    Returns True if the site responds with a non-error status, False if it
    returns an error status, None if the request fails entirely (network,
    block, anti-bot). Does NOT extract page content.
    """
    if not url:
        return None
    try:
        page = Fetcher.get(
            url,
            impersonate="chrome",
            stealthy_headers=True,
            timeout=timeout,
        )
        status = getattr(page, "status", None)
        if status is None:
            return None
        if status >= 400:
            return False
        return True
    except Exception as exc:
        logger.debug("Website availability check failed for %s: %s", url, exc)
        return None


def apply_quality(
    records: List[BusinessRecord],
    check_websites: bool = False,
    website_timeout: int = 15,
    website_delay: float = 1.0,
) -> Dict[str, Any]:
    """
    Apply validation and optional website-availability checks to records.

    Returns a summary dict with counts per validation status, missing-field
    tallies, and website accessibility stats.
    """
    summary: Dict[str, Any] = {
        "valid": 0,
        "warning": 0,
        "invalid": 0,
        "missing_field_tally": {f: 0 for f in IMPORTANT_FIELDS},
        "website_checked": 0,
        "website_accessible": 0,
        "website_inaccessible": 0,
        "website_unknown": 0,
    }

    for record in records:
        validate_record(record)
        summary[record.validation_status] += 1

        for field in record.missing_fields:
            if field in summary["missing_field_tally"]:
                summary["missing_field_tally"][field] += 1

        if check_websites and record.website:
            summary["website_checked"] += 1
            record.website_checked = True
            accessible = check_website_availability(record.website, timeout=website_timeout)
            record.website_accessible = accessible
            if accessible is True:
                summary["website_accessible"] += 1
            elif accessible is False:
                summary["website_inaccessible"] += 1
            else:
                summary["website_unknown"] += 1
            if website_delay > 0:
                import time
                time.sleep(website_delay)

    return summary
