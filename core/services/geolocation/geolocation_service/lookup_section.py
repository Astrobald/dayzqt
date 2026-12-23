"""Lookup section for GeolocationService.

This module owns IP geolocation lookup logic: single IP lookup and batch lookup.
"""

from __future__ import annotations

import time
from concurrent.futures import Future
from typing import TYPE_CHECKING

from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.safe_logging import get_safe_logger

from .helpers import (
    IP_API_BATCH_SIZE,
    IP_API_RATE_LIMIT,
    IP_API_RATE_LIMIT_WINDOW,
    mask_ip,
)

if TYPE_CHECKING:
    from core.services.geolocation.geolocation_service.main import GeolocationService

logger = get_safe_logger(__name__)


class LookupSection:
    """IP geolocation lookup logic."""

    def __init__(self, parent: GeolocationService) -> None:
        """Initialize the lookup section."""
        self.parent = parent

    def get_country(self, ip: str) -> str | None:
        """Get country code for an IP address.

        Lookup order:
        1. In-memory coordinate cache (fastest)
        2. SQLite cache (persistent)
        3. Active lookup (MaxMind/DB-IP)
        4. Online geolocation (ip-api.com) - handled in batch lookup
        5. Store result in SQLite cache
        """
        if not ip or ip == "0.0.0.0" or ip == "127.0.0.1":
            logger.debug(f"Skipping geolocation lookup for invalid IP: {mask_ip(ip)}")
            return None

        if (
            not self.parent._is_enhanced_geo_enabled()
            and not self.parent._is_online_geo_enabled()
        ):
            logger.debug(f"Geolocation disabled, skipping lookup for IP: {mask_ip(ip)}")
            return None

        cached_entry = self.parent._coordinate_cache.get(ip)
        if cached_entry is not None:
            cached_coords, cached_timestamp = cached_entry
            if (
                cached_coords
                and time.time() - cached_timestamp < self.parent._coordinate_cache_ttl
            ):
                return cached_coords[2]
            else:
                self.parent._coordinate_cache.pop(ip, None)

        cached_country: str | None = (
            self.parent._cache.get_country(ip)
            if self._offline_cache_enabled()
            else None
        )
        if cached_country:
            coords = self.parent._country_coordinates.get(cached_country)
            if coords:
                self.parent._coordinate_cache[ip] = (
                    (coords[0], coords[1], cached_country),
                    time.time(),
                )
            return cached_country

        try:
            active_country: str | None = self.parent._active_lookup.get_country(ip)
            if active_country:
                if self._offline_cache_enabled():
                    self.parent._cache.set_country(ip, active_country)
                coords = self.parent._country_coordinates.get(active_country)
                if coords:
                    self.parent._coordinate_cache[ip] = (
                        (coords[0], coords[1], active_country),
                        time.time(),
                    )
                active_backend = self.parent._active_lookup
                if hasattr(active_backend, "_missing_reported"):
                    active_backend._missing_reported = False
                return active_country
        except EXPECTED_ERRORS as e:
            logger.error(f"MaxMind lookup error for IP {mask_ip(ip)}: {e}")

        active_backend = self.parent._active_lookup
        missing_reported = getattr(active_backend, "_missing_reported", False)
        if missing_reported:
            logger.trace(f"All lookup methods failed for IP: {mask_ip(ip)}")
        else:
            logger.warning(f"All lookup methods failed for IP: {mask_ip(ip)}")
        return None

    async def estimate_countries_batch_async(
        self, ips: list[str]
    ) -> dict[str, str | None]:
        """Async batch geolocation for multiple IPs."""
        results: dict[str, str | None] = {}

        online_enabled = self.parent._is_online_geo_enabled()

        if online_enabled:
            uncached_ips: list[str] = []
            current_time = time.time()
            for ip in ips:
                cached_entry = self.parent._coordinate_cache.get(ip)
                if cached_entry is not None:
                    cached_coords, cached_timestamp = cached_entry
                    if (
                        cached_coords
                        and cached_coords[2]
                        and current_time - cached_timestamp
                        < self.parent._coordinate_cache_ttl
                    ):
                        results[ip] = cached_coords[2]
                        continue
                    self.parent._coordinate_cache.pop(ip, None)

                country: str | None = (
                    self.parent._cache.get_country(ip)
                    if self._offline_cache_enabled()
                    else None
                )
                if country:
                    results[ip] = country
                    coords = self.parent._country_coordinates.get(country)
                    if coords:
                        self.parent._coordinate_cache[ip] = (
                            (coords[0], coords[1], country),
                            time.time(),
                        )
                else:
                    uncached_ips.append(ip)

            if uncached_ips:
                batch_results = await self.parent.get_countries_batch_async(
                    uncached_ips
                )
                for ip, country in batch_results.items():
                    if country:
                        if self._offline_cache_enabled():
                            self.parent._cache.set_country(ip, country)
                        coords = self.parent._country_coordinates.get(country)
                        if coords:
                            self.parent._coordinate_cache[ip] = (
                                (coords[0], coords[1], country),
                                time.time(),
                            )
                    results[ip] = country
                for ip in uncached_ips:
                    results.setdefault(ip, None)
        else:
            for ip in ips:
                country = self.get_country(ip)
                results[ip] = country

        return results

    @staticmethod
    def _batch_timeout(num_ips: int) -> float:
        """Worst-case wall time for ``estimate_countries_batch_async``.

        The online path is bounded by the ip-api.com rate limit: batches
        beyond ``IP_API_RATE_LIMIT`` per ``IP_API_RATE_LIMIT_WINDOW``
        seconds must wait for the next window, so a fixed timeout would
        expire on large server lists and return ``None`` for every IP.
        """
        base = 30.0
        if not LookupSection._is_online_geo_enabled():
            # Offline path: local MaxMind/SQLite lookups only.
            return base + num_ips * 0.05
        batches = -(-num_ips // IP_API_BATCH_SIZE)
        windows = -(-batches // IP_API_RATE_LIMIT)
        return base + windows * (IP_API_RATE_LIMIT_WINDOW + 5.0) + batches * 3.0

    def estimate_countries_batch(self, ips: list[str]) -> dict[str, str | None]:
        """Batch geolocation for multiple IPs (synchronous wrapper)."""
        try:
            from core.async_runtime import async_runtime

            future: Future[dict[str, str | None]] = async_runtime.submit_coroutine(
                self.estimate_countries_batch_async(ips)
            )
            return future.result(timeout=self._batch_timeout(len(ips)))
        except EXPECTED_ERRORS as e:
            logger.error(f"Failed to estimate countries batch: {e}")
            return {ip: None for ip in ips}

    @staticmethod
    def _offline_cache_enabled() -> bool:
        """Whether the persistent offline geo cache may be read/written.

        Mirrors the "Use Offline Geolocation Cache" setting; defaults to
        enabled when no preferences controller is registered.
        """
        try:
            from core.services.geolocation.geolocation_service.main import (
                GeolocationService,
            )

            preferences = GeolocationService._preferences_controller
            if preferences is None:
                return True
            return bool(preferences.get("use_offline_geolocation_cache", True))
        except (ImportError, AttributeError, KeyError) as e:
            logger.debug(f"Could not get offline cache preference: {e}")
        return True

    @staticmethod
    def _is_online_geo_enabled() -> bool:
        """Check if online geolocation (ip-api.com) is enabled in preferences."""
        try:
            from core.services.geolocation.geolocation_service.main import (
                GeolocationService,
            )

            preferences = GeolocationService._preferences_controller
            if preferences is None:
                logger.debug(
                    "preferences_controller not set for online geolocation, "
                    "defaulting to disabled"
                )
                return False
            return bool(preferences.get("use_online_geolocation", False))
        except (ImportError, AttributeError, KeyError) as e:
            logger.debug(f"Could not get preferences for online geolocation: {e}")
        return False

    @staticmethod
    def _is_enhanced_geo_enabled() -> bool:
        """Check if enhanced geolocation is enabled in preferences."""
        try:
            from core.services.geolocation.geolocation_service.main import (
                GeolocationService,
            )

            preferences = GeolocationService._preferences_controller
            if preferences is None:
                logger.debug(
                    "preferences_controller not set for enhanced geolocation, "
                    "defaulting to enabled"
                )
                return True
            return bool(preferences.get("use_enhanced_geolocation", True))
        except (ImportError, AttributeError, KeyError) as e:
            logger.debug(f"Could not get preferences for geolocation: {e}")
        return True
