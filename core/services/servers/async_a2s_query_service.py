# ===============================================================================
# LICENSE ATTRIBUTION NOTICE
# ===============================================================================
#
# This service contains reimplemented logic inspired by the following MIT-licensed projects:
#
# - python-a2s by Gabriel Huber (https://github.com/Yepoleb/python-a2s)
#   Copyright (c) 2020 Gabriel Huber
#   License: MIT
#
# - dayzquery by Gabriel Huber (https://github.com/Yepoleb/dayzquery)
#   Copyright (c) 2022 Gabriel Huber
#   License: MIT
#
# The original MIT licenses are preserved in:
# - gui/vendor/licenses/python-a2s_LICENSE
# - gui/vendor/licenses/dayzquery_LICENSE
#
# Self-contained A2S implementation, protocol-compatible with the
# original libraries for the DayZQt project.
# ===============================================================================

"""Asynchronous A2S Query Service Module.

This module provides an asynchronous implementation of the A2S (Source Engine
Query) protocol for querying DayZ servers. It enables non-blocking queries
with proper error handling, network resilience, caching, and rate limiting.

Classes:
    AsyncA2SQueryService: Asynchronous A2S query service with caching and rate limiting.

Note:
    This implementation contains logic inspired by python-a2s and dayzquery
    (MIT-licensed). See LICENSE ATTRIBUTION NOTICE for details.

"""

import io
from collections.abc import Callable
from concurrent.futures import Future
from typing import Any

from core.async_runtime import AsyncRuntime

# Import AsyncRuntime for default runtime creation
from core.interfaces.server_interfaces import (
    IAsyncA2SQueryService,
    IBattleMetricsAPIClientAsync,
)
from core.services.base_async_service import BaseAsyncService
from core.services.mods.download.rate_limiter import TokenBucketRateLimiter
from core.services.network.async_udp_client import AsyncUDPClient
from core.services.servers.a2s_cache_service import A2SCacheService
from core.services.servers.a2s_parser_service import MOD_ID_PATTERN, A2SParserService
from core.services.servers.a2s_protocol_handler import A2SProtocolHandler
from core.services.servers.a2s_query_orchestrator import A2SQueryOrchestrator
from core.services.servers.mod_list_api_service import ModListApiService
from core.types.a2s_data_classes import (
    DayzMod,
    DayzRules,
    ServerInfo,
)
from core.utils.memory_utils import get_process_rss_bytes
from core.utils.safe_logging import get_safe_logger


def _result_wait_timeout(timeout: float, max_retries: int) -> float:
    """Upper bound on the total duration of a query with the given retries.

    The async query may run up to ``max_retries + 1`` attempts of
    ``timeout`` seconds each, plus the exponential backoff between
    attempts (base delay 1.0).
    """
    backoff_sum: float = sum(1.0 * (2**i) for i in range(max_retries))
    return timeout * (max_retries + 1) + backoff_sum


class A2SProtocolError(Exception):
    """Exception raised for A2S protocol-specific errors."""


__all__ = ["MOD_ID_PATTERN", "A2SProtocolError", "AsyncA2SQueryService"]

logger = get_safe_logger(__name__)


