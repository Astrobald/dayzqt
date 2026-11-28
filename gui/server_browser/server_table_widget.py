"""Server table widget for the DayZ server browser."""

from __future__ import annotations

import contextlib
from typing import Any

from PyQt6.QtCore import QCoreApplication, QModelIndex, Qt
from PyQt6.QtCore import pyqtSignal as Signal
from PyQt6.QtCore import pyqtSlot as Slot
from PyQt6.QtGui import QBrush, QCloseEvent, QColor, QPalette
from PyQt6.QtWidgets import (
    QApplication,
    QHeaderView,
    QLabel,
    QMenu,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from core.i18n import _
from core.interfaces.geolocation_interfaces import ICountryResolver
from core.interfaces.infrastructure_interfaces import (
    IPreferencesController,
    IServerManagerService,
)
from gui.theme.colors import ThemePalette, current_palette

from .selected_server_cache import ISelectedServerCache, SelectedServerCache
from .server_table_model import ServerTableModel


class ServerTableWidget(QWidget):  # pylint: disable=too-many-instance-attributes
    """QTableView-based widget for the DayZ server list."""

    load_requested = Signal(dict, object)  # Changed int to object to allow None
    load_cached_requested = Signal(dict, object)  # Changed int to object to allow None
    header_clicked = Signal(int)
    sort_state_changed = Signal(int, bool)  # column, ascending
    double_clicked = Signal(dict)  # server data for direct launch
    clear_filters_requested = Signal()
    retry_requested = Signal()

    def __init__(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        preferences_controller: IPreferencesController,
        server_manager_service: IServerManagerService,
        theme_manager: Any = None,
        parent: QWidget | None = None,
        headers: list[str] | None = None,
        mods_cache: ISelectedServerCache | None = None,
        palette: ThemePalette | None = None,
        country_resolver: ICountryResolver | None = None,
    ) -> None:
        """Initialize the ServerTableWidget."""
        self._palette = palette if palette is not None else current_palette()
        super().__init__(parent)
        self.preferences_controller = preferences_controller
        self.server_manager_service = server_manager_service
        self._theme_manager = theme_manager or self._resolve_theme_manager()
        self._mods_cache: ISelectedServerCache = mods_cache or SelectedServerCache()
        self._country_resolver = country_resolver
        self._servers: list[dict[str, Any]] = []
        self._has_error: bool = False
        self._error_message: str = ""
        self._empty_state_kind: str = "filters"
        self._headers = headers or [
            "Fav",
            "Rank",
            "Name",
            "Players",
            "Country",
            "Address",
            "Mods",
        ]
        self._sort_column = -1
        self._sort_ascending = True

        # Pre-calculate styles
        self._init_styles()

        # Register for theme changes
        self._theme_manager.register_theme_change_callback(self.refresh_styles)

        self._setup_ui()

    def _resolve_theme_manager(self) -> Any:
        """Resolve the theme manager from preferences or create local instance."""
        from gui.common.theme_manager import ThemeManager

        return ThemeManager(self.preferences_controller)

    def _init_styles(self) -> None:
        """Initialize and cache style objects to avoid recreation."""
        # Get theme colors for highlighting
        theme_manager = self._theme_manager

        # Get primary color from theme
        primary_color = theme_manager.get_primary_color()

        # Use theme's primary color with transparency for favorites
        if primary_color:
            self._fav_bg_brush = QBrush(
                QColor(
                    primary_color.red(), primary_color.green(), primary_color.blue(), 50
                )
            )
            self._fav_fg_brush = None
        else:
            # Use semantic colors for native theme or fallback
            if (fav_bg := self._palette.SERVER_LIST_FAVORITE_BG) is not None:
                self._fav_bg_brush = QBrush(
                    QColor(
                        int(fav_bg[0]), int(fav_bg[1]), int(fav_bg[2]), int(fav_bg[3])
                    )
                )
            else:
                # Use system "selected" color for native theme
                app: QCoreApplication | None = QApplication.instance()
                if app and isinstance(app, QApplication):
                    # Use a lighter version of the system highlight color
                    highlight_color = app.palette().color(QPalette.ColorRole.Highlight)
                    self._fav_bg_brush = QBrush(
                        QColor(
                            highlight_color.red(),
                            highlight_color.green(),
                            highlight_color.blue(),
                            50,  # Low opacity for subtle highlighting
                        )
                    )
                else:
                    # Fallback to a light blue
                    self._fav_bg_brush = QBrush(QColor("#6cabcd66"))

            if (fav_fg := self._palette.SERVER_LIST_FAVORITE_FG) is not None:
                self._fav_fg_brush = QBrush(
                    QColor(int(fav_fg[0]), int(fav_fg[1]), int(fav_fg[2]))
                )
            else:
                # Use system default text color for native theme
                self._fav_fg_brush = QBrush(QColor("#ffffff"))

        self._default_bg_brush = QBrush()
        self._default_fg_brush = QBrush()

    def refresh_styles(self) -> None:
        """Refresh styles when theme changes in real-time."""
        self._palette = current_palette()
        # Re-initialize styles with current theme
        self._init_styles()

        # Update model's theme colors
        if hasattr(self, "server_model"):
            self.server_model.refresh_theme_colors()

    def closeEvent(self, event: QCloseEvent | None) -> None:
        """Clean up theme change callback when widget is destroyed."""
        with contextlib.suppress(AttributeError, TypeError):
            self._theme_manager.unregister_theme_change_callback(self.refresh_styles)
        super().closeEvent(event)

    def _setup_ui(self) -> None:
        """Initialize the user interface for the tab."""
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)

        self.server_table = QTableView()
        self.server_model = ServerTableModel(
            self.server_manager_service,
            self._headers,
            self,
            self._mods_cache,
            self.preferences_controller,
            country_resolver=self._country_resolver,
        )
        self.server_table.setModel(self.server_model)

        header = self.server_table.horizontalHeader()
        if header:
            for i, col_header in enumerate(self._headers):
                if col_header == "Fav":
                    header.setSectionResizeMode(i, QHeaderView.ResizeMode.Fixed)
                    self.server_table.setColumnWidth(i, 35)
                elif col_header == "Rank":
                    header.setSectionResizeMode(i, QHeaderView.ResizeMode.Fixed)
                    self.server_table.setColumnWidth(i, 45)
                elif col_header == "Name":
                    header.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch)
                elif col_header == "Players":
                    header.setSectionResizeMode(i, QHeaderView.ResizeMode.Fixed)
                    self.server_table.setColumnWidth(i, 80)
                elif col_header == "Country":
                    header.setSectionResizeMode(i, QHeaderView.ResizeMode.Fixed)
                    self.server_table.setColumnWidth(i, 60)
                elif col_header == "Address":
                    header.setSectionResizeMode(i, QHeaderView.ResizeMode.Fixed)
                    self.server_table.setColumnWidth(i, 145)
                elif col_header == "Mods":
                    header.setSectionResizeMode(i, QHeaderView.ResizeMode.Fixed)
                    self.server_table.setColumnWidth(i, 60)
                else:
                    header.setSectionResizeMode(i, QHeaderView.ResizeMode.Fixed)
                    self.server_table.setColumnWidth(i, 100)

        self.server_table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.server_table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.server_table.setSelectionMode(QTableView.SelectionMode.ExtendedSelection)

        self.server_table.clicked.connect(self.on_cell_clicked)
        self.server_table.doubleClicked.connect(self.on_cell_double_clicked)

        if header:
            header.setSortIndicatorShown(True)
            header.sectionClicked.connect(self._on_header_clicked)

        main_layout.addWidget(self.server_table)

        self._empty_state_widget = QWidget()
        empty_layout = QVBoxLayout(self._empty_state_widget)
        empty_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._empty_state_label = QLabel(_("No servers match the active filters."))
        self._empty_state_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self._empty_state_label)

        self._clear_filters_button = QPushButton(_("Reset Filters"))
        self._clear_filters_button.setToolTip(
            _(
                "<div><b>Reset Filters</b><br>"
                "Removes all active filters to show all servers.</div>"
            )
        )
        self._clear_filters_button.clicked.connect(self._on_clear_filters_requested)
        empty_layout.addWidget(self._clear_filters_button)

        self._empty_retry_button = QPushButton(_("Retry"))
        self._empty_retry_button.setToolTip(
            _("<div><b>Retry</b><br>Restarts loading the servers.</div>")
        )
        self._empty_retry_button.clicked.connect(self._on_retry_requested)
        self._empty_retry_button.setVisible(False)
        empty_layout.addWidget(self._empty_retry_button)

        self._empty_state_widget.setVisible(False)
        main_layout.addWidget(self._empty_state_widget)

        self._error_state_widget = QWidget()
        error_layout = QVBoxLayout(self._error_state_widget)
        error_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._error_state_label = QLabel(_("Error loading servers."))
        self._error_state_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        error_layout.addWidget(self._error_state_label)

        self._retry_button = QPushButton(_("Retry"))
        self._retry_button.setToolTip(
            _("<div><b>Retry</b><br>Restarts loading the servers.</div>")
        )
        self._retry_button.clicked.connect(self._on_retry_requested)
        error_layout.addWidget(self._retry_button)

        self._error_state_widget.setVisible(False)
        main_layout.addWidget(self._error_state_widget)

    def set_servers(self, servers: list[dict[str, Any]]) -> None:
        """Set the list of servers and populates with local data."""
        self._servers = servers
        self.server_model.set_servers(servers)
        self._has_error = False
        self._update_empty_state()

    def update_servers_incremental(self, servers: list[dict[str, Any]]) -> None:
        """Replace the server list using row-level diffs (preserves view state).

        See :meth:`ServerTableModel.update_servers_incremental` for details.
        Prefer this over :meth:`set_servers` on page refreshes — the view
        does not lose its selection / scroll position.

        Args:
            servers: The new full list of server dicts.

        """
        self._servers = servers
        self.server_model.update_servers_incremental(servers)
        self._has_error = False
        self._update_empty_state()

    def clear_servers(self) -> None:
        """Clear the server list."""
        self._servers = []
        self.server_model.set_servers([])
        self._has_error = False
        self._update_empty_state()

    def _update_empty_state(self) -> None:
        """Show or hide the empty/error state widget based on server count."""
        if self._has_error:
            self._error_state_widget.setVisible(True)
            self._empty_state_widget.setVisible(False)
            self.server_table.setVisible(False)
            return
        has_servers = bool(self._servers)
        self._empty_state_widget.setVisible(not has_servers)
        self._error_state_widget.setVisible(False)
        self.server_table.setVisible(has_servers)
        if not has_servers:
            is_source_empty = self._empty_state_kind == "source"
            self._empty_state_label.setText(
                _("No servers found. Check your connection or API key settings.")
                if is_source_empty
                else _("No servers match the active filters.")
            )
            self._clear_filters_button.setVisible(not is_source_empty)
            self._empty_retry_button.setVisible(is_source_empty)

    def set_empty_state_kind(self, kind: str) -> None:
        """Set which empty state to display when the server list is empty.

        Args:
            kind: ``"source"`` when the server source returned nothing,
                ``"filters"`` when active filters excluded every server.
                Unknown values fall back to ``"filters"``.

        """
        self._empty_state_kind = kind if kind in {"source", "filters"} else "filters"
        self._update_empty_state()

    def show_error_state(self, message: str = "") -> None:
        """Show the error state widget with an optional message.

        Args:
            message: Error message to display. If empty, uses default.

        """
        self._has_error = True
        if message:
            self._error_state_label.setText(message)
        self._update_empty_state()

    def hide_error_state(self) -> None:
        """Hide the error state widget and restore normal display."""
        self._has_error = False
        self._error_state_label.setText(_("Error loading servers."))
        self._update_empty_state()

    def _on_retry_requested(self) -> None:
        """Handle retry button click."""
        self.hide_error_state()
        self.retry_requested.emit()

    def _on_clear_filters_requested(self) -> None:
        """Handle request to clear filters from the empty state widget."""
        self.clear_filters_requested.emit()

    @Slot(dict)
    def update_server_row(self, updated_server: dict[str, Any]) -> None:
        """Update a single row in the table when server data is refreshed.

        (e.g. after A2S mods query completes for BattleMetrics/Steam sources).
        """
        server_id = updated_server.get("id")
        if not server_id:
            return

        row = -1
        for i, s in enumerate(self._servers):
            if s.get("id") == server_id:
                row = i
                break

        if row < 0:
            return  # server not in current list

        # Merge updated data into stored server dict (preserves unknown keys)
        self._servers[row].update(updated_server)
        # Trigger model update for the specific row
        top_left = self.server_model.index(row, 0)
        bottom_right = self.server_model.index(row, len(self._headers) - 1)
        self.server_model.dataChanged.emit(top_left, bottom_right)

    @Slot(str, str)
    def update_server_country(self, server_id: str, country_code: str) -> None:
        """Update the country for a specific server in the table."""
        for row, server_in_row in enumerate(self._servers):
            if server_in_row.get("id") == server_id:
                try:
                    country_col_index = self._headers.index("Country")
                    # Update the server data directly
                    self._servers[row]["country"] = country_code
                    # Keep the stable resolver in sync so the country survives
                    # later dict copies/merges.
                    resolver = self._country_resolver
                    if resolver is not None:
                        resolver.set_country(self._servers[row], country_code)
                    # Trigger model update for the specific cell
                    index = self.server_model.index(row, country_col_index)
                    self.server_model.dataChanged.emit(index, index)
                except ValueError:
                    # 'Country' header not found
                    pass
                break

    @Slot(dict, int)
    def on_load_clicked(self, server: dict[str, Any], _row: int) -> None:
        """Handle the load button click."""
        # Normalise display_rank before emitting
        from gui.server_browser.input_validator import InputValidator

        display_rank = InputValidator.normalize_display_rank(
            server.get("api_rank", server.get("rank"))
        )
        self.load_requested.emit(server, display_rank)

    @Slot(int)
    def _on_header_clicked(self, column: int) -> None:
        """Handle header click for sorting."""
        self.header_clicked.emit(column)

    def update_sort_indicator(self, column: int, ascending: bool) -> None:
        """Update the sort indicator in the header."""
        header = self.server_table.horizontalHeader()
        if header is None:
            return
        if column < 0:
            header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        else:
            header.setSortIndicator(
                column,
                (
                    Qt.SortOrder.AscendingOrder
                    if ascending
                    else Qt.SortOrder.DescendingOrder
                ),
            )
        # Disable default sorting as we handle it externally
        self.server_table.setSortingEnabled(False)

    def on_cell_clicked(self, index: QModelIndex) -> None:
        """Handle click on a table cell."""
        if index.isValid():
            row = index.row()
            if row < len(self._servers):
                server = self._servers[row]
                # Normalise display_rank before emitting
                from gui.server_browser.input_validator import InputValidator

                display_rank = InputValidator.normalize_display_rank(
                    server.get("api_rank", server.get("rank"))
                )
                self.load_cached_requested.emit(server, display_rank)

    def on_cell_double_clicked(self, index: QModelIndex) -> None:
        """Handle double-click on a table cell to launch the server."""
        if index.isValid():
            row = index.row()
            if row < len(self._servers):
                server = self._servers[row]
                self.double_clicked.emit(server)

    def contextMenuEvent(self, event: Any) -> None:
        """Show context menu for server table."""
        if event is None:
            return

        # indexAt() expects viewport coordinates, not widget coordinates:
        # map the event position through the table viewport first.
        viewport = self.server_table.viewport()
        if viewport is None:
            return
        viewport_pos = viewport.mapFrom(self, event.pos())
        index = self.server_table.indexAt(viewport_pos)
        if not index.isValid():
            return

        row = index.row()
        if row < 0 or row >= len(self._servers):
            return

        server = self._servers[row]
        menu = QMenu(self)

        copy_action = menu.addAction(_("Copy Address"))
        if copy_action is not None:
            copy_action.triggered.connect(lambda: self._copy_server_address(server))
        launch_action = menu.addAction(_("Launch Server"))
        if launch_action is not None:
            launch_action.triggered.connect(lambda: self.double_clicked.emit(server))

        menu.exec(event.globalPos())

    def _copy_server_address(self, server: dict[str, Any]) -> None:
        """Copy server address to clipboard."""
        ip = server.get("ip", "")
        port = server.get("port", "")
        address = f"{ip}:{port}" if port else ip

        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(address)
