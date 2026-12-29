"""
Overture Maps category mappings (Phase 2.2.5).

Separate category mapping configuration for Overture Maps Places data.
This is kept SEPARATE from CATEGORY_OSM_TAGS (which is for OpenStreetMap
data). Do not merge these two mappings.

Overture uses the Overture Places Categories (OPC) taxonomy with:
- basic_category: ~280 cognitively basic labels (restaurant, cafe, etc.)
- taxonomy.primary: most specific category
- taxonomy.hierarchy: full path from L0 to primary
- taxonomy.alternates: alternative relevant labels

Each mapping entry is a 6-tuple:
    (overture_category_value, source_field, overture_taxonomy_path,
     project_category, mapping_confidence, notes)

source_field: "taxonomy.primary" or "basic_category" — the Overture field
that carries overture_category_value. This is set from actual inspection
of the 2026-12-16.0 release extract for Pune, NOT assumed.

mapping_confidence: "high" = direct semantic match, "medium" = reasonable
                    approximation, "low" = best guess, needs verification

NOTE: These mappings are for OVERTURE data only. Do not merge with
CATEGORY_OSM_TAGS which is for OpenStreetMap data.
"""

from __future__ import annotations

from typing import Dict, List, Tuple

# ---------------------------------------------------------------------------
# Overture category mappings
# ---------------------------------------------------------------------------
# Each entry: (overture_category_value, source_field, overture_taxonomy_path,
#              project_category, mapping_confidence, notes)
#
# Values were verified against the live 2026-12-16.0 Overture Places extract
# for the Pune bounding box. Categories that returned 0 in earlier phases did
# so because the proposed names (e.g. basic_category='bakery') do not exist;
# the specific categories live in taxonomy.primary instead.
# ---------------------------------------------------------------------------

