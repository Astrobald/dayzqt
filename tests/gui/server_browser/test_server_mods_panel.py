"""
Tests for the ServerModsPanel launch flow state machine.

The panel drives the single action button through the states:
NO_SERVER -> PLAY -> PREPARING -> RUNNING. Clicking PLAY installs any
required mods and then launches DayZ automatically once preparation
is complete.
"""

import asyncio
import concurrent.futures
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication

from gui.server_browser.server_browser_panels import (
    LaunchFlowState,
    ServerModsPanel,
)
from gui.theme.colors import (
    build_palette,
    install_palette,
)
from gui.theme.theme_registry import build_theme_palette


def _fake_submit(coro: Any) -> concurrent.futures.Future[Any]:
    """Run submitted coroutines inline so process probes resolve synchronously."""
    future: concurrent.futures.Future[Any] = concurrent.futures.Future()
    try:
        future.set_result(asyncio.run(coro))
    except Exception as exc:
        future.set_exception(exc)
    return future


@pytest.fixture
def panel(qapp: QApplication) -> ServerModsPanel:
    """Create a ServerModsPanel with mocked services."""
    theme_manager = MagicMock()
    theme_manager.get_primary_color.return_value = None

    preferences_controller = MagicMock()
    preferences_controller.get.return_value = False

    async_runtime = MagicMock()
    async_runtime.submit_coroutine.side_effect = _fake_submit

    panel = ServerModsPanel(
        mod_metadata_provider=MagicMock(),
        steam_integration_service=MagicMock(),
        workshop_display_service=MagicMock(),
        preferences_controller=preferences_controller,
        mod_management_controller=MagicMock(),
        theme_manager=theme_manager,
        launcher_controller=MagicMock(),
        async_runtime=async_runtime,
    )
    # Avoid starting the real async mod fetch workers in tests
    panel.widget.update_mods = MagicMock()  # type: ignore[method-assign]
    return panel


SERVER_A = {"id": "srv-a", "ip": "1.2.3.4", "port": 2302, "name": "Server A"}
SERVER_B = {"id": "srv-b", "ip": "5.6.7.8", "port": 2402, "name": "Server B"}
SERVER_VANILLA = {
    "id": "srv-v",
    "ip": "9.9.9.9",
    "port": 2502,
    "name": "Vanilla Server",
    "details": {"modIds": []},
}


class TestInitialState:
    """Tests for the initial NO_SERVER state."""

    def test_button_disabled_without_server(self, panel: ServerModsPanel) -> None:
        assert panel._state == LaunchFlowState.NO_SERVER
        assert not panel.action_button.isEnabled()
        assert panel.action_button.text() == "\U0001f3ae Play DayZ"

    def test_mods_page_visible_by_default(self, panel: ServerModsPanel) -> None:
        assert panel.stack.currentWidget() is panel.widget


class TestActionButtonPalette:
    """The action button fill follows the installed theme."""

    def test_button_fill_uses_fixed_action_color(
        self, panel: ServerModsPanel, qapp: QApplication
    ) -> None:
        qapp.setStyleSheet("")
        role = QPalette.ColorRole.Button
        actual = panel.action_button.palette().color(role).name()
        assert actual == QColor("#007acc").name()

    def test_button_fill_resyncs_on_theme_change(self, panel: ServerModsPanel) -> None:
        install_palette(build_theme_palette("Brume"))
        try:
            panel.update_theme()
            role = QPalette.ColorRole.Button
            actual = panel.action_button.palette().color(role).name()
            assert actual == QColor("#7cb342").name()
        finally:
            install_palette(build_palette(True, None))


class TestSameServerIdentity:
    """Identity comparison tolerates dicts describing the same server."""

    def test_same_server_without_id_matches_by_address(
        self, panel: ServerModsPanel
    ) -> None:
        panel.update_mods(SERVER_A)
        same_by_address = {
            "ip": "1.2.3.4",
            "port": 2302,
            "name": "Server A",
        }
        assert panel._is_same_server(same_by_address)

    def test_different_server_still_detected(self, panel: ServerModsPanel) -> None:
        panel.update_mods(SERVER_A)
        assert not panel._is_same_server(SERVER_B)


