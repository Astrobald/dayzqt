"""Steam User API Client Module.

This module provides an async client for interacting with the Steam User API.
It uses aiohttp for non-blocking HTTP requests to prevent UI freezes during
network operations.

Classes:
    SteamUserAPIClient: Async client for Steam User API interactions.

Note:
    The client supports connection pooling, timeout handling, and proper
    session management for efficient API communication.

"""

import asyncio
import random
from typing import Any, cast

import aiohttp
import aiohttp.client_exceptions

from core.interfaces.infrastructure_interfaces import IPreferencesController
from core.interfaces.steam_interfaces import ISteamUserAPIClient
from core.services.steam.steam_rate_limit_service import SteamRateLimitService
from core.utils.async_helpers import close_aiohttp_session
from core.utils.safe_logging import get_safe_logger

# Create a module-level logger with sanitization
logger = get_safe_logger(__name__)

# Retry configuration
STEAM_API_MAX_RETRIES = 3
STEAM_API_BASE_DELAY = 1.0  # seconds
STEAM_API_MAX_DELAY = 10.0  # seconds
STEAM_API_RETRYABLE_ERRORS = (
    aiohttp.ClientError,
    aiohttp.client_exceptions.ClientConnectorError,
    aiohttp.client_exceptions.ServerTimeoutError,
    asyncio.TimeoutError,
    OSError,
)


