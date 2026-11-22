"""Pagination mixin for ServerBrowserTab.

Contains page-size calculation, page-label update, pagination-button
state management, and page navigation handlers, extracted from
``ServerBrowserTab`` for readability.
"""

from PyQt6.QtCore import pyqtSlot as Slot

from core.config.default_config import DefaultConfig
from core.utils.safe_logging import get_safe_logger

__all__ = ["ServerBrowserPaginationMixin"]

logger = get_safe_logger(__name__)


class ServerBrowserPaginationMixin:
    """Pagination-related methods extracted from ``ServerBrowserTab``.

    Requires the host class to provide: ``controller``, ``preferences_controller``,
    ``page_label``, ``previous_page_button``, ``next_page_button``, and
    ``server_count_changed`` signal.
    """

    def _server_page_size(self) -> int:
        """Return the configured page size, falling back to the default.

        Returns:
            Number of servers per page, never below 1.
        """
        value = self.preferences_controller.get(  # type: ignore[attr-defined]
            "SERVER_PAGE_SIZE", DefaultConfig.SERVER_PAGE_SIZE
        )
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            return DefaultConfig.SERVER_PAGE_SIZE
        return value

    def _update_page_label(self, page_info: str) -> None:
        """Update the page label with current page information."""
        self.page_label.setText(page_info)  # type: ignore[attr-defined]

    def _update_pagination_buttons(self) -> None:
        """Update the state of pagination buttons."""
        filtered_count = self.controller.get_filtered_servers_count()  # type: ignore[attr-defined]
        total_count = self.controller.get_total_servers_count()  # type: ignore[attr-defined]
        current_page = self.controller.get_current_page_number()  # type: ignore[attr-defined]
        page_size = self.controller.get_page_size()  # type: ignore[attr-defined]
        total_pages = (filtered_count + page_size - 1) // page_size

        self.previous_page_button.setEnabled(current_page > 0)  # type: ignore[attr-defined]
        self.next_page_button.setEnabled(current_page < total_pages - 1)  # type: ignore[attr-defined]
        self.server_count_changed.emit(filtered_count, total_count)  # type: ignore[attr-defined]

    @Slot()
    def _previous_page(self) -> None:
        """Navigate to the previous page of servers."""
        self.controller.navigate_page("previous")  # type: ignore[attr-defined]

    @Slot()
    def _next_page(self) -> None:
        """Navigate to the next page of servers."""
        self.controller.navigate_page("next")  # type: ignore[attr-defined]

    def _on_header_clicked(self, column: int) -> None:
        """Handle header click for sorting servers."""
        server_list_tab = self.server_list_tab  # type: ignore[attr-defined]
        model = (
            server_list_tab.server_model
            if hasattr(server_list_tab, "server_model")
            else None
        )
        if model and column >= model.columnCount():
            return

        self.controller.sort_servers(column)  # type: ignore[attr-defined]
        sort_column, ascending = self.controller.get_current_sort_state()  # type: ignore[attr-defined]
        server_list_tab.update_sort_indicator(sort_column, ascending)