CATEGORY_OVERTURE: Dict[str, List[Tuple[str, str, str, str, str, str]]] = {
    "Retail shops": [
        ("department_store", "taxonomy.primary", "shopping > department_store",
         "Retail shops", "high", "Direct match on taxonomy.primary"),
        ("variety_store", "taxonomy.primary", "shopping > variety_store",
         "Retail shops", "high", "Direct match on taxonomy.primary"),
        ("gift_shop", "taxonomy.primary", "shopping > gift_shop",
         "Retail shops", "medium", "Gift shops are retail"),
        ("florist", "taxonomy.primary", "shopping > florist",
         "Retail shops", "medium", "Florists are retail"),
    ],
    "Grocery stores": [
        ("supermarket", "taxonomy.primary", "shopping > food_and_beverage_store > supermarket",
         "Grocery stores", "high", "Direct match on taxonomy.primary"),
        ("grocery_store", "taxonomy.primary", "shopping > food_and_beverage_store > grocery_store",
         "Grocery stores", "high", "Direct match on taxonomy.primary"),
        ("convenience_store", "basic_category", "shopping > food_and_beverage_store > convenience_store",
         "Grocery stores", "high", "Present in both basic_category and taxonomy.primary"),
        ("specialty_food_store", "taxonomy.primary",
         "shopping > food_and_beverage_store > specialty_food_store",
         "Grocery stores", "medium", "Specialty food stores sell groceries"),
    ],
    "Restaurants and cafes": [
        ("restaurant", "taxonomy.primary", "food_and_drink > restaurant",
         "Restaurants and cafes", "high", "Direct match on taxonomy.primary"),
        ("cafe", "taxonomy.primary", "food_and_drink > casual_eatery > cafe",
         "Restaurants and cafes", "high", "Direct match on taxonomy.primary"),
        ("fast_food_restaurant", "taxonomy.primary",
         "food_and_drink > fast_food_restaurant",
         "Restaurants and cafes", "high", "Direct match on taxonomy.primary"),
        ("casual_eatery", "basic_category", "food_and_drink > casual_eatery",
         "Restaurants and cafes", "high", "Basic category for casual dining"),
        ("fine_dining_restaurant", "taxonomy.primary",
         "food_and_drink > fine_dining_restaurant",
         "Restaurants and cafes", "high", "Direct match on taxonomy.primary"),
        ("food_court", "basic_category", "food_and_drink > food_court",
         "Restaurants and cafes", "medium", "Food courts contain restaurants"),
    ],
    "Bakeries": [
        ("bakery", "taxonomy.primary", "food_and_drink > casual_eatery > bakery",
         "Bakeries", "high",
         "Direct match on taxonomy.primary='bakery'. basic_category='bakery' does not exist."),
    ],
    "Clothing stores": [
        ("clothing_store", "taxonomy.primary", "shopping > clothing_store",
         "Clothing stores", "high", "Direct match on taxonomy.primary"),
        ("shoe_store", "taxonomy.primary", "shopping > shoe_store",
         "Clothing stores", "high", "Shoe stores are clothing"),
        ("fashion_and_apparel_store", "basic_category", "shopping > fashion_and_apparel_store",
         "Clothing stores", "high", "Basic category for clothing"),
        ("boutique", "taxonomy.primary", "shopping > boutique",
         "Clothing stores", "medium", "Boutiques sell clothing"),
    ],
    "Electronics shops": [
        ("electronics_store", "basic_category", "shopping > electronics_store",
         "Electronics shops", "high", "Present in both basic_category and taxonomy.primary"),
        ("computer_store", "taxonomy.primary", "shopping > computer_store",
         "Electronics shops", "high", "Computer stores sell electronics"),
        ("mobile_phone_store", "taxonomy.primary", "shopping > mobile_phone_store",
         "Electronics shops", "high", "Phone stores sell electronics"),
        ("appliance_store", "taxonomy.primary", "shopping > appliance_store",
         "Electronics shops", "medium", "Appliance stores sell electronics"),
    ],
    "Furniture stores": [
        ("furniture_store", "taxonomy.primary",
         "shopping > specialty_store > hardware_home_and_garden_store > furniture_store",
         "Furniture stores", "high",
         "Direct match on taxonomy.primary='furniture_store'. basic_category='furniture_store' does not exist."),
    ],
    "Hardware stores": [
        ("hardware_store", "taxonomy.primary",
         "shopping > specialty_store > hardware_home_and_garden_store > hardware_store",
         "Hardware stores", "high", "Direct match on taxonomy.primary"),
        ("home_improvement_store", "taxonomy.primary",
         "shopping > home_improvement_store",
         "Hardware stores", "high", "Direct match on taxonomy.primary"),
    ],
    "Automobile garages": [
        # No single 'auto_repair_shop' category exists in this extract. Auto
        # repair/garage activity is fragmented across several taxonomy.primary
        # values, all verified present in the 2026-12-16.0 extract.
        ("auto_body_shop", "taxonomy.primary",
         "travel_and_transportation > vehicle_service > automotive_service > auto_body_shop",
         "Automobile garages", "medium", "Body shop / garage"),
        ("motorcycle_repair", "taxonomy.primary",
         "travel_and_transportation > vehicle_service > motorcycle_service > motorcycle_repair",
         "Automobile garages", "medium", "Motorcycle repair garage"),
        ("tire_dealer_and_repair", "taxonomy.primary",
         "travel_and_transportation > vehicle_service > automotive_service > automotive_repair > tire_dealer_and_repair",
         "Automobile garages", "medium", "Tire dealer and repair"),
        ("auto_glass_service", "taxonomy.primary",
         "travel_and_transportation > vehicle_service > automotive_service > auto_glass_service",
         "Automobile garages", "low", "Auto glass repair/replacement"),
        ("transmission_repair", "taxonomy.primary",
         "travel_and_transportation > vehicle_service > automotive_service > transmission_repair",
         "Automobile garages", "low", "Transmission repair garage"),
        ("engine_repair_service", "taxonomy.primary",
         "travel_and_transportation > vehicle_service > automotive_service > engine_repair_service",
         "Automobile garages", "low", "Engine repair garage"),
        ("car_wash", "taxonomy.primary", "automotive > car_wash",
         "Automobile garages", "medium", "Car washes are auto services"),
    ],
    "Salons and beauty parlours": [
        ("beauty_salon", "taxonomy.primary", "lifestyle_services > personal_or_beauty_service > beauty_salon",
         "Salons and beauty parlours", "high", "Direct match on taxonomy.primary"),
        ("hair_salon", "taxonomy.primary", "lifestyle_services > personal_or_beauty_service > hair_salon",
         "Salons and beauty parlours", "high", "Direct match on taxonomy.primary"),
        ("barber_shop", "taxonomy.primary", "lifestyle_services > personal_or_beauty_service > barber_shop",
         "Salons and beauty parlours", "high", "Barber shops are salons"),
        ("spa", "taxonomy.primary", "lifestyle_services > personal_or_beauty_service > spa",
         "Salons and beauty parlours", "medium", "Spas offer beauty services"),
        ("personal_or_beauty_service", "basic_category",
         "lifestyle_services > personal_or_beauty_service",
         "Salons and beauty parlours", "medium", "Basic category for beauty services"),
    ],
    "Gyms": [
        ("gym", "basic_category", "sports_and_recreation > sport_or_fitness_facility > gym",
         "Gyms", "high", "Present in both basic_category and taxonomy.primary"),
        ("fitness_center", "taxonomy.primary", "leisure > fitness_center",
         "Gyms", "high", "Direct match on taxonomy.primary"),
        ("health_club", "taxonomy.primary", "leisure > health_club",
         "Gyms", "high", "Health clubs are gyms"),
    ],
    "Coaching classes": [
        ("specialty_school", "basic_category", "education > specialty_school",
         "Coaching classes", "high", "Present in both basic_category and taxonomy.primary"),
        ("tutoring_service", "basic_category", "education > tutoring_service",
         "Coaching classes", "high", "Present in both basic_category and taxonomy.primary"),
        ("language_school", "taxonomy.primary", "education > language_school",
         "Coaching classes", "high", "Direct match on taxonomy.primary"),
        ("driving_school", "taxonomy.primary", "education > driving_school",
         "Coaching classes", "medium", "Driving schools are coaching"),
    ],
    "Real estate agencies": [
        ("real_estate_service", "taxonomy.primary", "services_and_business > real_estate_service",
         "Real estate agencies", "high",
         "Direct match on taxonomy.primary='real_estate_service'. 'real_estate_agency' does not exist."),
        ("home_developer", "taxonomy.primary",
         "services_and_business > real_estate_service > builder > home_developer",
         "Real estate agencies", "medium", "Home developers are real-estate actors"),
    ],
    "Repair services": [
        # 'repair_service' does not exist as a single category in this extract.
        # Repair activity is fragmented across specific taxonomy.primary values.
        ("appliance_repair_service", "taxonomy.primary",
         "services_and_business > home_service > appliance_repair_service",
         "Repair services", "medium", "Appliance repair"),
        ("mobile_phone_repair", "taxonomy.primary",
         "services_and_business > technical_service > it_service_and_computer_repair > mobile_phone_repair",
         "Repair services", "medium", "Mobile phone repair"),
        ("electronics_repair_shop", "taxonomy.primary",
         "services_and_business > technical_service > electronics_repair_shop",
         "Repair services", "low", "Electronics repair"),
        ("engine_repair_service", "taxonomy.primary",
         "travel_and_transportation > vehicle_service > automotive_service > engine_repair_service",
         "Repair services", "low", "Engine repair"),
        ("water_heater_installation_repair", "taxonomy.primary",
         "services_and_business > home_service > water_heater_installation_repair",
         "Repair services", "low", "Water heater repair"),
    ],
    "Professional services": [
        ("professional_service", "basic_category", "professional_service",
         "Professional services", "high", "Present in both basic_category and taxonomy.primary"),
        ("corporate_or_business_office", "basic_category",
         "professional_service > corporate_or_business_office",
         "Professional services", "medium", "Corporate offices are professional services"),
        ("law_firm", "taxonomy.primary", "professional_service > law_firm",
         "Professional services", "medium", "Law firms are professional services"),
        ("accounting_firm", "taxonomy.primary", "professional_service > accounting_firm",
         "Professional services", "medium", "Accounting firms are professional services"),
        ("architectural_service", "taxonomy.primary",
         "professional_service > architectural_service",
         "Professional services", "medium", "Architectural services are professional services"),
    ],
}

