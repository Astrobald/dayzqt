"""A2S Query Cache Service.

Provides thread-safe caching for A2S query results with TTL expiration
and LRU eviction. Manages both regular query cache and offline server cache.

Classes:
    A2SCacheService: Cache service for A2S query results.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections import OrderedDict
from typing import TYPE_CHECKING

from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.safe_logging import get_safe_logger

if TYPE_CHECKING:
    from core.types.a2s_data_classes import ServerInfo

logger = get_safe_logger(__name__)


class A2SCacheService:
    """Thread-safe cache service for A2S query results.

    Features:
    - TTL-based expiration for regular cache (default 300s)
    - TTL-based expiration for offline cache (default 60s) with
      exponential backoff per server, capped at
      OFFLINE_CACHE_TTL_MAX_SECONDS
    - LRU eviction when max_size is reached (default 1000 entries)
    - Separate caches for regular queries and offline servers
    - Thread-safe operations using threading.Lock for sync methods
    - Async-safe operations using asyncio.Lock for async methods

    Attributes:
        cache_ttl: TTL in seconds for regular cache entries.
        max_size: Maximum number of entries in regular cache.
        offline_cache_ttl: TTL in seconds for offline cache entries.
        _query_cache: OrderedDict storing cache_key -> (timestamp, result).
        _offline_cache: Dict storing cache_key -> timestamp.
        _offline_failures: Dict storing cache_key -> consecutive offline
            marking count, driving the exponential TTL backoff.
        _lock: threading.Lock for thread-safe cache operations.
        _async_lock: asyncio.Lock for async-safe cache operations.

    """

    OFFLINE_CACHE_TTL_MAX_SECONDS = 3600

    def __init__(
        self,
        cache_ttl: int = 300,
        max_size: int = 1000,
        offline_cache_ttl: int = 60,
    ):
        """Initialize the A2S cache service.

        Args:
            cache_ttl: TTL in seconds for regular cache entries (default 300).
            max_size: Maximum number of entries in regular cache (default 1000).
            offline_cache_ttl: TTL in seconds for offline cache entries (default 60).

        """
        self.cache_ttl = cache_ttl
        self.max_size = max(1, max_size)
        self.offline_cache_ttl = max(1, offline_cache_ttl)
        self._query_cache: OrderedDict[str, tuple[float, list[str]]] = OrderedDict()
        self._info_cache: OrderedDict[str, tuple[float, ServerInfo]] = OrderedDict()
        self._offline_cache: dict[str, float] = {}
        self._offline_failures: dict[str, int] = {}
        # Access counters per cache kind, exposed via get_cache_stats so
        # cache hit rates are visible in diagnostics.
        self._access_stats: dict[str, int] = {
            "query_hits": 0,
            "query_misses": 0,
            "info_hits": 0,
            "info_misses": 0,
            "offline_hits": 0,
            "offline_misses": 0,
        }
        self._lock = threading.Lock()
        self._async_lock = asyncio.Lock()
        logger.debug(
            "A2SCacheService initialized: TTL=%ds, max_size=%d, offline_ttl=%ds",
            self.cache_ttl,
            self.max_size,
            self.offline_cache_ttl,
        )

    def get_cached_result(self, cache_key: str) -> list[str] | None:
        """Retrieve cached result for a server if present and not expired.

        Args:
            cache_key: Server identifier (e.g., "ip:port").

        Returns:
            Cached list of mod IDs as strings, or None if not found/expired.

        """
        with self._lock:
            try:
                if cache_key not in self._query_cache:
                    self._access_stats["query_misses"] += 1
                    return None

                timestamp, result = self._query_cache[cache_key]
                if time.time() - timestamp > self.cache_ttl:
                    # Expired - remove and return None
                    del self._query_cache[cache_key]
                    self._access_stats["query_misses"] += 1
                    return None

                # Move to end (LRU)
                self._query_cache.move_to_end(cache_key)
                self._access_stats["query_hits"] += 1
                return result
            except (
                AttributeError,
                RuntimeError,
                OSError,
                ValueError,
                TypeError,
            ) as e:  # pylint: disable=broad-exception-caught
                logger.debug("Cache get error for %s: %s", cache_key, e)
                return None

    def cache_result(self, cache_key: str, result: list[str]) -> None:
        """Cache a query result with current timestamp.

        Implements LRU eviction if cache exceeds max_size.

        Args:
            cache_key: Server identifier (e.g., "ip:port").
            result: List of mod IDs as strings.

        """
        with self._lock:
            try:
                now = time.time()

                # Remove existing entry if present (to reinsert at end)
                if cache_key in self._query_cache:
                    del self._query_cache[cache_key]

                # Evict oldest if at capacity
                if len(self._query_cache) >= self.max_size:
                    oldest_key = next(iter(self._query_cache))
                    del self._query_cache[oldest_key]
                    logger.debug("Cache eviction: removed %s", oldest_key)

                self._query_cache[cache_key] = (now, result)
            except (
                AttributeError,
                RuntimeError,
                OSError,
                ValueError,
                TypeError,
                KeyError,
            ) as e:  # pylint: disable=broad-exception-caught
                logger.debug("Cache set error for %s: %s", cache_key, e)

    def get_cached_info(self, cache_key: str) -> ServerInfo | None:
        """Retrieve a cached A2S_INFO result if present and not expired.

        Args:
            cache_key: Server identifier (e.g., "ip:port").

        Returns:
            Cached ServerInfo, or None if not found/expired.

        """
        with self._lock:
            try:
                if cache_key not in self._info_cache:
                    self._access_stats["info_misses"] += 1
                    return None

                timestamp, result = self._info_cache[cache_key]
                if time.time() - timestamp > self.cache_ttl:
                    del self._info_cache[cache_key]
                    self._access_stats["info_misses"] += 1
                    return None

                self._info_cache.move_to_end(cache_key)
                self._access_stats["info_hits"] += 1
                return result
            except EXPECTED_ERRORS:
                return None

    def cache_info(self, cache_key: str, info: ServerInfo) -> None:
        """Cache an A2S_INFO result with current timestamp.

        Shares the regular cache TTL and LRU eviction policy.

        Args:
            cache_key: Server identifier (e.g., "ip:port").
            info: Parsed ServerInfo to store.

        """
        with self._lock:
            try:
                if cache_key in self._info_cache:
                    del self._info_cache[cache_key]

                if len(self._info_cache) >= self.max_size:
                    oldest_key = next(iter(self._info_cache))
                    del self._info_cache[oldest_key]

                self._info_cache[cache_key] = (time.time(), info)
                # A fresh INFO response proves the server is reachable:
                # reset its offline state and backoff counter.
                self._offline_cache.pop(cache_key, None)
                self._offline_failures.pop(cache_key, None)
            except EXPECTED_ERRORS:
                pass

    def _offline_ttl_for(self, cache_key: str) -> float:
        """Effective offline TTL for a server, with exponential backoff.

        Each consecutive offline marking doubles the base TTL, capped at
        OFFLINE_CACHE_TTL_MAX_SECONDS, so chronically dead servers are
        re-probed less and less often while transient failures keep the
        short base TTL.
        """
        failures = self._offline_failures.get(cache_key, 1)
        return float(
            min(
                self.offline_cache_ttl * (2 ** max(0, failures - 1)),
                self.OFFLINE_CACHE_TTL_MAX_SECONDS,
            )
        )

    def is_server_cached_offline(self, cache_key: str) -> bool:
        """Check if a server is cached as offline (failed to respond).

        The entry stays valid for ``offline_cache_ttl`` multiplied by two
        per consecutive offline marking, up to
        ``OFFLINE_CACHE_TTL_MAX_SECONDS``. The failure counter survives
        entry expiration so the backoff keeps growing across cycles.

        Args:
            cache_key: Server identifier (e.g., "ip:port").

        Returns:
            True if server is cached as offline and entry not expired.

        """
        with self._lock:
            try:
                if cache_key not in self._offline_cache:
                    self._access_stats["offline_misses"] += 1
                    return False

                timestamp = self._offline_cache[cache_key]
                if time.time() - timestamp > self._offline_ttl_for(cache_key):
                    # Expired - remove the entry but keep the failure
                    # counter so the next marking continues the backoff.
                    del self._offline_cache[cache_key]
                    self._access_stats["offline_misses"] += 1
                    return False

                self._access_stats["offline_hits"] += 1
                return True
            except EXPECTED_ERRORS:
                return False

    def cache_server_offline(self, cache_key: str) -> None:
        """Mark a server as offline in the cache (failed A2S query).

        Overwrites any existing offline entry with fresh timestamp and
        increments the consecutive failure counter driving the TTL
        backoff. Does not affect regular query cache.

        Args:
            cache_key: Server identifier (e.g., "ip:port").

        """
        with self._lock:
            try:
                self._offline_failures[cache_key] = (
                    self._offline_failures.get(cache_key, 0) + 1
                )
                self._offline_cache[cache_key] = time.time()
                logger.debug("Server %s marked as offline in cache", cache_key)
            except (
                AttributeError,
                RuntimeError,
                OSError,
                ValueError,
                TypeError,
            ) as e:  # pylint: disable=broad-exception-caught
                logger.debug("Offline cache set error for %s: %s", cache_key, e)

    def get_cache_stats(self) -> dict[str, int]:
        """Return entry counts for all internal caches.

        Returns:
            Dictionary with the number of entries held by each cache.

        """
        with self._lock:
            stats = {
                "query_cache_entries": len(self._query_cache),
                "info_cache_entries": len(self._info_cache),
                "offline_cache_entries": len(self._offline_cache),
                "offline_failures_entries": len(self._offline_failures),
            }
            stats.update(self._access_stats)
            return stats

    def clear_cache(self) -> None:
        """Clear all regular, info and offline cache entries."""
        with self._lock:
            try:
                self._query_cache.clear()
                self._info_cache.clear()
                self._offline_cache.clear()
                self._offline_failures.clear()
                logger.debug("A2S cache cleared")
            except (
                AttributeError,
                RuntimeError,
                OSError,
                ValueError,
                TypeError,
            ) as e:  # pylint: disable=broad-exception-caught
                logger.debug("Cache clear error: %s", e)

    def set_cache_ttl(self, ttl_seconds: int) -> None:
        """Set the TTL for regular cache entries.

        Args:
            ttl_seconds: TTL in seconds.

        """
        self.cache_ttl = ttl_seconds
        logger.debug("Cache TTL set to %ds", self.cache_ttl)

    async def cleanup_cache(self) -> None:
        """Remove expired entries from both caches.

        Should be called periodically (e.g., by background task).
        This method is async to allow safe concurrent cleanup.
        """
        async with self._async_lock:
            # _async_lock only serializes async cleanups; the threading.Lock
            # is required to exclude concurrent sync cache access.
            expired_regular: list[str] = []
            expired_info: list[str] = []
            expired_offline: list[str] = []
            with self._lock:
                try:
                    now = time.time()
                    # Clean regular cache
                    expired_regular = [
                        key
                        for key, (timestamp, _) in self._query_cache.items()
                        if now - timestamp > self.cache_ttl
                    ]
                    for key in expired_regular:
                        del self._query_cache[key]

                    # Clean info cache
                    expired_info = [
                        key
                        for key, (timestamp, _) in self._info_cache.items()
                        if now - timestamp > self.cache_ttl
                    ]
                    for key in expired_info:
                        del self._info_cache[key]

                    # Clean offline cache. Entries stay valid for the
                    # per-server backoff TTL used by is_server_cached_offline;
                    # purging them at the base TTL would silently disable
                    # the exponential backoff.
                    expired_offline = [
                        key
                        for key, timestamp in self._offline_cache.items()
                        if now - timestamp > self._offline_ttl_for(key)
                    ]
                    for key in expired_offline:
                        del self._offline_cache[key]
                except (
                    AttributeError,
                    RuntimeError,
                    OSError,
                    ValueError,
                    TypeError,
                ) as e:  # pylint: disable=broad-exception-caught
                    logger.debug("Cache cleanup error: %s", e)

            if expired_regular or expired_info or expired_offline:
                logger.debug(
                    "Cache cleanup: removed %d regular, %d info, %d offline entries",
                    len(expired_regular),
                    len(expired_info),
                    len(expired_offline),
                )

    async def cleanup_offline_cache(self) -> None:
        """Remove only expired offline cache entries.

        This method is async to allow safe concurrent cleanup.
        """
        async with self._async_lock:
            expired: list[str] = []
            with self._lock:
                try:
                    now = time.time()
                    expired = [
                        key
                        for key, timestamp in self._offline_cache.items()
                        if now - timestamp > self._offline_ttl_for(key)
                    ]
                    for key in expired:
                        del self._offline_cache[key]
                except (
                    AttributeError,
                    RuntimeError,
                    OSError,
                    ValueError,
                    TypeError,
                ) as e:  # pylint: disable=broad-exception-caught
                    logger.debug("Offline cache cleanup error: %s", e)

            if expired:
                logger.debug("Offline cache cleanup: removed %d entries", len(expired))
