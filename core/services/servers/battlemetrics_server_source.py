"""BattleMetrics Server Source Module.

This module provides an implementation of IServerSource for fetching
DayZ server listings from the BattleMetrics API. It supports parallel
region fetching, caching, and server indexing for fast lookups.

Classes:
    BattleMetricsServerSource: BattleMetrics API implementation for DayZ server listing.

Note:
    The service splits large regions into sub-regions to bypass API limits
    and uses parallel fetching for improved performance.

"""

import contextlib
import json
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from concurrent.futures import Future
from typing import Any, ClassVar

import aiohttp

from core.async_runtime import async_runtime
from core.config.default_config import DefaultConfig
from core.interfaces.infrastructure_interfaces import (
    ICacheService,
    IPreferencesController,
)
from core.interfaces.server_interfaces import (
    IBattleMetricsAPIClientAsync,
    IBattleMetricsResponseParser,
    IServerSource,
)
from core.services.cache.servers_cache_service import ServersCacheService
from core.services.servers.base_server_source import BaseServerSource
from core.services.servers.battlemetrics_api_client import RequestError
from core.types.server import Server
from core.utils.exceptions import ServerFetchError
from core.utils.preference_values import pref_int
from core.utils.progress_tracker import create_parallel_progress
from core.utils.safe_logging import get_safe_logger


def _is_gui_thread() -> bool:
    """Return True when called on the Qt GUI thread."""
    try:
        from PyQt6.QtCore import QCoreApplication, QThread
        from PyQt6.QtWidgets import QApplication

        app: QCoreApplication | None = QApplication.instance()
        return app is not None and QThread.currentThread() == app.thread()
    except (ImportError, AttributeError, RuntimeError):
        return False


