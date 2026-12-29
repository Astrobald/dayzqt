"""Server manager facade delegating to sub-managers for data, sorting/pagination, and mods."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any, TypeVar

from core.controllers.launcher_controller import ILauncherController
from core.interfaces.geolocation_interfaces import ICountryResolver, IGeolocationService
from core.interfaces.infrastructure_interfaces import (
    IPreferencesController,
    IServerManagerService,
)
from core.interfaces.mod_interfaces import IModMetadataProvider
from core.interfaces.server_interfaces import IServerSource
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.types.server import Server
from core.utils.safe_logging import get_safe_logger
from gui.server_browser.model.server_data_manager import ServerDataManager
from gui.server_browser.services.server_sorting_pagination_manager import (
    ServerSortingPaginationManager,
)

if TYPE_CHECKING:
    from core.interfaces.server_interfaces import (
        IAsyncA2SQueryService as A2SQueryService,
    )
    from gui.server_browser.server_filters_widget import ServerFiltersWidget

logger = get_safe_logger(__name__)

# Type alias for server data dictionary
ServerData = dict[str, Any]

_ServerDataT = TypeVar("_ServerDataT", bound=ServerData)


class ServerManager:
    """Thin facade: holds the data and sorting/pagination sub-managers.

    Construction cost: ~20 lines of wiring.  Each sub-manager owns its
    own state (pagination, timer, services) so that changing one
    aspect never risks touching another.
    """

    # Preference key constants (kept for callers that use them directly)
    PREF_SERVER_PAGE_SIZE = "server_page_size"
    PREF_SERVER_MAX_PAGES = "server_max_pages"
    PREF_SERVER_CACHE_ENABLED = "server_cache_enabled"
    PREF_SERVER_CACHE_TTL = "server_cache_ttl"
    PREF_USER_LATITUDE = "user_latitude"
    PREF_USER_LONGITUDE = "user_longitude"

    def __init__(
        self,
        # Services
        server_source: IServerSource,
        preferences_controller: IPreferencesController,
        launcher_controller: ILauncherController,
        a2s_query_service: A2SQueryService,
        mod_metadata_provider: IModMetadataProvider,
        steam_integration_service: ISteamIntegrationService,
        server_manager_service: IServerManagerService,
        ip_geolocation_service: IGeolocationService | None = None,
        country_resolver: ICountryResolver | None = None,
        # Configuration
        sortable_columns: list[int] | None = None,
        page_size: int = 20,
        lazy_load_batch_size: int = 20,
    ) -> None:
        """Initialize the ServerManager.

        ``country_resolver`` is propagated to the data and sorting
        sub-managers; it is ``None`` unless the caller provides it.
        """
        logger.info("ServerManager: constructing sub-managers …")

        self.country_resolver = country_resolver

        self._data = ServerDataManager(
            server_source=server_source,
            preferences_controller=preferences_controller,
            launcher_controller=launcher_controller,
            a2s_query_service=a2s_query_service,
            ip_geolocation_service=ip_geolocation_service,
            country_resolver=self.country_resolver,
        )

        self._sorting_pagination = ServerSortingPaginationManager(
            preferences_controller=preferences_controller,
            sortable_columns=sortable_columns,
            page_size=page_size,
            lazy_load_batch_size=lazy_load_batch_size,
            is_favorite=server_manager_service.is_favorite,
            country_resolver=self.country_resolver,
        )

        self.ip_geolocation_service = ip_geolocation_service
        self.mod_metadata_provider = mod_metadata_provider
        self.steam_integration_service = steam_integration_service
        self.server_manager_service = server_manager_service
        self.preferences_controller = preferences_controller
        # server_filters_widget: used by server_browser_controller country-list logic
        self._server_filters_widget: ServerFiltersWidget | None = None

        logger.info("ServerManager: sub-managers constructed")

    # CONFIGURATION

    @property
    def server_filters_widget(self) -> ServerFiltersWidget | None:
        """Return the filters widget used by the country/map list logic."""
        return self._server_filters_widget

    @server_filters_widget.setter
    def server_filters_widget(self, widget: ServerFiltersWidget | None) -> None:
        """Set the filters widget used by the country/map list logic."""
        self._server_filters_widget = widget

    @property
    def server_source(self) -> IServerSource:
        """Return the current server source (always from sub-managers)."""
        return self._data.server_source

    @server_source.setter
    def server_source(self, new_source: IServerSource) -> None:
        """Propagate a new server source to all sub-managers."""
        logger.info(
            "ServerManager: updating server source to %s",
            new_source.__class__.__name__,
        )
        self._data.server_source = new_source

    def __str__(self) -> str:
        """Return a debug representation of the server manager."""
        sp = self._sorting_pagination
        return (
            f"<ServerManager("
            f"page_size={sp.pagination_state.page_size}, "
            f"max_pages={sp._max_pages})>"
        )

    # DATA MANAGEMENT  (→ ServerDataManager)

    def load_servers_from_cache(self) -> list[Server]:
        """Load ALL servers from cache for initial display."""
        return self._data.load_servers_from_cache()

    def fetch_servers(
        self,
        force_refresh: bool,
        filters: dict[str, Any],
        progress_callback: Callable[[int], None] | None = None,
    ) -> list[Server]:
        """Fetch all servers from API with pagination."""
        sp = self._sorting_pagination
        return self._data.fetch_servers(
            force_refresh=force_refresh,
            filters=filters,
            max_pages=sp._max_pages,
            page_size=sp.pagination_state.page_size,
            progress_callback=progress_callback,
        )

    def refresh_server_data_if_needed(self, server: ServerData) -> ServerData:
        """Refresh server data from API if needed."""
        return self._data.refresh_server_data_if_needed(server)

    # SORTING  (→ ServerSortingPaginationManager)

    def sort_servers(
        self,
        servers: list[_ServerDataT],
        column: int = -1,
        ascending: bool = True,
    ) -> list[_ServerDataT]:
        """Sort servers by specified column."""
        return self._sorting_pagination.sort_servers(servers, column, ascending)

    def set_sort_column(self, column: int) -> None:
        """Set sort column and toggle direction if same column."""
        self._sorting_pagination.set_sort_column(column)

    def set_sort_state(self, column: int, ascending: bool) -> None:
        """Set sort column and direction explicitly (no toggle)."""
        self._sorting_pagination.set_sort_state(column, ascending)

    def get_current_sort_state(self) -> tuple[int, bool]:
        """Get current sort column and direction."""
        return self._sorting_pagination.get_current_sort_state()

    def is_sorting_enabled_for_column(self, column: int) -> bool:
        """Check if sorting is enabled for the specified column."""
        return self._sorting_pagination.is_sorting_enabled_for_column(column)

    # PAGINATION  (→ ServerSortingPaginationManager)

    def get_current_page(self) -> int:
        """Get current page number (0-based)."""
        return self._sorting_pagination.get_current_page()

    def set_current_page(self, page: int) -> None:
        """Set current page index without bounds checking."""
        self._sorting_pagination.set_current_page(page)

    def get_page_size(self) -> int:
        """Get the number of servers per page."""
        return self._sorting_pagination.get_page_size()

    def set_page_size(self, size: int) -> None:
        """Set page size and reset to the first page."""
        self._sorting_pagination.set_page_size(size)

    def get_total_pages(self, total_servers: int) -> int:
        """Calculate total pages for given server count."""
        return self._sorting_pagination.get_total_pages(total_servers)

    def can_go_previous(self) -> bool:
        """Check if can navigate to previous page."""
        return self._sorting_pagination.can_go_previous()

    def can_go_next(self, total_pages: int) -> bool:
        """Check if can navigate to next page."""
        return self._sorting_pagination.can_go_next(total_pages)

    def go_to_page(self, page: int, total_pages: int) -> None:
        """Navigate to specific page with bounds checking."""
        return self._sorting_pagination.go_to_page(page, total_pages)

    def get_page_servers(self, all_servers: list[_ServerDataT]) -> list[_ServerDataT]:
        """Get servers for current page."""
        return self._sorting_pagination.get_page_servers(all_servers)

    def get_page_info(self, total_pages: int) -> str:
        """Get formatted page information string."""
        return self._sorting_pagination.get_page_info(total_pages)

    # CACHING  (→ ServerSortingPaginationManager)

    def is_cache_enabled(self) -> bool:
        """Check if server caching is enabled."""
        return self._sorting_pagination.is_cache_enabled()

    def get_cache_ttl(self) -> int:
        """Get cache TTL in seconds."""
        return self._sorting_pagination.get_cache_ttl()

    # AUTO-REFRESH  (→ ServerSortingPaginationManager)

    def start_auto_refresh(self, interval_seconds: int) -> None:
        """Start automatic refresh with given interval."""
        self._sorting_pagination.start_auto_refresh(interval_seconds)

    def stop_auto_refresh(self) -> None:
        """Stop automatic refresh."""
        self._sorting_pagination.stop_auto_refresh()

    def is_auto_refresh_enabled(self) -> bool:
        """Check if auto refresh is currently enabled."""
        return self._sorting_pagination.is_auto_refresh_enabled()

    @property
    def refresh_requested(self) -> Any:
        """Signal emitted when auto-refresh timer fires."""
        return self._sorting_pagination.refresh_requested

    # DATA PROCESSING  (→ ServerSortingPaginationManager)

    def update_country_list(self, all_servers: Sequence[ServerData]) -> list[str]:
        """Extract and sort unique countries."""
        return self._sorting_pagination.update_country_list(all_servers)

    # LAZY LOADING  (→ ServerSortingPaginationManager)

    @staticmethod
    def should_load_more(current_loaded: int, estimated_needed: int) -> bool:
        """Check if we need to load more servers."""
        return ServerSortingPaginationManager.should_load_more(
            current_loaded, estimated_needed
        )

    def get_load_batch_size(self) -> int:
        """Get batch size for lazy loading."""
        return self._sorting_pagination.get_load_batch_size()
