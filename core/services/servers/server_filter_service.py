"""Server Filter Service Module.

This module provides a server filtering service using the Chain of
Responsibility pattern. It includes various filter implementations for
country, search text, player count, map, mods, perspective, server type,
and favorites.

Classes:
    ServerFilter: Abstract base class for server filters.
    CountryFilter: Filter servers by country.
    SearchTextFilter: Filter servers by search text in name, IP, or keywords.
    PlayerCountFilter: Filter servers by minimum/maximum player count.
    MapFilter: Filter servers by map.
    ModFilter: Filter servers by mods.
    PerspectiveFilter: Filter servers by perspective (1PP/3PP).
    ServerTypeFilter: Filter servers by type (Official/Community).
    FavoritesFilter: Filter servers to show only favorites.
    RecentServersFilter: Filter servers to recently viewed ones.
    ServerFilterService: Main service for server filtering.

Note:
    The filter chain allows for flexible composition of multiple filters
    with service injection for advanced filtering capabilities.

"""

import sqlite3
import threading
import time
from abc import ABC, abstractmethod
from collections.abc import Sequence, Sized
from typing import Any, Optional, TypeVar, cast

from core.interfaces.server_interfaces import IServerFilterService
from core.services.geolocation.country_resolver import CountryResolver
from core.services.map_filter_service import MapFilterService
from core.utils.cache_exceptions import CacheError
from core.utils.safe_logging import get_safe_logger
from core.utils.server_identity import server_identity_id, server_ip_port_id

_ServerT = TypeVar("_ServerT", bound=dict[str, Any])


