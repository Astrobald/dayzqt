"""Dialog Cache Manager - Offline Server Dialog Prevention.

Prevents duplicate offline server dialogs through intelligent LRU caching
with time-based expiration. Ensures users see each offline notification
only once within a configurable time window.

Key Features:
 - LRU (Least Recently Used) eviction when cache is full
 - TTL (Time-To-Live) based expiration for cache entries
 - Thread-safe operations with lock-based synchronization
 - Metrics tracking for cache performance analysis
"""

import threading
import time

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class DialogCacheManager:
    """Handles only dialog caching with LRU eviction and time-based expiration.

    This class has a single responsibility: preventing duplicate offline
    server dialogs through intelligent caching.
    """

    def __init__(
        self, max_size: int = 10, ttl_seconds: float = 300.0, cleanup_threshold: int = 5
    ):
        """Initialize the dialog cache manager.

        Args:
            max_size: Maximum number of servers to track
            ttl_seconds: Time-to-live for cache entries in seconds
            cleanup_threshold: Number of entries to remove when cache is full

        """
        self._lock = threading.Lock()
        self._cache: dict[str, float] = {}
        self._max_size = max_size
        self._ttl = ttl_seconds
        self._cleanup_threshold = cleanup_threshold

        # Metrics
        self._cache_checks = 0
        self._cache_hits = 0
        self._cache_misses = 0
        self._cache_expirations = 0
        self._cache_cleanups = 0

    def can_show_dialog(self, server_id: str) -> bool:
        """Check if we can show an offline dialog for this server.

        Args:
            server_id: Unique identifier of the server

        Returns:
            True if dialog can be shown, False if already shown recently

        """
        with self._lock:
            now: float = time.time()
            self._cache_checks += 1

            if server_id in self._cache and now - self._cache[server_id] < self._ttl:
                self._cache_hits += 1
                logger.debug(f"Dialog already shown for server {server_id}, skipping")
                return False

            self._cache_misses += 1
            # Update timestamp
            self._cache[server_id] = now
            self._cleanup_cache()

            logger.debug(f"Dialog allowed for server {server_id}")
            return True

    def clear_cache(self, server_id: str) -> None:
        """Clear dialog cache for a specific server (when it becomes online).

        Args:
            server_id: Unique identifier of the server

        """
        with self._lock:
            if server_id in self._cache:
                del self._cache[server_id]
                logger.debug(
                    f"Cleared dialog cache for server {server_id} (now online)"
                )

    def get_cache_size(self) -> int:
        """Get the current size of the dialog cache.

        Returns:
            Number of servers in dialog cache

        """
        with self._lock:
            return len(self._cache)

    def get_metrics(self) -> dict[str, int]:
        """Get cache metrics.

        Returns:
            Dictionary with cache-related metrics

        """
        with self._lock:
            return {
                "dialog_cache_checks": self._cache_checks,
                "dialog_cache_hits": self._cache_hits,
                "dialog_cache_misses": self._cache_misses,
                "dialog_cache_expirations": self._cache_expirations,
                "dialog_cache_cleanups": self._cache_cleanups,
                "current_cache_size": len(self._cache),
            }

    def _cleanup_cache(self) -> None:
        """Clean up dialog cache to prevent memory leaks."""
        now: float = time.time()

        # Remove expired entries
        expired: list[str] = [
            k for k, ts in self._cache.items() if now - ts >= self._ttl
        ]
        for k in expired:
            del self._cache[k]
        self._cache_expirations += len(expired)

        # If still over size, remove oldest
        to_remove_count: int = 0
        if len(self._cache) > self._max_size:
            sorted_items = sorted(self._cache.items(), key=lambda item: item[1])
            to_remove = sorted_items[: self._cleanup_threshold]
            for k, _ in to_remove:
                del self._cache[k]
            to_remove_count = len(to_remove)
        self._cache_cleanups += to_remove_count

        if len(expired) > 0 or to_remove_count > 0:
            logger.debug(
                f"Cleaned up {len(expired)} expired and {to_remove_count} old dialog cache entries"
            )