class TestStateTransitions:
    """Tests for PLAY -> PREPARING -> RUNNING transitions."""

    def test_server_selection_enables_play_state(self, panel: ServerModsPanel) -> None:
        panel.update_mods(SERVER_A)
        # Button active even when mods are not installed yet
        assert panel._state == LaunchFlowState.PLAY
        assert panel.action_button.isEnabled()
        assert panel.action_button.text() == "\U0001f3ae Play DayZ"
        panel.widget.update_mods.assert_called_once_with(SERVER_A)  # type: ignore[attr-defined]

    def test_vanilla_server_enables_play_state(self, panel: ServerModsPanel) -> None:
        panel.update_mods(SERVER_VANILLA)
        assert panel._state == LaunchFlowState.PLAY
        assert panel.action_button.isEnabled()

    def test_play_click_shows_progress_and_emits(self, panel: ServerModsPanel) -> None:
        panel.show_launch_progress_checkbox.setChecked(True)
        panel.update_mods(SERVER_A)

        launch_spy = MagicMock()
        panel.launch_requested.connect(launch_spy)
        panel.action_button.click()

        launch_spy.assert_called_once()
        assert panel._state == LaunchFlowState.PREPARING
        # Progress panel is shown immediately when clicking Play DayZ
        assert panel.stack.currentWidget() is panel.progress_panel
        # No download activity yet: plain preparing state, cancel appears
        # only once downloads actually start (no flash on instant prep).
        assert not panel.action_button.isEnabled()
        assert panel.action_button.text() == "\u23f3 Preparing launch..."
        assert panel._launch_in_progress

    @pytest.mark.parametrize("auto_connect", [False, True])
    def test_launch_ready_starts_final_connect_automatically(
        self, panel: ServerModsPanel, auto_connect: bool
    ) -> None:
        """Preparation completion launches DayZ without a second click.

        The final connect starts systematically, regardless of the legacy
        auto-connect preference.
        """
        cast(MagicMock, panel._preferences_controller).get.return_value = auto_connect
        connect_spy = MagicMock()
        panel.connect_requested.connect(connect_spy)

        panel.update_mods(SERVER_A)
        panel.action_button.click()
        panel.progress_panel.launch_ready.emit()

        connect_spy.assert_called_once()
        assert panel._connect_in_progress
        assert not panel._launch_in_progress
        assert panel._state == LaunchFlowState.PREPARING
        assert panel.action_button.text() == "\U0001f680 Connecting..."
        assert not panel.action_button.isEnabled()

    def test_launch_ready_rescans_mod_statuses(self, panel: ServerModsPanel) -> None:
        """Preparation completion rescans so background-completed mods flip status."""
        panel.update_mods(SERVER_A)
        panel.action_button.click()
        refresh = MagicMock(wraps=panel.widget.update_mods)
        panel.widget.update_mods = refresh  # type: ignore[method-assign]

        panel.progress_panel.launch_ready.emit()

        refresh.assert_called_once_with(SERVER_A)

    def test_on_game_launched_stays_preparing(self, panel: ServerModsPanel) -> None:
        """After the final launch, stay PREPARING until the process probe.

        The periodic process check switches to RUNNING once the DayZ
        process is detected.
        """
        panel.update_mods(SERVER_A)
        panel.action_button.click()
        panel.progress_panel.launch_ready.emit()

        panel.progress_panel.game_launched.emit()
        assert panel._state == LaunchFlowState.PREPARING
        assert not panel._connect_in_progress
        assert not panel._launch_in_progress
        assert panel._launch_grace_until == 0.0

        # While awaiting process detection, refreshes must not re-enable PLAY.
        assert panel._awaiting_process
        panel.widget.mods_status_changed.emit()
        panel.update_mods(dict(SERVER_A))
        assert panel._state == LaunchFlowState.PREPARING
        assert not panel.action_button.isEnabled()

    def test_launch_error_allows_retry(self, panel: ServerModsPanel) -> None:
        panel.update_mods(SERVER_A)
        panel.action_button.click()
        refresh = MagicMock(wraps=panel.widget.update_mods)
        panel.widget.update_mods = refresh  # type: ignore[method-assign]

        panel.progress_panel.launch_error.emit("boom")
        assert panel._state == LaunchFlowState.PLAY
        assert panel.action_button.isEnabled()
        assert not panel._launch_in_progress
        # Terminal paths rescan so the cleared model repopulates.
        refresh.assert_called_once_with(SERVER_A)


