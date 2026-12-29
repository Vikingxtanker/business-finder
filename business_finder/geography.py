"""
Geographic classification for OSM elements.

Assigns discovered businesses to one of the five target localities using:
1. Boundary polygons (.poly files) when available - high confidence
2. Centre-point proximity fallback - medium confidence, clearly documented

Never silently assigns a business to the nearest locality when the boundary
is uncertain.
"""

from __future__ import annotations

import logging
import math
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .config import LOCALITY_COORDINATES

logger = logging.getLogger("business_finder.geography")

# ---------------------------------------------------------------------------
# Locality boundary data (.poly format from Geofabrik)
# ---------------------------------------------------------------------------

# Geofabrik provides .poly files describing region boundaries.
# For the Western Zone (which includes Maharashtra/Pune), we have:
#   https://download.geofabrik.de/asia/india/western-zone/western-zone.poly
#
# But that's the whole Western Zone, not individual localities.
# For Pune localities, we don't have precise boundary polygons from Geofabrik.
#
# These approximate bounding boxes are derived from the locality centre
# points and typical locality extents (~3-4 km across). They are
# APPROXIMATE and should be verified against authoritative sources.
# Each entry is [min_lat, min_lon, max_lat, max_lon].
LOCALITY_BOUNDING_BOXES: Dict[str, Tuple[float, float, float, float]] = {
    "Pimple Gurav": (18.6240, 73.8230, 18.6390, 73.8385),
    "Pimple Saudagar": (18.6050, 73.8005, 18.6200, 73.8150),
    "Sangvi": (18.5860, 73.8210, 18.6010, 73.8360),
    "Dapodi": (18.6090, 73.8260, 18.6240, 73.8410),
    "Aundh": (18.5610, 73.8030, 18.5755, 73.8180),
}


def _load_poly_file(path: str) -> List[List[Tuple[float, float]]]:
    """
    Parse an OSM .poly file into a list of rings (each ring is a list of
    (lon, lat) tuples). Supports multiple rings and holes.
    """
    rings: List[List[Tuple[float, float]]] = []
    current_ring: Optional[List[Tuple[float, float]]] = None

    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            parts = line.split()
            if len(parts) == 2:
                try:
                    lon = float(parts[0])
                    lat = float(parts[1])
                except ValueError:
                    continue
                if current_ring is not None:
                    current_ring.append((lon, lat))
            elif parts[0] == "END":
                if current_ring is not None:
                    rings.append(current_ring)
                    current_ring = None
            else:
                # New ring starts (name line or "1" for first ring)
                current_ring = []

    return rings


def _point_in_ring(lon: float, lat: float, ring: List[Tuple[float, float]]) -> bool:
    """Ray-casting point-in-polygon test."""
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if ((yi > lat) != (yj > lat)) and (
            lon < (xj - xi) * (lat - yi) / (yj - yi) + xi
        ):
            inside = not inside
        j = i
    return inside


def _point_in_polygons(lon: float, lat: float, rings: List[List[Tuple[float, float]]]) -> bool:
    """Check if point is inside any ring (accounting for holes)."""
    if not rings:
        return False
    # First ring is the outer boundary; subsequent rings are holes
    if not _point_in_ring(lon, lat, rings[0]):
        return False
    for hole in rings[1:]:
        if _point_in_ring(lon, lat, hole):
            return False  # Inside a hole = outside
    return True


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------


@dataclass
class LocalityClassification:
    locality: str
    confidence: str   # "high" | "medium" | "low"
    method: str       # "boundary_polygon" | "bounding_box" | "center_proximity"
    distance_km: Optional[float] = None


@dataclass
class LocalityClassifier:
    """
    Classifies OSM elements into localities.

    Uses boundary polygons (.poly) when available, falls back to bounding
    boxes, then centre-point proximity with lower confidence.
    """

    locality_coords: Dict[str, Tuple[float, float]]
    boundary_polygons: Dict[str, List[List[Tuple[float, float]]]] = field(
        default_factory=dict
    )
    use_bounding_boxes: bool = True

    def _haversine_km(self, lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        R = 6371.0
        dlat = math.radians(lat2 - lat1)
        dlon = math.radians(lon2 - lon1)
        a = (
            math.sin(dlat / 2) ** 2
            + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
        )
        return 2 * R * math.asin(math.sqrt(a))

    def classify(
        self, lat: float, lon: float
    ) -> Optional[LocalityClassification]:
        """
        Classify a point into a locality.

        Returns None if the point is outside all known locality areas.
        """
        if lat is None or lon is None:
            return None

        # 1. Try boundary polygons (highest confidence)
        for locality, rings in self.boundary_polygons.items():
            if rings and _point_in_polygons(lon, lat, rings):
                return LocalityClassification(
                    locality=locality,
                    confidence="high",
                    method="boundary_polygon",
                )

        # 2. Try bounding boxes (medium confidence)
        if self.use_bounding_boxes:
            for locality, (min_lat, min_lon, max_lat, max_lon) in (
                LOCALITY_BOUNDING_BOXES.items()
            ):
                if min_lat <= lat <= max_lat and min_lon <= lon <= max_lon:
                    return LocalityClassification(
                        locality=locality,
                        confidence="medium",
                        method="bounding_box",
                    )

        # 3. Centre-point proximity fallback (low confidence)
        best: Optional[Tuple[str, float]] = None
        for locality, (clat, clon) in self.locality_coords.items():
            dist = self._haversine_km(lat, lon, clat, clon)
            if best is None or dist < best[1]:
                best = (locality, dist)

        if best is None:
            return None

        locality, dist = best
        # Only assign if within a reasonable radius (~8 km from centre)
        if dist > 8.0:
            return None

        return LocalityClassification(
            locality=locality,
            confidence="low",
            method="center_proximity",
            distance_km=round(dist, 2),
        )

    def load_boundary_poly(self, locality: str, poly_path: str) -> None:
        """Load a .poly boundary file for a locality."""
        if not os.path.exists(poly_path):
            logger.warning("Boundary file not found: %s", poly_path)
            return
        rings = _load_poly_file(poly_path)
        self.boundary_polygons[locality] = rings
        logger.info(
            "Loaded boundary for %s: %d ring(s) from %s", locality, len(rings), poly_path
        )


def classify_element(
    elem: Any, classifier: LocalityClassifier
) -> Optional[LocalityClassification]:
    """Classify an OSMElement into a locality based on its coordinates."""
    if elem.lat is None or elem.lon is None:
        return None
    return classifier.classify(elem.lat, elem.lon)