class ServerFilter(ABC):
    """Abstract base class for server filters using Chain of Responsibility pattern.

    Each filter applies a specific filtering criterion and passes the result
    to the next filter in the chain.

    Attributes:
        next_filter: Next filter in the chain.
        logger: Logger instance for this filter.

    """

    def __init__(self, next_filter: Optional["ServerFilter"] = None):
        """Initialize the ServerFilter filter."""
        self.next_filter = next_filter
        self.logger = get_safe_logger(self.__class__.__name__)

    @abstractmethod
    def apply(
        self, servers: list[dict[str, Any]], filters: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Apply this filter to the server list."""

    def filter(
        self, servers: list[dict[str, Any]], filters: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Execute this filter and pass to next in chain."""
        filtered_servers = self.apply(servers, filters)

        if self.next_filter:
            return self.next_filter.filter(filtered_servers, filters)

        return filtered_servers


class CountryFilter(ServerFilter):
    """Filter servers by country.

    Filters servers to only include those matching the specified country code.
    """

    def __init__(
        self,
        next_filter: Optional["ServerFilter"] = None,
        country_resolver: Any | None = None,
    ) -> None:
        """Initialize the CountryFilter."""
        super().__init__(next_filter)
        self._country_resolver: CountryResolver = (
            country_resolver or CountryResolver.get_instance()
        )

    def apply(
        self, servers: list[dict[str, Any]], filters: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Apply the CountryFilter filter criteria to the server list."""
        country = filters.get("country")
        if not country:
            return servers

        # CountryResolver is the source of truth for the displayed country:
        # it survives dict copies/merges that wipe the in-band "country"
        # field, and falls back to that field when it has no entry.
        # Servers whose country is unresolved are excluded rather than
        # shown as matches.
        return [s for s in servers if self._country_resolver.get_country(s) == country]


class SearchTextFilter(ServerFilter):
    """Filter servers by search text.

    Filters servers whose name, IP address, ip:port pair, or keywords
    contain the search text (case-insensitive).
    """

    def apply(
        self, servers: list[dict[str, Any]], filters: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Apply the SearchTextFilter filter criteria to the server list."""
        search_text = filters.get("search_text")
        if not search_text:
            return servers

        search_lower = search_text.lower()
        return [s for s in servers if search_lower in self._haystack(s)]

    @staticmethod
    def _haystack(server: dict[str, Any]) -> str:
        """Build the lowercase searchable text for a server."""
        parts = [server.get("name") or "", server.get("ip") or ""]
        ip = server.get("ip")
        port = server.get("port")
        if ip and port:
            parts.append(f"{ip}:{port}")
        keywords = server.get("keywords")
        if keywords:
            parts.append(str(keywords))
        return " ".join(parts).lower()


class PlayerCountFilter(ServerFilter):
    """Filter servers by minimum/maximum player count.

    Filters servers based on minimum and/or maximum player count thresholds.
    """

    def apply(
        self, servers: list[dict[str, Any]], filters: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Apply the PlayerCountFilter filter criteria to the server list."""
        min_players = filters.get("min_players", 0)
        max_players = filters.get("max_players", 0)

        if min_players <= 0 and max_players <= 0:
            return servers

        filtered_servers = servers

        if min_players > 0:
            filtered_servers = [
                s for s in filtered_servers if (s.get("players") or 0) >= min_players
            ]

        if max_players > 0:
            filtered_servers = [
                s for s in filtered_servers if (s.get("players") or 0) <= max_players
            ]

        return filtered_servers


class MapFilter(ServerFilter):
    """Filter servers by map.

    Filters servers to only include those matching the specified map.
    Supports advanced filtering via map_filter_service injection.

    Attributes:
        map_filter_service: Optional service for advanced map filtering.

    """

    def __init__(
        self,
        next_filter: ServerFilter | None = None,
        map_filter_service: Any | None = None,
    ):
        """Initialize the MapFilter filter."""
        super().__init__(next_filter)
        self.map_filter_service = map_filter_service

    def apply(
        self, servers: list[dict[str, Any]], filters: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Apply the MapFilter filter criteria to the server list."""
        target_map = filters.get("map")
        if not target_map:
            return servers

        if self.map_filter_service:
            # Use the service for advanced filtering
            return [
                s
                for s in servers
                if self._matches_map_filter_service(
                    s.get("map", ""), target_map, self.map_filter_service
                )
            ]
        else:
            # Fallback to simple matching
            target_map_lower = target_map.lower()
            return [
                s
                for s in servers
                if self._matches_map_filter(s.get("map", ""), target_map_lower)
            ]

    def _matches_map_filter_service(
        self, server_map: str, target_map: str, service: Any
    ) -> bool:
        """Check if server map matches using service."""
        try:
            if not service.should_include_map(server_map):
                return False
            # Normalize both server map and target map using the service
            normalized_server_map = service.normalize_map_name(server_map)
            normalized_target_map = service.normalize_map_name(target_map)
            return bool(normalized_server_map == normalized_target_map)
        except (OSError, RuntimeError, ValueError) as e:
            self.logger.warning(f"Map filter service error: {e}")
            return False

    @staticmethod
    def _matches_map_filter(server_map: str, target_map_lower: str) -> bool:
        """Match maps with a simple fallback comparison.

        Handles both raw and pre-normalized map names by checking
        substring containment in both directions.
        """
        if not server_map or not target_map_lower:
            return not target_map_lower
        server_lower = server_map.lower()
        # Substring match in both directions for cases where one name is
        # a shorter form of the other (e.g. "chernarus" vs "chernarusplus")
        return target_map_lower in server_lower or server_lower in target_map_lower


class ModFilter(ServerFilter):
    """Filter servers by mods.

    Filters servers based on mod criteria. Supports advanced filtering
    via mod_filter_service injection.

    Attributes:
        mod_filter_service: Optional service for advanced mod filtering.

    """

    def __init__(
        self,
        next_filter: ServerFilter | None = None,
        mod_filter_service: Any | None = None,
    ):
        """Initialize the ModFilter filter."""
        super().__init__(next_filter)
        self.mod_filter_service = mod_filter_service

    def apply(
        self, servers: list[dict[str, Any]], filters: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Apply the ModFilter filter criteria to the server list."""
        mod_filter = filters.get("mod_filter")
        if not mod_filter:
            return servers

        if self.mod_filter_service:
            # Use injected mod filter service for advanced filtering
            return cast(
                list[dict[str, Any]],
                self.mod_filter_service.filter_servers_by_mod(servers, mod_filter),
            )
        else:
            # Fallback to simple mod filtering for basic string lists
            return [s for s in servers if self._matches_mod_filter(s, mod_filter)]

    @staticmethod
    def _matches_mod_filter(server: dict[str, Any], mod_filter: str) -> bool:
        """Match mods with a simple fallback comparison (name or workshop ID)."""
        mod_filter = mod_filter.lower()
        server_mods = server.get("mods", [])
        if isinstance(server_mods, str):
            server_mods = [server_mods]

        candidate_names: list[str] = []
        candidate_ids: list[str] = []
        for mod in server_mods:
            if isinstance(mod, dict):
                wid = mod.get("steamWorkshopId")
                if wid:
                    candidate_ids.append(str(wid))
                mod_name = mod.get("name")
                if mod_name:
                    candidate_names.append(str(mod_name).lower())
            elif isinstance(mod, str):
                candidate_ids.append(mod)

        mod_names_field = server.get("mod_names")
        if isinstance(mod_names_field, list):
            for mod_name in mod_names_field:
                if isinstance(mod_name, str):
                    candidate_names.append(mod_name.lower())

        return (mod_filter in candidate_ids) or any(
            mod_filter in name for name in candidate_names
        )


class PerspectiveFilter(ServerFilter):
    """Filter servers by perspective (1PP/3PP).

    Filters servers to only include those matching the specified perspective.
    """

    def apply(
        self, servers: list[dict[str, Any]], filters: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Apply the PerspectiveFilter filter criteria to the server list."""
        perspective = filters.get("perspective")
        if not perspective:
            return servers

        return [s for s in servers if s.get("perspective") == perspective]


class ServerTypeFilter(ServerFilter):
    """Filter servers by type (Official/Community).

    Filters servers to only include those matching the specified server type.
    """

    def apply(
        self, servers: list[dict[str, Any]], filters: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Apply the ServerTypeFilter filter criteria to the server list."""
        server_type = filters.get("server_type")
        if not server_type:
            return servers

        return [s for s in servers if s.get("type") == server_type]


class ModdedFilter(ServerFilter):
    """Filter to show/hide modded servers.

    ``is_modded`` selects confirmed modded servers (True) or everything
    not confirmed modded (False), matching ``hide_modded`` semantics for
    unknown/not-yet-queried servers.
    When hide_modded is True, servers confirmed modded
    (mod_status=MODDED) are excluded; vanilla, unknown, and not-yet-queried
    servers are kept so the list does not flicker while A2S probes run.
    When hide_modded is False (default), all servers are shown unchanged.
    """

    def apply(
        self, servers: list[dict[str, Any]], filters: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Apply the ModdedFilter filter criteria to the server list."""
        from core.types.a2s_data_classes import ModStatus

        is_modded = filters.get("is_modded")
        if is_modded is not None:
            if is_modded:
                return [
                    s for s in servers if s.get("mod_status") == ModStatus.MODDED.name
                ]
            return [s for s in servers if s.get("mod_status") != ModStatus.MODDED.name]

        hide_modded = filters.get("hide_modded", False)
        if not hide_modded:
            return servers

        return [s for s in servers if s.get("mod_status") != ModStatus.MODDED.name]


class FavoritesFilter(ServerFilter):
    """Filter servers to show only favorites.

    Filters servers to only include those marked as favorites.
    Supports favorites_service injection for advanced favorite management.

    Attributes:
        favorites_service: Optional service for favorites management.

    """

    def __init__(
        self,
        next_filter: ServerFilter | None = None,
        favorites_service: Any | None = None,
    ):
        """Initialize the FavoritesFilter filter."""
        super().__init__(next_filter)
        self.favorites_service = favorites_service

    def apply(
        self, servers: list[dict[str, Any]], filters: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Apply the FavoritesFilter filter criteria to the server list."""
        if not filters.get("favorites_only"):
            return servers

        if self.favorites_service:
            # Use favorites service - pass the full server dict, not just IP
            return [s for s in servers if self.favorites_service.is_favorite(s)]
        else:
            # Fallback to simple check
            return [s for s in servers if s.get("favorite", False)]


class RecentServersFilter(ServerFilter):
    """Filter servers to recently viewed ones (``recent_ids`` identities).

    A server matches when either its preferred identity or its canonical
    ``ip:port`` form is recorded — the same multi-form matching the
    favorites use, so a server recorded under one form still matches
    when later listed under the other.
    """

    def apply(
        self, servers: list[dict[str, Any]], filters: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Keep only servers whose identity (either form) was recorded."""
        if not filters.get("recent_only"):
            return servers
        recent_ids = filters.get("recent_ids") or []
        wanted = {str(item) for item in recent_ids if str(item)}
        return [
            s
            for s in servers
            if server_identity_id(s) in wanted or server_ip_port_id(s) in wanted
        ]


def _has_restrictive_filters(filters: dict[str, Any]) -> bool:
    """Return True when any filter criterion can legitimately narrow results.

    Sentinel values (``"All"``, ``0``, empty strings/lists, ``False``) and
    internal keys (``*_service``, ``favorite_ids``, ``recent_ids``) do not count.
    """
    inactive = (None, "", "All", 0, False)
    for key, value in filters.items():
        if key.endswith("_service") or key in ("favorite_ids", "recent_ids"):
            continue
        if value in inactive or value == []:
            continue
        return True
    return False


# Server dict fields read by each filter criterion. These fields can be
# mutated in place after the initial fetch (geolocation, A2S probes, mod
# queries), so the filter cache fingerprint must include the fields that
# are relevant to the active filters. ``mod_filter`` is absent on purpose:
# mod data is fixed at fetch time and never mutated afterwards.
_FILTER_DATA_FIELDS: dict[str, tuple[str, ...]] = {
    "country": ("country",),
    "search_text": ("name", "ip", "port", "keywords"),
    "min_players": ("players",),
    "max_players": ("players",),
    "map": ("map",),
    "perspective": ("perspective",),
    "server_type": ("type",),
    "hide_modded": ("mod_status",),
    "is_modded": ("mod_status", "is_modded"),
    "favorites_only": ("favorite",),
    "recent_only": ("id", "ip", "port"),
}


class ServerFilterService(IServerFilterService):
    """Main service for server filtering using Chain of Responsibility pattern.

    Orchestrates a chain of filters to apply multiple filtering criteria
    to server lists. Supports service injection for advanced filtering capabilities.

    Attributes:
        filter_chain: Chain of responsibility for server filtering.
        logger: Logger instance for this service.

    """

    def __init__(
        self,
        map_filter_service: Any | None = None,
        mod_filter_service: Any | None = None,
        favorites_service: Any | None = None,
        country_resolver: Any | None = None,
    ) -> None:
        """Initialize the ServerFilterService filter."""
        self.logger = get_safe_logger(self.__class__.__name__)

        # Simple result cache: (id of servers list, frozenset of filter items) -> result
        self._filter_cache: dict[tuple[int, frozenset[Any]], list[dict[str, Any]]] = {}
        self._filter_cache_max = 10
        self._filter_cache_lock = threading.Lock()
        # Error message from the last filter_servers call, if any
        self.last_filter_error: str | None = None

        # Build the filter chain
        self.filter_chain = self.build_filter_chain(
            map_filter_service,
            mod_filter_service,
            favorites_service,
            country_resolver,
        )

    def build_filter_chain(
        self,
        map_filter_service: Any | None = None,
        mod_filter_service: Any | None = None,
        favorites_service: Any | None = None,
        country_resolver: Any | None = None,
    ) -> ServerFilter:
        """Build the chain of responsibility for server filtering."""
        # Default to a local instance when no service was injected
        if map_filter_service is None:
            map_filter_service = MapFilterService()

        # Create filters in order of application
        # Country → Search → PlayerCount → Map → Mod → Type → Modded → Perspective → Favorites → Recent
        country_filter = CountryFilter(country_resolver=country_resolver)
        search_filter = SearchTextFilter(country_filter)
        player_filter = PlayerCountFilter(search_filter)
        map_filter = MapFilter(player_filter, map_filter_service)
        mod_filter = ModFilter(map_filter, mod_filter_service)
        type_filter = ServerTypeFilter(mod_filter)
        modded_filter = ModdedFilter(type_filter)
        perspective_filter = PerspectiveFilter(modded_filter)
        favorites_filter = FavoritesFilter(perspective_filter, favorites_service)
        recent_filter = RecentServersFilter(favorites_filter)

        return recent_filter  # Start of the chain

    def filter_servers(
        self,
        servers: Sequence[_ServerT],
        filters: dict[str, Any],
        **kwargs: Any,
    ) -> list[_ServerT]:
        """Apply all filters to the server list.

        Optional keyword arguments:
            cache_service: A servers cache service exposing
                ``filter_servers_sql`` for SQLite-backed filtering.
            cache_key: Cache key identifying the cached server list.

        When both are provided, the scalar filters are first applied through
        SQLite (parametrized queries) to reduce the working set; the full
        filter chain is then applied on the reduced subset. Any failure
        falls back to in-memory filtering of the original list.

        The SQLite path returns cache-rebuilt dicts in cache order, so only
        their identities are used: the input list is intersected by server
        id, preserving its order, object identity and runtime fields
        (``api_rank``, resolved ``country``).
        """
        self.last_filter_error = None
        if not servers:
            return []
        items = list(servers)
        all_items = items

        # Check cache first (content-based key to handle in-place
        # mutations). The fingerprint covers the server fields read by the
        # active filters so that geolocation/A2S/mod-query updates
        # invalidate stale entries only when they can change the result.
        # It is computed over the full input — before any SQL narrowing —
        # so a hit can skip the expensive ``filter_servers_sql`` rebuild.
        # This is safe because the SQL pre-filter only removes servers the
        # in-memory chain would discard anyway, so the cached chain result
        # is identical whether or not the narrowing ran.
        fingerprint_fields = tuple(
            sorted(
                {field for key in filters for field in _FILTER_DATA_FIELDS.get(key, ())}
            )
        )
        _servers_hash = hash(
            tuple(
                (
                    s.get("id", ""),
                    *(repr(s.get(field)) for field in fingerprint_fields),
                )
                for s in all_items
            )
        )
        result_cache_key = (
            _servers_hash,
            frozenset(
                (k, str(v)) for k, v in filters.items() if not k.endswith("_service")
            ),
        )
        with self._filter_cache_lock:
            cached = self._filter_cache.get(result_cache_key)
        if cached is not None:
            self.logger.debug("Filter cache hit")
            return cast(list[_ServerT], list(cached))

        sql_cache_service = kwargs.get("cache_service")
        sql_cache_key = kwargs.get("cache_key")
        if (
            sql_cache_service is not None
            and sql_cache_key is not None
            and hasattr(sql_cache_service, "filter_servers_sql")
        ):
            try:
                # Only forward criteria the in-memory chain also enforces.
                # ``filter_servers_sql`` accepts extra keys (``search``,
                # ``type``) that no chain filter reads; honouring them here
                # would narrow the working set below what the chain would
                # keep. The SQL result must stay a superset of the chain's.
                sql_filters = {
                    key: filters[key]
                    for key in (
                        "country",
                        "search_text",
                        "server_type",
                        "perspective",
                    )
                    if key in filters
                }
                sql_result = sql_cache_service.filter_servers_sql(
                    str(sql_cache_key), sql_filters
                )
                if sql_result is not None:
                    matching_ids = {str(s.get("id", "")) for s in sql_result}
                    before = len(items)
                    # Favorites appended by ensure_included are not cache
                    # members: keep them so the pre-filter only narrows
                    # the cached catalogue, never the injected entries.
                    items = [
                        s
                        for s in items
                        if str(s.get("id", "")) in matching_ids
                        or s.get("_from_favorites")
                    ]
                    if len(items) < before:
                        self.logger.debug(
                            "SQL pre-filter narrowed %d -> %d servers",
                            before,
                            len(items),
                        )
                        if (
                            before >= 20
                            and len(items) <= before // 20
                            and not _has_restrictive_filters(filters)
                        ):
                            # A near-total reduction with no active filter
                            # means the SQL criteria diverged from the
                            # in-memory chain: fall back to the unfiltered
                            # list rather than display a wrong near-empty
                            # page.
                            self.logger.warning(
                                "SQL pre-filter kept %d/%d servers with no "
                                "active filters — ignoring pre-filter result",
                                len(items),
                                before,
                            )
                            items = all_items
            except (
                AttributeError,
                CacheError,
                KeyError,
                OSError,
                TypeError,
                ValueError,
                sqlite3.Error,
            ) as e:
                self.logger.debug(f"SQLite filter fallback: {e}")

        # Validate filter criteria
        if filters.get("country") and not isinstance(filters["country"], str):
            self.logger.warning(
                "Invalid country filter type: %s", type(filters["country"]).__name__
            )
            filters = {k: v for k, v in filters.items() if k != "country"}
        if "min_players" in filters and not isinstance(
            filters["min_players"], (int, float)
        ):
            self.logger.warning(
                "Invalid min_players filter type: %s",
                type(filters["min_players"]).__name__,
            )
            filters = {k: v for k, v in filters.items() if k != "min_players"}
        if "max_players" in filters and not isinstance(
            filters["max_players"], (int, float)
        ):
            self.logger.warning(
                "Invalid max_players filter type: %s",
                type(filters["max_players"]).__name__,
            )
            filters = {k: v for k, v in filters.items() if k != "max_players"}

        try:
            _start = time.perf_counter()
            # Log only the filters that are actually active, with values
            active_filters = self._format_active_filters(filters)
            if active_filters:
                criterion_text = "criterion" if len(active_filters) == 1 else "criteria"
                self.logger.info(
                    "Filtering servers with %d %s: %s",
                    len(active_filters),
                    criterion_text,
                    ", ".join(active_filters),
                )
            else:
                self.logger.debug("No filters to apply")

            # Check for problematic filter values
            for key, value in filters.items():
                if key.endswith("_service"):
                    continue  # Skip services

                # Check if value is expected to be dict but is string
                if key in ["favorite_servers"] and isinstance(value, str):
                    self.logger.error(
                        f"Filter '{key}' should be list/dict but is string: {value}"
                    )

            _elapsed_ms = (time.perf_counter() - _start) * 1000
            if _elapsed_ms > 100:
                self.logger.warning(
                    "Filtering %d servers took %.1f ms (> 100ms threshold)",
                    len(items),
                    _elapsed_ms,
                )
            else:
                self.logger.debug(
                    "Filtering %d servers took %.1f ms", len(items), _elapsed_ms
                )
            result = self.filter_chain.filter(
                cast(list[dict[str, Any]], items), filters
            )
            # Store in cache
            with self._filter_cache_lock:
                if len(self._filter_cache) >= self._filter_cache_max:
                    # Evict oldest entry
                    self._filter_cache.pop(next(iter(self._filter_cache)))
                self._filter_cache[result_cache_key] = list(result)
            return cast(list[_ServerT], result)
        except (OSError, RuntimeError, TypeError, ValueError) as e:
            self.last_filter_error = str(e)
            self.logger.error(f"Error filtering servers: {e}")
            # Log filter details for debugging
            self.logger.error(f"Filters received: {filters}")
            self.logger.error(
                f"Filter types: {[(k, type(v).__name__) for k, v in filters.items()]}"
            )

            # Log stack trace for better debugging
            import traceback

            self.logger.error(f"Stack trace: {traceback.format_exc()}")

            return items  # Return original list on error

    @staticmethod
    def _format_active_filters(filters: dict[str, Any]) -> list[str]:
        """Format the active filters as compact 'key=value' descriptions.

        Skips service objects, empty/default values and internal plumbing
        keys, and truncates long values for log readability.

        Args:
            filters: The filters dict passed to filter_servers.

        Returns:
            List of 'key=value' strings, one per active filter.

        """
        descriptions = []
        for key, value in filters.items():
            if key.endswith("_service") or not value:
                continue
            if key in ("favorite_ids", "favorite_servers", "recent_ids"):
                count = len(value) if isinstance(value, Sized) else 1
                descriptions.append(f"{key}={count}")
                continue
            text = f"'{value}'" if isinstance(value, str) else repr(value)
            if len(text) > 60:
                text = text[:57] + "..."
            descriptions.append(f"{key}={text}")
        return descriptions

    def invalidate_cache(self) -> None:
        """Clear the filter result cache."""
        with self._filter_cache_lock:
            self._filter_cache.clear()

    def get_filter_stats(
        self, servers: list[dict[str, Any]], filters: dict[str, Any]
    ) -> dict[str, int]:
        """Get statistics about filtering results."""
        original_count = len(servers)
        filtered_count = len(self.filter_servers(servers, filters))

        return {
            "original_count": original_count,
            "filtered_count": filtered_count,
            "filtered_out": original_count - filtered_count,
        }