class TestServerChangesDuringLaunch:
    """Tests for update_mods guards while a launch is in progress."""

    def _start_launch(self, panel: ServerModsPanel, server: dict[str, Any]) -> None:
        panel.show_launch_progress_checkbox.setChecked(True)
        panel.update_mods(server)
        panel.action_button.click()

    def test_same_server_refresh_is_ignored(self, panel: ServerModsPanel) -> None:
        self._start_launch(panel, SERVER_A)
        panel.update_mods(SERVER_A)
        # Progress panel stays visible (launch in progress), refresh ignored
        assert panel.stack.currentWidget() is panel.progress_panel
        assert panel._state == LaunchFlowState.PREPARING
        assert panel._launch_in_progress

    def test_other_server_cancels_preparation(self, panel: ServerModsPanel) -> None:
        self._start_launch(panel, SERVER_A)

        cancel_spy = MagicMock()
        panel.preparation_cancelled.connect(cancel_spy)
        panel.update_mods(SERVER_B)

        cancel_spy.assert_called_once()
        assert not panel._launch_in_progress
        assert panel.stack.currentWidget() is panel.widget
        assert panel._state == LaunchFlowState.PLAY

    def _reach_connect_state(self, panel: ServerModsPanel) -> None:
        """Drive the panel to the final launch in flight.

        Preparation completion starts the final connect automatically, so
        the panel is in PREPARING with ``_connect_in_progress`` set.
        """
        panel.update_mods(SERVER_A)
        panel.action_button.click()
        panel.progress_panel.launch_ready.emit()
        assert panel._connect_in_progress

    def test_same_server_refresh_ignored_during_connect(
        self, panel: ServerModsPanel
    ) -> None:
        """A2S refresh of the same server must not degrade the launch to PLAY.

        Regression: ``_launch_in_progress`` is cleared when the final
        connect starts, so ``update_mods`` recomputed the action state from
        the mod status — flipping the in-flight launch back to a clickable
        PLAY whose new preparation would cancel it.
        """
        self._reach_connect_state(panel)
        panel.update_mods(dict(SERVER_A))

        assert panel._state == LaunchFlowState.PREPARING
        assert not panel.action_button.isEnabled()
        assert panel._connect_in_progress

    def test_connect_flag_cleared_on_launch_error(self, panel: ServerModsPanel) -> None:
        self._reach_connect_state(panel)
        panel.progress_panel.launch_error.emit("boom")

        assert not panel._connect_in_progress
        assert panel._state == LaunchFlowState.PLAY
        assert panel.action_button.isEnabled()

    def test_action_button_status_replaces_connecting(
        self, panel: ServerModsPanel
    ) -> None:
        self._reach_connect_state(panel)
        message = "Cancelling game launch in 15 seconds..."
        panel.progress_panel.action_button_status.emit(message)

        assert panel.action_button.text() == message
        assert not panel.action_button.isEnabled()

    def test_action_button_status_done_restores_connecting(
        self, panel: ServerModsPanel
    ) -> None:
        self._reach_connect_state(panel)
        panel.progress_panel.action_button_status.emit(
            "Cancelling game launch in 5 seconds..."
        )
        panel.progress_panel.action_button_status_done.emit()

        assert "Connecting" in panel.action_button.text()
        assert not panel.action_button.isEnabled()

    def test_set_state_during_countdown_keeps_saved_label(
        self, panel: ServerModsPanel
    ) -> None:
        """A _set_state during the countdown must not lose the saved label."""
        self._reach_connect_state(panel)
        panel.progress_panel.action_button_status.emit(
            "Cancelling game launch in 5 seconds..."
        )
        panel._set_state(LaunchFlowState.PREPARING)
        panel.progress_panel.action_button_status_done.emit()

        assert "Connecting" in panel.action_button.text()

    def test_connect_flag_cleared_on_game_launched(
        self, panel: ServerModsPanel
    ) -> None:
        self._reach_connect_state(panel)
        panel.progress_panel.game_launched.emit()

        assert not panel._connect_in_progress
        assert panel._state == LaunchFlowState.PREPARING

    def test_other_server_blocked_during_connect(self, panel: ServerModsPanel) -> None:
        """A different server selection is blocked while a connect is in flight.

        The in-flight launch owns the button: the selection change is ignored
        so the connect server is not swapped out from under the launch.
        """
        self._reach_connect_state(panel)
        panel.update_mods(SERVER_B)

        assert panel._current_server == SERVER_A
        assert panel._state == LaunchFlowState.PREPARING
        assert panel._connect_in_progress
        assert not panel.action_button.isEnabled()

    def test_other_server_blocked_while_running(self, panel: ServerModsPanel) -> None:
        """A different server selection is ignored while the current server runs.

        The RUNNING state is owned by the game-process check: swapping
        servers must not reset the flow to a provisional clickable PLAY.
        """
        panel.update_mods(SERVER_A)
        panel._set_state(LaunchFlowState.RUNNING)
        panel.update_mods(SERVER_B)

        assert panel._current_server == SERVER_A

    def test_same_server_update_applies_while_running(
        self, panel: ServerModsPanel
    ) -> None:
        """A refresh of the running server is still applied."""
        panel.update_mods(SERVER_A)
        update_mock = cast(Any, panel.widget.update_mods)
        calls_after_first = update_mock.call_count
        panel._set_state(LaunchFlowState.RUNNING)
        panel.update_mods(SERVER_A)

        assert update_mock.call_count == calls_after_first + 1
        assert panel._state == LaunchFlowState.RUNNING


