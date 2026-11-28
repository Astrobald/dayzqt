"""GPS utilities for calculating distances between coordinates.

This module provides utilities for calculating distances between
geographic coordinates using the Haversine formula, which accounts
for the Earth's curvature.

Classes:
    GPSUtils: Utility class for GPS-related calculations.
"""

import math


class GPSUtils:
    """Utility class for GPS-related calculations.

    Provides static methods for calculating distances between geographic
    coordinates and formatting distance values for display.

    Attributes:
        EARTH_RADIUS_KM: Earth's radius in kilometers (6371 km).

    """

    EARTH_RADIUS_KM = 6371  # Earth's radius in kilometers

    @staticmethod
    def haversine_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        """Calculate the great circle distance between two points.

        on the earth (specified in decimal degrees).

        Args:
            lat1: Latitude of point 1 in decimal degrees
            lon1: Longitude of point 1 in decimal degrees
            lat2: Latitude of point 2 in decimal degrees
            lon2: Longitude of point 2 in decimal degrees

        Returns:
            Distance in kilometers

        """
        # Convert decimal degrees to radians
        lat1_rad = math.radians(lat1)
        lon1_rad = math.radians(lon1)
        lat2_rad = math.radians(lat2)
        lon2_rad = math.radians(lon2)

        # Haversine formula
        dlat = lat2_rad - lat1_rad
        dlon = lon2_rad - lon1_rad

        a = (
            math.sin(dlat / 2) ** 2
            + math.cos(lat1_rad) * math.cos(lat2_rad) * math.sin(dlon / 2) ** 2
        )
        # Clamp: floating-point rounding can push ``a`` slightly outside
        # [0, 1] for (near-)antipodal points, which would make sqrt() fail.
        a = min(1.0, max(0.0, a))
        c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

        return GPSUtils.EARTH_RADIUS_KM * c

    @staticmethod
    def calculate_distance_to_server(
        user_lat: float | None,
        user_lon: float | None,
        server_lat: float | None,
        server_lon: float | None,
    ) -> float | None:
        """Calculate distance from user to server.

        Args:
            user_lat: User's latitude
            user_lon: User's longitude
            server_lat: Server's latitude
            server_lon: Server's longitude

        Returns:
            Distance in kilometers, or None if coordinates are missing/invalid

        """
        if (
            user_lat is None
            or user_lon is None
            or server_lat is None
            or server_lon is None
        ):
            return None

        try:
            return GPSUtils.haversine_distance(
                user_lat, user_lon, server_lat, server_lon
            )
        except (ValueError, TypeError):
            return None

    @staticmethod
    def format_distance(distance_km: float | None) -> str:
        """Format distance for display.

        Args:
            distance_km: Distance in kilometers

        Returns:
            Formatted distance string

        """
        if distance_km is None:
            return "N/A"

        if distance_km < 1:
            # Show in meters for very close distances
            return f"{int(distance_km * 1000)} m"
        elif distance_km < 10:
            # Show one decimal for short distances
            return f"{distance_km:.1f} km"
        else:
            # Show as integer for longer distances
            return f"{int(distance_km)} km"
