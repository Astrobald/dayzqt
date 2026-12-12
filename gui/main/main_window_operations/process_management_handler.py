"""MainWindow operations handlers - extracted from MainWindow for better organization.

This module contains the handler classes that manage specific operations
in the main window, reducing its complexity and improving maintainability.

Classes:
    ModOperationsHandler: Handles mod-related menu actions (force update, clean unused)
    AcfManagementHandler: Handles ACF file management operations
    SettingsApplier: Applies settings changes in real-time
    ServerSourceHandler: Handles server source configuration changes
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import QCoreApplication, QObject, QThread, pyqtSignal
from PyQt6.QtCore import pyqtSlot as Slot
from PyQt6.QtWidgets import QApplication

from core.i18n import _
from core.interfaces.infrastructure_interfaces import IAsyncRuntime
from core.utils.async_helpers import FutureCancelledError, unwrap_future_result
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class _LogSignals(QObject):
    """Marshals log appends back to the GUI thread.

    ``Future.add_done_callback`` callbacks run on the AsyncRuntime thread;
    emitting a signal whose receiver lives on the GUI thread queues the
    delivery automatically.
    """

    message = pyqtSignal(str)


class _DialogSignals(QObject):
    """Marshals result dialogs back to the GUI thread.

    Same rationale as ``_LogSignals``: the AsyncRuntime thread has no Qt
    event loop, so ``GUIBridgeService`` cannot be invoked from there.
    """

    warning = pyqtSignal(str, str)
    information = pyqtSignal(str, str)


class ProcessManagementHandler:
    """Handles process management operations.

    Args:
        launcher_controller: Controller for game launching.
        append_log: Callback to append log messages.
        gui_bridge_service: Service used to interact with the user.
        async_runtime: Async runtime service for submitting coroutines.
        cancel_launch_preparation: Optional callback cancelling any
            in-progress launch preparation before processes are stopped.

    """

    def __init__(
        self,
        launcher_controller: Any,
        append_log: Callable[[str], None],
        gui_bridge_service: Any,
        async_runtime: IAsyncRuntime,
        cancel_launch_preparation: Callable[[], None] | None = None,
    ) -> None:
        """Initialize the ProcessManagementHandler."""
        self._launcher_controller = launcher_controller
        self._append_log = append_log
        self._gui_bridge_service = gui_bridge_service
        self._async_runtime = async_runtime
        self._cancel_launch_preparation = cancel_launch_preparation
        self._log_signals = _LogSignals()
        self._log_signals.message.connect(self._append_log)
        self._dialog_signals = _DialogSignals()
        self._dialog_signals.warning.connect(self._show_warning_result)
        self._dialog_signals.information.connect(self._show_information_result)

    def _deliver_dialog(self, kind: str, title: str, message: str) -> None:
        """Show a result dialog, marshalling to the GUI thread if needed."""
        app: QCoreApplication | None = QApplication.instance()
        if app is None or QThread.currentThread() == app.thread():
            self._show_result_dialog(kind, title, message)
        elif kind == "warning":
            self._dialog_signals.warning.emit(title, message)
        else:
            self._dialog_signals.information.emit(title, message)

    def _show_result_dialog(self, kind: str, title: str, message: str) -> None:
        """Show a result dialog through the GUI bridge (GUI thread only)."""
        gui_bridge = self._gui_bridge_service
        if gui_bridge is None:
            return
        if kind == "warning":
            gui_bridge.show_warning(title, message, None)
        else:
            gui_bridge.show_information(title, message, None)

    def _show_warning_result(self, title: str, message: str) -> None:
        """Slot for the queued warning dialog signal."""
        self._show_result_dialog("warning", title, message)

    def _show_information_result(self, title: str, message: str) -> None:
        """Slot for the queued information dialog signal."""
        self._show_result_dialog("information", title, message)

    @Slot()
    def on_stop_dayz_clicked(self, parent: Any) -> None:
        """Handle the stop DayZ process menu action."""
        try:
            gui_bridge = self._gui_bridge_service

            reply = gui_bridge.show_confirmation(
                _("Stop DayZ Process"),
                _(
                    "Are you sure you want to stop all DayZ processes?\n\n"
                    "\u26a0\ufe0f Warning: Any unsaved progress in-game will be lost."
                ),
                parent,
            )

            if reply:
                # Cancel any in-progress preparation first so its token
                # stops downloads instead of completing into a launch.
                if self._cancel_launch_preparation is not None:
                    try:
                        self._cancel_launch_preparation()
                    except (RuntimeError, OSError, ValueError) as exc:
                        logger.warning(
                            "Failed to cancel launch preparation on stop: %s", exc
                        )
                future = self._async_runtime.submit_coroutine(
                    self._launcher_controller.stop_dayz_process()
                )

                def _on_stop_done(fut: Any) -> None:
                    try:
                        result = unwrap_future_result(fut)
                    except FutureCancelledError:
                        logger.debug("DayZ stop request cancelled")
                        return
                    except (
                        Exception
                    ) as exc:  # pylint: disable=broad-exception-caught  # Future boundary: any coroutine error must reach the user
                        logger.error("Failed to stop DayZ processes: %s", exc)
                        self._log_signals.message.emit(
                            _("\u274c Failed to stop DayZ processes")
                        )
                        self._deliver_dialog(
                            "warning",
                            _("Failed"),
                            _(
                                "Failed to stop DayZ processes. "
                                "Check logs for details."
                            ),
                        )
                        return

                    if result:
                        self._log_signals.message.emit(
                            _("\U0001f6d1 DayZ processes stopped successfully")
                        )
                        self._deliver_dialog(
                            "information",
                            _("Success"),
                            _("DayZ processes have been stopped."),
                        )
                    else:
                        self._log_signals.message.emit(
                            _("\u274c Failed to stop DayZ processes")
                        )
                        self._deliver_dialog(
                            "warning",
                            _("Failed"),
                            _(
                                "Failed to stop DayZ processes. "
                                "Check logs for details."
                            ),
                        )

                future.add_done_callback(_on_stop_done)
        except (
            RuntimeError,
            OSError,
            subprocess.SubprocessError,
            TimeoutError,
        ) as e:
            logger.error(f"Failed to stop DayZ process: {e}")
            self._append_log(_("\u274c Failed to stop DayZ process: {}").format(e))
