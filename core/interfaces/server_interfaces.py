"""Server and BattleMetrics related interfaces for DayZQt.

This module provides interfaces for server discovery, BattleMetrics API interaction,
server data parsing, heuristics, favorite management, and A2S protocol queries.
These interfaces define contracts for all server-related services.

Classes:
    IBattleMetricsAPIClientAsync: Purely async interface for BattleMetrics API client.
    IServerSource: Interface for server information sources.
    IBattleMetricsResponseParser: Interface for parsing BattleMetrics responses.
    IServerHeuristics: Interface for server data heuristics.
    IFavoritesStore: Interface for favorite server storage.
    IA2SQueryService: Interface for A2S protocol queries.
"""

import re
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator, Sequence
from typing import Any

from core.types.a2s_data_classes import DayzMod, ServerInfo
from core.types.server import Server

_BATTLEMETRICS_API_KEY_CHARS_RE = re.compile(r"^[a-zA-Z0-9_\-\.]+$")


class IBattleMetricsAPIClientAsync(ABC):
    """Purely asynchronous interface for BattleMetrics API client.

    Defines the contract for services that interact with the BattleMetrics API
    using only async operations. This eliminates the need for asyncio.run() wrappers
    and provides better performance and thread safety.
    """

    @property
    @abstractmethod
    def api_key(self) -> str:
        """Gets the API key.

        Returns:
            str: The API key string.

        """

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
        return bool(_BATTLEMETRICS_API_KEY_CHARS_RE.match(api_key.strip()))

    @property
    @abstractmethod
    def subscription_blocked(self) -> bool:
        """True if the API rejected the key (paid subscription required).

        Returns:
            bool: True once a 401/403 rejection disabled the client
                for the current session.

        """

    @abstractmethod
    async def test_api_key_async(self) -> bool:
        """Tests the validity of the BattleMetrics API key asynchronously.

        Returns:
            bool: True if the API key is valid, False otherwise.

        """

    @abstractmethod
    async def get_server_details_by_ip(
        self, ip: str, port: int, server_name: str | None = None
    ) -> dict[str, Any] | None:
        """Retrieve server details by IP and port asynchronously."""

    @abstractmethod
    async def make_request_async(
        self, url: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Make an asynchronous HTTP GET request to the specified URL with optional parameters.

        Args:
            url (str): The URL to make the request to.
            params (Optional[Dict[str, Any]]): A dictionary of query parameters.

        Returns:
            Dict[str, Any]: The parsed JSON response data.

        Raises:
            RequestError: If all retry attempts fail.

        """


class IServerSource(ABC):
    """Interface for server information sources.

    Defines the contract for services that provide server listings from various
    sources like BattleMetrics, Steam API, or DayZSALauncher.
    """

    @abstractmethod
    def get_servers_paginated(
        self,
        filters: dict[str, Any] | None = None,
        force_refresh: bool = False,
        progress_callback: Callable[[int], None] | None = None,
    ) -> Iterator[list[Server]]:
        """Get servers from the source with pagination support.

        Args:
            filters: Optional filters to apply to server search.
            force_refresh: If True, bypass cache and fetch fresh data.
            progress_callback: Optional callback for progress updates (0-100).

        Returns:
            Iterator yielding pages of typed server records.

        """

    @abstractmethod
    def get_server_by_id(self, server_id: str) -> Server | None:
        """Get a specific server by its ID.

        Args:
            server_id: The server ID to look up.

        Returns:
            Server data if found, None otherwise.

        """

    @abstractmethod
    def get_server_by_ip_port(self, ip: str, port: int) -> Server | None:
        """Get a specific server by IP and port.

        Args:
            ip: The server IP address.
            port: The server port.

        Returns:
            Optional[Dict[str, Any]]: Server data if found, None otherwise.

        """

    def update_servers_with_geolocation(
        self, enriched_servers: Sequence[dict[str, Any]]
    ) -> None:
        """Update the cache with server data enriched with geolocation information.

        This method is optional and might not be implemented by all sources.

        Args:
            enriched_servers: List of server data enriched with geolocation.

        """
        # Default implementation does nothing
        return


class IBattleMetricsResponseParser(ABC):
    """Interface for parsing BattleMetrics API responses.

    Defines the contract for services that parse raw BattleMetrics API data
    into standardized server information.
    """

    @abstractmethod
    def parse_server_data(
        self, server_data: dict[str, Any], included_data: list[dict[str, Any]]
    ) -> Server | None:
        """Parse server data from BattleMetrics API response.

        Args:
            server_data: Raw server data from API.
            included_data: Additional included data from API response.

        Returns:
            Parsed server data or None if invalid.

        """


class IServerHeuristics(ABC):
    """Interface for server data heuristics and analysis.

    Defines the contract for services that apply heuristics to server data
    for better categorization and filtering.
    """

    @abstractmethod
    def apply_heuristics(self, server: dict[str, Any]) -> dict[str, Any]:
        """Apply heuristics to server data.

        Args:
            server: Raw server data.

        Returns:
            Dict[str, Any]: Enhanced server data with heuristics applied.

        """

    def is_official_server(self, server: dict[str, Any]) -> bool:
        """Check if a server is an official server.

        This is a convenience method that can be overridden by implementations.

        Args:
            server: Server data to check.

        Returns:
            bool: True if the server is official, False otherwise.

        """
        # Default implementation checks for official naming patterns
        name = server.get("name", "").lower()
        return "official" in name or "bohemia" in name

    def is_modded_server(self, server: dict[str, Any]) -> bool:
        """Check if a server is a modded server.

        This is a convenience method that can be overridden by implementations.

        Args:
            server: Server data to check.

        Returns:
            bool: True if the server is modded, False otherwise.

        """
        # Default implementation checks for mod count
        return bool(server.get("mods", 0))

    @property
    def provides_api_rank(self) -> bool:
        """Whether this source provides an official server rank via its API.

        Sources without an API rank get a locally computed popularity rank
        instead. Defaults to False; BattleMetrics overrides to True.
        """
        return False


FAVORITE_EQUALITY_FIELDS = frozenset(
    {
        "name",
        "ip",
        "port",
        "portQuery",
        "map",
        "game_mode",
        "difficulty",
        "is_modded",
        "mod_status",
        "tags",
        "password",
        "country_code",
        "join_link",
        "details",
    }
)
"""Static favorite fields compared to detect meaningful changes.

Dynamic fields (players, ping, rank, api_rank, display_rank, battlemetrics_id,
steam_id…) change constantly and must not trigger a persistent re-save.
"""


class IFavoritesStore(ABC):
    """Interface for favorite server storage.

    Defines the contract for services that manage user's favorite servers.
    """

    @staticmethod
    def servers_equal(server1: dict[str, Any], server2: dict[str, Any]) -> bool:
        """Compare two favorite servers on their static fields.

        Args:
            server1: First server dictionary.
            server2: Second server dictionary.

        Returns:
            True if the static fields are equal, False otherwise.

        """
        return all(
            server1.get(field) == server2.get(field)
            for field in FAVORITE_EQUALITY_FIELDS
        )

    @staticmethod
    def canonical_server_id(ip: Any, port: Any) -> str | None:
        """Build the canonical ``ip:port`` server id.

        The port is normalized to its integer form and validated against the
        valid TCP/UDP range. Returns None when ip or port is missing or the
        port is not a valid number.

        Args:
            ip: Server IP address.
            port: Game port (int or numeric string).

        Returns:
            The canonical id, or None if the inputs are invalid.

        """
        if not ip or port is None:
            return None
        port_str = str(port).strip()
        if not port_str.isdigit():
            return None
        port_num = int(port_str)
        if not 1 <= port_num <= 65535:
            return None
        return f"{ip}:{port_num}"

    @abstractmethod
    def add_favorite(self, server: dict[str, Any]) -> bool:
        """Add a server to favorites.

        Args:
            server: Server data to add to favorites.

        Returns:
            bool: True if the operation succeeded, False otherwise.

        """

    @abstractmethod
    def remove_favorite(self, server_id: str) -> bool:
        """Remove a server from favorites.

        Args:
            server_id: ID of server to remove from favorites.

        Returns:
            bool: True if the server was removed, False otherwise.

        """

    @abstractmethod
    def is_favorite(self, server_id: str) -> bool:
        """Check if a server is in favorites.

        Args:
            server_id: ID of server to check.

        Returns:
            bool: True if server is in favorites, False otherwise.

        """

    @abstractmethod
    def get_favorites(self) -> list[dict[str, Any]]:
        """Get all favorite servers.

        Returns:
            List[Dict[str, Any]]: List of favorite server data.

        """

    signals: Any = None
    """Callback signals for favorite events.

    Object exposing ``favorite_added`` and ``favorite_removed`` callback
    signals with a ``connect``/``emit`` surface.
    """

    def load_favorite_servers(self) -> list[dict[str, Any]]:
        """Load all favorite servers from storage.

        This is a convenience method that can be overridden by implementations.

        Returns:
            List[Dict[str, Any]]: List of favorite server data.

        """
        return self.get_favorites()

    def get_favorite_server_ids(self) -> list[str]:
        """Get all server IDs from favorites.

        This is a convenience method that can be overridden by implementations.

        Returns:
            List[str]: List of server IDs.

        """
        servers = self.get_favorites()
        return [s.get("id") or f"{s.get('ip')}:{s.get('port')}" for s in servers]


class IA2SQueryService(ABC):
    """Interface for A2S protocol queries.

    Defines the contract for services that perform A2S protocol queries
    to get detailed server information.
    """

    @abstractmethod
    async def query_server_info(self, ip: str, port: int) -> dict[str, Any] | None:
        """Query server information using A2S protocol.

        Args:
            ip: Server IP address.
            port: Server port.

        Returns:
            Optional[Dict[str, Any]]: Server information or None if query failed.

        """

    def get_server_mods(
        self,
        ip: str,
        port: int,
        query_port: int | None = None,
        timeout: float | None = None,
    ) -> tuple[list[Any] | None, str] | None:
        """Get the list of mods for a server using A2S protocol.

        Args:
            ip: Server IP address.
            port: Server port.
            query_port: Optional query port (different from game port).
            timeout: Optional timeout for the query.

        Returns:
            Tuple of (mods, source) where source identifies the data origin
            (e.g. "A2S"). ``mods`` is None when the mod list is unknown
            (query failed); an empty list means the server is vanilla.
            None may be returned by implementations that do not support
            the query at all.

        """
        # Default sync implementation returns None
        return None


class IA2SQueryLockManager(ABC):
    """Interface for A2S query lock and offline-dialog coordination.

    Defines the contract for the service that prevents duplicate A2S queries
    for the same server and rate-limits offline dialogs.
    """

    @abstractmethod
    def try_acquire_server_lock(self, server_id: str) -> bool:
        """Try to acquire the query lock for a server.

        Args:
            server_id: Unique identifier of the server.

        Returns:
            True when the lock was acquired, False when the server is
            already being queried.
        """

    @abstractmethod
    def release_server_lock(self, server_id: str) -> None:
        """Release the query lock for a server."""

    @abstractmethod
    def can_show_dialog(self, server_id: str) -> bool:
        """Check whether an offline dialog may be shown for a server.

        Returns:
            True when the dialog can be shown, False when one was already
            shown recently.
        """

    @abstractmethod
    def clear_dialog_cache(self, server_id: str) -> None:
        """Clear the dialog cache entry for a server."""


class IRecentVisitsStore(ABC):
    """Interface for the recently-viewed-servers store.

    Records viewed servers (identity, visit count, last-visit time and
    bounded per-visit snapshots) for the recents filter and future
    history displays.
    """

    @abstractmethod
    def record_visit(
        self,
        server_id: str,
        *,
        name: str = "",
        map_name: str = "",
        players: int | None = None,
        max_players: int | None = None,
        ping: int | None = None,
    ) -> None:
        """Record one view of a server (upsert + snapshot)."""

    @abstractmethod
    def list_recent_ids(self) -> list[str]:
        """Return recorded server identities, most recently visited first."""

    @abstractmethod
    def get_record(self, server_id: str) -> dict[str, Any] | None:
        """Return one stored record by identity, or None when unknown."""

    @abstractmethod
    def clear(self) -> None:
        """Remove all recorded visits and persist the empty store."""

    @abstractmethod
    def seed_from_ids(self, server_ids: list[str]) -> int:
        """Import legacy recent ids when the store is still empty."""


class IModListApiService(ABC):
    """Interface for multi-source server mod list queries.

    Defines the contract for services querying DZSA, Steam and
    BattleMetrics APIs for a server's mod list.
    """

    @abstractmethod
    def query_dzsa(self, ip: str, port: int) -> list[str] | None:
        """Query the DZSA API for the server mod list.

        Returns:
            Mod IDs, or None when the source is unavailable.
        """

    @abstractmethod
    def query_steam(
        self,
        ip: str,
        port: int,
        server_data: dict[str, Any] | None = None,
    ) -> list[str] | None:
        """Query the Steam API for the server mod status.

        Returns:
            Mod IDs (empty for vanilla), or None when unavailable.
        """

    @abstractmethod
    def query_battlemetrics(
        self,
        ip: str,
        port: int,
        server_name: str | None = None,
        battlemetrics_id: str | None = None,
    ) -> list[str] | None:
        """Query the BattleMetrics API for the server mod list.

        Returns:
            Mod IDs, or None when the source is unavailable.
        """

    @abstractmethod
    def query_all_sources(
        self,
        ip: str,
        port: int,
        server_name: str | None = None,
    ) -> dict[str, Any]:
        """Query every API source and return the best result.

        Returns:
            Dict with ``source``, ``mod_ids`` and ``error`` keys.
        """


class IAsyncA2SQueryService(ABC):
    """Interface for asynchronous A2S server queries.

    Defines the contract for the service performing A2S_INFO/A2S_RULES
    queries, caching results and exposing offline state.
    """

    @property
    @abstractmethod
    def info_cache_ttl(self) -> int:
        """TTL in seconds applied to cached A2S_INFO results."""

    @abstractmethod
    def is_server_cached_offline(self, cache_key: str) -> bool:
        """Check whether a server is cached as offline."""

    @abstractmethod
    def get_cached_server_info(self, cache_key: str) -> ServerInfo | None:
        """Return a cached A2S_INFO result, or None when absent/expired."""

    @abstractmethod
    def cache_server_offline(self, cache_key: str) -> None:
        """Mark a server as offline in the A2S cache."""

    @abstractmethod
    def cache_server_info(self, cache_key: str, info: ServerInfo) -> None:
        """Store an A2S_INFO result in the cache."""

    @abstractmethod
    async def get_server_info_async(
        self,
        ip: str,
        query_port: int,
        timeout: float | None = None,
        quiet: bool = False,
    ) -> ServerInfo | None:
        """Query server info via A2S, asynchronously."""

    @abstractmethod
    def get_server_info(
        self, ip: str, query_port: int, timeout: float = 3.0
    ) -> ServerInfo | None:
        """Synchronous wrapper for :meth:`get_server_info_async`."""

    @abstractmethod
    def get_full_server_data(
        self,
        ip: str,
        game_port: int,
        query_port: int,
        timeout: float = 12.0,
        use_cache: bool = True,
        server_name: str | None = None,
    ) -> tuple[list[DayzMod] | None, ServerInfo | None, str]:
        """Query full server data (mods + info) synchronously.

        Returns:
            Tuple of ``(mods, server_info, source)``.
        """


class IServerFilterService(ABC):
    """Interface for server list filtering.

    Defines the contract for the service applying the filter chain
    (country, search, players, map, mods, type, perspective, favorites)
    to server lists, with an optional SQLite pre-filter.
    """

    filter_chain: Any
    last_filter_error: str | None

    @abstractmethod
    def filter_servers(
        self,
        servers: Sequence[Any],
        filters: dict[str, Any],
        **kwargs: Any,
    ) -> list[Any]:
        """Apply all filters to the server list."""

    @abstractmethod
    def invalidate_cache(self) -> None:
        """Clear the filter result cache."""

    @abstractmethod
    def build_filter_chain(
        self,
        map_filter_service: Any | None = None,
        mod_filter_service: Any | None = None,
        favorites_service: Any | None = None,
        country_resolver: Any | None = None,
    ) -> Any:
        """Build the chain of responsibility for server filtering."""
