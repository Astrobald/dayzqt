"""Server loader component.

Handles server data loading, caching, and refreshing coordination.
"""

from __future__ import annotations

import contextlib
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, ClassVar, Protocol

from PyQt6.QtCore import Qt, QThreadPool

from core.config.default_config import DefaultConfig
from core.interfaces.infrastructure_interfaces import (
    IPreferencesController,
    IServerManagerService,
)
from core.interfaces.server_interfaces import (
    IBattleMetricsAPIClientAsync,
    IServerFilterService,
    IServerSource,
)
from core.types.server import Server
from core.types.server_filters import ServerFilters
from core.utils.safe_logging import get_safe_logger
from gui.common.background_worker import Worker
from gui.server_browser.services.server_catalogue_merger import ServerCatalogueMerger
from gui.server_browser.services.server_dispatch_service import ServerDispatchService
from gui.server_browser.services.server_fetcher_service import ServerFetcherService

if TYPE_CHECKING:
    from core.services.cache.servers_cache_service import ServersCacheService
    from gui.server_browser.controller.signals import (
        ControllerSignals,
    )
    from gui.server_browser.model.server_manager import ServerManager
    from gui.server_browser.services.server_filter_applier import (
        ServerFilterApplier,
    )

logger = get_safe_logger(__name__)


class _LoaderController(Protocol):
    """Controller surface used by :class:`ServerLoader`.

    Declares only the members the loader actually reads, writes, or
    calls — including the controller callbacks the loader drives during
    refresh/cache-load completion, which makes the bidirectional
    loader↔controller coupling explicit in the type.
    ``ServerBrowserController`` satisfies it structurally.
    """

    _all_servers: list[Server]
    _full_servers: list[Server]
    _filtered_servers: list[Server]
    _remaining_cached_servers: list[dict[str, Any]]
    _current_filters: dict[str, Any]
    _current_page: int
    _page_size: int
    _sort_column: int
    _sort_ascending: bool
    _needs_sort: bool
    _has_loaded_all: bool
    _is_refreshing: bool
    _pending_refresh: tuple[bool, bool] | None
    _favorites_refreshed: bool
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
    threadpool: QThreadPool | None

    def apply_filters(self, filters: dict[str, Any] | ServerFilters) -> None: ...

    def refresh_servers(
        self, force_refresh: bool, is_auto_refresh: bool = False
    ) -> None: ...

    def _get_cache_service(self) -> ServersCacheService | None: ...

    def _process_and_load_servers(
        self, servers: Sequence[dict[str, Any]], cache_type: str
    ) -> None: ...

    def _handle_cache_load_result(self, cache_loaded: bool) -> None: ...

    def _on_load_finished(self) -> None: ...

    def _assign_house_ranks(self, servers: Any = None) -> None: ...

    def _on_page_loaded(self, servers_page: Sequence[dict[str, Any]]) -> None: ...

    def _update_country_list(self) -> None: ...

    def _update_map_list(self) -> None: ...

    def _ensure_country_list_populated(self) -> None: ...

    def _on_refresh_progress_update(self, progress: int) -> None: ...

    def _on_refresh_success(self, fresh_servers: Sequence[dict[str, Any]]) -> None: ...

    def _sort_and_filter_servers(
        self, servers: Sequence[dict[str, Any]], filters: dict[str, Any], **kwargs: Any
    ) -> list[dict[str, Any]]: ...

    def _on_refresh_error(
        self, error_tuple: tuple[type, BaseException, Any]
    ) -> None: ...

    def _on_cache_load_result(self, cached_servers: list[Any]) -> None: ...

    def _on_cache_load_error(
        self, error_tuple: tuple[type, BaseException, Any], original_error: Any
    ) -> None: ...

    def _start_geolocation_batch_internal(self) -> None: ...

    def _update_ui(self) -> None: ...

    def _delayed_refresh_favorites(self) -> None: ...


