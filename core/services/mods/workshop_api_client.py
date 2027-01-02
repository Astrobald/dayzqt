"""Steam Workshop API Client Module.

This module provides a client for fetching mod metadata from Steam Workshop
API. It implements both sync and async interfaces, supports caching,
and includes validation for mod IDs and DayZ compatibility.

Classes:
    WorkshopAPIClient: Service for interacting with the Steam Workshop API.

Note:
    This client uses async HTTP requests with semaphore-based rate limiting
    and ModsCacheService for caching.

"""

import asyncio
from collections.abc import Callable
from typing import Any, ClassVar

from core.interfaces.infrastructure_interfaces import (
    ICacheService,
    IPreferencesController,
)
from core.interfaces.steam_interfaces import IWorkshopAPIClient
from core.interfaces.steam_interfaces_async import IWorkshopAPIClientAsync
from core.services.cache.mods_cache_service import ModsCacheService
from core.services.mods.workshop_batch_parser import WorkshopBatchParser
from core.services.mods.workshop_details_cache import WorkshopDetailsCache
from core.services.mods.workshop_subscription_service import (
    WorkshopSubscriptionService,
)
from core.services.network.async_http_client import AsyncHttpClient, RestClient
from core.services.steam.steam_rate_limit_service import SteamRateLimitService
from core.utils.game_app_id import get_game_app_id
from core.utils.mod_id_rules import (
    MAX_MOD_ID_DIGITS,
    MIN_MOD_ID_DIGITS,
    is_valid_mod_id_format,
)
from core.utils.safe_logging import get_safe_logger

# Create a module-level logger with sanitization
logger = get_safe_logger(__name__)

# Retry configuration (mirrors SteamUserAPIClient)
WORKSHOP_API_MAX_RETRIES = 3
WORKSHOP_API_BASE_DELAY = 1.0  # seconds
WORKSHOP_API_MAX_DELAY = 10.0  # seconds
WORKSHOP_API_RETRYABLE_STATUS = (429, 500, 502, 503, 504)
MAX_JSON_RESPONSE_SIZE = 10 * 1024 * 1024  # 10 MB


