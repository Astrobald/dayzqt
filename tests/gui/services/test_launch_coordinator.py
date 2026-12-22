"""Tests for LaunchCoordinator."""

from __future__ import annotations

import asyncio
import subprocess
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.types.mod_progress import ModDownloadPhase, ModProgress
from core.utils.cancellation import CancellationToken
from gui.common.launch_coordinator import LaunchCoordinator, LaunchSignals
from gui.common.launch_progress_panel import LaunchProgressPanel


@pytest.fixture
def mock_game_launcher() -> MagicMock:
    return MagicMock()


@pytest.fixture
def mock_progress_view() -> MagicMock:
    return MagicMock(spec=LaunchProgressPanel)


@pytest.fixture
def coordinator(
    mock_game_launcher: MagicMock,
    mock_progress_view: MagicMock,
) -> LaunchCoordinator:
    return LaunchCoordinator(
        launcher_controller=mock_game_launcher,
        progress_view=mock_progress_view,
    )


class TestInit:
    """Tests for LaunchCoordinator.__init__."""

    def test_stores_dependencies(
        self,
        coordinator: LaunchCoordinator,
        mock_game_launcher: MagicMock,
        mock_progress_view: MagicMock,
    ) -> None:
        """Dependencies are stored."""
        assert coordinator.launcher_controller is mock_game_launcher
        assert coordinator.progress_view is mock_progress_view

    def test_signals_created(self, coordinator: LaunchCoordinator) -> None:
        """LaunchSignals instance is created."""
        assert isinstance(coordinator.signals, LaunchSignals)

    def test_launch_params_is_none(self, coordinator: LaunchCoordinator) -> None:
        """launch_params starts as None."""
        assert coordinator.launch_params is None

    def test_on_launch_ready_none_payload_does_not_raise(
        self, coordinator: LaunchCoordinator
    ) -> None:
        """A None launch payload is tolerated instead of crashing the slot."""
        coordinator._on_launch_ready(None)
        assert coordinator.launch_params is None

    def test_state_initialization(self, coordinator: LaunchCoordinator) -> None:
        """State attributes are initialized correctly."""
        assert coordinator._total_mods == 0
        assert coordinator._downloaded_mods == []
        assert coordinator._downloaded_size == 0
        assert coordinator._server_name == ""
        assert coordinator._server_address == ""
        assert coordinator.current_mod_statuses == {}
        assert coordinator.cancellation_token is None


