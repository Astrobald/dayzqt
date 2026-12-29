"""Pagination manager component.

Handles page navigation and progressive loading for the server browser.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol, cast

from core.i18n import _
from core.types.server import Server
from core.types.server_filters import ServerFilters

if TYPE_CHECKING:
    from gui.server_browser.model.server_manager import ServerManager
    from gui.server_browser.services.server_loader import ServerLoader


class _PaginationController(Protocol):
    """Controller surface used by :class:`PaginationManager`.

    Declares only the members the manager actually reads, writes, or
    calls; ``ServerBrowserController`` satisfies it structurally.
    """

    _all_servers: list[Server]
    _filtered_servers: list[Server]
    _remaining_cached_servers: list[dict[str, Any]]
    _current_filters: dict[str, Any]
    _current_page: int
    _page_size: int
    _needs_sort: bool
    _has_loaded_all: bool
    _server_loader: ServerLoader
    server_manager: ServerManager

    def apply_filters(self, filters: dict[str, Any] | ServerFilters) -> None: ...

    def _start_geolocation_for_page(self) -> None: ...

    def _update_ui(self) -> None: ...


class PaginationManager:
    """Handles page navigation and progressive loading.

    Responsible for managing pagination state and navigation.
    """

    def __init__(self, controller: _PaginationController) -> None:
        """Initialize with reference to the main controller for state access."""
        self._controller = controller

    def navigate(self, direction: str) -> None:
        """Navigate to next/previous page."""
        total_pages = (
            len(self._controller._filtered_servers) + self._controller._page_size - 1
        ) // self._controller._page_size

        # _current_page is the page actually displayed: it drives slicing,
        # the page label and the nav buttons. PaginationState inside
        # server_manager is only a mirror, resynced here on each call —
        # refresh, filter and config paths update _current_page without
        # touching it, so its can_go_* checks cannot be trusted.
        current_page = min(self._controller._current_page, max(total_pages - 1, 0))
        if direction == "next" and current_page < total_pages - 1:
            current_page += 1
        elif direction == "previous" and current_page > 0:
            current_page -= 1
        self._controller._current_page = current_page
        self._controller.server_manager.go_to_page(current_page, total_pages)

        self.load_more_if_needed()

        # Start geolocation for the new page
        # This continues the geolocation process page by page
        self._controller._start_geolocation_for_page()

        self._controller._update_ui()

    def get_current_page_servers(self) -> list[dict[str, Any]]:
        """Get servers for current page."""
        start_idx = self._controller._current_page * self._controller._page_size
        end_idx = start_idx + self._controller._page_size
        return cast(
            list[dict[str, Any]],
            self._controller._filtered_servers[start_idx:end_idx],
        )

    def get_page_info(self) -> str:
        """Get current page information."""
        total_pages = (
            len(self._controller._filtered_servers) + self._controller._page_size - 1
        ) // self._controller._page_size
        if total_pages > 0:
            return _("Page {} of {}").format(
                self._controller._current_page + 1, total_pages
            )
        return _("Page 1 of 1")

    def load_more_if_needed(self) -> None:
        """Load more servers from cache if needed."""
        if (
            self._controller._has_loaded_all
            or not self._controller._remaining_cached_servers
        ):
            return

        current_loaded = len(self._controller._all_servers)
        estimated_needed = (
            self._controller._current_page + 2
        ) * self._controller._page_size

        if (
            current_loaded < estimated_needed
            and self._controller._remaining_cached_servers
        ):
            load_count = min(
                self._controller.server_manager.get_load_batch_size(),
                len(self._controller._remaining_cached_servers),
            )
            additional_servers = self._controller._remaining_cached_servers[:load_count]
            self._controller._remaining_cached_servers = (
                self._controller._remaining_cached_servers[load_count:]
            )

            # Same pipeline as the initial cache load: geolocation
            # processing, defensive copies, favorite dedup. Raw cached
            # dicts carry no api_rank, so the list must be flagged dirty —
            # apply_filters then re-sorts and re-assigns house ranks.
            self._controller._server_loader._process_and_load_servers(
                additional_servers, "cache"
            )
            self._controller._needs_sort = True
            self._controller._has_loaded_all = (
                not self._controller._remaining_cached_servers
            )

            self._controller.apply_filters(self._controller._current_filters)
