"""Pagination state, sorting logic and server list state.

Pure data classes with no Qt dependencies.
"""

from collections.abc import Callable, Iterable
from typing import Any, TypeVar

from core.i18n import _
from core.interfaces.geolocation_interfaces import ICountryResolver
from core.types.server import Server
from core.utils.server_details import details_of

_ServerT = TypeVar("_ServerT", bound=dict[str, Any])
_ItemT = TypeVar("_ItemT")


class PaginationState:
    """Manages the pagination state for a list of items.

    Pure logic class, no UI dependencies.
    """

    def __init__(self, page_size: int = 20):
        """Initialize the PaginationState."""
        self._page_size = max(1, page_size)
        self._current_page = 0

    @property
    def page_size(self) -> int:
        """Return the number of items per page."""
        return self._page_size

    @property
    def current_page(self) -> int:
        """Return the current zero-based page index."""
        return self._current_page

    def set_page_size(self, size: int) -> None:
        """Set the page size and reset to the first page."""
        if size > 0:
            self._page_size = size
            self._current_page = 0  # Reset to first page on size change

    def get_total_pages(self, total_items: int) -> int:
        """Calculate total pages for given item count."""
        if not total_items:
            return 1
        return (total_items + self._page_size - 1) // self._page_size

    def get_page_subset(self, items: list[_ItemT]) -> list[_ItemT]:
        """Return the subset of items for the current page."""
        start_idx = self._current_page * self._page_size
        end_idx = start_idx + self._page_size
        return items[start_idx:end_idx]

    def set_current_page(self, page: int) -> None:
        """Set the current page index without bounds checking.

        Callers clamp against the total page count, which is only known
        to them — same contract as a plain attribute write.
        """
        self._current_page = page

    def go_to_page(self, page: int, total_items: int) -> None:
        """Navigate to specific page with bounds checking."""
        total_pages = self.get_total_pages(total_items)
        self._current_page = max(0, min(page, total_pages - 1))

    def next_page(self, total_items: int) -> bool:
        """Go to next page if possible. Returns True if changed."""
        total_pages = self.get_total_pages(total_items)
        if self._current_page < total_pages - 1:
            self._current_page += 1
            return True
        return False

    def previous_page(self) -> bool:
        """Go to previous page if possible. Returns True if changed."""
        if self._current_page > 0:
            self._current_page -= 1
            return True
        return False

    def get_page_info(self, total_items: int) -> str:
        """Get formatted page information string."""
        total_pages = self.get_total_pages(total_items)
        if total_pages > 0:
            return _("Page {} of {}").format(self._current_page + 1, total_pages)
        return _("Page 1 of 1")


