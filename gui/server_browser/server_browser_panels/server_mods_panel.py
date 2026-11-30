"""Right panel hosting the mods list and the launch flow state machine."""

from __future__ import annotations

import asyncio
import contextlib
import time
from concurrent.futures import Future
from enum import Enum, auto
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QTimer
from PyQt6.QtCore import pyqtSignal as Signal
from PyQt6.QtCore import pyqtSlot as Slot
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.config.default_config import DefaultConfig
from core.i18n import _
from core.interfaces.infrastructure_interfaces import (
    IAsyncRuntime,
    IPreferencesController,
)
from core.interfaces.mod_interfaces import IModMetadataProvider
from core.interfaces.mod_management_interface import IModManagementController
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.utils.async_helpers import FutureCancelledError, unwrap_future_result
from core.utils.safe_logging import get_safe_logger
from core.utils.thread_safe_flag import ThreadSafeFlag
from gui.common.launch_progress_panel import LaunchProgressPanel
from gui.server_browser.server_mods_list_widget import ServerModsListWidget
from gui.theme.colors import action_button_color, current_palette
from gui.theme.palette_engine import PaletteEngine

if TYPE_CHECKING:
    from core.interfaces.mod_interfaces import IModLockService

logger = get_safe_logger(__name__)


class LaunchFlowState(Enum):
    """States of the single action button in the right panel."""

    NO_SERVER = auto()
    PLAY = auto()
    INSTALL_MODS = auto()
    UPDATE_MODS = auto()
    PREPARING = auto()
    CONNECT = auto()
    RUNNING = auto()
    WAITING = auto()


