"""Server search widget for direct IP/port lookup."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import pyqtSignal as Signal
from PyQt6.QtCore import pyqtSlot as Slot
from PyQt6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.controllers.launcher_controller import ILauncherController
from core.i18n import _
from core.utils.safe_logging import get_safe_logger
from gui.common.dialog_factory import DialogFactory
from gui.theming.font_utils import get_header_font_css

logger = get_safe_logger(__name__)


class ServerSearchWidget(QWidget):
    """Widget for finding DayZ servers by IP address and port."""

    # Signal emitted when a server is found and selected
    server_selected = Signal(dict)
    direct_connect_requested = Signal()

    def __init__(
        self,
        launcher_controller: ILauncherController,
        parent: QWidget | None = None,
        preferences_controller: Any | None = None,
    ) -> None:
        """Initialize the ServerSearchWidget.

        Args:
            launcher_controller: Controller used to look servers up by IP:port.
            parent: Parent widget.
            preferences_controller: Preferences controller driving the
                dialog appearance (custom title bar).

        """
        super().__init__(parent)
        self.launcher_controller = launcher_controller
        self.preferences_controller = preferences_controller

        self._setup_ui()

    def _setup_ui(self) -> None:
        """Initialize the user interface for the server search widget."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        # Server Search Group
        search_group = QGroupBox()
        search_group.setObjectName("search_group")
        title_label = QLabel(_("Server Search"))
        title_label.setStyleSheet(get_header_font_css(bold=True))

        search_layout = QVBoxLayout(search_group)
        # No top margin: the title label is the first layout item and must
        # not stack on top of the QGroupBox padding-top.
        search_layout.setContentsMargins(10, 0, 10, 10)
        search_layout.setSpacing(10)

        search_layout.addWidget(title_label)

        # Server IP search
        ip_label = QLabel(_("Server Address (IP:Port):"))

        # Input field and button on the same row
        input_layout = QHBoxLayout()

        self.server_ip_edit = QLineEdit()
        self.server_ip_edit.setPlaceholderText(_("e.g., 192.168.1.1:2302"))
        self.server_ip_edit.setToolTip(
            _(
                "Enter the server's IP address and game port.\n"
                "Format: IP_ADDRESS:PORT (e.g., 192.168.1.1:2302)\n"
                "The port is usually 2302 for DayZ servers.\n\n"
                "Find searches the server lists already fetched from\n"
                "Steam, DZSA and BattleMetrics — including servers hidden\n"
                "by the current filters. For a server absent from all\n"
                "lists, use the Direct Connect button instead."
            )
        )

        self.find_server_by_ip_button = QPushButton(_("Find"))
        self.find_server_by_ip_button.setToolTip(
            _(
                "Find a server in the fetched lists (Steam, DZSA,\n"
                "BattleMetrics) by IP address and port, even if it is\n"
                "hidden by the current filters. Does not connect to\n"
                "servers missing from all lists — use Direct Connect."
            )
        )
        self.find_server_by_ip_button.clicked.connect(
            self._on_find_server_by_ip_clicked
        )

        input_layout.addWidget(self.server_ip_edit)
        input_layout.addWidget(self.find_server_by_ip_button)

        search_layout.addWidget(ip_label)
        search_layout.addLayout(input_layout)

        # Direct Connect button
        self.direct_connect_button = QPushButton(_("Lookup Server..."))
        self.direct_connect_button.setToolTip(
            _(
                "Look up any DayZ server by IP address, even if it is not\n"
                "listed by Steam, DZSA or BattleMetrics.\n"
                "The server is queried directly (A2S) for its name, map,\n"
                "players and mods, then displayed in the selected server panel.\n"
                "Mod installation and connection stay manual via Play DayZ.\n\n"
                "Format: IP:GamePort — an optional A2S query port can be\n"
                "provided when it differs from the game port."
            )
        )
        self.direct_connect_button.clicked.connect(
            self._on_direct_connect_button_clicked
        )
        search_layout.addWidget(self.direct_connect_button)

        layout.addWidget(search_group)

    @Slot()
    def _on_direct_connect_button_clicked(self) -> None:
        """Handle the direct connect button click."""
        logger.debug("Direct Connect button clicked, emitting signal.")
        self.direct_connect_requested.emit()

    @Slot()
    def _on_find_server_by_ip_clicked(self) -> None:
        """Handle search by IP address and port."""
        logger.debug("Find Server by IP button clicked.")
        server_address = self.server_ip_edit.text()
        if ":" not in server_address:
            DialogFactory.warning(
                self,
                None,
                self.preferences_controller,
                _("Invalid Format"),
                _("Server address must be in IP:Port format."),
            )
            return

        ip, port_str = server_address.rsplit(":", 1)
        try:
            port = int(port_str)
        except ValueError:
            DialogFactory.warning(
                self,
                None,
                self.preferences_controller,
                _("Invalid Port"),
                _("The port must be a number."),
            )
            return

        if not ip or not 1 <= port <= 65535:
            DialogFactory.warning(
                self,
                None,
                self.preferences_controller,
                _("Invalid Format"),
                _("Please use IP:Port format with a port between 1 and 65535."),
            )
            return

        server = self.launcher_controller.find_server_by_ip_port(ip, port)
        if server:
            self.server_selected.emit(server)
            DialogFactory.information(
                self,
                None,
                self.preferences_controller,
                _("Server Found"),
                _("Server '{}' found and selected.").format(
                    server.get("name", _("Unknown"))
                ),
            )
        else:
            DialogFactory.warning(
                self,
                None,
                self.preferences_controller,
                _("Server Not Found"),
                _("Could not find a server with the specified IP and port."),
            )

    def update_server_id_field(self, server_id: str) -> None:
        """Update the ID field.

        Currently does nothing as ID fields are removed.
        """

    def update_server_ip_field(self, server_ip: str, server_port: int) -> None:
        """Update the server IP field with the current server address."""
        if server_ip and server_port:
            self.server_ip_edit.setText(f"{server_ip}:{server_port}")
        else:
            self.server_ip_edit.setText("")