class ServerSorter:
    """Manages sorting logic for server lists.

    Pure logic class, no UI dependencies.

    When an ``is_favorite`` predicate is provided, favorites are always
    kept at the top of the list via a stable two-pass sort, regardless
    of the selected sort column/direction.
    """

    def __init__(
        self,
        sortable_columns: list[int] | None = None,
        is_favorite: Callable[[dict[str, Any]], bool] | None = None,
        country_resolver: ICountryResolver | None = None,
    ):
        """Initialize the ServerSorter.

        ``country_resolver`` is used by the country sort key when
        provided; otherwise the raw ``country`` dict field is used.
        """
        self.sortable_columns = sortable_columns or []
        self._is_favorite = is_favorite
        self._country_resolver = country_resolver
        self._sort_column = -1  # -1 means no sort
        self._sort_ascending = True

    @property
    def current_column(self) -> int:
        """Return the currently sorted column index."""
        return self._sort_column

    @property
    def is_ascending(self) -> bool:
        """Return True when the current sort direction is ascending."""
        return self._sort_ascending

    def set_sort_column(self, column: int) -> None:
        """Set sort column and toggle direction if same column."""
        if column == -1:
            self._sort_column = -1
            return
        if not self.is_sorting_enabled_for_column(column):
            return

        if column == self._sort_column:
            self._sort_ascending = not self._sort_ascending
        else:
            self._sort_column = column
            self._sort_ascending = True

    def set_sort_direction(self, ascending: bool) -> None:
        """Set the sort direction."""
        self._sort_ascending = ascending

    def set_sort_state(self, column: int, ascending: bool) -> None:
        """Set sort column and direction explicitly (no toggle)."""
        self._sort_column = column
        self._sort_ascending = ascending

    def is_sorting_enabled_for_column(self, column: int) -> bool:
        """Return True when sorting is enabled for the given column."""
        return column in self.sortable_columns

    def sort(
        self,
        servers: list[_ServerT],
        column: int | None = None,
        ascending: bool | None = None,
    ) -> list[_ServerT]:
        """Sort the provided list of servers in place and return it.

        Pass 1: sort by the selected column and direction. When ``column``
        and ``ascending`` are given they are used for this call only and
        do not mutate the persistent sort state — this keeps background
        sorts from clobbering a column the user just clicked.
        Pass 2: stable sort by favorite status (favorites always first).

        The list is sorted in place and also returned for convenience.
        """
        sort_column = self._sort_column if column is None else column
        sort_ascending = self._sort_ascending if ascending is None else ascending
        if sort_column >= 0:
            sort_key = self._get_sort_key_function(sort_column)
            servers.sort(key=sort_key, reverse=not sort_ascending)

        if self._is_favorite is not None:
            servers.sort(key=self._get_favorite_status)
        return servers

    def _get_favorite_status(self, server: dict[str, Any]) -> int:
        """Get favorite status for sorting (0 = favorite, 1 = not favorite)."""
        if self._is_favorite is None:
            return 1
        return 0 if self._is_favorite(server) else 1

    def _get_sort_key_function(self, column: int) -> Callable[[dict[str, Any]], Any]:
        """Get the appropriate sort key function for the column."""
        # Map header column index → sort key  0:Fav no-sort  │ 1:Rank  │ 2:Name  │ 3:Players  │ 4:Country  │ 5:Address  │ 6:Mods

        def get_rank(server: dict[str, Any]) -> int:
            # Prioritize API rank if available (preserved from original list order)
            for key in ("api_rank", "rank"):
                raw = server.get(key)
                if raw:
                    try:
                        return int(raw)
                    except (TypeError, ValueError):
                        continue
            return 999999

        def get_name(server: dict[str, Any]) -> str:
            return str(server.get("name", "")).lower()

        def get_players(server: dict[str, Any]) -> int:
            try:
                return int(server.get("players", 0))
            except (ValueError, TypeError):
                return 0

        def get_address(server: dict[str, Any]) -> str:
            return f"{server.get('ip', '')}:{server.get('port', '')}"

        def get_country(server: dict[str, Any]) -> str:
            # CountryResolver is the source of truth for the displayed
            # country; the raw dict field may be wiped by copies/merges.
            resolver = self._country_resolver
            country = (
                resolver.get_country(server)
                if resolver is not None
                else server.get("country")
            )
            return str(country or "").lower()

        def get_mods(server: dict[str, Any]) -> int:
            mod_ids = details_of(server).get("modIds", server.get("modIds", []))
            try:
                return len(mod_ids)
            except (ValueError, TypeError):
                return 0

        sort_key_map = {
            1: get_rank,
            2: get_name,
            3: get_players,
            4: get_country,
            5: get_address,
            6: get_mods,
        }

        return sort_key_map.get(column, lambda s: "")


class ServerListState:
    """Owns the server browser's list state and lazy-load bookkeeping.

    Single source of truth for the data the controller used to spread
    across ``_all_servers`` / ``_full_servers`` / ``_filtered_servers``
    and scalar flags. ``filtered_servers`` is meant to always be a
    subset of ``all_servers`` holding the *same* ``Server`` objects —
    never rebuilt copies — but the invariant is maintained by callers,
    not enforced here. Pure data class, no Qt dependencies.
    """

    def __init__(self) -> None:
        """Initialize an empty list state."""
        self.all_servers: list[Server] = []
        self.full_servers: list[Server] = []
        self.filtered_servers: list[Server] = []
        self.current_filters: dict[str, Any] = {}
        self.remaining_cached_servers: list[dict[str, Any]] = []
        self.has_loaded_all = False
        self.needs_sort = True

    @property
    def total_count(self) -> int:
        """Number of servers in the authoritative catalogue."""
        return len(self.all_servers)

    @property
    def filtered_count(self) -> int:
        """Number of servers in the displayed (filtered) list."""
        return len(self.filtered_servers)

    @property
    def is_empty(self) -> bool:
        """True when the catalogue holds no server."""
        return not self.all_servers

    def replace_catalogue(self, servers: Iterable[Server]) -> None:
        """Replace the whole catalogue (refresh path).

        ``all_servers``, the ``full_servers`` snapshot and the
        displayed ``filtered_servers`` all start from the new list, and
        the list is flagged as needing a sort before display.
        """
        self.all_servers = list(servers)
        self.full_servers = list(self.all_servers)
        self.filtered_servers = list(self.all_servers)
        self.needs_sort = True

    def append_batch(self, servers: Iterable[Server]) -> None:
        """Append a batch to the catalogue and refresh the snapshot.

        Used by progressive loads (cache pages, lazy loading): the
        ``full_servers`` snapshot is rebuilt from ``all_servers`` so it
        always mirrors the complete in-memory list.
        """
        self.all_servers.extend(servers)
        self.full_servers = list(self.all_servers)

    def set_filtered(self, servers: Iterable[Server]) -> None:
        """Replace the displayed (filtered) list."""
        self.filtered_servers = list(servers)

    def clear(self) -> None:
        """Reset lists, filters and lazy-load bookkeeping."""
        self.all_servers = []
        self.full_servers = []
        self.filtered_servers = []
        self.current_filters = {}
        self.remaining_cached_servers = []
        self.has_loaded_all = False
        self.needs_sort = True
