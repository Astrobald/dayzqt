"""Left panel grouping server search and filters."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import pyqtSignal as Signal
from PyQt6.QtWidgets import QVBoxLayout, QWidget

from core.controllers.launcher_controller import ILauncherController
from core.interfaces.infrastructure_interfaces import IPreferencesController
from gui.server_browser.server_filters_widget import ServerFiltersWidget
from gui.server_browser.server_search_widget import ServerSearchWidget

if TYPE_CHECKING:
    from core.types.server_filters import ServerFilters


class ServerBrowserLeftPanel(QWidget):
    """Left panel grouping search and filters."""

    server_selected_from_search = Signal(dict)
    direct_connect_requested = Signal()
    filters_changed = Signal(dict)
    clear_filters_requested = Signal()
    hide_panel_requested = Signal()
    show_panel_requested = Signal()

    def __init__(
        self,
        preferences_controller: IPreferencesController,
        launcher_controller: ILauncherController,
        server_manager_service: Any,
        parent: QWidget | None = None,
        map_filter_service: Any | None = None,
        mod_filter_service: Any | None = None,
    ) -> None:
        """Initialize the ServerBrowserLeftPanel."""
        super().__init__(parent)
        self.preferences_controller = preferences_controller
        self.launcher_controller = launcher_controller
        self.server_manager_service = server_manager_service

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.server_search_widget = ServerSearchWidget(
            launcher_controller=self.launcher_controller,
            parent=self,
            preferences_controller=self.preferences_controller,
        )
        self.server_search_widget.server_selected.connect(
            self.server_selected_from_search
        )
        self.server_search_widget.direct_connect_requested.connect(
            self.direct_connect_requested
        )
        layout.addWidget(self.server_search_widget)

        self.server_filters_widget = ServerFiltersWidget(
            preferences_controller=self.preferences_controller,
            server_manager_service=self.server_manager_service,
            parent=self,
            map_filter_service=map_filter_service,
            mod_filter_service=mod_filter_service,
        )
        self.server_filters_widget.filters_changed.connect(self.filters_changed)
        self.server_filters_widget.clear_filters_requested.connect(
            self.clear_filters_requested
        )
        layout.addWidget(self.server_filters_widget)

        layout.addStretch()

    def update_server_id_field(self, server_id: str) -> None:
        """Update server ID field in search widget."""
        self.server_search_widget.update_server_id_field(server_id)

    def update_server_ip_field(self, ip: str, port: int) -> None:
        """Update server IP/port fields in search widget."""
        self.server_search_widget.update_server_ip_field(ip, port)

    def restore_filters(self) -> None:
        """Restore the filter state from preferences."""
        self.server_filters_widget.restore_filters()

    def save_filters(self) -> None:
        """Persist the filter state to preferences."""
        self.server_filters_widget.save_filters()

    def clear_all_filters(self) -> None:
        """Clear all filters."""
        self.server_filters_widget.clear_all_filters()

    def get_current_filters(self) -> ServerFilters:
        """Return the currently applied filters."""
        return self.server_filters_widget.get_current_filters()
