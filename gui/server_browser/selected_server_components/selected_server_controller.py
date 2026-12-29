"""Controller for selected server logic.

This module orchestrates the selection and management logic for servers,
separated from the UI to follow the View / Controller / Service pattern.
"""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QObject
from PyQt6.QtCore import pyqtSignal as Signal

from core.utils.safe_logging import get_safe_logger
from gui.server_browser.selected_server_components.current_server_data import (
    CurrentServerData,
)
from gui.server_browser.selected_server_validator import (
    ISelectedServerValidator,
    SelectedServerValidator,
)

logger = get_safe_logger(__name__)


class ServerUpdateError(Exception):
    """Exception raised when server data update fails."""


class SelectedServerController(QObject):
    """Controller for selected server logic.

    Holds the selected-server state and forwards user actions to the view
    through signals.

    Signals:
        server_selected: Emitted when a server is selected
        server_save_requested: Emitted when user requests to save
        launch_steam_requested: Emitted when Steam launch is requested
        external_link_requested: Emitted when an external link should open
    """

    server_selected = Signal(dict)
    server_save_requested = Signal(dict)
    launch_steam_requested = Signal()
    external_link_requested = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        """Initialize the selected server controller.

        Args:
            parent: Parent QObject

        """
        super().__init__(parent)
        self._current_server: dict[str, Any] | None = None
        self._current_server_data = CurrentServerData()
        self._final_mod_ids: list[str] | None = None
        self._validator: ISelectedServerValidator = SelectedServerValidator()

    @property
    def _current_selected_server_full_data(self) -> dict[str, Any] | None:
        """Get the current full server data (live reference)."""
        return self._current_server_data.get()

    @_current_selected_server_full_data.setter
    def _current_selected_server_full_data(self, server: dict[str, Any] | None) -> None:
        """Set (or clear with None) the current full server data."""
        self._current_server_data.set(server)

    def select_server(self, server: dict[str, Any]) -> None:
        """Select a server.

        Args:
            server: Server data dictionary

        """
        if not self._validator.validate_server_data(server):
            logger.warning(
                f"Invalid server data, skipping update for server: {server.get('name', 'Unknown')}"
            )
            return

        self._current_server = server
        self._current_selected_server_full_data = server
        logger.debug(f"Server selected: {server.get('name', 'Unknown')}")
        self.server_selected.emit(server)

    def request_save(self) -> None:
        """Request server save."""
        server = self._current_selected_server_full_data or self._current_server
        if server is not None:
            self.server_save_requested.emit(server)

    def request_launch_steam(self) -> None:
        """Request Steam launch."""
        self.launch_steam_requested.emit()

    def request_external_link(self, url: str) -> None:
        """Request opening an external link.

        Args:
            url: URL to open

        """
        self.external_link_requested.emit(url)

    @property
    def current_selected_server_full_data(self) -> dict[str, Any] | None:
        """Get the current full server data."""
        return self._current_selected_server_full_data
