"""Server Browser Controller — coordinates server browsing operations."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QThreadPool

from core.config.default_config import DefaultConfig
from core.i18n import _
from core.interfaces.geolocation_interfaces import IGeolocationService
from core.interfaces.infrastructure_interfaces import (
    IAsyncRuntime,
    IPreferencesController,
    IServerManagerService,
)
from core.interfaces.mod_interfaces import IModBusinessLogicService
from core.interfaces.server_interfaces import (
    IAsyncA2SQueryService,
    IBattleMetricsAPIClientAsync,
    IModListApiService,
    IServerFilterService,
    IServerSource,
)
from core.types.server_filters import ServerFilters
from core.utils.safe_logging import get_safe_logger
from core.utils.server_identity import server_identity_id
from core.utils.thread_safe_flag import ThreadSafeFlag
from gui.server_browser.components.a2s_info_prober import A2SInfoProber
from gui.server_browser.components.favorites_manager import FavoritesManager
from gui.server_browser.components.geolocation_manager import GeolocationManager
from gui.server_browser.components.pagination_manager import PaginationManager
from gui.server_browser.components.server_filter_applier import ServerFilterApplier
from gui.server_browser.components.server_loader import ServerLoader
from gui.server_browser.components.source_switcher import SourceSwitcher
from gui.server_browser.server_browser_controller.base_mixin import (
    ServerBrowserControllerBase,
)
from gui.server_browser.server_browser_controller.interfaces import (
    IServerBrowserController,
)
from gui.server_browser.server_browser_controller.signals import ControllerSignals
from gui.server_browser.server_list_state import ServerListState
from gui.server_browser.server_manager import ServerManager

if TYPE_CHECKING:
    from core.interfaces.server_interfaces import IRecentVisitsStore
    from core.services.cache.servers_cache_service import ServersCacheService

logger = get_safe_logger(__name__)


__all__ = ["ServerBrowserController"]


class ServerBrowserController(IServerBrowserController, ServerBrowserControllerBase):
    """Coordinates server browsing: loading, filtering, sorting, pagination, auto-refresh, favorites, and geolocation."""

    _RECENT_FILTER_CAP = 50

    def __init__(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        server_source: IServerSource,
        preferences_controller: IPreferencesController,
        server_manager_service: IServerManagerService,
        server_manager: ServerManager,
        server_filter_service: IServerFilterService,
        mod_list_api_service: IModListApiService | None = None,
        battlemetrics_api_client: IBattleMetricsAPIClientAsync | None = None,
        cache_service: ServersCacheService | None = None,
        mod_business_logic_service: IModBusinessLogicService | None = None,
        recent_visits_store: IRecentVisitsStore | None = None,
        a2s_query_service: IAsyncA2SQueryService | None = None,
        async_runtime: IAsyncRuntime | None = None,
    ):
        """Initialize the ServerBrowserController."""
        self.server_source = server_source
        self._async_runtime = async_runtime
        self.preferences_controller = preferences_controller
        self.server_manager_service = server_manager_service
        self.server_manager = server_manager
        self._mod_list_api_service = mod_list_api_service
        self._battlemetrics_api_client = battlemetrics_api_client
        self._cache_service = cache_service
        self._mod_business_logic_service = mod_business_logic_service
        self._recent_visits_store = recent_visits_store
        self._a2s_info_prober = (
            A2SInfoProber(a2s_query_service, async_runtime=async_runtime)
            if a2s_query_service is not None
            else None
        )

        self.threadpool = QThreadPool.globalInstance()
        self.geolocation_threadpool = QThreadPool.globalInstance()
        # Note: Using global instance for geolocation too
        # mypy: Global instance is never None in practice
        self._geolocation_cancelled = False
        self._geolocation_in_progress = False
        self._geolocation_page = -1

        # Initialize data state — the server lists, active filters and
        # lazy-load flags live in _list_state; the _all_servers/
        # _full_servers/_filtered_servers/_current_filters/
        # _remaining_cached_servers/_has_loaded_all/_needs_sort
        # properties delegate to it.
        self._list_state = ServerListState()
        self._is_refreshing_flag = ThreadSafeFlag()
        self._pending_refresh: tuple[bool, bool] | None = None
        self._favorites_refreshed = False
        self._favorites_bulk_update = False
        self._favorites_refresh_in_progress = False
        self._bm_blocked_notified = False

        self._init_sorting_state()

        # Initialize pagination state
        self._page_size = 50  # Default, will be updated
        self._current_page = 0
        self._init_pagination_state()

        # Initialize Qt signals
        self.signals = ControllerSignals()

        if self._a2s_info_prober is not None:
            self._a2s_info_prober.server_info_updated.connect(
                self.signals.server_info_updated.emit
            )

        self.server_filter_service = server_filter_service

        # Connect realtime favorite signals — the service delegates to the
        # favorites store, which may or may not expose Qt signals.
        favorite_added = getattr(self.server_manager_service, "favorite_added", None)
        favorite_removed = getattr(
            self.server_manager_service, "favorite_removed", None
        )
        if favorite_added is not None:
            favorite_added.connect(self._on_favorite_added)
        if favorite_removed is not None:
            favorite_removed.connect(self._on_favorite_removed)

        # Initialize component delegates
        self._server_loader = ServerLoader(self)
        self._filter_applier = ServerFilterApplier(self)
        self._pagination = PaginationManager(self)
        self._geolocation_manager = GeolocationManager(self)
        self._favorites_manager = FavoritesManager(self)
        self._source_switcher = SourceSwitcher(self)

    @property
    def _is_refreshing(self) -> bool:
        """Get the refreshing flag (thread-safe, AP #9)."""
        return bool(self._is_refreshing_flag.value)

    @_is_refreshing.setter
    def _is_refreshing(self, value: bool) -> None:
        """Set the refreshing flag (thread-safe)."""
        self._is_refreshing_flag.value = value

    def _init_data_state(self) -> None:
        """Initialize data state variables."""
        # Data state is now initialized in __init__

    def _init_sorting_state(self) -> None:
        """Initialize sorting state (default: Rank ascending)."""
        self._sort_column = 1
        self._sort_ascending = True

    def _init_pagination_state(self) -> None:
        """Initialize pagination state."""
        # Pagination state - Use the same page size as API requests for consistency
        # Note: _current_page is already initialized in __init__
        self._page_size = self.preferences_controller.get(
            "server_page_size", DefaultConfig.SERVER_PAGE_SIZE
        )

    def cleanup(self) -> None:
        """Clean up resources, like stopping background threads."""
        logger.info("Cleaning up ServerBrowserController resources...")
        self._geolocation_cancelled = True
        if self.geolocation_threadpool is not None:
            self.geolocation_threadpool.waitForDone()
        logger.info("Geolocation thread pool finished.")

        # Clean up WorkerSignals to prevent RuntimeError
        try:
            from gui.common.background_worker import SignalManager

            signal_manager = SignalManager()
            signal_manager.cleanup()
            logger.info("Cleaned up WorkerSignals instances.")
        except (AttributeError, RuntimeError, OSError, ValueError, TypeError) as e:
            logger.warning(f"Error cleaning up WorkerSignals: {e}")

        # Detach favorite-change subscriptions so deliveries stop here
        # instead of relying on receiver pruning alone.
        for signal_name, slot in (
            ("favorite_added", self._on_favorite_added),
            ("favorite_removed", self._on_favorite_removed),
        ):
            signal = getattr(self.server_manager_service, signal_name, None)
            disconnect = getattr(signal, "disconnect", None)
            if callable(disconnect):
                try:
                    disconnect(slot)
                except (AttributeError, RuntimeError, TypeError) as e:
                    logger.warning(f"Error disconnecting {signal_name}: {e}")

    def load_servers_from_cache(self, limit: int | None = None) -> None:
        """Load servers from cache for initial display with optional limit for lazy loading."""
        self._server_loader.load_from_cache(limit=limit)

    def _load_servers_from_sources(self) -> list[dict[str, Any]]:
        """Load servers from available sources with progressive loading."""
        return list(self._server_loader._load_from_sources())

    def _process_and_load_servers(
        self, servers: Sequence[dict[str, Any]], cache_type: str
    ) -> None:
        """Process cached servers and load them into the UI."""
        self._server_loader._process_and_load_servers(servers, cache_type)

    def _handle_cache_load_result(self, cache_loaded: bool) -> None:
        """Handle the result of cache loading."""
        if cache_loaded:
            self._on_load_finished()
            self.apply_filters(self._current_filters)
            self._update_ui()
            self.refresh_favorite_servers_async()
            # Note: Background API update is already scheduled in _load_servers_from_sources()
        else:
            # Path B: Cache was empty or disabled.
            # Trigger ONE full background refresh. Favorites will be identified from this data
            # in the _on_refresh_success -> _on_load_finished callback chain.
            # Use force_refresh=False to allow caching during initial load for performance
            logger.info("Cache is empty. Starting a full background refresh.")
            self.refresh_servers(force_refresh=False)

    def _schedule_background_api_update(self) -> None:
        """Schedule background update from API to refresh cached data."""
        self._server_loader._schedule_background_api_update()

    def _is_offline_mode(self) -> bool:
        """Check if offline mode is enabled."""
        return bool(self._server_loader._is_offline_mode())

    def refresh_servers(
        self, force_refresh: bool, is_auto_refresh: bool = False
    ) -> None:
        """Refresh server list from API."""
        self._server_loader.refresh(force_refresh, is_auto_refresh)

    def navigate_page(self, direction: str) -> None:
        """Navigate to next/previous page."""
        self._pagination.navigate(direction)

    def get_current_page_servers(self) -> list[dict[str, Any]]:
        """Get servers for current page."""
        return list(self._pagination.get_current_page_servers())

    def get_page_info(self) -> str:
        """Get current page information."""
        return str(self._pagination.get_page_info())

    def toggle_auto_refresh(self, enabled: bool) -> None:
        """Enable/disable auto refresh."""
        if enabled:
            interval_seconds = self.preferences_controller.get(
                "auto_refresh_interval", 60
            )
            self.server_manager.start_auto_refresh(interval_seconds)
        else:
            self.server_manager.stop_auto_refresh()

    def _on_load_finished(self) -> None:
        """Handle load finished."""
        self._update_map_list()
        if self._all_servers:
            self._sort_servers()

        # Note: Filters are applied by the caller (_on_refresh_success)
        # to avoid duplicate filtering operations

    def get_filtered_servers_count(self) -> int:
        """Get the count of filtered servers."""
        return len(self._filtered_servers)

    def get_total_servers_count(self) -> int:
        """Get the total count of all servers."""
        return len(self._all_servers)

    def get_current_page_number(self) -> int:
        """Get the current page number."""
        return self._current_page

    def get_page_size(self) -> int:
        """Get the number of servers per page."""
        return self.server_manager.get_page_size()

    def get_current_sort_state(self) -> tuple[int, bool]:
        """Get current sort column and direction."""
        return self.server_manager.get_current_sort_state()

    def _update_ui(self) -> None:
        """Update UI through Qt signals."""
        servers = self.get_current_page_servers()
        self.signals.servers_updated.emit(servers)

        page_info = self.get_page_info()
        self.signals.page_info_updated.emit(page_info)

        total = len(self._all_servers)
        shown = len(self._filtered_servers)
        status = (
            _("Currently showing {} of {} servers").format(shown, total)
            if shown != total
            else _("Currently showing {} servers").format(total)
        )
        self.signals.status_updated.emit(status)

        self._schedule_a2s_probe(servers)

    def _schedule_a2s_probe(self, servers: list[dict[str, Any]]) -> None:
        """Schedule a background A2S_INFO probe for the visible page."""
        prober = self._a2s_info_prober
        if prober is None or self._is_offline_mode():
            return
        prober.probe_servers(servers)

    # -- sorting & filtering ------------------------------------------

    def record_recent_visit(self, server: dict[str, Any]) -> None:
        """Record a viewed server in the recent-visits store (no-op if absent)."""
        if self._recent_visits_store is None:
            return
        identity = server_identity_id(server)
        if not identity:
            return

        def _to_int(value: Any) -> int | None:
            try:
                return int(value)
            except (TypeError, ValueError):
                return None

        self._recent_visits_store.record_visit(
            identity,
            name=str(server.get("name") or ""),
            map_name=str(server.get("map") or ""),
            players=_to_int(server.get("players")),
            max_players=_to_int(
                server.get("maxPlayers")
                if server.get("maxPlayers") is not None
                else server.get("max_players")
            ),
            ping=_to_int(server.get("ping")),
        )

    def recent_server_ids(self) -> list[str]:
        """Return recently viewed server identities, most recent first."""
        if self._recent_visits_store is None:
            return []
        return self._recent_visits_store.list_recent_ids()[: self._RECENT_FILTER_CAP]

    def apply_filters(self, filters: dict[str, Any] | ServerFilters) -> None:
        """Apply filters to server list."""
        self._filter_applier.apply(ServerFilters.coerce(filters))

    def _prepare_filters(self, filters: dict[str, Any]) -> dict[str, Any]:
        """Prepare filters and ensure favorites are included."""
        return dict(self._filter_applier._prepare(filters))

    def _apply_server_filters(self, clean_filters: dict[str, Any]) -> None:
        """Apply filters to server list using ServerFilterService."""
        self._filter_applier._apply(clean_filters)

    def _post_process_filtered_servers(self) -> None:
        """Post-process filtered servers with ranking and pagination."""
        self._filter_applier._post_process()

    def _log_favorites_filter_info(self, filters: dict[str, Any]) -> None:
        """Log debug information for favorites_only filter."""
        self._filter_applier._log_info(filters)

    def sort_servers(self, column: int) -> None:
        """Sort servers by column."""
        if not self.server_manager.is_sorting_enabled_for_column(column):
            return

        self.server_manager.set_sort_column(column)
        self._sort_servers()
        self.apply_filters(self._current_filters)
        self._update_ui()

    def _sort_servers(self) -> None:
        """Sort the _all_servers list using a stable, two-pass sort."""
        if self._all_servers:
            self._assign_house_ranks()
            self.server_filter_service.invalidate_cache()
            self._all_servers = self.server_manager.sort_servers(
                self._all_servers, self._sort_column, self._sort_ascending
            )
        self._needs_sort = False

    def _assign_house_ranks(
        self, servers: Iterable[dict[str, Any]] | None = None
    ) -> None:
        """Assign a locally computed rank for sources without an API rank."""
        self._filter_applier.assign_house_ranks(servers)

    # -- page load -----------------------------------------------------

    def _on_page_loaded(self, servers_page: Sequence[dict[str, Any]]) -> None:
        """Handle page loaded from API."""
        self._server_loader.on_page_loaded(servers_page)

    @staticmethod
    def _process_server_ranks(servers_page: list[dict[str, Any]]) -> None:
        """Map the API-provided rank to api_rank."""
        ServerLoader._process_server_ranks(servers_page)

    @staticmethod
    def _create_new_server_lookups(
        servers_page: list[dict[str, Any]],
    ) -> tuple[set[str], set[str]]:
        """Create lookup sets for new server IDs and IP:Port combinations."""
        return ServerLoader._create_new_server_lookups(servers_page)

    def _remove_duplicate_favorites(
        self, new_server_ids: set[str], new_server_ip_ports: set[str]
    ) -> None:
        """Remove existing favorites that match new servers to prevent duplicates."""
        self._server_loader._remove_duplicate_favorites(
            new_server_ids, new_server_ip_ports
        )

    @staticmethod
    def _is_duplicate_favorite(
        server: dict[str, Any],
        new_server_ids: set[str],
        new_server_ip_ports: set[str],
    ) -> bool:
        """Check if a server is a duplicate favorite that should be removed."""
        return ServerLoader._is_duplicate_favorite(
            server, new_server_ids, new_server_ip_ports
        )

    def _add_servers_to_list(self, servers_page: Sequence[dict[str, Any]]) -> None:
        """Add new servers to the server list with thread-safe copies."""
        self._server_loader._add_servers_to_list(servers_page)

    def _update_country_list(self) -> None:
        """Update the country list in the filters widget."""
        self._filter_applier.update_country_list()

    def _update_map_list(self) -> None:
        """Refresh the map filter options from the loaded servers."""
        self._filter_applier.update_map_list()

    def _ensure_favorites_are_included(self) -> None:
        """Ensure all favorite servers are included in the server list."""
        self._favorites_manager.ensure_included()

    def _ensure_country_list_populated(self) -> None:
        """Ensure country list is populated even if no servers are loaded."""
        self._filter_applier.ensure_country_list_populated()

    @staticmethod
    def _get_default_country_list(geo_service: IGeolocationService | None) -> list[str]:
        """Get default list of countries from the IP geolocation service."""
        return ServerFilterApplier.get_default_country_list(geo_service)

    # -- refresh --------------------------------------------------------

    @staticmethod
    def _catalogue_key(server: dict[str, Any]) -> str | None:
        """Stable identity for catalogue dedup: ip:port, else id."""
        return ServerLoader._catalogue_key(server)

    def _merge_fresh_into_catalogue(
        self, fresh_servers: Sequence[dict[str, Any]]
    ) -> Sequence[dict[str, Any]]:
        """Merge freshly fetched servers into the cached catalogue."""
        return self._server_loader._merge_fresh_into_catalogue(fresh_servers)

    def _on_refresh_progress_update(self, progress: int) -> None:
        """Handle progress updates from worker."""
        self._server_loader.on_refresh_progress(progress)

    def _on_refresh_success(self, fresh_servers: Sequence[dict[str, Any]]) -> None:
        """Handle successful server refresh."""
        self._server_loader.on_refresh_success(fresh_servers)

    def _sort_and_filter_servers(
        self,
        servers: Sequence[dict[str, Any]],
        filters: dict[str, Any],
        **kwargs: Any,
    ) -> list[dict[str, Any]]:
        """Run sort + filter computation on a background thread."""
        return self._filter_applier.sort_and_filter_servers(servers, filters, **kwargs)

    @staticmethod
    def _favorite_dedup_key(server: dict[str, Any]) -> str:
        """Return a stable dedup key (ip:port, falling back to id)."""
        return ServerFilterApplier.favorite_dedup_key(server)

    def _merge_pinned_favorites(
        self,
        sorted_servers: list[dict[str, Any]],
        filtered: list[dict[str, Any]],
        filters: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Pin favorite servers at the top of a filtered result."""
        return self._filter_applier.merge_pinned_favorites(
            sorted_servers, filtered, filters
        )

    def _on_sort_filter_done(self, filtered: list[dict[str, Any]] | None) -> None:
        """Apply sort/filter result on the main thread and refresh UI."""
        self._server_loader.on_sort_filter_done(filtered)

    def _on_refresh_error(self, error_tuple: tuple[type, BaseException, Any]) -> None:
        """Handle error during server refresh."""
        self._server_loader.on_refresh_error(error_tuple)

    def _on_cache_load_result(self, cached_servers: list[Any]) -> None:
        """Handle cache load result from background worker on main thread."""
        self._server_loader.on_cache_load_result(cached_servers)

    def _on_cache_load_error(
        self, error_tuple: tuple[type, BaseException, Any], original_error: Any
    ) -> None:
        """Handle cache load error from background worker."""
        self._server_loader.on_cache_load_error(error_tuple, original_error)

    # -- geolocation ----------------------------------------------------

    def _start_geolocation_for_page(self) -> None:
        """Start geolocation processing for the current page range."""
        self._geolocation_manager.start_for_page()

    def _start_geolocation_for_page_internal(self) -> None:
        """Start geolocation processing for the current page range."""
        self._geolocation_manager.start_for_page()

    def _start_geolocation_batch_internal(self) -> None:
        """Start bulk geolocation for all loaded servers needing a country."""
        self._geolocation_manager.start_bulk()

    def _collect_servers_missing_country(self) -> list[dict[str, Any]]:
        """Return deduplicated servers lacking a resolved country."""
        return self._geolocation_manager.collect_servers_missing_country()

    def _on_geolocation_finished(self) -> None:
        """Handle geolocation task completion."""
        self._geolocation_manager.on_finished()

    def _process_geolocation_batch(self, **kwargs: Any) -> None:
        """Process geolocation for a batch of servers."""
        self._geolocation_manager.process_batch(**kwargs)

    # -- favorites ------------------------------------------------------

    def _on_favorite_added(self, server_id: str, server: dict[str, Any]) -> None:
        """Handle realtime favorite added event."""
        self._favorites_manager.handle_added(server_id, server)
        # Invalidate the filter applier's favorite ID cache
        self._filter_applier.invalidate_favorite_cache()

    def _on_favorite_removed(self, server_id: str) -> None:
        """Handle realtime favorite removed event."""
        self._favorites_manager.handle_removed(server_id)
        # Invalidate the filter applier's favorite ID cache
        self._filter_applier.invalidate_favorite_cache()

    def refresh_favorite_servers_async(self) -> None:
        """Asynchronously refresh favorite servers data from API.

        Skipped while another favorite refresh is in flight or when the
        application is in offline mode (no server source reachable).
        """
        if self._favorites_refresh_in_progress or self._is_offline_mode():
            return
        self._favorites_refresh_in_progress = True
        self._favorites_manager.refresh_async()

    def _on_favorite_refresh_error(self, error: str) -> None:
        """Handle a favorite refresh worker failure."""
        self._favorites_manager.handle_refresh_error(error)

    def _delayed_refresh_favorites(self) -> None:
        """Delayed refresh of favorites, checking if already refreshed."""
        if not self._favorites_refreshed:
            self.refresh_favorite_servers_async()

    def _on_favorite_servers_refreshed(
        self, result: tuple[list[dict[str, Any]], bool]
    ) -> None:
        """Handle the result of the favorite servers refresh worker."""
        self._favorites_manager.handle_refresh_result(result)

    def _mark_stale_favorites(self, unresolved_keys: set[str]) -> bool:
        """Flag favorite entries that could not be resolved by the source."""
        return self._favorites_manager._mark_stale_favorites(unresolved_keys)

    # -- source switching & cache cleanup -------------------------------

    def update_server_source(self, server_source: IServerSource) -> None:
        """Update the server source, apply correct sort defaults, and refresh data."""
        self._source_switcher.switch(server_source)

    def _cleanup_unused_server_caches(self, active_source: IServerSource) -> None:
        """Clean up cache files for unused server sources."""
        self._server_loader.cleanup_unused_caches(active_source)

    def _get_cache_service(self) -> ServersCacheService | None:
        """Get cache service from injected dependency."""
        return self._server_loader.get_cache_service()

    def _get_domains_to_clear(self) -> set[str]:
        """Determine which cache domains should be cleared."""
        return self._server_loader.get_domains_to_clear()

    @staticmethod
    def _clear_unused_domains(cache_service: Any, domains_to_clear: set[str]) -> None:
        """Clear unused cache domains using targeted deletion per ServersCacheService key."""
        ServerLoader._clear_unused_domains(cache_service, domains_to_clear)
