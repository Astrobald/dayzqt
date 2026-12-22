"""Mod List API Service Module.

Provides a unified service to query server mod lists from multiple API sources:
- DZSA (dayzsalauncher.com): returns mods directly in server data
- Steam API: returns mod info via gametype keywords
- BattleMetrics API: searches for server and extracts mod data from details

Each source has different mod data quality:
- DZSA: Full mod list with workshop IDs (best)
- Steam: Mod flag in keywords only (limited)
- BattleMetrics: modIds in details if available (variable)
"""

import random
import time
from concurrent.futures import Future
from enum import Enum
from typing import Any

from core.async_runtime import async_runtime
from core.config.app_config import TimeoutConfig
from core.interfaces.server_interfaces import IModListApiService
from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.retry import retry_with_backoff
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class ModQueryErrorType(Enum):
    """Standardized error categories for mod query failures."""

    NETWORK = "network"
    API = "api"
    TIMEOUT = "timeout"
    DATA = "data"
    UNKNOWN = "unknown"


class ModQueryError(Exception):
    """Exception with standardized error category for mod queries."""

    def __init__(self, message: str, error_type: ModQueryErrorType):
        """Initialize the ModQueryError."""
        super().__init__(message)
        self.error_type = error_type


class _DzsaHttpStatusError(Exception):
    """Internal signal: DZSA answered with a non-200 HTTP status."""

    def __init__(self, status: int) -> None:
        super().__init__(f"DZSA API returned status {status}")
        self.status = status


DZSA_API_URL = "https://dayzsalauncher.com/api/v1/launcher/servers/dayz"

VANILLA: list[str] = []
UNKNOWN: list[str] | None = None

DEFAULT_RETRY_ATTEMPTS = 2
DEFAULT_RETRY_DELAY = 0.5  # seconds
DEFAULT_MAX_RETRY_DELAY = 5.0  # seconds


def calculate_backoff_with_jitter(
    attempt: int,
    base_delay: float = DEFAULT_RETRY_DELAY,
    max_delay: float = DEFAULT_MAX_RETRY_DELAY,
) -> float:
    """Calculate exponential backoff with full jitter.

    Full jitter: random between 0 and min(max_delay, base * 2^attempt)
    This helps prevent thundering herd problems in distributed scenarios.
    """
    exponential_delay = base_delay * (2**attempt)
    capped_delay = min(exponential_delay, max_delay)
    return random.uniform(0, capped_delay)


def _dzsa_retry_delay(attempt: int, error: BaseException) -> float:
    """DZSA backoff: immediate retry on HTTP errors, jittered exp. backoff otherwise."""
    if isinstance(error, _DzsaHttpStatusError):
        return 0.0
    return calculate_backoff_with_jitter(attempt)


