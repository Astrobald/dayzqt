"""Server filter applier component.

Handles filter application logic for the server browser.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING, Any, Protocol

from core.i18n import _
from core.interfaces.geolocation_interfaces import IGeolocationService
from core.interfaces.infrastructure_interfaces import (
    IPreferencesController,
    IServerManagerService,
)
from core.interfaces.server_interfaces import IServerFilterService, IServerSource
from core.types.server import Server
from core.utils.safe_logging import get_safe_logger

if TYPE_CHECKING:
    from core.services.cache.servers_cache_service import ServersCacheService
    from gui.server_browser.server_manager import ServerManager

logger = get_safe_logger(__name__)


class _FilterApplierController(Protocol):
    """Controller surface used by :class:`ServerFilterApplier`.

    Declares only the members the applier actually reads, writes, or
    calls (including the controller callbacks it drives after filtering);
    ``ServerBrowserController`` satisfies it structurally.
    """

    _all_servers: list[Server]
    _full_servers: list[Server]
    _filtered_servers: list[Server]
    _current_filters: dict[str, Any]
    _current_page: int
    _page_size: int
    _sort_column: int
    _sort_ascending: bool
    _needs_sort: bool
    _cache_service: ServersCacheService | None
    preferences_controller: IPreferencesController
    server_manager: ServerManager
    server_manager_service: IServerManagerService
    server_filter_service: IServerFilterService
    server_source: IServerSource

    def _ensure_favorites_are_included(self) -> None: ...

    def _sort_servers(self) -> None: ...

    def _update_ui(self) -> None: ...

    def _start_geolocation_for_page(self) -> None: ...

    def _get_default_country_list(
        self, geo_service: IGeolocationService | None
    ) -> list[str]: ...


class ServerFilterApplier:
    """Handles filter application logic.

    Responsible for applying filters to the server list.
    """

    def __init__(self, controller: _FilterApplierController) -> None:
        """Initialize with reference to the main controller for state access."""
        self._controller = controller
        self._favorite_ids_cache: list[str] | None = None

    def invalidate_favorite_cache(self) -> None:
        """Invalidate the cached favorite IDs when favorites are modified."""
        self._favorite_ids_cache = None

    def apply(self, filters: dict[str, Any]) -> None:
        """Apply filters to server list."""
        self._controller._current_filters = filters

        # Prepare filters and ensure favorites
        clean_filters = self._prepare(filters)

        # Apply filters using ServerFilterService
        self._apply(clean_filters)

        # Post-process filtered results
        self._post_process()

        # Update UI and trigger geolocation
        self._controller._update_ui()
        self._controller._start_geolocation_for_page()

        # Debug logging for favorites_only filter
        self._log_info(filters)

    def _prepare(
        self, filters: dict[str, Any], skip_sort: bool = False
    ) -> dict[str, Any]:
        """Prepare filters and ensure favorites are included."""
        # Use cached favorite IDs if available, avoiding redundant DB reads
        if self._favorite_ids_cache is None:
            self._favorite_ids_cache = (
                self._controller.server_manager_service.get_favorite_server_ids()
            )
        self._controller._current_filters["favorite_ids"] = self._favorite_ids_cache

        # Recent-server identities (most-recent first) from preferences;
        # consumed by the recent_only filter in the chain.
        recent_ids = self._controller.preferences_controller.get(
            "recent_server_ids", []
        )
        self._controller._current_filters["recent_ids"] = (
            [str(item) for item in recent_ids] if isinstance(recent_ids, list) else []
        )

        # Always ensure all favorites are included in server list
        self._controller._ensure_favorites_are_included()

        # Sort before filtering only when the list may be out of order
        # (initial load, favorites appended, refresh). Filter changes alone
        # do not require re-sorting ~12k servers on the UI thread.
        if not skip_sort and self._controller._needs_sort:
            self._controller._sort_servers()

        # Update ServerFilterService with current services if available
        if "map_filter_service" in filters:
            self._controller.server_filter_service.filter_chain = (
                self._controller.server_filter_service.build_filter_chain(
                    filters.get("map_filter_service"),
                    filters.get("mod_filter_service"),
                    self._controller.server_manager_service,
                )
            )

        # Create a copy of filters without service objects to avoid issues
        clean_filters = {
            k: v
            for k, v in filters.items()
            if k not in ["map_filter_service", "mod_filter_service"]
        }

        return clean_filters

    def _apply(self, clean_filters: dict[str, Any]) -> None:
        """Apply filters to server list using ServerFilterService.

        Note: This creates a new list for _filtered_servers which is necessary
        for proper filtering functionality. The duplication is intentional
        to avoid modifying the original _all_servers list.
        """
        service = self._controller.server_filter_service
        self._controller._filtered_servers = service.filter_servers(
            self._controller._all_servers, clean_filters
        )
        if service.last_filter_error:
            from gui.common.toast_notification import ToastLevel, show_toast

            show_toast(
                _("Server filtering failed; showing the unfiltered list."),
                ToastLevel.WARNING,
            )

    def _post_process(self) -> None:
        """Post-process filtered servers with ranking and pagination."""
        # Assign display ranks based on position in the filtered list.
        # Plain dicts still reach _filtered_servers via cache/favorites
        # paths, so the isinstance branch is load-bearing at runtime even
        # though the declared element type is Server.
        for rank, server in enumerate(self._controller._filtered_servers, 1):
            if isinstance(
                server, Server
            ):  # pyright: ignore[reportUnnecessaryIsInstance]
                server.display_rank = rank
            else:
                server["display_rank"] = rank

        # Update pagination - adjust current page if needed
        total_pages = (
            len(self._controller._filtered_servers) + self._controller._page_size - 1
        ) // self._controller._page_size
        if self._controller._current_page >= total_pages:
            self._controller._current_page = max(0, total_pages - 1)

    def assign_house_ranks(
        self, servers: Iterable[dict[str, Any]] | None = None
    ) -> None:
        """Assign a locally computed rank for sources without an API rank.

        BattleMetrics is the only API providing a server rank. For Steam
        and DZSA sources, we replicate a similar popularity-based ranking:
        servers are ranked by current player count (descending), with the
        server name as a deterministic tie-breaker.

        ``servers`` defaults to the authoritative ``_all_servers`` list;
        pass an explicit list to rank a different set (e.g. a filtered
        result rebuilt from the cache).
        """
        controller = self._controller
        if getattr(controller.server_source, "provides_api_rank", False) is True:
            return

        def popularity_key(server: dict[str, Any]) -> tuple[int, str]:
            try:
                players = int(server.get("players") or 0)
            except (TypeError, ValueError):
                players = 0
            return (-players, str(server.get("name", "")).lower())

        # _all_servers is the authoritative full list: it includes the
        # favorite entries appended by ensure_included(), while
        # _full_servers is only a snapshot taken before they were added.
        # Ranking over _all_servers gives favorites a real api_rank
        # instead of leaving them at the 999999 fallback ("N/A").
        target = (
            servers
            if servers is not None
            else (controller._all_servers or controller._full_servers)
        )
        ranked = sorted(target, key=popularity_key)
        for rank, server in enumerate(ranked, 1):
            if isinstance(server, Server):
                server.api_rank = rank
            else:
                server["api_rank"] = rank

    @staticmethod
    def _is_deleted_widget_error(exc: Exception) -> bool:
        """Return True when ``exc`` is a Qt call on an already-deleted widget.

        Deferred refreshes can fire while the browser is being torn down;
        touching a deleted combo then raises this RuntimeError. That is a
        benign terminal state, not a failure worth an ERROR log.
        """
        msg = str(exc)
        return (
            isinstance(exc, RuntimeError)
            and "wrapped C/C++ object" in msg
            and "has been deleted" in msg
        )

    def _push_countries_to_widget(self, countries: list[str]) -> None:
        """Forward a country list to the filters widget when available."""
        widget = self._controller.server_manager.server_filters_widget
        if widget is not None and hasattr(widget, "update_country_list"):
            widget.update_country_list(countries)

    def update_country_list(self) -> None:
        """Update the country list in the filters widget."""
        controller = self._controller
        if not (
            controller.server_manager
            and hasattr(controller.server_manager, "update_country_list")
        ):
            return

        try:
            countries = controller.server_manager.update_country_list(
                controller._all_servers
            )
            self._push_countries_to_widget(countries)
        except (AttributeError, RuntimeError, OSError, ValueError, TypeError) as e:
            if self._is_deleted_widget_error(e):
                logger.debug("Country list update skipped (widget deleted): %s", e)
            else:
                logger.error(f"Error updating country list: {e}")

    def update_map_list(self) -> None:
        """Refresh the map filter options from the loaded servers."""
        controller = self._controller
        try:
            widget = (
                controller.server_manager.server_filters_widget
                if controller.server_manager
                else None
            )
            if widget is not None and hasattr(widget, "update_map_list"):
                widget.update_map_list(controller._all_servers)
        except (AttributeError, RuntimeError, OSError, ValueError, TypeError) as e:
            if self._is_deleted_widget_error(e):
                logger.debug("Map list update skipped (widget deleted): %s", e)
            else:
                logger.error(f"Error updating map list: {e}")

    def ensure_country_list_populated(self) -> None:
        """Ensure country list is populated even if no servers are loaded."""
        controller = self._controller
        try:
            # Get all servers (including favorites) to populate country list
            all_servers: list[dict[str, Any]] = list(controller._all_servers)

            # Add favorite servers to ensure we have some data for country list
            favorite_servers = controller.server_manager_service.get_favorite_servers()
            for fav in favorite_servers:
                if not any(s.get("id") == fav.get("id") for s in all_servers):
                    all_servers.append(fav)

            # Update country list in filters widget
            if controller.server_manager and hasattr(
                controller.server_manager, "update_country_list"
            ):
                countries = controller.server_manager.update_country_list(all_servers)

                # If no countries found from servers, use default country list
                if not countries:
                    countries = controller._get_default_country_list(
                        getattr(
                            getattr(controller, "server_manager", None),
                            "ip_geolocation_service",
                            None,
                        )
                    )

                self._push_countries_to_widget(countries)
        except (AttributeError, RuntimeError, OSError, ValueError, TypeError) as e:
            if self._is_deleted_widget_error(e):
                logger.debug("Country list population skipped (widget deleted): %s", e)
            else:
                logger.error(f"Error ensuring country list populated: {e}")

    @staticmethod
    def get_default_country_list(geo_service: IGeolocationService | None) -> list[str]:
        """Get default list of countries from the IP geolocation service.

        Args:
            geo_service: Geolocation service instance.

        """
        try:
            if geo_service is None:
                raise AttributeError("geolocation service unavailable")
            return list(geo_service.country_codes())
        except (AttributeError, RuntimeError, OSError, ValueError, TypeError) as e:
            logger.error(f"Error getting default country list: {e}")
            # Fallback to a basic list of common countries
            return [
                "Australia",
                "Brazil",
                "Canada",
                "Denmark",
                "Finland",
                "France",
                "Germany",
                "Italy",
                "Netherlands",
                "Norway",
                "Poland",
                "Russia",
                "Spain",
                "Sweden",
                "Switzerland",
                "Ukraine",
                "United Kingdom",
                "United States",
            ]

    @staticmethod
    def favorite_dedup_key(server: dict[str, Any]) -> str:
        """Return a stable dedup key (ip:port, falling back to id)."""
        return Server.key_of(server) or ""

    def merge_pinned_favorites(
        self,
        sorted_servers: list[dict[str, Any]],
        filtered: list[dict[str, Any]],
        filters: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Pin favorite servers at the top of a filtered result.

        The SQLite-backed filter path works on the full server cache and
        bypasses the favorite-aware two-pass sort; favorites appended from
        the favorites store may also be absent from that cache. Favorites
        that survive the active filters are merged back at the top so the
        first page always shows them first.
        """
        controller = self._controller
        is_favorite = controller.server_manager_service.is_favorite
        favorites = [s for s in sorted_servers if is_favorite(s)]
        if not favorites:
            return filtered

        fav_keys = {self.favorite_dedup_key(s) for s in favorites}
        # Keep only favorites matching the active filters, preserving their
        # sorted order (filter_servers preserves input order).
        fav_matching = list(
            controller.server_filter_service.filter_servers(favorites, dict(filters))
        )

        # Every favorite is present in sorted_servers (ensure_included
        # appends missing ones), so membership in fav_keys is equivalent to
        # is_favorite() on the filtered entries — and much cheaper. Entries
        # matching a favorite key are dropped here: they are represented by
        # the fav_matching versions from the in-memory list.
        others = [s for s in filtered if self.favorite_dedup_key(s) not in fav_keys]

        return fav_matching + others

    def sort_and_filter_servers(
        self,
        servers: Sequence[dict[str, Any]],
        filters: dict[str, Any],
        **_kwargs: Any,
    ) -> list[dict[str, Any]]:
        """Run sort + filter computation on a background thread.

        Returns the filtered server list. UI update is deferred to the
        main thread via the sort/filter-done handler.
        """
        import time

        import psutil

        controller = self._controller
        _start = time.perf_counter()
        sorted_servers = controller.server_manager.sort_servers(
            list(servers), controller._sort_column, controller._sort_ascending
        )
        cache_service = controller._cache_service
        cache_key = getattr(
            getattr(controller, "server_source", None), "cache_key", None
        )
        result = list(
            controller.server_filter_service.filter_servers(
                sorted_servers,
                filters,
                cache_service=cache_service,
                cache_key=cache_key,
            )
        )
        # The SQLite-backed filter path replaces the input with freshly
        # deserialized cache dicts in cache order: the sort order and the
        # runtime api_rank are lost. Re-assign ranks where missing and
        # re-sort so the displayed order always matches the active column.
        if result and not all("api_rank" in s for s in result):
            self.assign_house_ranks(result)
        result = controller.server_manager.sort_servers(
            result, controller._sort_column, controller._sort_ascending
        )
        result = self.merge_pinned_favorites(sorted_servers, result, filters)
        logger.info(
            "Sort/filter processed %d servers in %.1f ms (rss=%d KB)",
            len(servers),
            (time.perf_counter() - _start) * 1000,
            psutil.Process().memory_info().rss // 1024,
        )
        return result

    def _log_info(self, filters: dict[str, Any]) -> None:
        """Log debug information for favorites_only filter."""
        if filters.get("favorites_only"):
            logger.info(
                f"Applied favorites_only filter: "
                f"{len(self._controller._filtered_servers)} servers remaining"
            )
