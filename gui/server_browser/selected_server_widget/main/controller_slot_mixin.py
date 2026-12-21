"""Controller slot mixin for SelectedServerWidget."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import pyqtSlot as Slot

from core.utils.async_helpers import safe_create_task
from core.utils.safe_logging import get_safe_logger
from gui.common.background_tasks import background_tasks

from .base_mixin import SelectedServerWidgetBase

logger = get_safe_logger(__name__)


__all__ = ["ControllerSlotMixin"]


class ControllerSlotMixin(SelectedServerWidgetBase):
    """Controller signal handler slots extracted from SelectedServerWidget."""

    def _connect_controller_signals(self) -> None:
        """Connect controller signals to View slots."""
        controller = self._controller
        controller.server_selected.connect(self._on_controller_server_selected)
        controller.server_save_requested.connect(
            self._on_controller_server_save_requested
        )
        controller.launch_steam_requested.connect(
            self._on_controller_launch_steam_requested
        )
        controller.external_link_requested.connect(
            self._on_controller_external_link_requested
        )

    @Slot(dict)
    def _on_controller_server_selected(self, server: dict[str, Any]) -> None:
        """Handle controller server selection signal."""
        self._current_selected_server_full_data = server

    @Slot(dict)
    def _on_controller_server_save_requested(self, server: dict[str, Any]) -> None:
        """Handle controller save request signal."""
        self.favorites_manager.toggle_favorite(server)
        is_favorited = self.favorites_manager.is_server_favorited(server)
        if is_favorited:
            self.server_saved.emit()
        # Refresh the button in both directions: after a removal it must
        # switch back to "Add to Favorite" instead of staying stale.
        if self.save_server_button:
            self.favorites_manager.update_favorite_button_state(
                self.save_server_button, server
            )

    @Slot()
    def _on_controller_launch_steam_requested(self) -> None:
        """Handle controller Steam launch request signal."""
        task = safe_create_task(self.launch_manager.launch_steam())
        if task is not None:
            background_tasks.add(task)
            task.add_done_callback(background_tasks.discard)
        if task is None:
            logger.error("Failed to launch Steam (no running event loop)")

    @Slot(str)
    def _on_controller_external_link_requested(self, url: str) -> None:
        """Handle controller external link request signal."""
        self._open_url_external(url)