class TestRunningState:
    """Tests for the RUNNING state when DayZ process is active."""

    def test_game_launched_stays_preparing_until_process_detected(
        self, panel: ServerModsPanel
    ) -> None:
        panel.update_mods(SERVER_A)
        panel.action_button.click()
        panel.progress_panel.launch_ready.emit()

        panel.progress_panel.game_launched.emit()
        assert panel._state == LaunchFlowState.PREPARING
        assert panel.action_button.text() == "\U0001f680 Connecting..."
        assert not panel.action_button.isEnabled()

        panel._launcher_controller.is_dayz_running.return_value = True  # type: ignore[union-attr]  # pyright: ignore[reportOptionalMemberAccess]
        panel._check_game_process()
        assert panel._state == LaunchFlowState.RUNNING  # type: ignore[comparison-overlap]
        assert panel.action_button.text() == "\U0001f6d1 Stop DayZ"
        assert panel.action_button.isEnabled()

    def test_running_button_click_stops_process(self, panel: ServerModsPanel) -> None:
        panel.update_mods(SERVER_A)
        panel._set_state(LaunchFlowState.RUNNING)
        assert panel._state == LaunchFlowState.RUNNING

        mock_submit = cast(Any, panel._async_runtime).submit_coroutine
        panel.action_button.click()
        mock_submit.assert_called_once()

        assert panel._state == LaunchFlowState.PLAY  # type: ignore[comparison-overlap]
        assert panel.action_button.text() == "\U0001f3ae Play DayZ"

    def test_check_game_process_returns_to_play_when_stopped(
        self, panel: ServerModsPanel
    ) -> None:
        panel.update_mods(SERVER_A)
        panel._set_state(LaunchFlowState.RUNNING)
        assert panel._state == LaunchFlowState.RUNNING

        panel._launcher_controller.is_dayz_running.return_value = False  # type: ignore[union-attr]  # pyright: ignore[reportOptionalMemberAccess]
        panel._launch_grace_until = 0.0  # Simulate grace period expired
        panel._check_game_process()

        assert panel._state == LaunchFlowState.PLAY  # type: ignore[comparison-overlap]

    def test_check_game_process_switches_to_running_when_process_detected(
        self, panel: ServerModsPanel
    ) -> None:
        panel.update_mods(SERVER_A)
        assert panel._state == LaunchFlowState.PLAY

        panel._launcher_controller.is_dayz_running.return_value = True  # type: ignore[union-attr]  # pyright: ignore[reportOptionalMemberAccess]
        panel._check_game_process()

        assert panel._state == LaunchFlowState.RUNNING  # type: ignore[comparison-overlap]
        assert panel.action_button.text() == "\U0001f6d1 Stop DayZ"

    def test_check_game_process_ignores_external_process_while_preparing(
        self, panel: ServerModsPanel
    ) -> None:
        """A pre-existing DayZ process must not flip preparation to RUNNING.

        During preparation the final connect has not issued our launch
        yet, so any detected process is external. Detection applies once
        the connect phase starts.
        """
        panel.update_mods(SERVER_A)
        panel.action_button.click()
        assert panel._state == LaunchFlowState.PREPARING
        assert panel._launch_in_progress

        panel._launcher_controller.is_dayz_running.return_value = True  # type: ignore[union-attr]  # pyright: ignore[reportOptionalMemberAccess]
        panel._check_game_process()

        assert panel._state == LaunchFlowState.PREPARING
        assert not panel.action_button.isEnabled()

        panel.progress_panel.launch_ready.emit()
        panel._check_game_process()

        assert panel._state == LaunchFlowState.RUNNING  # type: ignore[comparison-overlap]
        assert panel.action_button.text() == "\U0001f6d1 Stop DayZ"

    def test_check_game_process_ignored_when_no_server(
        self, panel: ServerModsPanel
    ) -> None:
        assert panel._state == LaunchFlowState.NO_SERVER

        panel._launcher_controller.is_dayz_running.return_value = True  # type: ignore[union-attr]  # pyright: ignore[reportOptionalMemberAccess]
        panel._check_game_process()

        assert panel._state == LaunchFlowState.NO_SERVER
        panel._launcher_controller.is_dayz_running.assert_not_called()  # type: ignore[union-attr]  # pyright: ignore[reportOptionalMemberAccess]

    def test_check_game_process_ignored_without_controller(
        self, panel: ServerModsPanel
    ) -> None:
        panel._launcher_controller = None
        panel._set_state(LaunchFlowState.RUNNING)

        panel._check_game_process()

        assert panel._state == LaunchFlowState.RUNNING


