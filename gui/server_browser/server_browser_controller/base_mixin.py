"""Shared base for ServerBrowserController mixins.

Declares the instance attributes that mixins rely on, so static
type checkers (mypy/pyright) can resolve attribute access on ``self``.

Data attributes are typed with their concrete types. Cross-mixin
callable attributes use ``Callable`` instead of ``Any`` so type
checkers know they are callable.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from gui.server_browser.server_list_state import ServerListState

if TYPE_CHECKING:
    from PyQt6.QtCore import QThreadPool

    from core.interfaces.infrastructure_interfaces import (
        IPreferencesController,
        IServerManagerService,
    )
    from core.interfaces.mod_interfaces import IModBusinessLogicService
    from core.interfaces.server_interfaces import (
        IBattleMetricsAPIClientAsync,
        IModListApiService,
        IRecentVisitsStore,
        IServerFilterService,
        IServerSource,
    )
    from core.services.cache.servers_cache_service import ServersCacheService
    from core.types.server import Server
    from core.utils.thread_safe_flag import ThreadSafeFlag
    from gui.server_browser.components.favorites_manager import FavoritesManager
    from gui.server_browser.components.geolocation_manager import (
        GeolocationManager,
    )
    from gui.server_browser.components.pagination_manager import (
        PaginationManager,
    )
    from gui.server_browser.components.server_filter_applier import (
        ServerFilterApplier,
    )
    from gui.server_browser.components.server_loader import ServerLoader
    from gui.server_browser.components.source_switcher import SourceSwitcher
    from gui.server_browser.server_browser_controller.signals import (
        ControllerSignals,
    )
    from gui.server_browser.server_manager import ServerManager


__all__ = ["ServerBrowserControllerBase"]


class ServerBrowserControllerBase:
    """Base declaring shared attributes for all mixins."""

    # Injected dependencies
    server_source: IServerSource
    preferences_controller: IPreferencesController
    server_manager_service: IServerManagerService
    server_manager: ServerManager
    _mod_list_api_service: IModListApiService | None
    _battlemetrics_api_client: IBattleMetricsAPIClientAsync | None
    _cache_service: ServersCacheService | None
    _mod_business_logic_service: IModBusinessLogicService | None
    _recent_visits_store: IRecentVisitsStore | None

    # Thread pools (globalInstance() may return None per type stubs)
    threadpool: QThreadPool | None
    geolocation_threadpool: QThreadPool | None

    # Geolocation state
    _geolocation_cancelled: bool
    _geolocation_in_progress: bool
    _geolocation_page: int

    # Data state — the four list/filter fields are owned by
    # ``_list_state`` (ServerListState); the properties below delegate
    # so in-place mutations and reassignments keep working unchanged.
    _list_state: ServerListState
    _is_refreshing_flag: ThreadSafeFlag
    _pending_refresh: tuple[bool, bool] | None
    _favorites_refreshed: bool
    _favorites_bulk_update: bool
    _favorites_refresh_in_progress: bool
    _bm_blocked_notified: bool

    def _get_list_state(self) -> ServerListState:
        """Return the list state, creating it lazily if needed.

        Tests that build the controller via ``__new__`` bypass
        ``__init__``; the lazy fallback keeps attribute access working.
        """
        state = getattr(self, "_list_state", None)
        if not isinstance(state, ServerListState):
            state = ServerListState()
            self._list_state = state
        return state

    @property
    def _all_servers(self) -> list[Server]:
        """Authoritative server catalogue (delegated to ``_list_state``)."""
        return self._get_list_state().all_servers

    @_all_servers.setter
    def _all_servers(self, servers: list[Server]) -> None:
        self._get_list_state().all_servers = servers

    @property
    def _full_servers(self) -> list[Server]:
        """Pre-favorites snapshot of the catalogue."""
        return self._get_list_state().full_servers

    @_full_servers.setter
    def _full_servers(self, servers: list[Server]) -> None:
        self._get_list_state().full_servers = servers

    @property
    def _filtered_servers(self) -> list[Server]:
        """Displayed (filtered) server list."""
        return self._get_list_state().filtered_servers

    @_filtered_servers.setter
    def _filtered_servers(self, servers: list[Server]) -> None:
        self._get_list_state().filtered_servers = servers

    @property
    def _current_filters(self) -> dict[str, Any]:
        """Active filter set."""
        return self._get_list_state().current_filters

    @_current_filters.setter
    def _current_filters(self, filters: dict[str, Any]) -> None:
        self._get_list_state().current_filters = filters

    # Lazy-load bookkeeping — also owned by ``_list_state``.
    @property
    def _remaining_cached_servers(self) -> list[dict[str, Any]]:
        """Cached servers not yet displayed (progressive loading)."""
        return self._get_list_state().remaining_cached_servers

    @_remaining_cached_servers.setter
    def _remaining_cached_servers(self, servers: list[dict[str, Any]]) -> None:
        self._get_list_state().remaining_cached_servers = servers

    @property
    def _has_loaded_all(self) -> bool:
        """True once every cached server has been displayed."""
        return self._get_list_state().has_loaded_all

    @_has_loaded_all.setter
    def _has_loaded_all(self, value: bool) -> None:
        self._get_list_state().has_loaded_all = value

    # Sorting state — owned by the ServerSorter via ServerManager;
    # these properties delegate so there is a single source of truth.
    @property
    def _needs_sort(self) -> bool:
        """True when the catalogue must be re-sorted before filtering."""
        return self._get_list_state().needs_sort

    @_needs_sort.setter
    def _needs_sort(self, value: bool) -> None:
        self._get_list_state().needs_sort = value

    @property
    def _sort_column(self) -> int:
        """Current sort column."""
        return self.server_manager.get_current_sort_state()[0]

    @_sort_column.setter
    def _sort_column(self, column: int) -> None:
        self.server_manager.set_sort_state(column, self._sort_ascending)

    @property
    def _sort_ascending(self) -> bool:
        """Current sort direction."""
        return self.server_manager.get_current_sort_state()[1]

    @_sort_ascending.setter
    def _sort_ascending(self, ascending: bool) -> None:
        self.server_manager.set_sort_state(self._sort_column, ascending)

    # Pagination state — page index and size owned by PaginationState
    # via ServerManager; displayed-page slicing clamps at call sites.
    @property
    def _current_page(self) -> int:
        """Current page index (0-based)."""
        return self.server_manager.get_current_page()

    @_current_page.setter
    def _current_page(self, page: int) -> None:
        self.server_manager.set_current_page(page)

    @property
    def _page_size(self) -> int:
        """Number of servers per page."""
        return self.server_manager.get_page_size()

    @_page_size.setter
    def _page_size(self, size: int) -> None:
        self.server_manager.set_page_size(size)

    # Component delegates
    signals: ControllerSignals
    server_filter_service: IServerFilterService
    _server_loader: ServerLoader
    _filter_applier: ServerFilterApplier
    _pagination: PaginationManager
    _geolocation_manager: GeolocationManager
    _favorites_manager: FavoritesManager
    _source_switcher: SourceSwitcher
