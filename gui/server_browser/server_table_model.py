"""Server Table Model - QAbstractTableModel for Server List.

Custom model for QTableView that provides lazy loading and efficient
data management for server lists with support for favorite highlighting.
"""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QAbstractTableModel, QCoreApplication, QModelIndex, Qt
from PyQt6.QtGui import QBrush, QColor

from core.i18n import _
from core.interfaces.geolocation_interfaces import ICountryResolver
from core.interfaces.infrastructure_interfaces import (
    IPreferencesController,
    IServerManagerService,
)
from gui.theme.colors import ThemePalette, current_palette

from .selected_server_cache import ISelectedServerCache
from .server_flags import is_server_passworded
from .server_tooltip import build_server_tooltip


class ServerTableModel(QAbstractTableModel):
    """Custom model for server table data with lazy loading and favorite highlighting."""

    def __init__(
        self,
        server_manager_service: IServerManagerService,
        headers: list[str] | None = None,
        parent: Any = None,
        mods_cache: ISelectedServerCache | None = None,
        preferences_controller: IPreferencesController | None = None,
        country_resolver: ICountryResolver | None = None,
        palette: ThemePalette | None = None,
    ) -> None:
        """Initialize the ServerTableModel."""
        super().__init__(parent)
        self._palette = palette if palette is not None else current_palette()
        self._server_manager_service = server_manager_service
        self._servers: list[dict[str, Any]] = []
        self._headers = headers or [
            "Fav",
            "Rank",
            "Name",
            "Players",
            "Country",
            "Address",
            "Mods",
        ]
        self._mods_cache = mods_cache
        self._preferences_controller = preferences_controller
        # Stable country store: survives dict copies/merges that wipe the
        # in-band "country" field. Falls back to the dict value when empty.
        self._country_resolver = country_resolver
        self._theme_colors = self._init_theme_colors()

    def _init_theme_colors(self) -> dict[str, QBrush | None]:
        """Initialize theme colors for favorite highlighting."""
        colors: dict[str, QBrush | None] = {
            "fav_bg": None,
            "fav_fg": None,
            "default_bg": None,  # Don't override default background
            "default_fg": None,  # Don't override default text color
        }

        # Try theme's primary color first
        if self._preferences_controller:
            from gui.common.theme_manager import ThemeManager

            try:
                theme_manager = ThemeManager(self._preferences_controller)
                primary_color = theme_manager.get_primary_color()

                if primary_color:
                    colors["fav_bg"] = QBrush(
                        QColor(
                            primary_color.red(),
                            primary_color.green(),
                            primary_color.blue(),
                            50,
                        )
                    )
                    return colors
            except (AttributeError, RuntimeError, OSError, ValueError, TypeError):
                pass

        # Fallback to semantic colors
        if (fav_bg := self._palette.SERVER_LIST_FAVORITE_BG) is not None:
            colors["fav_bg"] = QBrush(
                QColor(int(fav_bg[0]), int(fav_bg[1]), int(fav_bg[2]), int(fav_bg[3]))
            )
        else:
            # Use system highlight color
            from PyQt6.QtGui import QPalette
            from PyQt6.QtWidgets import QApplication

            app: QCoreApplication | None = QApplication.instance()
            if app and isinstance(app, QApplication):
                highlight_color = app.palette().color(QPalette.ColorRole.Highlight)
                colors["fav_bg"] = QBrush(
                    QColor(
                        highlight_color.red(),
                        highlight_color.green(),
                        highlight_color.blue(),
                        50,
                    )
                )
            else:
                colors["fav_bg"] = QBrush(QColor("#6cabcd66"))

        if (fav_fg := self._palette.SERVER_LIST_FAVORITE_FG) is not None:
            colors["fav_fg"] = QBrush(
                QColor(int(fav_fg[0]), int(fav_fg[1]), int(fav_fg[2]))
            )
        else:
            colors["fav_fg"] = QBrush(QColor("#ffffff"))

        return colors

    def refresh_theme_colors(self) -> None:
        """Refresh theme colors when theme changes."""
        self._palette = current_palette()
        self._theme_colors = self._init_theme_colors()
        self.layoutChanged.emit()

    def rowCount(self, parent: QModelIndex | None = None) -> int:
        """Return the number of rows in the model."""
        return len(self._servers)

    def columnCount(self, parent: QModelIndex | None = None) -> int:
        """Return the number of columns in the model."""
        return len(self._headers)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        """Return data for the given index and role."""
        if not index.isValid():
            return None

        row = index.row()
        col = index.column()

        if row >= len(self._servers) or col >= len(self._headers):
            return None

        server = self._servers[row]
        header = self._headers[col]

        if role == Qt.ItemDataRole.DisplayRole:
            return self._get_display_data(server, header)
        elif role == Qt.ItemDataRole.ToolTipRole:
            return self._get_tooltip_data(server, header)
        elif role == Qt.ItemDataRole.TextAlignmentRole:
            if header in ["Fav", "Rank", "Players", "Ping", "Country", "Mods"]:
                return Qt.AlignmentFlag.AlignCenter
            return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        elif role == Qt.ItemDataRole.BackgroundRole:
            is_favorited = self._server_manager_service.is_favorite(server)
            if is_favorited:
                return self._theme_colors["fav_bg"]
            # Return None to let Qt use system palette for non-favorited rows
            return None
        elif role == Qt.ItemDataRole.ForegroundRole:
            is_favorited = self._server_manager_service.is_favorite(server)
            if is_favorited and header != "Fav":
                return self._theme_colors["fav_fg"]
            if header == "Fav" and is_favorited:
                return QBrush(QColor("#FFD700"))  # Gold for favorite star
            # Return None to let Qt use system palette for normal text
            return None

        return None

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        """Return header data for the given section."""
        if (
            orientation == Qt.Orientation.Horizontal
            and role == Qt.ItemDataRole.DisplayRole
        ) and section < len(self._headers):
            return self._translate_header(self._headers[section])
        return None

    @staticmethod
    def _translate_header(header: str) -> str:
        """Translate a column header key for display."""
        translations = {
            "Fav": _("Fav"),
            "Rank": _("Rank"),
            "Name": _("Name"),
            "Players": _("Players"),
            "Country": _("Country"),
            "Address": _("Address"),
            "Mods": _("Mods"),
        }
        return translations.get(header, header)

    def set_servers(self, servers: list[dict[str, Any]]) -> None:
        """Set the server data and notify views."""
        self.beginResetModel()
        self._servers = servers
        self.endResetModel()

    def update_servers_incremental(self, new_servers: list[dict[str, Any]]) -> None:
        """Update the server list, emitting row-level notifications when possible.

        For each server, identity is the ``"id"`` key, falling back to
        ``"ip:port"`` when ``id`` is missing. When the new list has the
        same identities in the same order, the rows are refreshed in
        place and a single ``dataChanged`` signal is emitted. When the
        identity list differs, the whole model is reset via
        ``beginResetModel`` / ``endResetModel``.

        Args:
            new_servers: The new full list of server dicts.

        """
        if new_servers == self._servers:
            return

        def _key(s: dict[str, Any]) -> str:
            sid = s.get("id")
            if sid is not None:
                return f"id:{sid}"
            ip = s.get("ip", "")
            port = s.get("port", "")
            return f"addr:{ip}:{port}"

        old_keys = [_key(s) for s in self._servers]
        new_keys = [_key(s) for s in new_servers]

        if old_keys == new_keys:
            # Same set of identities in the same order: refresh in place
            # and emit dataChanged for the whole range.
            self._servers = list(new_servers)
            if self._servers:
                top_left = self.index(0, 0)
                bottom_right = self.index(
                    len(self._servers) - 1, len(self._headers) - 1
                )
                self.dataChanged.emit(top_left, bottom_right)
            return

        # Different identity list: drop everything, reload in one shot
        # (still cheaper than beginResetModel for the QTableView's
        # selection/scroll state).
        self.beginResetModel()
        self._servers = list(new_servers)
        self.endResetModel()

    def get_server(self, row: int) -> dict[str, Any] | None:
        """Get server data at the given row."""
        if 0 <= row < len(self._servers):
            return self._servers[row]
        return None

    def _get_display_data(self, server: dict[str, Any], header: str) -> str:
        """Get display data for a specific column."""
        if header == "Fav":
            is_favorited = self._server_manager_service.is_favorite(server)
            return "\u2b50" if is_favorited else "\u25cb"
        elif header == "Rank":
            api_rank = server.get("api_rank")
            if api_rank is not None:
                return str(api_rank)
            is_from_favorites = server.get("_from_favorites", False)
            if is_from_favorites:
                return _("N/A")
            return str(server.get("rank", _("N/A")))
        elif header == "Name":
            name = str(server.get("name", _("N/A")))
            if is_server_passworded(server):
                name = f"{name} \U0001f512"
            if server.get("_favorite_stale"):
                name = f"{name} \u26a0"
            return name
        elif header == "Players":
            players = server.get("players", _("N/A"))
            max_players = server.get("maxPlayers", _("N/A"))
            return f"{players!s}/{max_players!s}"
        elif header == "Country":
            resolver = self._country_resolver
            country = (
                resolver.get_country(server)
                if resolver is not None
                else server.get("country")
            )
            return str(country) if country else "..."
        elif header == "Address":
            ip = server.get("ip", "")
            port = server.get("port", "")
            return f"{ip!s}:{port!s}" if ip and port else _("N/A")
        elif header == "Mods":
            from gui.server_browser.mod_count_utils import (
                extract_mod_count,
                format_mod_count_text,
            )

            mod_status = server.get("mod_status")
            if mod_status == "UNKNOWN":
                return "..."
            mod_count = extract_mod_count(server)
            if mod_count is None and self._mods_cache:
                server_id = server.get("id", "")
                cached_mods = self._mods_cache.get_mods_cache(server_id)
                mod_count = len(cached_mods) if cached_mods else None
            return format_mod_count_text(mod_count)
        elif header == "Map":
            return str(server.get("map", _("N/A")))
        elif header == "Ping":
            ping_val = server.get("ping")
            if ping_val == 9999:
                return _("Offline")
            return str(ping_val) if ping_val is not None else _("N/A")
        return _("N/A")

    def _get_tooltip_data(self, server: dict[str, Any], header: str) -> str:
        """Get tooltip data for a specific column."""
        if header == "Fav":
            is_favorited = self._server_manager_service.is_favorite(server)
            if is_favorited:
                tooltip = _(
                    "\u2b50 Favorite Server\n\n"
                    "This server is in your favorites list."
                )
                if server.get("_favorite_stale"):
                    tooltip += _(
                        "\n\n\u26a0 Warning: this favorite could not be found "
                        "in the server source during the last refresh. Its "
                        "address may have changed."
                    )
                return tooltip
            return _(
                "\u25cb Not a favorite server\n\n"
                "Click to add this server to your favorites."
            )
        return build_server_tooltip(server, self._country_resolver)
