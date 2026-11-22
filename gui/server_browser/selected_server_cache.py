"""Selected Server Cache - Server Data Caching.

This module provides caching for selected server data including
server info timestamps and mod lists using a shared cache pattern.
"""

from __future__ import annotations

import time
from typing import ClassVar, Protocol, runtime_checkable

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


@runtime_checkable
class ISelectedServerCache(Protocol):
    """Interface for server cache management."""

    def get_server_info(self, server_id: str) -> float | None:
        """Return the cached server info timestamp for the server."""
        ...

    def set_server_info(self, server_id: str) -> None:
        """Cache the current time as the server info timestamp."""
        ...

    def is_cache_valid(self, server_id: str, ttl: int) -> bool:
        """Return True when the cached server info is still fresh."""
        ...

    def invalidate_server_cache(self, server_id: str) -> None:
        """Drop the cached server info for the server."""
        ...

    def get_mods_cache(self, server_id: str) -> set[str]:
        """Return the cached mod IDs for the server."""
        ...

    def set_mods_cache(self, server_id: str, mod_ids: set[str]) -> None:
        """Cache the mod IDs for the server."""
        ...

    def has_mods_changed(self, server_id: str, new_mod_ids: set[str]) -> bool:
        """Return True when the given mod IDs differ from the cache."""
        ...


class SelectedServerCache(ISelectedServerCache):
    """Manages caching for selected server data."""

    # Module-level shared mods cache accessible from all components
    # without passing the cache instance through constructors.
    _shared_mods: ClassVar[dict[str, set[str]]] = {}

    def __init__(self) -> None:
        """Initialize the cache manager."""
        self._server_info_cache: dict[str, float] = {}

    def get_server_info(self, server_id: str) -> float | None:
        """Get server info cache timestamp."""
        return self._server_info_cache.get(str(server_id))

    def set_server_info(self, server_id: str) -> None:
        """Set server info cache timestamp."""
        self._server_info_cache[str(server_id)] = time.time()
        logger.debug(f"Server info cache updated for {server_id}")

    def is_cache_valid(self, server_id: str, ttl: int) -> bool:
        """Check if cache is valid based on TTL."""
        if not server_id:
            return False

        last_refresh = self._server_info_cache.get(str(server_id), 0)
        if time.time() - last_refresh < ttl:
            logger.debug(
                f"Cache valid for {server_id} (valid for {ttl - (time.time() - last_refresh):.1f}s)"
            )
            return True
        return False

    def invalidate_server_cache(self, server_id: str) -> None:
        """Invalidate server cache."""
        if server_id and str(server_id) in self._server_info_cache:
            del self._server_info_cache[str(server_id)]
            logger.debug(f"Server info cache invalidated for {server_id}")

    def get_mods_cache(self, server_id: str) -> set[str]:
        """Get mods cache for server."""
        return SelectedServerCache._shared_mods.get(str(server_id), set())

    def set_mods_cache(self, server_id: str, mod_ids: set[str]) -> None:
        """Set mods cache for server."""
        SelectedServerCache._shared_mods[str(server_id)] = mod_ids.copy()
        logger.debug(f"Mods cache updated for {server_id} ({len(mod_ids)} mods)")

    def has_mods_changed(self, server_id: str, new_mod_ids: set[str]) -> bool:
        """Check if mods have changed since last cache."""
        old_mod_ids = SelectedServerCache._shared_mods.get(str(server_id), set())
        return new_mod_ids != old_mod_ids