class TestPrepareLaunch:
    """Tests for prepare_launch."""

    def test_prepare_launch_resets_progress_view(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """prepare_launch resets the progress view."""
        with patch.object(coordinator, "_start_background_launch"):
            coordinator.prepare_launch(
                {"name": "MyServer", "ip": "1.2.3.4", "port": 27015}
            )
        mock_progress_view.reset.assert_called_once_with("MyServer", "1.2.3.4:27015")

    def test_prepare_launch_calls_ensure_steam_status(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """prepare_launch calls ensure_steam_status_before_mods."""
        with patch.object(coordinator, "_start_background_launch"):
            coordinator.prepare_launch({"name": "Test", "ip": "1.2.3.4", "port": 27015})
        mock_progress_view.ensure_steam_status_before_mods.assert_called_once()

    def test_prepare_launch_creates_cancellation_token(
        self, coordinator: LaunchCoordinator
    ) -> None:
        """A CancellationToken is created."""
        with patch.object(coordinator, "_start_background_launch"):
            coordinator.prepare_launch({"name": "Test"})
        assert coordinator.cancellation_token is not None
        assert isinstance(coordinator.cancellation_token, CancellationToken)

    def test_prepare_launch_with_missing_fields_uses_defaults(
        self, coordinator: LaunchCoordinator
    ) -> None:
        """Missing name/ip/port use 'Unknown' defaults."""
        with patch.object(coordinator, "_start_background_launch"):
            coordinator.prepare_launch({})
        coordinator.progress_view.reset.assert_called_once_with(  # type: ignore[attr-defined]
            "Unknown", "Unknown:Unknown"
        )


class TestStartBackgroundLaunch:
    """Tests for _start_background_launch."""

    def test_creates_task_in_running_loop(self, coordinator: LaunchCoordinator) -> None:
        """When a loop is running, a task is created."""
        mock_loop = MagicMock()
        with patch(
            "gui.common.launch_coordinator.asyncio.get_running_loop",
            return_value=mock_loop,
        ):
            coordinator._start_background_launch(
                {"name": "test"}, False, CancellationToken()
            )
        mock_loop.create_task.assert_called_once()

    def test_falls_back_to_async_runtime_without_loop(
        self, coordinator: LaunchCoordinator
    ) -> None:
        """Without a running loop, falls back to async_runtime."""
        mock_runtime = MagicMock()
        with (
            patch(
                "gui.common.launch_coordinator.asyncio.get_running_loop",
                side_effect=RuntimeError("no running loop"),
            ),
            patch(
                "gui.common.launch_coordinator.AsyncRuntime",
                return_value=mock_runtime,
            ),
        ):
            coordinator._start_background_launch(
                {"name": "test"}, False, CancellationToken()
            )
            mock_runtime.submit_coroutine.assert_called_once()


class TestSignalHandlers:
    """Tests for signal handler methods."""

    def test_on_progress_updated(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """_on_progress_updated delegates to progress_view."""
        coordinator._on_progress_updated("Loading mods", 50)
        mock_progress_view.update_status.assert_called_once_with("Loading mods", 50)

    def test_on_status_updated(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """_on_status_updated delegates to progress_view."""
        coordinator._on_status_updated("Connecting to Steam")
        mock_progress_view.update_status.assert_called_once_with("Connecting to Steam")

    def test_on_summary_updated(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """_on_summary_updated delegates to progress_view."""
        coordinator._on_summary_updated(["mod1"], ["mod2"])
        mock_progress_view.update_summary.assert_called_once_with(["mod1"], ["mod2"])

    def test_on_launch_failed(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """_on_launch_failed shows error on progress view."""
        coordinator._on_launch_failed("Connection refused")
        mock_progress_view.show_error.assert_called_once_with("Connection refused")

    def test_on_launch_completed(self, coordinator: LaunchCoordinator) -> None:
        """_on_launch_completed logs completion without crashing."""
        # Create bare instance to avoid Qt setup
        bare = LaunchCoordinator.__new__(LaunchCoordinator)
        bare._on_launch_completed()

    def test_on_game_launched(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """_on_game_launched calls mark_game_launched."""
        coordinator._on_game_launched()
        mock_progress_view.mark_game_launched.assert_called_once()

    def test_on_mod_progress_updated_positive_sizes(
        self, coordinator: LaunchCoordinator
    ) -> None:
        """Mod progress with positive sizes updates status and skips async task."""
        with patch(
            "gui.common.launch_coordinator.asyncio.get_running_loop",
            side_effect=RuntimeError(),
        ):
            coordinator._on_mod_progress_updated(
                ModProgress("123", ModDownloadPhase.DOWNLOADING, 50, 1024, 2048)
            )

        assert "123" in coordinator.current_mod_statuses
        status = coordinator.current_mod_statuses["123"]
        assert status["status"] == "Downloading"
        assert status["progress"] == 50
        assert status["current_size"] == 1024
        assert status["total_size"] == 2048

    def test_on_mod_progress_updated_large_sizes_preserved(
        self, coordinator: LaunchCoordinator
    ) -> None:
        """Sizes above 2 GB pass through the object signal untruncated."""
        big_current = 3 * 1024**3
        big_total = 4 * 1024**3
        with patch(
            "gui.common.launch_coordinator.asyncio.get_running_loop",
            side_effect=RuntimeError(),
        ):
            coordinator._on_mod_progress_updated(
                ModProgress(
                    "123",
                    ModDownloadPhase.DOWNLOADING,
                    75,
                    big_current,
                    big_total,
                )
            )

        status = coordinator.current_mod_statuses["123"]
        assert status["current_size"] == big_current
        assert status["total_size"] == big_total

    def test_on_mod_progress_updated_completed_tracks_download(
        self, coordinator: LaunchCoordinator
    ) -> None:
        """Completed mods are tracked for summary."""
        with patch(
            "gui.common.launch_coordinator.asyncio.get_running_loop",
            side_effect=RuntimeError(),
        ):
            coordinator._on_mod_progress_updated(
                ModProgress("123", ModDownloadPhase.COMPLETED, 100, 1024, 2048)
            )

        assert "123" in coordinator._downloaded_mods
        assert coordinator._downloaded_size == 2048

    def test_on_mod_progress_updated_zero_total_no_download(
        self, coordinator: LaunchCoordinator
    ) -> None:
        """Completed mod with zero total_size adds 0 to downloaded_size."""
        with patch(
            "gui.common.launch_coordinator.asyncio.get_running_loop",
            side_effect=RuntimeError(),
        ):
            coordinator._on_mod_progress_updated(
                ModProgress("789", ModDownloadPhase.COMPLETED, 100, 100, 0)
            )

        assert "789" in coordinator._downloaded_mods
        assert coordinator._downloaded_size == 0

    def test_on_mod_progress_updated_not_completed_no_track(
        self, coordinator: LaunchCoordinator
    ) -> None:
        """Non-completed mods are not tracked for download summary."""
        with patch(
            "gui.common.launch_coordinator.asyncio.get_running_loop",
            side_effect=RuntimeError(),
        ):
            coordinator._on_mod_progress_updated(
                ModProgress("123", ModDownloadPhase.DOWNLOADING, 50, 100, 200)
            )

        assert "123" not in coordinator._downloaded_mods

    @pytest.mark.asyncio
    async def test_on_mod_progress_updates_progress_view(
        self, coordinator: LaunchCoordinator, mock_progress_view: MagicMock
    ) -> None:
        """With a running loop, mod progress is forwarded to the progress view."""
        coordinator._on_mod_progress_updated(
            ModProgress("123", ModDownloadPhase.DOWNLOADING, 50, 1024, 2048)
        )

        await asyncio.sleep(0)
        mock_progress_view.update_mod_progress.assert_awaited_once_with(
            ModProgress("123", ModDownloadPhase.DOWNLOADING, 50, 1024, 2048)
        )

    def test_on_mod_progress_updated_already_downloaded_no_track(
        self, coordinator: LaunchCoordinator
    ) -> None:
        """Already downloaded mod is not tracked again."""
        with patch(
            "gui.common.launch_coordinator.asyncio.get_running_loop",
            side_effect=RuntimeError(),
        ):
            coordinator._on_mod_progress_updated(
                ModProgress("123", ModDownloadPhase.COMPLETED, 100, 1024, 2048)
            )
            coordinator._on_mod_progress_updated(
                ModProgress("123", ModDownloadPhase.COMPLETED, 100, 1024, 2048)
            )

        assert coordinator._downloaded_mods.count("123") == 1

    def test_on_server_mods_updated_no_running_loop(
        self, coordinator: LaunchCoordinator
    ) -> None:
        """Without running loop, server mods update is skipped."""
        with patch(
            "gui.common.launch_coordinator.asyncio.get_running_loop",
            side_effect=RuntimeError(),
        ):
            coordinator._on_server_mods_updated([{"id": "123", "name": "Test Mod"}])

    def test_on_server_mods_updated_with_running_loop(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """With running loop, _create_task is used to update server mods."""
        coordinator.current_mod_statuses["123"] = {
            "status": "completed",
            "progress": 100,
            "current_size": 1024,
            "total_size": 2048,
        }

        mock_task = MagicMock()
        with (
            patch(
                "gui.common.launch_coordinator.asyncio.get_running_loop",
            ),
            patch.object(
                coordinator, "_create_task", return_value=mock_task
            ) as mock_create,
        ):
            coordinator._on_server_mods_updated([{"id": "123", "name": "Test Mod"}])
            mock_create.assert_called_once()


class TestLaunchReady:
    """Tests for _on_launch_ready."""

    def test_launch_ready_sets_params(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """Launch params are stored and progress view updated."""
        launch_params: dict[str, Any] = {"mod_info": {"total_mods": 5}}
        coordinator._on_launch_ready(launch_params)

        assert coordinator.launch_params == launch_params
        mock_progress_view.show_launch_summary.assert_called_once()
        mock_progress_view.mark_ready.assert_called_once()

    def test_launch_ready_empty_params(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """Empty launch params still triggers UI updates."""
        coordinator._on_launch_ready({})

        mock_progress_view.show_launch_summary.assert_called_once()
        mock_progress_view.mark_ready.assert_called_once()


class TestCleanupTask:
    """Tests for _cleanup_task."""

    def test_cancels_running_launch_task(self, coordinator: LaunchCoordinator) -> None:
        """Running launch task is cancelled."""
        mock_task = MagicMock()
        mock_task.done.return_value = False
        coordinator._launch_task = mock_task

        coordinator._cleanup_task()

        mock_task.cancel.assert_called_once()
        assert coordinator._launch_task is None

    def test_skips_done_task(self, coordinator: LaunchCoordinator) -> None:
        """Completed tasks are not cancelled."""
        mock_task = MagicMock()
        mock_task.done.return_value = True
        coordinator._launch_task = mock_task

        coordinator._cleanup_task()

        mock_task.cancel.assert_not_called()

    def test_cancels_active_tasks(self, coordinator: LaunchCoordinator) -> None:
        """All pending active tasks are cancelled."""
        task1 = MagicMock()
        task1.done.return_value = False
        task2 = MagicMock()
        task2.done.return_value = False
        coordinator._active_tasks = {task1, task2}

        coordinator._cleanup_task()

        task1.cancel.assert_called_once()
        task2.cancel.assert_called_once()
        assert len(coordinator._active_tasks) == 0

    def test_mixed_done_and_pending_tasks(self, coordinator: LaunchCoordinator) -> None:
        """Done tasks are skipped, pending tasks are cancelled."""
        done_task = MagicMock()
        done_task.done.return_value = True
        pending_task = MagicMock()
        pending_task.done.return_value = False
        coordinator._active_tasks = {done_task, pending_task}

        coordinator._cleanup_task()

        pending_task.cancel.assert_called_once()
        done_task.cancel.assert_not_called()
        assert len(coordinator._active_tasks) == 0

    def test_no_task_is_safe(self, coordinator: LaunchCoordinator) -> None:
        """No launch task is safe."""
        coordinator._launch_task = None
        coordinator._cleanup_task()


class TestCancel:
    """Tests for cancel."""

    def test_cancel_with_token(self, coordinator: LaunchCoordinator) -> None:
        """Cancel calls token.cancel and cleanup."""
        token = MagicMock(spec=CancellationToken)
        coordinator.cancellation_token = token
        with patch.object(coordinator, "_cleanup_task") as mock_cleanup:
            coordinator.cancel()
            token.cancel.assert_called_once()
            mock_cleanup.assert_called_once()

    def test_cancel_without_token(self, coordinator: LaunchCoordinator) -> None:
        """Cancel without token still calls cleanup."""
        coordinator.cancellation_token = None
        with patch.object(coordinator, "_cleanup_task") as mock_cleanup:
            coordinator.cancel()
            mock_cleanup.assert_called_once()

    def test_cancel_clears_launch_params(self, coordinator: LaunchCoordinator) -> None:
        """Cancel drops prepared params so a stale connect cannot launch."""
        coordinator.launch_params = {"mod_info": {"total_mods": 1}}
        coordinator.cancel()
        assert coordinator.launch_params is None

    def test_disconnect_internal_signals_blocks_late_emissions(
        self, coordinator: LaunchCoordinator, mock_progress_view: MagicMock
    ) -> None:
        """Replaced coordinators must not reach the shared progress view."""
        coordinator.disconnect_internal_signals()
        coordinator.disconnect_internal_signals()  # idempotent
        coordinator.signals.launch_failed.emit("Launch stopped by user.")
        coordinator.signals.status_updated.emit("stale")
        mock_progress_view.show_error.assert_not_called()
        mock_progress_view.update_status.assert_not_called()


class TestLaunchPreparationWorker:
    """Tests for _launch_preparation_worker."""

    @pytest.mark.asyncio
    async def test_cancelled_token_returns_early(
        self, coordinator: LaunchCoordinator, mock_progress_view: MagicMock
    ) -> None:
        """Cancelled token aborts with the terminal stopped signal."""
        token = MagicMock(spec=CancellationToken)
        token.is_cancelled = True
        await coordinator._launch_preparation_worker({}, False, token)
        mock_progress_view.show_error.assert_called_once_with("Launch stopped by user.")

    @pytest.mark.asyncio
    async def test_force_validation_emits_status(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """Force validation updates progress view status."""
        mock_result = MagicMock()
        mock_result.success = True
        mock_result.launch_params = {}
        coordinator.launcher_controller.prepare_launch = AsyncMock(return_value=mock_result)  # type: ignore[method-assign]

        token = CancellationToken()
        await coordinator._launch_preparation_worker({}, True, token)
        mock_progress_view.update_status.assert_called()

    @pytest.mark.asyncio
    async def test_launch_success_updates_progress_view(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """Successful launch shows launch summary and marks ready."""
        mock_result = MagicMock()
        mock_result.success = True
        mock_result.launch_params = {"mod_info": {"total_mods": 5}}

        coordinator.launcher_controller.prepare_launch = AsyncMock(return_value=mock_result)  # type: ignore[method-assign]

        token = CancellationToken()
        await coordinator._launch_preparation_worker({}, False, token)

        mock_progress_view.show_launch_summary.assert_called_once()
        mock_progress_view.mark_ready.assert_called_once()

    @pytest.mark.asyncio
    async def test_launch_failure_shows_error(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """Failed launch shows error via progress view."""
        mock_result = MagicMock()
        mock_result.success = False
        mock_result.message = "Validation failed"

        coordinator.launcher_controller.prepare_launch = AsyncMock(return_value=mock_result)  # type: ignore[method-assign]

        token = CancellationToken()
        await coordinator._launch_preparation_worker({}, False, token)
        mock_progress_view.show_error.assert_called_once_with("Validation failed")

    @pytest.mark.asyncio
    async def test_launch_failure_no_message_uses_default(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """Failed launch with no message uses default message."""
        mock_result = MagicMock()
        mock_result.success = False
        mock_result.message = None

        coordinator.launcher_controller.prepare_launch = AsyncMock(return_value=mock_result)  # type: ignore[method-assign]

        token = CancellationToken()
        await coordinator._launch_preparation_worker({}, False, token)
        mock_progress_view.show_error.assert_called_once_with(
            "Launch preparation failed"
        )

    @pytest.mark.asyncio
    async def test_subprocess_error_shows_error(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """SubprocessError during preparation shows error."""
        coordinator.launcher_controller.prepare_launch = AsyncMock(  # type: ignore[method-assign]
            side_effect=subprocess.SubprocessError("subprocess failed")
        )

        token = CancellationToken()
        await coordinator._launch_preparation_worker({}, False, token)
        mock_progress_view.show_error.assert_called_once()

    @pytest.mark.asyncio
    async def test_os_error_shows_error(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """OSError during preparation shows error."""
        coordinator.launcher_controller.prepare_launch = AsyncMock(  # type: ignore[method-assign]
            side_effect=OSError("os error")
        )

        token = CancellationToken()
        await coordinator._launch_preparation_worker({}, False, token)
        mock_progress_view.show_error.assert_called_once()

    @pytest.mark.asyncio
    async def test_runtime_error_shows_error(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """RuntimeError during preparation shows error."""
        coordinator.launcher_controller.prepare_launch = AsyncMock(  # type: ignore[method-assign]
            side_effect=RuntimeError("runtime error")
        )

        token = CancellationToken()
        await coordinator._launch_preparation_worker({}, False, token)
        mock_progress_view.show_error.assert_called_once()

    @pytest.mark.asyncio
    async def test_second_cancellation_check_returns_early(
        self, coordinator: LaunchCoordinator, mock_progress_view: MagicMock
    ) -> None:
        """Second cancellation check (before prepare_launch) returns early."""
        mock_result = MagicMock()
        mock_result.success = True
        mock_result.launch_params = {}

        coordinator.launcher_controller.prepare_launch = AsyncMock(return_value=mock_result)  # type: ignore[method-assign]

        # First is_cancelled check returns False, second returns True
        class ToggleToken:
            _checks = 0

            @property
            def is_cancelled(self) -> bool:
                ToggleToken._checks += 1
                return ToggleToken._checks >= 2

        token = cast(CancellationToken, ToggleToken())
        await coordinator._launch_preparation_worker({}, False, token)
        mock_progress_view.show_launch_summary.assert_not_called()
        mock_progress_view.show_error.assert_called_once_with("Launch stopped by user.")

    @pytest.mark.asyncio
    async def test_callbacks_are_invoked_during_prepare_launch(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """Callback closures are invoked when prepare_launch calls them."""
        received_callbacks: dict[str, Any] = {}

        async def fake_prepare_launch(**kwargs: Any) -> Any:
            received_callbacks.update(kwargs)
            mock_result = MagicMock()
            mock_result.success = True
            mock_result.launch_params = {"mod_info": {"total_mods": 0}}
            return mock_result

        coordinator.launcher_controller.prepare_launch = fake_prepare_launch  # type: ignore[method-assign,assignment]

        token = CancellationToken()
        await coordinator._launch_preparation_worker({}, False, token)

        # Verify callbacks were captured and are callable
        assert "progress_callback" in received_callbacks
        assert "status_callback" in received_callbacks
        assert "mod_progress_callback" in received_callbacks

        # Call the callbacks to verify they emit signals
        received_callbacks["progress_callback"]("loading", 50)
        received_callbacks["status_callback"]("status update")
        received_callbacks["mod_progress_callback"](
            ModProgress("123", ModDownloadPhase.COMPLETED, 100, 100, 200)
        )

        # progress_view should have received updates
        mock_progress_view.update_status.assert_any_call("loading", 50)
        mock_progress_view.update_status.assert_any_call("status update")

    @pytest.mark.asyncio
    async def test_outer_exception_shows_error(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """Exception in outer try (before inner try) is caught by outer except."""
        coordinator.current_mod_statuses = MagicMock()
        coordinator.current_mod_statuses.clear.side_effect = RuntimeError("outer error")

        token = CancellationToken()
        await coordinator._launch_preparation_worker({}, False, token)
        mock_progress_view.show_error.assert_called_once()

    @pytest.mark.asyncio
    async def test_outer_exception_emits_stopped_when_cancelled(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """Outer exception with a cancelled token emits the stopped signal."""
        coordinator.current_mod_statuses = MagicMock()
        coordinator.current_mod_statuses.clear.side_effect = RuntimeError("outer error")

        class LateCancelToken:
            _checks = 0

            @property
            def is_cancelled(self) -> bool:
                LateCancelToken._checks += 1
                return LateCancelToken._checks >= 2

        token = cast(CancellationToken, LateCancelToken())
        await coordinator._launch_preparation_worker({}, False, token)
        mock_progress_view.show_error.assert_called_once_with("Launch stopped by user.")

    @pytest.mark.asyncio
    async def test_task_cancellation_emits_stopped(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """Task cancellation emits the stopped signal, then propagates."""

        async def _hang(**_kwargs: Any) -> Any:
            await asyncio.sleep(60)

        coordinator.launcher_controller.prepare_launch = _hang  # type: ignore[method-assign, assignment]

        token = CancellationToken()
        task = asyncio.create_task(
            coordinator._launch_preparation_worker({}, False, token)
        )
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        mock_progress_view.show_error.assert_called_once_with("Launch stopped by user.")


class TestCreateTask:
    """Tests for _create_task."""

    @pytest.mark.asyncio
    async def test_create_task_returns_task(
        self, coordinator: LaunchCoordinator
    ) -> None:
        """_create_task returns a tracked asyncio task."""

        async def dummy_coro() -> str:
            return "done"

        task = coordinator._create_task(dummy_coro())
        assert task is not None
        assert task in coordinator._active_tasks
        await task

    @pytest.mark.asyncio
    async def test_create_task_with_running_loop(
        self, coordinator: LaunchCoordinator
    ) -> None:
        """_create_task works within a running event loop."""

        async def dummy_coro() -> str:
            return "done"

        async def run_test() -> None:
            task = coordinator._create_task(dummy_coro())
            assert task is not None
            await task

        await run_test()

    def test_create_task_none_raises(self, coordinator: LaunchCoordinator) -> None:
        """_create_task raises RuntimeError when safe_create_task returns None."""
        with (
            patch(
                "core.utils.async_helpers.safe_create_task",
                return_value=None,
            ),
            pytest.raises(RuntimeError, match="no task"),
        ):
            coordinator._create_task(None)


class TestExecuteFinalLaunch:
    """Tests for execute_final_launch and _execute_final_launch."""

    def test_no_launch_params_shows_error(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """Missing launch params shows an error."""
        coordinator.execute_final_launch()
        mock_progress_view.show_error.assert_called_once_with(
            "Launch parameters not available."
        )

    def test_with_launch_params_calls_execute(
        self, coordinator: LaunchCoordinator
    ) -> None:
        """Launch params triggers _execute_final_launch."""
        coordinator.launch_params = {"mod_info": {}}
        with patch.object(coordinator, "_execute_final_launch") as mock_exec:
            coordinator.execute_final_launch()
            mock_exec.assert_called_once_with({"mod_info": {}}, None)

    def test_fresh_server_data_forwarded_to_execute(
        self, coordinator: LaunchCoordinator
    ) -> None:
        """The freshest selection is forwarded for the match check."""
        coordinator.launch_params = {"mod_info": {}}
        fresh = {"id": "1", "details": {"modIds": ["12345678"]}}
        with patch.object(coordinator, "_execute_final_launch") as mock_exec:
            coordinator.execute_final_launch(fresh)
            mock_exec.assert_called_once_with({"mod_info": {}}, fresh)

    def test_no_running_loop_uses_async_runtime(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """Without a running loop, falls back to async_runtime."""
        coordinator.launch_params = {"mod_info": {}}
        mock_runtime = MagicMock()

        with (
            patch(
                "gui.common.launch_coordinator.asyncio.get_running_loop",
                side_effect=RuntimeError(),
            ),
            patch(
                "gui.common.launch_coordinator.AsyncRuntime",
                return_value=mock_runtime,
            ),
        ):
            coordinator._execute_final_launch({"mod_info": {}})
            mock_runtime.submit_coroutine.assert_called_once()

    def test_with_running_loop_uses_safe_create_task(
        self, coordinator: LaunchCoordinator
    ) -> None:
        """With a running loop, uses safe_create_task."""
        mock_task = MagicMock()

        with (
            patch(
                "gui.common.launch_coordinator.asyncio.get_running_loop",
            ),
            patch(
                "core.utils.async_helpers.safe_create_task",
                return_value=mock_task,
            ) as mock_create,
        ):
            coordinator._execute_final_launch({"mod_info": {}})
            mock_create.assert_called_once()

    @pytest.mark.asyncio
    async def test_execute_final_launch_success_emits_game_launched(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """Successful final launch emits game_launched signal."""
        coordinator.launch_params = {"mod_info": {}}

        mock_result = MagicMock()
        mock_result.success = True
        coordinator.launcher_controller.launch_game = AsyncMock(return_value=mock_result)  # type: ignore[method-assign]

        def mock_safe_create_task(coro: Any) -> Any:
            return asyncio.ensure_future(coro)

        with (
            patch(
                "gui.common.launch_coordinator.asyncio.get_running_loop",
            ),
            patch(
                "core.utils.async_helpers.safe_create_task",
                side_effect=mock_safe_create_task,
            ),
        ):
            coordinator._execute_final_launch({"mod_info": {}})
            await asyncio.sleep(0.01)

        mock_progress_view.mark_game_launched.assert_called_once()

    @pytest.mark.asyncio
    async def test_execute_final_launch_success_calls_launch_game(
        self, coordinator: LaunchCoordinator
    ) -> None:
        """_execute_final_launch calls game_launcher.launch_game."""
        coordinator.launch_params = {"mod_info": {}}

        mock_result = MagicMock()
        mock_result.success = True
        coordinator.launcher_controller.launch_game = AsyncMock(return_value=mock_result)  # type: ignore[method-assign]

        def mock_safe_create_task(coro: Any) -> Any:
            return asyncio.ensure_future(coro)

        with (
            patch(
                "gui.common.launch_coordinator.asyncio.get_running_loop",
            ),
            patch(
                "core.utils.async_helpers.safe_create_task",
                side_effect=mock_safe_create_task,
            ),
        ):
            coordinator._execute_final_launch({"mod_info": {}})
            await asyncio.sleep(0.01)

        coordinator.launcher_controller.launch_game.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_execute_final_launch_prefers_fresh_server_data(
        self, coordinator: LaunchCoordinator
    ) -> None:
        """Fresh selection data wins over the prepare-time copy."""
        coordinator.launch_params = {"mod_info": {}}
        coordinator._server_data = {"id": "1", "details": {"modIds": ["11111111"]}}
        fresh = {"id": "1", "details": {"modIds": ["22222222"]}}

        received: dict[str, Any] = {}

        async def fake_launch_game(**kwargs: Any) -> Any:
            received.update(kwargs)
            mock_result = MagicMock()
            mock_result.success = True
            return mock_result

        coordinator.launcher_controller.launch_game = fake_launch_game  # type: ignore[method-assign,assignment]

        def mock_safe_create_task(coro: Any) -> Any:
            return asyncio.ensure_future(coro)

        with (
            patch(
                "gui.common.launch_coordinator.asyncio.get_running_loop",
            ),
            patch(
                "core.utils.async_helpers.safe_create_task",
                side_effect=mock_safe_create_task,
            ),
        ):
            coordinator._execute_final_launch({"mod_info": {}}, fresh)
            await asyncio.sleep(0.01)

        assert received["server_data"] is fresh

    @pytest.mark.asyncio
    async def test_execute_final_launch_callbacks_invoke_progress_view(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """Do_launch callbacks are invoked, updating progress view."""
        coordinator.launch_params = {"mod_info": {}}

        received: dict[str, Any] = {}

        async def fake_launch_game(**kwargs: Any) -> Any:
            received.update(kwargs)
            mock_result = MagicMock()
            mock_result.success = True
            return mock_result

        coordinator.launcher_controller.launch_game = fake_launch_game  # type: ignore[method-assign,assignment]

        def mock_safe_create_task(coro: Any) -> Any:
            return asyncio.ensure_future(coro)

        with (
            patch(
                "gui.common.launch_coordinator.asyncio.get_running_loop",
            ),
            patch(
                "core.utils.async_helpers.safe_create_task",
                side_effect=mock_safe_create_task,
            ),
        ):
            coordinator._execute_final_launch({"mod_info": {}})
            await asyncio.sleep(0.01)

        # Verify callbacks were captured
        assert "progress_callback" in received
        assert "status_callback" in received
        assert "mod_progress_callback" in received

        # Invoke callbacks to cover their bodies
        received["progress_callback"]("loading", 50)
        received["status_callback"]("status update")
        received["mod_progress_callback"](
            ModProgress("123", ModDownloadPhase.COMPLETED, 100, 100, 200)
        )

        mock_progress_view.update_status.assert_any_call("loading", 50)
        mock_progress_view.update_status.assert_any_call("status update")

    @pytest.mark.asyncio
    async def test_execute_final_launch_os_error_emits_launch_failed(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """OSError during launch emits launch_failed."""
        coordinator.launch_params = {"mod_info": {}}

        coordinator.launcher_controller.launch_game = AsyncMock(  # type: ignore[method-assign]
            side_effect=OSError("launch failed")
        )

        def mock_safe_create_task(coro: Any) -> Any:
            return asyncio.ensure_future(coro)

        with (
            patch(
                "gui.common.launch_coordinator.asyncio.get_running_loop",
            ),
            patch(
                "core.utils.async_helpers.safe_create_task",
                side_effect=mock_safe_create_task,
            ),
        ):
            coordinator._execute_final_launch({"mod_info": {}})
            await asyncio.sleep(0.01)

        mock_progress_view.show_error.assert_called_once()

    @pytest.mark.asyncio
    async def test_execute_final_launch_failed_result_emits_launch_failed(
        self,
        coordinator: LaunchCoordinator,
        mock_progress_view: MagicMock,
    ) -> None:
        """Failed launch_game result (success=False) emits launch_failed."""
        coordinator.launch_params = {"mod_info": {}}

        mock_result = MagicMock()
        mock_result.success = False
        mock_result.message = "Game crashed"
        coordinator.launcher_controller.launch_game = AsyncMock(return_value=mock_result)  # type: ignore[method-assign]

        def mock_safe_create_task(coro: Any) -> Any:
            return asyncio.ensure_future(coro)

        with (
            patch(
                "gui.common.launch_coordinator.asyncio.get_running_loop",
            ),
            patch(
                "core.utils.async_helpers.safe_create_task",
                side_effect=mock_safe_create_task,
            ),
        ):
            coordinator._execute_final_launch({"mod_info": {}})
            await asyncio.sleep(0.01)

        mock_progress_view.show_error.assert_called_once_with("Game crashed")

    @pytest.mark.asyncio
    async def test_execute_final_launch_ignores_duplicate_while_active(
        self,
        coordinator: LaunchCoordinator,
    ) -> None:
        """A second connect request while a launch runs is ignored."""
        coordinator.launch_params = {"mod_info": {}}
        launch_started = asyncio.Event()
        calls: list[dict[str, Any]] = []

        async def fake_launch_game(**kwargs: Any) -> Any:
            calls.append(kwargs)
            launch_started.set()
            await asyncio.sleep(0.05)
            mock_result = MagicMock()
            mock_result.success = True
            return mock_result

        coordinator.launcher_controller.launch_game = fake_launch_game  # type: ignore[method-assign,assignment]

        coordinator.execute_final_launch()
        await asyncio.wait_for(launch_started.wait(), timeout=1)
        # Duplicate request while launch_game is still in flight.
        coordinator.execute_final_launch()
        await asyncio.sleep(0.1)

        assert len(calls) == 1
        # After completion a new launch is allowed again (launch_params
        # is consumed by a successful launch, so re-arm it).
        coordinator.launch_params = {"mod_info": {}}
        coordinator.execute_final_launch()
        await asyncio.sleep(0.1)
        assert len(calls) == 2
