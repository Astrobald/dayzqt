"""Steam Workshop details cache module.

Collaborator of :class:`WorkshopAPIClient` holding the validation cache and
cached mod details logic. It reads validation results from the generic domain
cache and the SQLite mods cache, assembles validation results from fetched
details, persists them, collects cached mod details, and clears cache entries.

Classes:
    WorkshopDetailsCache: Validation cache and cached mod details store.

Note:
    The collaborator is pure logic with injected dependencies - no Qt - so
    caching and validation assembly stay testable without a live API client
    or network request.

"""

import asyncio
import threading
from collections.abc import Awaitable, Callable
from typing import Any

from core.interfaces.infrastructure_interfaces import ICacheService
from core.services.cache.mods_cache_service import ModsCacheService
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

VALIDATION_CACHE_PREFIX = "mod_validation_"
VALIDATION_CACHE_TTL = 3600

__all__ = ["WorkshopDetailsCache"]


class WorkshopDetailsCache:
    """Read, assemble, persist, and clear Workshop validation cache entries.

    Attributes:
        None exposed; collaborators are injected at construction.

    """

    def __init__(
        self,
        *,
        cache_enabled: Callable[[], bool],
        cache_service: Callable[[], ICacheService],
        mods_cache_service: Callable[[], ModsCacheService | None],
        cache_lock: asyncio.Lock,
        cache_lock_sync: threading.Lock,
    ) -> None:
        """Initialize the cache with its injected dependencies.

        Args:
            cache_enabled: Accessor returning whether caching is enabled.
            cache_service: Accessor returning the generic domain cache.
            mods_cache_service: Accessor returning the mods cache service,
                or ``None`` when it is unavailable.
            cache_lock: Lock guarding concurrent async cache writes.
            cache_lock_sync: Lock guarding concurrent sync cache writes.

        """
        self._cache_enabled = cache_enabled
        self._cache_service = cache_service
        self._mods_cache_service = mods_cache_service
        self._cache_lock = cache_lock
        self._cache_lock_sync = cache_lock_sync

    def collect_cached_mod_details(
        self, mod_ids: list[str]
    ) -> tuple[dict[str, Any], list[str]]:
        """Collect cache hits for mod IDs, returning the misses to fetch.

        A cached "not found" marker is skipped without being reported as a
        hit or added to the fetch list.

        Args:
            mod_ids: Workshop mod IDs to look up.

        Returns:
            The cached mod details and the mod IDs still requiring a fetch.

        """
        mod_details: dict[str, Any] = {}
        mods_to_fetch: list[str] = []
        mods_cache = self._mods_cache_service()
        if not mods_cache:
            return mod_details, list(mod_ids)
        for mod_id in mod_ids:
            cached_data = mods_cache.get_mod_data(mod_id)
            if cached_data:
                # A cached "not found" marker is not a valid mod entry.
                if cached_data.get("_cached_not_found"):
                    logger.debug(
                        f"Mod {mod_id} is cached as 'not found', skipping API call"
                    )
                    continue
                mod_details[mod_id] = cached_data
            else:
                mods_to_fetch.append(mod_id)
        return mod_details, mods_to_fetch

    def read_validation_cache(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None,
        validation_results: dict[str, dict[str, Any]],
    ) -> tuple[list[str], bool]:
        """Split mod_ids into cached results and ids needing a fetch.

        Fills ``validation_results`` with cache hits (reporting progress
        as it goes) and returns ``(mods_to_validate, use_cache)``.

        Args:
            mod_ids: Workshop mod IDs to validate.
            progress_callback: Optional callback invoked as (done, total)
                for each cache hit.
            validation_results: Mapping updated in place with cache hits.

        Returns:
            The mod IDs still requiring a fetch and whether caching is
            enabled.

        """
        use_cache = self._cache_enabled()

        if not use_cache:
            return list(mod_ids), use_cache

        cache_service = self._cache_service()
        mods_cache = self._mods_cache_service()
        mods_to_validate: list[str] = []
        for mod_id in mod_ids:
            cache_key = f"{VALIDATION_CACHE_PREFIX}{mod_id}"
            cached_result = cache_service.get_domain("mods", cache_key)
            if cached_result is None and mods_cache is not None:
                candidate = mods_cache.get_mod_data(cache_key)
                if isinstance(candidate, dict) and "valid" in candidate:
                    cached_result = candidate
            if cached_result:
                validation_results[mod_id] = cached_result
                if progress_callback:
                    progress_callback(len(validation_results), len(mod_ids))
            else:
                mods_to_validate.append(mod_id)
        return mods_to_validate, use_cache

    @staticmethod
    def assemble_validation_results(
        *,
        mods_to_validate: list[str],
        mod_details: dict[str, Any],
        failed_ids: set[str],
        app_id: str,
        use_cache: bool,
        total_count: int,
        validation_results: dict[str, dict[str, Any]],
        progress_callback: Callable[[int, int], None] | None,
    ) -> dict[str, Any]:
        """Build per-mod validation results from fetched details.

        Args:
            mods_to_validate: Mod IDs that were fetched from the API.
            mod_details: Details returned by the API per mod ID.
            failed_ids: Mod IDs whose API request failed.
            app_id: Expected DayZ application ID.
            use_cache: Whether results may be persisted to the cache.
            total_count: Total number of requested mod IDs.
            validation_results: Mapping updated in place with results.
            progress_callback: Optional callback invoked as (done, total).

        Returns:
            The new cache items to persist (``api_error`` results are
            transient and never cached).

        """
        new_cache_items: dict[str, Any] = {}

        for mod_id in mods_to_validate:
            result: dict[str, Any] = {
                "valid": False,
                "error_type": None,
                "error_message": None,
                "details": None,
            }

            if mod_id not in mod_details:
                if mod_id in failed_ids:
                    # The API request itself failed: the mod status is
                    # unknown, it must not be reported as "not found".
                    result["error_type"] = "api_error"
                    result["error_message"] = (
                        "Steam API request failed; mod status unknown"
                    )
                elif not str(mod_id).isdigit():
                    # The mod ID is not a numeric Workshop ID; it was never
                    # sent to the API, so it is invalid, not "not found".
                    result["error_type"] = "invalid_mod_id"
                    result["error_message"] = f"Invalid mod ID: {mod_id}"
                else:
                    # If mod is missing from details but we successfully queried the API,
                    # it means the mod doesn't exist or is hidden/removed.
                    # We treat this as "not_found" rather than a generic "api_error".
                    result["error_type"] = "not_found"
                    result["error_message"] = "Mod not found in Steam Workshop response"
            else:
                details = mod_details[mod_id]
                result["details"] = details
                if details.get("result") != 1:
                    result["error_type"] = "not_found"
                    result["error_message"] = "Mod does not exist or is hidden"
                elif str(details.get("consumer_app_id", "")) != app_id:
                    result["error_type"] = "not_dayz"
                    result["error_message"] = "Mod is not for DayZ"
                else:
                    result["valid"] = True

            validation_results[mod_id] = result
            # api_error is transient: never cache it, or a recovered API
            # would keep reporting failures until the TTL expires.
            if use_cache and result["error_type"] != "api_error":
                new_cache_items[f"{VALIDATION_CACHE_PREFIX}{mod_id}"] = result

            if progress_callback:
                progress_callback(len(validation_results), total_count)

        return new_cache_items

    def store_validation_results(self, new_cache_items: dict[str, Any]) -> None:
        """Persist validation results into the SQLite mods cache.

        Args:
            new_cache_items: Cache items keyed by validation cache key.

        """
        with self._cache_lock_sync:
            mods_cache = self._mods_cache_service()
            if mods_cache:
                # Validation results are stored under their own
                # "mod_validation_" key prefix so they never overwrite
                # the mod details entries sharing the same workshop_id.
                batch_stats = mods_cache.set_mods_batch(
                    dict(new_cache_items), ttl_seconds=VALIDATION_CACHE_TTL
                )
                logger.debug(
                    f"Cached {batch_stats['stored']} validation results in SQLite"
                )

    async def store_validation_results_async(
        self, new_cache_items: dict[str, Any]
    ) -> None:
        """Persist validation results into the SQLite mods cache asynchronously.

        Args:
            new_cache_items: Cache items keyed by validation cache key.

        """
        async with self._cache_lock:
            mods_cache = self._mods_cache_service()
            if mods_cache:
                batch_stats = mods_cache.set_mods_batch(
                    dict(new_cache_items), ttl_seconds=VALIDATION_CACHE_TTL
                )
                logger.debug(
                    f"Cached {batch_stats['stored']} validation results in SQLite"
                )

    def validate_mods(
        self,
        *,
        mod_ids: list[str],
        app_id: str,
        fetch_details: Callable[[list[str], set[str]], dict[str, Any]],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Validate mod IDs using cached results and fetched details.

        Args:
            mod_ids: Workshop mod IDs to validate.
            app_id: Expected DayZ application ID.
            fetch_details: Callable taking the mod IDs to fetch and a set
                collecting failed mod IDs, returning fetched details.
            progress_callback: Optional callback invoked as (done, total).

        Returns:
            Per-mod validation results keyed by mod ID.

        """
        if not mod_ids:
            return {}

        validation_results: dict[str, dict[str, Any]] = {}
        mods_to_validate, use_cache = self.read_validation_cache(
            mod_ids, progress_callback, validation_results
        )

        if not mods_to_validate:
            return validation_results

        try:
            asyncio.get_running_loop()
            # We're in an async context, cannot use sync get_mod_details
            # Return cached results without further fetching.
            logger.error(
                "Cannot execute sync validate_mods in async context: "
                "Event loop already running"
            )
            return validation_results
        except RuntimeError:
            failed_ids: set[str] = set()
            mod_details = fetch_details(mods_to_validate, failed_ids)

        new_cache_items = self.assemble_validation_results(
            mods_to_validate=mods_to_validate,
            mod_details=mod_details,
            failed_ids=failed_ids,
            app_id=app_id,
            use_cache=use_cache,
            total_count=len(mod_ids),
            validation_results=validation_results,
            progress_callback=progress_callback,
        )

        if use_cache and new_cache_items:
            self.store_validation_results(new_cache_items)

        return validation_results

    async def validate_mods_async(
        self,
        *,
        mod_ids: list[str],
        app_id: str,
        fetch_details: Callable[[list[str], set[str]], Awaitable[dict[str, Any]]],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Validate mod IDs asynchronously using cached results and fetched details.

        Args:
            mod_ids: Workshop mod IDs to validate.
            app_id: Expected DayZ application ID.
            fetch_details: Awaitable callable taking the mod IDs to fetch
                and a set collecting failed mod IDs, returning fetched
                details.
            progress_callback: Optional callback invoked as (done, total).

        Returns:
            Per-mod validation results keyed by mod ID.

        """
        if not mod_ids:
            return {}

        validation_results: dict[str, dict[str, Any]] = {}
        mods_to_validate, use_cache = self.read_validation_cache(
            mod_ids, progress_callback, validation_results
        )

        if not mods_to_validate:
            return validation_results

        failed_ids: set[str] = set()
        mod_details = await fetch_details(mods_to_validate, failed_ids)

        new_cache_items = self.assemble_validation_results(
            mods_to_validate=mods_to_validate,
            mod_details=mod_details,
            failed_ids=failed_ids,
            app_id=app_id,
            use_cache=use_cache,
            total_count=len(mod_ids),
            validation_results=validation_results,
            progress_callback=progress_callback,
        )

        if use_cache and new_cache_items:
            await self.store_validation_results_async(new_cache_items)

        return validation_results

    def clear_cache(self, mod_ids: list[str]) -> None:
        """Clear cache entries for specified mod IDs."""
        self.clear_cache_batch(mod_ids)

    def clear_cache_batch(self, mod_ids: list[str]) -> None:
        """Clear cache entries for the specified mod IDs in batch.

        Args:
            mod_ids: Workshop mod IDs to purge from the cache.

        """
        if not mod_ids:
            return

        self._purge_mod_entries(mod_ids)
        logger.info(
            f"Cleared all mods cache entries for {len(mod_ids)} mods in batch operation"
        )

    async def clear_cache_async(self, mod_ids: list[str]) -> None:
        """Async version of clear_cache.

        Args:
            mod_ids: Workshop mod IDs to purge from the cache.

        """
        await self.clear_cache_batch_async(mod_ids)

    async def clear_cache_batch_async(self, mod_ids: list[str]) -> None:
        """Async version of clear_cache_batch.

        Args:
            mod_ids: Workshop mod IDs to purge from the cache.

        """
        if not mod_ids:
            return

        self._purge_mod_entries(mod_ids)
        logger.info(
            f"Cleared all mods cache entries for {len(mod_ids)} mods in batch operation"
        )

    def _purge_mod_entries(self, mod_ids: list[str]) -> None:
        """Delete mod detail and validation entries from the mods cache."""
        mods_cache = self._mods_cache_service()
        if mods_cache is None:
            return

        for mod_id in mod_ids:
            # The mod details are served by the mods cache service: it has to
            # be cleared as well, otherwise a forced refresh keeps serving the
            # stale entries.
            mods_cache.delete_mod_data(mod_id)
            mods_cache.delete_mod_data(f"{VALIDATION_CACHE_PREFIX}{mod_id}")

        # Verify the purge actually worked: a silent purge failure (wrong
        # cache layer, locked DB, ...) would serve stale data on the next
        # fetch.
        still_cached = [
            mod_id for mod_id in mod_ids if mods_cache.get_mod_data(mod_id) is not None
        ]
        if still_cached:
            logger.error(
                "Cache purge did not clear %d mod(s): %s \u2014 retrying",
                len(still_cached),
                still_cached,
            )
            for mod_id in still_cached:
                mods_cache.delete_mod_data(mod_id)
            remaining = [
                mod_id
                for mod_id in still_cached
                if mods_cache.get_mod_data(mod_id) is not None
            ]
            if remaining:
                logger.critical(
                    "Cache purge FAILED for %d mod(s) after retry: %s",
                    len(remaining),
                    remaining,
                )
