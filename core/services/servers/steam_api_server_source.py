"""Steam API Server Source Module.

This module provides an implementation of IServerSource for fetching
DayZ server data from Steam's master server API. It includes resilience
with circuit breaker pattern, parallel fetching with multiple filters,
and basic validation of parsed server data.

Classes:
    SteamAPIServerSource: Steam API implementation for DayZ server listing.

Note:
    The service uses multiple parallel requests with different filters
    to cover all server types and includes retry logic for API resilience.

"""

import concurrent.futures
import json
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from typing import Any, cast

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from core.config.default_config import DefaultConfig
from core.interfaces.infrastructure_interfaces import (
    ICacheService,
    IPreferencesController,
)
from core.interfaces.server_interfaces import IFavoritesStore, IServerSource
from core.services.cache.servers_cache_service import ServersCacheService
from core.services.servers.base_server_source import BaseServerSource
from core.services.servers.circuit_breaker import CircuitBreaker
from core.services.steam.steam_rate_limit_service import SteamRateLimitService
from core.types.server import Server
from core.utils.exceptions import EXPECTED_ERRORS, ServerFetchError
from core.utils.network_errors import is_dns_error as _is_dns_error
from core.utils.preference_values import pref_int
from core.utils.progress_tracker import create_stepped_progress
from core.utils.safe_logging import get_safe_logger
from core.utils.server_perspective import resolve_perspective

# ---- Defensive validation helpers (network input is untrusted) --------------

_SERVER_NAME_MAX_LEN = 200
_MAP_MAX_LEN = 100
_VERSION_MAX_LEN = 50
_COUNTRY_MAX_LEN = 10
_GAMETYPE_MAX_LEN = 500
_PLAYERS_MAX = 10_000


def _safe_str(value: Any, max_len: int) -> str:
    """Return ``value`` as a string trimmed to ``max_len`` (empty if not str)."""
    if not isinstance(value, str):
        return ""
    return value[:max_len]


def _safe_int(value: Any, low: int, high: int, default: int) -> int:
    """Return ``value`` as an int within ``[low, high]``, else ``default``."""
    try:
        ivalue = int(value)
    except (TypeError, ValueError):
        return default
    return ivalue if low <= ivalue <= high else default


_DNS_FAILURE_COOLDOWN_SECONDS = 60.0


