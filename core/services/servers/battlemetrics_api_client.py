"""BattleMetrics API Client Module.

This module provides a client for interacting with the BattleMetrics API
to fetch server information. It handles API key authentication, request
retries with exponential backoff, and error logging.

Classes:
    RequestError: Exception raised for API request failures after all retries.
    BattleMetricsAPIClientAsync: Purely async client for BattleMetrics API.

Note:
    The client uses a connection pool for parallel region fetching and
    implements retry logic for transient network issues.

"""

import asyncio
import re
import time
from typing import Any

import aiohttp

from core.config.default_config import DefaultConfig
from core.interfaces.server_interfaces import IBattleMetricsAPIClientAsync
from core.utils.async_helpers import close_aiohttp_session
from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.safe_logging import get_safe_logger

# Create a module-level safe logger
logger = get_safe_logger(__name__)

# Allowed characters for API keys (alphanumeric plus ``_``, ``-`` and ``.``).
# Shared with the settings UI so both layers accept the same character set.
_API_KEY_CHARS_RE = re.compile(r"^[a-zA-Z0-9_\-\.]+$")


class RequestError(Exception):
    """Exception raised for API request failures after all retries.

    Raised when all retry attempts for an API request have failed.
    """


class BattleMetricsAPIClientAsync(IBattleMetricsAPIClientAsync):
    """Purely asynchronous client for interacting with the BattleMetrics API.

    This implementation uses only async operations, eliminating the need for
    asyncio.run() wrappers and providing better performance and thread safety.
    """

    BASE_URL = "https://api.battlemetrics.com/servers"
    GAME_FILTER = "dayz"
    MAX_RETRIES = 3
    RETRY_DELAY = 2
    MAX_POOL_CONNECTIONS = 20

    def __init__(self, api_key: str, timeout: int | None = None) -> None:
        """Initialize the async BattleMetricsAPIClient.

        Args:
            api_key (str): The BattleMetrics API key (can be empty/disabled).
            timeout (Optional[int]): Request timeout in seconds.

        """
        self._api_key = api_key or ""
        self._timeout = timeout or DefaultConfig.BATTLEMETRICS_API_TIMEOUT
        self._session: aiohttp.ClientSession | None = None
        self._bound_loop: Any = None
        self._logger = logger
        self._subscription_blocked = False

        if not self._api_key:
            pass
        elif not self._validate_api_key_format(self._api_key):
            self._logger.warning(
                f"Invalid BattleMetrics API key format. "
                f"{self._get_format_error()}. "
                f"BattleMetrics server browsing will be disabled."
            )

    @property
    def api_key(self) -> str:
        """Gets the API key."""
        return self._api_key

    @property
    def subscription_blocked(self) -> bool:
        """True if the API rejected the key (paid subscription required)."""
        return self._subscription_blocked

    def _trip_subscription_breaker(self, status_code: int) -> None:
        """Disable the client for this session after a 401/403 rejection."""
        self._subscription_blocked = True
        self._logger.warning(
            "BattleMetrics API rejected the key (%d). The BattleMetrics API "
            "now requires a paid subscription; keys without an active "
            "subscription are refused. Disabling BattleMetrics for this "
            "session (DZSA/Steam sources remain available).",
            status_code,
        )

    async def _get_session(self) -> aiohttp.ClientSession:
        """Create or return the aiohttp session."""
        from core.utils.async_helpers import is_session_bound_loop_changed

        loop_changed, current_loop = is_session_bound_loop_changed(
            self._bound_loop, self._session
        )
        if loop_changed and self._session is not None and not self._session.closed:
            await close_aiohttp_session(self._session)
            self._session = None
            self._bound_loop = None

        if self._session is not None and not self._session.closed:
            return self._session

        connector = aiohttp.TCPConnector(
            limit=self.MAX_POOL_CONNECTIONS,
            limit_per_host=self.MAX_POOL_CONNECTIONS,
        )
        self._session = aiohttp.ClientSession(
            connector=connector,
            timeout=aiohttp.ClientTimeout(total=self._timeout),
        )
        self._bound_loop = current_loop
        return self._session

    async def close(self) -> None:
        """Close the aiohttp session."""
        if self._session and not self._session.closed:
            await close_aiohttp_session(self._session)

    @staticmethod
    def _validate_api_key_format(api_key: str) -> bool:
        """Validate BattleMetrics API key format.

        Args:
            api_key: API key to validate

        Returns:
            True if format is valid, False otherwise

        """
        # BattleMetrics API keys are typically 32+ characters alphanumeric
        if not api_key:
            return False

        # Remove any whitespace
        api_key = api_key.strip()

        # Check minimum length (BattleMetrics keys are typically 32+ chars)
        if len(api_key) < 32:
            return False

        # Check for valid characters (alphanumeric and some special chars)
        return BattleMetricsAPIClientAsync.is_valid_api_key_chars(api_key)

    @staticmethod
    def is_valid_api_key_chars(api_key: str) -> bool:
        """Return True if the key uses the allowed character set.

        Checks only the character set (no length requirement), so callers
        that need a stricter format check can add their own length rule.

        Args:
            api_key: API key to validate.

        Returns:
            True if the key is non-empty and only uses allowed characters.

        """
        return bool(_API_KEY_CHARS_RE.match(api_key.strip()))

    @staticmethod
    def _get_format_error() -> str:
        """Get format error description."""
        return (
            "API key must be 32+ characters, alphanumeric only (a-z, A-Z, 0-9, -, _, .)"
        )

    async def test_api_key_async(self) -> bool:
        """Tests if the provided BattleMetrics API key is valid asynchronously.

        Returns:
            bool: True if the API key is valid and a 200 status code is received,
                  False otherwise (including when key is not configured).

        """
        if not self.api_key:
            self._logger.warning("Cannot test BattleMetrics API key: key is not set.")
            return False

        try:
            session = await self._get_session()
            params: dict[str, str] = {
                "filter[game]": self.GAME_FILTER,
                "page[size]": "1",
            }
            async with session.get(
                self.BASE_URL,
                headers=self._get_headers(),
                params=params,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as response:
                if response.status == 200:
                    self._logger.info("BattleMetrics API key is valid")
                    return True

                # 401/403 = authentication issue (key without subscription)
                if response.status in (401, 403):
                    self._trip_subscription_breaker(response.status)
                    return False

                # 503 = service temporarily unavailable (not a key issue)
                if response.status == 503:
                    self._logger.warning(
                        "BattleMetrics service temporarily unavailable (503). "
                        "API key could not be validated.",
                    )
                    # Return True so the source doesn't get disabled for a transient error
                    return True

                # Other status codes
                self._logger.warning(
                    "Unexpected BattleMetrics API response status: %d. "
                    "Trying to use the key anyway.",
                    response.status,
                )
                return True

        except aiohttp.ClientError as e:
            self._logger.warning("Network error testing BattleMetrics API key: %s", e)
            # Network errors are transient, don't disable the source
            return True
        except TimeoutError:
            self._logger.warning(
                "Timeout testing BattleMetrics API key (assuming valid)"
            )
            # Timeout is transient, don't disable the source
            return True

    async def make_request_async(
        self, url: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Make an HTTP GET request to the specified URL with optional parameters.

        This is the pure async implementation that returns parsed JSON data directly
        to avoid session lifecycle issues.

        Args:
            url: The URL to make the request to.
            params: A dictionary of query parameters.

        Returns:
            Dict[str, Any]: Parsed JSON response data, or empty dict if API key is not configured.

        Raises:
            RequestError: If all retry attempts fail.

        """
        if not self.api_key:
            self._logger.warning(
                "Cannot make BattleMetrics API request: API key not configured."
            )
            return {}

        if self._subscription_blocked:
            self._logger.debug(
                "BattleMetrics request skipped: API key was rejected earlier "
                "(paid subscription required)."
            )
            return {}

        start_time = time.time()
        session = await self._get_session()
        headers = self._get_headers()

        for attempt in range(self.MAX_RETRIES):
            try:
                async with session.get(
                    url,
                    headers=headers,
                    params=params,
                ) as response:
                    response.raise_for_status()

                    # Read JSON data immediately while response is valid
                    data = await response.json()
                    assert isinstance(data, dict), "API response must be a dictionary"

                    elapsed = time.time() - start_time
                    logger.info(
                        f"BattleMetrics API request completed in {elapsed:.2f}s"
                    )

                    return data
            except aiohttp.ClientResponseError as e:
                status_code = e.status

                # Handle 401/403: BattleMetrics now requires a paid
                # subscription for API access. Retrying (with or without
                # auth) is pointless — trip the breaker for this session.
                if status_code in (401, 403):
                    self._trip_subscription_breaker(status_code)
                    return {}

                # Handle 429 Rate Limiting
                if status_code == 429:
                    retry_after = int(
                        e.headers.get("Retry-After", 60) if e.headers else 60
                    )
                    logger.warning(
                        f"Rate limited (429) for attempt {attempt + 1}. "
                        f"Retry-After: {retry_after}s"
                    )
                    if attempt < self.MAX_RETRIES - 1:
                        wait_time = max(retry_after, self.RETRY_DELAY * (2**attempt))
                        await asyncio.sleep(wait_time)
                        continue
                    raise RequestError(
                        f"Rate limited by BattleMetrics API after {self.MAX_RETRIES} retries"
                    ) from None

                # Special handling for 504 Gateway Timeout
                if status_code == 504:
                    logger.warning(
                        f"Gateway timeout (504) for attempt {attempt + 1}: {e}"
                    )
                    if attempt < self.MAX_RETRIES - 1:
                        await asyncio.sleep(self.RETRY_DELAY * 3 * (attempt + 1))
                        continue
                # Re-raise other HTTP errors
                raise
            except (TimeoutError, aiohttp.ClientError) as e:
                self._logger.warning(f"Request attempt {attempt + 1} failed: {e}")
                if attempt < self.MAX_RETRIES - 1:
                    await asyncio.sleep(self.RETRY_DELAY * (attempt + 1))
        self._logger.error(
            f"All {self.MAX_RETRIES} request attempts failed for URL: {url}"
        )
        raise RequestError(
            f"Failed to make request to {url} after {self.MAX_RETRIES} retries"
        )

    async def get_server_details_by_ip(
        self, ip: str, port: int, server_name: str | None = None
    ) -> dict[str, Any] | None:
        """Retrieve server details by IP and port asynchronously."""
        # Try multiple approaches to find the server
        # 1. Search by IP:port
        # 2. Search by IP only
        # 3. Use address/port filters as fallback
        # 4. Search by server name (if provided)

        # Values are passed as ``params`` so aiohttp percent-encodes them:
        # ip/server_name come from remote A2S responses and must never be
        # able to inject extra query parameters (``&``, ``#``) into the URL.
        search_params: list[dict[str, str]] = [
            {"filter[game]": self.GAME_FILTER, "search": f"{ip}:{port}"},
            {"filter[game]": self.GAME_FILTER, "search": ip},
        ]
        if server_name:
            search_params.append(
                {"filter[game]": self.GAME_FILTER, "filter[search]": server_name}
            )

        for index, search_query in enumerate(search_params):
            try:
                data = await self.make_request_async(self.BASE_URL, search_query)
                if data and "data" in data and len(data["data"]) > 0:
                    # Find the server matching the exact IP:port
                    for server in data["data"]:
                        attrs: dict[str, Any] = server.get("attributes", {})
                        server_ip = attrs.get("ip", "")
                        try:
                            server_port = int(attrs.get("port", 0))
                        except (ValueError, TypeError):
                            # Skip malformed entries instead of aborting the scan
                            continue
                        if str(server_ip) == str(ip) and server_port == int(port):
                            self._logger.info(
                                f"BattleMetrics fallback found exact match for {ip}:{port}"
                            )
                            return attrs

                    # If this was a search by name (the last query in the list)
                    # and we didn't find an exact IP:port match, we might want to
                    # check for name similarity, but for this general method,
                    # we prefer safety.
                    if server_name and index == len(search_params) - 1:
                        # Try to find a result with a very similar name
                        from difflib import SequenceMatcher

                        for server in data["data"]:
                            attrs = server.get("attributes", {})
                            found_name = attrs.get("name", "")
                            similarity = SequenceMatcher(
                                None, server_name.lower(), found_name.lower()
                            ).ratio()
                            if similarity > 0.9:  # High threshold for safety
                                self._logger.info(
                                    f"BattleMetrics found similar name match: {found_name} (similarity: {similarity:.2f})"
                                )
                                return attrs

            except EXPECTED_ERRORS as e:
                self._logger.debug(f"BattleMetrics search attempt failed: {e}")
                continue

        self._logger.warning(f"BattleMetrics API could not find server {ip}:{port}")
        return None

    def _get_headers(self) -> dict[str, str]:
        """Construct the HTTP headers required for BattleMetrics API requests.

        Returns:
            Dict[str, str]: A dictionary of HTTP headers.

        """
        return {
            "Authorization": f"Bearer {self.api_key}",
            "User-Agent": "DayZQt/1.0",
        }
