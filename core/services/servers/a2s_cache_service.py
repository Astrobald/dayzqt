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
    from core.services.servers.a2s_data_classes import ServerInfo

logger = get_safe_logger(__name__)


class A2SCacheService:
    """Thread-safe cache service for A2S query results.

    Features:
    - TTL-based expiration for regular cache (default 300s)
    - TTL-based expiration for offline cache (default 60s)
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
        _lock: threading.Lock for thread-safe cache operations.
        _async_lock: asyncio.Lock for async-safe cache operations.

    """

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
                    return None

                timestamp, result = self._query_cache[cache_key]
                if time.time() - timestamp > self.cache_ttl:
                    # Expired - remove and return None
                    del self._query_cache[cache_key]
                    return None

                # Move to end (LRU)
                self._query_cache.move_to_end(cache_key)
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
                    return None

                timestamp, result = self._info_cache[cache_key]
                if time.time() - timestamp > self.cache_ttl:
                    del self._info_cache[cache_key]
                    return None

                self._info_cache.move_to_end(cache_key)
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
            except EXPECTED_ERRORS:
                pass

    def is_server_cached_offline(self, cache_key: str) -> bool:
        """Check if a server is cached as offline (failed to respond).

        Args:
            cache_key: Server identifier (e.g., "ip:port").

        Returns:
            True if server is cached as offline and entry not expired.

        """
        with self._lock:
            try:
                if cache_key not in self._offline_cache:
                    return False

                timestamp = self._offline_cache[cache_key]
                if time.time() - timestamp > self.offline_cache_ttl:
                    # Expired - remove
                    del self._offline_cache[cache_key]
                    return False

                return True
            except EXPECTED_ERRORS:
                return False

    def cache_server_offline(self, cache_key: str) -> None:
        """Mark a server as offline in the cache (failed A2S query).

        Overwrites any existing offline entry with fresh timestamp.
        Does not affect regular query cache.

        Args:
            cache_key: Server identifier (e.g., "ip:port").

        """
        with self._lock:
            try:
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

    def clear_cache(self) -> None:
        """Clear all regular, info and offline cache entries."""
        with self._lock:
            try:
                self._query_cache.clear()
                self._info_cache.clear()
                self._offline_cache.clear()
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

                    # Clean offline cache
                    expired_offline = [
                        key
                        for key, timestamp in self._offline_cache.items()
                        if now - timestamp > self.offline_cache_ttl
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
                        if now - timestamp > self.offline_cache_ttl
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