class ServerLoader:
    """Handles server data loading, caching, and refreshing coordination.

    Responsible for loading servers from cache and API sources,
    handling refresh workers, and cache management.
    """

    _SOURCE_CACHE_KEYS: ClassVar[dict[str, tuple[str, ...]]] = {
        "steam_api": ("steam_api_servers",),
        "battlemetrics": ("battlemetrics_servers",),
        "dayz_sa_launcher": ("dayz_sa_servers", "dayz_sa_servers_fallback"),
    }
    _DEFAULT_SOURCE_CACHE_KEYS: ClassVar[tuple[str, ...]] = _SOURCE_CACHE_KEYS[
        DefaultConfig.SERVER_SOURCE
    ]

    def __init__(self, controller: _LoaderController) -> None:
        """Initialize with reference to the main controller for state access."""
        self._controller = controller
        # Monotonic refresh token: only the latest refresh may apply its
        # result, even when an older worker finishes after a newer one
        # started (e.g. source switch restarting the fetch).
        self._refresh_seq = 0
        self._fetcher = ServerFetcherService(
            get_current_filters=lambda: self._controller._current_filters,
            fetch_servers=lambda **kwargs: self._controller.server_manager.fetch_servers(
                **kwargs
            ),
            get_cache_service=lambda: self._controller._get_cache_service(),
            get_cache_keys=lambda: self._get_active_source_cache_keys(),
            is_offline_mode=lambda: self._is_offline_mode(),
            schedule_background_api_update=lambda: (
                self._schedule_background_api_update()
            ),
            request_refresh=lambda **kwargs: self._controller.refresh_servers(**kwargs),
            set_refreshing=lambda value: setattr(
                self._controller, "_is_refreshing", value
            ),
            take_pending_refresh=self._take_pending_refresh,
            replay_refresh=lambda force_refresh, is_auto_refresh: self.refresh(
                force_refresh, is_auto_refresh
            ),
        )
        self._dispatcher = ServerDispatchService(
            controller=controller,
            get_refresh_seq=lambda: self._refresh_seq,
            complete_refresh=lambda: self._complete_refresh(),
            create_worker=lambda *args, **kwargs: Worker(*args, **kwargs),
            load_page=lambda servers_page: self.on_page_loaded(servers_page),
            apply_sort_result=lambda filtered: self.on_sort_filter_done(filtered),
            apply_cache_result=lambda cached_servers: self.on_cache_load_result(
                cached_servers
            ),
        )

    def _take_pending_refresh(self) -> tuple[bool, bool] | None:
        """Consume the queued refresh request, if any.

        Returns:
            The queued ``(force_refresh, is_auto_refresh)`` pair, or None.
        """
        pending = getattr(self._controller, "_pending_refresh", None)
        if isinstance(pending, tuple) and len(pending) == 2:
            self._controller._pending_refresh = None
            return pending[0], pending[1]
        return None

    def load_from_cache(self, limit: int | None = None) -> None:
        """Load servers from cache for initial display with optional limit for lazy loading."""
        servers = self._load_from_sources()
        if servers:
            if limit and len(servers) > limit:
                logger.info(f"Limiting loaded servers to {limit} (had {len(servers)})")
                # Keep the rest of the cached servers available for progressive
                # cache-based pagination instead of discarding them. The
                # background API update clears this list before it replaces the
                # data with fresh servers.
                self._controller._remaining_cached_servers = servers[limit:]
                self._controller._has_loaded_all = (
                    not self._controller._remaining_cached_servers
                )
                servers = servers[:limit]
            self._controller._process_and_load_servers(servers, "cache")
            self._controller._handle_cache_load_result(True)
        else:
            self._controller._handle_cache_load_result(False)

        # Ensure country list is populated early
        self._controller._ensure_country_list_populated()

    def refresh(self, force_refresh: bool, is_auto_refresh: bool = False) -> None:
        """Refresh server list from API.

        A request arriving while a fetch is in flight is not dropped:
        it is remembered (one slot, latest request wins, with
        ``force_refresh`` sticky) and replayed when the current fetch
        finishes — see :meth:`_complete_refresh`.
        """
        if self._controller._is_refreshing:
            existing = getattr(self._controller, "_pending_refresh", None)
            sticky_force = force_refresh or (
                existing[0] if isinstance(existing, tuple) and existing else False
            )
            self._controller._pending_refresh = (sticky_force, is_auto_refresh)
            logger.info("Refresh already in progress; queued after current fetch.")
            return

        self._controller._is_refreshing = True
        self._controller.signals.refresh_started.emit()

        # Clear existing data but preserve _remaining_cached_servers so
        # cache-based pagination continues to work while the API refresh
        # is in flight.
        self._controller._all_servers = []
        self._controller._full_servers = []
        self._controller._filtered_servers = []
        self._controller._has_loaded_all = False
        self._controller._favorites_refreshed = False
        self._controller._current_page = 0

        # Capture the source this fetch will read: if the user switches
        # source while the worker runs, its result must be discarded —
        # merging it would mix foreign servers into the new catalogue.
        fetch_source = self._controller.server_manager.server_source
        self._refresh_seq += 1
        refresh_seq = self._refresh_seq

        # Use Worker for async execution
        worker = Worker(
            self._fetch_worker,
            force_refresh=force_refresh,
            name="Fetch Servers",
        )
        worker.signals.result.connect(
            lambda res, seq=refresh_seq, src=fetch_source: self._on_refresh_result(
                seq, src, res
            ),
            Qt.ConnectionType.UniqueConnection,  # type: ignore[call-arg]
        )
        worker.signals.error.connect(
            lambda err, seq=refresh_seq, src=fetch_source: self._on_refresh_failure(
                seq, src, err
            ),
            Qt.ConnectionType.UniqueConnection,  # type: ignore[call-arg]
        )
        worker.signals.progress.connect(
            lambda p, seq=refresh_seq, src=fetch_source: self._on_refresh_progress(
                seq, src, p
            ),
            Qt.ConnectionType.UniqueConnection,  # type: ignore[call-arg]
        )
        # Watchdog: a worker cancelled before/during execution (or hitting
        # its timeout) emits neither result nor error, but always emits
        # finished. Without this, _is_refreshing would stay True forever.
        worker.signals.finished.connect(
            lambda seq=refresh_seq, src=fetch_source: self._on_fetch_finished(seq, src),
            Qt.ConnectionType.UniqueConnection,  # type: ignore[call-arg]
        )

        threadpool = self._controller.threadpool
        if threadpool is not None:
            threadpool.start(worker)
        else:
            logger.error("ThreadPool not available; cannot start fetch worker")
            self._on_refresh_failure(
                refresh_seq,
                fetch_source,
                (RuntimeError, RuntimeError("ThreadPool not available"), None),
            )

    def _complete_refresh(self) -> None:
        """End the current fetch and replay a queued refresh, if any."""
        self._fetcher.complete_refresh()

    def _fetch_worker(
        self, force_refresh: bool, progress_callback: Any, **_kwargs: Any
    ) -> list[Server]:
        """Worker function to fetch ALL servers in the background."""
        return self._fetcher.fetch_worker(force_refresh, progress_callback, **_kwargs)

    def _on_refresh_result(self, seq: int, source: Any, result: Any) -> None:
        """Dispatch a fetch result, discarding it if superseded."""
        if seq != self._refresh_seq:
            logger.info("Discarding stale refresh result")
            return
        if source is not self._controller.server_manager.server_source:
            logger.info("Discarding stale refresh result")
            with contextlib.suppress(Exception):
                self._controller.signals.refresh_finished.emit()
            self._complete_refresh()
            return
        self.on_refresh_success(result)

    def _on_refresh_progress(self, seq: int, source: Any, progress: int) -> None:
        """Forward fetch progress only while its fetch is current."""
        if seq != self._refresh_seq:
            return
        if source is not self._controller.server_manager.server_source:
            return
        self._controller._on_refresh_progress_update(progress)

    def _on_fetch_finished(self, seq: int, source: Any) -> None:
        """Watchdog for workers that finish without result or error.

        ``finished`` fires after ``result``/``error`` on the normal paths,
        by which time the fetch has completed (``_is_refreshing`` False)
        or been superseded (seq advanced) — both are no-ops here. Only a
        silently cancelled/timed-out worker reaches the failure dispatch.
        """
        if seq != self._refresh_seq:
            return
        if not self._controller._is_refreshing:
            return
        logger.error(
            "Server fetch worker finished without a result (cancelled or timed out)"
        )
        self._on_refresh_failure(
            seq,
            source,
            (RuntimeError, RuntimeError("Server fetch cancelled or timed out"), None),
        )

    def _on_refresh_failure(self, seq: int, source: Any, error: Any) -> None:
        """Dispatch a fetch error, discarding it if superseded."""
        if seq != self._refresh_seq:
            logger.info("Discarding stale refresh error")
            return
        if source is not self._controller.server_manager.server_source:
            logger.info("Discarding stale refresh error")
            with contextlib.suppress(Exception):
                self._controller.signals.refresh_finished.emit()
            self._complete_refresh()
            return
        self.on_refresh_error(error)

    def _get_active_source_cache_keys(self) -> tuple[str, ...]:
        """Return the ServersCacheService keys for the active server source."""
        prefs = getattr(self._controller, "preferences_controller", None)
        source = DefaultConfig.SERVER_SOURCE
        if prefs is not None:
            value = prefs.get("server_source", DefaultConfig.SERVER_SOURCE)
            if isinstance(value, str):
                source = value
        return self._SOURCE_CACHE_KEYS.get(source, self._DEFAULT_SOURCE_CACHE_KEYS)

    def _load_from_sources(self) -> list[dict[str, Any]]:
        """Load servers from available sources with progressive loading."""
        return self._fetcher.load_from_sources()

    def _process_and_load_servers(
        self, servers: Sequence[dict[str, Any]], cache_type: str
    ) -> None:
        """Process cached servers and load them into the UI."""
        self._dispatcher.process_and_load_servers(servers, cache_type)

    def _is_offline_mode(self) -> bool:
        """Check if offline mode is enabled."""
        try:
            preferences = getattr(self._controller, "preferences_controller", None)
            if preferences:
                return bool(preferences.get("use_offline_mode", False))
        except (AttributeError, KeyError):
            pass
        return False

    def _schedule_background_api_update(self) -> None:
        """Schedule background update from API to refresh cached data."""
        self._fetcher.schedule_background_api_update()

    def get_cache_service(self) -> ServersCacheService | None:
        """Get cache service from controller."""
        return getattr(self._controller, "_cache_service", None)

    def cleanup_unused_caches(self, active_source: IServerSource) -> None:
        """Clean up cache files for unused server sources."""
        cache_service = self.get_cache_service()
        if not cache_service:
            return

        domains_to_clear = self.get_domains_to_clear()
        self._clear_unused_domains(cache_service, domains_to_clear)

    def get_domains_to_clear(self) -> set[str]:
        """Determine which cache domains should be cleared."""
        source_cache_mapping: dict[str, list[str] | dict[str, list[str]]] = {
            "individual": {
                "dayz_sa_launcher": ["dzsa_servers"],
                "battlemetrics": ["battlemetrics_servers"],
                "steam_api": ["steam_servers"],
            },
        }

        current_source = self._controller.preferences_controller.get(
            "server_source", None
        )
        if current_source is None:
            current_source = DefaultConfig.SERVER_SOURCE

        domains_to_keep: set[str] = set()

        mapping_value = source_cache_mapping["individual"]
        if isinstance(mapping_value, dict) and current_source in mapping_value:
            domains_to_keep.update(mapping_value[current_source])

        all_server_domains: set[str] = set()
        for domains in source_cache_mapping.values():
            if isinstance(domains, dict):
                for domain_list in domains.values():
                    all_server_domains.update(domain_list)
            else:  # pragma: no cover
                all_server_domains.update(domains)

        return all_server_domains - domains_to_keep

    @staticmethod
    def _clear_unused_domains(cache_service: Any, domains_to_clear: set[str]) -> None:
        """Clear unused cache domains using targeted deletion per ServersCacheService key."""
        if not domains_to_clear:
            return

        DOMAIN_TO_CACHE_KEYS: dict[str, list[str]] = {
            "dzsa_servers": [
                "dayz_sa_servers",  # primary DZSA key
                "dayz_sa_servers_fallback",  # DZSA fallback key (was "servers", now isolated)
            ],
            "battlemetrics_servers": ["battlemetrics_servers"],
            "steam_servers": ["steam_api_servers"],
        }

        cache_keys_to_delete: set[str] = set()
        for domain in domains_to_clear:
            if domain == "a2s":
                continue  # A2SCacheService is managed by its own TTL, not here
            cache_keys_to_delete.update(DOMAIN_TO_CACHE_KEYS.get(domain, [domain]))

        if not cache_keys_to_delete:
            logger.debug(
                f"No SQLite cache keys to clear for domains: {domains_to_clear}"
            )
            return

        try:
            for key in cache_keys_to_delete:
                cache_service.delete_servers(key)
            logger.debug(
                f"Cleared unused cache keys: {cache_keys_to_delete} "
                f"(domains: {domains_to_clear})"
            )
        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
        ) as e:
            logger.warning(f"Failed to clear cache keys {cache_keys_to_delete}: {e}")

    # -- page load ----------------------------------------------------

    def on_page_loaded(self, servers_page: Sequence[dict[str, Any]]) -> None:
        """Handle a page of servers loaded into the list."""
        self._dispatcher.on_page_loaded(servers_page)

    def _schedule_filter_list_refresh(self) -> None:
        """Coalesce per-page country/map list rebuilds into one."""
        self._dispatcher._schedule_filter_list_refresh()

    def _refresh_filter_lists(self) -> None:
        """Rebuild the country and map filter dropdowns."""
        self._dispatcher._refresh_filter_lists()

    @staticmethod
    def _process_server_ranks(servers_page: Sequence[dict[str, Any]]) -> None:
        """Map the API-provided rank to api_rank."""
        ServerCatalogueMerger.process_server_ranks(servers_page)

    @staticmethod
    def _create_new_server_lookups(
        servers_page: Sequence[dict[str, Any]],
    ) -> tuple[set[str], set[str]]:
        """Create lookup sets for new server IDs and IP:Port combinations."""
        return ServerCatalogueMerger.create_new_server_lookups(servers_page)

    def _remove_duplicate_favorites(
        self, new_server_ids: set[str], new_server_ip_ports: set[str]
    ) -> None:
        """Remove existing favorites that match new servers to prevent duplicates."""
        self._dispatcher._remove_duplicate_favorites(
            new_server_ids, new_server_ip_ports
        )

    @staticmethod
    def _is_duplicate_favorite(
        server: dict[str, Any],
        new_server_ids: set[str],
        new_server_ip_ports: set[str],
    ) -> bool:
        """Check if a server is a duplicate favorite that should be removed."""
        return ServerCatalogueMerger.is_duplicate_favorite(
            server, new_server_ids, new_server_ip_ports
        )

    def _add_servers_to_list(self, servers_page: Sequence[dict[str, Any]]) -> None:
        """Add new servers to the server list with thread-safe copies."""
        self._dispatcher._add_servers_to_list(servers_page)

    # -- refresh result handling -------------------------------------

    @staticmethod
    def _catalogue_key(server: dict[str, Any]) -> str | None:
        """Stable identity for catalogue dedup: ip:port, else id."""
        return ServerCatalogueMerger.catalogue_key(server)

    def _merge_fresh_into_catalogue(
        self, fresh_servers: Sequence[dict[str, Any]]
    ) -> Sequence[dict[str, Any]]:
        """Merge freshly fetched servers into the cached catalogue."""
        return self._dispatcher.merge_fresh_into_catalogue(fresh_servers)

    def on_refresh_progress(self, progress: int) -> None:
        """Handle progress updates from worker."""
        self._controller.signals.refresh_progress.emit(progress)

    def on_refresh_success(self, fresh_servers: Sequence[dict[str, Any]]) -> None:
        """Handle successful server refresh."""
        self._dispatcher.on_refresh_success(fresh_servers)

    def _dispatch_sort_result(
        self, seq: int, filtered: list[dict[str, Any]] | None
    ) -> None:
        """Apply a sort result only if its fetch is still the current one."""
        self._dispatcher._dispatch_sort_result(seq, filtered)

    def _dispatch_sort_error(self, seq: int, error: Any) -> None:
        """Log a sort/filter worker failure and refresh the UI in place."""
        self._dispatcher._dispatch_sort_error(seq, error)

    def on_sort_filter_done(self, filtered: list[dict[str, Any]] | None) -> None:
        """Apply sort/filter result on the main thread and refresh UI."""
        self._dispatcher.on_sort_filter_done(filtered)

    def on_refresh_error(self, error_tuple: tuple[type, BaseException, Any]) -> None:
        """Handle error during server refresh."""
        self._dispatcher.on_refresh_error(error_tuple)

    def _dispatch_cache_load_result(self, seq: int, cached_servers: Any) -> None:
        """Apply a cache-fallback result only if its fetch is current."""
        self._dispatcher._dispatch_cache_load_result(seq, cached_servers)

    def _dispatch_cache_load_error(
        self, seq: int, error: Any, value: BaseException
    ) -> None:
        """Forward a cache-fallback error only if its fetch is current."""
        self._dispatcher._dispatch_cache_load_error(seq, error, value)

    def on_cache_load_result(self, cached_servers: list[Any]) -> None:
        """Handle cache load result from background worker on main thread."""
        self._dispatcher.on_cache_load_result(cached_servers)

    def on_cache_load_error(
        self, error_tuple: tuple[type, BaseException, Any], original_error: Any
    ) -> None:
        """Handle cache load error from background worker."""
        self._dispatcher.on_cache_load_error(error_tuple, original_error)
