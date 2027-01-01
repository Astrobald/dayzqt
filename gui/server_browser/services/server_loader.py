"""Server loader component.

Handles server data loading, caching, and refreshing coordination.
"""

from __future__ import annotations

import contextlib
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, ClassVar, Protocol, cast

from PyQt6.QtCore import Qt, QThreadPool, QTimer

from core.config.default_config import DefaultConfig
from core.i18n import _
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
from core.utils.safe_logging import get_safe_logger, sanitize_error_message
from core.utils.server_details import details_of
from gui.common.background_worker import Worker
from gui.common.dialog_factory import DialogFactory
from gui.common.gui_thread_safe import single_shot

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
        controller = self._controller
        controller._is_refreshing = False
        pending = getattr(controller, "_pending_refresh", None)
        if isinstance(pending, tuple) and len(pending) == 2:
            controller._pending_refresh = None
            force_refresh, is_auto_refresh = pending
            logger.info("Running queued refresh.")
            self.refresh(force_refresh, is_auto_refresh)

    def _fetch_worker(
        self, force_refresh: bool, progress_callback: Any, **_kwargs: Any
    ) -> list[Server]:
        """Worker function to fetch ALL servers in the background."""
        # Create a copy of the filters and remove keys that are for internal
        # controller logic only and are not valid API filters.
        api_filters = dict(self._controller._current_filters)
        api_filters.pop("favorite_ids", None)  # Not a valid Battlemetrics filter
        api_filters.pop("favorites_only", None)  # Internal filter only
        api_filters.pop("recent_ids", None)  # Internal filter only
        api_filters.pop("recent_only", None)  # Internal filter only
        api_filters.pop("favorite_servers", None)  # Internal filter only
        api_filters.pop("map_filter_service", None)  # Service object, not API filter
        api_filters.pop("mod_filter_service", None)  # Service object, not API filter

        # Accept both bound Qt signals (``.emit``) and plain callables.
        emit_progress = getattr(progress_callback, "emit", progress_callback)
        return self._controller.server_manager.fetch_servers(
            force_refresh=force_refresh,
            filters=api_filters,  # Pass the cleaned filters
            progress_callback=emit_progress,
        )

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
        cache_service = self._controller._get_cache_service()
        cache_keys = self._get_active_source_cache_keys()

        if self._is_offline_mode():
            # Try ServersCacheService for offline mode
            if cache_service:
                for cache_key in cache_keys:
                    servers = cache_service.get_servers(cache_key)
                    if servers:
                        logger.info(
                            f"Loaded {len(servers)} servers from cache "
                            f"(offline mode, key='{cache_key}')"
                        )
                        return servers
            logger.warning("Offline mode enabled but no cached servers available")
            return []

        # First try ServersCacheService for immediate loading
        if cache_service:
            for cache_key in cache_keys:
                servers = cache_service.get_servers(cache_key)
                if servers:
                    logger.info(
                        f"Loaded {len(servers)} servers from cache "
                        f"(key='{cache_key}')"
                    )
                    # Schedule background API update
                    self._schedule_background_api_update()
                    return servers

        # No cache available, return empty to trigger full refresh
        return []

    def _process_and_load_servers(
        self, servers: Sequence[dict[str, Any]], cache_type: str
    ) -> None:
        """Process cached servers and load them into the UI."""
        # Process cached servers to ensure geolocation/country data is populated
        # Optional ServerManager attributes: partial doubles may lack them.
        server_manager = getattr(self._controller, "server_manager", None)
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

        self._controller._on_page_loaded(processed_servers)

        logger.info(f"Loaded {len(servers)} servers from {cache_type}")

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
        if self._is_offline_mode():
            logger.info("Offline mode enabled, skipping background API update")
            return

        # Use refresh_servers which handles the full fetch pipeline
        self._controller.refresh_servers(force_refresh=False, is_auto_refresh=True)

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
        # Process ranks in servers
        self._process_server_ranks(servers_page)

        # Create lookups for new servers
        new_server_ids, new_server_ip_ports = self._create_new_server_lookups(
            servers_page
        )

        # Remove duplicate favorites
        self._remove_duplicate_favorites(new_server_ids, new_server_ip_ports)

        # Add new servers to list
        self._add_servers_to_list(servers_page)

        # Country/map lists are derived from the whole catalogue: each
        # update scans every loaded server and rebuilds the filter
        # combos, so per-page calls would be O(pages x servers). Debounce
        # them into a single refresh once pages stop arriving.
        self._schedule_filter_list_refresh()

    # Delay before rebuilding the country/map filter combos after the
    # last page of a lazy-load batch.
    _FILTER_LIST_DEBOUNCE_MS: ClassVar[int] = 400

    def _schedule_filter_list_refresh(self) -> None:
        """Coalesce per-page country/map list rebuilds into one."""
        timer = getattr(self, "_filter_list_timer", None)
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

    @staticmethod
    def _process_server_ranks(servers_page: Sequence[dict[str, Any]]) -> None:
        """Map the API-provided rank to api_rank.

        BattleMetrics is the only API providing a server rank. For
        Steam/DZSA sources, a house rank is computed on the full list
        once loaded (see _assign_house_ranks).
        """
        for server in servers_page:
            rank = server.get("rank")
            if rank is not None:
                if isinstance(server, Server):
                    server.api_rank = rank
                else:
                    server["api_rank"] = rank

    @staticmethod
    def _create_new_server_lookups(
        servers_page: Sequence[dict[str, Any]],
    ) -> tuple[set[str], set[str]]:
        """Create lookup sets for new server IDs and IP:Port combinations."""
        new_server_ids = set()
        new_server_ip_ports = set()

        for s in servers_page:
            # Top level IDs
            if s.get("id"):
                new_server_ids.add(str(s["id"]))
            if s.get("battlemetrics_id"):
                new_server_ids.add(str(s["battlemetrics_id"]))
            if s.get("steam_id"):
                new_server_ids.add(str(s["steam_id"]))

            # Nested IDs in details
            details = details_of(s)
            if details.get("steamId"):
                new_server_ids.add(str(details["steamId"]))
            if details.get("id"):
                new_server_ids.add(str(details["id"]))

            if s.get("ip"):
                if s.get("port"):
                    new_server_ip_ports.add(f"{s['ip']}:{s['port']}")
                if s.get("portQuery"):
                    new_server_ip_ports.add(f"{s['ip']}:{s['portQuery']}")

        return new_server_ids, new_server_ip_ports

    def _remove_duplicate_favorites(
        self, new_server_ids: set[str], new_server_ip_ports: set[str]
    ) -> None:
        """Remove existing favorites that match new servers to prevent duplicates."""
        controller = self._controller
        if not controller._all_servers:
            return
        # Dedup only concerns favorite-sourced entries: with no favorites
        # stored there is nothing to remove, so skip the per-page O(n)
        # catalogue rescan entirely.
        if not controller.server_manager_service.get_favorite_server_ids():
            return

        # Allocation-free probe first: most pages contain no duplicate, so
        # avoid rebuilding the whole catalogue (and invalidating the
        # filter cache) unless a favorite entry actually matches.
        if not any(
            self._is_duplicate_favorite(s, new_server_ids, new_server_ip_ports)
            for s in controller._all_servers
        ):
            return

        controller.server_filter_service.invalidate_cache()
        controller._all_servers = [
            s
            for s in controller._all_servers
            if not self._is_duplicate_favorite(s, new_server_ids, new_server_ip_ports)
        ]

    @staticmethod
    def _is_duplicate_favorite(
        server: dict[str, Any],
        new_server_ids: set[str],
        new_server_ip_ports: set[str],
    ) -> bool:
        """Check if a server is a duplicate favorite that should be removed."""
        if not server.get("_from_favorites"):
            return False

        details = details_of(server)
        return bool(
            (server.get("id") and str(server["id"]) in new_server_ids)
            or (
                server.get("battlemetrics_id")
                and str(server["battlemetrics_id"]) in new_server_ids
            )
            or (server.get("steam_id") and str(server["steam_id"]) in new_server_ids)
            or (details.get("steamId") and str(details["steamId"]) in new_server_ids)
            or (
                server.get("ip")
                and server.get("port")
                and f"{server['ip']}:{server['port']}" in new_server_ip_ports
            )
        )

    def _add_servers_to_list(self, servers_page: Sequence[dict[str, Any]]) -> None:
        """Add new servers to the server list with thread-safe copies."""
        controller = self._controller
        # Create copies of server objects to ensure thread safety
        # This prevents issues where UI modifies objects while background thread is processing them
        safe_servers_page = [
            s.copy() if isinstance(s, Server) else Server(s) for s in servers_page
        ]
        controller._all_servers.extend(safe_servers_page)
        # _full_servers is the pre-favorites snapshot set at refresh time;
        # mirroring _all_servers here would copy it per page (O(n)) and
        # leak appended favorites into the snapshot.
        controller.server_filter_service.invalidate_cache()

    # -- refresh result handling -------------------------------------

    @staticmethod
    def _catalogue_key(server: dict[str, Any]) -> str | None:
        """Stable identity for catalogue dedup: ip:port, else id."""
        return Server.key_of(server)

    def _merge_fresh_into_catalogue(
        self, fresh_servers: Sequence[dict[str, Any]]
    ) -> Sequence[dict[str, Any]]:
        """Merge freshly fetched servers into the cached catalogue.

        The displayed universe is the catalogue: cache entries provide
        the long tail while fresh API data wins on identity conflicts.
        Falls back to the fresh list when the cache is unavailable.
        """
        controller = self._controller
        if not fresh_servers:
            return fresh_servers
        cache_service = getattr(controller, "_cache_service", None)
        cache_key = getattr(controller.server_source, "cache_key", None)
        if cache_service is None or cache_key is None:
            return fresh_servers
        try:
            cached = cache_service.get_servers(str(cache_key))
        except Exception as exc:  # worker boundary: degrade to fresh list
            logger.debug(f"Catalogue merge skipped, cache read failed: {exc}")
            return fresh_servers
        if not isinstance(cached, list) or not cached:
            return fresh_servers

        merged: dict[str, dict[str, Any]] = {}
        unkeyed: list[dict[str, Any]] = []
        # Cached entries first, fresh last: fresh data wins on conflicts
        # while keeping the cache's stable ordering for the rest.
        for server in [*cached, *fresh_servers]:
            key = self._catalogue_key(server)
            if key is None:
                unkeyed.append(server)
            else:
                merged[key] = server
        return [*merged.values(), *unkeyed]

    def on_refresh_progress(self, progress: int) -> None:
        """Handle progress updates from worker."""
        self._controller.signals.refresh_progress.emit(progress)

    def on_refresh_success(self, fresh_servers: Sequence[dict[str, Any]]) -> None:
        """Handle successful server refresh."""
        controller = self._controller
        try:
            catalogue = self._merge_fresh_into_catalogue(fresh_servers)
            server_list = [Server.from_dict(s) for s in catalogue]
            controller._all_servers = server_list
            controller._full_servers = list(server_list)
            controller._needs_sort = True  # fresh list is unsorted until re-sorted
            controller.server_filter_service.invalidate_cache()
            controller._filtered_servers = server_list.copy()

            if server_list:
                # Prepare filter chain on main thread (skip heavy sort —
                # done in background worker)
                controller._filter_applier._prepare(
                    controller._current_filters, skip_sort=True
                )

                # Hybrid pagination: display the first page immediately while
                # the full sort/filter runs in the background.
                first_page_size = controller._page_size
                if len(server_list) > first_page_size:
                    try:
                        # Assign house ranks before sorting (needed for Rank column)
                        controller._assign_house_ranks()
                        # Sort the FULL list so the first page is the true
                        # top of the final ordering (favorites pinned,
                        # selected column) — sorting only the head slice
                        # would show an arbitrary unsorted subset that gets
                        # visibly reordered when the background worker lands.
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
                        logger.debug(
                            "Early display failed, waiting for full sort: %s", exc
                        )

                sort_seq = self._refresh_seq
                worker = Worker(
                    controller._sort_and_filter_servers,
                    servers=list(server_list),
                    filters=dict(controller._current_filters),
                    name="Sort/Apply Filters",
                )
                worker.signals.result.connect(
                    lambda res, seq=sort_seq: self._dispatch_sort_result(seq, res),
                    Qt.ConnectionType.UniqueConnection,  # type: ignore[call-arg]
                )
                worker.signals.error.connect(
                    lambda err, seq=sort_seq: self._dispatch_sort_error(seq, err),
                    Qt.ConnectionType.UniqueConnection,  # type: ignore[call-arg]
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

    def _dispatch_sort_result(
        self, seq: int, filtered: list[dict[str, Any]] | None
    ) -> None:
        """Apply a sort result only if its fetch is still the current one.

        A newer fetch (replay, manual refresh, source switch) increments
        ``_refresh_seq``; a sort worker from an older fetch landing after
        it would otherwise overwrite the newer filtered list with stale
        data — and, if it landed last, keep it.
        """
        if seq != self._refresh_seq:
            logger.info("Discarding stale sort/filter result")
            return
        self.on_sort_filter_done(filtered)

    def _dispatch_sort_error(self, seq: int, error: Any) -> None:
        """Log a sort/filter worker failure and refresh the UI in place.

        Without an error connection the failure was silent and the UI
        stayed on the first-page slice with no explanation.
        """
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
            # Keep _all_servers as the full list for rank assignment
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

            # If the failure is caused by a BattleMetrics key without an
            # active paid subscription, notify the user once per session.
            bm_client = controller._battlemetrics_api_client
            if (
                not controller._bm_blocked_notified
                and bm_client is not None
                and bm_client.subscription_blocked
            ):
                controller._bm_blocked_notified = True
                controller.signals.battlemetrics_subscription_blocked.emit()

            # In case of error, try to load from cache as fallback (off GUI thread).
            # Guarded by the fetch seq: the finally below may replay a
            # pending refresh (incrementing the seq) before this worker
            # lands, and a stale cache result must not overwrite it.
            try:
                cache_seq = self._refresh_seq
                worker = Worker(
                    controller.server_manager.load_servers_from_cache,
                    name="Load Cache Fallback",
                )
                worker.signals.result.connect(
                    lambda res, seq=cache_seq: self._dispatch_cache_load_result(
                        seq, res
                    ),
                    Qt.ConnectionType.UniqueConnection,  # type: ignore[call-arg]
                )
                worker.signals.error.connect(
                    lambda err, seq=cache_seq: self._dispatch_cache_load_error(
                        seq, err, value
                    ),
                    Qt.ConnectionType.UniqueConnection,  # type: ignore[call-arg]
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
        if seq != self._refresh_seq:
            logger.info("Discarding stale cache-fallback result")
            return
        self.on_cache_load_result(cached_servers)

    def _dispatch_cache_load_error(
        self, seq: int, error: Any, value: BaseException
    ) -> None:
        """Forward a cache-fallback error only if its fetch is current."""
        if seq != self._refresh_seq:
            logger.info("Discarding stale cache-fallback error")
            return
        self._controller._on_cache_load_error(error, value)

    def on_cache_load_result(self, cached_servers: list[Any]) -> None:
        """Handle cache load result from background worker on main thread."""
        controller = self._controller
        if cached_servers:
            batch_size = controller.server_manager.get_load_batch_size()
            initial_servers = cached_servers[:batch_size]
            self.on_page_loaded(initial_servers)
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
