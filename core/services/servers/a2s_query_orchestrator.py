"""A2S Query Orchestrator Service.

This module provides an orchestrator for A2S (Source Engine Query) operations.
It handles query orchestration, rate limiting, caching, and adaptive timeouts,
delegating protocol operations to an A2SProtocolHandler.

Classes:
    A2SQueryOrchestrator: Orchestrates A2S queries with caching and rate limiting.

Note:
    This implementation contains logic inspired by python-a2s and dayzquery
    (MIT-licensed). See LICENSE ATTRIBUTION NOTICE for details.

"""

import asyncio
import ipaddress
import struct
import time
from collections.abc import Callable, Coroutine
from typing import Any, TypeVar, cast

from core.interfaces.server_interfaces import IBattleMetricsAPIClientAsync
from core.services.base_async_service import BaseAsyncService
from core.services.mods.download.rate_limiter import TokenBucketRateLimiter
from core.services.network.async_udp_client import (
    A2S_INFO_RESPONSE,
    FATAL_NETWORK_ERRNOS,
)
from core.services.servers.a2s_cache_service import A2SCacheService
from core.services.servers.a2s_parser_service import A2SParserService
from core.services.servers.a2s_protocol_handler import A2SProtocolHandler
from core.services.servers.a2s_query_fallback_strategy import QueryFallbackStrategy
from core.services.servers.a2s_query_rate_limiter import QueryRateLimiter
from core.services.servers.a2s_query_stats_collector import QueryStatsCollector
from core.services.servers.mod_list_api_service import ModListApiService
from core.types.a2s_data_classes import (
    DayzMod,
    ServerInfo,
)
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

T = TypeVar("T")

# A rules description older than this at pop time is treated as unknown:
# it belongs to an earlier fetch whose info query failed, not this one.
_DESCRIPTION_MAX_AGE_SECONDS = 60.0

__all__ = [
    "A2SQueryOrchestrator",
]


