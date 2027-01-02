"""UI/controller dispatch for server loading results."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any, Protocol, cast

from PyQt6.QtCore import Qt, QTimer

from core.i18n import _
from core.types.server import Server
from core.utils.safe_logging import get_safe_logger, sanitize_error_message
from gui.common.dialog_factory import DialogFactory
from gui.common.gui_thread_safe import single_shot
from gui.server_browser.services.server_catalogue_merger import ServerCatalogueMerger

if TYPE_CHECKING:
    from core.interfaces.infrastructure_interfaces import (
        IPreferencesController,
        IServerManagerService,
    )
    from core.interfaces.server_interfaces import (
        IBattleMetricsAPIClientAsync,
        IServerFilterService,
        IServerSource,
    )
    from core.services.cache.servers_cache_service import ServersCacheService
    from gui.server_browser.controller.signals import ControllerSignals
    from gui.server_browser.model.server_manager import ServerManager
    from gui.server_browser.services.server_filter_applier import ServerFilterApplier

logger = get_safe_logger(__name__)


class _DispatchController(Protocol):
    """Controller surface driven by :class:`ServerDispatchService`."""

    _all_servers: list[Server]
    _full_servers: list[Server]
    _filtered_servers: list[Server]
    _remaining_cached_servers: list[dict[str, Any]]
    _current_filters: dict[str, Any]
    _page_size: int
    _sort_column: int
    _sort_ascending: bool
    _needs_sort: bool
    _has_loaded_all: bool
    _bm_blocked_notified: bool
    _cache_service: ServersCacheService | None
    _battlemetrics_api_client: IBattleMetricsAPIClientAsync | None
    _filter_applier: ServerFilterApplier
    preferences_controller: IPreferencesController
    server_manager: ServerManager
    server_manager_service: IServerManagerService
    server_filter_service: IServerFilterService
    server_source: IServerSource
    signals: ControllerSignals
    threadpool: Any

    def apply_filters(self, filters: dict[str, Any]) -> None: ...

    def _update_ui(self) -> None: ...

    def _on_load_finished(self) -> None: ...

    def _assign_house_ranks(self, servers: Any = None) -> None: ...

    def _delayed_refresh_favorites(self) -> None: ...

    def _start_geolocation_batch_internal(self) -> None: ...

    def _update_country_list(self) -> None: ...
    def _update_map_list(self) -> None: ...

    def _sort_and_filter_servers(
        self, servers: Sequence[dict[str, Any]], filters: dict[str, Any], **kwargs: Any
    ) -> list[dict[str, Any]]: ...

    def _on_page_loaded(self, servers_page: Sequence[dict[str, Any]]) -> None: ...

    def _on_cache_load_error(
        self, error_tuple: tuple[type, BaseException, Any], original_error: Any
    ) -> None: ...


class ServerDispatchService:
    """Applies loader results to the controller state and UI."""

    _FILTER_LIST_DEBOUNCE_MS = 400

    def __init__(
        self,
        *,
        controller: _DispatchController,
        get_refresh_seq: Callable[[], int],
        complete_refresh: Callable[[], None],
        create_worker: Callable[..., Any],
        load_page: Callable[[Sequence[dict[str, Any]]], None],
        apply_sort_result: Callable[[list[dict[str, Any]] | None], None],
        apply_cache_result: Callable[[list[Any]], None],
    ) -> None:
        """Initialize the dispatcher with its controller and loader callbacks."""
        self._controller = controller
        self._get_refresh_seq = get_refresh_seq
        self._complete_refresh = complete_refresh
        self._create_worker = create_worker
        self._load_page = load_page
        self._apply_sort_result = apply_sort_result
        self._apply_cache_result = apply_cache_result
        self._filter_list_timer: QTimer | None = None

    def process_and_load_servers(
        self, servers: Sequence[dict[str, Any]], cache_type: str
    ) -> None:
        """Process cached servers and load them into the UI."""
        controller = self._controller
        server_manager = getattr(controller, "server_manager", None)
        geo_service = getattr(server_manager, "ip_geolocation_service", None)
        country_resolver = getattr(server_manager, "country_resolver", None)
        if geo_service is not None and country_resolver is not None:
            processed_servers = []
            for server in servers:
                processed_server = Server(geo_service.process_server_data(server))
                country_resolver.set_country(
                    processed_server, processed_server.get("country")
                )
                processed_servers.append(processed_server)
        else:
            processed_servers = [Server(server) for server in servers]

        controller._on_page_loaded(processed_servers)
        logger.info(f"Loaded {len(servers)} servers from {cache_type}")

    # -- page load ----------------------------------------------------

    def on_page_loaded(self, servers_page: Sequence[dict[str, Any]]) -> None:
        """Handle a page of servers loaded into the list."""
        ServerCatalogueMerger.process_server_ranks(servers_page)
        new_server_ids, new_server_ip_ports = (
            ServerCatalogueMerger.create_new_server_lookups(servers_page)
        )
        self._remove_duplicate_favorites(new_server_ids, new_server_ip_ports)
        self._add_servers_to_list(servers_page)
        # Country/map lists are derived from the whole catalogue: rebuilding
        # them per page would be O(pages x servers), so debounce them.
        self._schedule_filter_list_refresh()

    def _schedule_filter_list_refresh(self) -> None:
        """Coalesce per-page country/map list rebuilds into one."""
        timer = self._filter_list_timer
        if timer is None:
            timer = QTimer(self._controller.signals)
            timer.setSingleShot(True)
            timer.timeout.connect(self._refresh_filter_lists)
            self._filter_list_timer = timer
        timer.start(self._FILTER_LIST_DEBOUNCE_MS)

    def _refresh_filter_lists(self) -> None:
        """Rebuild the country and map filter dropdowns."""
        self._controller._update_country_list()
        self._controller._update_map_list()

    def _remove_duplicate_favorites(
        self, new_server_ids: set[str], new_server_ip_ports: set[str]
    ) -> None:
        """Remove existing favorites that match new servers to prevent duplicates."""
        controller = self._controller
        if not controller._all_servers:
            return
        if not controller.server_manager_service.get_favorite_server_ids():
            return

        kept, removed = ServerCatalogueMerger.remove_duplicate_favorites(
            controller._all_servers, new_server_ids, new_server_ip_ports
        )
        if not removed:
            return
        controller.server_filter_service.invalidate_cache()
        controller._all_servers = cast(list[Server], kept)

    def _add_servers_to_list(self, servers_page: Sequence[dict[str, Any]]) -> None:
        """Add new servers to the server list with thread-safe copies."""
        controller = self._controller
        safe_servers_page = [
            s.copy() if isinstance(s, Server) else Server(s) for s in servers_page
        ]
        controller._all_servers.extend(safe_servers_page)
        controller.server_filter_service.invalidate_cache()

    # -- refresh result handling -------------------------------------

    def merge_fresh_into_catalogue(
        self, fresh_servers: Sequence[dict[str, Any]]
    ) -> Sequence[dict[str, Any]]:
        """Merge freshly fetched servers into the cached catalogue."""
        controller = self._controller
        return ServerCatalogueMerger.merge_fresh_into_catalogue(
            fresh_servers,
            cache_service=getattr(controller, "_cache_service", None),
            cache_key=getattr(controller.server_source, "cache_key", None),
        )

    def on_refresh_success(self, fresh_servers: Sequence[dict[str, Any]]) -> None:
        """Handle successful server refresh."""
        controller = self._controller
        try:
            catalogue = self.merge_fresh_into_catalogue(fresh_servers)
            server_list = [Server.from_dict(s) for s in catalogue]
            controller._all_servers = server_list
            controller._full_servers = list(server_list)
            controller._needs_sort = True
            controller.server_filter_service.invalidate_cache()
            controller._filtered_servers = server_list.copy()

            if server_list:
                controller._filter_applier._prepare(
                    controller._current_filters, skip_sort=True
                )
                first_page_size = controller._page_size
                if len(server_list) > first_page_size:
                    self._display_first_page(server_list, first_page_size)

                sort_seq = self._get_refresh_seq()
                worker = self._create_worker(
                    controller._sort_and_filter_servers,
                    servers=list(server_list),
                    filters=dict(controller._current_filters),
                    name="Sort/Apply Filters",
                )
                worker.signals.result.connect(
                    lambda res, seq=sort_seq: self._dispatch_sort_result(seq, res),
                    Qt.ConnectionType.UniqueConnection,
                )
                worker.signals.error.connect(
                    lambda err, seq=sort_seq: self._dispatch_sort_error(seq, err),
                    Qt.ConnectionType.UniqueConnection,
                )
                if controller.threadpool is not None:
                    controller.threadpool.start(worker)
                else:
                    logger.error("ThreadPool not available; cannot start sort worker")
                    self._dispatch_sort_error(
                        sort_seq,
                        (RuntimeError, RuntimeError("ThreadPool not available"), None),
                    )

                controller._on_load_finished()
                single_shot(1000, controller._delayed_refresh_favorites)
            else:
                logger.info("Refresh succeeded with 0 servers; clearing UI")
                controller._on_load_finished()
                controller._update_ui()
        finally:
            controller.signals.refresh_finished.emit()
            self._complete_refresh()

    def _display_first_page(
        self, server_list: list[Server], first_page_size: int
    ) -> None:
        """Display the first sorted/filtered page while sorting runs."""
        controller = self._controller
        try:
            controller._assign_house_ranks()
            sorted_servers = controller.server_manager.sort_servers(
                list(server_list),
                controller._sort_column,
                controller._sort_ascending,
            )
            first_page = sorted_servers[:first_page_size]
            first_page = list(
                controller.server_filter_service.filter_servers(
                    first_page, dict(controller._current_filters)
                )
            )
            first_page = controller._filter_applier.merge_pinned_favorites(
                sorted_servers,
                first_page,
                dict(controller._current_filters),
            )
            fav_count = sum(
                1
                for s in first_page
                if controller.server_manager_service.is_favorite(s)
            )
            logger.info(
                "First page: %d server(s), %d favorite(s) pinned",
                len(first_page),
                fav_count,
            )
            controller._filtered_servers = first_page
            controller._update_ui()
            logger.info(
                "Displayed first %d servers (of %d) while "
                "full sort/filter runs in background",
                len(first_page),
                len(server_list),
            )
        except (OSError, RuntimeError, ValueError, TypeError) as exc:
            logger.debug("Early display failed, waiting for full sort: %s", exc)

    def _dispatch_sort_result(
        self, seq: int, filtered: list[dict[str, Any]] | None
    ) -> None:
        """Apply a sort result only if its fetch is still the current one."""
        if seq != self._get_refresh_seq():
            logger.info("Discarding stale sort/filter result")
            return
        self._apply_sort_result(filtered)

    def _dispatch_sort_error(self, seq: int, error: Any) -> None:
        """Log a sort/filter worker failure and refresh the UI in place."""
        exc = error[1] if isinstance(error, tuple) and len(error) > 1 else error
        logger.error("Sort/filter worker failed: %s", exc)
        self._dispatch_sort_result(seq, None)

    def on_sort_filter_done(self, filtered: list[dict[str, Any]] | None) -> None:
        """Apply sort/filter result on the main thread and refresh UI."""
        controller = self._controller
        if filtered is not None:
            controller._filtered_servers = cast(list[Server], list(filtered))
            fav_count = sum(
                1
                for s in controller._filtered_servers[: controller._page_size]
                if controller.server_manager_service.is_favorite(s)
            )
            logger.info(
                "Sort/filter done: %d server(s), %d favorite(s) in first page",
                len(controller._filtered_servers),
                fav_count,
            )
            controller.server_filter_service.invalidate_cache()
            controller._filter_applier._post_process()
            controller._start_geolocation_batch_internal()
        controller._update_ui()

    def on_refresh_error(self, error_tuple: tuple[type, BaseException, Any]) -> None:
        """Handle error during server refresh."""
        controller = self._controller
        try:
            _exctype, value, _tb = error_tuple
            logger.error(f"Error refreshing servers: {value}")

            from gui.common.toast_notification import ToastLevel, show_toast

            show_toast(
                _("Error refreshing servers: {}").format(
                    sanitize_error_message(str(value))
                ),
                ToastLevel.ERROR,
            )

            controller.signals.error_occurred.emit(sanitize_error_message(str(value)))

            bm_client = controller._battlemetrics_api_client
            if (
                not controller._bm_blocked_notified
                and bm_client is not None
                and bm_client.subscription_blocked
            ):
                controller._bm_blocked_notified = True
                controller.signals.battlemetrics_subscription_blocked.emit()

            try:
                cache_seq = self._get_refresh_seq()
                worker = self._create_worker(
                    controller.server_manager.load_servers_from_cache,
                    name="Load Cache Fallback",
                )
                worker.signals.result.connect(
                    lambda res, seq=cache_seq: self._dispatch_cache_load_result(
                        seq, res
                    ),
                    Qt.ConnectionType.UniqueConnection,
                )
                worker.signals.error.connect(
                    lambda err, seq=cache_seq: self._dispatch_cache_load_error(
                        seq, err, value
                    ),
                    Qt.ConnectionType.UniqueConnection,
                )
                if controller.threadpool is not None:
                    controller.threadpool.start(worker)
                else:
                    logger.error("ThreadPool not available; skipping cache fallback")
            except (
                AttributeError,
                RuntimeError,
                OSError,
                ValueError,
                TypeError,
                KeyError,
            ) as e:
                logger.error(f"Error loading fallback cache: {e}")
                controller.signals.status_updated.emit(
                    _("Critical error loading servers.")
                )
        finally:
            controller.signals.refresh_finished.emit()
            self._complete_refresh()

    def _dispatch_cache_load_result(self, seq: int, cached_servers: Any) -> None:
        """Apply a cache-fallback result only if its fetch is current."""
        if seq != self._get_refresh_seq():
            logger.info("Discarding stale cache-fallback result")
            return
        self._apply_cache_result(cached_servers)

    def _dispatch_cache_load_error(
        self, seq: int, error: Any, value: BaseException
    ) -> None:
        """Forward a cache-fallback error only if its fetch is current."""
        if seq != self._get_refresh_seq():
            logger.info("Discarding stale cache-fallback error")
            return
        self._controller._on_cache_load_error(error, value)

    def on_cache_load_result(self, cached_servers: list[Any]) -> None:
        """Handle cache load result from background worker on main thread."""
        controller = self._controller
        if cached_servers:
            batch_size = controller.server_manager.get_load_batch_size()
            initial_servers = cached_servers[:batch_size]
            self._load_page(initial_servers)
            controller._remaining_cached_servers = cached_servers[batch_size:]
            controller._has_loaded_all = not controller._remaining_cached_servers
            controller._on_load_finished()
            controller.apply_filters(controller._current_filters)
            controller._update_ui()
            controller.signals.status_updated.emit(
                _(
                    "Network connection unavailable. Cached data is displayed "
                    "(read-only). Connections and downloads will not work."
                )
            )

            from gui.common.toast_notification import ToastLevel, show_toast

            show_toast(
                _(
                    "Network connection unavailable. Cached data is displayed "
                    "(read-only)."
                ),
                ToastLevel.WARNING,
            )
        else:
            controller.signals.status_updated.emit(
                _(
                    "Network connection unavailable and no cache available. "
                    "Unable to display servers."
                )
            )
            controller.signals.servers_updated.emit([])

            from gui.common.toast_notification import ToastLevel, show_toast

            show_toast(
                _(
                    "Network connection unavailable and no cache available. "
                    "Unable to display servers."
                ),
                ToastLevel.ERROR,
            )

            controller.signals.error_occurred.emit(_("No cache available"))

            DialogFactory.warning(
                None,
                None,
                controller.preferences_controller,
                _("Server List Load Failed"),
                _(
                    "The server list could not be loaded and no cached data is "
                    "available.\nPlease check your connection and server source "
                    "settings."
                ),
            )

    def on_cache_load_error(
        self, error_tuple: tuple[type, BaseException, Any], original_error: Any
    ) -> None:
        """Handle cache load error from background worker."""
        controller = self._controller
        _exc_type, value, _tb = error_tuple
        logger.error(f"Error loading fallback cache: {value}")
        controller.signals.status_updated.emit(
            _("Failed to load servers: {}").format(
                sanitize_error_message(str(original_error))
            )
        )

        from gui.common.toast_notification import ToastLevel, show_toast

        show_toast(
            _("Failed to load servers and the fallback cache."),
            ToastLevel.ERROR,
        )

        controller.signals.error_occurred.emit(
            sanitize_error_message(str(original_error))
        )
