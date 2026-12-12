"""Tests for LaunchManager beyond the password-prompt coverage.

Covers Steam launch errors, preparation guards, coordinator lifecycle,
and mod progress forwarding to the server mods widget.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.types.mod_progress import ModDownloadPhase, ModProgress
from gui.server_browser.selected_server_components.launch import LaunchManager

LAUNCH_MODULE = "gui.server_browser.selected_server_components.launch"


@pytest.fixture
def mocks() -> SimpleNamespace:
    """Typed mocks for the LaunchManager constructor dependencies."""
    steam = MagicMock()
    steam.launch_steam = AsyncMock()
    return SimpleNamespace(
        steam=steam,
        launcher=MagicMock(),
        prefs=MagicMock(),
    )


@pytest.fixture
def manager(mocks: SimpleNamespace) -> LaunchManager:
    """LaunchManager with mocked services and a stub progress view."""
    m = LaunchManager(
        steam_integration_service=mocks.steam,
        launcher_controller=mocks.launcher,
        preferences_controller=mocks.prefs,
    )
    m._progress_view = MagicMock()
    return m


def _server() -> dict[str, Any]:
    return {"name": "Test Server", "ip": "1.2.3.4", "port": 2302}


class TestLaunchSteam:
    @pytest.mark.asyncio
    async def test_launch_steam_success(
        self, manager: LaunchManager, mocks: SimpleNamespace
    ) -> None:
        await manager.launch_steam()
        mocks.steam.launch_steam.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_launch_steam_error_shows_dialog(
        self, manager: LaunchManager, mocks: SimpleNamespace
    ) -> None:
        mocks.steam.launch_steam.side_effect = RuntimeError("steam missing")
        with patch(f"{LAUNCH_MODULE}.DialogFactory") as dialog:
            await manager.launch_steam()
        dialog.critical.assert_called_once()
        assert "Launch Failed" in dialog.critical.call_args[0]


class TestLaunchDayzPreparation:
    def test_no_server_shows_warning(self, manager: LaunchManager) -> None:
        with patch(f"{LAUNCH_MODULE}.DialogFactory") as dialog:
            assert manager.launch_dayz_preparation(None, False) is False
        dialog.warning.assert_called_once()
        assert "No Server" in dialog.warning.call_args[0]
        manager._progress_view.show_error.assert_called_once_with("No Server")  # type: ignore[union-attr]

    def test_missing_progress_view_returns_false(self) -> None:
        m = LaunchManager(
            steam_integration_service=MagicMock(),
            launcher_controller=MagicMock(),
            preferences_controller=MagicMock(),
        )
        assert m.launch_dayz_preparation(_server(), False) is False

    def test_existing_coordinator_is_cancelled(self, manager: LaunchManager) -> None:
        old_coordinator = MagicMock()
        manager._current_coordinator = old_coordinator
        with patch(f"{LAUNCH_MODULE}.LaunchCoordinator") as coordinator_cls:
            assert manager.launch_dayz_preparation(_server(), False) is True
        old_coordinator.cancel.assert_called_once()
        coordinator_cls.assert_called_once()
        # Disconnect precedes cancel so late emissions cannot flicker the UI.
        old_coordinator.disconnect_internal_signals.assert_called_once_with()
        call_names = [call[0] for call in old_coordinator.mock_calls]
        assert call_names.index("disconnect_internal_signals") < call_names.index(
            "cancel"
        )

    def test_coordinator_receives_launcher_controller(
        self, manager: LaunchManager, mocks: SimpleNamespace
    ) -> None:
        """The coordinator is wired to the launcher controller, not the service."""
        with patch(f"{LAUNCH_MODULE}.LaunchCoordinator") as coordinator_cls:
            assert manager.launch_dayz_preparation(_server(), False) is True
        _, kwargs = coordinator_cls.call_args
        assert kwargs["launcher_controller"] is mocks.launcher

    def test_coordinator_creation_error_shows_critical(
        self, manager: LaunchManager
    ) -> None:
        with (
            patch(
                f"{LAUNCH_MODULE}.LaunchCoordinator",
                side_effect=OSError("cannot create"),
            ),
            patch(f"{LAUNCH_MODULE}.DialogFactory") as dialog,
        ):
            assert manager.launch_dayz_preparation(_server(), False) is False
        dialog.critical.assert_called_once()
        manager._progress_view.show_error.assert_called_once_with(  # type: ignore[union-attr]
            "Preparation Failed"
        )

    def test_success_returns_true_and_stores_coordinator(
        self, manager: LaunchManager
    ) -> None:
        with patch(f"{LAUNCH_MODULE}.LaunchCoordinator") as coordinator_cls:
            coordinator = coordinator_cls.return_value
            assert manager.launch_dayz_preparation(_server(), True) is True
        coordinator.prepare_launch.assert_called_once()
        _, kwargs = coordinator.prepare_launch.call_args
        assert kwargs["force_mod_validation"] is True
        assert manager._current_coordinator is coordinator


class TestExecuteFinalConnect:
    def test_no_coordinator_does_nothing(self, manager: LaunchManager) -> None:
        manager.execute_final_connect()  # must not raise

    def test_delegates_to_coordinator(self, manager: LaunchManager) -> None:
        coordinator = MagicMock()
        manager._current_coordinator = coordinator
        manager.execute_final_connect()
        coordinator.execute_final_launch.assert_called_once_with(None)

    def test_delegates_fresh_server_data(self, manager: LaunchManager) -> None:
        coordinator = MagicMock()
        manager._current_coordinator = coordinator
        server_data = {"id": "1", "details": {"modIds": ["12345678"]}}
        manager.execute_final_connect(server_data)
        coordinator.execute_final_launch.assert_called_once_with(server_data)


class TestCancelCurrentPreparation:
    def test_no_coordinator_does_nothing(self, manager: LaunchManager) -> None:
        manager.cancel_current_preparation()  # must not raise

    def test_cancels_coordinator(self, manager: LaunchManager) -> None:
        coordinator = MagicMock()
        manager._current_coordinator = coordinator
        manager.cancel_current_preparation()
        coordinator.cancel.assert_called_once()

    def test_request_cancel_after_current_download_delegates(
        self, manager: LaunchManager
    ) -> None:
        coordinator = MagicMock()
        manager._current_coordinator = coordinator
        manager.request_cancel_after_current_download()
        coordinator.request_soft_cancel.assert_called_once_with()
        coordinator.cancel.assert_not_called()


class TestDependencyInjection:
    def test_set_progress_view(self, manager: LaunchManager) -> None:
        view = MagicMock()
        manager.set_progress_view(view)
        assert manager._progress_view is view

    def test_set_server_mods_widget(self, manager: LaunchManager) -> None:
        widget = MagicMock()
        manager.set_server_mods_widget(widget)
        assert manager._server_mods_widget is widget


class TestCoordinatorModProgress:
    @pytest.fixture
    def mods_widget(self, manager: LaunchManager) -> MagicMock:
        widget = MagicMock()
        manager._server_mods_widget = widget
        return widget

    def test_without_widget_only_logs(
        self, manager: LaunchManager, qapp: Any = None
    ) -> None:
        manager._on_coordinator_mod_progress(
            ModProgress("mod1", ModDownloadPhase.DOWNLOADING, 50, 10, 20)
        )

    def test_completed_marks_mod_installed(
        self, manager: LaunchManager, mods_widget: MagicMock
    ) -> None:
        manager._on_coordinator_mod_progress(
            ModProgress("mod1", ModDownloadPhase.COMPLETED, 100, 20, 20)
        )
        mods_widget._progress_handlers.mark_mod_installed.assert_called_once_with(
            "mod1"
        )

    def test_error_progress_updates_cell(
        self, manager: LaunchManager, mods_widget: MagicMock
    ) -> None:
        manager._on_coordinator_mod_progress(
            ModProgress("mod1", ModDownloadPhase.FAILED, -1, 0, 20)
        )
        handlers = mods_widget._progress_handlers
        handlers.setup_mod_progress.assert_called_once_with("mod1")
        handlers.update_mod_progress.assert_called_once_with(
            "mod1", -1, "Download failed", 0, 20
        )

    def test_pending_progress_sets_up_widget(
        self, manager: LaunchManager, mods_widget: MagicMock
    ) -> None:
        manager._on_coordinator_mod_progress(
            ModProgress("mod1", ModDownloadPhase.PENDING, 0, 0, 20)
        )
        mods_widget._progress_handlers.setup_mod_progress.assert_called_once_with(
            "mod1"
        )
        mods_widget._progress_handlers.update_mod_progress.assert_not_called()

    def test_regular_progress_keeps_empty_message(
        self, manager: LaunchManager, mods_widget: MagicMock
    ) -> None:
        manager._on_coordinator_mod_progress(
            ModProgress("mod1", ModDownloadPhase.DOWNLOADING, 42, 8, 20)
        )
        handlers = mods_widget._progress_handlers
        handlers.setup_mod_progress.assert_called_once_with("mod1")
        handlers.update_mod_progress.assert_called_once_with("mod1", 42, "", 8, 20)

    @pytest.mark.parametrize(
        ("phase", "message", "expected"),
        [
            (ModDownloadPhase.INITIALIZING, "", "Initializing Steam download..."),
            (ModDownloadPhase.WAITING_FOR_STEAM, "", "Waiting for Steam..."),
            (ModDownloadPhase.PREPARING, "Integrity fail", "Integrity fail"),
        ],
    )
    def test_informative_phases_forward_their_text(
        self,
        manager: LaunchManager,
        mods_widget: MagicMock,
        phase: ModDownloadPhase,
        message: str,
        expected: str,
    ) -> None:
        progress = ModProgress("mod1", phase, 10, 2, 20, message=message)
        manager._on_coordinator_mod_progress(progress)
        handlers = mods_widget._progress_handlers
        handlers.update_mod_progress.assert_called_once_with(
            "mod1", 10, expected, 2, 20
        )