class ModListApiService(IModListApiService):
    """Query server mod lists from DZSA, BattleMetrics, and Steam APIs.

    DZSA is the primary source: it is free and returns complete workshop
    ID lists. BattleMetrics now requires a paid API subscription, so it
    only serves as a secondary source for subscribers with a valid key.
    """

    SOURCE_PRIORITY = ("dzsa", "battlemetrics", "steam")
    DZSA_CACHE_TTL = 900  # 15 minutes in seconds

    def __init__(
        self,
        steam_api_source: Any,
        battlemetrics_api_client: Any,
        battlemetrics_enabled: bool = False,
        dzsa_enabled: bool = True,
    ) -> None:
        """Initialize the ModListApiService."""
        self._steam_source = steam_api_source
        self._bm_client = battlemetrics_api_client
        self._bm_enabled = battlemetrics_enabled
        self._dzsa_enabled = dzsa_enabled
        self._dzsa_cache: dict[str, Any] | None = None
        self._dzsa_cache_time: float = 0
        if battlemetrics_enabled and not getattr(
            battlemetrics_api_client, "api_key", None
        ):
            logger.warning(
                "BattleMetrics API is enabled but no API key is configured. "
                "Server browsing from BattleMetrics will be disabled."
            )
        elif not battlemetrics_enabled and getattr(
            battlemetrics_api_client, "api_key", None
        ):
            logger.info(
                "BattleMetrics API is disabled but an API key is configured. "
                "Enable BattleMetrics API in Settings to use it."
            )
        if dzsa_enabled:
            logger.info("DZSA API is enabled")
        else:
            logger.info("DZSA API is disabled")
        if battlemetrics_enabled:
            logger.info("BattleMetrics API is enabled")
        else:
            logger.info("BattleMetrics API is disabled")
        if not dzsa_enabled and not battlemetrics_enabled:
            logger.info(
                "Both DZSA and BattleMetrics APIs are disabled: mod lists "
                "rely solely on direct A2S queries (Steam only flags the "
                "modded status, without workshop IDs)"
            )
        # Ensure async_runtime is started (safe to call multiple times)
        try:
            async_runtime.start()
        except RuntimeError:
            logger.debug("async_runtime already started")

    @property
    def dzsa_enabled(self) -> bool:
        """Whether the DZSA API master switch is enabled."""
        return self._dzsa_enabled

    @property
    def battlemetrics_enabled(self) -> bool:
        """Whether the BattleMetrics API master switch is enabled."""
        return self._bm_enabled

    def query_all_sources(
        self,
        ip: str,
        port: int,
        server_name: str | None = None,
    ) -> dict[str, Any]:
        """Query all API sources and return the best result with source metadata.

        Returns dict with keys:
        - source: str — the source that provided the result (or None)
        - mod_ids: Optional[List[str]] — the mod IDs found
        - error: Optional[str] — error message if all failed
        """
        start_time = time.time()
        results: dict[str, list[str] | None] = {}
        errors: dict[str, ModQueryErrorType] = {}

        for source in self.SOURCE_PRIORITY:
            mod_ids: list[str] | None = None
            try:
                if source == "battlemetrics":
                    mod_ids = self.query_battlemetrics(ip, port, server_name)
                elif source == "dzsa":
                    mod_ids = self.query_dzsa(ip, port)
                elif source == "steam":
                    mod_ids = self.query_steam(ip, port)
                results[source] = mod_ids
                duration_ms = (time.time() - start_time) * 1000
                logger.info(
                    "Query %s completed for %s:%d in %.2fms, mods=%d",
                    source,
                    ip,
                    port,
                    duration_ms,
                    len(mod_ids) if mod_ids else 0,
                )
            except ModQueryError as e:
                errors[source] = e.error_type
                results[source] = None
                logger.warning(
                    "%s query error for %s:%d: %s",
                    source,
                    ip,
                    port,
                    e.error_type.value,
                )

            # DZSA with mods is best — stop here
            if source == "dzsa" and isinstance(mod_ids, list) and mod_ids:
                return {"source": "dzsa", "mod_ids": mod_ids, "error": None}
            # BM with mods is also good (paid subscribers only)
            if source == "battlemetrics" and isinstance(mod_ids, list) and mod_ids:
                return {"source": "battlemetrics", "mod_ids": mod_ids, "error": None}

        # No source returned actual mods — find the best non-error result
        for source in self.SOURCE_PRIORITY:
            mod_ids = results.get(source)
            # ["modded"] is a valid signal that server is modded but workshop IDs unknown
            # Return it so caller can trigger A2S fallback for actual mod IDs
            if mod_ids == ["modded"]:
                return {"source": source, "mod_ids": ["modded"], "error": None}
            if isinstance(mod_ids, list):
                # [] means vanilla
                return {"source": source, "mod_ids": [], "error": None}

        # All sources returned None (server not found in any)
        error_types = [e.value for e in errors.values()]
        return {
            "source": None,
            "mod_ids": None,
            "error": f"Server not found in any API source. Errors: {', '.join(error_types)}",
        }

    def query_dzsa(self, ip: str, port: int) -> list[str] | None:
        """Query DZSA API for server mod list by IP:port."""
        if not self._dzsa_enabled:
            logger.debug("DZSA: API disabled by configuration")
            return None
        try:
            # HTTP fetch of the full DZSA server list: needs an API-scale
            # timeout, not the short A2S UDP one.
            future: Future[list[str] | None] = async_runtime.submit_coroutine(
                lambda: self._fetch_dzsa_async(ip, port)
            )
            return future.result(timeout=TimeoutConfig.STEAM_API_TIMEOUT)
        except TimeoutError:
            logger.warning("DZSA mod query timeout for %s:%d", ip, port)
            return None
        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
        ) as e:  # pylint: disable=broad-exception-caught
            logger.warning("DZSA mod query failed for %s:%d: %s", ip, port, e)
            return None

    async def _fetch_dzsa_async(self, ip: str, port: int) -> list[str] | None:
        """Fetch the mod list from the DZSA API with caching and retries."""
        import aiohttp

        # Check cache
        now = time.time()
        data: Any = None
        if self._dzsa_cache and (now - self._dzsa_cache_time < self.DZSA_CACHE_TTL):
            data = self._dzsa_cache
            logger.debug("Using cached DZSA server list")
        else:
            attempts = DEFAULT_RETRY_ATTEMPTS

            async def _fetch_once(_attempt: int) -> Any:
                async with (
                    aiohttp.ClientSession() as session,
                    session.get(
                        DZSA_API_URL,
                        timeout=aiohttp.ClientTimeout(
                            total=TimeoutConfig.A2S_QUERY_TIMEOUT
                        ),
                    ) as resp,
                ):
                    if resp.status != 200:
                        raise _DzsaHttpStatusError(resp.status)
                    # Guard against oversized responses (DoS protection)
                    _headers = getattr(resp, "headers", {}) or {}
                    content_length = int(_headers.get("Content-Length", 0))
                    if content_length > 10 * 1024 * 1024:
                        raise ModQueryError(
                            "DZSA response too large",
                            ModQueryErrorType.API,
                        )
                    result = await resp.json()
                self._dzsa_cache = result
                self._dzsa_cache_time = time.time()
                logger.info(
                    "DZSA server list cached (TTL: %ds)",
                    self.DZSA_CACHE_TTL,
                )
                return result

            def _on_retry(attempt: int, _error: BaseException, delay: float) -> None:
                logger.debug(
                    "DZSA retry attempt %d/%d after %.2fs",
                    attempt,
                    attempts,
                    delay,
                )

            try:
                data = await retry_with_backoff(
                    _fetch_once,
                    max_attempts=attempts,
                    retryable=(
                        _DzsaHttpStatusError,
                        TimeoutError,
                        aiohttp.ClientError,
                    ),
                    delay_fn=_dzsa_retry_delay,
                    on_retry=_on_retry,
                )
            except _DzsaHttpStatusError as e:
                raise ModQueryError(
                    f"DZSA API returned status {e.status}",
                    ModQueryErrorType.API,
                ) from None
            except TimeoutError:
                raise ModQueryError(
                    "DZSA query timeout", ModQueryErrorType.TIMEOUT
                ) from None
            except aiohttp.ClientError as e:
                raise ModQueryError(
                    f"DZSA network error: {e}", ModQueryErrorType.NETWORK
                ) from e
            except (
                AttributeError,
                RuntimeError,
                OSError,
                ValueError,
                TypeError,
            ) as e:
                raise ModQueryError(
                    f"DZSA unexpected error: {e}", ModQueryErrorType.UNKNOWN
                ) from e

        if data is None:
            data = {}
        if not isinstance(data, dict):
            logger.warning("DZSA: unexpected response type: %s", type(data).__name__)
            return None
        servers = data.get("result", [])
        if not isinstance(servers, list):
            logger.warning("DZSA: 'result' is not a list")
            return None
        # Detect format changes: warn if the first server lacks expected fields
        if servers and isinstance(servers[0], dict):
            first = servers[0]
            expected_fields = ("endpoint", "gamePort", "mods")
            missing = [f for f in expected_fields if f not in first]
            if missing:
                logger.warning(
                    "DZSA: response format may have changed — missing fields: %s",
                    ", ".join(missing),
                )
        for server in servers:
            if not isinstance(server, dict):
                continue
            endpoint = server.get("endpoint", {}) or {}
            if not isinstance(endpoint, dict):
                endpoint = {}
            ep_ip = endpoint.get("ip", "")
            try:
                ep_port = int(server.get("gamePort", 0))
            except (ValueError, TypeError):
                ep_port = 0

            # DZSA API endpoint port is query port, gamePort is the game port
            # Try to match on gamePort first, fallback to query port (endpoint.port)
            # Check both possibilities for port matching
            try:
                endpoint_port = int(endpoint.get("port", 0))
            except (ValueError, TypeError):
                endpoint_port = 0
            match_port = (ep_port == port) or (endpoint_port == port)

            if ep_ip == ip and match_port:
                mods = server.get("mods", [])
                if isinstance(mods, list) and mods:
                    mod_ids = [
                        m.get("steamWorkshopId", "")
                        for m in mods
                        if isinstance(m, dict)
                    ]
                    mod_ids = [m for m in mod_ids if m]
                    logger.info("DZSA found %d mods for %s:%d", len(mod_ids), ip, port)
                    return mod_ids
                return VANILLA
        return None

    def query_steam(
        self,
        ip: str,
        port: int,
        server_data: dict[str, Any] | None = None,
    ) -> list[str] | None:
        """Query Steam API for server. Steam only indicates modded status.

        not individual mod IDs. Returns empty list (vanilla) or ['modded']
        (server has mods but workshop IDs not provided by Steam API).

        Args:
            ip: Server IP address.
            port: Server port.
            server_data: Optional pre-fetched server data to avoid
                redundant API calls. If provided, uses this instead
                of querying the steam source again.

        """
        try:
            # Use provided server data if available, otherwise fetch it
            server = server_data
            if server is None:
                server = self._steam_source.get_server_by_ip_port(ip, port)
            if server is None:
                return None
            gametype = server.get("keywords", "")
            is_modded = "mod" in gametype.split(",") if gametype else False
            if is_modded:
                logger.info(
                    "Steam API: server %s:%d is modded "
                    "(workshop IDs not provided by Steam API)",
                    ip,
                    port,
                )
                return ["modded"]
            logger.info("Steam API: server %s:%d is vanilla", ip, port)
            return VANILLA
        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
        ) as e:  # pylint: disable=broad-exception-caught
            logger.warning("Steam mod query failed for %s:%d: %s", ip, port, e)
            return None

    def query_battlemetrics(
        self,
        ip: str,
        port: int,
        server_name: str | None = None,
        battlemetrics_id: str | None = None,
    ) -> list[str] | None:
        """Query BattleMetrics API for server mod list by IP:port."""
        if not self._bm_enabled:
            logger.debug("BattleMetrics: API disabled by configuration")
            return None
        if not self._bm_client or not self._bm_client.api_key:
            logger.debug("BattleMetrics: no API key configured")
            return None
        try:
            # BM flow can issue up to 2 HTTP requests with client-side
            # retries: use an API-scale timeout, not the short A2S UDP one.
            future: Future[list[str] | None] = async_runtime.submit_coroutine(
                lambda: self._fetch_bm_async(ip, port, server_name, battlemetrics_id)
            )
            return future.result(timeout=TimeoutConfig.STEAM_API_TIMEOUT)
        except TimeoutError:
            logger.warning("BattleMetrics mod query timeout for %s:%d", ip, port)
            return None
        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
        ) as e:  # pylint: disable=broad-exception-caught
            logger.warning("BattleMetrics mod query failed for %s:%d: %s", ip, port, e)
            return None

    async def _fetch_bm_async(
        self,
        ip: str,
        port: int,
        server_name: str | None = None,
        battlemetrics_id: str | None = None,
    ) -> list[str] | None:
        """Fetch the mod list from the BattleMetrics API for a server."""
        from difflib import SequenceMatcher

        # Use BattleMetrics ID if available (most reliable)
        if battlemetrics_id:
            # Values go through ``params`` so aiohttp percent-encodes them:
            # both come from remote server data and must not inject extra
            # query parameters (``&``, ``#``) into the request URL.
            url = "https://api.battlemetrics.com/servers"
            params = {
                "filter[game]": "dayz",
                "filter[ids][whitelist]": battlemetrics_id,
            }
            try:
                data = await self._bm_client.make_request_async(url, params)
                if data and "data" in data and data["data"]:
                    server = data["data"][0]
                    attrs = server.get("attributes", {})
                    details = attrs.get("details", {})
                    mod_ids = details.get("modIds")
                    if isinstance(mod_ids, list) and mod_ids:
                        ids = [str(m) for m in mod_ids]
                        logger.info(
                            "BattleMetrics found %d mods for %s (ID: %s)",
                            len(ids),
                            f"{ip}:{port}",
                            battlemetrics_id,
                        )
                        return ids
                    return VANILLA
            except EXPECTED_ERRORS as e:
                logger.warning("BattleMetrics ID lookup failed: %s", e)

        # Fallback: search by server name only (IP-based search returns 400)
        if server_name:
            url = "https://api.battlemetrics.com/servers"
            params = {
                "filter[game]": "dayz",
                "filter[search]": server_name,
            }
            try:
                data = await self._bm_client.make_request_async(url, params)
                if data and "data" in data and data["data"]:
                    for server in data["data"]:
                        attrs = server.get("attributes", {})
                        if not isinstance(attrs, dict):
                            continue
                        server_ip = attrs.get("ip", "")
                        try:
                            server_port = int(attrs.get("port", 0))
                        except (ValueError, TypeError):
                            continue
                        details = attrs.get("details", {})
                        if not isinstance(details, dict):
                            details = {}
                        if str(server_ip) == str(ip) and server_port == int(port):
                            mod_ids = details.get("modIds")
                            if isinstance(mod_ids, list) and mod_ids:
                                ids = [str(m) for m in mod_ids]
                                logger.info(
                                    "BattleMetrics found %d mods for %s:%d (exact match)",
                                    len(ids),
                                    ip,
                                    port,
                                )
                                return ids
                            return VANILLA

                    # Fallback: check similarity if no exact IP:port match
                    for server in data["data"]:
                        attrs = server.get("attributes", {})
                        if not isinstance(attrs, dict):
                            continue
                        found_name = attrs.get("name", "")
                        if not isinstance(found_name, str):
                            continue
                        similarity = SequenceMatcher(
                            None, server_name.lower(), found_name.lower()
                        ).ratio()
                        if similarity > 0.85:  # Threshold for name match
                            details = attrs.get("details", {})
                            if not isinstance(details, dict):
                                details = {}
                            mod_ids = details.get("modIds")
                            if isinstance(mod_ids, list) and mod_ids:
                                ids = [str(m) for m in mod_ids]
                                logger.info(
                                    "BattleMetrics found %d mods for '%s' "
                                    "via similar name '%s' (similarity: %.2f)",
                                    len(ids),
                                    server_name,
                                    found_name,
                                    similarity,
                                )
                                return ids
                            return VANILLA

            except (
                AttributeError,
                RuntimeError,
                OSError,
                ValueError,
                TypeError,
            ) as e:  # pylint: disable=broad-exception-caught
                logger.warning("BattleMetrics search attempt failed: %s", e)

        return None

    @staticmethod
    def mod_ids_to_display(
        mod_ids: list[str] | None,
    ) -> tuple[list[str], str]:
        """Convert raw mod IDs to display format.

        Returns (workIds, label) where label describes the source quality.
        """
        if mod_ids is None:
            return [], "unknown"
        if mod_ids == ["modded"]:
            return [], "modded (workshop IDs not provided by Steam API)"
        if mod_ids == VANILLA:
            return [], "ok"
        return mod_ids, "ok"
