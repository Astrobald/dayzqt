"""Server Lookup Dialog - Server Query Interface.

Dialog for looking up a DayZ server by IP address and ports.
Displays the server details without connecting to it.
"""

from typing import Any

from PyQt6.QtWidgets import (
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from core.config.default_config import DefaultConfig
from core.i18n import _
from gui.common.base_dialog import BaseDialog


class DirectConnectDialog(BaseDialog):
    """Dialog for looking up a DayZ server by IP:Port and query port."""

    def __init__(
        self,
        theme_manager: Any | None = None,
        preferences_controller: Any | None = None,
        parent: QWidget | None = None,
    ) -> None:
        """Initialize the DirectConnectDialog."""
        if theme_manager is None:
            raise RuntimeError(
                "DirectConnectDialog requires a theme_manager. "
                "Pass theme_manager when creating the dialog."
            )
        resolved_theme_manager = theme_manager

        super().__init__(
            theme_manager=resolved_theme_manager,
            preferences_controller=preferences_controller,
            title=_("Server Lookup"),
            parent=parent,
        )

        self.setMinimumWidth(DefaultConfig.DIALOG_DIRECT_CONNECT_MIN_WIDTH)

    def _setup_content(self, main_layout: QVBoxLayout) -> None:
        """Set up the dialog content."""
        label = QLabel(_("Enter server address (e.g., 127.0.0.1:2302):"))
        main_layout.addWidget(label)

        address_row = QHBoxLayout()
        address_row.setSpacing(8)

        self.address_input = QLineEdit()
        self.address_input.setPlaceholderText(_("IP:Port"))
        address_row.addWidget(self.address_input, stretch=1)

        self.query_port_input = QLineEdit()
        self.query_port_input.setPlaceholderText(_("Query port (opt.)"))
        self.query_port_input.setMaximumWidth(140)
        self.query_port_input.setToolTip(
            _(
                "A2S query port when it differs from the game port.\n"
                "Leave empty if the server answers queries on the game port."
            )
        )
        address_row.addWidget(self.query_port_input)

        main_layout.addLayout(address_row)

        # Dialog buttons
        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        main_layout.addWidget(button_box)

    def get_address(self) -> str:
        """Return the address entered by the user."""
        # .text() returns str, .strip() returns str, so the return type is correct.
        return self.address_input.text().strip()

    def get_query_port(self) -> int | None:
        """Return the optional A2S query port, or None when left empty.

        Raises:
            ValueError: When the entered text is not a valid integer.
        """
        text = self.query_port_input.text().strip()
        if not text:
            return None
        return int(text)