class TestDegradedMode:
    """Steam-dependent actions are disabled while services are unreachable."""

    def test_play_button_disabled_when_unavailable(
        self, panel: ServerModsPanel
    ) -> None:
        panel.update_mods(SERVER_A)
        assert panel._state == LaunchFlowState.PLAY
        assert panel.action_button.isEnabled()

        panel.set_services_available(False)

        assert panel._state == LaunchFlowState.PLAY
        assert not panel.action_button.isEnabled()
        assert "unreachable" in panel.action_button.toolTip()

    def test_button_restored_when_services_return(self, panel: ServerModsPanel) -> None:
        panel.update_mods(SERVER_A)
        panel.set_services_available(False)
        assert not panel.action_button.isEnabled()

        panel.set_services_available(True)

        assert panel.action_button.isEnabled()
        assert "unreachable" not in panel.action_button.toolTip()

    def test_no_server_state_unaffected(self, panel: ServerModsPanel) -> None:
        panel.set_services_available(False)
        assert panel._state == LaunchFlowState.NO_SERVER
        assert not panel.action_button.isEnabled()

    def test_transient_states_not_gated(self, panel: ServerModsPanel) -> None:
        """RUNNING/PREPARING are left alone by the degraded gate."""
        panel.update_mods(SERVER_A)
        panel._set_state(LaunchFlowState.RUNNING)
        panel.set_services_available(False)

        assert panel.action_button.isEnabled()
        assert "Stop DayZ" in panel.action_button.text()

    def test_action_click_blocked_when_unavailable(
        self, panel: ServerModsPanel
    ) -> None:
        panel.update_mods(SERVER_A)
        panel.set_services_available(False)

        panel._on_action_clicked()

        assert panel._launch_in_progress is False
        assert panel._state == LaunchFlowState.PLAY


class TestActionButtonStateBranches:
    """_update_action_button_state mod-status dispatch."""

    def _status(self, panel: ServerModsPanel, status: str) -> None:
        panel.widget.get_mod_status = MagicMock(return_value=status)  # type: ignore[method-assign]
        panel.widget.has_version_warnings = MagicMock(return_value=False)  # type: ignore[method-assign]

    @pytest.mark.parametrize(
        "status", ["install", "update", "install_and_update", "play"]
    )
    def test_any_mod_status_sets_play_state(
        self, panel: ServerModsPanel, status: str
    ) -> None:
        """Every mod status leads to PLAY: installation happens on click."""
        self._status(panel, status)
        panel.update_mods(SERVER_A)
        panel._update_action_button_state()
        assert panel._state == LaunchFlowState.PLAY
        assert panel.action_button.text() == "\U0001f3ae Play DayZ"
        assert panel.action_button.isEnabled()

    def test_version_warnings_add_tooltip_hint(self, panel: ServerModsPanel) -> None:
        panel.widget.get_mod_status = MagicMock(return_value="play")  # type: ignore[method-assign]
        panel.widget.has_version_warnings = MagicMock(return_value=True)  # type: ignore[method-assign]
        panel.update_mods(SERVER_A)
        panel._update_action_button_state()
        assert panel._state == LaunchFlowState.PLAY
        assert "Version Warning" in panel.action_button.toolTip()

    def test_running_state_not_downgraded_by_mod_refresh(
        self, panel: ServerModsPanel
    ) -> None:
        """Mod-status refreshes must not flip RUNNING back to PLAY.

        ``_update_action_button_state`` recomputes the state from the mod
        status, so any server refresh or ``mods_status_changed`` while
        DayZ is running would otherwise show a clickable "Play DayZ"
        until the 2s process probe repairs it.
        """
        panel.update_mods(SERVER_A)
        panel._set_state(LaunchFlowState.RUNNING)
        panel._update_action_button_state()
        panel.widget.mods_status_changed.emit()
        assert panel._state == LaunchFlowState.RUNNING

    def test_preparing_not_downgraded_by_mod_refresh(
        self, panel: ServerModsPanel
    ) -> None:
        """Mod-status refreshes must not flip an in-flight preparation to PLAY.

        Download completion emits ``mods_status_changed`` during
        preparation; recomputing would re-enable a clickable "Play DayZ"
        mid-launch and allow a duplicate launch request.
        """
        panel.update_mods(SERVER_A)
        panel.action_button.click()
        assert panel._state == LaunchFlowState.PREPARING
        assert panel._launch_in_progress

        panel.widget.mods_status_changed.emit()

        assert panel._state == LaunchFlowState.PREPARING
        assert not panel.action_button.isEnabled()
        assert panel.action_button.text() == "\u23f3 Preparing launch..."

        # Once downloads actually start, the button becomes the cancel affordance.
        panel.progress_panel.downloads_started.emit()
        assert panel.action_button.isEnabled()
        assert panel.action_button.text() == "\u274c Cancel preparation"

    def test_connect_not_downgraded_by_mod_refresh(
        self, panel: ServerModsPanel
    ) -> None:
        """The final-connect window is protected like the preparation window."""
        panel.update_mods(SERVER_A)
        panel.action_button.click()
        panel.progress_panel.launch_ready.emit()
        assert panel._connect_in_progress

        panel.widget.mods_status_changed.emit()

        assert panel._state == LaunchFlowState.PREPARING
        assert panel._connect_in_progress
        assert panel.action_button.text() == "\U0001f680 Connecting..."
        assert not panel.action_button.isEnabled()


