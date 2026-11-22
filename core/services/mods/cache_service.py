"""Mod cache service for managing mod-related caches.

This module provides cache management for mod operations,
extracted from ModBusinessLogicService to follow SRP.
"""

import threading
import time
from typing import Any


class ModCacheService:
    """Service for managing mod-related caches.

    Handles caching of required mods with proper invalidation and
    thread safety. This service remains focused on the
    *required-mods* cache (SRP).

    All public mutators and readers that access the underlying
    state are protected by an internal :class:`threading.RLock` so
    the service is safe to use from multiple asyncio tasks
    running on different threads (e.g. the global QThreadPool).
    The debounce timer has its own dedicated lock because its
    state machine is independent of the data caches.

    Attributes:
        _required_mods_cache: Cached set of required mod IDs.
        _invalidate_timer: Timer for debounced cache invalidation.
        _invalidate_lock: Thread lock for the debounce timer state.
        _cache_lock: RLock protecting the data cache.

    """

    _INVALIDATE_DEBOUNCE_INTERVAL: float = 0.5

    def __init__(self) -> None:
        """Initialize cache service."""
        self._required_mods_cache: set[str] | None = None
        self._required_mods_cache_ts: float | None = None
        self._invalidate_timer: threading.Timer | None = None
        self._invalidate_lock = threading.Lock()
        # Reentrant lock: protects _required_mods_cache. RLock (not
        # Lock) so re-entry from the same thread — e.g. invalidate then
        # read — is safe.
        self._cache_lock = threading.RLock()

    def get_required_mods_cache(self) -> set[str] | None:
        """Get cached required mods if available.

        Returns:
            Cached set of required mod IDs, or None if not cached.
            A shallow copy is returned so callers cannot mutate the
            underlying cache without going through the mutators.

        """
        with self._cache_lock:
            cached = self._required_mods_cache
            return set(cached) if cached is not None else None

    def set_required_mods_cache(self, mod_ids: set[str]) -> None:
        """Set the required mods cache.

        Args:
            mod_ids: Set of required mod IDs to cache. The set is
                copied so subsequent external mutations cannot affect
                the cache.

        """
        with self._cache_lock:
            self._required_mods_cache = set(mod_ids)
            self._required_mods_cache_ts = time.time()

    def get_required_mods_cache_age(self) -> float | None:
        """Return the age in seconds of the required mods cache.

        Returns:
            Seconds since the cache was written, or None when the cache
            is empty.

        """
        with self._cache_lock:
            if self._required_mods_cache_ts is None:
                return None
            return time.time() - self._required_mods_cache_ts

    def invalidate_required_mods_cache(self) -> None:
        """Invalidate the required mods cache."""
        with self._cache_lock:
            self._required_mods_cache = None
            self._required_mods_cache_ts = None

    def debounced_invalidate(self, invalidate_func: Any) -> None:
        """Invalidate cache with debounce to avoid excessive invalidations.

        Args:
            invalidate_func: Function to call for invalidation

        """

        def _run_and_clear(timer: threading.Timer) -> None:
            with self._invalidate_lock:
                if self._invalidate_timer is not timer:
                    return
                self._invalidate_timer = None
            invalidate_func()

        with self._invalidate_lock:
            if self._invalidate_timer is not None:
                self._invalidate_timer.cancel()

            timer = threading.Timer(
                self._INVALIDATE_DEBOUNCE_INTERVAL,
                lambda: _run_and_clear(timer),
            )
            self._invalidate_timer = timer
            timer.start()