# Additional Overture categories present in the extract that could be useful
# for prospecting but are not part of the 15 project categories. Listed for
# reference only; not mapped.
UNMAPPED_CATEGORIES: List[Tuple[str, str, str]] = [
    ("hotel", "taxonomy.primary", "lodging > hotel — Hospitality, not in our 15 categories"),
    ("hospital", "taxonomy.primary", "health_care > hospital — Healthcare, not in our 15 categories"),
    ("dental_clinic", "taxonomy.primary", "health_care > dental_clinic — Healthcare, not in our 15 categories"),
    ("diagnostics_imaging_or_lab_service", "taxonomy.primary",
     "health_care > diagnostics_imaging_or_lab_service — Healthcare, not in our 15 categories"),
    ("school", "taxonomy.primary", "education > school — Education, not in our 15 categories"),
    ("college_university", "taxonomy.primary", "education > college_university — Higher ed, not in our 15 categories"),
    ("bank_or_credit_union", "taxonomy.primary", "financial_service > bank_or_credit_union — Financial, not in our 15 categories"),
    ("bank", "taxonomy.primary", "financial_service > bank — Financial, not in our 15 categories"),
    ("atm", "basic_category", "Financial service point, not in our 15 categories"),
    ("pharmacy", "taxonomy.primary", "health_care > pharmacy — Healthcare, not in our 15 categories"),
    ("auto_dealer", "taxonomy.primary", "shopping > vehicle_dealer > auto_dealer — Vehicle sales, not garages"),
    ("used_auto_dealer", "taxonomy.primary", "Vehicle sales, not in our 15 categories"),
    ("event_or_party_service", "basic_category", "Events, not in our 15 categories"),
    ("historic_site", "basic_category", "Heritage/tourism, not in our 15 categories"),
    ("hindu_place_of_worship", "taxonomy.primary", "Religious, not in our 15 categories"),
    ("travel_service", "basic_category", "Travel, not in our 15 categories"),
    ("software_development", "taxonomy.primary", "IT, not in our 15 categories"),
    ("it_service_and_computer_repair", "taxonomy.primary",
     "IT services; partially overlaps Repair services but too broad to map"),
]

# Reverse lookup: project_category -> list of mappings, keyed for validation.
def mappings_by_project_category() -> Dict[str, List[Tuple[str, str, str, str, str, str]]]:
    """Return CATEGORY_OVERTURE grouped by project category (identity)."""
    return {k: list(v) for k, v in CATEGORY_OVERTURE.items()}