class TestActionClickDispatch:
    """_on_action_clicked state dispatch branches."""

    def test_play_click_starts_launch_flow(self, panel: ServerModsPanel) -> None:
        panel.update_mods(SERVER_A)
        assert panel._state == LaunchFlowState.PLAY
        launched: list[Any] = []
        panel.launch_requested.connect(lambda: launched.append(1))

        panel._on_action_clicked()

        assert launched == [1]
        assert panel._state == LaunchFlowState.PREPARING  # type: ignore[comparison-overlap]
        assert panel._launch_in_progress

    def test_start_launch_ignored_while_preparing(self, panel: ServerModsPanel) -> None:
        """Double-click during preparation must not restart the launch flow."""
        panel.update_mods(SERVER_A)
        launched: list[Any] = []
        panel.launch_requested.connect(lambda: launched.append(1))
        panel.action_button.click()
        assert launched == [1]

        panel.start_launch()

        assert launched == [1]
        assert panel._state == LaunchFlowState.PREPARING

    def test_start_launch_ignored_while_running(self, panel: ServerModsPanel) -> None:
        """Double-click while DayZ runs must not start a second preparation."""
        panel.update_mods(SERVER_A)
        panel._set_state(LaunchFlowState.RUNNING)
        launched: list[Any] = []
        panel.launch_requested.connect(lambda: launched.append(1))

        panel.start_launch()

        assert launched == []
        assert panel._state == LaunchFlowState.RUNNING

    def test_start_launch_ignored_when_services_unavailable(
        self, panel: ServerModsPanel
    ) -> None:
        """The degraded-mode gate applies to external triggers too."""
        panel.update_mods(SERVER_A)
        panel.set_services_available(False)
        launched: list[Any] = []
        panel.launch_requested.connect(lambda: launched.append(1))

        panel.start_launch()

        assert launched == []
        assert panel._state == LaunchFlowState.PLAY

    def test_preparing_click_cancels_preparation(self, panel: ServerModsPanel) -> None:
        """During preparation the action button requests a graceful cancel.

        The current Steam download cannot be interrupted immediately:
        a dialog explains the cancellation lands when it finishes, the
        button shows the pending state, and no hard cancel is emitted.
        """
        panel.update_mods(SERVER_A)
        panel.action_button.click()
        assert panel._state == LaunchFlowState.PREPARING
        panel.progress_panel.downloads_started.emit()
        soft_requests: list[Any] = []
        panel.cancel_after_current_download_requested.connect(
            lambda: soft_requests.append(1)
        )
        hard_cancels: list[Any] = []
        panel.preparation_cancelled.connect(lambda: hard_cancels.append(1))
        cast(Any, panel._preferences_controller).get.return_value = True

        with patch(
            "gui.server_browser.server_browser_panels."
            "server_mods_panel.DialogFactory"
        ) as dialog:
            dialog.information_with_checkbox.return_value = (0, False)
            panel.action_button.click()

        dialog.information_with_checkbox.assert_called_once()
        assert soft_requests == [1]
        assert hard_cancels == []
        assert panel._cancel_after_download
        assert panel._launch_in_progress
        assert panel._state == LaunchFlowState.PREPARING
        assert not panel.action_button.isEnabled()
        assert "Cancelling" in panel.action_button.text()

    def test_preparing_click_checkbox_suppresses_future_dialogs(
        self, panel: ServerModsPanel
    ) -> None:
        """Ticking 'Do not show again' persists the dialog preference off."""
        panel.update_mods(SERVER_A)
        panel.action_button.click()
        panel.progress_panel.downloads_started.emit()
        prefs = cast(Any, panel._preferences_controller)
        prefs.reset_mock()
        prefs.get.return_value = True
        with patch(
            "gui.server_browser.server_browser_panels."
            "server_mods_panel.DialogFactory"
        ) as dialog:
            dialog.information_with_checkbox.return_value = (0, True)
            panel.action_button.click()

        prefs.set.assert_any_call("UI_SHOW_CANCEL_AFTER_DOWNLOAD_DIALOG", False)
        prefs.save_config.assert_called_once_with()

    def test_preparing_click_skips_dialog_when_preference_off(
        self, panel: ServerModsPanel
    ) -> None:
        """With the preference off, cancel proceeds without any dialog."""
        panel.update_mods(SERVER_A)
        panel.action_button.click()
        panel.progress_panel.downloads_started.emit()
        soft_requests: list[Any] = []
        panel.cancel_after_current_download_requested.connect(
            lambda: soft_requests.append(1)
        )
        cast(Any, panel._preferences_controller).get.return_value = False
        with patch(
            "gui.server_browser.server_browser_panels."
            "server_mods_panel.DialogFactory"
        ) as dialog:
            panel.action_button.click()

        dialog.information_with_checkbox.assert_not_called()
        assert soft_requests == [1]
        assert panel._cancel_after_download


