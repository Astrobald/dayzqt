"""GeolocationService main module.

This module provides the unified geolocation service for DayZQt. It is a
thread-safe singleton that delegates work to dedicated sections
(``LookupSection``, ``CoordinatesSection``, ``DistanceSection``) backed
by a multi-layer cache (in-memory + SQLite via ``GeoCache``) and optional
online lookups through ip-api.com.
"""

from __future__ import annotations

import asyncio
import atexit
import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from core.interfaces.geolocation_interfaces import IGeolocationService
from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.maxmind_lookup import MaxMindLookup
from core.utils.safe_logging import get_safe_logger

from .cache_section import GeoCache
from .coordinates_section import CoordinatesSection
from .distance_section import DistanceSection
from .helpers import (
    IP_API_BATCH_SIZE,
    IP_API_MAX_RESPONSE_BYTES,
    IP_API_RATE_LIMIT,
    IP_API_RATE_LIMIT_WINDOW,
    CountryCoords,
    GeoResult,
    mask_ip,
)
from .lookup_section import LookupSection

logger = get_safe_logger(__name__)


class GeolocationService(IGeolocationService):
    """Unified geolocation service (thread-safe singleton).

    Delegates IP lookups to ``LookupSection``, coordinate resolution to
    ``CoordinatesSection``, and distance calculations to ``DistanceSection``.
    A multi-layer cache keeps repeated lookups fast: in-memory coordinate
    cache plus SQLite persistence via ``GeoCache``. Online lookups use
    ip-api.com when enabled in preferences.

    Attributes:
        _maxmind_lookup: Primary MaxMind lookup backend.
        _active_lookup: Currently active lookup backend.
        _cache: SQLite-backed cache for lookup results.
        _coordinate_cache: In-memory coordinate cache keyed by IP.
        _coordinate_cache_ttl: TTL for the in-memory coordinate cache.
        _country_coordinates: Country-to-coordinate mapping loaded at startup.
        _lookup: Lookup section for country/cache operations.
        _distance: Distance section for haversine calculations.
        _coordinates: Coordinates section for country coordinate access.

    """

    __slots__ = (
        "_active_lookup",
        "_cache",
        "_coordinate_cache",
        "_coordinate_cache_ttl",
        "_coordinates",
        "_country_coordinates",
        "_distance",
        "_initialized",
        "_lookup",
        "_maxmind_lookup",
    )

    _instance: GeolocationService | None = None
    _initialized_class: bool = False
    _lock: threading.Lock = threading.Lock()
    _preferences_controller: Any | None = None

    _ip_api_request_count: int = 0
    _ip_api_window_start: float = 0.0
    _ip_api_lock: threading.Lock = threading.Lock()
    _ip_api_lock_async: asyncio.Lock | None = None

    def __new__(cls, cache_dir: Path | None = None) -> GeolocationService:
        """Thread-safe singleton pattern."""
        if cls._instance is not None:
            return cls._instance

        with cls._lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
        assert cls._instance is not None
        return cls._instance

    def __init__(self, cache_dir: Path | None = None) -> None:
        """Initialize the unified geolocation service (thread-safe)."""
        with GeolocationService._lock:
            if GeolocationService._initialized_class:
                return

            if cache_dir is None:
                from core.config.app_config import AppConfig

                cache_dir = AppConfig.get_user_cache_dir()

            assert cache_dir is not None
            cache_path: Path = cache_dir

            self._maxmind_lookup = MaxMindLookup()
            self._active_lookup: MaxMindLookup = self._maxmind_lookup

            cache_ttl = GeoCache._get_cache_ttl_from_config()
            self._cache = GeoCache(cache_path, cache_ttl)

            # Close the persistent GeoCache connection at interpreter exit,
            # before module teardown, to avoid "ResourceWarning: unclosed
            # database" when the singleton is finalized during shutdown.
            atexit.register(self._cache.cleanup)

            self._coordinate_cache: dict[str, tuple[CountryCoords, float]] = {}
            self._coordinate_cache_ttl: int = cache_ttl

            self._country_coordinates: dict[str, CountryCoords] = (
                CoordinatesSection.load_country_coordinates()
            )

            self._lookup = LookupSection(self)
            self._distance = DistanceSection(self)
            self._coordinates = CoordinatesSection(self)

            GeolocationService._initialized_class = True
            logger.info("GeolocationService initialized (unified)")

    def get_country(self, ip: str) -> str | None:
        """Get country code for an IP address."""
        return self._lookup.get_country(ip)

    def get_coordinates(self, ip: str) -> GeoResult | None:
        """Get coordinates for an IP address."""
        cached_entry = self._coordinate_cache.get(ip)
        if cached_entry is not None:
            cached_lat, cached_lon, cached_country = cached_entry[0]
            cached_timestamp = cached_entry[1]
            if time.time() - cached_timestamp < self._coordinate_cache_ttl:
                logger.trace(f"Coordinate cache hit for IP: {mask_ip(ip)}")
                return cached_lat, cached_lon, cached_country, ""
            else:
                self._coordinate_cache.pop(ip, None)

        country = self.get_country(ip)
        if not country:
            logger.trace(
                f"Cannot get coordinates for IP: {mask_ip(ip)} "
                "(country lookup failed)"
            )
            return None

        coords = self._country_coordinates.get(country)
        if not coords:
            logger.warning(
                f"No coordinates mapped for country: {country} " f"(IP: {mask_ip(ip)})"
            )
            return None

        self._coordinate_cache[ip] = ((coords[0], coords[1], country), time.time())
        logger.info(
            f"Coordinates resolved for IP: {mask_ip(ip)} "
            f"-> ({coords[0]}, {coords[1]}, {country})"
        )
        return coords[0], coords[1], country, ""

    async def estimate_countries_batch_async(
        self, ips: list[str]
    ) -> dict[str, str | None]:
        """Async batch geolocation for multiple IPs."""
        return await self._lookup.estimate_countries_batch_async(ips)

    def estimate_countries_batch(self, ips: list[str]) -> dict[str, str | None]:
        """Batch geolocation for multiple IPs (synchronous wrapper)."""
        return self._lookup.estimate_countries_batch(ips)

    @staticmethod
    def validate_coordinates(
        user_lat: float | None, user_lon: float | None
    ) -> tuple[bool, str]:
        """Validate user coordinates (backend validation)."""
        return DistanceSection.validate_coordinates(user_lat, user_lon)

    def calculate_distance(
        self, user_lat: float | None, user_lon: float | None, server_ip: str
    ) -> float | None:
        """Calculate distance to a server."""
        return self._distance.calculate_distance(user_lat, user_lon, server_ip)

    def calculate_distance_to_server_ip(
        self, user_lat: float | None, user_lon: float | None, server_ip: str
    ) -> float | None:
        """Calculate distance to a server."""
        return self._distance.calculate_distance_to_server_ip(
            user_lat, user_lon, server_ip
        )

    @staticmethod
    def _haversine_distance(
        lat1: float, lon1: float, lat2: float, lon2: float
    ) -> float:
        """Calculate haversine distance between two points."""
        return DistanceSection._haversine_distance(lat1, lon1, lat2, lon2)

    def process_server_data(self, server_data: dict[str, Any]) -> dict[str, Any]:
        """Enrich server data with geolocation."""
        ip = server_data.get("ip", "")
        if not ip:
            return server_data

        country = self.get_country(ip)
        if country:
            server_data["country"] = country

        return server_data

    def get_country_coordinates(self, country_code: str) -> CountryCoords | None:
        """Get coordinates for a country code."""
        return self._coordinates.get_country_coordinates(country_code)

    def country_codes(self) -> list[str]:
        """Return the country codes known to the coordinate map."""
        return self._coordinates.list_country_codes()

    def reload_database(self) -> None:
        """Reload the MaxMind database without restarting.

        Closes the current reader, re-reads the database file from disk,
        and clears the in-memory coordinate cache. Useful after a
        database update download.
        """
        self._maxmind_lookup.reload()
        self._coordinate_cache.clear()
        logger.info("GeolocationService database reloaded and coordinate cache cleared")

    def get_statistics(self) -> dict[str, Any]:
        """Get comprehensive statistics."""
        return self._coordinates.get_statistics()

    def clear_cache(self) -> None:
        """Clear all caches."""
        self._coordinate_cache.clear()
        self._cache.clear()
        logger.info("In-memory geolocation cache cleared")

    def set_active_lookup(self, lookup_type: str) -> None:
        """Set the active lookup type."""
        if lookup_type == "maxmind":
            self._active_lookup = self._maxmind_lookup
            logger.info("Active lookup set to MaxMind")
        else:
            logger.warning(f"Unknown lookup type: {lookup_type}, keeping current")

    @staticmethod
    def _is_online_geo_enabled() -> bool:
        """Check if online geolocation (ip-api.com) is enabled in preferences."""
        return LookupSection._is_online_geo_enabled()

    @classmethod
    async def get_countries_batch_async(
        cls, ip_list: list[str]
    ) -> dict[str, str | None]:
        """Async batch geolocation for multiple IPs.

        Batches are processed in parallel up to ``IP_API_RATE_LIMIT``
        concurrent requests, while sharing a single rate-limit window via an
        ``asyncio.Semaphore`` (replaces the previous serial
        ``threading.Lock`` that bottlenecked large server lists).

        Returns:
            Mapping of IP → country code (or ``None`` on failure).

        """
        if not ip_list:
            return {}

        # Split into HTTP-level batches
        batches: list[list[str]] = [
            ip_list[i : i + IP_API_BATCH_SIZE]
            for i in range(0, len(ip_list), IP_API_BATCH_SIZE)
        ]
        # Cap concurrent in-flight requests at the rate-limit
        semaphore = asyncio.Semaphore(IP_API_RATE_LIMIT)

        async def _one_batch(
            batch: list[str],
        ) -> dict[str, str | None]:
            async with semaphore:
                return await asyncio.to_thread(cls._ip_api_lookup_batch, batch)

        results = await asyncio.gather(
            *(_one_batch(b) for b in batches), return_exceptions=True
        )

        merged: dict[str, str | None] = {}
        for batch, r in zip(batches, results, strict=True):
            if isinstance(r, BaseException):
                logger.error("ip-api.com batch failed: %s", r)
                merged.update({ip: None for ip in batch})
                continue
            merged.update(r)
        return merged

    @classmethod
    def get_countries_batch(cls, ip_list: list[str]) -> dict[str, str | None]:
        """Get country codes for multiple IPs using batch lookup (synchronous)."""
        result_map: dict[str, str | None] = {}

        for i in range(0, len(ip_list), IP_API_BATCH_SIZE):
            batch = ip_list[i : i + IP_API_BATCH_SIZE]
            batch_results = cls._ip_api_lookup_batch(batch)
            result_map.update(batch_results)

        return result_map

    @classmethod
    def _ip_api_lookup_batch(cls, ip_addresses: list[str]) -> dict[str, str | None]:
        """Look up a batch of IPs synchronously via ip-api.com."""
        if not ip_addresses:
            return {}

        wait_time = 0.0
        with cls._ip_api_lock:
            current_time = time.time()

            if current_time - cls._ip_api_window_start > IP_API_RATE_LIMIT_WINDOW:
                cls._ip_api_request_count = 0
                cls._ip_api_window_start = current_time

            if cls._ip_api_request_count >= IP_API_RATE_LIMIT:
                wait_time = (
                    cls._ip_api_window_start + IP_API_RATE_LIMIT_WINDOW - current_time
                )
                if wait_time > 0:
                    logger.debug(
                        f"ip-api.com rate limit reached, waiting {wait_time:.1f}s"
                    )
        if wait_time > 0:
            time.sleep(wait_time)

        with cls._ip_api_lock:
            if wait_time > 0:
                cls._ip_api_request_count = 0
                cls._ip_api_window_start = time.time()
            cls._ip_api_request_count += 1

        sent_ips = ip_addresses[:IP_API_BATCH_SIZE]
        try:
            url = "http://ip-api.com/batch?fields=status,message,countryCode"
            data = json.dumps(sent_ips).encode("utf-8")
            request = urllib.request.Request(
                url,
                data=data,
                headers={
                    "User-Agent": "DayZQt/1.0",
                    "Content-Type": "application/json",
                },
                method="POST",
            )

            with urllib.request.urlopen(request, timeout=10) as response:
                parsed = json.loads(
                    response.read(IP_API_MAX_RESPONSE_BYTES + 1).decode("utf-8")
                )
                results: list[Any] = parsed if isinstance(parsed, list) else []
                result_map: dict[str, str | None] = {}

                for i, result in enumerate(results):
                    if i >= len(sent_ips):
                        break
                    ip = sent_ips[i]
                    if not isinstance(result, dict):
                        result_map[ip] = None
                        continue
                    status = result.get("status")
                    if status == "success":
                        country_code: str | None = result.get("countryCode")
                        result_map[ip] = country_code
                    else:
                        result_map[ip] = None
                        logger.warning(
                            "ip-api.com lookup failed for IP: %s - %s",
                            mask_ip(ip),
                            result.get("message", "Unknown error"),
                        )

                for ip in sent_ips:
                    result_map.setdefault(ip, None)

                logger.info(f"ip-api.com batch lookup: {len(result_map)} IPs processed")
                return result_map

        except urllib.error.URLError as e:
            logger.warning(f"ip-api.com network error for batch: {e}")
        except json.JSONDecodeError as e:
            logger.warning(f"ip-api.com JSON decode error for batch: {e}")
        except EXPECTED_ERRORS as e:
            logger.error(f"ip-api.com batch lookup error: {e}")

        return {ip: None for ip in sent_ips}

    @staticmethod
    def _is_enhanced_geo_enabled() -> bool:
        """Check if enhanced geolocation is enabled in preferences."""
        return LookupSection._is_enhanced_geo_enabled()

    @classmethod
    def get_instance(
        cls,
        cache_dir: Path | None = None,
        preferences_controller: Any | None = None,
    ) -> GeolocationService:
        """Get the singleton instance."""
        if preferences_controller is not None:
            cls._preferences_controller = preferences_controller
        return cls(cache_dir)


__all__ = ["GeoCache", "GeolocationService"]