class BattleMetricsServerSource(BaseServerSource, IServerSource):
    """BattleMetrics API implementation for DayZ server listing.

    Fetches server data from the BattleMetrics API with support for
    parallel region fetching, caching, and server indexing. Splits large
    regions into sub-regions to bypass API limits and provides fast lookups
    by ID or IP:port.

    Attributes:
        api_client: BattleMetrics API client.
        response_parser: Parser for BattleMetrics API responses.
        preferences_controller: Preferences controller for configuration.
        max_servers_to_fetch: Maximum number of servers to fetch.
        _async_runtime: AsyncRuntime for async operations.

    """

    # Region mapping for continent codes to major country codes
    # Split large regions into sub-regions to bypass API limits
    REGION_MAPPING: ClassVar[dict[str, Any]] = {  # North America split by country
        "NA_US": ["US"],
        "NA_CA": ["CA"],
        "NA_MX": ["MX"],
        # Europe split into smaller sub-regions
        "EU_DE": ["DE"],
        "EU_FR": ["FR"],
        "EU_GB": ["GB"],
        "EU_NL_BE": ["NL", "BE"],
        "EU_AT_CH": ["AT", "CH"],
        "EU_PL_CZ": ["PL", "CZ"],
        "EU_NORDIC": ["FI", "NO", "DK", "SE"],
        "EU_EAST": ["UA", "RU"],
        "EU_SOUTH": ["ES", "IT"],
        # Asia split by sub-region
        "AS_CN": ["CN"],
        "AS_JP_KR": ["JP", "KR"],
        "AS_HK_TW": ["HK", "TW"],
        "AS_SEA": ["SG", "IN", "TH", "ID", "MY", "PH", "VN"],
        # Other regions remain the same
        "SA": ["BR", "AR", "CL", "CO", "PE"],
        "OC": ["AU", "NZ"],
    }

    base_url = "https://api.battlemetrics.com/servers"
    game_filter = "dayz"
    cache_key = "battlemetrics_servers"
    cache_domain = "battlemetrics_servers"

    def __init__(
        self,
        api_client: IBattleMetricsAPIClientAsync,
        response_parser: IBattleMetricsResponseParser,
        cache_service: ICacheService,
        preferences_controller: IPreferencesController,
        gui_thread_probe: Callable[[], bool] | None = None,
    ) -> None:
        """Initialize the BattleMetricsServerSource.

        Args:
            api_client: BattleMetrics API client.
            response_parser: Parser for BattleMetrics API responses.
            cache_service: Cache service for server data.
            preferences_controller: Preferences controller.
            gui_thread_probe: Optional callable reporting whether the
                current thread is the Qt GUI thread; defaults to the
                Qt-based ``_is_gui_thread``.

        """
        servers_cache = (
            cache_service if isinstance(cache_service, ServersCacheService) else None
        )
        super().__init__(
            servers_cache=servers_cache,
            cache_service=cache_service,
            cache_domain=self.cache_domain,
            cache_key=self.cache_key,
        )

        self.api_client = api_client
        self.response_parser = response_parser
        self.preferences_controller = preferences_controller
        self._is_gui_thread = gui_thread_probe or _is_gui_thread
        self.logger = get_safe_logger(__name__)

        # Use the module-level async_runtime (patchable in tests)
        self._async_runtime = async_runtime

        self.max_servers_to_fetch = int(
            self.preferences_controller.get(
                "battlemetrics_max_servers", DefaultConfig.BATTLEMETRICS_MAX_SERVERS
            )
        )
        self.logger.info(
            f"Initialized with max_servers_to_fetch={self.max_servers_to_fetch}"
        )
        if not self.api_client.api_key:
            self.logger.warning(
                "API key is not configured. Server browsing will be limited."
            )
        else:
            # Test API key asynchronously
            if self._async_runtime.is_running():
                try:
                    future: Future[bool] = self._async_runtime.submit_coroutine(
                        self.api_client.test_api_key_async()
                    )
                    if self._is_gui_thread():
                        # Blocking on future.result() here would freeze the UI
                        # while the HTTP key check runs on the async runtime.
                        future.add_done_callback(self._on_api_key_test_done)
                    else:
                        self._log_api_key_test_result(future)
                except (
                    AttributeError,
                    RuntimeError,
                    OSError,
                    ValueError,
                    TypeError,
                ) as e:
                    self.logger.warning(f"Failed to test API key: {e}")
            else:
                self.logger.warning("Cannot test API key - AsyncRuntime not available")

    @property
    def provides_api_rank(self) -> bool:
        """BattleMetrics provides an official server rank via its API."""
        return True

    def __del__(self) -> None:
        """Cleanup on destruction - no need to stop global AsyncRuntime."""
        # Global AsyncRuntime is managed elsewhere, don't stop it here

    def _log_api_key_test_result(self, future: Future[bool]) -> None:
        """Wait for the API key test and log the outcome."""
        try:
            is_valid = future.result(timeout=10.0)
        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
        ) as e:
            self.logger.warning(f"Failed to test API key: {e}")
            return
        if is_valid:
            return
        if self.api_client.subscription_blocked:
            self.logger.warning(
                "API key was rejected: the BattleMetrics API "
                "requires a paid subscription. Server browsing "
                "from BattleMetrics is disabled for this session."
            )
        else:
            self.logger.warning(
                "API key validation failed. Server browsing will be limited."
            )

    def _on_api_key_test_done(self, future: Future[bool]) -> None:
        """Done-callback variant used on the GUI thread (non-blocking)."""
        self._log_api_key_test_result(future)

    def _get_cache_ttl(self) -> int:
        """Return the configured server cache TTL in seconds."""
        return pref_int(
            self.preferences_controller,
            "server_cache_ttl",
            DefaultConfig.SERVER_CACHE_TTL,
        )

    def _rebuild_indexes(self, servers: Sequence[dict[str, Any]]) -> None:
        """Rebuild the ID and IP/port lookup indexes from servers.

        Builds fresh dicts and swaps them in atomically so concurrent
        readers never observe a half-cleared index.
        """
        server_index: dict[str, Server] = {}
        ip_port_index: dict[str, Server] = {}
        for server in servers:
            typed = Server.from_dict(server)
            if server_id := typed.get("id"):
                server_index[str(server_id)] = typed
            if ip := typed.get("ip"):
                port = typed.get("port")
                if port:
                    ip_port_index[f"{ip}:{port}"] = typed

                query_port = typed.get("query_port") or typed.get("portQuery")
                if query_port and port and query_port != port:
                    ip_port_index[f"{ip}:{query_port}"] = typed
        self._server_index = server_index
        self._ip_port_index = ip_port_index

    def _read_cache(self) -> tuple[list[Server] | None, int | None, bool]:
        """Read servers from cache (ServersCacheService then regular cache service).

        Returns:
            Tuple of (cached_servers, cache_age, from_servers_cache).
            cached_servers is None if no cache found.
            cache_age is the age in seconds of the ServersCacheService cache, or None.
            from_servers_cache is True if servers came from ServersCacheService.

        """
        # ServersCacheService (preferred, faster)
        if self.servers_cache:
            try:
                cached_servers = self.servers_cache.get_servers(self.cache_key)
                if cached_servers:
                    cache_age = self.servers_cache.get_cache_age(self.cache_key)
                    return (
                        [Server.from_dict(s) for s in cached_servers],
                        cache_age,
                        True,
                    )
            except (OSError, RuntimeError, ValueError) as e:
                self.logger.error(f"ServersCache read error: {e}")

        # Fallback to regular cache service
        cached_servers = self.cache_service.get_domain(
            self.cache_domain, self.cache_key
        )
        if cached_servers:
            return [Server.from_dict(s) for s in cached_servers], None, False

        return None, None, False

    def get_servers_paginated(
        self,
        filters: dict[str, Any] | None = None,
        force_refresh: bool = False,
        progress_callback: Callable[[int], None] | None = None,
    ) -> Iterator[list[Server]]:
        """Yield pages of BattleMetrics servers, using cache when possible."""
        if not self.api_client.api_key:
            self.logger.warning("No API key configured. Cannot fetch servers.")
            return

        use_cache = self.preferences_controller.get(
            "server_cache_enabled", DefaultConfig.SERVER_CACHE_ENABLED
        )
        has_filters = bool(filters)

        # Allow cache usage even with force_refresh if data is recent (< 5 min)
        cache_ttl_fresh = 300  # 5 minutes in seconds

        if use_cache and not has_filters:
            cached_servers, cache_age, from_servers_cache = self._read_cache()
            if cached_servers:
                if from_servers_cache:
                    use_fresh_cache = (
                        cache_age is not None and cache_age < cache_ttl_fresh
                    )
                    if not force_refresh or use_fresh_cache:
                        self.logger.info(
                            f"ServersCache hit: {len(cached_servers)} servers"
                            + (f" (fresh: {cache_age}s)" if use_fresh_cache else "")
                        )
                        self._rebuild_indexes(cached_servers)
                        yield cached_servers
                        return
                else:
                    if not force_refresh:
                        self.logger.info(
                            f"Cache hit for '{self.cache_key}'. "
                            f"Yielding {len(cached_servers)} servers."
                        )
                        self._rebuild_indexes(cached_servers)
                        yield cached_servers
                        return

        self.logger.info(
            "Cache miss or force_refresh. Fetching from BattleMetrics API."
        )

        with self._fetch_lock:
            if use_cache and not force_refresh and not has_filters:
                cached_servers, cache_age, from_servers_cache = self._read_cache()
                if cached_servers:
                    if from_servers_cache:
                        self.logger.info(
                            f"ServersCache hit: {len(cached_servers)} servers"
                        )
                    else:
                        self.logger.info(
                            "Cache populated while waiting for lock. "
                            "Yielding from cache."
                        )
                    self._rebuild_indexes(cached_servers)
                    yield cached_servers
                    return

            all_servers: list[Server] = []
            cache_ttl = self._get_cache_ttl()
            fetch_successful = False
            error_encountered = None

            try:
                for page in self._fetch_from_api(filters, progress_callback):
                    fetch_successful = True
                    if not has_filters:
                        all_servers.extend(page)
                        if use_cache:
                            cache_ttl = self._get_cache_ttl()

                            # Use ServersCacheService if available for better performance
                            if self.servers_cache:
                                try:
                                    self.servers_cache.set_servers(
                                        self.cache_key, all_servers
                                    )
                                    self.logger.info(
                                        f"Cached {len(all_servers)} servers via ServersCache"
                                    )
                                except (OSError, RuntimeError, ValueError) as e:
                                    self.logger.error(f"ServersCache write error: {e}")
                                    # Fallback to regular cache service
                                    self.cache_service.set_domain(
                                        self.cache_domain,
                                        self.cache_key,
                                        all_servers,
                                        cache_ttl,
                                    )
                                    self.logger.info(
                                        f"Cached {len(all_servers)} servers via regular cache"
                                    )
                            else:
                                # Fallback to regular cache service
                                self.cache_service.set_domain(
                                    self.cache_domain,
                                    self.cache_key,
                                    all_servers,
                                    cache_ttl,
                                )
                                self.logger.info(
                                    f"Cached {len(all_servers)} servers via regular cache"
                                )
                            self.logger.debug(
                                f"Updated cache with {len(all_servers)} servers."
                            )
                    yield page
            except (
                AttributeError,
                RuntimeError,
                OSError,
                ValueError,
                TypeError,
                RequestError,
                ServerFetchError,
            ) as e:
                error_encountered = e
                self.logger.error(f"Error during API fetch: {e}")

            if not fetch_successful and error_encountered:
                if use_cache:
                    # Use ServersCacheService if available for better performance
                    if self.servers_cache:
                        try:
                            raw_servers = self.servers_cache.get_servers(
                                self.cache_key, include_expired=True
                            )
                            if raw_servers:
                                self.logger.info(
                                    f"ServersCache fallback: {len(raw_servers)} servers"
                                )
                                cached_servers = [
                                    Server.from_dict(sv) for sv in raw_servers
                                ]
                                self._rebuild_indexes(cached_servers)
                                yield cached_servers
                                return
                        except (OSError, RuntimeError, ValueError) as e:
                            self.logger.error(f"ServersCache fallback error: {e}")
                            # Fallback to regular cache service

                    # Fallback to regular cache service
                    raw_servers = self.cache_service.get_domain(
                        self.cache_domain, self.cache_key, include_expired=True
                    )
                    if raw_servers:
                        self.logger.warning("API fetch failed, returning stale cache.")
                        cached_servers = [Server.from_dict(sv) for sv in raw_servers]
                        self._rebuild_indexes(cached_servers)
                        yield cached_servers
                        return
                raise ServerFetchError(f"Failed to fetch servers: {error_encountered}")

            if use_cache and not has_filters and all_servers:
                self._rebuild_indexes(all_servers)
                self.logger.info(
                    f"Final cache update: {len(all_servers)} servers with TTL {cache_ttl}s."
                )

    def _fetch_from_api(
        self,
        filters: dict[str, Any] | None,
        progress_callback: Callable[[int], None] | None = None,
    ) -> Iterator[list[Server]]:
        """Fetch server pages from the BattleMetrics API."""
        filters = filters or {}

        # If specific filters are provided (like search), use sequential fetch
        if filters:
            # For async sequential fetch, we need to run it in AsyncRuntime
            if self._async_runtime.is_running():
                future = self._async_runtime.submit_coroutine(
                    self._fetch_sequential_async_wrapper(
                        filters, self.max_servers_to_fetch, progress_callback
                    )
                )
                try:
                    all_pages = future.result(
                        timeout=self._fetch_wait_timeout(self.max_servers_to_fetch)
                    )
                except TimeoutError as e:
                    future.cancel()
                    raise ServerFetchError(
                        "Timed out fetching servers from BattleMetrics"
                    ) from e
                yield from all_pages
            else:
                raise ServerFetchError(
                    "AsyncRuntime not available for sequential fetch"
                )
            return

        # Parallel fetch by region - use configured region filter
        configured_region = self.preferences_controller.get(
            "battlemetrics_region", DefaultConfig.BATTLEMETRICS_REGION
        )

        if configured_region:
            # Use specific region based on user selection
            if configured_region == "EU":
                regions = [
                    "EU_DE",
                    "EU_FR",
                    "EU_GB",
                    "EU_NL_BE",
                    "EU_AT_CH",
                    "EU_PL_CZ",
                    "EU_NORDIC",
                    "EU_EAST",
                    "EU_SOUTH",
                ]
            elif configured_region == "NA":
                regions = ["NA_US", "NA_CA", "NA_MX"]
            elif configured_region == "SA":
                regions = ["SA"]
            elif configured_region == "AS":
                regions = ["AS_CN", "AS_JP_KR", "AS_HK_TW", "AS_SEA"]
            elif configured_region == "OC":
                regions = ["OC"]
            else:
                # Fallback to all regions if unknown
                regions = [
                    "EU_DE",
                    "EU_FR",
                    "EU_GB",
                    "EU_NL_BE",
                    "EU_AT_CH",
                    "EU_PL_CZ",
                    "EU_NORDIC",
                    "EU_EAST",
                    "EU_SOUTH",
                    "NA_US",
                    "NA_CA",
                    "NA_MX",
                    "AS_CN",
                    "AS_JP_KR",
                    "AS_HK_TW",
                    "AS_SEA",
                    "OC",
                    "SA",
                ]
        else:
            # No region filter - fetch all regions
            regions = [
                "EU_DE",
                "EU_FR",
                "EU_GB",
                "EU_NL_BE",
                "EU_AT_CH",
                "EU_PL_CZ",
                "EU_NORDIC",
                "EU_EAST",
                "EU_SOUTH",
                "NA_US",
                "NA_CA",
                "NA_MX",
                "AS_CN",
                "AS_JP_KR",
                "AS_HK_TW",
                "AS_SEA",
                "OC",
                "SA",
            ]
        # Calculate servers per region respecting global limit
        base_per_region = self.max_servers_to_fetch // len(regions)
        servers_per_region = max(50, base_per_region)
        # Ensure we don't exceed global limit
        if servers_per_region * len(regions) > self.max_servers_to_fetch:
            servers_per_region = self.max_servers_to_fetch // len(regions)

        self.logger.info(
            f"Starting parallel fetch for {len(regions)} regions, target ~{servers_per_region} servers each."
        )

        all_region_servers: list[Server] = []

        # Create parallel progress tracker for regions
        region_completed = create_parallel_progress(
            progress_callback, len(regions), final_progress=95, logger=self.logger
        )

        # Use AsyncRuntime for parallel fetching - this is now the only mode
        if not self._async_runtime.is_running():
            raise ServerFetchError("AsyncRuntime not available - cannot fetch servers")

        try:
            # Create async tasks for each region
            region_tasks = []
            for region in regions:
                task = self._async_runtime.submit_coroutine(
                    self._fetch_region_servers_async(
                        region,
                        servers_per_region,
                        None,  # No page-level progress for parallel fetch
                    )
                )
                region_tasks.append((task, region))

            # Wait for all regions to complete with cancellation on error
            all_region_servers = []
            region_timeout = self._fetch_wait_timeout(servers_per_region)
            for task, region in region_tasks:
                try:
                    region_servers = task.result(timeout=region_timeout)
                    if region_servers:
                        self.logger.info(
                            f"Region {region} finished with {len(region_servers)} servers."
                        )
                        all_region_servers.extend(region_servers)

                        # Update progress when a region completes
                        region_completed()

                except (
                    AttributeError,
                    RuntimeError,
                    OSError,
                    ValueError,
                    TypeError,
                    TimeoutError,
                ) as e:
                    self.logger.error(f"Error fetching region {region}: {e}")
                    # Cancel all remaining pending tasks
                    for pending_task, pending_region in region_tasks:
                        if not pending_task.done():
                            self.logger.info(
                                f"Cancelling task for region {pending_region}"
                            )
                            pending_task.cancel()
                    # Wait briefly for cancellations to avoid ResourceWarning
                    for pending_task, _ in region_tasks:
                        if not pending_task.done():
                            with contextlib.suppress(Exception):
                                pending_task.result(timeout=0.5)
                    # Still count as completed for progress if callback exists
                    if progress_callback:
                        region_completed()
                    # Re-raise the exception to ensure proper error handling
                    raise

        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
            TimeoutError,
        ) as e:
            self.logger.error(f"Async parallel fetch failed: {e}")
            raise ServerFetchError(f"Failed to fetch servers: {e}") from e

        if not all_region_servers:
            raise ServerFetchError("Failed to fetch servers from any region.")

        # Enforce global server limit
        if len(all_region_servers) > self.max_servers_to_fetch:
            self.logger.warning(
                f"Fetched {len(all_region_servers)} servers, truncating to limit {self.max_servers_to_fetch}"
            )
            all_region_servers = all_region_servers[: self.max_servers_to_fetch]

        # Yield all servers as a single page
        yield all_region_servers

    def _fetch_wait_timeout(self, max_servers: int) -> float:
        """Upper-bound wait for a fetch future, in seconds.

        Scales with the number of API pages the fetch may request so that a
        hung coroutine cannot block the calling worker thread forever, while
        legitimate multi-page fetches (with client retries) still fit.

        Args:
            max_servers: Maximum number of servers the fetch targets.

        Returns:
            Timeout in seconds for ``Future.result()``.

        """
        page_size = (
            int(
                self.preferences_controller.get(
                    "server_page_size", DefaultConfig.SERVER_PAGE_SIZE
                )
            )
            or DefaultConfig.SERVER_PAGE_SIZE
        )
        max_pages = max(1, (max_servers + page_size - 1) // page_size)
        # Per page: API timeout plus headroom for client retries and parsing.
        per_page_budget = DefaultConfig.BATTLEMETRICS_API_TIMEOUT * 2 + 60
        return float(max(300, max_pages * per_page_budget))

    async def _fetch_region_servers_async(
        self,
        region_code: str,
        max_servers: int,
        progress_callback: Callable[[int], None] | None,
    ) -> list[Server]:
        """Async helper to fetch all pages for a specific region."""
        filters = {}
        if region_code in self.REGION_MAPPING:
            countries = self.REGION_MAPPING[region_code]
            filters["countries"] = ",".join(countries)

        all_servers = []
        async for page in self._fetch_sequential_async(
            filters, max_servers, progress_callback
        ):
            all_servers.extend(page)
        return all_servers

    async def _fetch_sequential_async_wrapper(
        self,
        filters: dict[str, Any],
        max_servers: int,
        progress_callback: Callable[[int], None] | None = None,
    ) -> list[list[Server]]:
        """Fetch all pages sequentially and return them as a list."""
        all_pages = []
        async for page in self._fetch_sequential_async(
            filters, max_servers, progress_callback
        ):
            all_pages.append(page)
        return all_pages

    @staticmethod
    def _is_battlemetrics_url(url: str) -> bool:
        """Return True when ``url`` stays on the BattleMetrics API origin."""
        from urllib.parse import urlparse

        parsed = urlparse(url)
        base = urlparse(BattleMetricsServerSource.base_url)
        return (
            parsed.scheme == base.scheme
            and parsed.netloc == base.netloc
            and parsed.path.startswith(base.path)
        )

    async def _fetch_sequential_async(
        self,
        filters: dict[str, Any],
        max_servers: int,
        progress_callback: Callable[[int], None] | None = None,
    ) -> AsyncIterator[list[Server]]:
        """Async sequential fetching logic using the async API client."""
        page_size_int = int(
            self.preferences_controller.get(
                "server_page_size", DefaultConfig.SERVER_PAGE_SIZE
            )
            or DefaultConfig.SERVER_PAGE_SIZE
        )
        page_size_int = max(1, page_size_int)
        page_size = str(min(page_size_int, 100))

        # Ensure we don't fetch more pages than needed for max_servers
        max_pages = (
            (max_servers + page_size_int - 1) // page_size_int
            if page_size_int > 0
            else 10
        )

        # BattleMetrics API now requires a single status value (online or offline)
        # Using "online" by default since offline servers are less useful for users
        exclude_offline = self.preferences_controller.get(
            "battlemetrics_exclude_offline",
            True,  # Default to True for better UX
        )
        status_filter = "online" if exclude_offline else "offline"
        sort_by = self.preferences_controller.get("battlemetrics_sort_by", "rank")

        next_url: str | None = self.base_url
        params: dict[str, Any] = {
            "filter[game]": self.game_filter,
            "filter[status]": status_filter,
            "sort": sort_by,
            "page[size]": page_size,
        }

        # Apply additional filters
        # IMPORTANT: Filter out local-only filters that are not valid BattleMetrics API parameters
        api_filters = {
            k: v
            for k, v in filters.items()
            if k
            not in (
                "favorites_only",
                "favorite_ids",
                "favorite_servers",
                "map_filter_service",
                "mod_filter_service",
            )
        }
        params.update({f"filter[{k}]": v for k, v in api_filters.items()})

        page_count = 0
        while next_url:
            if page_count >= max_pages:
                break

            page_count += 1
            if progress_callback:
                # Simple progress tick
                progress_callback(0)

            current_params = params if page_count == 1 else None
            try:
                data = await self.api_client.make_request_async(
                    next_url, current_params
                )
                included_data = data.get("included", [])
                page_servers = [
                    p
                    for s in data.get("data", [])
                    if (p := self.response_parser.parse_server_data(s, included_data))
                ]
                yield page_servers
                next_url = data.get("links", {}).get("next")
                # ``links.next`` is server-controlled: only follow it while it
                # stays on the BattleMetrics API origin, otherwise the Bearer
                # API key header would be sent to an arbitrary host. Compare
                # scheme and netloc — a plain prefix check would also accept
                # lookalike hosts such as api.battlemetrics.com.evil.tld.
                if next_url and not self._is_battlemetrics_url(str(next_url)):
                    self.logger.warning(
                        "Ignoring pagination link outside the BattleMetrics "
                        "API origin."
                    )
                    next_url = None
            except RequestError as e:
                self.logger.error(f"Failed to fetch page: {e}")
                raise ServerFetchError(f"Failed to fetch servers: {e}") from e
            except (aiohttp.ClientError, KeyError) as e:
                self.logger.error(f"Failed to parse page: {e}")
                raise ServerFetchError(f"Failed to fetch servers: {e}") from e

    def get_server_by_ip_port(self, ip: str, port: int) -> Server | None:
        """Return a cached server matching the IP and port, if known."""
        if not self.api_client.api_key:
            self.logger.warning("No API key configured.")
            return None

        key = f"{ip}:{port}"
        if key in self._ip_port_index:
            self.logger.info(f"Found server {key} in fast index.")
            return self._ip_port_index[key]

        if (
            self.preferences_controller.get(
                "server_cache_enabled", DefaultConfig.SERVER_CACHE_ENABLED
            )
            and not self._ip_port_index
        ):
            try:
                next(self.get_servers_paginated(force_refresh=False), [])
                if key in self._ip_port_index:
                    return self._ip_port_index[key]
            except (StopIteration, ConnectionError, ValueError):
                pass

        self.logger.info(
            f"Server {ip}:{port} not in cache. Making a targeted API search."
        )
        try:
            for page in self.get_servers_paginated(
                filters={"search": f"{ip}:{port}"}, force_refresh=True
            ):
                for server in page:
                    if str(server.get("ip", "")).strip() == ip and (
                        str(server.get("port", "")).strip() == str(port)
                        or str(server.get("query_port", "")).strip() == str(port)
                    ):
                        if self.preferences_controller.get(
                            "server_cache_enabled", True
                        ):
                            self.logger.info(f"Adding server {ip}:{port} to cache.")
                            typed = Server.from_dict(server)
                            if server_id := typed.get("id"):
                                self._server_index[str(server_id)] = typed
                            self._ip_port_index[key] = typed
                        return server
        except (OSError, RuntimeError, ConnectionError, RequestError) as e:
            self.logger.error(f"Error during targeted API lookup: {e}")
        return None

    def get_server_by_id(self, server_id: str) -> Server | None:
        """Return a cached server matching the BattleMetrics ID, if known."""
        if not self.api_client.api_key:
            self.logger.warning("No API key configured.")
            return None

        server_id_str = str(server_id)
        if ":" in server_id_str and not server_id_str.startswith("http"):
            try:
                ip, port = server_id_str.rsplit(":", 1)
                return self.get_server_by_ip_port(ip, int(port))
            except ValueError:
                pass

        if server_id_str.startswith(("steam_", "dzsa_")):
            self.logger.info(
                f"Legacy ID format detected: {server_id}. Fallback to IP/Port search."
            )
            try:
                prefix = "steam_" if server_id.startswith("steam_") else "dzsa_"
                parts = server_id_str[len(prefix) :].split("_")
                if len(parts) >= 2:
                    return self.get_server_by_ip_port(parts[0], int(parts[1]))
            except (ValueError, IndexError) as e:
                self.logger.error(f"Failed to parse legacy ID {server_id}: {e}")
                return None

        if server_id_str in self._server_index:
            self.logger.debug(f"Found server {server_id} in fast index.")
            return self._server_index[server_id_str]

        self.logger.info(f"Fetching server details for ID: {server_id}")
        from urllib.parse import quote

        url = f"{self.base_url}/{quote(server_id_str, safe='')}"
        params = {"include": "serverGroup"}
        try:
            # Use AsyncRuntime to make async request from sync context
            if self._async_runtime.is_running():
                future = self._async_runtime.submit_coroutine(
                    self.api_client.make_request_async(url, params)
                )
                data = future.result(timeout=10.0)
            else:
                raise ServerFetchError(
                    "AsyncRuntime not available for server details fetch"
                )

            included_data = data.get("included", [])
            server = self.response_parser.parse_server_data(
                data.get("data", {}), included_data
            )
            if server:
                self._server_index[server_id_str] = server
                return server
            return None
        except (RequestError, KeyError, json.JSONDecodeError, TimeoutError) as e:
            self.logger.error(f"Failed to fetch/parse details for {server_id}: {e}")
            return None

    def update_servers_with_geolocation(
        self, enriched_servers: Sequence[dict[str, Any]]
    ) -> None:
        """Update the cache with server data enriched with geolocation information.

        This method is optional and might not be implemented by all sources.

        Args:
            enriched_servers: List of server data enriched with geolocation.

        """
        # Update server index with geolocated data
        for server in enriched_servers:
            typed = Server.from_dict(server)
            server_id = typed.get("id")
            if server_id:
                self._server_index[str(server_id)] = typed

        self.logger.debug(
            f"Updated {len(enriched_servers)} servers with geolocation data"
        )