class WorkshopAPIClient(IWorkshopAPIClient, IWorkshopAPIClientAsync):
    """Service for interacting with the Steam Workshop API.

    Implements both sync (legacy) and async interfaces for fetching mod
    metadata, validating mods, and managing user subscriptions. Uses
    semaphore-based rate limiting and supports multiple cache backends.

    Attributes:
        MOD_DETAILS_CACHE_TTL: Cache TTL for mod details (1 hour).
        NOT_FOUND_CACHE_TTL: Cache TTL for "not found" results (1 hour).
        NOT_FOUND_MARKER: Marker for cached "not found" results.
        preferences_controller: IPreferencesController for user preferences.
        cache_service: ICacheService for caching.
        mods_cache_service: Optional ModsCacheService for SQLite-based caching.
        http_client: Optional AsyncHttpClient for HTTP requests.
        steam_api: Optional RestClient for Steam API interactions.
        _api_semaphore: Semaphore for rate limiting (max 10 concurrent requests).

    """

    MOD_DETAILS_CACHE_TTL = 3600  # 1 hour
    NOT_FOUND_CACHE_TTL = 3600  # 1 hour for "not found" results (shorter TTL)
    NOT_FOUND_MARKER: ClassVar[dict[str, Any]] = {
        "result": 0,
        "not_found": True,
        "_cached_not_found": True,
    }

    @staticmethod
    def validate_mod_id_format(mod_id: str) -> tuple[bool, str]:
        """Validate the format of a Steam Workshop mod ID.

        Args:
            mod_id (str): The mod ID to validate.

        Returns:
            tuple[bool, str]: (is_valid, message)
                - (True, "") : Valid mod ID, no issues
                - (True, "Warning: ...") : Valid but unusual length
                - (False, "Error: ...") : Invalid mod ID

        Validation rules:
            - Must be 8-12 digits
            - Must contain only digits
            - 9-10 digits: Standard (recommended)
            - 8 or 11-12 digits: Valid but unusual (warning)

        """
        if not mod_id:
            logger.debug("Mod ID validation failed: empty mod_id")
            return False, "Error: Mod ID cannot be empty"

        mod_id = str(mod_id)
        if not mod_id.isdigit():
            logger.debug(
                f"Mod ID validation failed: non-numeric characters in '{mod_id}'"
            )
            return False, "Error: Mod ID must contain only digits"

        if not is_valid_mod_id_format(mod_id):
            logger.debug(
                f"Mod ID validation failed: invalid length {len(mod_id)} for '{mod_id}'"
            )
            return (
                False,
                f"Error: Mod ID must be {MIN_MOD_ID_DIGITS}-"
                f"{MAX_MOD_ID_DIGITS} digits long",
            )

        # Steam Workshop IDs are typically 9-10 digits for recent items;
        # the boundaries are valid but unusual and reported as warnings.
        if len(mod_id) == MIN_MOD_ID_DIGITS:
            logger.info(
                f"Mod ID validation: unusual length ({MIN_MOD_ID_DIGITS} digits) "
                f"for '{mod_id}'"
            )
            return (
                True,
                f"Warning: Mod ID is {MIN_MOD_ID_DIGITS} digits "
                "(unusually short for modern mods)",
            )
        for boundary in (11, MAX_MOD_ID_DIGITS):
            if len(mod_id) == boundary:
                logger.info(
                    f"Mod ID validation: unusual length ({boundary} digits) "
                    f"for '{mod_id}'"
                )
                return (
                    True,
                    f"Warning: Mod ID is {boundary} digits (may be invalid format)",
                )

        logger.debug(f"Mod ID validation passed for '{mod_id}'")
        return True, ""

    def __init__(
        self,
        preferences_controller: IPreferencesController,
        cache_service: ICacheService,
        mods_cache_service: ModsCacheService | None = None,
        http_client: AsyncHttpClient | None = None,
    ):
        """Initialize the WorkshopAPIClient."""
        self.preferences_controller = preferences_controller
        self._app_id = get_game_app_id(self.preferences_controller)
        self.cache_service = cache_service
        self.mods_cache_service = mods_cache_service

        # Semaphore to limit concurrent API requests (max 10 concurrent requests)
        self._api_semaphore = asyncio.Semaphore(10)
        self._cache_lock = asyncio.Lock()
        import threading

        self._cache_lock_sync = threading.Lock()
        self._batch_parser = WorkshopBatchParser(
            cache_lock=self._cache_lock,
            mods_cache_service=lambda: self.mods_cache_service,
            mod_details_cache_ttl=lambda: self.MOD_DETAILS_CACHE_TTL,
            max_response_size=lambda: MAX_JSON_RESPONSE_SIZE,
        )
        self._details_cache = WorkshopDetailsCache(
            cache_enabled=lambda: bool(
                self.preferences_controller.get("mod_cache_enabled", True)
            ),
            cache_service=lambda: self.cache_service,
            mods_cache_service=lambda: self.mods_cache_service,
            cache_lock=self._cache_lock,
            cache_lock_sync=self._cache_lock_sync,
        )
        self._subscription_service = WorkshopSubscriptionService(
            api_key=lambda: self.preferences_controller.get("steam_api_key"),
            app_id=lambda: self._app_id,
            steam_api=lambda: self.steam_api,
            api_semaphore=self._api_semaphore,
            acquire_rate_limit=lambda action: SteamRateLimitService.acquire(
                "workshop", action
            ),
            is_valid_mod_id=lambda mod_id: self.validate_mod_id_format(mod_id)[0],
            sleep=lambda delay: asyncio.sleep(delay),
        )

        # Initialize async HTTP client if not provided
        if http_client is None:
            logger.warning("AsyncHttpClient not provided - using fallback mode")
            self.http_client = None
            self.steam_api = None
        else:
            self.http_client = http_client
            # Create REST client for Steam API
            self.steam_api = RestClient(
                "https://api.steampowered.com", self.http_client
            )

    def get_mod_details(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
        force_refresh: bool = False,
        failed_mod_ids: set[str] | None = None,
    ) -> dict[str, Any]:
        """Get mod details synchronously (sync version of get_mod_details_async).

        Note: This method blocks the calling thread. Use with caution.
        Required by the IWorkshopAPIClient interface.
        """
        if self.http_client:
            # Check if we're already in an event loop
            import asyncio

            try:
                asyncio.get_running_loop()
                # We're in an async context, cannot use asyncio.run()
                # Return empty dict to indicate error
                logger.error(
                    "Cannot execute async method synchronously: Event loop already running"
                )
                return {}
            except RuntimeError:
                # No event loop running, safe to use asyncio.run()
                return asyncio.run(
                    self.get_mod_details_async(
                        mod_ids, progress_callback, force_refresh, failed_mod_ids
                    )
                )
        else:
            # Fallback (should not happen with correct dependency injection)
            logger.error("Cannot execute async method synchronously: No HTTP client")
            return {}

    async def get_mod_details_async(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
        force_refresh: bool = False,
        failed_mod_ids: set[str] | None = None,
    ) -> dict[str, Any]:
        """Fetch detailed information for a list of mod IDs from the Steam Workshop API.

        using a cache to avoid redundant API calls. Cache usage is controlled by
        the 'mod_cache_enabled' preference.
        """
        # Direct async implementation
        return await self._get_mod_details_async_impl(
            mod_ids, progress_callback, force_refresh, failed_mod_ids
        )

    def _collect_cached_mod_details(
        self, mod_ids: list[str]
    ) -> tuple[dict[str, Any], list[str]]:
        """Collect cache hits for mod IDs, returning the misses to fetch."""
        return self._details_cache.collect_cached_mod_details(mod_ids)

    async def _absorb_batch_results(
        self,
        results: list[Any],
        mod_details: dict[str, Any],
        use_cache: bool,
        current_batch: int,
    ) -> None:
        """Store parsed API results into mod details and optionally the cache."""
        await self._batch_parser.absorb_results(
            results, mod_details, use_cache, current_batch
        )

    def _parse_batch_response(
        self, response: Any, current_batch: int
    ) -> list[dict[str, Any]] | None:
        """Extract mod result entries from a batch response.

        Returns None (after logging) when the response is missing,
        too large, or malformed.
        """
        return self._batch_parser.parse_response(response, current_batch)

    async def _request_workshop_batch(
        self, params: dict[str, Any], current_batch: int
    ) -> Any | None:
        """POST a batch to the Steam API, retrying transient failures."""
        response = None
        for attempt in range(WORKSHOP_API_MAX_RETRIES + 1):
            try:
                await SteamRateLimitService.acquire(
                    "workshop", "GetPublishedFileDetails"
                )

                async with self._api_semaphore:
                    if self.steam_api is None:
                        raise RuntimeError("Steam API client not available")

                    response = await self.steam_api.post(
                        "ISteamRemoteStorage/GetPublishedFileDetails/v0001/",
                        data=params,
                        headers={"Content-Type": "application/x-www-form-urlencoded"},
                    )

                if response.status_code in WORKSHOP_API_RETRYABLE_STATUS:
                    retry_after = 0
                    if response.status_code == 429:
                        retry_after_raw = response.headers.get("Retry-After", 0)
                        try:
                            retry_after = int(retry_after_raw)
                        except (TypeError, ValueError):
                            retry_after = 0
                    logger.warning(
                        f"\u26a0\ufe0f Steam API retryable error HTTP "
                        f"{response.status_code} for batch {current_batch} "
                        f"(attempt {attempt + 1}/{WORKSHOP_API_MAX_RETRIES + 1})"
                    )
                    if attempt < WORKSHOP_API_MAX_RETRIES:
                        if retry_after > 0:
                            logger.warning(
                                f"Rate limited (429). Retry-After: {retry_after}s"
                            )
                            await asyncio.sleep(retry_after)
                        else:
                            delay = min(
                                WORKSHOP_API_BASE_DELAY * (2**attempt),
                                WORKSHOP_API_MAX_DELAY,
                            )
                            await asyncio.sleep(delay)
                        continue
                    else:
                        logger.error(
                            f"Steam API failed after {WORKSHOP_API_MAX_RETRIES} "
                            f"retries for batch {current_batch}"
                        )
                        response = None
                        break
                elif response.status_code != 200:
                    logger.error(
                        f"Steam API returned non-retryable HTTP "
                        f"{response.status_code} for batch {current_batch}"
                    )
                    response = None
                    break

                # Success
                break

            except (OSError, RuntimeError, ValueError, TypeError) as e:
                if attempt < WORKSHOP_API_MAX_RETRIES:
                    delay = min(
                        WORKSHOP_API_BASE_DELAY * (2**attempt),
                        WORKSHOP_API_MAX_DELAY,
                    )
                    logger.warning(
                        f"Steam API transient error for batch "
                        f"{current_batch}: {e}. Retrying in {delay:.1f}s "
                        f"(attempt {attempt + 1}/{WORKSHOP_API_MAX_RETRIES + 1})"
                    )
                    await asyncio.sleep(delay)
                else:
                    logger.error(
                        f"Steam API request failed after "
                        f"{WORKSHOP_API_MAX_RETRIES} retries for batch "
                        f"{current_batch}: {e}"
                    )
                    response = None
                    break
        return response

    async def _get_mod_details_async_impl(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
        force_refresh: bool = False,
        failed_mod_ids: set[str] | None = None,
    ) -> dict[str, Any]:
        """Async implementation to retrieve mod details."""
        if not mod_ids:
            return {}

        use_cache = self.preferences_controller.get("mod_cache_enabled", True)
        logger.info(f"Mod details cache is {'ENABLED' if use_cache else 'DISABLED'}.")

        if force_refresh:
            logger.info("Force refresh enabled, clearing cache for requested mods.")
            self.clear_cache_batch(mod_ids)

        mod_details: dict[str, Any] = {}
        mods_to_fetch: list[str] = []
        if use_cache:
            mod_details, mods_to_fetch = self._collect_cached_mod_details(mod_ids)
        else:
            mods_to_fetch = list(mod_ids)

        if progress_callback:
            progress_callback(len(mod_details), len(mod_ids))

        if not mods_to_fetch:
            logger.debug(
                f"Fetched details for {len(mod_ids)} mod(s) entirely from cache."
            )
            return mod_details

        # Fetch remaining mods from API
        logger.info(f"Fetching details for {len(mods_to_fetch)} mod(s) from Steam API.")
        steam_api_key = self.preferences_controller.get("steam_api_key")
        batch_size = 50  # Steam API limit

        # Filter out non-numeric mod IDs (e.g., 'A2S') that are not valid Steam Workshop IDs
        valid_mod_ids = [mod_id for mod_id in mods_to_fetch if str(mod_id).isdigit()]

        if len(valid_mod_ids) < len(mods_to_fetch):
            invalid_ids = set(mods_to_fetch) - set(valid_mod_ids)
            logger.debug(
                f"Filtered out {len(invalid_ids)} non-numeric mod IDs: {invalid_ids}"
            )

        for i in range(0, len(valid_mod_ids), batch_size):
            batch = valid_mod_ids[i : i + batch_size]
            current_batch = i // batch_size + 1

            params: dict[str, Any] = {"itemcount": len(batch)}
            for j, mod_id in enumerate(batch):
                params[f"publishedfileids[{j}]"] = mod_id

            if steam_api_key:
                params["key"] = str(steam_api_key)

            response = None
            response = await self._request_workshop_batch(params, current_batch)
            if response is None or response.status_code != 200:
                logger.warning(
                    f"\u26a0\ufe0f Skipping batch {current_batch} after retries."
                )
                if failed_mod_ids is not None:
                    failed_mod_ids.update(str(m) for m in batch)
                continue

            published_details = self._parse_batch_response(response, current_batch)
            if published_details is None:
                if failed_mod_ids is not None:
                    failed_mod_ids.update(str(m) for m in batch)
                continue

            results_count = len(published_details)
            logger.debug(f"\U0001f50d API Response: {results_count} mod(s) retrieved")

            results = published_details

            if not results:
                logger.warning(
                    f"\u26a0\ufe0f No results in API response for batch {current_batch}"
                )
                continue

            await self._absorb_batch_results(
                results, mod_details, use_cache, current_batch
            )

            if progress_callback:
                progress_callback(len(mod_details), len(mod_ids))

            await asyncio.sleep(0.1)

        logger.info(
            f"\u2705 Successfully fetched details for {len(mod_details)} mod(s)"
        )
        return mod_details

    async def subscribe_mods(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        """Subscribe the user to Steam Workshop items.

        The Steam client only downloads workshop content the account is
        subscribed to; subscribing before triggering a download keeps
        reinstalls working after a previous unsubscription.

        Args:
            mod_ids: Workshop item IDs to subscribe to.
            progress_callback: Optional callback invoked as (done, total)
                after each attempted item.

        Returns:
            Report with keys:
                - "subscribed": mod IDs accepted by the Steam API.
                - "failed": mapping of mod ID to error message.
                - "skipped": mod IDs not attempted because the API key is
                  missing or the ID format is invalid.

        """
        return await self._subscription_service.subscribe_mods(
            mod_ids, progress_callback
        )

    async def unsubscribe_mods(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        """Unsubscribe the user from Steam Workshop items.

        Removes the subscription on the Steam account itself, which is the
        only way to stop the Steam client from re-downloading workshop
        content during game file verification.

        Args:
            mod_ids: Workshop item IDs to unsubscribe from.
            progress_callback: Optional callback invoked as (done, total)
                after each attempted item.

        Returns:
            Report with keys:
                - "unsubscribed": mod IDs accepted by the Steam API.
                - "failed": mapping of mod ID to error message.
                - "skipped": mod IDs not attempted because the API key is
                  missing or the ID format is invalid.

        """
        return await self._subscription_service.unsubscribe_mods(
            mod_ids, progress_callback
        )

    async def _update_subscriptions(
        self,
        mod_ids: list[str],
        *,
        endpoint: str,
        action: str,
        action_lower: str,
        success_message: str,
        error_verb: str,
        report_key: str,
        progress_callback: Callable[[int, int], None] | None,
    ) -> dict[str, Any]:
        """Call a Steam Workshop subscription endpoint for each mod ID.

        Args:
            mod_ids: Workshop item IDs to update.
            endpoint: Steam Web API endpoint path.
            action: Capitalized action name used in logs.
            action_lower: Lowercase action name used in log messages.
            success_message: Log template taking the mod ID.
            error_verb: Verb phrase used in the failure log message.
            report_key: Report key receiving the accepted mod IDs.
            progress_callback: Optional callback invoked as (done, total).

        Returns:
            Report with the success key, "failed" and "skipped" keys.

        """
        return await self._subscription_service.update_subscriptions(
            mod_ids,
            endpoint=endpoint,
            action=action,
            action_lower=action_lower,
            success_message=success_message,
            error_verb=error_verb,
            report_key=report_key,
            progress_callback=progress_callback,
        )

    def _read_validation_cache(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None,
        validation_results: dict[str, dict[str, Any]],
    ) -> tuple[list[str], bool]:
        """Split mod_ids into cached results and ids needing a fetch."""
        return self._details_cache.read_validation_cache(
            mod_ids, progress_callback, validation_results
        )

    @staticmethod
    def _assemble_validation_results(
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
        """Build per-mod validation results from fetched details."""
        return WorkshopDetailsCache.assemble_validation_results(
            mods_to_validate=mods_to_validate,
            mod_details=mod_details,
            failed_ids=failed_ids,
            app_id=app_id,
            use_cache=use_cache,
            total_count=total_count,
            validation_results=validation_results,
            progress_callback=progress_callback,
        )

    def validate_mods(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Validate a list of workshop mod IDs by checking their existence and DayZ compatibility.

        Returns a dictionary with validation results for each mod.
        """

        def _fetch_details(ids: list[str], failed_ids: set[str]) -> dict[str, Any]:
            return self.get_mod_details(ids, failed_mod_ids=failed_ids)

        return self._details_cache.validate_mods(
            mod_ids=mod_ids,
            app_id=self._app_id,
            fetch_details=_fetch_details,
            progress_callback=progress_callback,
        )

    async def validate_mods_async(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Async version of validate_mods.

        Validates a list of workshop mod IDs by checking their existence and DayZ compatibility.
        Returns a dictionary with validation results for each mod.
        """

        async def _fetch_details(
            ids: list[str], failed_ids: set[str]
        ) -> dict[str, Any]:
            return await self.get_mod_details_async(ids, failed_mod_ids=failed_ids)

        return await self._details_cache.validate_mods_async(
            mod_ids=mod_ids,
            app_id=self._app_id,
            fetch_details=_fetch_details,
            progress_callback=progress_callback,
        )

    async def clear_cache_async(self, mod_ids: list[str]) -> None:
        """Async version of clear_cache.

        Clears cache entries for specified mod IDs.
        """
        await self._details_cache.clear_cache_async(mod_ids)

    async def clear_cache_batch_async(self, mod_ids: list[str]) -> None:
        """Async version of clear_cache_batch.

        Clears cache entries for the specified mod IDs in batch for better performance.
        """
        await self._details_cache.clear_cache_batch_async(mod_ids)

    def clear_cache(self, mod_ids: list[str]) -> None:
        """Clear cache entries for specified mod IDs."""
        self._details_cache.clear_cache(mod_ids)

    def clear_cache_batch(self, mod_ids: list[str]) -> None:
        """Clear cache entries for the specified mod IDs in batch for better performance."""
        self._details_cache.clear_cache_batch(mod_ids)

    def detect_orphaned_mods(
        self,
        local_mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, list[str]]:
        """Detect mods that exist locally but are no longer available on Steam Workshop.

        This method identifies "orphaned" mods - mods that are installed locally but
        cannot be found on the Steam Workshop API. These could be:
        - Deleted by the author
        - Made private by the author
        - Removed by Steam for policy violations

        Args:
            local_mod_ids (List[str]): List of mod IDs installed locally.
            progress_callback (Optional[Callable[[int, int], None]]): Optional callback
                for progress updates.

        Returns:
            Dict[str, List[str]]: Dictionary with:
                - "orphaned": List of mod IDs not found on Workshop
                - "available": List of mod IDs still available on Workshop
                - "unknown": List of mod IDs whose status could not be
                  determined (API request failed)

        """
        if not local_mod_ids:
            return {"orphaned": [], "available": [], "unknown": []}

        logger.info(
            f"Checking {len(local_mod_ids)} local mods for Workshop availability..."
        )

        # Use validate_mods which already handles the "not found" detection
        validation_results = self.validate_mods(local_mod_ids, progress_callback)

        orphaned_mods: list[str] = []
        available_mods: list[str] = []
        unknown_mods: list[str] = []

        for mod_id in local_mod_ids:
            result = validation_results.get(mod_id, {})
            error_type = result.get("error_type")
            if error_type == "not_found":
                orphaned_mods.append(mod_id)
            elif error_type == "api_error":
                unknown_mods.append(mod_id)
            else:
                available_mods.append(mod_id)

        if unknown_mods:
            logger.warning(
                f"Could not determine Workshop status for {len(unknown_mods)} "
                f"mod(s) (API failure): {unknown_mods}"
            )
        if orphaned_mods:
            logger.warning(
                f"Found {len(orphaned_mods)} orphaned mod(s) not available on "
                f"Workshop: {orphaned_mods}"
            )
        else:
            logger.info("All local mods are still available on Workshop.")

        return {
            "orphaned": orphaned_mods,
            "available": available_mods,
            "unknown": unknown_mods,
        }
