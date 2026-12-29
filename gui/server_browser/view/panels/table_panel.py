"""Center panel grouping the server table, pagination, and progress bar."""

from __future__ import annotations

import contextlib
from typing import Any

from PyQt6.QtCore import pyqtSignal as Signal
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.config.default_config import DefaultConfig
from core.i18n import _
from core.interfaces.infrastructure_interfaces import IPreferencesController
from gui.server_browser.view.server_table_widget import ServerTableWidget


class ServerBrowserTablePanel(QWidget):
    """Center panel grouping table, pagination, and progress."""

    server_selected_from_table = Signal(dict, object)
    server_selected_cached = Signal(dict, object)
    header_clicked = Signal(int)
    favorites_changed = Signal()
    load_requested = Signal()
    load_cached_requested = Signal()
    previous_page_requested = Signal()
    next_page_requested = Signal()
    hide_panel_requested = Signal()
    hide_mods_requested = Signal()
    server_launch_requested = Signal(dict)
    clear_filters_requested = Signal()

    def __init__(
        self,
        preferences_controller: IPreferencesController,
        server_manager_service: Any,
        theme_manager: Any = None,
        parent: QWidget | None = None,
        headers: list[str] | None = None,
        country_resolver: Any | None = None,
    ) -> None:
        """Initialize the ServerBrowserTablePanel."""
        if theme_manager is None:
            raise ValueError("ServerBrowserTablePanel requires a theme_manager")
        super().__init__(parent)
        self.preferences_controller = preferences_controller
        self.server_manager_service = server_manager_service
        self._theme_manager = theme_manager
        self._country_resolver = country_resolver

        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 0, 5, 0)

        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        self.progress_bar.setRange(0, 100)
        layout.addWidget(self.progress_bar)

        pagination_layout = QHBoxLayout()

        # Show left panel button (visible when left panel is hidden)
        self.show_left_panel_button = QPushButton("<")
        self.show_left_panel_button.setToolTip(
            _("Show the left panel with search and filters.")
        )
        self.show_left_panel_button.setAccessibleName(_("Show left panel"))
        self.show_left_panel_button.setFixedSize(
            DefaultConfig.WIDGET_BUTTON_SMALL_SIZE,
            DefaultConfig.WIDGET_BUTTON_SMALL_SIZE,
        )
        pagination_layout.addWidget(self.show_left_panel_button)

        # Hide left panel button (visible when left panel is shown)
        self.hide_panel_button = QPushButton(">")
        self.hide_panel_button.setToolTip(
            _("Hide the left panel to get more space for the server list.")
        )
        self.hide_panel_button.setAccessibleName(_("Hide left panel"))
        self.hide_panel_button.clicked.connect(self.hide_panel_requested)
        self.hide_panel_button.setFixedSize(
            DefaultConfig.WIDGET_BUTTON_SMALL_SIZE,
            DefaultConfig.WIDGET_BUTTON_SMALL_SIZE,
        )
        self.hide_panel_button.setVisible(False)
        pagination_layout.addWidget(self.hide_panel_button)

        self.refresh_button = QPushButton(_("\U0001f504 Refresh List"))
        self.refresh_button.clicked.connect(self.load_requested)
        pagination_layout.addWidget(self.refresh_button)

        self.previous_page_button = QPushButton(_("\u2b05\ufe0f Previous Page"))
        self.previous_page_button.clicked.connect(self._on_previous_page)
        self.previous_page_button.setEnabled(False)
        pagination_layout.addWidget(self.previous_page_button)

        self.page_label = QLabel("1/1")
        pagination_layout.addWidget(self.page_label)

        self.next_page_button = QPushButton(_("Next Page \u27a1\ufe0f"))
        self.next_page_button.clicked.connect(self._on_next_page)
        self.next_page_button.setEnabled(False)
        pagination_layout.addWidget(self.next_page_button)

        # Show mods list button (visible when right panel is hidden)
        self.show_mods_button = QPushButton(">")
        self.show_mods_button.setToolTip(_("Show the mods list."))
        self.show_mods_button.setAccessibleName(_("Show mods list"))
        self.show_mods_button.setFixedSize(
            DefaultConfig.WIDGET_BUTTON_SMALL_SIZE,
            DefaultConfig.WIDGET_BUTTON_SMALL_SIZE,
        )
        pagination_layout.addWidget(self.show_mods_button)

        # Hide mods list button (visible when right panel is shown)
        self.hide_mods_button = QPushButton("<")
        self.hide_mods_button.setToolTip(_("Hide the mods list."))
        self.hide_mods_button.setAccessibleName(_("Hide mods list"))
        self.hide_mods_button.clicked.connect(self.hide_mods_requested)
        self.hide_mods_button.setFixedSize(
            DefaultConfig.WIDGET_BUTTON_SMALL_SIZE,
            DefaultConfig.WIDGET_BUTTON_SMALL_SIZE,
        )
        pagination_layout.addWidget(self.hide_mods_button)

        layout.addLayout(pagination_layout)

        self.server_list_tab = ServerTableWidget(
            preferences_controller=self.preferences_controller,
            server_manager_service=self.server_manager_service,
            theme_manager=self._theme_manager,
            parent=self,
            headers=headers
            or ["Fav", "Rank", "Name", "Players", "Country", "Address", "Mods"],
            country_resolver=self._country_resolver,
        )
        self.server_list_tab.load_requested.connect(self.server_selected_from_table)
        self.server_list_tab.load_cached_requested.connect(self.server_selected_cached)
        self.server_list_tab.header_clicked.connect(self.header_clicked)
        self.server_list_tab.double_clicked.connect(self.server_launch_requested)
        self.server_list_tab.clear_filters_requested.connect(
            self.clear_filters_requested
        )
        layout.addWidget(self.server_list_tab, 1)

    def _on_previous_page(self) -> None:
        """Emit signal for previous page request."""
        self.previous_page_requested.emit()

    def _on_next_page(self) -> None:
        """Emit signal for next page request."""
        self.next_page_requested.emit()

    def set_servers(self, servers: list[dict[str, Any]]) -> None:
        """Set servers in the table."""
        self.server_list_tab.set_servers(servers)

    def update_server_row(self, server: dict[str, Any]) -> None:
        """Update a server row in the table."""
        self.server_list_tab.update_server_row(server)

    def update_server_country(self, server_id: str, country: str) -> None:
        """Update country for a server row."""
        self.server_list_tab.update_server_country(server_id, country)

    def on_favorites_changed(self) -> None:
        """Handle favorites changed signal."""
        self.favorites_changed.emit()

    def save_filters(self, filters: dict[str, Any]) -> None:
        """Persist filters through the preferences controller."""
        with contextlib.suppress(AttributeError, TypeError, ValueError):
            self.preferences_controller.set("server_filters", filters)

    def load_filters(self) -> dict[str, Any]:
        """Restore previously persisted filters."""
        with contextlib.suppress(AttributeError, TypeError, ValueError):
            filters = self.preferences_controller.get("server_filters", {})
            if isinstance(filters, dict):
                return filters
        return {}
