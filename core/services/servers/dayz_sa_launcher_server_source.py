"""DayZSALauncher Server Source Module.

This module provides an implementation of IServerSource for fetching
DayZ server data from the dayzsalauncher.com API. It includes persistent
caching, circuit breaker pattern for API resilience, and server indexing.

This implementation uses async/await with aiohttp for non-blocking HTTP
requests, following the Clean Async architecture pattern. The public
interface remains synchronous (IServerSource) but internal operations
are executed asynchronously via AsyncRuntime to avoid blocking the UI.

Classes:
    DayZSALauncherServerSource: Server source for dayzsalauncher.com API.

Note:
    The API returns all servers in a single response. The service uses
    a circuit breaker to prevent repeated failures and includes retry logic.

"""

import contextlib
import json
import sqlite3
import time
from collections.abc import Callable, Iterator, Sequence
from typing import Any, cast

import aiohttp

from core.async_runtime import async_runtime
from core.config.app_config import AppConfig
from core.config.default_config import DefaultConfig
from core.interfaces.infrastructure_interfaces import (
    ICacheService,
    IPreferencesController,
)
from core.interfaces.server_interfaces import IServerSource
from core.services.cache.servers_cache_service import ServersCacheService
from core.services.servers.base_server_source import BaseServerSource
from core.services.servers.circuit_breaker import CircuitBreaker
from core.types.server import Server
from core.utils.async_helpers import close_aiohttp_session
from core.utils.exceptions import EXPECTED_ERRORS, ServerFetchError
from core.utils.preference_values import pref_int
from core.utils.safe_logging import get_safe_logger

# ``Future.result(timeout=...)`` raises ``TimeoutError``, which is not part of
# EXPECTED_ERRORS: without it the circuit breaker and cache fallback would be
# skipped on fetch timeouts.
FETCH_ERRORS: tuple[type[BaseException], ...] = (*EXPECTED_ERRORS, TimeoutError)


# ---- Defensive validation helpers (network input is untrusted) --------------

_SERVER_NAME_MAX_LEN = 200
_MAP_MAX_LEN = 100
_VERSION_MAX_LEN = 50
_COUNTRY_MAX_LEN = 10
_WORKSHOP_ID_MAX_LEN = 128
_MOD_NAME_MAX_LEN = 200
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