class A2SQueryOrchestrator(BaseAsyncService):
    """Orchestrates A2S queries with caching, rate limiting, and adaptive timeouts.

    Attributes:
        protocol_handler: Handler for A2S protocol operations.
        parser: Service for parsing A2S responses.
        cache: Service for caching query results.
        battlemetrics_client: Optional client for API fallback.
        async_runtime: Optional async runtime.
        _query_stats_collector: Query statistics and latency history.
        _query_rate_limiter: Rate-limit and blacklist state.
        _fallback_strategy: API fallback and callback-preserving retry wrapper.

    """

    def __init__(
        self,
        protocol_handler: A2SProtocolHandler,
        parser: A2SParserService,
        cache: A2SCacheService,
        rate_limiter: TokenBucketRateLimiter,
        battlemetrics_client: IBattleMetricsAPIClientAsync | None = None,
        async_runtime: Any | None = None,
        status_callback: Callable[[str], None] | None = None,
        progress_callback: Callable[[str, int], None] | None = None,
        max_retries: int = 3,
        mod_list_api_service: ModListApiService | None = None,
    ):
        """Initialize the A2SQueryOrchestrator."""
        super().__init__(default_timeout=5.0, max_retries=max_retries)
        self.protocol_handler = protocol_handler
        self.parser = parser
        self.cache = cache
        self.battlemetrics_client = battlemetrics_client
        self.async_runtime = async_runtime
        self.mod_list_api_service = mod_list_api_service
        # MOTD text decoded from the A2S rules description, keyed by
        # "ip:query_port" with its decode timestamp; consumed (popped) by
        # get_full_server_data_async onto the ServerInfo of the same fetch.
        # Absent key = no rules description this fetch (cache hit, offline,
        # API fallback). Entries older than _DESCRIPTION_MAX_AGE_SECONDS are
        # discarded on pop so a stale MOTD from an earlier fetch (rules OK,
        # info failed) cannot resurface minutes later.
        self._server_descriptions: dict[str, tuple[str, float]] = {}
        # Set callbacks using BaseAsyncService's mechanism
        self._set_callbacks(status_callback, progress_callback)

        self._query_stats_collector = QueryStatsCollector()

        self._query_rate_limiter = QueryRateLimiter(
            rate_limiter,
            stats=self._query_stats_collector.stats,
        )

        self._fallback_strategy = QueryFallbackStrategy(
            api_service=lambda: self.mod_list_api_service,
            retry_runner=self,
            get_callbacks=lambda: (self._status_callback, self._progress_callback),
            restore_callbacks=self.set_callbacks,
        )

    # Public set_callbacks method for external use
    def set_callbacks(
        self,
        status_cb: Callable[[str], None] | None,
        progress_cb: Callable[[str, int], None] | None,
    ) -> None:
        """Update status and progress callbacks."""
        self._set_callbacks(status_cb, progress_cb)

    async def _run_with_retry_preserving_callbacks(
        self,
        coro_factory: Callable[[], Coroutine[Any, Any, T]],
        timeout: float,
        max_retries: int,
        quiet: bool = False,
    ) -> T:
        """Run ``run_with_retry`` without losing the persistent callbacks.

        ``run_with_timeout`` clears the service callbacks in its ``finally``
        block; the orchestrator's callbacks are installed once for its whole
        lifetime, so they are restored after each retried operation.
        """
        return await self._fallback_strategy.run_with_retry_preserving_callbacks(
            coro_factory,
            timeout=timeout,
            max_retries=max_retries,
            quiet=quiet,
        )

    # Public async API

    async def get_full_server_data_async(
        self,
        ip: str,
        game_port: int,
        query_port: int,
        timeout: float = 12.0,
        use_cache: bool = True,
        server_name: str | None = None,
    ) -> tuple[list[DayzMod] | None, ServerInfo | None, str]:
        """Query server data with A2S protocol.

        Returns:
            Tuple of (mods, server_info, mod_source)
            mod_source is "A2S" for direct A2S results, "API" for fallback results,
            or "CACHE" for cached results.

        """
        # Validate IP address
        try:
            ipaddress.ip_address(ip)
        except ValueError:
            logger.warning("Invalid IP address: %s", ip)
            self._status(f"Invalid IP: {ip}")
            return (None, None, "A2S")

        self._status(f"Querying server {ip}:{query_port}")
        self._progress("Starting parallel queries", 10)

        # mods query gets 60% of timeout, info gets 50%
        results = await asyncio.gather(
            self.get_server_mods_async(
                ip, query_port, game_port, timeout * 0.6, use_cache, server_name
            ),
            self.get_server_info_async(ip, query_port, timeout * 0.5),
            return_exceptions=True,
        )

        self._progress("Processing results", 80)

        # Ensure mods result is handled correctly:
        # If result is an Exception or None, then fallback or empty list handling applies.
        raw_mods_result = results[0]
        mod_source: str = "A2S"  # Default source
        mods: list[DayzMod] | None = None
        if isinstance(raw_mods_result, Exception):
            logger.warning("Mod query raised exception: %s", raw_mods_result)
        elif isinstance(raw_mods_result, tuple):
            mods, mod_source = raw_mods_result
        else:
            # raw_mods_result is List[DayzMod] | None
            mods = cast(list[DayzMod] | None, raw_mods_result)

        info = results[1] if not isinstance(results[1], Exception) else None

        if isinstance(info, ServerInfo):
            # Attach the MOTD decoded by this fetch's rules query, if any.
            # Absent key (cache hit, API fallback, no rules) leaves the
            # description unknown (None) instead of clearing a known MOTD;
            # an expired entry (rules OK on an earlier fetch whose info
            # query failed) is discarded the same way.
            entry = self._server_descriptions.pop(f"{ip}:{query_port}", None)
            if entry is not None:
                description, decoded_at = entry
                if time.monotonic() - decoded_at <= _DESCRIPTION_MAX_AGE_SECONDS:
                    info.description = description

        self._progress("Query completed", 100)
        self._status(f"Query completed for {ip}:{query_port}")

        return (
            mods,
            cast(ServerInfo | None, info),
            mod_source,
        )

    async def get_server_mods_async(
        self,
        ip: str,
        query_port: int,
        game_port: int = 0,
        timeout: float = 8.0,
        use_cache: bool = True,
        server_name: str | None = None,
        battlemetrics_id: str | None = None,
    ) -> tuple[list[DayzMod] | None, str]:
        """Query server mods via A2S protocol.

        Returns:
            Tuple of (mods, source) where source is "A2S", "API", or "CACHE".
            Returns (None, "A2S") on failure.

        """
        self._status(f"Querying A2S for mods on {ip}:{query_port}")
        self._progress("Sending A2S query for mods", 0)

        cache_key = f"{ip}:{query_port}"

        if self.cache.is_server_cached_offline(cache_key):
            logger.info("Server %s is cached as offline, skipping A2S query", cache_key)
            self._query_stats["total_queries"] += 1
            self._query_stats["cache_hits"] += 1
            self._status(f"Server {cache_key} is offline, skipping mods query")
            return (None, "A2S")

        query_start_time = time.time()

        cache_key = f"{ip}:{query_port}"

        if use_cache:
            cached_mods = self.cache.get_cached_result(cache_key)

            if cached_mods is not None:
                self._query_stats["total_queries"] += 1
                self._query_stats["cache_hits"] += 1
                query_time_ms = int((time.time() - query_start_time) * 1000)
                self._query_stats["total_time_ms"] += query_time_ms
                logger.debug("A2S mods cache hit for %s", cache_key)
                self._progress("Cache hit", 100)
                self._status(f"Cache hit for mods on {ip}:{query_port}")
                return (
                    [
                        DayzMod(
                            hash=0, workshop_id_len=0, workshop_id=int(mod_id), name=""
                        )
                        for mod_id in cached_mods
                        if mod_id.isdigit()
                    ],
                    "CACHE",
                )

        # Check blacklist (entries expire after BLACKLIST_TTL_SECONDS)
        if self._is_blacklisted(cache_key):
            logger.info(
                "Server %s is A2S-blocked (blacklist), immediate fallback to API"
            )
            # Note: server_data not available here, fallback will try BattleMetrics only
            fallback_mods = await self._try_battlemetrics_fallback(
                ip,
                game_port,
                query_port,
                server_name=server_name,
                battlemetrics_id=battlemetrics_id,
            )
            if fallback_mods:
                self.cache.cache_result(
                    cache_key, [str(m.workshop_id) for m in fallback_mods]
                )
                return (fallback_mods, "API")
            return (None, "A2S")

        if not self._check_rate_limit(cache_key):
            logger.warning("Rate limit exceeded for server %s, skipping query")
            self._query_stats["rate_limited"] += 1
            self._status(f"Rate limited for mods query on {ip}:{query_port}")
            return (None, "A2S")

        self._query_stats["total_queries"] += 1
        if use_cache:
            self._query_stats["cache_misses"] += 1
        logger.info("Starting A2S query for server %s, query port: %d", ip, query_port)

        result, source = await self._query_mods_with_retry(
            ip,
            game_port,
            query_port,
            timeout,
            cache_key,
            query_start_time,
            server_name,
            battlemetrics_id,
        )

        if result is not None:
            # Vanilla / non-modded servers report [] (not None) and are
            # cached under the empty tag to avoid repeated offline queries.
            if not result:
                self.cache.cache_result(cache_key, [])
                self._query_stats["non_modded_servers"] += 1
                self._progress("Mod query completed (no mods)", 100)
                logger.info("Server %s has no mods (vanilla/non-modded)", cache_key)
            else:
                self._progress("Processing mods response", 90)
                self._progress("Mod query completed", 100)
                logger.info("Completed mods query for %s:%d", ip, query_port)
            self._status(f"Completed mods query for {ip}:{query_port}")
            return (result, source)

        # result is None → all mods retries exhausted; mods query failed.
        # Do NOT mark server as offline here — the server may be perfectly
        # reachable for other query types (info, players). The caller
        # (get_full_server_data_async / selected_server_components) handles
        # the overall failure/vanilla classification using server_info.
        self._query_stats["total_time_ms"] += int(
            (time.time() - query_start_time) * 1000
        )
        self._status(f"Mods query failed for {ip}:{query_port}")
        return (None, "A2S")

    async def _query_mods_attempt(
        self,
        ip: str,
        query_port: int,
        timeout: float,
        cache_key: str,
        query_start_time: float,
    ) -> list[DayzMod] | None:
        """Single attempt at getting mods from a server.

        Uses combined challenge+rules approach (like old version) to avoid
        race conditions between challenge and rules requests.

        - Returns None on network error (→ triggers retry).
        - Returns [] on successful query with no mods (→ no retry, vanilla server).
        - Returns List[DayzMod] on successful query with mods (→ no retry).
        """
        address = (ip, query_port)
        self._status(f"A2S querying mods on {ip}:{query_port}")

        # Use combined challenge+rules approach to avoid race conditions
        # This is more reliable than separate challenge + rules requests
        binary_rules = await self._query_rules_with_inline_challenge(address, timeout)

        # Check if we got an A2S_INFO response instead of A2S_RULES (vanilla server)
        if (
            binary_rules
            and len(binary_rules) > 0
            and binary_rules[0] in [A2S_INFO_RESPONSE, 0x41]
        ):  # 0x41 = A2S_CHALLENGE_RESPONSE
            if binary_rules[0] == 0x41:
                logger.debug(
                    "Server %s:%d doesn't support mod queries (responded with challenge response)",
                    ip,
                    query_port,
                )
                return None
            else:
                logger.debug(
                    "Server %s:%d is vanilla - responded with A2S_INFO", ip, query_port
                )
                return []  # vanilla server → return empty list, no retry

        # Check if server did not respond at all (binary_rules is None)
        if binary_rules is None:
            logger.debug(
                "Server %s:%d did not respond to A2S rules query", ip, query_port
            )
            return None  # rules phase ambiguous → retry in caller

        if not binary_rules:
            logger.debug(
                "A2S rules query returned an empty payload for %s:%d; "
                "treat as ambiguous (retry in caller)",
                ip,
                query_port,
            )
            return None  # ambiguous → retry in caller

        # 3. Parse rules response
        try:
            rules_dict = self.parser.parse_rules_response_binary(binary_rules)
            if rules_dict is None:
                logger.debug(
                    "Could not parse rules response from %s:%d, treating as non-modded server",
                    ip,
                    query_port,
                )
                return []

            decoded_result = A2SParserService.decode_dayz_rules(
                rules_dict, ip, query_port
            )

            if decoded_result is not None:
                # Keep the rules description (server MOTD) for the matching
                # get_full_server_data_async fetch, vanilla or modded alike.
                self._server_descriptions[cache_key] = (
                    decoded_result.description,
                    time.monotonic(),
                )

            if decoded_result is None or not decoded_result.mods:
                logger.debug(
                    "Server %s:%d is vanilla (no mods detected)", ip, query_port
                )
                return []

            mod_ids = [str(mod.workshop_id) for mod in decoded_result.mods]
            validated_mods = self.parser.validate_and_clean_mods(mod_ids)

            if validated_mods:
                self.cache.cache_result(cache_key, validated_mods)
                query_time_ms = int((time.time() - query_start_time) * 1000)
                self._query_stats["total_time_ms"] += query_time_ms
                logger.info(
                    "Successfully retrieved %d validated mods from %s:%d",
                    len(validated_mods),
                    ip,
                    query_port,
                )
                return decoded_result.mods

            return []
        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
        ) as e:  # pylint: disable=broad-exception-caught
            logger.warning("Error parsing mod rules from %s:%d: %s", ip, query_port, e)
            return []

    async def _query_rules_with_inline_challenge(
        self, address: tuple[str, int], timeout: float
    ) -> bytes | None:
        """Send RULES request with inline challenge handshake.

        This is more reliable than separate challenge + rules requests
        as it avoids race conditions with the server's response state.

        Returns:
            Raw rules response bytes, or None on failure.

        """
        A2S_RULES_REQUEST = b"\x56"
        try:
            challenge = await self.protocol_handler.send_challenge_request(
                address, A2S_RULES_REQUEST, timeout
            )

            if challenge is None:
                logger.debug("Challenge request failed for %s", address)
                return None

            # Send rules request with the challenge token
            response = await self.protocol_handler.send_rules_request(
                address, challenge, timeout
            )

            # Check for vanilla server response (A2S_INFO instead of A2S_RULES)
            if response and response[0] == A2S_INFO_RESPONSE:
                logger.debug("Server %s is vanilla (responded with INFO)", address)
                return response

            return response

        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
        ) as e:  # pylint: disable=broad-exception-caught
            if isinstance(e, OSError) and e.errno in FATAL_NETWORK_ERRNOS:
                # No network route: propagate so the retry wrapper can
                # fail fast instead of treating this as an ambiguous reply.
                raise
            logger.debug("Error in rules query with inline challenge: %s", e)
            return None

    async def _query_mods_with_retry(
        self,
        ip: str,
        game_port: int,
        query_port: int,
        timeout: float,
        cache_key: str,
        query_start_time: float,
        server_name: str | None = None,
        battlemetrics_id: str | None = None,
    ) -> tuple[list[DayzMod] | None, str]:
        """Retry wrapper for _query_mods_attempt.

        - Returns (None, "A2S") on permanent failure/timeout (server potentially lagging).
        - Returns ([], "A2S") on successful confirmed vanilla result.
        - Returns (List[DayzMod], "A2S") on successful modded result from A2S.
        - Returns (List[DayzMod], "API") on successful fallback from API.
        """
        max_retries: int = self.max_retries

        for attempt in range(max_retries + 1):
            try:
                # Progressive timeout: base_timeout + attempt (like old version)
                attempt_timeout = timeout + attempt
                mods = await asyncio.wait_for(
                    self._query_mods_attempt(
                        ip, query_port, attempt_timeout, cache_key, query_start_time
                    ),
                    timeout=attempt_timeout,
                )
                # Success case: total_queries/cache_misses were already
                # counted by get_server_mods_async when the session started.
                self._query_stats["total_time_ms"] += int(
                    (time.time() - query_start_time) * 1000
                )
                if mods is not None:
                    if mods:
                        self.cache.cache_result(
                            cache_key, [str(m.workshop_id) for m in mods]
                        )
                    return (mods, "A2S")
                else:
                    # _query_mods_attempt returned None (ambiguous/network failure)
                    raise ConnectionError(
                        f"Ambiguous response from {ip}:{query_port} during mods query"
                    )

            except TimeoutError:
                logger.warning(
                    "Mod query attempt %d/%d timed out for %s:%d",
                    attempt + 1,
                    max_retries + 1,
                    ip,
                    query_port,
                )
                if attempt < max_retries:
                    delay = self.retry_delay_base * (attempt + 1) * 2
                    await asyncio.sleep(delay)
            except (ConnectionError, OSError, struct.error) as exc:
                if isinstance(exc, OSError) and exc.errno in FATAL_NETWORK_ERRNOS:
                    # No network route at all: retries and API fallback
                    # cannot succeed either. Do not count this against the
                    # server blacklist — the network is at fault, not the
                    # server.
                    logger.warning(
                        "Fatal network error querying %s:%d: %s — "
                        "skipping retries and fallbacks",
                        ip,
                        query_port,
                        exc,
                    )
                    return (None, "A2S")
                logger.debug(
                    "Mod query attempt %d/%d failed for %s:%d: %s",
                    attempt + 1,
                    max_retries + 1,
                    ip,
                    query_port,
                    exc,
                )
                if attempt < max_retries:
                    delay = self.retry_delay_base * (attempt + 1)
                    await asyncio.sleep(delay)

        # All retries exhausted
        logger.warning(
            "All %d mod query attempts failed for %s:%d, trying API fallback",
            max_retries + 1,
            ip,
            query_port,
        )

        # Track failure for blacklist
        self._query_rate_limiter.record_failure(cache_key)

        # Permanent A2S failure → attempt API fallback
        # Note: server_data not available in this context, fallback will try BattleMetrics only
        fallback_mods = await self._try_battlemetrics_fallback(
            ip,
            game_port,
            query_port,
            server_name=server_name,
            battlemetrics_id=battlemetrics_id,
        )
        if fallback_mods:
            logger.info(
                "API fallback succeeded for %s with %d mods",
                cache_key,
                len(fallback_mods),
            )
            self.cache.cache_result(
                cache_key, [str(m.workshop_id) for m in fallback_mods]
            )
            return (fallback_mods, "API")

        return (None, "A2S")

    async def get_server_info_async(
        self,
        ip: str,
        query_port: int,
        timeout: float | None = None,
        quiet: bool = False,
    ) -> ServerInfo | None:
        """Query server info via A2S protocol.

        Args:
            ip: Server IP address.
            query_port: Query port.
            timeout: Optional timeout in seconds.
            quiet: When True, suppress per-server failure logging (batch
                callers emit their own aggregate log instead).

        Returns:
            ServerInfo if successful, None otherwise.

        """
        self._status(f"Querying A2S for info on {ip}:{query_port}")
        self._progress("Sending A2S query for info", 0)
        address = (ip, query_port)

        if timeout is None:
            timeout = self._calculate_adaptive_timeout(address)

        async def _attempt() -> ServerInfo:
            start_time = time.perf_counter()

            # Use combined challenge+info to avoid cross-address
            # future collisions in send_and_recv.
            response = await self.protocol_handler.send_info_with_challenge(
                address, b"S", timeout
            )
            if response is None:
                raise ConnectionError("Info request failed")

            latency = time.perf_counter() - start_time
            ping = int(latency * 1000)
            self._record_latency(address, latency)
            result = self.parser.parse_info_response(response, ping)
            if result is not None:
                self._query_stats["total_queries"] += 1
                self._query_stats["info_queries"] += 1
                return result
            raise ValueError("Failed to parse server info")

        try:
            result = await self._run_with_retry_preserving_callbacks(
                _attempt,
                timeout=timeout,
                max_retries=self.max_retries,
                quiet=quiet,
            )
            self._progress("Info query completed", 100)
            self._status(f"Completed info query for {ip}:{query_port}")
            return result
        except (TimeoutError, ConnectionError, OSError, ValueError) as e:
            if not quiet:
                logger.warning(
                    "Failed to get server info for %s:%d - %s",
                    ip,
                    query_port,
                    str(e) or type(e).__name__,
                )
            self._status(f"Info query failed for {ip}:{query_port}: {e}")
            return None

    async def get_rules(
        self, ip: str, query_port: int, timeout: float = 3.0
    ) -> dict[str, str] | None:
        """Query server rules via A2S protocol.

        Args:
            ip: Server IP address.
            query_port: Query port.
            timeout: Timeout in seconds.

        Returns:
            Dict of rules if successful, None otherwise.

        """
        self._status(f"Querying A2S for rules on {ip}:{query_port}")
        self._progress("Sending A2S query for rules", 0)
        address = (ip, query_port)

        async def _attempt() -> dict[str, str]:
            challenge = await self.protocol_handler.send_challenge_request(
                address, b"S", timeout
            )
            if challenge is None:
                raise ConnectionError("Challenge request failed")

            response = await self.protocol_handler.send_rules_request(
                address, challenge, timeout
            )
            if response is None:
                raise ConnectionError("Rules request failed")

            result = self.parser.parse_rules_response(response)
            if result is not None:
                self._query_stats["total_queries"] += 1
                self._query_stats["rules_queries"] += 1
                return result
            raise ValueError("Failed to parse rules response")

        try:
            result = await self._run_with_retry_preserving_callbacks(
                _attempt, timeout=timeout, max_retries=self.max_retries
            )
            self._progress("Rules query completed", 100)
            self._status(f"Completed rules query for {ip}:{query_port}")
            return result
        except (TimeoutError, ConnectionError, OSError, ValueError) as e:
            logger.warning(
                "Failed to get rules for %s:%d: %s",
                ip,
                query_port,
                str(e) or type(e).__name__,
            )
            self._status(f"Rules query failed for {ip}:{query_port}: {e}")
            return None

    async def _try_battlemetrics_fallback(
        self,
        ip: str,
        game_port: int,
        query_port: int,
        server_name: str | None = None,
        battlemetrics_id: str | None = None,
    ) -> list[DayzMod] | None:
        """Fall back to the mod list APIs when A2S is blocked."""
        return await self._fallback_strategy.try_api_fallback(
            ip,
            game_port,
            query_port,
            server_name=server_name,
            battlemetrics_id=battlemetrics_id,
        )

    @property
    def rate_limiter(self) -> TokenBucketRateLimiter:
        """Token bucket limiter used for per-server query limits."""
        return cast(TokenBucketRateLimiter, self._query_rate_limiter.rate_limiter)

    @rate_limiter.setter
    def rate_limiter(self, limiter: TokenBucketRateLimiter) -> None:
        """Replace the token bucket limiter used for rate limiting."""
        self._query_rate_limiter.rate_limiter = limiter

    @property
    def MAX_A2S_FAILURES(self) -> int:  # pylint: disable=invalid-name
        """Number of A2S failures after which a server is blacklisted."""
        return self._query_rate_limiter.max_failures

    @MAX_A2S_FAILURES.setter
    def MAX_A2S_FAILURES(self, value: int) -> None:  # pylint: disable=invalid-name
        """Set the number of A2S failures before blacklisting."""
        self._query_rate_limiter.max_failures = value

    @property
    def BLACKLIST_TTL_SECONDS(self) -> float:  # pylint: disable=invalid-name
        """Time in seconds before a blacklist entry expires."""
        return self._query_rate_limiter.blacklist_ttl_seconds

    @BLACKLIST_TTL_SECONDS.setter
    def BLACKLIST_TTL_SECONDS(  # pylint: disable=invalid-name
        self, value: float
    ) -> None:
        """Set the blacklist entry TTL in seconds."""
        self._query_rate_limiter.blacklist_ttl_seconds = value

    @property
    def _a2s_rules_blacklist(self) -> dict[str, int]:
        """Mapping of server key to A2S failure count."""
        return self._query_rate_limiter.blacklist

    @_a2s_rules_blacklist.setter
    def _a2s_rules_blacklist(self, value: dict[str, int]) -> None:
        """Replace the A2S blacklist failure counts."""
        self._query_rate_limiter.blacklist = value

    @property
    def _a2s_rules_blacklist_ts(self) -> dict[str, float]:
        """Mapping of server key to last A2S failure timestamp."""
        return self._query_rate_limiter.blacklist_timestamps

    @_a2s_rules_blacklist_ts.setter
    def _a2s_rules_blacklist_ts(self, value: dict[str, float]) -> None:
        """Replace the A2S blacklist failure timestamps."""
        self._query_rate_limiter.blacklist_timestamps = value

    @property
    def _query_stats(self) -> dict[str, int]:
        """Query counters shared with the rate limiter."""
        return self._query_stats_collector.stats

    @_query_stats.setter
    def _query_stats(self, value: dict[str, int]) -> None:
        """Replace the query counters and share them with the rate limiter."""
        self._query_stats_collector.stats = value
        self._query_rate_limiter.stats = value

    @property
    def _latency_history(self) -> dict[str, list[float]]:
        """Recent latency samples per server used by adaptive timeouts."""
        return self._query_stats_collector.latency_history

    @_latency_history.setter
    def _latency_history(self, value: dict[str, list[float]]) -> None:
        """Replace the per-server latency history."""
        self._query_stats_collector.latency_history = value

    def _check_rate_limit(self, server_key: str) -> bool:
        """Check if server is rate limited.

        Args:
            server_key: Server identifier.

        Returns:
            True if request allowed, False if rate limited.

        """
        return self._query_rate_limiter.check_rate_limit(server_key)

    def _calculate_adaptive_timeout(self, address: tuple[str, int]) -> float:
        """Calculate adaptive timeout based on latency history.

        Args:
            address: Server (ip, port) tuple.

        Returns:
            Calculated timeout in seconds.

        """
        return self._query_stats_collector.calculate_adaptive_timeout(address)

    def _record_latency(self, address: tuple[str, int], latency: float) -> None:
        """Record latency for adaptive timeout calculation.

        Args:
            address: Server (ip, port) tuple.
            latency: Latency in seconds.

        """
        self._query_stats_collector.record_latency(address, latency)

    def get_query_stats(self) -> dict[str, int]:
        """Get query statistics.

        Returns:
            Copy of query stats dictionary.

        """
        return self._query_stats_collector.get_stats()

    def log_query_stats(self) -> None:
        """Log query statistics to logger."""
        self._query_stats_collector.log_stats(logger)

    def clear_cache(self) -> None:
        """Clear all cache entries and blacklist."""
        self.cache.clear_cache()
        self._query_rate_limiter.clear_blacklist()
        logger.info("Cache and A2S blacklist cleared")

    def clear_blacklist(self) -> None:
        """Clear A2S blacklist manually."""
        self._query_rate_limiter.clear_blacklist()
        logger.info("A2S blacklist cleared")

    def _is_blacklisted(self, server_key: str) -> bool:
        """Tell whether a server is currently blacklisted.

        Entries older than ``BLACKLIST_TTL_SECONDS`` are ignored and dropped
        so the server is retried on the next query. An entry without a
        failure timestamp is treated as expired so a server can never stay
        blacklisted forever.
        """
        return self._query_rate_limiter.is_blacklisted(server_key)

    def set_cache_ttl(self, ttl_seconds: int) -> None:
        """Set cache TTL.

        Args:
            ttl_seconds: TTL in seconds for cache entries.

        """
        self.cache.set_cache_ttl(ttl_seconds)

    async def close(self) -> None:
        """Close the orchestrator and release resources."""
        self._server_descriptions.clear()
        await self.protocol_handler.close()
        await super().close()
        logger.debug("A2SQueryOrchestrator closed")
