"""Selected server components: display, refresh, distance, mod query, launch, favorites, preferences."""

from __future__ import annotations

import contextlib
from abc import ABC, abstractmethod
from datetime import datetime, timedelta
from functools import lru_cache
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    pass


from core.i18n import _
from core.interfaces.infrastructure_interfaces import (
    IPreferencesController,
)
from core.services.geolocation.country_resolver import CountryResolver
from core.services.geolocation.geolocation_service.main import (
    GeolocationService as IPGeolocationService,
)
from core.utils.gps_utils import GPSUtils
from core.utils.safe_logging import get_safe_logger

# Create a module-level logger
logger = get_safe_logger(__name__)


class IDistanceCalculator(ABC):
    """Interface for calculating server distance."""

    @abstractmethod
    def calculate_and_format_distance(self, server: dict[str, Any]) -> str:
        """Calculate distance to server and return formatted string."""


class DistanceCalculator(IDistanceCalculator):
    """Calculates geographical distance to servers with intelligent TTL cache."""

    # Cache duration: 5 minutes
    CACHE_TTL = timedelta(minutes=5)
    _last_cache_clear: datetime = datetime.min

    def __init__(
        self,
        preferences_controller: IPreferencesController,
        ip_geolocation_service: IPGeolocationService | None,
        country_resolver: Any | None = None,
    ):
        """Initialize the DistanceCalculator.

        ``country_resolver`` defaults to the shared ``CountryResolver``
        instance used by the country fallback.
        """
        self.preferences_controller = preferences_controller
        self.ip_geolocation_service = ip_geolocation_service
        self._country_resolver = (
            country_resolver
            if country_resolver is not None
            else CountryResolver.get_instance()
        )

    @classmethod
    def _clear_expired_cache(cls) -> None:
        """Clear LRU cache when TTL is reached."""
        now = datetime.now()
        if now - cls._last_cache_clear > cls.CACHE_TTL:
            cls._cached_calculate_distance.cache_clear()
            cls._last_cache_clear = now

    @staticmethod
    @lru_cache(maxsize=2048)
    def _cached_calculate_distance(  # pylint: disable=unused-argument
        user_lat: float,
        user_lon: float,
        server_lat: float | None,
        server_lon: float | None,
        server_ip: str | None,
        server_country: str,
    ) -> float | None:
        """Calculate the cached distance.

        ``server_ip`` and ``server_country`` are not read by the body: they
        are part of the cache key so two servers sharing the same coordinates
        but differing in identity do not collide on a single LRU slot.
        """
        distance_km = None

        # 1. Exact GPS coordinates from API (most accurate)
        if server_lat is not None and server_lon is not None:
            distance_km = GPSUtils.calculate_distance_to_server(
                user_lat, user_lon, server_lat, server_lon
            )

        # 2. IP-based geolocation (city-level accuracy)

        return distance_km

    def calculate_and_format_distance(self, server: dict[str, Any]) -> str:
        """Calculate distance to server and return formatted string."""
        # Clean expired LRU entries on every invocation
        self._clear_expired_cache()
        try:
            user_lat_str = self.preferences_controller.get("user_latitude", "")
            user_lon_str = self.preferences_controller.get("user_longitude", "")

            user_lat = float(user_lat_str) if user_lat_str else None
            user_lon = float(user_lon_str) if user_lon_str else None

            server_lat_raw = server.get("lat")
            server_lon_raw = server.get("lon")
            server_ip_raw = server.get("ip")

            server_lat: float | None = None
            server_lon: float | None = None
            server_ip: str | None = None

            if server_lat_raw is not None:
                with contextlib.suppress(ValueError, TypeError):
                    server_lat = float(server_lat_raw)

            if server_lon_raw is not None:
                with contextlib.suppress(ValueError, TypeError):
                    server_lon = float(server_lon_raw)

            if server_ip_raw is not None:
                server_ip = str(server_ip_raw)

            distance_km = None

            # Distance calculation hierarchy:
            # 1. Exact GPS coordinates from API (most accurate)
            # 2. IP-based geolocation (if enabled, city-level accuracy)
            # 3. Country-based geolocation (reliable fallback, country center)

            if (
                user_lat is not None
                and user_lon is not None
                and server_lat is not None
                and server_lon is not None
            ):
                # Use cached path so repeated identical queries are O(1).
                # _cached_calculate_distance is a classmethod so call via the
                # instance; it still has full access to lru_cache.
                # Normalise None → "" for lru_cache keys so that every
                # distinct server produces its own cache entry instead of all
                # IP-less servers sharing a single "None" slot.
                distance_km = self._cached_calculate_distance(
                    user_lat,
                    user_lon,
                    server_lat,
                    server_lon,
                    server_ip or "",
                    (server.get("country") or "").upper().strip(),
                )

            # Try IP-based geolocation if exact coordinates are missing
            if (
                distance_km is None
                and user_lat is not None
                and user_lon is not None
                and server_ip
                and self.ip_geolocation_service is not None
            ):
                distance_km = (
                    self.ip_geolocation_service.calculate_distance_to_server_ip(
                        user_lat, user_lon, server_ip
                    )
                )

            # Fallback to country-based geolocation
            resolver = self._country_resolver
            if (
                distance_km is None
                and user_lat is not None
                and user_lon is not None
                and resolver.get_country(server)
            ):
                server_country = str(resolver.get_country(server) or "").upper().strip()
                if server_country:  # Only proceed if we have a valid country code
                    # Try to get coordinates from ip_geolocation_service first
                    if self.ip_geolocation_service is not None:
                        country_coords = (
                            self.ip_geolocation_service.get_country_coordinates(
                                server_country
                            )
                        )
                    else:
                        # Fallback to static method when service is not available
                        service_instance = IPGeolocationService.get_instance()
                        country_coords = service_instance.get_country_coordinates(
                            server_country
                        )

                    if country_coords:
                        country_lat, country_lon, _unused = country_coords
                        distance_km = GPSUtils.calculate_distance_to_server(
                            user_lat, user_lon, country_lat, country_lon
                        )

            return GPSUtils.format_distance(distance_km)

        except (ValueError, TypeError, OSError, KeyError) as e:
            logger.warning("Error calculating distance: %s", e)
            return _("N/A")
