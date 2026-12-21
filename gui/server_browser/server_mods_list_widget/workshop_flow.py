"""Steam Workshop launch flow for ServerModsListWidget.

Extracted from ``main.py`` as a mixin: opening a workshop page first
probes whether Steam is running, offering to launch it when needed.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import Future
from typing import TYPE_CHECKING, Any

from PyQt6.QtWidgets import QMessageBox

from core.async_runtime import AsyncRuntime
from core.i18n import _
from core.utils.async_helpers import safe_create_task
from core.utils.safe_logging import get_safe_logger
from gui.common.background_tasks import background_tasks

if TYPE_CHECKING:
    from gui.server_browser.server_mods_list_widget.mod_operations import (
        ModOperations,
    )

logger = get_safe_logger(__name__)


class WorkshopFlowMixin:
    """Workshop page opening with Steam running-state handling."""

    # Type-only attribute contracts provided by ServerModsListWidget.
    steam_integration_service: Any
    _steam_state_checked: Any  # pyqtSignal(str, bool)
    _workshop_open_failed: Any  # pyqtSignal(str)
    _mod_operations: ModOperations
    _async_runtime: Any
    _create_message_box: Callable[..., Any]
    _show_message_box: Callable[..., None]

    def _on_open_server_mod_workshop(self, mod_id: str) -> None:
        """Open the Steam Workshop page for the specified mod."""
        runtime = (
            self._async_runtime if self._async_runtime is not None else AsyncRuntime()
        )

        try:
            future: Future[bool] = runtime.submit_coroutine(
                self.steam_integration_service.is_steam_running()
            )
        except RuntimeError:
            self._on_steam_state_checked(mod_id, False)
            return

        def _on_check_done(fut: Future[bool]) -> None:
            try:
                is_running = bool(fut.result()) if not fut.cancelled() else False
            except (
                Exception
            ):  # pylint: disable=broad-exception-caught  # Steam check failure must not block the workshop open flow
                is_running = False
            # Emitting on self (a GUI-thread QObject) from the AsyncRuntime
            # thread queues the delivery to the GUI thread automatically.
            self._steam_state_checked.emit(mod_id, is_running)

        future.add_done_callback(_on_check_done)

    def _on_steam_state_checked(self, mod_id: str, is_running: bool) -> None:
        """Continue the workshop open flow once the Steam check resolves."""
        if not is_running:
            reply = self._create_message_box(
                QMessageBox.Icon.Question,
                _("Steam not detected"),
                _("Steam is not running.\nDo you want to launch Steam?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            ).exec()
            if reply == QMessageBox.StandardButton.Yes:
                task = safe_create_task(self._async_launch_and_open(mod_id))
                if task is not None:
                    background_tasks.add(task)
                    task.add_done_callback(background_tasks.discard)
                if task is None:
                    logger.error("Failed to launch Steam (no running event loop)")
                    self._show_message_box(
                        QMessageBox.Icon.Warning,
                        _("Steam"),
                        _("Unable to launch Steam."),
                    )
            return

        self._mod_operations.open_workshop_page(mod_id)

    def _on_workshop_open_failed(self, mod_id: str) -> None:
        """Report a failed Workshop page open on the GUI thread."""
        self._show_message_box(
            QMessageBox.Icon.Warning,
            _("Workshop"),
            _("Unable to open the Workshop page for mod {}.").format(mod_id),
        )

    async def _async_launch_and_open(self, mod_id: str) -> None:
        """Launch Steam and open the workshop page when ready."""
        try:
            await self.steam_integration_service.launch_steam()
            await asyncio.sleep(5)
            self._mod_operations.open_workshop_page(mod_id)
        except (AttributeError, RuntimeError, OSError, ValueError) as e:
            logger.error(f"Failed to launch Steam and open workshop: {e}")
            self._show_message_box(
                QMessageBox.Icon.Critical,
                _("Error"),
                _("Unable to open the Workshop page for mod {}.\n{}").format(mod_id, e),
            )
