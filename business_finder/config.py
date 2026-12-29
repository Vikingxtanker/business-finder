"""
Configuration for the Local Business Opportunity Finder (Phase 1).

All discovery parameters are centralized here so the locality and business
category sets are configurable without touching the scraper/storage logic.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

# ---------------------------------------------------------------------------
# Geographic scope (configurable)
# ---------------------------------------------------------------------------
DEFAULT_LOCALITIES: List[str] = [
    "Pimple Gurav",
    "Pimple Saudagar",
    "Sangvi",
    "Dapodi",
    "Aundh",
]
DEFAULT_CITY: str = "Pune"
DEFAULT_STATE: str = "Maharashtra"
DEFAULT_COUNTRY: str = "India"

# ---------------------------------------------------------------------------
# Business categories (configurable). Not restricted to healthcare.
# ---------------------------------------------------------------------------
DEFAULT_CATEGORIES: List[str] = [
    "Retail shops",
    "Grocery stores",
    "Restaurants and cafes",
    "Bakeries",
    "Clothing stores",
    "Electronics shops",
    "Furniture stores",
    "Hardware stores",
    "Automobile garages",
    "Salons and beauty parlours",
    "Gyms",
    "Coaching classes",
    "Real estate agencies",
    "Repair services",
    "Professional services",
]

# ---------------------------------------------------------------------------
# Scraping / crawling policy (respect ToS, robots, rate limits)
# ---------------------------------------------------------------------------
@dataclass
class ScrapePolicy:
    # Be conservative: one request at a time with a delay between requests.
    download_delay: float = 2.0          # seconds between requests to the same host
    max_concurrent: int = 1              # sequential fetching only (polite)
    timeout_seconds: int = 30            # per-request timeout
    max_retries: int = 2                 # retry count on transient failures
    robots_txt_obey: bool = True         # respect robots.txt where discoverable
    user_agent: str = (
        "LocalBusinessOpportunityFinder/1.0 "
        "(educational discovery project; contact via repository)"
    )
    respect_noindex: bool = True
    # Stop early guards so a test run stays bounded.
    max_pages_per_source: int = 5
    max_records_per_run: int = 50


# ---------------------------------------------------------------------------
# API provider configuration (additive - Phase 2)
# ---------------------------------------------------------------------------

# Default search radius used by both live search and bulk discovery.
# 800 m balances locality precision with result coverage for dense areas.
DEFAULT_SEARCH_RADIUS_METERS: int = 800

# Maximum radius permitted by the Places API (New) Nearby Search.
MAX_SEARCH_RADIUS_METERS: int = 50000


@dataclass
class GooglePlacesConfig:
    """Configuration for the Google Places API (New) provider."""

    api_key: Optional[str] = None
    enabled: bool = False
    base_url: str = "https://places.googleapis.com/v1/places"
    # Places API (New) uses colon-prefixed custom method paths:
    #   POST https://places.googleapis.com/v1/places:searchText
    #   POST https://places.googleapis.com/v1/places:searchNearby
    text_search_path: str = ":searchText"
    nearby_search_path: str = ":searchNearby"
    radius_meters: int = DEFAULT_SEARCH_RADIUS_METERS
    max_results_per_query: int = 20
    max_daily_requests: int = 50            # spending/request guard
    max_daily_cost_usd: float = 5.0         # spending guard (USD)
    # Field mask limits the response to Basic + Contact data types to control
    # Places API (New) pricing. Atmosphere fields (priceLevel, rating, etc.)
    # cost more and are omitted by default.
    field_mask: str = (
        "places.id,places.displayName,places.formattedAddress,"
        "places.location,places.types,places.websiteUri,"
        "places.nationalPhoneNumber,places.internationalPhoneNumber"
    )
    requests_made_today: int = 0
    cost_estimate_usd: float = 0.0


@dataclass
class FoursquareConfig:
    """Configuration for the Foursquare Places provider."""

    api_key: Optional[str] = None
    enabled: bool = False
    base_url: str = "https://api.foursquare.com/v3/places"
    search_path: str = "/search"
    radius_meters: int = 2000
    max_results_per_query: int = 20
    max_daily_requests: int = 50
    requests_made_today: int = 0


@dataclass
class OpenStreetMapConfig:
    """Configuration for the OpenStreetMap / Overpass provider."""

    enabled: bool = True
    base_url: str = "https://overpass-api.de/api/interpreter"
    radius_meters: int = 2000
    max_results_per_query: int = 20
    timeout_seconds: int = 30
    max_daily_requests: int = 50
    requests_made_today: int = 0
    respect_odbl: bool = True


@dataclass
class APIConfig:
    google_places: GooglePlacesConfig = field(default_factory=GooglePlacesConfig)
    foursquare: FoursquareConfig = field(default_factory=FoursquareConfig)
    openstreetmap: OpenStreetMapConfig = field(default_factory=OpenStreetMapConfig)


def load_env(path: str = ".env") -> dict:
    """Load KEY=VALUE lines from a .env file into os.environ (if not already set).

    Never overwrites an existing environment variable. Returns the keys read.
    """
    loaded: dict = {}
    if not os.path.exists(path):
        return loaded
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value
            loaded[key] = value
    return loaded


@dataclass
class AppConfig:
    localities: List[str] = field(default_factory=lambda: list(DEFAULT_LOCALITIES))
    city: str = DEFAULT_CITY
    state: str = DEFAULT_STATE
    country: str = DEFAULT_COUNTRY
    categories: List[str] = field(default_factory=lambda: list(DEFAULT_CATEGORIES))
    policy: ScrapePolicy = field(default_factory=ScrapePolicy)
    api: APIConfig = field(default_factory=APIConfig)

    @classmethod
    def from_env(cls, env_path: str = ".env") -> "AppConfig":
        """Build config, loading provider API keys from .env / environment."""
        load_env(env_path)
        return cls(
            api=APIConfig(
                google_places=GooglePlacesConfig(
                    api_key=os.environ.get("GOOGLE_PLACES_API_KEY"),
                    enabled=bool(os.environ.get("GOOGLE_PLACES_API_KEY")),
                ),
                foursquare=FoursquareConfig(
                    api_key=os.environ.get("FOURSQUARE_API_KEY"),
                    enabled=bool(os.environ.get("FOURSQUARE_API_KEY")),
                ),
            )
        )

    @property
    def region_query(self) -> str:
        """Human-readable region string used when building source queries."""
        return f"{self.city}, {self.state}, {self.country}"


# Locality coordinates (approximate, for radius-based searches).
# These are centre-points; radius searches are approximate and should be
# verified against the actual area of interest.
#
# Coordinate verification notes (Phase 2.4.3):
#   * Previous coordinates were significantly offset north/east of the actual
#     localities, causing searches to return businesses from Bhosari/MIDC and
#     Pimpri Colony instead of the requested residential localities.
#   * Proposed coordinates are based on OpenStreetMap place nodes and general
#     geographic knowledge of the Pimpri-Chinchwad / Pune area. They are
#     reference points, not confirmed administrative boundaries.
#   * Sangvi has ambiguity between Old Sangvi (near Pimple Gurav/Dapodi) and
#     Sangvi proper (closer to Aundh). The coordinate below targets Sangvi
#     proper; Old Sangvi results may still appear due to proximity.
LOCALITY_COORDINATES: dict[str, Tuple[float, float]] = {
    "Pimple Gurav": (18.5893, 73.8128),
    "Pimple Saudagar": (18.5980, 73.7980),
    "Sangvi": (18.5936, 73.8283),
    "Dapodi": (18.5788, 73.8263),
    "Aundh": (18.5682, 73.8106),
}

# Multiple centre points per locality to improve geographic coverage of
# locality boundaries. The first point is the primary centre; additional
# points are spaced ~500-800m apart to cover the wider locality area without
# excessive overlap between neighbouring localities. Radius searches are run
# from each point; results are deduplicated by Place ID.
# Offsets are in degrees latitude/longitude (~0.005 deg ≈ 550 m at this latitude).
LOCALITY_CENTER_POINTS: dict[str, List[Tuple[float, float]]] = {
    "Pimple Gurav": [
        (18.5893, 73.8128),   # centre (corrected Phase 2.4.3)
        (18.5950, 73.8128),   # north (~600 m)
        (18.5835, 73.8128),   # south (~600 m)
        (18.5893, 73.8190),   # east (~600 m)
        (18.5893, 73.8065),   # west (~600 m)
    ],
    "Pimple Saudagar": [
        (18.5980, 73.7980),   # centre (corrected Phase 2.4.3)
        (18.6040, 73.7980),   # north (~600 m)
        (18.5920, 73.7980),   # south (~600 m)
        (18.5980, 73.8045),   # east (~600 m)
        (18.5980, 73.7915),   # west (~600 m)
    ],
    "Sangvi": [
        (18.5936, 73.8283),   # centre
        (18.5995, 73.8283),   # north (~600 m)
        (18.5875, 73.8283),   # south (~600 m)
        (18.5936, 73.8345),   # east (~600 m)
        (18.5936, 73.8220),   # west (~600 m)
    ],
    "Dapodi": [
        (18.5788, 73.8263),   # centre (corrected Phase 2.4.3)
        (18.5845, 73.8263),   # north (~600 m)
        (18.5730, 73.8263),   # south (~600 m)
        (18.5788, 73.8325),   # east (~600 m)
        (18.5788, 73.8200),   # west (~600 m)
    ],
    "Aundh": [
        (18.5682, 73.8106),   # centre
        (18.5740, 73.8106),   # north (~600 m)
        (18.5625, 73.8106),   # south (~600 m)
        (18.5682, 73.8170),   # east (~600 m)
        (18.5682, 73.8040),   # west (~600 m)
    ],
}


# Category -> Google Places (New) type mapping.
# Google Places uses specific type strings; we map our friendly categories to
# the closest matching types. Multiple types can be queried per category.
CATEGORY_GOOGLE_TYPES: dict[str, List[str]] = {
    "Retail shops": ["store"],
    "Grocery stores": ["grocery_or_supermarket", "convenience_store"],
    "Restaurants and cafes": ["restaurant", "cafe", "bakery"],
    "Bakeries": ["bakery"],
    "Clothing stores": ["clothing_store", "shoe_store"],
    "Electronics shops": ["electronics_store"],
    "Furniture stores": ["furniture_store"],
    "Hardware stores": ["hardware_store"],
    "Automobile garages": ["car_repair", "car_dealer"],
    "Salons and beauty parlours": ["beauty_salon", "spa"],
    "Gyms": ["gym"],
    "Coaching classes": ["school", "tutoring_center"],
    "Real estate agencies": ["real_estate_agency"],
    "Repair services": ["store", "car_repair"],
    "Professional services": ["store"],
}


# Category -> OpenStreetMap tag mapping.
# Each entry is a list of (tag_key, tag_value) Overpass queries.
#
# Mappings are deliberately specific to avoid cross-classification:
#   * "shop=*" is NOT used for Retail shops (it would catch groceries, etc.)
#   * Each category lists the most relevant OSM tags only.
#   * Overlaps between categories (e.g. shop=convenience appearing in both
#     Grocery stores and Retail shops) are acceptable and resolved by the
#     dedup key (name + address + phone), but we keep them minimal.
#
# A "confidence" hint accompanies each tag: high = tag strongly implies the
# category, medium = tag is suggestive but not definitive.
# Format: (tag_key, tag_value, confidence)
# confidence: "high" | "medium"
CATEGORY_OSM_TAGS: dict[str, List[Tuple[str, str, str]]] = {
    "Retail shops": [
        ("shop", "department_store", "high"),
        ("shop", "variety_store", "high"),
        ("shop", "general", "medium"),
        ("shop", "mall", "medium"),
    ],
    "Grocery stores": [
        ("shop", "supermarket", "high"),
        ("shop", "groceries", "high"),
        ("shop", "convenience", "medium"),
        ("shop", "dairy", "medium"),
    ],
    "Restaurants and cafes": [
        ("amenity", "restaurant", "high"),
        ("amenity", "cafe", "high"),
        ("amenity", "fast_food", "medium"),
        ("amenity", "food_court", "medium"),
    ],
    "Bakeries": [
        ("shop", "bakery", "high"),
    ],
    "Clothing stores": [
        ("shop", "clothes", "high"),
        ("shop", "shoes", "high"),
        ("shop", "boutique", "medium"),
        # shop=tailor deliberately EXCLUDED -> see Repair services
    ],
    "Electronics shops": [
        ("shop", "electronics", "high"),
        ("shop", "computer", "medium"),
        ("shop", "mobile_phone", "medium"),
    ],
    "Furniture stores": [
        ("shop", "furniture", "high"),
    ],
    "Hardware stores": [
        ("shop", "hardware", "high"),
        ("shop", "doityourself", "medium"),
    ],
    "Automobile garages": [
        ("amenity", "car_repair", "high"),
        ("shop", "car_repair", "high"),
        ("amenity", "car_wash", "medium"),
        # amenity=fuel (petrol station) deliberately EXCLUDED
    ],
    "Salons and beauty parlours": [
        ("amenity", "beauty_salon", "high"),
        ("shop", "beauty", "high"),
        ("amenity", "hairdresser", "medium"),
        # amenity=spa deliberately EXCLUDED -> separate category concept
    ],
    "Gyms": [
        ("leisure", "gym", "high"),
        ("leisure", "fitness_centre", "high"),
    ],
    "Coaching classes": [
        ("amenity", "training", "medium"),
        ("amenity", "language_school", "medium"),
        # amenity=school deliberately EXCLUDED (too broad, includes colleges)
        # amenity=college deliberately EXCLUDED -> higher education
    ],
    "Real estate agencies": [
        ("amenity", "real_estate_agency", "high"),
    ],
    "Repair services": [
        ("shop", "repair", "high"),
        ("shop", "watch_repair", "medium"),
        ("shop", "cell_phone_repair", "medium"),
        ("shop", "tailor", "medium"),   # tailors -> repair/alteration service
        # amenity=fuel (petrol station) deliberately EXCLUDED
    ],
    "Professional services": [
        ("office", "company", "medium"),
        ("office", "consulting", "medium"),
        ("office", "accountant", "medium"),
        ("office", "lawyer", "medium"),
        ("office", "architect", "medium"),
        ("office", "estate_agent", "medium"),
        # office=* (all offices) deliberately NOT used
    ],
}