class TestSetStateBranches:
    """Direct _set_state coverage for every LaunchFlowState."""

    @pytest.mark.parametrize(
        "state",
        [
            LaunchFlowState.NO_SERVER,
            LaunchFlowState.PLAY,
            LaunchFlowState.PREPARING,
            LaunchFlowState.RUNNING,
        ],
    )
    def test_each_state_renders(
        self, panel: ServerModsPanel, state: LaunchFlowState
    ) -> None:
        panel._set_state(state)
        assert panel._state == state

    def test_warning_hint_appended_to_play_tooltip(
        self, panel: ServerModsPanel
    ) -> None:
        panel._set_state(LaunchFlowState.PLAY, warning_hint="<b>Hint</b>")
        assert "Hint" in panel.action_button.toolTip()


class TestLaunchFlowBranches:
    """_start_launch_flow and _is_same_server edge branches."""

    def test_launch_flow_without_server_noop(self, panel: ServerModsPanel) -> None:
        panel._current_server = None
        panel._start_launch_flow()  # must not raise

    def test_launch_flow_with_progress_checkbox(self, panel: ServerModsPanel) -> None:
        panel.update_mods(SERVER_A)
        panel.show_launch_progress_checkbox.setChecked(True)
        launched: list[Any] = []
        panel.launch_requested.connect(lambda: launched.append(1))
        panel._start_launch_flow()
        assert launched == [1]
        assert panel.stack.currentWidget() is panel.progress_panel
        assert panel._state == LaunchFlowState.PREPARING

    def test_is_same_server_no_current(self, panel: ServerModsPanel) -> None:
        assert panel._is_same_server(SERVER_A) is False

    def test_is_same_server_by_ip_port(self, panel: ServerModsPanel) -> None:
        panel._current_server = {"ip": "1.2.3.4", "port": 2302}
        assert panel._is_same_server({"ip": "1.2.3.4", "port": 2302}) is True
        assert panel._is_same_server({"ip": "9.9.9.9", "port": 2302}) is False
        assert panel._is_same_server({}) is False

    def test_start_connect_flow(self, panel: ServerModsPanel) -> None:
        connected: list[Any] = []
        panel.connect_requested.connect(lambda: connected.append(1))
        panel._start_connect_flow()
        assert connected == [1]
        assert not panel.action_button.isEnabled()


