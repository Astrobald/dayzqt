"""Launch mixin for SelectedServerWidget."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import pyqtSlot as Slot

from core.utils.safe_logging import get_safe_logger
from gui.server_browser.selected_server_widget.url_helpers import URLHelpers

from .base_mixin import SelectedServerWidgetBase

logger = get_safe_logger(__name__)


__all__ = ["LaunchMixin"]


class LaunchMixin(SelectedServerWidgetBase):
    """Launch and URL handling methods extracted from SelectedServerWidget."""

    @Slot()
    def _on_launch_steam_clicked(self) -> None:
        """Handle Launch Steam click by delegating to controller."""
        self._controller.request_launch_steam()

    @Slot()
    def _on_save_server_clicked(self) -> None:
        """Handle save server click by delegating to controller."""
        self._controller.request_save()

    @Slot(str)
    def _on_server_name_link_clicked(self, url: str) -> None:
        """Handle server name link click."""
        if URLHelpers.is_battlemetrics_ip_port_url(url):
            self._url_helpers.resolve_and_open_battlemetrics_url(url)
        else:
            self._controller.request_external_link(url)

    def request_launch_preparation(self) -> None:
        """Start launch preparation for the currently selected server."""
        server = self._current_selected_server_full_data
        if not server:
            return

        # Always work on a copy: the preparation may store a password on the
        # dict, which must not leak into the live selection / catalogue.
        server = dict(server)
        if self._final_mod_ids is not None:
            server["final_mod_ids"] = self._final_mod_ids

        # Always prepare launch and wait for user to click "Connect to Server"
        force_check = bool(
            self.preferences_controller.get("force_mod_verification", False)
        )
        self.launch_manager.launch_dayz_preparation(server, force_check=force_check)

    def request_final_connect(self) -> None:
        """Execute the final game launch (user clicked 'Connect to Server')."""
        self.launch_manager.execute_final_connect(
            self._current_selected_server_full_data
        )

    def cancel_launch_preparation(self) -> None:
        """Cancel the launch preparation in progress, if any."""
        self.launch_manager.cancel_current_preparation()

    @Slot(object)
    def _on_battlemetrics_url_resolved(self, resolved_url: str) -> None:
        """Open the resolved BattleMetrics URL on the main thread."""
        self._url_helpers.on_battlemetrics_url_resolved(resolved_url)

    @Slot(tuple)
    def _on_battlemetrics_url_resolve_error(
        self, error_tuple: tuple[type, BaseException, Any]
    ) -> None:
        """Log BattleMetrics resolution failures without disrupting the UI."""
        self._url_helpers.on_battlemetrics_url_resolve_error(error_tuple)

    def _open_url_external(self, url: str) -> None:
        """Open URL in the system browser (_runs on main thread)."""
        self._url_helpers.open_url_external(url)