class ServerModsPanel(QWidget):
    """Right panel hosting the mods list, the embedded launch progress view.

    and the single state action button driving the launch flow:
    Play DayZ -> Connect to Server.
    """

    launch_requested = Signal()
    connect_requested = Signal()
    preparation_cancelled = Signal()
    _dayz_running_checked = Signal(bool)

    # States whose action requires reachable Steam services (launch prep,
    # mod downloads, final connect). Transient states (PREPARING, WAITING,
    # RUNNING) and NO_SERVER are left untouched by the degraded-mode gate.
    _STEAM_GATED_STATES = frozenset(
        {
            LaunchFlowState.PLAY,
            LaunchFlowState.INSTALL_MODS,
            LaunchFlowState.UPDATE_MODS,
            LaunchFlowState.CONNECT,
        }
    )

    def __init__(
        self,
        mod_metadata_provider: IModMetadataProvider,
        steam_integration_service: ISteamIntegrationService,
        workshop_display_service: Any,
        preferences_controller: IPreferencesController,
        mod_management_controller: IModManagementController | None = None,
        theme_manager: Any = None,
        launcher_controller: Any = None,
        mod_lock_service: IModLockService | None = None,
        async_runtime: IAsyncRuntime | None = None,
        parent: QWidget | None = None,
    ) -> None:
        """Initialize the ServerModsPanel."""
        if theme_manager is None:
            raise ValueError("ServerModsPanel requires a theme_manager")
        super().__init__(parent)
        self._preferences_controller = preferences_controller
        self._async_runtime = async_runtime
        self._state = LaunchFlowState.NO_SERVER
        self._services_available: bool = True
        self._launch_in_progress_flag = ThreadSafeFlag()
        self._connect_in_progress = False
        self._process_check_in_flight = False
        self._launch_grace_until: float = 0.0
        self._LAUNCH_GRACE_SECONDS: float = 15.0
        self._current_server: dict[str, Any] | None = None
        self._launcher_controller: Any | None = launcher_controller
        self._mod_lock_service: IModLockService | None = mod_lock_service

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.stack = QStackedWidget()

        self.widget = ServerModsListWidget(
            mod_metadata_provider=mod_metadata_provider,
            steam_integration_service=steam_integration_service,
            workshop_display_service=workshop_display_service,
            preferences_controller=preferences_controller,
            mod_management_controller=mod_management_controller,
            mod_lock_service=mod_lock_service,
            async_runtime=async_runtime,
            theme_manager=theme_manager,
            parent=self,
        )
        self.stack.addWidget(self.widget)

        self.progress_panel = LaunchProgressPanel(
            mod_metadata_provider=mod_metadata_provider,
            steam_integration_service=steam_integration_service,
            workshop_display_service=workshop_display_service,
            parent=self,
        )
        self.stack.addWidget(self.progress_panel)
        theme_manager.register_theme_change_callback(
            self.progress_panel._apply_theme_colors
        )

        layout.addWidget(self.stack, 1)

        # Checkbox to show/hide the launch progress panel (disabled by default)
        self.show_launch_progress_checkbox = QCheckBox(_("Show launch progress"))
        self.show_launch_progress_checkbox.setToolTip(
            _(
                "<div>"
                "<b>Show launch progress</b><br>"
                "<br>"
                "Check this box to display the detailed progress panel<br>"
                "during game launch (mod downloads, prerequisite checks, etc.).<br>"
                "<br>"
                "<i>Unchecked by default for a faster launch.</i>"
                "</div>"
            )
        )
        self.show_launch_progress_checkbox.setChecked(
            self._preferences_controller.get("SHOW_LAUNCH_PROGRESS_PANEL", False)
        )
        self.show_launch_progress_checkbox.toggled.connect(
            self._on_show_launch_progress_toggled
        )
        checkbox_container = QWidget()
        checkbox_layout = QHBoxLayout(checkbox_container)
        checkbox_layout.setContentsMargins(5, 0, 5, 0)
        checkbox_layout.addWidget(self.show_launch_progress_checkbox)
        layout.addWidget(checkbox_container)

        # Single state action button (outside the stacked pages).
        # Wrapped with 5px side/bottom margins to align its width with
        # the inset content above (mod table / progress bar), which both
        # use 5px layout margins inside the stacked pages.
        self.action_button = QPushButton()
        self.action_button.setProperty("class", "primary")
        self._theme_manager = theme_manager
        self.action_button.clicked.connect(self._on_action_clicked)
        button_container = QWidget()
        button_layout = QHBoxLayout(button_container)
        button_layout.setContentsMargins(5, 0, 5, 5)
        button_layout.addWidget(self.action_button)
        layout.addWidget(button_container)

        self._theme_manager.register_theme_change_callback(self.update_theme)
        self.update_theme()

        self.progress_panel.launch_ready.connect(self._on_launch_ready)
        self.progress_panel.launch_error.connect(self._on_launch_error)
        self.progress_panel.game_launched.connect(self._on_game_launched)

        self._dayz_running_checked.connect(self._on_dayz_running_checked)

        self.widget.mods_status_changed.connect(self._update_action_button_state)

        self._process_timer = QTimer(self)
        self._process_timer.setInterval(2000)
        self._process_timer.timeout.connect(self._check_game_process)
        self._process_timer.start()

        self._set_state(LaunchFlowState.NO_SERVER)

    def update_theme(self) -> None:
        """Re-apply the action-button colors on theme change.

        Re-running ``_set_state`` keeps the status colours (red/yellow) for the
        Stop/Waiting states while refreshing the default fill (accent on Native)
        for the Play/Connect states. The launch progress panel is refreshed too.
        """
        self._set_state(self._state)
        with contextlib.suppress(Exception):
            self.progress_panel._apply_theme_colors()

    @property
    def _launch_in_progress(self) -> bool:
        """Get the launch-in-progress flag (thread-safe, AP #9)."""
        return self._launch_in_progress_flag.value

    @_launch_in_progress.setter
    def _launch_in_progress(self, value: bool) -> None:
        """Set the launch-in-progress flag (thread-safe)."""
        self._launch_in_progress_flag.value = value

    def update_mods(self, server: dict[str, Any]) -> None:
        """Update mods for the selected server and reset the launch flow."""
        if self._connect_in_progress and self._is_same_server(server):
            # The final launch is in flight: a same-server refresh must not
            # recompute the action state (CONNECT would degrade to PLAY and
            # offer a duplicate launch that cancels the running one) nor swap
            # the progress view back to the mods widget mid-connect.
            return
        if self._launch_in_progress and self._is_same_server(server):
            # Ignore background refreshes of the same server while a launch
            # preparation is in progress (keep the progress view visible).
            return

        if self._launch_in_progress:
            # Server changed during an active preparation: cancel it
            self._launch_in_progress = False
            # Restore all mod status cells when cancelling
            self.widget._progress_handlers.restore_all_mod_statuses()
            self.preparation_cancelled.emit()

        self._current_server = server
        self.stack.setCurrentWidget(self.widget)
        self.widget.update_mods(server)
        self._update_action_button_state()

    def _update_action_button_state(self) -> None:
        """Update the action button state based on current mod status.

        WAITING/RUNNING are owned by the game-process check: a mod-status
        refresh must not downgrade the button back to "Play DayZ" while
        DayZ is launching or running (that would offer a clickable
        duplicate launch until the next 2s process probe repairs it).
        State-machine transitions that must recompute regardless use
        ``_apply_mod_status_state`` directly.
        """
        if self._state in (LaunchFlowState.WAITING, LaunchFlowState.RUNNING):
            return
        self._apply_mod_status_state()

    def _apply_mod_status_state(self) -> None:
        """Recompute the action button state from the current mod status."""
        mod_status = self.widget.get_mod_status()
        if mod_status == "install_and_update" or mod_status == "install":
            self._set_state(LaunchFlowState.INSTALL_MODS)
        elif mod_status == "update":
            self._set_state(LaunchFlowState.UPDATE_MODS)
        else:
            warning_hint = ""
            if self.widget.has_version_warnings():
                warning_hint = _(
                    "<b>\u26a0\ufe0f Version Warning:</b><br>"
                    "Some mods have version warnings.<br>"
                    "The server might still be running an older version."
                )
            self._set_state(LaunchFlowState.PLAY, warning_hint=warning_hint)

    def _is_same_server(self, server: dict[str, Any]) -> bool:
        """Check whether the given server matches the current one."""
        current = self._current_server
        if current is None:
            return False
        current_key = current.get("id") or (current.get("ip"), current.get("port"))
        new_key = server.get("id") or (server.get("ip"), server.get("port"))
        return bool(current_key) and current_key == new_key

    @Slot()
    def _on_action_clicked(self) -> None:
        """Dispatch the action button click according to the current state."""
        if not self._services_available and self._state in self._STEAM_GATED_STATES:
            return
        if self._state == LaunchFlowState.PLAY:
            self._start_launch_flow()
        elif self._state == LaunchFlowState.INSTALL_MODS:
            if self.widget.get_mod_status() == "install_and_update":
                self._start_install_and_update_mods()
            else:
                self._start_install_mods()
        elif self._state == LaunchFlowState.UPDATE_MODS:
            self._start_update_mods()
        elif self._state == LaunchFlowState.CONNECT:
            self._start_connect_flow()
        elif self._state == LaunchFlowState.WAITING:
            # Cancel waiting: reset grace period and go back to the
            # mod-status-driven state (bypasses the WAITING guard).
            self._launch_grace_until = 0.0
            self._apply_mod_status_state()
        elif self._state == LaunchFlowState.RUNNING:
            self._stop_dayz_process()

    def _start_install_mods(self) -> None:
        """Install all missing mods."""
        self._set_state(LaunchFlowState.PREPARING)
        self.widget._mod_operations.install_all_missing()

    def _start_install_and_update_mods(self) -> None:
        """Install and update all mods in a single operation."""
        self._set_state(LaunchFlowState.PREPARING)
        self.widget._mod_operations.install_and_update_all()

    def _start_update_mods(self) -> None:
        """Update all outdated mods."""
        self._set_state(LaunchFlowState.PREPARING)
        self.widget._mod_operations.update_all_outdated()

    def start_launch(self) -> None:
        """Begin the launch flow for the current server.

        Public entry for triggers outside the action button (e.g. the
        server table double-click): goes through the same state machine so
        ``_launch_in_progress`` guards and the PREPARING state apply.
        """
        self._start_launch_flow()

    def _start_launch_flow(self) -> None:
        """Show the LaunchProgressPanel and start the launch flow."""
        if self._current_server is None:
            return
        self._launch_in_progress = True
        server_name = str(self._current_server.get("name", _("Unknown")))
        if self.show_launch_progress_checkbox.isChecked():
            self.progress_panel.reset(server_name)
            self.stack.setCurrentWidget(self.progress_panel)
        self._set_state(LaunchFlowState.PREPARING)
        self.launch_requested.emit()

    def _start_connect_flow(self) -> None:
        """Request the final game launch (connect to server)."""
        self.progress_panel.log_connect_requested()
        self.action_button.setEnabled(False)
        self.action_button.setText(_("\U0001f680 Connecting..."))
        self._launch_in_progress = False
        self._connect_in_progress = True
        self.connect_requested.emit()

    @Slot()
    def _on_launch_ready(self) -> None:
        """Handle launch preparation completion."""
        # Restore all mod status cells
        self.widget._progress_handlers.restore_all_mod_statuses()

        # Update the action button state based on current mod status
        self._update_action_button_state()

        auto_connect = self._preferences_controller.get(
            "AUTO_CONNECT_WHEN_READY", DefaultConfig.AUTO_CONNECT_WHEN_READY
        )
        if auto_connect:
            self._start_connect_flow()
        else:
            self._set_state(LaunchFlowState.CONNECT)

    @Slot(str)
    def _on_launch_error(self, error_message: str) -> None:
        """Handle launch preparation or launch failure."""
        del error_message  # Details are shown in the progress panel log
        self._launch_in_progress = False
        self._connect_in_progress = False

        # Restore all mod status cells and go back to mods widget
        self.widget._progress_handlers.restore_all_mod_statuses()
        self.stack.setCurrentWidget(self.widget)

        self._update_action_button_state()

    @Slot()
    def _on_game_launched(self) -> None:
        """Game launched successfully: switch to waiting state."""
        self._connect_in_progress = False
        self._launch_grace_until = time.monotonic() + self._LAUNCH_GRACE_SECONDS
        self._set_state(LaunchFlowState.WAITING)

    def _on_show_launch_progress_toggled(self, checked: bool) -> None:
        """Persist the launch progress panel visibility preference."""
        with contextlib.suppress(AttributeError, TypeError, ValueError):
            self._preferences_controller.set("SHOW_LAUNCH_PROGRESS_PANEL", checked)
            self._preferences_controller.save_config()

    def _set_state(self, state: LaunchFlowState, warning_hint: str = "") -> None:
        """Apply text/tooltip/enabled state to the action button."""
        self._state = state
        button = self.action_button
        # Reset palette to the action-button color (Native follows the accent)
        color = action_button_color()
        palette = button.palette()
        palette.setColor(QPalette.ColorRole.Button, QColor(color))
        text_color = PaletteEngine.contrast_text(color)
        palette.setColor(QPalette.ColorRole.ButtonText, QColor(text_color))
        button.setPalette(palette)
        # Paint the default (Play/Connect) fill explicitly so the accent colour
        # is visible even after a status state cleared the inline stylesheet.
        button.setStyleSheet(f"background-color: {color}; color: {text_color};")

        if state == LaunchFlowState.NO_SERVER:
            button.setText(_("\U0001f3ae Play DayZ"))
            button.setToolTip(
                _(
                    "<div>"
                    "<b>\U0001f3ae Play DayZ</b><br>"
                    "<br>"
                    "<i>Select a server from the list first</i>"
                    "</div>"
                )
            )
            button.setEnabled(False)
        elif state == LaunchFlowState.PLAY:
            button.setText(_("\U0001f3ae Play DayZ"))
            tooltip = _(
                '<div style="text-align: left;">'
                "<b>\U0001f3ae Play DayZ</b><br>"
                "<br>"
                "<b>What it does:</b><br>"
                "• Verifies Steam and DayZ prerequisites<br>"
                "• Downloads/updates missing server mods<br>"
                "• Prepares the launch command<br>"
                "<br>"
                "<i>Nothing is launched until you click <b>Connect</b></i>"
            )
            if warning_hint:
                tooltip += "<br><br>" + warning_hint
            tooltip += "</div>"
            button.setToolTip(tooltip)
            button.setEnabled(True)
        elif state == LaunchFlowState.INSTALL_MODS:
            if self.widget.get_mod_status() == "install_and_update":
                button.setText(_("\U0001f4e5 Install & Update Mods"))
                button.setToolTip(
                    _(
                        '<div style="text-align: left;">'
                        "<b>\U0001f4e5 Install & Update Mods</b><br>"
                        "<br>"
                        "<b>What it does:</b><br>"
                        "• Downloads all missing server mods<br>"
                        "• Updates outdated server mods<br>"
                        "• Validates mod integrity<br>"
                        "<br>"
                        "<i>Click to install and update mods before playing</i>"
                    )
                    + "</div>"
                )
            else:
                button.setText(_("\U0001f4e5 Install Required Mods"))
                button.setToolTip(
                    _(
                        '<div style="text-align: left;">'
                        "<b>\U0001f4e5 Install Required Mods</b><br>"
                        "<br>"
                        "<b>What it does:</b><br>"
                        "• Downloads all missing server mods<br>"
                        "• Validates mod integrity<br>"
                        "<br>"
                        "<i>Click to install mods before playing</i>"
                    )
                    + "</div>"
                )
            button.setEnabled(True)
        elif state == LaunchFlowState.UPDATE_MODS:
            button.setText(_("\U0001f504 Update Required Mods"))
            button.setToolTip(
                _(
                    '<div style="text-align: left;">'
                    "<b>\U0001f504 Update Required Mods</b><br>"
                    "<br>"
                    "<b>What it does:</b><br>"
                    "• Updates outdated server mods<br>"
                    "• Validates mod integrity<br>"
                    "<br>"
                    "<i>Click to update mods before playing</i>"
                )
                + "</div>"
            )
            button.setEnabled(True)
        elif state == LaunchFlowState.PREPARING:
            button.setText(_("\u23f3 Preparing launch..."))
            button.setToolTip(
                _(
                    "<div>"
                    "<b>\u23f3 Preparing launch...</b><br>"
                    "<br>"
                    "Verifying prerequisites and downloading mods.<br>"
                    "Please wait."
                    "</div>"
                )
            )
            button.setEnabled(False)
        elif state == LaunchFlowState.CONNECT:
            button.setText(_("\U0001f680 Connect to Server"))
            button.setToolTip(
                _(
                    "<div>"
                    "<b>\U0001f680 Connect to Server</b><br>"
                    "<br>"
                    "Launch DayZ and connect to the selected server."
                    "</div>"
                )
            )
            button.setEnabled(True)
        elif state == LaunchFlowState.RUNNING:
            button.setText(_("\U0001f6d1 Stop DayZ"))
            button.setToolTip(
                _(
                    "<div>"
                    "<b>\U0001f6d1 Stop DayZ</b><br>"
                    "<br>"
                    "Terminate the running DayZ process."
                    "</div>"
                )
            )
            button.setEnabled(True)
            # Red background for the Stop action (per Play DayZ button spec)
            stop_color = current_palette().RED
            palette = button.palette()
            palette.setColor(QPalette.ColorRole.Button, QColor(stop_color))
            text_color = PaletteEngine.get_contrasting_text_color(QColor(stop_color))
            palette.setColor(QPalette.ColorRole.ButtonText, QColor(text_color))
            button.setPalette(palette)
            button.setStyleSheet(
                f"background-color: {stop_color}; color: {text_color};"
            )

        elif state == LaunchFlowState.WAITING:
            button.setText(_("\U000023f3 Waiting DayZ"))
            button.setToolTip(
                _(
                    "<div>"
                    "<b>\U000023f3 Waiting DayZ</b><br>"
                    "<br>"
                    "Waiting for the DayZ process to start...<br>"
                    "The button will switch to <b>Stop DayZ</b> once detected.<br>"
                    "<br>"
                    "<i>Click to cancel waiting.</i>"
                    "</div>"
                )
            )
            button.setEnabled(True)
            # Apply yellow background via palette
            waiting_color = current_palette().YELLOW
            palette = button.palette()
            palette.setColor(QPalette.ColorRole.Button, QColor(waiting_color))
            text_color = PaletteEngine.get_contrasting_text_color(QColor(waiting_color))
            palette.setColor(QPalette.ColorRole.ButtonText, QColor(text_color))
            button.setPalette(palette)
            button.setStyleSheet(
                f"background-color: {waiting_color}; color: {text_color};"
            )

        # Degraded mode: Steam-dependent actions are disabled while services
        # are unreachable. The logical state is preserved so the normal
        # rendering resumes when connectivity returns.
        if not self._services_available and self._state in self._STEAM_GATED_STATES:
            button.setEnabled(False)
            button.setToolTip(self._offline_tooltip())

    @staticmethod
    def _offline_tooltip() -> str:
        """Tooltip shown on Steam-gated actions while services are down."""
        return _(
            '<div style="text-align: left;">'
            "<b>\u26a0 Steam services unreachable</b><br>"
            "<br>"
            "No internet connection or Steam services are unavailable.<br>"
            "Game launch and mod downloads are disabled."
            "</div>"
        )

    def set_services_available(self, available: bool) -> None:
        """Enable/disable Steam-dependent actions on reachability changes."""
        if self._services_available == available:
            return
        self._services_available = available
        self.widget.set_services_available(available)
        if self._state in self._STEAM_GATED_STATES:
            # Re-render the CURRENT state: _update_action_button_state()
            # would recompute from mod status and silently downgrade
            # CONNECT (or INSTALL/UPDATE) back to PLAY on a connectivity
            # flap, forcing the user to redo the whole preparation.
            self._set_state(self._state)

    @Slot()
    def _check_game_process(self) -> None:
        """Schedule a DayZ process probe without blocking the GUI thread."""
        if self._launcher_controller is None:
            return
        if self._state not in (
            LaunchFlowState.PLAY,
            LaunchFlowState.INSTALL_MODS,
            LaunchFlowState.UPDATE_MODS,
            LaunchFlowState.CONNECT,
            LaunchFlowState.RUNNING,
            LaunchFlowState.WAITING,
        ):
            return
        if self._process_check_in_flight:
            return
        self._process_check_in_flight = True
        try:
            if self._async_runtime is None:
                raise RuntimeError("AsyncRuntime not available")
            future = self._async_runtime.submit_coroutine(
                asyncio.to_thread(self._launcher_controller.is_dayz_running)
            )
        except RuntimeError:
            # AsyncRuntime already stopped (shutdown ordering).
            self._process_check_in_flight = False
            return
        future.add_done_callback(self._on_process_check_done)

    def _on_process_check_done(self, future: Future[bool]) -> None:
        """Forward the probe result to the GUI thread via signal."""
        try:
            running = bool(unwrap_future_result(future))
        except FutureCancelledError:
            running = False
        except Exception:
            logger.debug("DayZ process check failed", exc_info=True)
            running = False
        with contextlib.suppress(RuntimeError):
            # Panel may already be destroyed.
            self._dayz_running_checked.emit(running)

    @Slot(bool)
    def _on_dayz_running_checked(self, is_running: bool) -> None:
        """Apply the probed process state to the launch flow."""
        self._process_check_in_flight = False
        if self._state == LaunchFlowState.WAITING:
            if is_running:
                self._launch_grace_until = 0.0
                self._set_state(LaunchFlowState.RUNNING)
            elif time.monotonic() >= self._launch_grace_until:
                # Grace period expired without detecting the process:
                # show the Launch Progress Panel for diagnostics and error label
                self._launch_grace_until = 0.0
                self._set_state(LaunchFlowState.PLAY)
                self.action_button.setText(_("\U000026a0 DayZ not detected"))
                self.action_button.setToolTip(
                    _(
                        "<div>"
                        "<b>\U000026a0 DayZ not detected</b><br>"
                        "<br>"
                        "The game process was not detected after launching.<br>"
                        "Check the Launch Progress Panel for details."
                        "</div>"
                    )
                )
                self.action_button.setEnabled(True)
                error_color = current_palette().RED
                palette = self.action_button.palette()
                palette.setColor(QPalette.ColorRole.Button, QColor(error_color))
                text_color = PaletteEngine.get_contrasting_text_color(
                    QColor(error_color)
                )
                palette.setColor(QPalette.ColorRole.ButtonText, QColor(text_color))
                self.action_button.setPalette(palette)
                self.action_button.setStyleSheet(
                    f"background-color: {error_color}; color: {text_color};"
                )
                if self.show_launch_progress_checkbox.isChecked():
                    self.stack.setCurrentWidget(self.progress_panel)
        elif self._state == LaunchFlowState.RUNNING and not is_running:
            # Give Steam/DayZ time to start the process before switching back
            if time.monotonic() < self._launch_grace_until:
                return
            self._apply_mod_status_state()
        elif (
            self._state
            in (
                LaunchFlowState.PLAY,
                LaunchFlowState.INSTALL_MODS,
                LaunchFlowState.UPDATE_MODS,
                LaunchFlowState.CONNECT,
            )
            and is_running
        ):
            self._set_state(LaunchFlowState.RUNNING)

    def _stop_dayz_process(self) -> None:
        """Stop the DayZ process and return to appropriate state."""
        self._launch_grace_until = 0.0
        if self._launcher_controller is not None:
            coro = self._launcher_controller.stop_dayz_process()
            try:
                if self._async_runtime is None:
                    raise RuntimeError("AsyncRuntime not available")
                self._async_runtime.submit_coroutine(coro)
            except RuntimeError:
                # AsyncRuntime already stopped (shutdown ordering).
                coro.close()
                logger.debug("AsyncRuntime unavailable, DayZ stop skipped")
        # Force the recompute: the state is still RUNNING here, which the
        # mod-status guard would otherwise preserve.
        self._apply_mod_status_state()
