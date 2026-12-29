"""Direct Connect request handler.

Extracted from ServerBrowserTab to isolate the direct-connect flow
(dialog, address validation, server lookup, programmatic selection).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from core.i18n import _
from core.utils.safe_logging import get_safe_logger
from gui.common.dialog_factory import DialogFactory
from gui.server_browser.direct_connect_dialog import DirectConnectDialog
from gui.server_browser.direct_connect_utils import build_direct_connect_server

logger = get_safe_logger(__name__)


class DirectConnectHandler:
    """Handles direct connect requests from the search widget.

    Args:
        theme_manager: Theme manager used for dialogs.
        preferences_controller: Preferences controller for dialogs.
        launcher_controller: Launcher controller used to find servers.
        select_server: Callback that programmatically selects a server.
        parent: Parent widget for modal dialogs.

    """

    def __init__(
        self,
        theme_manager: Any,
        preferences_controller: Any,
        launcher_controller: Any,
        select_server: Callable[[dict[str, Any]], None],
        parent: Any,
    ) -> None:
        """Initialize the DirectConnectHandler."""
        self._theme_manager = theme_manager
        self._preferences_controller = preferences_controller
        self._launcher_controller = launcher_controller
        self._select_server = select_server
        self._parent = parent

    def on_direct_connect_requested(self) -> None:
        """Handle direct connect request from the search widget."""
        logger.debug("Received direct_connect_requested signal in ServerBrowserTab.")

        dialog = DirectConnectDialog(
            theme_manager=self._theme_manager,
            preferences_controller=self._preferences_controller,
            parent=self._parent,
        )
        if dialog.exec() == DirectConnectDialog.DialogCode.Accepted:
            address = dialog.get_address()
            if not address:
                DialogFactory.warning(
                    self._parent,
                    self._theme_manager,
                    self._preferences_controller,
                    _("Direct Connect"),
                    _("Address cannot be empty."),
                )
                return

            match = re.match(r"^(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}):(\d+)$", address)
            if not match:
                DialogFactory.warning(
                    self._parent,
                    self._theme_manager,
                    self._preferences_controller,
                    _("Direct Connect"),
                    _(
                        "Invalid address format. Please use IP:Port (e.g., 127.0.0.1:2302)."
                    ),
                )
                return

            ip, port_str = match.groups()
            try:
                port = int(port_str)
                if not 1 <= port <= 65535:
                    raise ValueError("Port out of range")
                query_port = dialog.get_query_port()
                if query_port is not None and not 1 <= query_port <= 65535:
                    raise ValueError("Query port out of range")
            except ValueError:
                DialogFactory.warning(
                    self._parent,
                    self._theme_manager,
                    self._preferences_controller,
                    _("Direct Connect"),
                    _("Invalid port number."),
                )
                return

            logger.info(f"Attempting direct connect to {ip}:{port}...")
            # Find the server using the launcher controller
            server_data = self._launcher_controller.find_server_by_ip_port(ip, port)

            if server_data:
                logger.info(
                    f"Server '{server_data.get('name', 'Unknown')}' found. Displaying info."
                )
                server_data = dict(server_data)
                if query_port and not server_data.get("portQuery"):
                    server_data["portQuery"] = query_port
                self._select_server(server_data)
            else:
                logger.info(
                    f"Server {ip}:{port} unknown to all sources. "
                    "Building a direct-connect entry and querying it via A2S."
                )
                self._select_server(build_direct_connect_server(ip, port, query_port))
