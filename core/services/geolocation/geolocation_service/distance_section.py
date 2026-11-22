"""Distance calculation section for GeolocationService.

This module owns coordinate validation and haversine distance calculation.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from core.utils.safe_logging import get_safe_logger

if TYPE_CHECKING:
    from core.services.geolocation.geolocation_service.main import GeolocationService

logger = get_safe_logger(__name__)


class DistanceSection:
    """Coordinate validation and distance calculation logic."""

    def __init__(self, parent: GeolocationService) -> None:
        """Initialize the distance section."""
        self.parent = parent

    @staticmethod
    def validate_coordinates(
        user_lat: float | None, user_lon: float | None
    ) -> tuple[bool, str]:
        """Validate user coordinates (backend validation)."""
        if user_lat is None and user_lon is None:
            return True, ""

        if user_lat is None or user_lon is None:
            return False, "Both latitude and longitude must be provided together."

        if not -90 <= user_lat <= 90:
            return False, f"Latitude {user_lat} is invalid. Must be between -90 and 90."

        if not -180 <= user_lon <= 180:
            return (
                False,
                f"Longitude {user_lon} is invalid. Must be between -180 and 180.",
            )

        return True, ""

    def calculate_distance(
        self, user_lat: float | None, user_lon: float | None, server_ip: str
    ) -> float | None:
        """Calculate distance to a server."""
        is_valid, error_msg = self.validate_coordinates(user_lat, user_lon)
        if not is_valid:
            logger.warning(f"Invalid coordinates for distance calculation: {error_msg}")
            return None

        if user_lat is None or user_lon is None:
            return None

        server_coords = self.parent.get_coordinates(server_ip)
        if not server_coords:
            logger.debug(
                f"Cannot calculate distance to server IP: {server_ip} (no coordinates)"
            )
            return None

        return self._haversine_distance(
            user_lat, user_lon, server_coords[0], server_coords[1]
        )

    def calculate_distance_to_server_ip(
        self, user_lat: float | None, user_lon: float | None, server_ip: str
    ) -> float | None:
        """Calculate distance to a server."""
        return self.calculate_distance(user_lat, user_lon, server_ip)

    @staticmethod
    def _haversine_distance(
        lat1: float, lon1: float, lat2: float, lon2: float
    ) -> float:
        """Calculate haversine distance between two points."""
        earth_radius_km = 6371.0

        lat1_rad = math.radians(lat1)
        lat2_rad = math.radians(lat2)
        dlat = math.radians(lat2 - lat1)
        dlon = math.radians(lon2 - lon1)

        a = (
            math.sin(dlat / 2) ** 2
            + math.cos(lat1_rad) * math.cos(lat2_rad) * math.sin(dlon / 2) ** 2
        )
        c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

        return earth_radius_km * c