class SteamUserAPIClient(ISteamUserAPIClient):
    """Async client for interacting with the Steam User API.

    Provides non-blocking HTTP requests to Steam Web APIs using aiohttp.
    Supports API key validation and owned games retrieval.

    Attributes:
        preferences_controller: Controller for user preferences.
        _session: Optional aiohttp ClientSession for HTTP requests.

    """

    def __init__(self, preferences_controller: IPreferencesController):
        """Initialize the SteamUserAPIClient."""
        self.preferences_controller = preferences_controller
        self._session: aiohttp.ClientSession | None = None
        self._bound_loop: Any = None

    async def _get_session(self) -> aiohttp.ClientSession:
        """Get or create aiohttp session with connection pooling."""
        from core.utils.async_helpers import is_session_bound_loop_changed

        loop_changed, current_loop = is_session_bound_loop_changed(
            self._bound_loop, self._session
        )
        if loop_changed and self._session is not None and not self._session.closed:
            await close_aiohttp_session(self._session)
            self._session = None
            self._bound_loop = None

        if self._session is None or self._session.closed:
            connector = aiohttp.TCPConnector(
                limit=100,
                limit_per_host=10,
                keepalive_timeout=30,
                enable_cleanup_closed=True,
            )
            self._session = aiohttp.ClientSession(
                connector=connector,
                timeout=aiohttp.ClientTimeout(total=30, connect=5),
                headers={"User-Agent": "DayZQt/1.0"},
            )
            self._bound_loop = current_loop
        assert self._session is not None
        return self._session

    async def shutdown(self) -> None:
        """Close the HTTP session."""
        if self._session and not self._session.closed:
            await close_aiohttp_session(self._session)
            logger.debug("SteamUserAPIClient session closed")

    @staticmethod
    def _validate_steam_api_key_format(api_key: str) -> bool:
        """Validate Steam API key format.

        Args:
            api_key: API key to validate

        Returns:
            True if format is valid, False otherwise

        """
        # Steam API keys are typically 32 characters hexadecimal
        if not api_key:
            return False

        # Remove any whitespace
        api_key = api_key.strip()

        # Check exact length (Steam keys are exactly 32 chars)
        if len(api_key) != 32:
            return False

        # Check for hexadecimal characters only
        import re

        return re.match(r"^[0-9A-Fa-f]+$", api_key) is not None

    async def validate_steam_api_key(self) -> bool:
        """Validate if the provided Steam API key is valid by making a test request.

        Returns:
            bool: True if the API key is valid, False otherwise.

        """
        steam_api_key = self.preferences_controller.get("steam_api_key")

        if not steam_api_key:
            logger.warning("No Steam API key configured. Some features may not work.")
            return False

        # Validate API key format before sending
        if not self._validate_steam_api_key_format(str(steam_api_key)):
            logger.error("Steam API key format is invalid.")
            return False

        # Test with a simple API call using GetPlayerSummaries for a known Steam ID
        test_steam_id = "76561197960287930"  # Valve's official Steam ID

        await SteamRateLimitService.acquire("user_api", "validate_steam_api_key")
        for attempt in range(STEAM_API_MAX_RETRIES + 1):
            try:
                params = {"steamids": test_steam_id, "key": str(steam_api_key)}
                url = (
                    "https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v0002/"
                )

                session = await self._get_session()
                async with session.get(url, params=params) as response:
                    if response.status == 200:
                        response_data = await response.json()
                        if (
                            "response" in response_data
                            and "players" in response_data["response"]
                        ):
                            logger.info("Steam API key is valid.")
                            return True
                        else:
                            logger.error(
                                "Steam API key validation failed: unexpected response format"
                            )
                            return False
                    elif response.status in (429, 500, 502, 503, 504):
                        # Retry on server errors and rate limiting
                        logger.warning(
                            f"Steam API validation retryable error HTTP {response.status} "
                            f"(attempt {attempt + 1}/{STEAM_API_MAX_RETRIES + 1})"
                        )
                        if attempt < STEAM_API_MAX_RETRIES:
                            await self._sleep_before_retry(attempt)
                            continue
                        else:
                            logger.error(
                                f"Steam API key validation failed after {STEAM_API_MAX_RETRIES} retries"
                            )
                            return False
                    else:
                        # Non-retryable client error
                        logger.error(
                            f"Steam API key validation failed: HTTP {response.status}"
                        )
                        return False

            except STEAM_API_RETRYABLE_ERRORS as e:
                logger.warning(
                    f"Steam API key validation transient error: {e}. Retrying in "
                    f"{self._calculate_retry_delay(attempt):.1f}s "
                    f"(attempt {attempt + 1}/{STEAM_API_MAX_RETRIES + 1})"
                )
                if attempt < STEAM_API_MAX_RETRIES:
                    await self._sleep_before_retry(attempt)
                else:
                    logger.error(
                        f"Steam API key validation failed after {STEAM_API_MAX_RETRIES} retries: {e}"
                    )
                    return False
            except (OSError, RuntimeError, ValueError) as e:
                logger.error(f"Failed to validate Steam API key: {e}")
                return False

        return False

    async def _make_api_request(
        self,
        interface: str,
        method: str,
        version: str,
        params: dict[str, Any],
        http_method: str = "GET",
    ) -> dict[str, Any]:
        """Make an async request to the Steam Web API with exponential backoff retry.

        Retry logic:
        - Retries up to STEAM_API_MAX_RETRIES times on transient failures.
        - Uses exponential backoff with jitter to avoid thundering herd.
        - Retries on network errors, timeouts, and 5xx HTTP errors.
        - Non-retryable errors (4xx except 429) are returned immediately.

        Args:
            interface: The API interface (e.g., 'IPlayerService').
            method: The API method (e.g., 'GetOwnedGames').
            version: The API version (e.g., 'v0001').
            params: Query parameters for the request.
            http_method: HTTP method to use ('GET' or 'POST').

        Returns:
            Parsed JSON response from the API (empty dict on permanent failure).

        """
        steam_api_key = self.preferences_controller.get("steam_api_key")

        if not steam_api_key:
            logger.warning("No Steam API key configured. Some features may not work.")
            params["key"] = ""  # Empty key for anonymous requests where possible
        else:
            params["key"] = str(steam_api_key)

        url = f"https://api.steampowered.com/{interface}/{method}/{version}/"

        await SteamRateLimitService.acquire("user_api", f"{interface}/{method}")

        for attempt in range(STEAM_API_MAX_RETRIES + 1):  # 0 to max_retries inclusive
            try:
                session = await self._get_session()

                if http_method == "GET":
                    async with session.get(url, params=params) as response:
                        # Retry on server errors (5xx) and rate limiting (429)
                        if response.status in (429, 500, 502, 503, 504):
                            retry_after = 0
                            if response.status == 429:
                                retry_after_raw = response.headers.get("Retry-After", 0)
                                try:
                                    retry_after = int(retry_after_raw)
                                except (TypeError, ValueError):
                                    retry_after = 0
                            response_text = await response.text()
                            logger.warning(
                                f"Steam API retryable error HTTP {response.status} for {url} "
                                f"(attempt {attempt + 1}/{STEAM_API_MAX_RETRIES + 1}): {response_text[:200]}"
                            )
                            if attempt < STEAM_API_MAX_RETRIES:
                                if retry_after > 0:
                                    logger.warning(
                                        f"Rate limited (429). Retry-After: {retry_after}s"
                                    )
                                    await asyncio.sleep(retry_after)
                                else:
                                    await self._sleep_before_retry(attempt)
                                continue
                            else:
                                logger.error(
                                    f"Steam API failed after {STEAM_API_MAX_RETRIES} retries"
                                )
                                return {}
                        elif response.status != 200:
                            # Non-retryable client error (4xx except 429)
                            logger.error(
                                f"Steam API returned non-retryable HTTP {response.status} for {url}"
                            )
                            return {}
                        response_data: dict[str, Any] = await response.json()
                        return response_data
                else:
                    async with session.post(url, data=params) as response:
                        if response.status in (429, 500, 502, 503, 504):
                            retry_after = 0
                            if response.status == 429:
                                retry_after_raw = response.headers.get("Retry-After", 0)
                                try:
                                    retry_after = int(retry_after_raw)
                                except (TypeError, ValueError):
                                    retry_after = 0
                            response_text = await response.text()
                            logger.warning(
                                f"Steam API retryable error HTTP {response.status} for {url} "
                                f"(attempt {attempt + 1}/{STEAM_API_MAX_RETRIES + 1}): {response_text[:200]}"
                            )
                            if attempt < STEAM_API_MAX_RETRIES:
                                if retry_after > 0:
                                    logger.warning(
                                        f"Rate limited (429). Retry-After: {retry_after}s"
                                    )
                                    await asyncio.sleep(retry_after)
                                else:
                                    await self._sleep_before_retry(attempt)
                                continue
                            else:
                                logger.error(
                                    f"Steam API failed after {STEAM_API_MAX_RETRIES} retries"
                                )
                                return {}
                        elif response.status != 200:
                            logger.error(
                                f"Steam API returned non-retryable HTTP {response.status} for {url}"
                            )
                            return {}
                        post_data: dict[str, Any] = await response.json()
                        return post_data

            except STEAM_API_RETRYABLE_ERRORS as e:
                if attempt < STEAM_API_MAX_RETRIES:
                    logger.warning(
                        f"Steam API transient error: {e}. Retrying in {self._calculate_retry_delay(attempt):.1f}s "
                        f"(attempt {attempt + 1}/{STEAM_API_MAX_RETRIES + 1})"
                    )
                    await self._sleep_before_retry(attempt)
                else:
                    logger.error(
                        f"Steam API request failed after {STEAM_API_MAX_RETRIES} retries: {e}"
                    )
                    return {}
            except (aiohttp.ClientResponseError, RuntimeError, ValueError) as e:
                # Non-retryable errors
                logger.error(f"Failed to make Steam API request to {url}: {e}")
                return {}

        # Should not reach here, but return empty dict as fallback
        logger.error(f"Steam API request exhausted retries for {url}")
        return {}

    async def _sleep_before_retry(self, attempt: int) -> None:
        """Sleep with exponential backoff and jitter before retrying.

        Args:
            attempt: Current attempt number (0-based).

        """
        delay = self._calculate_retry_delay(attempt)
        await asyncio.sleep(delay)

    def _calculate_retry_delay(self, attempt: int) -> float:
        """Calculate retry delay with exponential backoff and jitter.

        Args:
            attempt: Current attempt number (0-based).

        Returns:
            Delay in seconds.

        """
        # Exponential backoff: base_delay * 2^attempt
        delay = STEAM_API_BASE_DELAY * (2**attempt)
        # Add jitter (±25%)
        jitter = delay * 0.25 * random.random()
        delay = min(delay + jitter, STEAM_API_MAX_DELAY)
        return cast(float, delay)

    async def get_owned_games(self, steam_id: str) -> list[dict[str, Any]]:
        """Retrieve the list of games owned by a Steam user.

        Args:
            steam_id (str): The Steam ID of the user.

        Returns:
            List[Dict[str, Any]]: List of owned games with their details.

        """
        params = {
            "steamid": steam_id,
            "include_appinfo": "1",  # Include game names and other info
            "include_played_free_games": "1",  # Include free games
        }

        response = await self._make_api_request(
            "IPlayerService", "GetOwnedGames", "v0001", params, "GET"
        )

        response_body = response.get("response")
        if isinstance(response_body, dict):
            games = response_body.get("games")
            if isinstance(games, list):
                return cast(list[dict[str, Any]], games)
        logger.warning(f"Failed to get owned games for Steam ID {steam_id}")
        return []
