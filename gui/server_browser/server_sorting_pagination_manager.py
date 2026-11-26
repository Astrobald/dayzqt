"""Sorting, pagination, and auto-refresh coordination for the server browser."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any, TypeVar

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from core.config.default_config import DefaultConfig
from core.i18n import _
from core.services.geolocation.country_resolver import CountryResolver
from core.utils.safe_logging import get_safe_logger
from gui.server_browser.server_list_state import PaginationState, ServerSorter

if TYPE_CHECKING:
    from core.interfaces.infrastructure_interfaces import IPreferencesController

logger = get_safe_logger(__name__)

ServerData = dict[str, Any]

_ServerDataT = TypeVar("_ServerDataT", bound=ServerData)


class ServerSortingPaginationSignals(QObject):
    """Qt signals for ServerSortingPaginationManager."""

    refresh_requested = pyqtSignal()


class ServerSortingPaginationManager:
    """Coordinates sorting, pagination, and auto-refresh timer.

    Holds:
    - ``PaginationState``  — current page, page size
    - ``ServerSorter``     — sort column and direction
    - ``QTimer``           — auto-refresh countdown
    """

    # Preference key constants
    PREF_SERVER_PAGE_SIZE = "server_page_size"
    PREF_SERVER_MAX_PAGES = "server_max_pages"

    def __init__(
        self,
        preferences_controller: IPreferencesController,
        sortable_columns: list[int] | None = None,
        page_size: int = 20,
        lazy_load_batch_size: int = 20,
        is_favorite: Callable[[ServerData], bool] | None = None,
        country_resolver: Any | None = None,
    ) -> None:
        """Initialize the ServerSortingPaginationManager.

        ``country_resolver`` defaults to the shared ``CountryResolver``
        instance and is propagated to the country sort key and country
        list extraction.
        """
        self.preferences_controller = preferences_controller
        self.sortable_columns = sortable_columns
        self.page_size = page_size
        self.lazy_load_batch_size = lazy_load_batch_size
        self._is_favorite = is_favorite
        self._country_resolver = (
            country_resolver
            if country_resolver is not None
            else CountryResolver.get_instance()
        )

        actual_page_size = int(
            preferences_controller.get(self.PREF_SERVER_PAGE_SIZE, page_size)
        )
        self._max_pages = int(
            preferences_controller.get(self.PREF_SERVER_MAX_PAGES, 200)
        )

        # Last (enabled, interval) pair applied to the refresh timer, so
        # unrelated preference saves do not restart the countdown.
        self._auto_refresh_state: tuple[bool, int] | None = None

        # Listen for preference changes to reload configuration
        preferences_controller.config_saved.connect(self._on_config_changed)

        self.pagination_state = PaginationState(page_size=actual_page_size)
        self.server_sorter = ServerSorter(
            sortable_columns=sortable_columns,
            is_favorite=is_favorite,
            country_resolver=self._country_resolver,
        )

        # Internal state
        self._signals = ServerSortingPaginationSignals()

        # Auto-refresh timer
        self._refresh_timer = QTimer(self._signals)
        self._refresh_timer.timeout.connect(self._on_refresh_timeout)

    def _on_config_changed(self) -> None:
        """Reload configuration when preferences change."""
        self._max_pages = int(
            self.preferences_controller.get(self.PREF_SERVER_MAX_PAGES, 200)
        )
        logger.debug(f"Reloaded max_pages configuration: {self._max_pages}")
        self._apply_auto_refresh_config()
        actual_page_size = int(
            self.preferences_controller.get(self.PREF_SERVER_PAGE_SIZE, self.page_size)
        )
        # Only a page-size change requires a new PaginationState: recreating
        # it on every config save would reset the mirrored page while the
        # controller keeps its own _current_page. The sorter holds session
        # sort state (not config) and must never be recreated here.
        if actual_page_size == self.pagination_state.page_size:
            return
        logger.debug(f"Reloaded page_size configuration: {actual_page_size}")
        self.pagination_state = PaginationState(page_size=actual_page_size)

    def _apply_auto_refresh_config(self) -> None:
        """Apply the auto-refresh preferences to the refresh timer.

        Runs on every preferences save so Cache Settings changes take
        effect without an application restart. The timer is only touched
        when the effective ``(enabled, interval)`` pair changed, so
        unrelated saves do not postpone the next scheduled refresh.
        """
        timer = getattr(self, "_refresh_timer", None)
        if timer is None:
            return
        enabled = bool(
            self.preferences_controller.get(
                "auto_refresh_enabled", DefaultConfig.AUTO_REFRESH_ENABLED
            )
        )
        interval = max(
            1,
            int(
                self.preferences_controller.get(
                    "auto_refresh_interval", DefaultConfig.AUTO_REFRESH_INTERVAL
                )
            ),
        )
        state = (enabled, interval)
        if state == self._auto_refresh_state:
            return
        self._auto_refresh_state = state
        if enabled:
            # QTimer.start() restarts an active timer with the new interval.
            timer.start(interval * 1000)
        else:
            timer.stop()

    def sort_servers(
        self,
        servers: list[_ServerDataT],
        column: int = -1,
        ascending: bool = True,
    ) -> list[_ServerDataT]:
        """Sort servers by the specified column and direction."""
        if column >= 0:
            # Explicit column/direction applies to this call only; the
            # persistent sorter state is owned by set_sort_column so a
            # background sort cannot clobber a concurrent user sort.
            return self.server_sorter.sort(servers, column=column, ascending=ascending)

        return self.server_sorter.sort(servers)

    def set_sort_column(self, column: int) -> None:
        """Set sort column and toggle direction if same column."""
        self.server_sorter.set_sort_column(column)

    def set_sort_state(self, column: int, ascending: bool) -> None:
        """Set sort column and direction explicitly (no toggle)."""
        self.server_sorter.set_sort_state(column, ascending)

    def get_current_sort_state(self) -> tuple[int, bool]:
        """Get current (column, is_ascending) tuple."""
        return self.server_sorter.current_column, self.server_sorter.is_ascending

    def is_sorting_enabled_for_column(self, column: int) -> bool:
        """Check if sorting is enabled for the specified column."""
        return self.server_sorter.is_sorting_enabled_for_column(column)

    def get_current_page(self) -> int:
        """Get current page number (0-based)."""
        return self.pagination_state.current_page

    def set_current_page(self, page: int) -> None:
        """Set current page index without bounds checking."""
        self.pagination_state.set_current_page(page)

    def get_page_size(self) -> int:
        """Get the number of items per page."""
        return self.pagination_state.page_size

    def set_page_size(self, size: int) -> None:
        """Set page size and reset to the first page."""
        self.pagination_state.set_page_size(size)

    def get_total_pages(self, total_servers: int) -> int:
        """Calculate total pages for given server count."""
        return self.pagination_state.get_total_pages(total_servers)

    def can_go_previous(self) -> bool:
        """Check if can navigate to previous page."""
        return self.pagination_state.current_page > 0

    def can_go_next(self, total_pages: int) -> bool:
        """Check if can navigate to next page."""
        return self.pagination_state.current_page < total_pages - 1

    def go_to_page(self, page: int, total_pages: int) -> None:
        """Navigate to specific page with bounds checking.

        Args:
            page: 0-based target page index.
            total_pages: Total number of pages (from ``get_total_pages``).

        """
        self.pagination_state.go_to_page(
            page, total_pages * self.pagination_state.page_size
        )

    def get_page_servers(self, all_servers: list[_ServerDataT]) -> list[_ServerDataT]:
        """Get servers for current page."""
        return self.pagination_state.get_page_subset(all_servers)

    def get_page_info(self, total_pages: int) -> str:
        """Get formatted page information string."""
        if total_pages > 0:
            return _("Page {} of {}").format(
                self.pagination_state.current_page + 1, total_pages
            )
        return _("Page 1 of 1")

    def is_cache_enabled(self) -> bool:
        """Check if server caching is enabled."""
        return bool(self.preferences_controller.get("server_cache_enabled", True))

    def get_cache_ttl(self) -> int:
        """Get cache TTL in seconds."""
        return int(self.preferences_controller.get("server_cache_ttl", 180))

    def start_auto_refresh(self, interval_seconds: int) -> None:
        """Start automatic refresh with given interval."""
        self._refresh_timer.start(interval_seconds * 1000)

    def stop_auto_refresh(self) -> None:
        """Stop automatic refresh."""
        self._refresh_timer.stop()

    def is_auto_refresh_enabled(self) -> bool:
        """Check if auto refresh is currently enabled."""
        return self._refresh_timer.isActive()

    @property
    def refresh_requested(self) -> Any:
        """Signal emitted when auto-refresh timer fires."""
        return self._signals.refresh_requested

    def _on_refresh_timeout(self) -> None:
        """Handle timer timeout — emit refresh signal."""
        self._signals.refresh_requested.emit()

    def update_country_list(self, all_servers: Sequence[ServerData]) -> list[str]:
        """Extract and sort unique countries from server list."""
        resolver = self._country_resolver
        return sorted(
            list(
                set(
                    resolver.get_country(s) or ""
                    for s in all_servers
                    if resolver.get_country(s)
                )
            )
        )

    @staticmethod
    def should_load_more(current_loaded: int, estimated_needed: int) -> bool:
        """Check if we need to load more servers."""
        return current_loaded < estimated_needed

    def get_load_batch_size(self) -> int:
        """Get batch size for lazy loading."""
        return self.lazy_load_batch_size