class AsyncA2SQueryService(BaseAsyncService, IAsyncA2SQueryService):
    """Thin wrapper around A2SQueryOrchestrator and A2SProtocolHandler.

    Exposes the public A2S query API.

    Attributes:
        udp_client: UDP client for network communication.
        _parser: Parser service for A2S responses.
        _cache: Cache service for query results.
        _rate_limiter: Rate limiter for per-server query limits.
        _protocol_handler: Low-level protocol handler.
        _orchestrator: Query orchestrator with full logic.

    """

    def __init__(
        self,
        runtime: Any | None = None,
        rate_limiter: TokenBucketRateLimiter | None = None,
        status_callback: Callable[[str], None] | None = None,
        progress_callback: Callable[[str, int], None] | None = None,
        max_retries: int = 3,
        mod_list_api_service: ModListApiService | None = None,
    ) -> None:
        """Initialize the asynchronous A2S service.

        Args:
            runtime: Optional AsyncRuntime instance. If None, uses default.
            rate_limiter: Optional TokenBucketRateLimiter. If None,
                a default (10 RPM, burst=10) is created.
            status_callback: Optional callback for status messages.
            progress_callback: Optional callback for progress updates (message, percent).
            max_retries: Maximum number of retry attempts for queries (default 3).
            mod_list_api_service: Optional ModListApiService for mod metadata lookups.

        """
        super().__init__(default_timeout=3.0, max_retries=max_retries)
        self.logger = get_safe_logger(__name__)
        self.runtime = runtime or AsyncRuntime()
        self.udp_client = AsyncUDPClient(self.runtime)
        self._parser = A2SParserService()
        self._cache = A2SCacheService()
        self._rate_limiter = rate_limiter or TokenBucketRateLimiter()
        self._protocol_handler = A2SProtocolHandler(self.udp_client)
        # The BattleMetrics client is injected by the composition root.
        self._battlemetrics_client: IBattleMetricsAPIClientAsync | None = None
        battlemetrics_client = self._battlemetrics_client

        self._orchestrator = A2SQueryOrchestrator(
            self._protocol_handler,
            self._parser,
            self._cache,
            self._rate_limiter,
            battlemetrics_client=battlemetrics_client,
            async_runtime=self.runtime,
            status_callback=status_callback,
            progress_callback=progress_callback,
            max_retries=max_retries,
            mod_list_api_service=mod_list_api_service,
        )
        logger.debug("AsyncA2SQueryService initialized (wrapper)")

    # Public async API - delegate to orchestrator
    async def get_full_server_data_async(
        self,
        ip: str,
        game_port: int,
        query_port: int,
        timeout: float = 12.0,
        use_cache: bool = True,
        server_name: str | None = None,
    ) -> tuple[list[DayzMod] | None, ServerInfo | None, str]:
        """Retrieve full server data (mods, info) delegating to orchestrator.

        Returns:
            Tuple of (mods, server_info, mod_source)
            mod_source is "A2S" for direct A2S results, "API" for fallback results,
            or "CACHE" for cached results.

        """
        return await self._orchestrator.get_full_server_data_async(
            ip, game_port, query_port, timeout, use_cache, server_name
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
        return await self._orchestrator.get_server_mods_async(
            ip, query_port, game_port, timeout, use_cache, server_name, battlemetrics_id
        )

    async def get_server_info_async(
        self,
        ip: str,
        query_port: int,
        timeout: float | None = None,
        quiet: bool = False,
    ) -> ServerInfo | None:
        """Retrieve server info with optimized error handling for unresponsive servers.

        Args:
            ip: Server IP address.
            query_port: Query port number.
            timeout: Timeout in seconds (uses default if None).
            quiet: When True, suppress per-server failure logging.

        Returns:
            ServerInfo object or None if query fails.

        """
        effective_timeout = timeout or self.default_timeout

        try:
            # Run with retry, but implement early exit for unresponsive servers
            result = await self._orchestrator.get_server_info_async(
                ip, query_port, effective_timeout, quiet=quiet
            )
            return result
        except TimeoutError:
            if not quiet:
                logger.warning(
                    "Server %s:%d did not respond to info query, skipping retries",
                    ip,
                    query_port,
                )
            return None
        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
        ) as e:  # pylint: disable=broad-exception-caught
            if not quiet:
                logger.warning(
                    "Error getting server info for %s:%d: %s", ip, query_port, e
                )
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
        return await self._orchestrator.get_rules(ip, query_port, timeout)

    def set_callbacks(
        self,
        status_cb: Callable[[str], None] | None,
        progress_cb: Callable[[str, int], None] | None,
    ) -> None:
        """Update status and progress callbacks on the underlying orchestrator."""
        self._orchestrator.set_callbacks(status_cb, progress_cb)

    # Sync wrappers
    def get_server_mods(
        self,
        ip: str,
        port: int,
        query_port: int,
        timeout: float = 8.0,
        use_cache: bool = True,
    ) -> tuple[list[DayzMod] | None, str]:
        """Sync wrapper for get_server_mods_async. Returns (None, "A2S") on failure."""
        try:
            from core.async_runtime import async_runtime

            future: Future[tuple[list[DayzMod] | None, str]] = (
                async_runtime.submit_coroutine(
                    self.get_server_mods_async(ip, query_port, port, timeout, use_cache)
                )
            )
            # Result will be (None, "A2S") if all retries failed, or (List[DayzMod], source)
            return future.result(
                timeout=_result_wait_timeout(timeout, self.max_retries)
            )
        # Sync wrappers must never propagate: futures may wrap arbitrary errors.
        except (  # pylint: disable=broad-exception-caught
            RuntimeError,
            TimeoutError,
            Exception,
        ) as e:
            self.logger.warning(
                "Error in get_server_mods: %s: %s",
                type(e).__name__,
                str(e),
                exc_info=True,
            )
            return (None, "A2S")

    def get_server_info(
        self, ip: str, query_port: int, timeout: float = 3.0
    ) -> ServerInfo | None:
        """Synchronous wrapper for get_server_info_async."""
        try:
            from core.async_runtime import async_runtime

            future: Future[ServerInfo | None] = async_runtime.submit_coroutine(
                self.get_server_info_async(ip, query_port, timeout)
            )
            return future.result(
                timeout=_result_wait_timeout(timeout, self.max_retries)
            )
        # Sync wrappers must never propagate: futures may wrap arbitrary errors.
        except (  # pylint: disable=broad-exception-caught
            RuntimeError,
            TimeoutError,
            Exception,
        ) as e:
            self.logger.warning(
                "Error in get_server_info: %s: %s",
                type(e).__name__,
                str(e),
                exc_info=True,
            )
            return None

    def get_full_server_data(
        self,
        ip: str,
        game_port: int,
        query_port: int,
        timeout: float = 12.0,
        use_cache: bool = True,
        server_name: str | None = None,
    ) -> tuple[list[DayzMod] | None, ServerInfo | None, str]:
        """Sync wrapper for get_full_server_data_async.

        Blocking call - use in non-GUI threads only.

        Args:
            ip: Server IP address.
            game_port: Game port number.
            query_port: A2S query port number.
            timeout: Timeout in seconds.
            use_cache: When False, bypass the A2S mods result cache so the
                query always hits the server (fresh workshop IDs).
            server_name: Optional server name used by API fallbacks.

        Returns:
            Tuple of (mods, server_info, mod_source)
            mod_source is "A2S" for direct A2S results, "API" for fallback results,
            or "CACHE" for cached results.

        """
        try:
            from core.async_runtime import async_runtime

            future: Future[tuple[list[DayzMod] | None, ServerInfo | None, str]] = (
                async_runtime.submit_coroutine(
                    self.get_full_server_data_async(
                        ip,
                        game_port,
                        query_port,
                        timeout,
                        use_cache,
                        server_name=server_name,
                    )
                )
            )
            return future.result(
                timeout=_result_wait_timeout(timeout, self.max_retries)
            )
        except TimeoutError as e:
            # Expected path for unreachable servers: warn without a
            # traceback so logs stay readable.
            self.logger.warning(
                "A2S query timed out: %s",
                str(e) or "no details",
            )
            return (None, None, "A2S")
        # Sync wrappers must never propagate: futures may wrap arbitrary errors.
        except (  # pylint: disable=broad-exception-caught
            RuntimeError,
            Exception,
        ) as e:
            self.logger.warning(
                "Error in get_full_server_data: %s: %s",
                type(e).__name__,
                str(e) or "no details",
                exc_info=True,
            )
            return (None, None, "A2S")

    def get_query_stats(self) -> dict[str, int]:
        """Get query statistics.

        Returns:
            Copy of query stats dictionary, including A2S cache entry
            counts and the process RSS for memory diagnostics.

        """
        stats = self._orchestrator.get_query_stats()
        stats.update(self._cache.get_cache_stats())
        rss_bytes = get_process_rss_bytes()
        if rss_bytes is not None:
            stats["process_rss_bytes"] = rss_bytes
        return stats

    def log_query_stats(self) -> None:
        """Log query statistics."""
        self._orchestrator.log_query_stats()

    def clear_cache(self) -> None:
        """Clear all cache entries."""
        self._cache.clear_cache()

    def set_cache_ttl(self, ttl_seconds: int) -> None:
        """Set cache TTL.

        Args:
            ttl_seconds: TTL in seconds for cache entries.

        """
        self._cache.set_cache_ttl(ttl_seconds)

    async def close(self) -> None:
        """Close the service and release resources."""
        await self._orchestrator.close()

    # Delegate to orchestrator
    def _set_callbacks(
        self,
        status: Callable[[str], None] | None = None,
        progress: Callable[[str, int], None] | None = None,
    ) -> None:
        """Propagate status callbacks to the query orchestrator."""
        super()._set_callbacks(status, progress)
        if hasattr(self._orchestrator, "set_callbacks"):
            self._orchestrator.set_callbacks(status, progress)

    def _parse_info_response(self, data: bytes, ping: int) -> ServerInfo | None:
        """Parse a raw A2S info response into server info."""
        return self._parser.parse_info_response(data, ping)

    def _parse_source_info(self, data: bytes, ping: int) -> ServerInfo | None:
        """Parse a Source engine info response into server info."""
        return self._parser._parse_source_info(data, ping)

    def _parse_goldsrc_info(self, data: bytes, ping: int) -> ServerInfo | None:
        """Parse a GoldSrc engine info response into server info."""
        return self._parser._parse_goldsrc_info(data, ping)

    def _parse_rules_response(self, data: bytes) -> dict[str, str] | None:
        """Parse a raw A2S rules response into a key/value mapping."""
        return self._parser.parse_rules_response(data)

    @staticmethod
    def _decode_dayz_rules(
        rules_resp: dict[bytes, bytes],
        ip: str = "unknown",
        query_port: int = 0,
    ) -> DayzRules | None:
        """Decode raw DayZ rules bytes into structured rules."""
        return A2SParserService.decode_dayz_rules(rules_resp, ip, query_port)

    @staticmethod
    def _validate_and_clean_mods(mods: list[str]) -> list[str] | None:
        """Validate and clean a raw mod list from A2S rules."""
        return A2SParserService.validate_and_clean_mods(mods)

    def _is_server_cached_offline(self, cache_key: str) -> bool:
        """Check if server is cached as offline (delegates to A2SCacheService)."""
        return self._cache.is_server_cached_offline(cache_key)

    def is_server_cached_offline(self, cache_key: str) -> bool:
        """Check if server is cached as offline (public alias)."""
        return self._cache.is_server_cached_offline(cache_key)

    def cache_server_offline(self, cache_key: str) -> None:
        """Mark a server as offline in the A2S cache."""
        self._cache.cache_server_offline(cache_key)

    def get_cached_server_info(self, cache_key: str) -> ServerInfo | None:
        """Return a cached A2S_INFO result, or None if absent/expired."""
        return self._cache.get_cached_info(cache_key)

    def cache_server_info(self, cache_key: str, info: ServerInfo) -> None:
        """Store an A2S_INFO result in the cache."""
        self._cache.cache_info(cache_key, info)

    @property
    def info_cache_ttl(self) -> int:
        """TTL in seconds applied to cached A2S_INFO results."""
        return self._cache.cache_ttl

    @property
    def _query_stats(self) -> dict[str, int]:
        """Expose query statistics from the orchestrator."""
        return self._orchestrator._query_stats

    @property
    def _latency_history(self) -> dict[str, list[float]]:
        """Expose latency history from the orchestrator."""
        return self._orchestrator._latency_history

    def _check_rate_limit(self, server_key: str) -> bool:
        """Check rate limit via the orchestrator."""
        return self._orchestrator._check_rate_limit(server_key)

    def _calculate_adaptive_timeout(self, address: tuple[str, int]) -> float:
        """Calculate adaptive timeout via the orchestrator."""
        return self._orchestrator._calculate_adaptive_timeout(address)

    def _record_latency(self, address: tuple[str, int], latency: float) -> None:
        """Record latency via the orchestrator."""
        self._orchestrator._record_latency(address, latency)

    @staticmethod
    def _read_cstring(reader: io.BytesIO) -> bytes:
        """Read a null-terminated C string from BytesIO."""
        chunks = []
        while True:
            char = reader.read(1)
            if not char or char == b"\x00":
                break
            chunks.append(char)
        return b"".join(chunks)

    @property
    def battlemetrics_client(self) -> IBattleMetricsAPIClientAsync | None:
        """Get BattleMetrics client.

        Returns:
            BattleMetrics client instance or None.

        """
        return self._battlemetrics_client

    @battlemetrics_client.setter
    def battlemetrics_client(self, value: IBattleMetricsAPIClientAsync | None) -> None:
        """Set BattleMetrics client.

        Args:
            value: BattleMetrics client instance or None.

        """
        self._battlemetrics_client = value
        self._orchestrator.battlemetrics_client = value
