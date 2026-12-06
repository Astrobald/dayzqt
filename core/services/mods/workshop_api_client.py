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
        mods_to_fetch = []

        if use_cache:
            # Use ModsCacheService if available
            if self.mods_cache_service:
                for mod_id in mod_ids:
                    cached_data = self.mods_cache_service.get_mod_data(mod_id)
                    if cached_data:
                        # Check if this is a cached "not found" marker
                        if cached_data.get("_cached_not_found"):
                            logger.debug(
                                f"Mod {mod_id} is cached as 'not found', skipping API call"
                            )
                            # Don't add to mod_details - it's not a valid mod
                            continue
                        mod_details[mod_id] = cached_data
                    else:
                        mods_to_fetch.append(mod_id)
        else:
            mods_to_fetch = mod_ids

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
                            headers={
                                "Content-Type": "application/x-www-form-urlencoded"
                            },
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

            if response is None or response.status_code != 200:
                logger.warning(
                    f"\u26a0\ufe0f Skipping batch {current_batch} after retries."
                )
                if failed_mod_ids is not None:
                    failed_mod_ids.update(str(m) for m in batch)
                continue

            # Guard against oversized responses (DoS protection)
            _headers = getattr(response, "headers", {}) or {}
            try:
                content_length = int(_headers.get("Content-Length", 0))
            except (TypeError, ValueError):
                content_length = 0
            if content_length > MAX_JSON_RESPONSE_SIZE:
                logger.warning(
                    f"\u26a0\ufe0f Response too large ({content_length} bytes) "
                    f"for batch {current_batch}, skipping"
                )
                if failed_mod_ids is not None:
                    failed_mod_ids.update(str(m) for m in batch)
                continue

            response_data = response.json

            # Minimal validation of response structure
            if not isinstance(response_data, dict):
                logger.warning(
                    f"\u26a0\ufe0f Unexpected response type for batch "
                    f"{current_batch}: expected dict, got {type(response_data).__name__}"
                )
                if failed_mod_ids is not None:
                    failed_mod_ids.update(str(m) for m in batch)
                continue
            response_inner = response_data.get("response")
            if not isinstance(response_inner, dict):
                logger.warning(
                    f"\u26a0\ufe0f Missing or invalid 'response' key for batch "
                    f"{current_batch}"
                )
                if failed_mod_ids is not None:
                    failed_mod_ids.update(str(m) for m in batch)
                continue
            published_details = response_inner.get("publishedfiledetails")
            if not isinstance(published_details, list):
                logger.warning(
                    f"\u26a0\ufe0f Missing or invalid 'publishedfiledetails' "
                    f"for batch {current_batch}"
                )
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

            for result in results:
                if not isinstance(result, dict):
                    logger.warning(
                        f"\u26a0\ufe0f Skipping non-dict entry in "
                        f"publishedfiledetails for batch {current_batch}"
                    )
                    continue
                mod_id = str(result.get("publishedfileid", ""))
                if mod_id:
                    mod_details[mod_id] = result

                    if use_cache:
                        async with self._cache_lock:
                            if self.mods_cache_service:
                                self.mods_cache_service.set_mod_data(
                                    mod_id,
                                    result,
                                    ttl_seconds=self.MOD_DETAILS_CACHE_TTL,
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
        return await self._update_subscriptions(
            mod_ids,
            endpoint="IPublishedFileService/Subscribe/v1/",
            action="Subscribe",
            action_lower="subscribe",
            success_message="Subscribed to mod {}",
            error_verb="subscribe to",
            report_key="subscribed",
            progress_callback=progress_callback,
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
        return await self._update_subscriptions(
            mod_ids,
            endpoint="IPublishedFileService/Unsubscribe/v1/",
            action="Unsubscribe",
            action_lower="unsubscribe",
            success_message="Unsubscribed from mod {}",
            error_verb="unsubscribe from",
            report_key="unsubscribed",
            progress_callback=progress_callback,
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
        normalized = [str(mod_id) for mod_id in mod_ids]
        report: dict[str, Any] = {
            report_key: [],
            "failed": {},
            "skipped": [],
            "total": len(normalized),
        }

        api_key = self.preferences_controller.get("steam_api_key")
        if not api_key:
            logger.warning(
                f"Cannot {action_lower}: Steam API key not configured "
                f"({len(normalized)} mod(s) skipped)"
            )
            report["skipped"] = normalized
            return report

        valid_mod_ids = [
            mod_id for mod_id in normalized if self.validate_mod_id_format(mod_id)[0]
        ]
        report["skipped"] = [
            mod_id for mod_id in normalized if mod_id not in valid_mod_ids
        ]

        for index, mod_id in enumerate(valid_mod_ids, start=1):
            try:
                await SteamRateLimitService.acquire("workshop", action)

                async with self._api_semaphore:
                    if self.steam_api is None:
                        raise RuntimeError("Steam API client not available")

                    response = await self.steam_api.post(
                        endpoint,
                        data={
                            "key": str(api_key),
                            "publishedfileid": mod_id,
                            "appid": self._app_id,
                        },
                    )

                if response.status_code != 200:
                    report["failed"][mod_id] = f"HTTP {response.status_code}"
                    logger.warning(
                        f"{action} failed for mod {mod_id}: "
                        f"HTTP {response.status_code}"
                    )
                else:
                    report[report_key].append(mod_id)
                    logger.info(success_message.format(mod_id))
                    await asyncio.sleep(0.1)

            except (OSError, RuntimeError, ConnectionError) as e:
                report["failed"][mod_id] = str(e)
                logger.error(f"Failed to {error_verb} mod {mod_id}: {e}")

            if progress_callback:
                progress_callback(index, len(valid_mod_ids))

        logger.info(
            f"{action} report: {len(report[report_key])} ok, "
            f"{len(report['failed'])} failed, "
            f"{len(report['skipped'])} skipped"
        )
        return report

    def validate_mods(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Validate a list of workshop mod IDs by checking their existence and DayZ compatibility.

        Returns a dictionary with validation results for each mod.
        """
        if not mod_ids:
            return {}

        validation_results: dict[str, dict[str, Any]] = {}
        use_cache = self.preferences_controller.get("mod_cache_enabled", True)

        if use_cache:
            cached_results = {}
            mods_to_validate = []
            for mod_id in mod_ids:
                cache_key = f"mod_validation_{mod_id}"
                cached_result = self.cache_service.get_domain("mods", cache_key)
                if cached_result is None and self.mods_cache_service is not None:
                    candidate = self.mods_cache_service.get_mod_data(cache_key)
                    if isinstance(candidate, dict) and "valid" in candidate:
                        cached_result = candidate
                if cached_result:
                    cached_results[mod_id] = cached_result
                else:
                    mods_to_validate.append(mod_id)
            for mod_id, cached_result in cached_results.items():
                validation_results[mod_id] = cached_result
                if progress_callback:
                    progress_callback(len(validation_results), len(mod_ids))
        else:
            mods_to_validate = mod_ids

        if not mods_to_validate:
            return validation_results

        # Check if we're in an async context
        import asyncio

        try:
            asyncio.get_running_loop()
            # We're in an async context, cannot use sync get_mod_details
            # Return empty dict to indicate error
            logger.error(
                "Cannot execute sync validate_mods in async context: Event loop already running"
            )
            return validation_results
        except RuntimeError:
            # No event loop running, safe to use sync version
            failed_ids: set[str] = set()
            mod_details = self.get_mod_details(
                mods_to_validate, failed_mod_ids=failed_ids
            )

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
                elif str(details.get("consumer_app_id", "")) != self._app_id:
                    result["error_type"] = "not_dayz"
                    result["error_message"] = "Mod is not for DayZ"
                else:
                    result["valid"] = True

            validation_results[mod_id] = result
            # api_error is transient: never cache it, or a recovered API
            # would keep reporting failures until the TTL expires.
            if use_cache and result["error_type"] != "api_error":
                new_cache_items[f"mod_validation_{mod_id}"] = result

            if progress_callback:
                progress_callback(len(validation_results), len(mod_ids))

        if use_cache and new_cache_items:
            with self._cache_lock_sync:
                if self.mods_cache_service:
                    # Validation results are stored under their own
                    # "mod_validation_" key prefix so they never overwrite
                    # the mod details entries sharing the same workshop_id.
                    batch_stats = self.mods_cache_service.set_mods_batch(
                        dict(new_cache_items), ttl_seconds=3600
                    )
                    logger.debug(
                        f"Cached {batch_stats['stored']} validation results in SQLite"
                    )

        return validation_results

    async def validate_mods_async(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Async version of validate_mods.

        Validates a list of workshop mod IDs by checking their existence and DayZ compatibility.
        Returns a dictionary with validation results for each mod.
        """
        if not mod_ids:
            return {}

        validation_results: dict[str, dict[str, Any]] = {}
        use_cache = self.preferences_controller.get("mod_cache_enabled", True)

        if use_cache:
            cached_results = {}
            mods_to_validate = []
            for mod_id in mod_ids:
                cache_key = f"mod_validation_{mod_id}"
                cached_result = self.cache_service.get_domain("mods", cache_key)
                if cached_result is None and self.mods_cache_service is not None:
                    candidate = self.mods_cache_service.get_mod_data(cache_key)
                    if isinstance(candidate, dict) and "valid" in candidate:
                        cached_result = candidate
                if cached_result:
                    cached_results[mod_id] = cached_result
                else:
                    mods_to_validate.append(mod_id)
            for mod_id, cached_result in cached_results.items():
                validation_results[mod_id] = cached_result
                if progress_callback:
                    progress_callback(len(validation_results), len(mod_ids))
        else:
            mods_to_validate = mod_ids

        if not mods_to_validate:
            return validation_results

        failed_ids: set[str] = set()
        mod_details = await self.get_mod_details_async(
            mods_to_validate, failed_mod_ids=failed_ids
        )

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
                else:
                    result["error_type"] = "not_found"
                    result["error_message"] = "Mod not found in Steam Workshop response"
            else:
                details = mod_details[mod_id]
                result["details"] = details
                if details.get("result") != 1:
                    result["error_type"] = "not_found"
                    result["error_message"] = "Mod does not exist or is hidden"
                elif str(details.get("consumer_app_id", "")) != self._app_id:
                    result["error_type"] = "not_dayz"
                    result["error_message"] = "Mod is not for DayZ"
                else:
                    result["valid"] = True

            validation_results[mod_id] = result
            # api_error is transient: never cache it, or a recovered API
            # would keep reporting failures until the TTL expires.
            if use_cache and result["error_type"] != "api_error":
                new_cache_items[f"mod_validation_{mod_id}"] = result

            if progress_callback:
                progress_callback(len(validation_results), len(mod_ids))

        if use_cache and new_cache_items:
            async with self._cache_lock:
                if self.mods_cache_service:
                    batch_stats = self.mods_cache_service.set_mods_batch(
                        dict(new_cache_items), ttl_seconds=3600
                    )
                    logger.debug(
                        f"Cached {batch_stats['stored']} validation results in SQLite"
                    )

        return validation_results

    async def clear_cache_async(self, mod_ids: list[str]) -> None:
        """Async version of clear_cache.

        Clears cache entries for specified mod IDs.
        """
        await self.clear_cache_batch_async(mod_ids)

    async def clear_cache_batch_async(self, mod_ids: list[str]) -> None:
        """Async version of clear_cache_batch.

        Clears cache entries for the specified mod IDs in batch for better performance.
        """
        if not mod_ids:
            return

        # Clear all mod entries using individual delete calls (ICacheService interface limitation)
        for mod_id in mod_ids:
            self.cache_service.delete(f"mods:mod_{mod_id}")
            self.cache_service.delete(f"mods:mod_validation_{mod_id}")
            # The mod details are served by the mods cache service: it has to
            # be cleared as well, otherwise a forced refresh keeps serving the
            # stale entries.
            if self.mods_cache_service is not None:
                self.mods_cache_service.delete_mod_data(mod_id)
                self.mods_cache_service.delete_mod_data(f"mod_validation_{mod_id}")

        # Verify the purge actually worked: a silent purge failure (wrong
        # cache layer, locked DB, ...) would serve stale data on the next
        # fetch and reintroduce the R23 bug.
        if self.mods_cache_service is not None:
            still_cached = [
                mod_id
                for mod_id in mod_ids
                if self.mods_cache_service.get_mod_data(mod_id) is not None
            ]
            if still_cached:
                logger.error(
                    "Cache purge did not clear %d mod(s): %s — retrying",
                    len(still_cached),
                    still_cached,
                )
                for mod_id in still_cached:
                    self.mods_cache_service.delete_mod_data(mod_id)
                # Final check
                remaining = [
                    mod_id
                    for mod_id in still_cached
                    if self.mods_cache_service.get_mod_data(mod_id) is not None
                ]
                if remaining:
                    logger.critical(
                        "Cache purge FAILED for %d mod(s) after retry: %s",
                        len(remaining),
                        remaining,
                    )

        logger.info(
            f"Cleared all mods cache entries for {len(mod_ids)} mods in batch operation"
        )

    def clear_cache(self, mod_ids: list[str]) -> None:
        """Clear cache entries for specified mod IDs."""
        self.clear_cache_batch(mod_ids)

    def clear_cache_batch(self, mod_ids: list[str]) -> None:
        """Clear cache entries for the specified mod IDs in batch for better performance."""
        if not mod_ids:
            return

        # Clear all mod entries using individual delete calls (ICacheService interface limitation)
        for mod_id in mod_ids:
            self.cache_service.delete(f"mods:mod_{mod_id}")
            self.cache_service.delete(f"mods:mod_validation_{mod_id}")
            # The mod details are served by the mods cache service: it has to
            # be cleared as well, otherwise a forced refresh keeps serving the
            # stale entries.
            if self.mods_cache_service is not None:
                self.mods_cache_service.delete_mod_data(mod_id)
                self.mods_cache_service.delete_mod_data(f"mod_validation_{mod_id}")

        # Verify the purge actually worked (see clear_cache_batch_async).
        if self.mods_cache_service is not None:
            still_cached = [
                mod_id
                for mod_id in mod_ids
                if self.mods_cache_service.get_mod_data(mod_id) is not None
            ]
            if still_cached:
                logger.error(
                    "Cache purge did not clear %d mod(s): %s — retrying",
                    len(still_cached),
                    still_cached,
                )
                for mod_id in still_cached:
                    self.mods_cache_service.delete_mod_data(mod_id)
                remaining = [
                    mod_id
                    for mod_id in still_cached
                    if self.mods_cache_service.get_mod_data(mod_id) is not None
                ]
                if remaining:
                    logger.critical(
                        "Cache purge FAILED for %d mod(s) after retry: %s",
                        len(remaining),
                        remaining,
                    )

        logger.info(
            f"Cleared all mods cache entries for {len(mod_ids)} mods in batch operation"
        )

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
