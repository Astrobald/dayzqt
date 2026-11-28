"""
Tests for the ServerModsPanel launch flow state machine.

The panel drives the single action button through the states:
NO_SERVER -> PLAY -> PREPARING -> CONNECT.
"""

import asyncio
import concurrent.futures
from typing import Any, cast
from unittest.mock import MagicMock

import pytest
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication

from gui.server_browser.server_browser_panels import (
    LaunchFlowState,
    ServerModsPanel,
)
from gui.theme.colors import (
    build_palette,
    current_palette,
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
    # Default preferences: auto-connect disabled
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

    def test_button_fill_uses_theme_primary(
        self, panel: ServerModsPanel, qapp: QApplication
    ) -> None:
        qapp.setStyleSheet("")
        role = QPalette.ColorRole.Button
        actual = panel.action_button.palette().color(role).name()
        assert actual == QColor(current_palette().PRIMARY).name()

    def test_button_fill_resyncs_on_theme_change(self, panel: ServerModsPanel) -> None:
        install_palette(build_theme_palette("Brume"))
        try:
            panel.update_theme()
            role = QPalette.ColorRole.Button
            actual = panel.action_button.palette().color(role).name()
            assert actual == QColor(current_palette().PRIMARY).name()
        finally:
            install_palette(build_palette(True, None))


class TestStateTransitions:
    """Tests for PLAY -> PREPARING -> CONNECT transitions."""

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
        assert not panel.action_button.isEnabled()
        assert panel._launch_in_progress

    def test_launch_ready_morphs_button_to_connect(
        self, panel: ServerModsPanel
    ) -> None:
        panel.update_mods(SERVER_A)
        panel.action_button.click()

        panel.progress_panel.launch_ready.emit()
        assert panel._state == LaunchFlowState.CONNECT
        assert panel.action_button.text() == "\U0001f680 Connect to Server"
        assert panel.action_button.isEnabled()

    def test_launch_ready_auto_connects_when_preference_enabled(
        self, panel: ServerModsPanel
    ) -> None:
        cast(MagicMock, panel._preferences_controller).get.return_value = True
        connect_spy = MagicMock()
        panel.connect_requested.connect(connect_spy)

        panel.update_mods(SERVER_A)
        panel.action_button.click()
        panel.progress_panel.launch_ready.emit()

        connect_spy.assert_called_once()
        assert not panel._launch_in_progress

    def test_connect_click_emits_connect_requested(
        self, panel: ServerModsPanel
    ) -> None:
        panel.update_mods(SERVER_A)
        panel.action_button.click()
        panel.progress_panel.launch_ready.emit()

        connect_spy = MagicMock()
        panel.connect_requested.connect(connect_spy)
        panel.action_button.click()

        connect_spy.assert_called_once()
        assert not panel.action_button.isEnabled()
        assert not panel._launch_in_progress

    def test_game_launched_switches_to_running(self, panel: ServerModsPanel) -> None:
        panel.update_mods(SERVER_A)
        panel.action_button.click()
        panel.progress_panel.launch_ready.emit()
        panel.action_button.click()  # Connect

        panel.progress_panel.game_launched.emit()
        assert panel._state == LaunchFlowState.WAITING
        assert panel.action_button.isEnabled()
        assert not panel._launch_in_progress

    def test_launch_error_allows_retry(self, panel: ServerModsPanel) -> None:
        panel.update_mods(SERVER_A)
        panel.action_button.click()

        panel.progress_panel.launch_error.emit("boom")
        assert panel._state == LaunchFlowState.PLAY
        assert panel.action_button.isEnabled()
        assert not panel._launch_in_progress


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
        """Drive the panel to CONNECT with the final launch in flight."""
        panel.update_mods(SERVER_A)
        panel.action_button.click()
        panel.progress_panel.launch_ready.emit()
        panel.action_button.click()  # Connect to Server
        assert panel._connect_in_progress

    def test_same_server_refresh_ignored_during_connect(
        self, panel: ServerModsPanel
    ) -> None:
        """A2S refresh of the same server must not degrade CONNECT to PLAY.

        Regression: ``_launch_in_progress`` is cleared when the final
        connect starts, so ``update_mods`` recomputed the action state from
        the mod status — flipping CONNECT back to a clickable PLAY whose
        new preparation would cancel the in-flight launch.
        """
        self._reach_connect_state(panel)
        panel.update_mods(dict(SERVER_A))

        assert panel._state == LaunchFlowState.CONNECT
        assert not panel.action_button.isEnabled()
        assert panel._connect_in_progress

    def test_connect_flag_cleared_on_launch_error(self, panel: ServerModsPanel) -> None:
        self._reach_connect_state(panel)
        panel.progress_panel.launch_error.emit("boom")

        assert not panel._connect_in_progress
        assert panel._state == LaunchFlowState.PLAY
        assert panel.action_button.isEnabled()

    def test_connect_flag_cleared_on_game_launched(
        self, panel: ServerModsPanel
    ) -> None:
        self._reach_connect_state(panel)
        panel.progress_panel.game_launched.emit()

        assert not panel._connect_in_progress
        assert panel._state == LaunchFlowState.WAITING

    def test_other_server_still_updates_during_connect(
        self, panel: ServerModsPanel
    ) -> None:
        """Selecting a different server is not blocked by the connect guard."""
        self._reach_connect_state(panel)
        panel.update_mods(SERVER_B)

        assert panel._current_server == SERVER_B
        assert panel._state == LaunchFlowState.PLAY


class TestRunningState:
    """Tests for the RUNNING state when DayZ process is active."""

    def test_game_launched_switches_to_running(self, panel: ServerModsPanel) -> None:
        panel.update_mods(SERVER_A)
        panel.action_button.click()
        panel.progress_panel.launch_ready.emit()
        panel.action_button.click()  # Connect

        panel.progress_panel.game_launched.emit()
        assert panel._state == LaunchFlowState.WAITING
        assert panel.action_button.text() == "\U000023f3 Waiting DayZ"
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

    def test_check_game_process_ignored_when_preparing(
        self, panel: ServerModsPanel
    ) -> None:
        panel.update_mods(SERVER_A)
        panel.action_button.click()
        assert panel._state == LaunchFlowState.PREPARING

        panel._launcher_controller.is_dayz_running.return_value = True  # type: ignore[union-attr]  # pyright: ignore[reportOptionalMemberAccess]
        panel._check_game_process()

        assert panel._state == LaunchFlowState.PREPARING
        panel._launcher_controller.is_dayz_running.assert_not_called()  # type: ignore[union-attr]  # pyright: ignore[reportOptionalMemberAccess]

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


class TestPreparingNeverFreezes:
    """Regression (doc 07 V2): the action button is always re-synced.

    When the user clicks "Install Required Mods" / "Update Required Mods"
    and there is nothing left to do, the operation returns early. Previously
    no signal was emitted, so the button stayed on ``PREPARING`` (disabled)
    until the user selected another server.
    """

    def test_install_with_nothing_to_do_returns_to_play(
        self, panel: ServerModsPanel
    ) -> None:
        panel.update_mods(SERVER_VANILLA)
        panel._state = LaunchFlowState.INSTALL_MODS

        panel._start_install_mods()

        assert panel._state == LaunchFlowState.PLAY
        assert panel.action_button.isEnabled()

    def test_update_with_nothing_to_do_returns_to_play(
        self, panel: ServerModsPanel
    ) -> None:
        panel.update_mods(SERVER_VANILLA)
        panel._state = LaunchFlowState.UPDATE_MODS

        panel._start_update_mods()

        assert panel._state == LaunchFlowState.PLAY
        assert panel.action_button.isEnabled()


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
        """RUNNING/WAITING/PREPARING are left alone by the degraded gate."""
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

    def test_install_status_sets_install_state(self, panel: ServerModsPanel) -> None:
        self._status(panel, "install")
        panel.update_mods(SERVER_A)
        panel._update_action_button_state()
        assert panel._state == LaunchFlowState.INSTALL_MODS
        assert "Install Required Mods" in panel.action_button.text()

    def test_install_and_update_status(self, panel: ServerModsPanel) -> None:
        self._status(panel, "install_and_update")
        panel.update_mods(SERVER_A)
        panel._update_action_button_state()
        assert panel._state == LaunchFlowState.INSTALL_MODS
        assert "Install & Update Mods" in panel.action_button.text()

    def test_update_status_sets_update_state(self, panel: ServerModsPanel) -> None:
        self._status(panel, "update")
        panel.update_mods(SERVER_A)
        panel._update_action_button_state()
        assert panel._state == LaunchFlowState.UPDATE_MODS
        assert "Update Required Mods" in panel.action_button.text()

    def test_version_warnings_add_tooltip_hint(self, panel: ServerModsPanel) -> None:
        panel.widget.get_mod_status = MagicMock(return_value="play")  # type: ignore[method-assign]
        panel.widget.has_version_warnings = MagicMock(return_value=True)  # type: ignore[method-assign]
        panel.update_mods(SERVER_A)
        panel._update_action_button_state()
        assert panel._state == LaunchFlowState.PLAY
        assert "Version Warning" in panel.action_button.toolTip()

    @pytest.mark.parametrize(
        "state", [LaunchFlowState.WAITING, LaunchFlowState.RUNNING]
    )
    def test_transient_launch_states_not_downgraded_by_mod_refresh(
        self, panel: ServerModsPanel, state: LaunchFlowState
    ) -> None:
        """Mod-status refreshes must not flip WAITING/RUNNING back to PLAY.

        Regression: ``_update_action_button_state`` recomputed the state
        from ``get_mod_status()`` unconditionally, so any server refresh or
        ``mods_status_changed`` while DayZ was launching/running showed a
        clickable "Play DayZ" until the 2s process probe repaired it.
        """
        panel.update_mods(SERVER_A)
        panel._set_state(state)
        panel._update_action_button_state()
        panel.widget.mods_status_changed.emit()
        assert panel._state == state

    def test_waiting_click_still_recovers_via_forced_recompute(
        self, panel: ServerModsPanel
    ) -> None:
        """Cancelling WAITING must bypass the transient-state guard."""
        panel.update_mods(SERVER_A)
        panel._set_state(LaunchFlowState.WAITING)
        panel._on_action_clicked()
        assert panel._state == LaunchFlowState.PLAY


class TestActionClickDispatch:
    """_on_action_clicked state dispatch branches."""

    def test_install_mods_click_starts_install(self, panel: ServerModsPanel) -> None:
        panel.update_mods(SERVER_A)
        panel._state = LaunchFlowState.INSTALL_MODS
        panel.widget.get_mod_status = MagicMock(return_value="install")  # type: ignore[method-assign]
        install = MagicMock()
        panel.widget._mod_operations.install_all_missing = install  # type: ignore[method-assign]
        panel._on_action_clicked()
        install.assert_called_once()

    def test_update_mods_click_starts_update(self, panel: ServerModsPanel) -> None:
        panel.update_mods(SERVER_A)
        panel._state = LaunchFlowState.UPDATE_MODS
        update = MagicMock()
        panel.widget._mod_operations.update_all_outdated = update  # type: ignore[method-assign]
        panel._on_action_clicked()
        update.assert_called_once()

    def test_connect_click_requests_connect(self, panel: ServerModsPanel) -> None:
        panel.update_mods(SERVER_A)
        panel._set_state(LaunchFlowState.CONNECT)
        connected: list[Any] = []
        panel.connect_requested.connect(lambda: connected.append(1))
        panel._on_action_clicked()
        assert connected == [1]
        assert panel.action_button.text() == "\U0001f680 Connecting..."

    def test_waiting_click_cancels_back_to_play(self, panel: ServerModsPanel) -> None:
        panel.update_mods(SERVER_A)
        panel._set_state(LaunchFlowState.WAITING)
        panel._launch_grace_until = 123.0
        panel._on_action_clicked()
        assert panel._launch_grace_until == 0.0
        assert panel._state == LaunchFlowState.PLAY


class TestSetStateBranches:
    """Direct _set_state coverage for every LaunchFlowState."""

    @pytest.mark.parametrize(
        "state",
        [
            LaunchFlowState.NO_SERVER,
            LaunchFlowState.PLAY,
            LaunchFlowState.INSTALL_MODS,
            LaunchFlowState.UPDATE_MODS,
            LaunchFlowState.PREPARING,
            LaunchFlowState.CONNECT,
            LaunchFlowState.RUNNING,
            LaunchFlowState.WAITING,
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


class TestProcessCheckWaiting:
    """_check_game_process WAITING-state branches."""

    def _to_waiting(self, panel: ServerModsPanel) -> None:
        panel.update_mods(SERVER_A)
        panel._set_state(LaunchFlowState.WAITING)

    def test_waiting_detects_process_switches_to_running(
        self, panel: ServerModsPanel
    ) -> None:
        self._to_waiting(panel)
        panel._launcher_controller.is_dayz_running.return_value = True  # type: ignore[union-attr]
        panel._check_game_process()
        assert panel._state == LaunchFlowState.RUNNING

    def test_waiting_grace_expired_shows_not_detected(
        self, panel: ServerModsPanel
    ) -> None:
        self._to_waiting(panel)
        panel._launcher_controller.is_dayz_running.return_value = False  # type: ignore[union-attr]
        panel._launch_grace_until = 0.0
        panel.show_launch_progress_checkbox.setChecked(True)
        panel._check_game_process()
        assert panel._state == LaunchFlowState.PLAY
        assert "not detected" in panel.action_button.text()
        assert panel.stack.currentWidget() is panel.progress_panel

    def test_waiting_grace_not_expired_keeps_waiting(
        self, panel: ServerModsPanel
    ) -> None:
        self._to_waiting(panel)
        panel._launcher_controller.is_dayz_running.return_value = False  # type: ignore[union-attr]
        panel._launch_grace_until = 999999.0
        panel._check_game_process()
        assert panel._state == LaunchFlowState.WAITING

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

    def test_on_game_launched_sets_waiting(self, panel: ServerModsPanel) -> None:
        panel._on_game_launched()
        assert panel._state == LaunchFlowState.WAITING
        assert panel._launch_grace_until > 0

    def test_on_launch_error_restores_widget(self, panel: ServerModsPanel) -> None:
        panel._set_state(LaunchFlowState.PREPARING)
        panel._on_launch_error("boom")
        assert panel.stack.currentWidget() is panel.widget


class TestInstallAndUpdateDispatch:
    def test_install_and_update_click_calls_combined_op(
        self, panel: ServerModsPanel
    ) -> None:
        panel.update_mods(SERVER_A)
        panel._state = LaunchFlowState.INSTALL_MODS
        panel.widget.get_mod_status = MagicMock(return_value="install_and_update")  # type: ignore[method-assign]
        combined = MagicMock()
        panel.widget._mod_operations.install_and_update_all = combined  # type: ignore[method-assign]
        panel._on_action_clicked()
        combined.assert_called_once()
