"""Mod IDs resolver for favorite server refresh.

Queries the configured server source (DZSA Launcher, BattleMetrics or Steam
API) for the workshop mod list of a server, with a configurable TTL cache
to avoid repeated API calls while keeping mod lists fresh.
"""

from __future__ import annotations

import time
from typing import Any, Protocol, cast

from core.config.default_config import DefaultConfig
from core.interfaces.infrastructure_interfaces import IPreferencesController
from core.interfaces.server_interfaces import IModListApiService
from core.utils.preference_values import pref_int
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class _ModIdsController(Protocol):
    """Controller surface used by :class:`ModIdsResolver`."""

    preferences_controller: IPreferencesController
    _mod_list_api_service: IModListApiService | None


class ModIdsResolver:
    """Resolve workshop mod IDs for servers via the active server source."""

    # Default TTL for cached mod IDs, used when the ``mod_cache_ttl``
    # preference is unset. The effective TTL follows that preference so
    # the cache survives at least one auto-refresh cycle instead of
    # expiring before every scheduled refresh.
    MOD_CACHE_TTL_SECONDS = DefaultConfig.MOD_CACHE_TTL

    def __init__(self, controller: _ModIdsController) -> None:
        """Initialize with reference to the main controller for state access."""
        self._controller = controller
        # Mod query cache: {(ip, port): {"mod_ids": [...], "timestamp": float}}
        self.cache: dict[tuple[str, int], dict[str, Any]] = {}

    def _cache_ttl_seconds(self) -> int:
        """Return the effective mod-IDs cache TTL in seconds."""
        return pref_int(
            self._controller.preferences_controller,
            "mod_cache_ttl",
            self.MOD_CACHE_TTL_SECONDS,
        )

    def get_cached_mod_ids(self, ip: str, port: int) -> list[str] | None:
        """Retrieve mod IDs from cache if valid.

        Returns None if cache miss or expired.
        Returns cached mod IDs if cache hit and not expired.
        """
        cache_key = (ip, port)
        cached = self.cache.get(cache_key)

        if cached is None:
            return None

        # Check if cache is expired
        ttl = self._cache_ttl_seconds()
        age = time.time() - cached["timestamp"]
        if age > ttl:
            logger.debug(
                f"Mod cache expired for {ip}:{port} (age={age:.1f}s, TTL={ttl}s)"
            )
            del self.cache[cache_key]
            return None

        logger.debug(
            f"Mod cache hit for {ip}:{port} (age={age:.1f}s, mods={len(cached['mod_ids'])})"
        )
        return cast(list[str] | None, cached["mod_ids"])

    def set_cached_mod_ids(self, ip: str, port: int, mod_ids: list[str] | None) -> None:
        """Store mod IDs in cache with current timestamp.

        ``None`` (source unavailable) and ``[]`` (server reported no mods)
        are never cached: caching them would serve a stale "vanilla"
        verdict for the whole TTL if the server later adds mods.
        """
        if not mod_ids:
            return
        cache_key = (ip, port)
        self.cache[cache_key] = {
            "mod_ids": mod_ids,
            "timestamp": time.time(),
        }
        logger.debug(f"Mod cache set for {ip}:{port} (mods={len(mod_ids)})")

    def query_mod_ids(
        self,
        ip: str,
        port: int,
        server_name: str | None = None,
        battlemetrics_id: str | None = None,
        server_data: dict[str, Any] | None = None,
    ) -> list[str] | None:
        """Query mod IDs from the currently selected server source.

        Uses a short TTL cache to reduce API calls while ensuring
        mod list freshness.

        Args:
            ip: Server IP address.
            port: Server port.
            server_name: Optional server name for search.
            battlemetrics_id: Optional BattleMetrics ID.
            server_data: Optional pre-fetched server data to avoid
                redundant API calls when using Steam API source.

        """
        # Check cache first (short TTL ensures freshness)
        cached_mod_ids = self.get_cached_mod_ids(ip, port)
        if cached_mod_ids is not None:
            return cached_mod_ids

        # Cache miss - query the appropriate source
        source_type = self._controller.preferences_controller.get(
            "server_source", DefaultConfig.SERVER_SOURCE
        )

        mod_ids: list[str] | None = None
        if source_type == "dayz_sa_launcher":
            mod_ids = self.query_dzsa_mod_ids(ip, port)
        elif source_type == "battlemetrics":
            mod_ids = self.query_battlemetrics_mod_ids(
                ip, port, server_name, battlemetrics_id
            )
        elif source_type == "steam_api":
            mod_ids = self.query_steam_mod_ids(ip, port, server_data)
        else:
            mod_ids = self.query_dzsa_mod_ids(ip, port)

        # Store in cache for future calls
        self.set_cached_mod_ids(ip, port, mod_ids)

        return mod_ids

    def query_dzsa_mod_ids(self, ip: str, port: int) -> list[str] | None:
        """Query DZSA for mod IDs for a specific server."""
        mod_list_api_service = self._controller._mod_list_api_service
        if not mod_list_api_service:
            return None
        try:
            result: list[str] | None = mod_list_api_service.query_dzsa(ip, port)
            # None means "source unavailable" (unknown), NOT "no mods".
            return result
        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
            ConnectionError,
        ) as e:
            logger.warning(f"DZSA mod query failed for {ip}:{port}: {e}")
            return None

    def query_battlemetrics_mod_ids(
        self,
        ip: str,
        port: int,
        server_name: str | None = None,
        battlemetrics_id: str | None = None,
    ) -> list[str] | None:
        """Query BattleMetrics for mod IDs for a specific server."""
        mod_list_api_service = self._controller._mod_list_api_service
        if not mod_list_api_service:
            return None
        try:
            result: list[str] | None = mod_list_api_service.query_battlemetrics(
                ip, port, server_name, battlemetrics_id
            )
            # None means "source unavailable" (unknown), NOT "no mods".
            return result
        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
            ConnectionError,
        ) as e:
            logger.warning(f"BattleMetrics mod query failed for {ip}:{port}: {e}")
            return None

    def query_steam_mod_ids(
        self,
        ip: str,
        port: int,
        server_data: dict[str, Any] | None = None,
    ) -> list[str] | None:
        """Query Steam API for mod status for a specific server.

        Args:
            ip: Server IP address.
            port: Server port.
            server_data: Optional pre-fetched server data to avoid
                redundant API calls.

        """
        mod_list_api_service = self._controller._mod_list_api_service
        if not mod_list_api_service:
            return None
        try:
            result: list[str] | None = mod_list_api_service.query_steam(
                ip, port, server_data
            )
            # None means "source unavailable" (unknown), NOT "no mods".
            return result
        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
            ConnectionError,
        ) as e:
            logger.warning(f"Steam mod query failed for {ip}:{port}: {e}")
            return None