class DayZSALauncherServerSource(BaseServerSource, IServerSource):
    """Server source for dayzsalauncher.com API.

    Fetches server data from the dayzsalauncher.com API as used by the
    dayz-ctl reference tool. Includes persistent caching to prevent excessive
    API calls, circuit breaker for API resilience, and server indexing for
    fast lookups.

    Attributes:
        cache_service: Cache service for server data.
        preferences_controller: Preferences controller for configuration.
        _timeout: Request timeout in seconds.
        servers_cache: ServersCacheService for caching.
        _memory_cache: In-memory cache for server list.
        _circuit_breaker: Circuit breaker for API resilience.
        _async_runtime: AsyncRuntime for non-blocking HTTP requests.
        _session: aiohttp ClientSession with connection pooling.

    Class Attributes:
        API_URL: Base URL for dayzsalauncher.com API.
        USER_AGENT: User agent string for API requests.

    """

    API_URL = "https://dayzsalauncher.com/api/v1/launcher/servers/dayz"
    USER_AGENT = "DayZQt/1.0"

    def __init__(
        self,
        cache_service: ICacheService,
        preferences_controller: IPreferencesController,
        timeout: int | None = None,
    ) -> None:
        """Initialize the DayZSALauncherServerSource."""
        self.cache_service = cache_service
        self.preferences_controller = preferences_controller
        self._timeout = timeout or DefaultConfig.DAYZSALAUNCHER_API_TIMEOUT

        # Use ServersCacheService for caching
        # Check if cache_service has ServersCacheService attributes (duck typing)
        if hasattr(cache_service, "get_servers") and hasattr(
            cache_service, "set_servers"
        ):
            servers_cache = cast(ServersCacheService | None, cache_service)
        else:
            # For non-ServersCacheService, create our own ServersCacheService
            cache_dir = AppConfig.get_user_cache_dir()
            servers_cache = ServersCacheService(cache_dir)

        super().__init__(
            servers_cache=servers_cache,
            cache_service=cache_service,
            cache_domain="dayz_sa_servers",
            cache_key="dayz_sa_servers",
        )

        self.logger = get_safe_logger(__name__)
        self._memory_cache: list[Server] | None = None

        # Circuit breaker for API resilience (thread-safe for sync methods)
        self._circuit_breaker = CircuitBreaker(failure_threshold=5, reset_timeout=60)

        # Use the module-level async_runtime (patchable in tests)
        self._async_runtime = async_runtime
        self._session: aiohttp.ClientSession | None = None
        self._bound_loop: Any = None

    def _get_session(self) -> aiohttp.ClientSession:
        """Get or create aiohttp session with connection pooling."""
        current_loop = getattr(self._async_runtime, "_loop", None)
        bound_loop = getattr(self, "_bound_loop", None)
        loop_changed = bound_loop is not None and bound_loop is not current_loop

        if loop_changed and self._session is not None and not self._session.closed:
            self._async_runtime.submit_coroutine(close_aiohttp_session(self._session))
            self._session = None
            self._bound_loop = None

        if self._session is None or self._session.closed:
            connector = aiohttp.TCPConnector(
                limit=10,
                limit_per_host=5,
                keepalive_timeout=30,
                enable_cleanup_closed=True,
            )
            self._session = aiohttp.ClientSession(
                connector=connector,
                timeout=aiohttp.ClientTimeout(total=self._timeout),
                headers={"User-Agent": self.USER_AGENT},
            )
            self._bound_loop = current_loop
        assert self._session is not None
        return self._session

    async def _close_session(self) -> None:
        """Close the aiohttp session if open."""
        if self._session and not self._session.closed:
            await close_aiohttp_session(self._session)
            self._session = None

    async def shutdown(self) -> None:
        """Shutdown the server source and close resources."""
        await self._close_session()

    def _get_cache_ttl(self) -> int:
        """Get the server cache TTL from preferences."""
        return pref_int(
            self.preferences_controller,
            "server_cache_ttl",
            DefaultConfig.SERVER_CACHE_TTL,
        )

    def _rebuild_indexes(self, servers: Sequence[dict[str, Any]]) -> None:
        """Rebuilds the internal indexes for fast lookups.

        Builds fresh dicts and swaps them in atomically so concurrent
        readers never observe a half-cleared index.
        """
        server_index: dict[str, Server] = {}
        ip_port_index: dict[str, Server] = {}
        for server in servers:
            typed = Server.from_dict(server)
            if server_id := typed.get("id"):
                server_index[str(server_id)] = typed
            if (ip := typed.get("ip")) and (port := typed.get("port")):
                ip_port_index[f"{ip}:{port}"] = typed
        self._server_index = server_index
        self._ip_port_index = ip_port_index

    def _yield_typed_cached_servers(
        self, cached_servers: list[Any]
    ) -> Iterator[list[Server]]:
        """Convert cached server dicts, rebuild indexes, and yield them."""
        typed = [Server.from_dict(s) for s in cached_servers]
        self._rebuild_indexes(typed)
        yield typed

    def get_servers_paginated(
        self,
        filters: dict[str, Any] | None = None,
        force_refresh: bool = False,
        progress_callback: Callable[[int], None] | None = None,
    ) -> Iterator[list[Server]]:
        """Fetch all servers from the DayZSALauncher API.

        This API returns all servers in a single response, so this method
        will yield a single list containing all servers.

        Note: This method is synchronous for interface compatibility but
        executes the actual HTTP request asynchronously via AsyncRuntime
        to avoid blocking the UI thread.
        """
        use_cache = self.preferences_controller.get(
            "server_cache_enabled", DefaultConfig.SERVER_CACHE_ENABLED
        )

        cached_servers = self._cached_servers_early(
            force_refresh, use_cache, progress_callback
        )
        if cached_servers is not None:
            yield cached_servers
            return

        yield from self._fetch_servers_from_api(use_cache, progress_callback)

    def _cached_servers_early(
        self,
        force_refresh: bool,
        use_cache: bool,
        progress_callback: Callable[[int], None] | None = None,
    ) -> list[Server] | None:
        """Return a cached server list, or None to fetch from the API."""
        if not force_refresh:
            if self._memory_cache:
                self.logger.debug("Returning memory cached server list.")
                if progress_callback:
                    progress_callback(100)
                return self._memory_cache

            if use_cache:
                cached_servers, from_primary = self._read_preferences_cache_servers()
                if from_primary:
                    self.logger.info(f"ServersCache hit: {len(cached_servers)} servers")
                    return self._typed_servers_from_cached(cached_servers)
                if cached_servers:
                    self.logger.info(
                        f"Cache hit. Yielding {len(cached_servers)} servers from SQLite cache."
                    )
                    typed = [Server.from_dict(s) for s in cached_servers]
                    self._memory_cache = typed
                    self._rebuild_indexes(typed)
                    if progress_callback:
                        progress_callback(100)
                    return typed
        return None

    def _read_preferences_cache_servers(self) -> tuple[list[Any], bool]:
        """Read cached servers from the preferences cache.

        Returns the cached server dicts and whether they came from the
        primary cache key.
        """
        if not self.servers_cache:
            return [], False
        try:
            cached_servers = self.servers_cache.get_servers(self.cache_key)
        except (OSError, RuntimeError, ValueError) as e:
            self.logger.error(f"ServersCache read error: {e}")
            cached_servers = (
                self.servers_cache.get_servers("dayz_sa_servers_fallback") or []
            )
            return cached_servers, False
        if cached_servers:
            return cached_servers, True
        return [], False

    def _typed_servers_from_cached(self, cached_servers: list[Any]) -> list[Server]:
        """Convert cached server dicts and rebuild the server indexes."""
        typed = [Server.from_dict(s) for s in cached_servers]
        self._rebuild_indexes(typed)
        return typed

    def _fetch_servers_from_api(
        self,
        use_cache: bool,
        progress_callback: Callable[[int], None] | None = None,
    ) -> Iterator[list[Server]]:
        """Fetch servers from the DayZSALauncher API with cache fallbacks."""
        self.logger.info("Fetching server list from DayZSALauncher API...")

        # Check circuit breaker before making request
        if not self._circuit_breaker.can_execute():
            self.logger.warning(
                "Circuit breaker is OPEN - API requests are temporarily blocked. "
                "Using cache if available."
            )
            cached_servers = self._circuit_breaker_fallback_servers(use_cache)
            if cached_servers is not None:
                yield from self._yield_typed_cached_servers(cached_servers)
                return
            raise ServerFetchError(
                "API temporarily unavailable due to repeated failures. "
                "Try again in a minute or use a different server source."
            )

        # Simple progress tracking
        if progress_callback:
            progress_callback(0)  # Start progress

        try:
            # Use async_runtime for async execution
            # Pass a factory so the coroutine is created in the runtime loop,
            # avoiding 'loop is not the running loop' errors when called from
            # a Worker/QThreadPool thread with a different current loop.
            result = self._async_runtime.submit_coroutine(
                lambda: self._fetch_servers_async(use_cache, progress_callback)
            ).result(timeout=DefaultConfig.DIALOG_TASK_TIMEOUT)
            if result:
                yield result
            return

        except FETCH_ERRORS as e:
            # Record failure for circuit breaker
            self._circuit_breaker.record_failure()
            self.logger.error(f"Failed to fetch servers from DayZSALauncher: {e}")

            cached_servers = self._fetch_fallback_servers(use_cache)
            if cached_servers is not None:
                yield from self._yield_typed_cached_servers(cached_servers)
                return

            raise ServerFetchError(
                f"Failed to fetch servers: {e}. "
                f"Try using BattleMetrics or Steam API in Settings > Network."
            ) from e

    def _circuit_breaker_fallback_servers(self, use_cache: bool) -> list[Any] | None:
        """Return servers from the cache when the circuit breaker is open."""
        if not (use_cache and self.servers_cache):
            return None
        try:
            cached_servers = self.servers_cache.get_servers(
                self.cache_key, include_expired=True
            )
        except (OSError, RuntimeError, ValueError) as e:
            self.logger.error(f"Circuit breaker cache fallback error: {e}")
            return None
        if not cached_servers:
            return None
        self.logger.info(f"Circuit breaker fallback: {len(cached_servers)} servers")
        return cached_servers

    def _fetch_fallback_servers(self, use_cache: bool) -> list[Any] | None:
        """Return servers from the cache after a failed fetch."""
        if not (use_cache and self.servers_cache):
            return None
        try:
            cached_servers = self.servers_cache.get_servers(
                self.cache_key, include_expired=True
            )
        except (
            AttributeError,
            OSError,
            RuntimeError,
            ValueError,
            TypeError,
            KeyError,
            sqlite3.Error,
        ) as cache_e:
            self.logger.error(f"ServersCache fallback error: {cache_e}")
            return None
        if not cached_servers:
            return None
        self.logger.info(f"ServersCache fallback: {len(cached_servers)} servers")
        return cached_servers

    async def _fetch_servers_async(
        self,
        use_cache: bool,
        progress_callback: Callable[[int], None] | None = None,
    ) -> list[Server]:
        """Async implementation of server fetching using aiohttp.

        Args:
            use_cache: Whether to use caching.
            progress_callback: Optional progress callback.

        Returns:
            List of server dictionaries.

        """
        session = self._get_session()

        try:
            start_time = time.time()
            async with session.get(self.API_URL) as response:
                if response.status != 200:
                    raise aiohttp.ClientResponseError(
                        request_info=response.request_info,
                        history=response.history,
                        status=response.status,
                        message=f"HTTP {response.status}",
                    )

                data = await response.json()

            elapsed = time.time() - start_time
            self.logger.info(f"DayZSALauncher API request completed in {elapsed:.2f}s")

            # Record success for circuit breaker
            self._circuit_breaker.record_success()

            if not data.get("result"):
                self.logger.warning("DayZSALauncher API returned no 'result' data.")
                return []

            # Map each entry independently: a single malformed server must
            # not fail the whole list (matches Steam/BattleMetrics sources).
            mapped_servers: list[Server] = []
            for raw_server in data["result"]:
                if not isinstance(raw_server, dict):
                    self.logger.warning(
                        "Skipping non-dict server entry from DayZSA API"
                    )
                    continue
                try:
                    mapped = self._map_server_data(raw_server)
                    if mapped is not None:
                        mapped_servers.append(mapped)
                except (AttributeError, TypeError, ValueError, KeyError) as e:
                    self.logger.warning("Skipping malformed DayZSA server entry: %s", e)
            self._memory_cache = mapped_servers
            self._rebuild_indexes(mapped_servers)

            if use_cache:
                cache_ttl = self._get_cache_ttl()
                if self.servers_cache:
                    try:
                        self.servers_cache.set_servers(self.cache_key, mapped_servers)
                        self.logger.info(
                            f"Cached {len(mapped_servers)} servers via ServersCache"
                        )
                    except (
                        AttributeError,
                        RuntimeError,
                        OSError,
                        ValueError,
                        TypeError,
                    ) as e:
                        self.logger.error(f"ServersCache write error: {e}")
                        if self.servers_cache:
                            self.servers_cache.set_servers(
                                "dayz_sa_servers_fallback", mapped_servers
                            )
                        self.logger.info(
                            f"Cached {len(mapped_servers)} servers with TTL {cache_ttl} seconds."
                        )
                else:
                    if self.servers_cache:
                        self.servers_cache.set_servers(
                            "dayz_sa_servers_fallback", mapped_servers
                        )
                    self.logger.info(
                        f"Cached {len(mapped_servers)} servers with TTL {cache_ttl} seconds."
                    )

            self.logger.info(
                f"Successfully fetched and mapped {len(mapped_servers)} servers."
            )

            if progress_callback:
                progress_callback(100)

            return mapped_servers

        except aiohttp.ClientError as e:
            raise ServerFetchError(f"HTTP error fetching servers: {e}") from e
        except TimeoutError as e:
            raise ServerFetchError(f"Timeout fetching servers: {e}") from e
        except (ValueError, KeyError, json.JSONDecodeError) as e:
            raise ServerFetchError(f"Invalid API response: {e}") from e

    def get_server_by_id(self, server_id: str) -> Server | None:
        """Find a server by its ID using an O(1) dictionary lookup."""
        if ":" in server_id and not server_id.startswith("http"):
            try:
                ip, port_str = server_id.rsplit(":", 1)
                return self.get_server_by_ip_port(ip, int(port_str))
            except ValueError:
                pass

        if not self._server_index:
            with contextlib.suppress(ServerFetchError):
                next(self.get_servers_paginated(force_refresh=False), [])

        return self._server_index.get(server_id)

    def get_server_by_ip_port(self, ip: str, port: int) -> Server | None:
        """Find a server by its IP and port using an O(1) dictionary lookup."""
        key = f"{ip}:{port}"
        if not self._ip_port_index:
            with contextlib.suppress(ServerFetchError):
                next(self.get_servers_paginated(force_refresh=False), [])

        return self._ip_port_index.get(key)

    @staticmethod
    def _map_server_data(server: dict[str, Any]) -> Server | None:
        """Map the server data from the dayzsalauncher.com API format to the.

        internal format used by the application.
        Includes robust validation of server data.

        Returns None when the server has no usable IP or port (zombie
        server that cannot be indexed or connected to).
        """
        endpoint = server.get("endpoint", {}) or {}
        ip = endpoint.get("ip")
        port = server.get("gamePort", 0)
        query_port = endpoint.get("port", 0)

        # Path guard: reject zombie servers (no IP or no valid port)
        if not ip or not isinstance(ip, str) or not ip.strip():
            return None
        ip = ip.strip()
        try:
            port = int(port)
        except (ValueError, TypeError):
            return None
        if port < 1 or port > 65535:
            return None
        try:
            query_port = int(query_port) if query_port else 0
        except (ValueError, TypeError):
            query_port = 0
        if query_port < 1 or query_port > 65535:
            query_port = 0

        # Generate server ID only if we have valid IP and port
        server_id = f"dzsa_{ip}_{port}"

        # Improved status detection heuristic
        status = "unknown"

        # 1. \U0001f7e2 Servers with players → online (obvious)
        try:
            players = int(server.get("players", 0))
        except (ValueError, TypeError):
            players = 0
        if players > 0:
            status = "online"
        else:
            # Check explicit status fields first
            if "online" in server:
                status = "online" if server["online"] else "offline"
            elif "status" in server:
                explicit_status = str(server["status"]).lower()
                if explicit_status in ["online", "offline"]:
                    status = explicit_status
                else:
                    # For servers with 0 players, use A2S heuristic
                    mods = server.get("mods", [])
                    has_mods = isinstance(mods, list) and len(mods) > 0

                    # 2. \U0001f534 / \U0001f7e2 Servers with mods but 0 players → offline if A2S queries fail, otherwise online (empty server)
                    # 3. \U0001f534 / \U0001f7e2 Servers without players or mods → offline if A2S queries fail, otherwise online (empty vanilla server without mods)
                    # Note: A2S failure will be detected later during query, default to offline for empty servers
                    status = "offline" if has_mods or not mods else "unknown"
            else:
                # Fallback: Use player count only for obvious cases
                if players > 0:
                    status = "online"
                else:
                    # For empty servers without explicit status, assume offline until proven otherwise
                    mods = server.get("mods", [])
                    has_mods = isinstance(mods, list) and len(mods) > 0
                    status = "offline" if has_mods or not mods else "unknown"

        # Validate and normalize player counts
        players = _safe_int(server.get("players", 0), 0, _PLAYERS_MAX, 0)
        max_players = _safe_int(server.get("maxPlayers", 0), 0, _PLAYERS_MAX, 0)

        # Validate and normalize name
        name = _safe_str(server.get("name"), _SERVER_NAME_MAX_LEN).strip()
        if not name:
            name = "Unknown Server"

        # Validate mods list
        mods = server.get("mods", [])
        if not isinstance(mods, list):
            mods = []

        from core.types.a2s_data_classes import ModStatus

        is_modded = len(mods) > 0
        mod_status = ModStatus.MODDED.name if is_modded else ModStatus.UNKNOWN.name

        workshop_ids = []
        mod_names = []
        if is_modded:
            for m in mods:
                if isinstance(m, dict):
                    wid_raw = m.get("workshopId")
                    wid = (
                        _safe_str(str(wid_raw), _WORKSHOP_ID_MAX_LEN)
                        if wid_raw is not None
                        else ""
                    )
                    mod_name = _safe_str(m.get("name"), _MOD_NAME_MAX_LEN)
                    if wid:
                        workshop_ids.append(wid)
                    if mod_name:
                        mod_names.append(mod_name)
            workshop_ids = [m for m in workshop_ids if m]

        return Server(
            {
                "id": server_id,
                "name": name,
                "ip": ip,
                "port": port,
                "players": players,
                "maxPlayers": max_players,
                "status": status,
                "version": _safe_str(server.get("version"), _VERSION_MAX_LEN),
                "map": _safe_str(server.get("map"), _MAP_MAX_LEN),
                "country": _safe_str(server.get("country"), _COUNTRY_MAX_LEN),
                "time": _safe_str(server.get("time"), _VERSION_MAX_LEN),
                "battlEye": server.get("battlEye"),
                "password": server.get("password"),
                "mods": workshop_ids,
                "mod_names": mod_names,
                "is_modded": is_modded,
                "mod_status": mod_status,
                "portQuery": query_port,
                "rank": None,
                "lat": None,
                "lon": None,
                "details": {"modIds": workshop_ids},
            }
        )