class TestProcessCheckPreparingRunning:
    """_check_game_process PREPARING/RUNNING-state branches."""

    def _to_preparing(self, panel: ServerModsPanel) -> None:
        panel.update_mods(SERVER_A)
        panel._set_state(LaunchFlowState.PREPARING)

    def test_preparing_detects_process_switches_to_running(
        self, panel: ServerModsPanel
    ) -> None:
        """Connect-phase PREPARING (preparation flag cleared): process -> RUNNING."""
        self._to_preparing(panel)
        panel._launcher_controller.is_dayz_running.return_value = True  # type: ignore[union-attr]
        panel._check_game_process()
        assert panel._state == LaunchFlowState.RUNNING

    def test_preparing_without_process_stays_preparing(
        self, panel: ServerModsPanel
    ) -> None:
        self._to_preparing(panel)
        panel._launcher_controller.is_dayz_running.return_value = False  # type: ignore[union-attr]
        panel._check_game_process()
        assert panel._state == LaunchFlowState.PREPARING

    def test_awaiting_process_absent_returns_to_play(
        self, panel: ServerModsPanel
    ) -> None:
        """Confirmed launch but no process: leave PREPARING instead of sticking."""
        panel.update_mods(SERVER_A)
        panel.action_button.click()
        panel.progress_panel.launch_ready.emit()
        panel.progress_panel.game_launched.emit()
        assert panel._awaiting_process

        panel._launcher_controller.is_dayz_running.return_value = False  # type: ignore[union-attr]
        panel._check_game_process()

        assert panel._state == LaunchFlowState.PLAY
        assert not panel._awaiting_process
        assert panel.action_button.isEnabled()

    def test_running_process_stopped_within_grace_keeps_running(
        self, panel: ServerModsPanel
    ) -> None:
        panel.update_mods(SERVER_A)
        panel._set_state(LaunchFlowState.RUNNING)
        panel._launcher_controller.is_dayz_running.return_value = False  # type: ignore[union-attr]
        panel._launch_grace_until = 999999.0
        panel._check_game_process()
        assert panel._state == LaunchFlowState.RUNNING

    def test_running_process_detected_keeps_running(
        self, panel: ServerModsPanel
    ) -> None:
        panel.update_mods(SERVER_A)
        panel._set_state(LaunchFlowState.RUNNING)
        panel._launcher_controller.is_dayz_running.return_value = True  # type: ignore[union-attr]
        panel._check_game_process()
        assert panel._state == LaunchFlowState.RUNNING

    def test_check_without_launcher_controller_noop(
        self, panel: ServerModsPanel
    ) -> None:
        panel._launcher_controller = None
        panel._set_state(LaunchFlowState.RUNNING)
        panel._check_game_process()  # must not raise


class TestServicesAvailableEdge:
    def test_same_value_is_noop(self, panel: ServerModsPanel) -> None:
        """set_services_available with unchanged value returns early."""
        panel.widget.set_services_available = MagicMock()  # type: ignore[method-assign]
        panel.set_services_available(True)  # already True → no-op
        panel.widget.set_services_available.assert_not_called()

    def test_toggle_calls_widget(self, panel: ServerModsPanel) -> None:
        panel.widget.set_services_available = MagicMock()  # type: ignore[method-assign]
        panel.set_services_available(False)
        panel.widget.set_services_available.assert_called_once_with(False)


class TestStopDayzProcess:
    def test_stop_without_controller(self, panel: ServerModsPanel) -> None:
        panel._launcher_controller = None
        panel._stop_dayz_process()  # must not raise

    def test_stop_submits_coroutine(self, panel: ServerModsPanel) -> None:
        submit = cast(Any, panel._async_runtime).submit_coroutine
        panel._stop_dayz_process()
        submit.assert_called_once()

    def test_stop_suppresses_redetection_while_terminating(
        self, panel: ServerModsPanel
    ) -> None:
        """Probe must not flip PLAY back to RUNNING during stop confirmation.

        Steam can keep the launcher chain visible briefly after the stop
        command (queued spawn / delayed kill); without suppression the
        Stop button would flash back ("Stop DayZ" appearing a second time).
        """
        panel.update_mods(SERVER_A)
        panel._set_state(LaunchFlowState.RUNNING)
        panel._stop_dayz_process()
        assert panel._state == LaunchFlowState.PLAY

        panel._launcher_controller.is_dayz_running.return_value = True  # type: ignore[union-attr]
        panel._check_game_process()

        assert panel._state == LaunchFlowState.PLAY

    def test_detection_resumes_after_suppression_expires(
        self, panel: ServerModsPanel
    ) -> None:
        """After the suppression window, a still-running process is detected."""
        panel.update_mods(SERVER_A)
        panel._set_state(LaunchFlowState.RUNNING)
        panel._stop_dayz_process()
        panel._stop_detect_suppress_until = 0.0

        panel._launcher_controller.is_dayz_running.return_value = True  # type: ignore[union-attr]
        panel._check_game_process()

        assert panel._state == LaunchFlowState.RUNNING

    def test_on_game_launched_stays_preparing(self, panel: ServerModsPanel) -> None:
        panel._set_state(LaunchFlowState.PREPARING)
        panel._connect_in_progress = True
        panel._on_game_launched()
        assert panel._state == LaunchFlowState.PREPARING
        assert not panel._connect_in_progress
        assert panel._launch_grace_until == 0.0

    def test_on_launch_error_restores_widget(self, panel: ServerModsPanel) -> None:
        panel._set_state(LaunchFlowState.PREPARING)
        panel._on_launch_error("boom")
        assert panel.stack.currentWidget() is panel.widget
