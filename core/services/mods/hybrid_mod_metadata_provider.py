"""Hybrid Mod Metadata Provider Module.

This module provides a hybrid metadata provider that combines local cache
with API calls for optimal performance and reliability. It offers fast local
access with offline capability combined with fresh data from Steam Workshop
API when available.

Classes:
    HybridModMetadataProvider: Hybrid metadata provider combining cache and
                                 API strategies.

Note:
    The provider implements atomic cache operations to prevent race
    conditions and supports graceful degradation when the API is
    unavailable.

"""

import asyncio
import contextlib
import threading
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from typing import Any, cast

from core.interfaces.infrastructure_interfaces import ICacheService
from core.interfaces.mod_interfaces import IModMetadataProvider
from core.services.cache.mods_cache_service import ModsCacheService
from core.services.servers.circuit_breaker import CircuitBreaker
from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.memory_utils import get_process_rss_bytes
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class ModDetailsResult(dict[str, Any]):
    """Mod details dict carrying IDs freshly fetched from the API.

    ``fresh_ids`` lists the mod IDs whose data came straight from the
    Steam API during this call rather than from cache. Callers can use
    it to skip redundant freshness re-checks for just-fetched entries.
    """

    fresh_ids: set[str]


class HybridModMetadataProvider(IModMetadataProvider):
    """Hybrid metadata provider combining cache and API strategies.

        Strategy:
        1. Check cache for fresh data first (fast, offline-capable)
        2. Identify missing/expired entries
        3. Fetch only missing data from API
        4. Update cache with fresh data
        5. Return combined results

        Benefits:
        - Performance: Cache hits avoid API calls
        - Reliability: Works offline with cached data
        - Freshness: API provides latest data when available
        - Efficiency: Only fetches missing data

    Attributes:
            api_provider: The underlying API provider for fresh data.
            cache: ICacheService backing store used when ``mods_cache_service`` is
                not available.
            mods_cache_service: ModsCacheService for SQLite-based mod caching
                (preferred path; when set all generic-cache fallback branches are
                elided and the ``cache`` argument satisfies only the unconditional
                ``self.cache`` call sites).
            cache_ttl_hours: How long cached data remains fresh (default: 1h).
    cache_ttl_seconds: Cache TTL in seconds.
            _pending_lock: Async lock for pending operations dict.
            _ongoing_operations: Track ongoing operations to prevent duplicate API calls.
            _sync_lock: Thread lock for synchronous cache operations.
            _recent_results: Recent results cache to avoid duplicate calls.
            _validation_cache: Cache to avoid redundant validations.

    """

    def __init__(
        self,
        api_provider: IModMetadataProvider,
        *,
        cache: ICacheService,
        mods_cache_service: ModsCacheService | None = None,
        cache_ttl_hours: int = 1,
    ):
        """Initialize hybrid provider.

        Args:
            api_provider: The underlying API provider for fresh data.
            cache: ICacheService backing store used when ``mods_cache_service``
                is not available and by the ``cleanup_expired_cache`` /
                corruption-recovery paths.
            mods_cache_service: ModsCacheService for SQLite-based mod caching
                (preferred path; when set all generic-cache fallback branches are
                elided).
            cache_ttl_hours: How long cached data remains fresh (default: 24h).

        """
        self.api_provider = api_provider
        self.cache = cache
        self.mods_cache_service = mods_cache_service
        self.cache_ttl_hours = cache_ttl_hours
        self.cache_ttl_seconds = cache_ttl_hours * 3600

        # Circuit breaker for API resilience
        self._circuit_breaker = CircuitBreaker(failure_threshold=5, reset_timeout=60)

        self._pending_lock = asyncio.Lock()
        self._ongoing_operations: dict[str, asyncio.Future[Any]] = {}
        self._sync_lock = threading.RLock()

        self._recent_results: OrderedDict[str, tuple[float, dict[str, Any]]] = (
            OrderedDict()
        )
        self._recent_results_ttl = 5.0
        self._recent_results_maxsize = 100

        self._validation_cache: dict[str, float] = {}
        self._validation_ttl: float = 5.0

    async def _get_cached_mod_data(self, mod_ids: list[str]) -> dict[str, Any]:
        """Get cached mod data with validation.

        Args:
            mod_ids: List of mod IDs to fetch from cache.

        Returns:
            Dictionary of validated cached mod data.

        """
        cached_data: dict[str, Any] = {}
        if self.mods_cache_service:
            for mod_id in mod_ids:
                mod_data = self.mods_cache_service.get_mod_data(mod_id)
                if mod_data:
                    cached_data[mod_id] = mod_data
        elif self.cache:
            import time as _time

            memory_cache = getattr(self.cache, "_memory_cache", None)
            if memory_cache is not None:
                lru = memory_cache.get("mods")
                if lru is not None:
                    lru_cache = getattr(lru, "_cache", {})
                    now = _time.time()
                    for key in list(lru_cache.keys()):
                        if key in mod_ids:
                            val, exp = lru_cache[key]
                            # Expired entries are not fresh cache hits: they
                            # must go through the API path. Stale data is
                            # still recoverable via the offline fallback in
                            # get_workshop_mod_details when the API fails.
                            if (
                                (exp is None or now <= exp)
                                and isinstance(val, dict)
                                and val.get("title")
                            ):
                                cached_data[key] = val
        return cached_data

    async def _cache_api_data(self, api_data: dict[str, Any]) -> None:
        """Cache API data with compression and validation.

        Args:
            api_data: Dictionary of mod data from API.

        """
        valid_data: dict[str, Any] = {}
        empty_responses: list[str] = []

        for mod_id, mod_info in api_data.items():
            if mod_info and isinstance(mod_info, dict) and mod_info.get("title"):
                valid_data[mod_id] = mod_info
            else:
                empty_responses.append(mod_id)
                logger.debug("Skipping empty response for mod %s in cache", mod_id)

        if empty_responses:
            logger.warning(
                "Not caching %d empty responses: %s...",
                len(empty_responses),
                empty_responses[:5],
            )

        if valid_data:
            if self.mods_cache_service:
                batch_stats = self.mods_cache_service.set_mods_batch(
                    valid_data, ttl_seconds=self.cache_ttl_seconds
                )
                logger.debug("Cached %d entries in SQLite", batch_stats["stored"])
            elif self.cache:
                for mod_id, mod_info in valid_data.items():
                    self.cache.set_domain("mods", mod_id, mod_info)

            logger.info("Updated cache with %d valid entries", len(valid_data))
        else:
            logger.warning("No valid data to cache - all responses were empty")

    async def _execute_with_single_flight(
        self,
        operation_key: str,
        coro_factory: Callable[[], Awaitable[Any]],
        max_wait: float = 30.0,
    ) -> Any:
        """Execute a coroutine with single-flight semantics to prevent duplicates.

        If an operation with the same key is already in progress, wait for it.
        Otherwise, execute the coroutine and track its result via asyncio.Future.

        Args:
            operation_key: Unique identifier for the operation.
            coro_factory: Callable that returns a coroutine/asyncio awaitable.
            max_wait: Maximum time to wait for an ongoing operation.

        Returns:
            The result of the coroutine.

        """
        async with self._pending_lock:
            if operation_key in self._ongoing_operations:
                existing_future = self._ongoing_operations[operation_key]
                if existing_future.done():
                    del self._ongoing_operations[operation_key]
                else:
                    logger.debug(
                        "Operation %s already in progress, waiting",
                        operation_key,
                    )
                    return await asyncio.wait_for(
                        asyncio.shield(existing_future), timeout=max_wait
                    )

            future: asyncio.Future[Any] = asyncio.Future()
            self._ongoing_operations[operation_key] = future

        try:
            result = await coro_factory()
            if not future.done():
                future.set_result(result)
            return result
        except EXPECTED_ERRORS as e:
            if not future.done():
                future.set_exception(e)
            raise
        finally:
            async with self._pending_lock:
                if operation_key in self._ongoing_operations:
                    del self._ongoing_operations[operation_key]

    async def get_workshop_mod_details(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        """Get workshop mod details using hybrid cache + API strategy.

        Args:
            mod_ids: List of mod IDs to fetch.
            progress_callback: Optional progress reporting.
            force_refresh: If True, bypass cache entirely.

        Returns:
            Dict mapping mod_id to mod data.

        """
        if not mod_ids:
            return {}

        valid_ids = [str(mod_id) for mod_id in mod_ids if str(mod_id).isdigit()]
        if len(valid_ids) != len(mod_ids):
            logger.debug(
                "Skipping %d non-numeric mod IDs before metadata fetch",
                len(mod_ids) - len(valid_ids),
            )
        if not valid_ids:
            return {}
        mod_ids = valid_ids

        mod_ids_str = [str(mod_id) for mod_id in mod_ids]
        operation_key = f"get_details_{'_'.join(sorted(mod_ids_str))}"

        validation_key = self._build_validation_key(mod_ids)
        if not force_refresh and self._is_validation_cached(validation_key):
            logger.debug("Using cached validation for %s", validation_key)
            cached_result = self._get_cached_result(mod_ids)
            if cached_result is not None:
                return cached_result
            # The validation marker outlived its recent-results entry
            # (LRU eviction): returning {} here would report every mod as
            # missing, so fall through to a real fetch instead.
            self._validation_cache.pop(validation_key, None)

        if not force_refresh:
            recent_key = f"recent_{'_'.join(sorted(mod_ids_str))}"
            if recent_key in self._recent_results:
                cached_time, cached_result = self._recent_results[recent_key]
                if hasattr(self._recent_results, "move_to_end"):
                    self._recent_results.move_to_end(recent_key)
                if time.time() - cached_time < self._recent_results_ttl:
                    logger.debug(
                        "Returning cached result for %d mods (age: %.1fs)",
                        len(mod_ids),
                        time.time() - cached_time,
                    )
                    return cached_result

        return cast(
            dict[str, Any],
            await self._execute_with_single_flight(
                operation_key,
                lambda: self._fetch_mod_details_operation(
                    mod_ids,
                    mod_ids_str,
                    validation_key,
                    progress_callback,
                    force_refresh,
                ),
            ),
        )

    async def _fetch_mod_details_operation(
        self,
        mod_ids: list[str],
        mod_ids_str: list[str],
        validation_key: str,
        progress_callback: Callable[[int, int], None] | None,
        force_refresh: bool,
    ) -> dict[str, Any]:
        logger.info(
            "Fetching workshop details for %d mods (force_refresh=%s)",
            len(mod_ids),
            force_refresh,
        )

        if not force_refresh:
            self._repair_cache_if_needed()

        if force_refresh:
            return await self._fetch_all_from_api(mod_ids, progress_callback)

        validated_cached_data = await self._get_cached_mod_data(mod_ids)
        cached_mods = set(validated_cached_data.keys())
        missing_mods = [m for m in mod_ids if m not in cached_mods]

        logger.debug(
            "Cache hits: %d, API fetches needed: %d",
            len(cached_mods),
            len(missing_mods),
        )

        api_data = {}
        fresh_ids: set[str] = set()
        if missing_mods:
            try:
                api_data = await self._fetch_from_api(missing_mods, progress_callback)
                fresh_ids = set(api_data)
                if api_data:
                    await self._cache_api_data(api_data)
            except (OSError, RuntimeError, ConnectionError) as e:
                logger.warning("API fetch failed: %s. Using cached data only.", e)
                stale_data: dict[str, Any] = {}
                if self.mods_cache_service:
                    for mod_id in missing_mods:
                        mod_data = self.mods_cache_service.get_mod_data(mod_id)
                        if mod_data:
                            stale_data[mod_id] = mod_data
                elif self.cache:
                    for mod_id in missing_mods:
                        entry = self.cache.get_domain(
                            "mods", mod_id, include_expired=True
                        )
                        if entry and isinstance(entry, dict) and entry.get("title"):
                            stale_data[mod_id] = entry
                if stale_data:
                    logger.info(
                        "Recovered %d stale entries from cache for offline mode",
                        len(stale_data),
                    )
                    api_data.update(stale_data)

        result = validated_cached_data.copy()
        result.update(api_data)

        found_count = len(result)
        logger.info(
            "Successfully retrieved %d/%d mod details",
            found_count,
            len(mod_ids),
        )

        if progress_callback and found_count < len(mod_ids):
            progress_callback(found_count, len(mod_ids))

        wrapped_result = self._with_fresh_ids(result, fresh_ids)
        if not force_refresh:
            recent_key = f"recent_{'_'.join(sorted(mod_ids_str))}"
            # Store the wrapped result so fresh_ids survives cache hits:
            # callers reusing this entry within the TTL must still see
            # which IDs were fetched from the API during this call.
            self._recent_results[recent_key] = (time.time(), wrapped_result)
            if hasattr(self._recent_results, "move_to_end"):
                self._recent_results.move_to_end(recent_key)
            self._cache_validation(validation_key)

            current_time = time.time()
            expired_keys = [
                k
                for k, (t, _) in list(self._recent_results.items())
                if current_time - t >= self._recent_results_ttl
            ]
            for k in expired_keys:
                self._recent_results.pop(k, None)

            # Enforce maxsize (LRU): evict oldest entries
            while len(self._recent_results) > self._recent_results_maxsize:
                self._recent_results.popitem(last=False)

        return wrapped_result

    async def _fetch_all_from_api(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None,
    ) -> dict[str, Any]:
        """Fetch all data from API and update cache."""
        mod_ids_str = [str(mod_id) for mod_id in mod_ids]
        operation_key = f"fetch_all_{'_'.join(sorted(mod_ids_str))}"

        async def do_fetch() -> dict[str, Any]:
            try:
                api_data = await self._fetch_from_api(mod_ids, progress_callback)
                if api_data:
                    if self.mods_cache_service:
                        batch_stats = self.mods_cache_service.set_mods_batch(
                            api_data, ttl_seconds=self.cache_ttl_seconds
                        )
                        logger.debug(
                            "Cached %d entries in SQLite", batch_stats["stored"]
                        )
                    elif self.cache:
                        for mod_id, mod_info in api_data.items():
                            self.cache.set_domain("mods", mod_id, mod_info)
                    logger.info(
                        "Force refresh: Updated cache with %d entries",
                        len(api_data),
                    )
                return self._with_fresh_ids(api_data, set(api_data))
            except (OSError, RuntimeError, ConnectionError) as e:
                logger.error("Force refresh failed: %s", e)
                logger.info(
                    "Attempting to fallback to cache after force refresh failure"
                )
                cached_data: dict[str, Any] = {}
                if self.mods_cache_service:
                    for mod_id in mod_ids:
                        mod_data = self.mods_cache_service.get_mod_data(mod_id)
                        if mod_data:
                            cached_data[mod_id] = mod_data
                elif self.cache:
                    for mod_id in mod_ids:
                        entry = self.cache.get_domain("mods", mod_id)
                        if entry and isinstance(entry, dict) and entry.get("title"):
                            cached_data[mod_id] = entry

                return cached_data

        return cast(
            dict[str, Any],
            await self._execute_with_single_flight(operation_key, do_fetch),
        )

    @staticmethod
    def _with_fresh_ids(result: dict[str, Any], fresh_ids: set[str]) -> dict[str, Any]:
        """Attach fresh-fetch metadata to a mod details dict."""
        wrapped = ModDetailsResult(result)
        wrapped.fresh_ids = fresh_ids
        return wrapped

    async def _fetch_from_api(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None,
    ) -> dict[str, Any]:
        """Fetch data from API with error handling and empty response detection."""
        max_retries = 3
        base_delay = 1.0
        accumulated_data: dict[str, Any] = {}
        pending_ids = list(mod_ids)

        for attempt in range(max_retries):
            if not pending_ids:
                return accumulated_data

            # Circuit breaker: skip if too many recent failures
            if not self._circuit_breaker.can_execute():
                logger.warning(
                    "Circuit breaker is OPEN - API requests are temporarily blocked. "
                    "Returning cached data if available."
                )
                return accumulated_data

            try:
                logger.debug(
                    "API fetch attempt %d/%d for %d mods",
                    attempt + 1,
                    max_retries,
                    len(pending_ids),
                )
                api_data = await self.api_provider.get_workshop_mod_details(
                    pending_ids, progress_callback, force_refresh=True
                )

                if not api_data:
                    all_not_found = True
                    if self.mods_cache_service:
                        for mod_id in pending_ids:
                            cached_data = self.mods_cache_service.get_mod_data(mod_id)
                            if not cached_data or not cached_data.get(
                                "_cached_not_found"
                            ):
                                all_not_found = False
                                break

                    if all_not_found:
                        logger.info(
                            "All %d mods were not found on Steam Workshop (valid response)",
                            len(pending_ids),
                        )
                        return accumulated_data
                    else:
                        logger.error(
                            "API returned completely empty response (attempt %d)",
                            attempt + 1,
                        )
                        if attempt < max_retries - 1:
                            delay = base_delay * (2**attempt)
                            logger.warning("Retrying in %.1f seconds...", delay)
                            await asyncio.sleep(delay)
                            continue
                        else:
                            logger.error(
                                "All API fetch attempts failed - returning empty data"
                            )
                            return accumulated_data

                empty_mods = [
                    mid
                    for mid in pending_ids
                    if not api_data.get(mid) or not isinstance(api_data.get(mid), dict)
                ]

                valid_mods = [mid for mid in pending_ids if mid not in empty_mods]

                for mid in valid_mods:
                    accumulated_data[mid] = api_data[mid]

                empty_count = len(empty_mods)
                if empty_count > 0:
                    logger.warning(
                        "API returned %d/%d empty responses (attempt %d)",
                        empty_count,
                        len(pending_ids),
                        attempt + 1,
                    )
                    if empty_count == len(pending_ids):
                        logger.error(
                            "All %d mod responses are invalid (attempt %d)",
                            empty_count,
                            attempt + 1,
                        )
                        if attempt < max_retries - 1:
                            delay = base_delay * (2**attempt)
                            logger.warning("Retrying in %.1f seconds...", delay)
                            await asyncio.sleep(delay)
                            continue
                        else:
                            logger.error(
                                "All API responses are invalid - critical failure"
                            )
                            return accumulated_data

                    if attempt < max_retries - 1:
                        logger.warning(
                            "Retrying for %d empty mod IDs: %s",
                            len(empty_mods),
                            empty_mods[:5],
                        )
                        delay = base_delay * (2**attempt)
                        logger.warning("Retrying in %.1f seconds...", delay)
                        await asyncio.sleep(delay)
                        pending_ids = empty_mods
                        continue

                logger.info(
                    "API fetch successful: %d/%d mods retrieved",
                    len(accumulated_data),
                    len(mod_ids),
                )
                self._circuit_breaker.record_success()
                # accumulated_data already holds this attempt's valid
                # entries; re-adding raw api_data would leak the invalid
                # entries that were filtered out above.
                return accumulated_data

            except (OSError, RuntimeError, ConnectionError, TimeoutError) as e:
                self._circuit_breaker.record_failure()
                # Distinguish transient errors (retry) from permanent ones
                # (no retry). An explicit HTTP status wins over keyword
                # matching so transient failures mislabeled by proxies or
                # HTML error pages are still retried.
                if self._is_permanent_api_error(e):
                    logger.error(
                        "API call failed permanently (attempt %d): %s", attempt + 1, e
                    )
                    return accumulated_data
                logger.error("API call failed (attempt %d): %s", attempt + 1, e)
                if attempt < max_retries - 1:
                    delay = base_delay * (2**attempt)
                    logger.warning("Retrying in %.1f seconds...", delay)
                    await asyncio.sleep(delay)
                else:
                    logger.error("API fetch attempts failed with exceptions")
                    raise

        raise AssertionError(
            "unreachable: all loop iterations return"
        )  # pragma: no cover

    @staticmethod
    def _is_permanent_api_error(error: BaseException) -> bool:
        """Classify an API failure as permanent (no retry) or transient.

        An explicit HTTP status code in the message takes precedence:
        client errors are permanent except 408/425/429 which are
        retryable. Without a status, fall back to keyword matching on
        the lowercased message.
        """
        import re

        msg = str(error)
        status_match = re.search(r"\b([45]\d\d)\b", msg)
        if status_match:
            status = int(status_match.group(1))
            if 400 <= status < 500:
                return status not in (408, 425, 429)
            if status >= 500:
                return False
        lowered = msg.lower()
        return any(
            kw in lowered for kw in ("not found", "404", "403", "forbidden", "invalid")
        )

    async def get_mod_dependencies(self, mod_ids: list[str]) -> set[Any]:
        """Get mod dependencies using hybrid strategy."""
        metadata = await self.get_workshop_mod_details(mod_ids, force_refresh=False)
        dependencies = await self.api_provider.get_mod_dependencies(
            list(metadata.keys())
        )
        # Mods whose metadata could not be retrieved are still required by
        # the caller: the contract guarantees the input IDs are part of the
        # result, so union them back in instead of silently dropping them.
        return set(dependencies) | {str(mod_id) for mod_id in mod_ids}

    def get_valid_mod_dependencies(self, mod_ids: list[str]) -> dict[str, Any]:
        """Get valid mod dependencies with validation."""
        return self.api_provider.get_valid_mod_dependencies(mod_ids)

    async def get_valid_mod_dependencies_async(
        self,
        mod_ids: list[str],
    ) -> dict[str, Any]:
        """Get valid mod dependencies with validation (async version)."""
        return await self.api_provider.get_valid_mod_dependencies_async(mod_ids)

    def clear_mod_cache(self, mod_ids: list[str]) -> None:
        """Clear cache entries for specified mods."""
        with self._sync_lock:
            for mod_id in mod_ids:
                if self.mods_cache_service is not None:
                    with contextlib.suppress(Exception):
                        self.mods_cache_service.delete_mod_data(mod_id)

            with contextlib.suppress(AttributeError):
                self.api_provider.clear_mod_cache(mod_ids)

            logger.info("Cleared cache for %d mods", len(mod_ids))

    def clear_validation_cache(self) -> None:
        """Clear the validation cache to force re-validation."""
        with self._sync_lock:
            self._validation_cache.clear()
            self._recent_results.clear()
        logger.debug("Cleared validation cache")

    async def get_mod_name(self, mod_id: str) -> str:
        """Get display name for a mod.

        Args:
            mod_id: The mod ID to get the name for.

        Returns:
            The display name of the mod, or the mod ID if not found.

        """
        details = await self.get_workshop_mod_details([mod_id])
        if mod_id in details and isinstance(details[mod_id].get("title"), str):
            return str(details[mod_id]["title"])
        return mod_id

    def get_cache_stats(self) -> dict[str, Any]:
        """Get comprehensive cache statistics.

        Returns:
            Dict with cache performance and health metrics, including
            in-memory cache sizes and the process RSS for memory
            diagnostics.

        """
        stats_source: Any
        if self.mods_cache_service:
            stats_source = self.mods_cache_service.get_cache_stats()
        elif self.cache:
            stats_source = self.cache.get_domain_stats("mods")
        else:
            stats_source = {}
        stats: dict[str, Any] = (
            dict(stats_source) if isinstance(stats_source, dict) else {}
        )
        with self._sync_lock:
            stats["recent_results_entries"] = len(self._recent_results)
            stats["validation_cache_entries"] = len(self._validation_cache)
        rss_bytes = get_process_rss_bytes()
        if rss_bytes is not None:
            stats["process_rss_bytes"] = rss_bytes
        return stats

    def cleanup_expired_cache(self) -> int:
        """Clean up expired cache entries.

        Returns:
            Number of entries removed.

        """
        if self.mods_cache_service:
            return self.mods_cache_service.cleanup_expired_entries()
        return 0

    def _repair_cache_if_needed(self) -> bool:
        """Attempt to repair cache consistency issues."""
        try:
            cache_stats = self.get_cache_stats()
            if not cache_stats:
                return False

            total_entries = cache_stats.get("total_entries", 0)
            database_size = cache_stats.get("database_size_bytes", 0)

            import os
            import time

            db_path = (
                getattr(self.mods_cache_service, "db_path", None)
                if self.mods_cache_service
                else None
            )
            db_age_seconds = (
                time.time() - os.path.getctime(str(db_path))
                if db_path and db_path.exists()
                else float("inf")
            )
            is_fresh_cache = db_age_seconds < 300

            suspicious_patterns = (database_size > 1024 and not total_entries) or (
                total_entries > 0 and not database_size
            )

            if suspicious_patterns:
                if is_fresh_cache and database_size > 1024 and not total_entries:
                    logger.debug(
                        "Cache holds 0 entries on a recent database file "
                        "(entries likely just invalidated) - skipping repair"
                    )
                    return False

                logger.warning("Detected suspicious cache patterns, attempting repair")
                logger.debug(
                    "Cache stats: entries=%d, size=%d bytes",
                    total_entries,
                    database_size,
                )

                entries_before = total_entries
                size_before = database_size

                try:
                    self.cleanup_expired_cache()
                    cache_stats_after = self.get_cache_stats()
                    entries_after = (
                        cache_stats_after.get("total_entries", 0)
                        if cache_stats_after
                        else 0
                    )
                    size_after = (
                        cache_stats_after.get("database_size_bytes", 0)
                        if cache_stats_after
                        else 0
                    )

                    entries_removed = entries_before - entries_after
                    size_difference = size_before - size_after

                    if entries_removed > 0 or size_difference:
                        logger.info(
                            f"Cache repair completed: removed {entries_removed} entries, "
                            f"size change: {size_difference} bytes"
                        )
                    else:
                        logger.info(
                            "No repair was actually needed - likely a fresh cache."
                        )

                    return True
                except OSError as e:
                    logger.error("Cache repair failed: %s", e)
                    return False
            else:
                logger.debug("Cache appears healthy, no repair needed")

        except OSError as e:
            logger.error("Error during cache repair check: %s", e)

        return False

    def _build_validation_key(self, mod_ids: list[str]) -> str:
        """Build unique key for validation caching."""
        mod_ids_str = [str(mod_id) for mod_id in mod_ids]
        return f"validate_{'_'.join(sorted(mod_ids_str))}"

    def _is_validation_cached(self, validation_key: str) -> bool:
        """Check if validation is recently cached."""
        if validation_key not in self._validation_cache:
            return False
        return (
            time.time() - self._validation_cache[validation_key]
        ) < self._validation_ttl

    def _get_cached_result(self, mod_ids: list[str]) -> dict[str, Any] | None:
        """Get cached result for mod IDs.

        Returns ``None`` when no fresh recent-results entry exists, so the
        caller can distinguish "cached empty result" from "entry evicted".
        """
        try:
            mod_ids_str = [str(mod_id) for mod_id in mod_ids]
            recent_key = f"recent_{'_'.join(sorted(mod_ids_str))}"
            if recent_key in self._recent_results:
                cached_time, cached_result = self._recent_results[recent_key]
                if hasattr(self._recent_results, "move_to_end"):
                    self._recent_results.move_to_end(recent_key)
                if time.time() - cached_time < self._recent_results_ttl:
                    return cached_result
        except (KeyError, ValueError, TypeError) as e:
            logger.error("Failed to get cached result: %s", e)
        return None

    def _cache_validation(self, validation_key: str) -> None:
        """Cache validation timestamp."""
        try:
            self._validation_cache[validation_key] = time.time()
        except (KeyError, TypeError) as e:
            logger.error("Failed to cache validation: %s", e)

    def _cleanup_expired_cache(self) -> None:
        """Clean up expired validation cache entries."""
        try:
            current_time = time.time()
            expired_keys = [
                key
                for key, timestamp in self._validation_cache.items()
                if (current_time - timestamp) > self._validation_ttl
            ]
            for key in expired_keys:
                del self._validation_cache[key]
        except (KeyError, RuntimeError) as e:
            logger.error("Failed to cleanup validation cache: %s", e)
