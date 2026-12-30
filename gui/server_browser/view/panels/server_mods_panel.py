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
from gui.common.dialog_factory import DialogFactory
from gui.common.launch_progress_panel import LaunchProgressPanel
from gui.server_browser.server_mods_list_widget import ServerModsListWidget
from gui.theme.colors import action_button_color, current_palette
from gui.theme.palette_engine import PaletteEngine

if TYPE_CHECKING:
    from core.interfaces.mod_interfaces import IModLockService
    from gui.server_browser.selected_server_components.launch import ILaunchManager

logger = get_safe_logger(__name__)


class LaunchFlowState(Enum):
    """States of the single action button in the right panel.

    PLAY is the single entry point: clicking it installs required mods
    (if any) and launches DayZ in one step.
    """

    NO_SERVER = auto()
    PLAY = auto()
    PREPARING = auto()
    RUNNING = auto()


class ServerModsPanel(QWidget):
    """Right panel hosting the mods list, the embedded launch progress view.

    and the single state action button driving the launch flow:
    Play DayZ (installs required mods if any, then launches).
    """

    launch_requested = Signal()
    connect_requested = Signal()
    preparation_cancelled = Signal()
    cancel_after_current_download_requested = Signal()
    _dayz_running_checked = Signal(bool)

    # States whose action requires reachable Steam services (launch prep,
    # mod downloads, final connect). Transient states (PREPARING,
    # RUNNING) and NO_SERVER are left untouched by the degraded-mode gate.
    _STEAM_GATED_STATES = frozenset(
        {
            LaunchFlowState.PLAY,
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
        self._awaiting_process = False
        self._cancel_after_download = False
        self._downloads_started = False
        self._status_button_label: str | None = None
        self._process_check_in_flight = False
        self._launch_grace_until: float = 0.0
        self._LAUNCH_GRACE_SECONDS: float = 15.0
        self._stop_detect_suppress_until: float = 0.0
        self._STOP_DETECT_SUPPRESS_SECONDS: float = 5.0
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
        self.progress_panel.action_button_status.connect(self._on_action_button_status)
        self.progress_panel.action_button_status_done.connect(
            self._on_action_button_status_done
        )
        self.progress_panel.game_launched.connect(self._on_game_launched)
        self.progress_panel.downloads_started.connect(self._on_downloads_started)

        self._dayz_running_checked.connect(self._on_dayz_running_checked)

        self.widget.mods_status_changed.connect(self._update_action_button_state)

        self._process_timer = QTimer(self)
        self._process_timer.setInterval(2000)
        self._process_timer.timeout.connect(self._check_game_process)
        self._process_timer.start()

        self._set_state(LaunchFlowState.NO_SERVER)

    def update_theme(self) -> None:
        """Re-apply the action-button colors on theme change.

        Re-running ``_set_state`` keeps the status colour (red) for the
        Stop state while refreshing the default fill (accent on Native)
        for the Play state. The launch progress panel is refreshed too.
        """
        self._set_state(self._state)
        try:
            self.progress_panel._apply_theme_colors()
        except Exception:
            logger.debug(
                "Failed to apply theme colors to launch progress panel",
                exc_info=True,
            )

    @property
    def _launch_in_progress(self) -> bool:
        """Get the launch-in-progress flag (thread-safe, AP #9)."""
        return self._launch_in_progress_flag.value

    @_launch_in_progress.setter
    def _launch_in_progress(self, value: bool) -> None:
        """Set the launch-in-progress flag (thread-safe)."""
        self._launch_in_progress_flag.value = value

    def bind_launch_manager(self, launch_manager: ILaunchManager) -> None:
        """Inject the panel's progress view and mods list widget."""
        launch_manager.set_progress_view(self.progress_panel)
        launch_manager.set_server_mods_widget(self.widget)

    def update_mods(self, server: dict[str, Any]) -> None:
        """Update mods for the selected server and reset the launch flow."""
        if (
            self._connect_in_progress
            or self._awaiting_process
            or (
                self._state == LaunchFlowState.RUNNING
                and not self._is_same_server(server)
            )
        ):
            # A final launch is in flight (connect or process detection),
            # or the current server is running and the selection changes:
            # ignore selection changes until the flow resolves so the
            # in-flight server is not swapped out from under it.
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

    def _update_action_button_state(self, force: bool = False) -> None:
        """Update the action button state based on current mod status.

        RUNNING is owned by the game-process check, and an in-flight
        launch (preparation or final connect) owns the button until its
        completion handler clears the launch flags and recomputes: a
        mod-status refresh must not downgrade the button to a clickable
        "Play DayZ" mid-launch (that would offer a duplicate launch).
        Selection changes pass ``force`` to recompute for the newly
        selected server. Transitions that must recompute regardless use
        ``force``. While an A2S query holds the lock, the button keeps
        its current label until ``mods_status_changed`` fires after the
        query finishes, so a refresh cannot leave it stuck on a stale
        state.
        ``_apply_mod_status_state`` directly.
        """
        if not force and (
            self._state == LaunchFlowState.RUNNING
            or self._launch_in_progress
            or self._connect_in_progress
            or self._awaiting_process
        ):
            return
        self._apply_mod_status_state()

    def _apply_mod_status_state(self) -> None:
        """Recompute the action button state from the current mod status.

        ``PLAY`` is the only action state: clicking it installs required
        mods (if any) and launches DayZ in one step.
        """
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
        current_id = current.get("id")
        new_id = server.get("id")
        if current_id and new_id:
            return bool(current_id == new_id)
        return (current.get("ip"), current.get("port")) == (
            server.get("ip"),
            server.get("port"),
        )

    @Slot()
    def _on_action_clicked(self) -> None:
        """Dispatch the action button click according to the current state."""
        if not self._services_available and self._state in self._STEAM_GATED_STATES:
            return
        if self._state == LaunchFlowState.PLAY:
            # One-step launch: install required mods (if any), then launch DayZ.
            self._start_launch_flow()
        elif self._state == LaunchFlowState.PREPARING:
            # A final launch is already in flight: cancelling preparation
            # would tear down the running game launch; ignore the click.
            if self._connect_in_progress:
                return
            if self._downloads_started:
                self._cancel_preparation()
        elif self._state == LaunchFlowState.RUNNING:
            self._stop_dayz_process()

    def _cancel_preparation(self) -> None:
        """Ask for preparation to stop after the current download finishes.

        A download already started in the Steam client cannot be
        interrupted immediately, so the cancellation lands when the
        current mod completes; the terminal stopped signal then
        returns the panel to PLAY with accurate mod statuses.
        """
        if self._cancel_after_download:
            return
        if self._preferences_controller.get(
            "UI_SHOW_CANCEL_AFTER_DOWNLOAD_DIALOG", True
        ):
            _result, dont_show_again = DialogFactory.information_with_checkbox(
                self,
                self._theme_manager,
                self._preferences_controller,
                _("Cancel preparation"),
                _(
                    "Steam does not allow interrupting a workshop download\n"
                    "once it has started.\n\n"
                    "The launch preparation will be cancelled as soon as the\n"
                    "current mod finishes downloading. The game will not be\n"
                    "launched."
                ),
                _("Do not show this message again"),
                checkbox_checked=False,
            )
            if dont_show_again:
                with contextlib.suppress(AttributeError, TypeError, ValueError):
                    self._preferences_controller.set(
                        "UI_SHOW_CANCEL_AFTER_DOWNLOAD_DIALOG", False
                    )
                    self._preferences_controller.save_config()
        self._cancel_after_download = True
        self.cancel_after_current_download_requested.emit()
        self._set_state(LaunchFlowState.PREPARING)

    def start_launch(self) -> None:
        """Begin the launch flow for the current server.

        Public entry for triggers outside the action button (e.g. the
        server table double-click): goes through the same state machine so
        ``_launch_in_progress`` guards and the PREPARING state apply.
        """
        self._start_launch_flow()

    def _start_launch_flow(self) -> None:
        """Show the LaunchProgressPanel and start the launch flow."""
        if (
            self._current_server is None
            or not self._services_available
            or self._launch_in_progress
            or self._connect_in_progress
            or self._awaiting_process
            or self._state == LaunchFlowState.RUNNING
        ):
            return
        self._awaiting_process = False
        self._cancel_after_download = False
        self._downloads_started = False
        self._stop_detect_suppress_until = 0.0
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
        self._status_button_label = None
        self.action_button.setEnabled(False)
        self.action_button.setText(_("\U0001f680 Connecting..."))
        self._launch_in_progress = False
        self._connect_in_progress = True
        self.connect_requested.emit()

    @Slot()
    def _on_downloads_started(self) -> None:
        """Switch the action button to its cancel affordance once downloads begin."""
        self._downloads_started = True
        if self._state == LaunchFlowState.PREPARING:
            self._set_state(LaunchFlowState.PREPARING)

    def _on_launch_ready(self) -> None:
        """Handle launch preparation completion.

        One-step launch: once preparation (mod validation/download) is
        done, proceed directly to the final game launch.
        """
        # Restore all mod status cells, then rescan: the restore clears the
        # model, and mods completed in the background during a previous
        # cancelled preparation must show their real installed status.
        # Widget-level update on purpose: panel.update_mods would hit the
        # same-server guard (_launch_in_progress is cleared only by
        # _start_connect_flow below) and skip the rescan.
        self.widget._progress_handlers.restore_all_mod_statuses()
        if self._current_server is not None:
            self.widget.update_mods(self._current_server)

        # Proceed directly to final launch (Play = install mods + launch)
        self._start_connect_flow()

    def _refresh_mods_after_terminal(self) -> None:
        """Restore status cells and rescan the current server's mods.

        Terminal paths clear the progress model; without a rescan the
        list stays empty/stale (e.g. mods Steam finished downloading in
        the background after a cancellation).
        """
        self.widget._progress_handlers.restore_all_mod_statuses()
        if self._current_server is not None:
            self.update_mods(self._current_server)
        else:
            self.stack.setCurrentWidget(self.widget)
            self._update_action_button_state()

    @Slot(str)
    def _on_launch_error(self, error_message: str) -> None:
        """Handle launch preparation or launch failure."""
        del error_message  # Details are shown in the progress panel log
        self._launch_in_progress = False
        self._connect_in_progress = False
        self._awaiting_process = False

        self._refresh_mods_after_terminal()

    @Slot(str)
    def _on_action_button_status(self, message: str) -> None:
        """Replace the action button label during a Steam-exit cancellation."""
        if self._status_button_label is None:
            self._status_button_label = self.action_button.text()
        self.action_button.setText(message)
        self.action_button.setEnabled(False)

    @Slot()
    def _on_action_button_status_done(self) -> None:
        """Restore the action button label once the countdown ends."""
        if self._status_button_label is not None:
            self.action_button.setText(self._status_button_label)
            self._status_button_label = None

    @Slot()
    def _on_game_launched(self) -> None:
        """Game launched successfully: wait for the process to appear.

        The DayZ process may take a few seconds to show up after Steam
        accepts the launch request. The periodic process check (which now
        monitors PREPARING as well) will switch to RUNNING once detected.
        """
        self._connect_in_progress = False
        self._awaiting_process = True
        self._launch_grace_until = 0.0

    def _on_show_launch_progress_toggled(self, checked: bool) -> None:
        """Persist the launch progress panel visibility preference."""
        with contextlib.suppress(AttributeError, TypeError, ValueError):
            self._preferences_controller.set("SHOW_LAUNCH_PROGRESS_PANEL", checked)
            self._preferences_controller.save_config()

    def _set_state(self, state: LaunchFlowState, warning_hint: str = "") -> None:
        """Apply text/tooltip/enabled state to the action button."""
        self._state = state
        if state != LaunchFlowState.PREPARING:
            self._awaiting_process = False
            self._cancel_after_download = False
            self._downloads_started = False
        button = self.action_button
        # Reset palette to the action-button color (Native follows the accent)
        color = action_button_color()
        palette = button.palette()
        palette.setColor(QPalette.ColorRole.Button, QColor(color))
        text_color = PaletteEngine.contrast_text(color)
        palette.setColor(QPalette.ColorRole.ButtonText, QColor(text_color))
        button.setPalette(palette)
        # Paint the default (Play) fill explicitly so the accent colour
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
                "• Installs/updates required server mods (if any)<br>"
                "• Launches DayZ and connects to the server"
            )
            if warning_hint:
                tooltip += "<br><br>" + warning_hint
            tooltip += "</div>"
            button.setToolTip(tooltip)
            button.setEnabled(True)
        elif state == LaunchFlowState.PREPARING:
            if self._connect_in_progress:
                button.setText(_("\U0001f680 Connecting..."))
                button.setToolTip(_("<div><b>Connecting...</b></div>"))
                button.setEnabled(False)
                return
            if self._cancel_after_download:
                button.setText(_("\u23f3 Cancelling after current download\u2026"))
                button.setToolTip(
                    _(
                        "<div>"
                        "<b>\u23f3 Cancelling after current download\u2026</b><br>"
                        "<br>"
                        "The preparation stops as soon as the mod currently "
                        "downloading from Steam has finished."
                        "</div>"
                    )
                )
                button.setEnabled(False)
            elif not self._downloads_started:
                # No download activity yet (validation-only preparation):
                # show the plain preparing state so the Cancel affordance
                # does not flash when preparation completes instantly.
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
            else:
                button.setText(_("\u274c Cancel preparation"))
                button.setToolTip(
                    _(
                        "<div>"
                        "<b>\u274c Cancel preparation</b><br>"
                        "<br>"
                        "Cancel verifying prerequisites and downloading mods.<br>"
                        "The launch will not start."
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
            # PLAY on a connectivity flap, forcing the user to redo
            # the whole preparation.
            self._set_state(self._state)

    @Slot()
    def _check_game_process(self) -> None:
        """Schedule a DayZ process probe without blocking the GUI thread."""
        if self._launcher_controller is None:
            return
        if self._state not in (
            LaunchFlowState.PLAY,
            LaunchFlowState.PREPARING,
            LaunchFlowState.RUNNING,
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
        if (
            self._state == LaunchFlowState.PREPARING
            and self._awaiting_process
            and not is_running
        ):
            # The process never appeared (or died instantly): leave the
            # launch flow instead of staying disabled in PREPARING. The
            # next probe re-detects a late process via PLAY -> RUNNING.
            self._apply_mod_status_state()
        elif self._state == LaunchFlowState.PREPARING and is_running:
            # DayZ process detected during launch: switch to RUNNING.
            # During preparation (_launch_in_progress) the process cannot
            # come from this launch yet (the final connect has not issued
            # it), so detection is ignored until the connect phase starts.
            if not self._launch_in_progress:
                self._launch_grace_until = time.monotonic() + self._LAUNCH_GRACE_SECONDS
                self._set_state(LaunchFlowState.RUNNING)
        elif self._state == LaunchFlowState.RUNNING and not is_running:
            # Give Steam/DayZ time to start the process before switching back
            if time.monotonic() < self._launch_grace_until:
                return
            self._apply_mod_status_state()
        elif self._state == LaunchFlowState.PLAY and is_running:
            # A user stop was just requested: the process chain can stay
            # visible briefly while Steam finalizes the termination (or
            # the launcher spawn it had already queued). Ignore detection
            # until the suppression window expires so the Stop button does
            # not flash back; after expiry a still-running process is
            # detected normally again.
            if time.monotonic() < self._stop_detect_suppress_until:
                return
            self._launch_grace_until = time.monotonic() + self._LAUNCH_GRACE_SECONDS
            self._set_state(LaunchFlowState.RUNNING)

    def _stop_dayz_process(self) -> None:
        """Stop the DayZ process and return to appropriate state."""
        self._launch_grace_until = 0.0
        self._stop_detect_suppress_until = (
            time.monotonic() + self._STOP_DETECT_SUPPRESS_SECONDS
        )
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