class SteamAPIServerSource(BaseServerSource, IServerSource):
    """Steam API implementation for DayZ server listing.

    Fetches server data from Steam's master server API using multiple
    parallel requests with different filters to cover all server types.
    Includes circuit breaker for API resilience, caching, and server indexing.

    Attributes:
        cache_service: Cache service for server data.
        preferences_controller: Preferences controller for configuration.
        favorites_store: Optional favorites store for server sources.
        _timeout: Request timeout in seconds.
        _fetch_lock: Thread lock for fetch operations.
        _id_lookup_warning_logged: Flag to prevent repeated warnings.
        _session: requests Session with retry strategy.
        _circuit_breaker: Circuit breaker for API resilience.
        _network_down_until: Monotonic deadline of the DNS-failure cooldown.

    """

    base_url = "https://api.steampowered.com/IGameServersService/GetServerList/v1/"
    game_app_id = "221100"
    cache_key = "steam_api_servers"
    cache_domain = "steam_servers"

    def __init__(
        self,
        cache_service: ICacheService,
        preferences_controller: IPreferencesController,
        favorites_store: IFavoritesStore | None = None,
        timeout: int | None = None,
    ) -> None:
        """Initialize the SteamAPIServerSource."""
        servers_cache = (
            cache_service if isinstance(cache_service, ServersCacheService) else None
        )
        super().__init__(
            servers_cache=servers_cache,
            cache_service=cache_service,
            cache_domain=self.cache_domain,
            cache_key=self.cache_key,
        )

        self.cache_service = cache_service
        self.preferences_controller = preferences_controller
        self.favorites_store = favorites_store
        self._timeout = timeout or DefaultConfig.STEAM_API_TIMEOUT
        self.logger = get_safe_logger(__name__)
        self._id_lookup_warning_logged = False
        self._session = self._create_session()

        # Circuit breaker for API resilience
        self._circuit_breaker = CircuitBreaker(failure_threshold=5, reset_timeout=60)
        self._network_down_until: float = 0.0
        self._network_down_lock = threading.Lock()

        self.server_filters: list[str] = []
        self._build_filters()

        # Rebuild the query filters when preferences are saved so the
        # exclude-empty / secure-only options apply without a restart.
        config_saved = getattr(self.preferences_controller, "config_saved", None)
        if config_saved is not None:
            config_saved.connect(self._build_filters)

        self.logger.info("Initialized")

    def _build_filters(self) -> None:
        """Build optimized server filters with fallback for low-result filters."""
        exclude_empty = self.preferences_controller.get(
            "steam_exclude_empty", DefaultConfig.STEAM_EXCLUDE_EMPTY
        )
        secure_only = self.preferences_controller.get(
            "steam_secure_only", DefaultConfig.STEAM_SECURE_ONLY
        )

        empty_filter = r"\empty\1" if exclude_empty else ""
        secure_filter = r"\secure\1" if secure_only else ""

        # Optimized filters with fallback logic.
        # NOTE: \map\livonia is intentionally omitted — Livonia and Enoch are
        # the same map and Steam servers report it as \map\enoch (measured:
        # the \map\livonia query always returns 0 servers).
        # High-traffic maps (always include)
        # NOTE: the Badlands DLC reports its map as \map\nasdara on Steam
        # (server names say "Badlands" but the map tag is nasdara).
        high_traffic_maps = [
            r"\map\chernarusplus",
            r"\map\namalsk",
            r"\map\sakhal",
            r"\map\enoch",
            r"\map\deerisle",
            r"\map\nasdara",
        ]

        # Low-traffic maps (use broader filters)
        low_traffic_maps = [
            r"\map\esseker",  # Often < 50 servers
            r"\map\takistanplus",  # Often < 100 servers
            r"\map\pripyat",  # Often < 200 servers
        ]

        self.server_filters = []

        # Bare (map-only) fallbacks are only safe when secure_only is off:
        # the API returns no per-server VAC flag, so non-secure servers
        # pulled by a bare query cannot be filtered client-side. Empty
        # servers are always filtered client-side when exclude_empty is on.
        allow_bare = bool(exclude_empty) and not bool(secure_only)

        # Add high-traffic maps with specific filters
        for map_filter in high_traffic_maps:
            self.server_filters.append(f"{map_filter}{empty_filter}{secure_filter}")

        # Add low-traffic maps with broader fallback filters
        for map_filter in low_traffic_maps:
            # Try specific filter first
            self.server_filters.append(f"{map_filter}{empty_filter}{secure_filter}")
            # Add broader fallback filter (map-only, no empty/secure restrictions)
            if allow_bare:
                self.server_filters.append(map_filter)

        # No catch-all fallback filter: it would add one full API request
        # per refresh without returning useful results.

        # Add ultra-broad fallback for edge cases
        if allow_bare:
            self.server_filters.append(r"\map\chernarusplus")  # Most popular map only

        self.logger.info(
            f"Built {len(self.server_filters)} optimized filters (Exclude Empty: {exclude_empty}, Secure Only: {secure_only})"
        )
        self.logger.debug(f"Filter list: {self.server_filters}")

    @staticmethod
    def _create_session() -> requests.Session:
        """Create an HTTP session with retry strategy for Steam API calls."""
        session = requests.Session()
        retry_strategy = Retry(
            total=3,
            connect=0,
            read=2,
            status=3,
            backoff_factor=0.5,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET"],
        )
        adapter = HTTPAdapter(
            max_retries=retry_strategy, pool_connections=20, pool_maxsize=20
        )
        session.mount("https://", adapter)
        return session

    def _get_cache_ttl(self) -> int:
        """Return the configured server cache TTL in seconds."""
        return pref_int(
            self.preferences_controller,
            "server_cache_ttl",
            DefaultConfig.SERVER_CACHE_TTL,
        )

    def _get_steam_api_key(self) -> str | None:
        """Return the configured Steam API key, if any."""
        return cast(str | None, self.preferences_controller.get("steam_api_key"))

    def _try_cache_hit(self) -> list[Server] | None:
        """Check cache for previously stored servers.

        Tries ServersCacheService first, falling back to the regular
        cache service. On a hit, rebuilds search indexes and returns
        the cached servers so the caller can yield them.

        Returns:
            Cached server list if found, ``None`` otherwise.

        """
        if self.servers_cache:
            try:
                cached_servers = self.servers_cache.get_servers(self.cache_key)
                if cached_servers:
                    self.logger.info(f"ServersCache hit: {len(cached_servers)} servers")
                    typed = [Server.from_dict(s) for s in cached_servers]
                    self._rebuild_indexes(typed)
                    return typed
            except (OSError, RuntimeError, ValueError) as e:
                self.logger.error(f"ServersCache read error: {e}")

        cached_servers = self.cache_service.get_domain(
            self.cache_domain, self.cache_key
        )
        if cached_servers:
            self.logger.info(
                f"Cache hit for '{self.cache_key}'. "
                f"Yielding {len(cached_servers)} servers."
            )
            typed = [Server.from_dict(s) for s in cached_servers]
            self._rebuild_indexes(typed)
            return typed

        return None

    def _rebuild_indexes(self, servers: Sequence[dict[str, Any]]) -> None:
        """Rebuild the ID and IP/port lookup indexes from a server list.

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
                if port := typed.get("port"):
                    ip_port_index[f"{ip}:{port}"] = typed
                if (query_port := typed.get("portQuery")) and query_port != port:
                    ip_port_index[f"{ip}:{query_port}"] = typed
        self._server_index = server_index
        self._ip_port_index = ip_port_index

    def get_servers_paginated(
        self,
        filters: dict[str, Any] | None = None,
        force_refresh: bool = False,
        progress_callback: Callable[[int], None] | None = None,
    ) -> Iterator[list[Server]]:
        """Yield pages of Steam API servers, using cache when possible."""
        # Filters are built in __init__; rebuilding on every call would log
        # redundantly and waste cycles on every pagination request.
        if not self.server_filters:
            self._build_filters()

        use_cache = self.preferences_controller.get(
            "server_cache_enabled", DefaultConfig.SERVER_CACHE_ENABLED
        )
        self.logger.info(f"Server cache is {'ENABLED' if use_cache else 'DISABLED'}.")

        # Fast path: check cache outside the lock for cache hits
        if not force_refresh and use_cache:
            cached = self._try_cache_hit()
            if cached is not None:
                yield cached
                return

        if not self._get_steam_api_key():
            self.logger.warning("No Steam API key configured. Cannot fetch servers.")
            return

        with self._fetch_lock:
            # Double-checked locking: re-check cache inside the lock.
            # Another thread may have just populated the cache while we
            # were waiting to acquire the lock.
            if not force_refresh and use_cache:
                cached = self._try_cache_hit()
                if cached is not None:
                    yield cached
                    return

            self.logger.info(
                "Fetching servers from Steam API (force_refresh=%s).", force_refresh
            )

            all_servers: list[Server] = []
            fetch_successful = False
            try:
                for page in self._fetch_from_api(filters, progress_callback):
                    fetch_successful = True
                    all_servers.extend(page)
                    yield page
            except GeneratorExit:
                # Consumer closed the generator mid-drain (e.g. app shutdown
                # or dialog closed). Persist what was collected so the next
                # startup gets a partial but usable cache instead of a cold
                # start paying the full parallel-fetch cost again.
                if all_servers:
                    self.logger.info(
                        "Fetch interrupted after %d servers; caching partial results.",
                        len(all_servers),
                    )
                    self._store_results_in_cache(all_servers)
                raise
            except EXPECTED_ERRORS as e:
                self.logger.error(f"Error during Steam API fetch: {e}")

            if not fetch_successful and not all_servers:
                if use_cache:
                    # Use ServersCacheService if available for better performance
                    if self.servers_cache:
                        try:
                            cached_servers = self.servers_cache.get_servers(
                                self.cache_key, include_expired=True
                            )
                            if cached_servers:
                                self.logger.info(
                                    f"ServersCache fallback: {len(cached_servers)} servers"
                                )
                                typed = [Server.from_dict(s) for s in cached_servers]
                                self._rebuild_indexes(typed)
                                yield typed
                                return
                        except (OSError, RuntimeError, ValueError) as e:
                            self.logger.error(f"ServersCache fallback error: {e}")
                            # Fallback to regular cache service

                    # Fallback to regular cache service
                    cached_servers = self.cache_service.get_domain(
                        self.cache_domain, self.cache_key, include_expired=True
                    )
                    if cached_servers:
                        self.logger.warning("API fetch failed, returning stale cache.")
                        typed = [Server.from_dict(s) for s in cached_servers]
                        self._rebuild_indexes(typed)
                        yield typed
                        return
                raise ServerFetchError("Failed to fetch servers from Steam API.")

            if use_cache:
                self._store_results_in_cache(all_servers)

    def _store_results_in_cache(self, servers: Sequence[dict[str, Any]]) -> None:
        """Deduplicate, persist servers to the cache service and rebuild indexes."""
        cache_ttl = self._get_cache_ttl()
        unique_servers = list({s["id"]: s for s in servers}.values())

        # Use ServersCacheService if available for better performance
        if self.servers_cache:
            try:
                self.servers_cache.set_servers(self.cache_key, unique_servers)
                self.logger.info(
                    f"Cached {len(unique_servers)} servers via ServersCache"
                )
            except (OSError, RuntimeError, ValueError) as e:
                self.logger.error(f"ServersCache write error: {e}")
                # Fallback to regular cache service
                self.cache_service.set_domain(
                    self.cache_domain, self.cache_key, unique_servers, cache_ttl
                )
                self.logger.info(
                    f"Cached {len(unique_servers)} servers via regular cache"
                )
        else:
            # Fallback to regular cache service
            self.cache_service.set_domain(
                self.cache_domain, self.cache_key, unique_servers, cache_ttl
            )
            self.logger.info(f"Cached {len(unique_servers)} servers via regular cache")

        self._rebuild_indexes(unique_servers)
        self.logger.info(
            f"Cached {len(unique_servers)} unique servers with TTL {cache_ttl}s."
        )

    def _fetch_from_api(
        self,
        filters: dict[str, Any] | None,
        progress_callback: Callable[[int], None] | None = None,
    ) -> Iterator[list[Server]]:
        """Yield server pages by querying Steam API filters in parallel."""
        steam_api_key = self._get_steam_api_key()
        if not steam_api_key:
            return

        secure_only = bool(
            self.preferences_controller.get(
                "steam_secure_only", DefaultConfig.STEAM_SECURE_ONLY
            )
        )

        def fetch_filter(filter_param: str) -> list[Server]:
            try:
                servers = self._fetch_servers_with_filter(filter_param, steam_api_key)
                if not servers:
                    relaxed_filter = self._relaxed_map_filter(filter_param, secure_only)
                    # Skip the retry when the relaxed variant is already
                    # scheduled as its own parallel query (low-traffic maps).
                    if (
                        relaxed_filter is not None
                        and relaxed_filter not in self.server_filters
                    ):
                        self.logger.info(
                            "Query for %s returned no servers; "
                            "retrying with relaxed map filter %s",
                            filter_param,
                            relaxed_filter,
                        )
                        servers = self._fetch_servers_with_filter(
                            relaxed_filter, steam_api_key
                        )
                return servers
            except EXPECTED_ERRORS as exc:
                self.logger.error(f"Filter '{filter_param}' failed: {exc}")
                return []

        total_filters = len(self.server_filters)

        with concurrent.futures.ThreadPoolExecutor(
            max_workers=len(self.server_filters)
        ) as executor:
            future_to_filter = {
                executor.submit(fetch_filter, f): f for f in self.server_filters
            }
            self.logger.info(f"Started {len(self.server_filters)} parallel queries.")

            # Create stepped progress tracker for filters
            filter_completed = create_stepped_progress(
                progress_callback, total_filters, final_progress=100, logger=self.logger
            )

            for future in concurrent.futures.as_completed(future_to_filter):
                filter_str = future_to_filter[future]

                try:
                    servers = future.result()
                    if servers:
                        self.logger.debug(
                            f"Query for {filter_str} found {len(servers)} servers."
                        )
                        yield servers
                    else:
                        self.logger.warning(
                            f"Query for {filter_str} returned no servers."
                        )
                except EXPECTED_ERRORS as e:
                    self.logger.error(f"Exception in query for {filter_str}: {e}")
                finally:
                    # Update progress when filter completes (success or error)
                    filter_completed()

    @staticmethod
    def _relaxed_map_filter(filter_param: str, secure_only: bool) -> str | None:
        r"""Return the most-relaxed variant of a restricted map filter.

        ``\empty\1`` is always dropped: empty servers are filtered
        client-side when the exclude-empty option is on. ``\secure\1``
        is only dropped when ``secure_only`` is off — the API exposes no
        per-server VAC flag, so non-secure results cannot be filtered
        client-side. Returns None when nothing can be relaxed.
        """
        if "\\map\\" not in filter_param:
            return None
        relaxed = filter_param.replace("\\empty\\1", "")
        if not secure_only:
            relaxed = relaxed.replace("\\secure\\1", "")
        if relaxed == filter_param or "\\map\\" not in relaxed:
            return None
        return relaxed

    def _is_network_down(self) -> bool:
        """Return True while the DNS-failure cooldown is active."""
        with self._network_down_lock:
            if time.monotonic() < self._network_down_until:
                return True
            self._network_down_until = 0.0
            return False

    def _mark_network_down(self) -> None:
        """Refresh the DNS-failure cooldown from now; log only on transition."""
        now = time.monotonic()
        with self._network_down_lock:
            should_log = self._network_down_until <= now
            self._network_down_until = now + _DNS_FAILURE_COOLDOWN_SECONDS
        if should_log:
            self.logger.warning(
                "Network unavailable (DNS resolution failed); "
                "skipping remaining API queries"
            )

    def _fetch_servers_with_filter(self, filter_str: str, api_key: str) -> list[Server]:
        """Fetch and parse the server list for a single Steam filter."""
        if self._is_network_down():
            return []
        SteamRateLimitService.acquire_sync("server_source", filter_str)

        if not self._circuit_breaker.can_execute():
            self.logger.warning(
                "Circuit breaker is OPEN - API requests are temporarily blocked. "
                "Using cache if available."
            )
            return []

        params = {
            "filter": f"\\appid\\{self.game_app_id}{filter_str}",
            "limit": "10000",
            "key": api_key,
        }
        try:
            start_time = time.time()
            response = self._session.get(
                self.base_url, params=params, timeout=self._timeout
            )
            response.raise_for_status()
            data = response.json()
            servers_data = data.get("response", {}).get("servers", [])

            elapsed = time.time() - start_time
            self.logger.info(
                f"Steam API request completed in {elapsed:.2f}s (filter: {filter_str})"
            )

            # Record success for circuit breaker
            self._circuit_breaker.record_success()

            return [
                p
                for s in servers_data
                if (p := self._parse_steam_server_data(s)) is not None
            ]
        except requests.exceptions.RequestException as e:
            # Record failure for circuit breaker
            self._circuit_breaker.record_failure()
            if _is_dns_error(e):
                self._mark_network_down()
                return []
            # Mask API key in error message for security
            error_msg = str(e)
            import re

            error_msg = re.sub(r"key=[A-Z0-9]+", "key=***", error_msg)
            self.logger.error(
                f"Failed to fetch with filter '{filter_str}': {error_msg}"
            )
            return []
        except json.JSONDecodeError as e:
            # Record failure for circuit breaker
            self._circuit_breaker.record_failure()
            self.logger.error(f"Failed to parse JSON: {e}")
            return []

    def _parse_steam_server_data(self, server_data: dict[str, Any]) -> Server | None:
        """Parse Steam server data with basic validation.

        Returns None if server data is invalid.
        """
        try:
            ip, raw_query_port = self._parse_server_address(server_data)

            # Validate IP address
            if not ip:
                return None

            # Validate and normalize game port
            game_port = server_data.get("gameport")
            try:
                game_port = int(game_port) if game_port else 0
            except (ValueError, TypeError):
                game_port = 0

            # Validate port range (1-65535)
            if game_port < 1 or game_port > 65535:
                return None

            # Validate query port
            query_port: int | None = (
                raw_query_port if 1 <= raw_query_port <= 65535 else None
            )

            # Validate and normalize server name
            name = _safe_str(server_data.get("name", ""), _SERVER_NAME_MAX_LEN)
            name = name.replace("\u0001", "").strip()
            if not name:
                name = "Unknown Server"

            # Validate and normalize player counts
            players = _safe_int(server_data.get("players", 0), 0, _PLAYERS_MAX, 0)
            max_players = _safe_int(
                server_data.get("max_players", 0), 0, _PLAYERS_MAX, 0
            )

            # Enforce the exclude-empty option client-side: bare fallback
            # queries return unfiltered servers, so the \empty\1 clause
            # alone cannot guarantee the preference on every path.
            if not players and self.preferences_controller.get(
                "steam_exclude_empty", DefaultConfig.STEAM_EXCLUDE_EMPTY
            ):
                return None

            # Validate and normalize status
            status = "online" if server_data.get("players") is not None else "offline"

            # Validate map name
            map_name = self._normalize_map_name(
                _safe_str(server_data.get("map", ""), _MAP_MAX_LEN)
            )

            # Validate version
            version = _safe_str(server_data.get("version", ""), _VERSION_MAX_LEN)

            # Validate country
            country = _safe_str(server_data.get("country", ""), _COUNTRY_MAX_LEN)

            # Validate gametype/keywords
            gametype = _safe_str(server_data.get("gametype", ""), _GAMETYPE_MAX_LEN)

            from core.types.a2s_data_classes import ModStatus

            is_modded = "mod" in gametype.split(",") if gametype else None
            if is_modded is True:
                mod_status = ModStatus.MODDED.name
            elif is_modded is False:
                mod_status = ModStatus.VANILLA.name
            else:
                mod_status = ModStatus.UNKNOWN.name

            server_info = {
                "id": f"steam_{ip}_{game_port}",
                "name": name,
                "ip": ip,
                "port": game_port,
                "portQuery": query_port,
                "players": players,
                "maxPlayers": max_players,
                "map": map_name,
                "version": version,
                "status": status,
                "country": country,
                "keywords": gametype,
                "is_modded": is_modded,
                "mod_status": mod_status,
            }
            server_info.update(self._parse_gametype_metadata(gametype, version))
            return Server(server_info)
        except (OSError, ValueError, TypeError) as e:
            self.logger.warning(f"Failed to parse server data: {e}")
            return None

    @staticmethod
    def _parse_server_address(server_data: dict[str, Any]) -> tuple[str | None, int]:
        """Extract the IP address and game port from raw server data."""
        addr = server_data.get("addr", "")
        if addr and ":" in addr:
            parts = addr.split(":")
            ip = parts[0]
            try:
                return ip, int(parts[1])
            except (ValueError, IndexError):
                return ip, int(server_data.get("gameport") or 0) + 1
        return None, int(server_data.get("gameport") or 0) + 1

    @staticmethod
    def _parse_gametype_metadata(gametype: str, version: str = "") -> dict[str, Any]:
        """Parse perspective, time, queue and type from a gametype string."""
        metadata: dict[str, Any] = {
            "perspective": resolve_perspective(gametype, version),
            "time": "XX:XX",
            "queue": 0,
            "type": "Official",
        }
        if not gametype:
            return metadata
        import re

        if time_match := re.search(r"([0-9]{2}:[0-9]{2})", gametype):
            metadata["time"] = time_match.group(1)
        if queue_match := re.search(r"lqs(\d+)", gametype):
            metadata["queue"] = int(queue_match.group(1))
        if "external" in gametype:
            metadata["type"] = "Community"
        return metadata

    @staticmethod
    def _normalize_map_name(map_name: str) -> str:
        """Normalize a raw Steam map name to a display name."""
        if not map_name:
            return "null"
        map_name = map_name.lower()
        map_mappings = {
            "chernarusplus": "Chernarus",
            "enoch": "Livonia",
            "sakhal": "Sakhal",
            "namalsk": "Namalsk",
            "esseker": "Esseker",
            "takistanplus": "Takistan",
            "pripyat": "Pripyat",
            "deerisle": "DeerIsle",
            "nasdara": "Badlands",
        }
        for steam_name, our_name in map_mappings.items():
            if steam_name in map_name:
                return our_name
        return map_name.capitalize()

    def get_server_by_ip_port(self, ip: str, port: int) -> Server | None:
        """Return a cached server matching the IP and port, if known."""
        steam_api_key = self._get_steam_api_key()
        if not steam_api_key:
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
                list(self.get_servers_paginated(force_refresh=False))
                if key in self._ip_port_index:
                    return self._ip_port_index[key]
            except (StopIteration, ConnectionError, ValueError):
                pass

        self.logger.info(
            f"Server {ip}:{port} not in cache. Performing targeted lookup."
        )
        try:
            filter_str = f"\\gameaddr\\{ip}"
            servers = self._fetch_servers_with_filter(filter_str, steam_api_key)
            for server in servers:
                if str(server.get("port")) == str(port):
                    self.logger.info(f"Found server {ip}:{port} via targeted lookup.")
                    return server
            # Not an error: the Steam master list does not index every DayZ
            # server by address, and the game port used here differs from the
            # A2S query port. The caller falls back to a direct A2S query.
            self.logger.info(
                f"Server {ip}:{port} not returned by the Steam API lookup; "
                "falling back to a direct A2S query."
            )
        except EXPECTED_ERRORS as e:
            self.logger.error(f"Error during targeted lookup for {ip}:{port}: {e}")
        return None

    def get_server_by_id(self, server_id: str) -> Server | None:
        """Return a cached server matching the Steam server ID, if known."""
        if ":" in server_id and not server_id.startswith("http"):
            try:
                ip, port_str = server_id.rsplit(":", 1)
                return self.get_server_by_ip_port(ip, int(port_str))
            except ValueError:
                pass

        if server_id.startswith(("steam_", "dzsa_")):
            try:
                prefix = "steam_" if server_id.startswith("steam_") else "dzsa_"
                parts = server_id[len(prefix) :].split("_")
                if len(parts) >= 2:
                    return self.get_server_by_ip_port(parts[0], int(parts[1]))
            except (ValueError, IndexError) as e:
                self.logger.warning(f"Failed to parse legacy ID {server_id}: {e}")
                return None

        if not self._id_lookup_warning_logged:
            self.logger.warning(
                "Steam API does not support direct lookup by numeric ID."
            )
            self._id_lookup_warning_logged = True
        return None
