"""Branch tests for LaunchExecutor callbacks, timeouts and cleanup."""

from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from core.services.infra.launch.launch_executor import LaunchExecutor
from core.utils.dayz_log_analyzer import (
    DayzLogAnalysisResult,
    DayzLogSignature,
)


def _executor() -> LaunchExecutor:
    """Executor instance without heavy service wiring."""
    executor = LaunchExecutor.__new__(LaunchExecutor)
    executor._launch_cancelled = threading.Event()
    executor._crash_diagnostic = None
    executor._crash_diagnostic_lock = threading.Lock()
    return executor


class TestStatusProgressCallbacks:
    """_status/_progress invoke stored callbacks."""

    def test_status_callback_invoked(self) -> None:
        ex = _executor()
        ex._set_callbacks(None, None)
        seen: list[str] = []
        ex._status_callback = seen.append
        ex._status("hello")
        assert seen == ["hello"]

    def test_progress_callback_invoked(self) -> None:
        ex = _executor()
        seen: list[tuple[str, int]] = []
        ex._progress_callback = lambda m, p: seen.append((m, p))
        ex._progress("working", 42)
        assert seen == [("working", 42)]


class TestDayzProcessRunningOSError:
    """_dayz_process_running tolerates a missing pgrep binary."""

    def test_missing_pgrep_returns_false(self) -> None:
        with patch("subprocess.run", side_effect=FileNotFoundError("pgrep")):
            assert LaunchExecutor._dayz_process_running() is False


class TestLaunchDayzTimeout:
    """_launch_dayz/_execute_dayz_launch timeout paths."""

    def test_launch_dayz_timeout_returns_false(self) -> None:
        ex = _executor()
        ex._execute_dayz_launch = MagicMock(  # type: ignore[method-assign]
            side_effect=TimeoutError("too slow")
        )
        assert ex._launch_dayz({"ip": "1.2.3.4", "port": 2302}) is False

    def test_execute_dayz_launch_result_timeout(self) -> None:
        """Future.result(timeout=...) raising TimeoutError -> False."""
        ex = _executor()
        dayzqt = MagicMock()
        dayzqt.launch_dayz.return_value = MagicMock()  # coroutine stand-in
        ex.dayzqt = dayzqt

        future = MagicMock()
        future.result.side_effect = TimeoutError("dialog timeout")
        with patch(
            "core.services.infra.launch.launch_executor.async_runtime"
        ) as runtime:
            runtime.submit_coroutine.return_value = future
            result = ex._execute_dayz_launch(
                {
                    "ip": "1.2.3.4",
                    "port": 2302,
                    "mod_string": "",
                    "player_name": "p",
                }
            )
        assert result is False

    def test_execute_dayz_launch_timeout_cancels_coroutine(self) -> None:
        """Inner wait_for expiry cancels launch_dayz instead of orphaning it."""
        import asyncio
        import concurrent.futures
        import time

        ex = _executor()
        ex.DAYZ_LAUNCH_TIMEOUT = 0.05  # pyright: ignore[reportAttributeAccessIssue]
        cancelled = threading.Event()

        async def _hang(**_kwargs: Any) -> None:
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                cancelled.set()
                raise

        dayzqt = MagicMock()
        dayzqt.launch_dayz.side_effect = _hang
        ex.dayzqt = dayzqt

        class _FakeRuntime:
            def submit_coroutine(self, factory: Any) -> Any:
                future: concurrent.futures.Future[Any] = concurrent.futures.Future()

                async def _run() -> None:
                    try:
                        future.set_result(await factory())
                    except BaseException as exc:  # test double
                        future.set_exception(exc)

                asyncio.run(_run())
                return future

        with patch(
            "core.services.infra.launch.launch_executor.async_runtime",
            _FakeRuntime(),
        ):
            start = time.monotonic()
            result = ex._execute_dayz_launch(
                {
                    "ip": "1.2.3.4",
                    "port": 2302,
                    "mod_string": "",
                    "player_name": "p",
                }
            )
        assert result is False
        assert cancelled.is_set()
        assert time.monotonic() - start < 5


class TestPipewireRestoreException:
    """restore_when_game_exits outer except branch."""

    def test_restore_setting_exception_swallowed(self, mocker: Any) -> None:
        ex = _executor()
        ex.GAME_MONITOR_INTERVAL = 0  # pyright: ignore[reportAttributeAccessIssue]
        ex.GAME_APPEARANCE_POLL_INTERVAL = (
            0  # pyright: ignore[reportAttributeAccessIssue]
        )
        ex.GAME_APPEARANCE_TIMEOUT = 0  # pyright: ignore[reportAttributeAccessIssue]

        def fake_run(cmd: list[str], *args: Any, **kwargs: Any) -> Any:
            result = mocker.MagicMock()
            result.stdout = ""  # game never appears -> immediate restore
            return result

        mocker.patch("subprocess.run", side_effect=fake_run)
        mocker.patch.object(
            LaunchExecutor,
            "_restore_setting",
            side_effect=RuntimeError("pw-metadata exploded"),
        )

        before = set(threading.enumerate())
        ex._schedule_pipewire_restoration({"clock.force-rate": "0"})
        for thread in set(threading.enumerate()) - before:
            thread.join(timeout=5)
        # No exception propagated out of the daemon thread.


class TestPipewireAtexitRestore:
    """_register_pipewire_atexit_restore registers and restores."""

    def test_registered_restore_runs(self) -> None:
        LaunchExecutor._pipewire_atexit_registered = False
        captured: list[Any] = []
        with patch("atexit.register", side_effect=captured.append):
            LaunchExecutor._register_pipewire_atexit_restore(
                {"clock.force-rate": "48000"}
            )
        assert len(captured) == 1
        restore_fn = captured[0]

        with patch.object(LaunchExecutor, "_restore_setting") as restore_mock:
            restore_fn()
        calls = restore_mock.call_args_list
        assert calls[0].args[0] == "clock.force-rate"
        assert calls[0].args[2] == "0"
        assert calls[1].args[0] == "clock.force-quantum"

    def test_second_registration_reuses_handler_with_latest_snapshot(self) -> None:
        """Repeated launches must not stack handlers; latest snapshot wins."""
        LaunchExecutor._pipewire_atexit_registered = False
        captured: list[Any] = []
        with patch("atexit.register", side_effect=captured.append):
            LaunchExecutor._register_pipewire_atexit_restore(
                {"clock.force-rate": "1", "clock.force-quantum": "2"}
            )
            LaunchExecutor._register_pipewire_atexit_restore(
                {"clock.force-rate": "44100", "clock.force-quantum": "256"}
            )
        assert len(captured) == 1

        with patch.object(LaunchExecutor, "_restore_setting") as restore_mock:
            captured[0]()
        snapshots = [call.args[1] for call in restore_mock.call_args_list]
        assert snapshots == [
            {"clock.force-rate": "44100", "clock.force-quantum": "256"},
            {"clock.force-rate": "44100", "clock.force-quantum": "256"},
        ]


class TestApplyLowLatencyPipewire:
    """_apply_low_latency_pipewire parses the real pw-metadata dump format."""

    @pytest.mark.asyncio
    async def test_parses_update_style_output(self, mocker: Any) -> None:
        ex = _executor()
        ex._set_callbacks(None, None)
        dump = (
            'Found "settings" metadata 31\n'
            "update: id:0 key:'clock.force-rate' value:'48000' type:''\n"
            "update: id:0 key:'clock.force-quantum' value:'512' type:''\n"
        )

        def fake_run(cmd: list[str], *args: Any, **kwargs: Any) -> Any:
            result = mocker.MagicMock()
            result.stdout = dump if len(cmd) == 3 else ""
            return result

        mocker.patch("subprocess.run", side_effect=fake_run)
        applied, original = await ex._apply_low_latency_pipewire(256)

        assert applied is True
        assert original == {
            "clock.force-rate": "48000",
            "clock.force-quantum": "512",
        }


class TestCleanupModsFile:
    """LaunchExecutor._cleanup_mods_file branches."""

    def test_none_path_noop(self) -> None:
        LaunchExecutor._cleanup_mods_file(None)

    def test_empty_path_noop(self) -> None:
        LaunchExecutor._cleanup_mods_file("")

    def test_removes_existing_file(self, tmp_path: Path) -> None:
        f = tmp_path / "mods.txt"
        f.write_text("mod")
        LaunchExecutor._cleanup_mods_file(str(f))
        assert not f.exists()

    def test_missing_file_noop(self, tmp_path: Path) -> None:
        LaunchExecutor._cleanup_mods_file(str(tmp_path / "nope.txt"))

    def test_oserror_logged(self, tmp_path: Path, mocker: Any) -> None:
        f = tmp_path / "mods.txt"
        f.write_text("mod")
        mocker.patch("os.remove", side_effect=OSError("denied"))
        # Should not raise.
        LaunchExecutor._cleanup_mods_file(str(f))


class TestCrashMonitoring:
    """_monitor_dayz_exit stores a diagnostic on premature exit."""

    def test_quick_exit_stores_crash_diagnostic(
        self, tmp_path: Path, mocker: Any
    ) -> None:
        ex = _executor()
        ex.GAME_MONITOR_INTERVAL = 0  # pyright: ignore[reportAttributeAccessIssue]
        ex.GAME_APPEARANCE_POLL_INTERVAL = (
            0  # pyright: ignore[reportAttributeAccessIssue]
        )
        ex.CRASH_DETECTION_THRESHOLD = (
            0.1  # pyright: ignore[reportAttributeAccessIssue]
        )

        running = [True]

        def fake_running() -> bool:
            return running[0]

        mocker.patch.object(
            LaunchExecutor, "_dayz_process_running", staticmethod(fake_running)
        )

        fake_result = DayzLogAnalysisResult(
            signatures=(
                DayzLogSignature(
                    name="access_violation",
                    pattern=re.compile(r"access violation"),
                    explanation="access violation",
                    fix_suggestion="verify files",
                    severity="high",
                ),
            ),
            files_inspected=1,
            files_considered=1,
            latest_log_path=None,
            latest_log_mtime=None,
        )
        mocker.patch(
            "core.services.infra.launch.launch_executor.analyze_dayz_logs",
            return_value=fake_result,
        )

        thread = threading.Thread(
            target=ex._monitor_dayz_exit, args=([tmp_path], "221100"), daemon=True
        )
        thread.start()
        running[0] = False
        thread.join(timeout=5)

        assert ex.last_crash_diagnostic is fake_result

    def test_log_analysis_failure_leaves_no_diagnostic(
        self, tmp_path: Path, mocker: Any
    ) -> None:
        ex = _executor()
        ex.GAME_MONITOR_INTERVAL = 0  # pyright: ignore[reportAttributeAccessIssue]
        ex.GAME_APPEARANCE_POLL_INTERVAL = (
            0  # pyright: ignore[reportAttributeAccessIssue]
        )
        ex.CRASH_DETECTION_THRESHOLD = 60  # pyright: ignore[reportAttributeAccessIssue]

        states = iter([True, False])
        mocker.patch.object(
            LaunchExecutor,
            "_dayz_process_running",
            staticmethod(lambda: next(states)),
        )
        mocker.patch(
            "core.services.infra.launch.launch_executor.analyze_dayz_logs",
            side_effect=OSError("logs unreadable"),
        )

        ex._monitor_dayz_exit([tmp_path], "221100")

        assert ex.last_crash_diagnostic is None

    def test_quick_exit_without_signatures_is_not_a_crash(
        self, tmp_path: Path, mocker: Any
    ) -> None:
        """A fast clean quit must not be reported as a crash."""
        ex = _executor()
        ex.GAME_MONITOR_INTERVAL = 0  # pyright: ignore[reportAttributeAccessIssue]
        ex.GAME_APPEARANCE_POLL_INTERVAL = (
            0  # pyright: ignore[reportAttributeAccessIssue]
        )
        ex.CRASH_DETECTION_THRESHOLD = (
            0.1  # pyright: ignore[reportAttributeAccessIssue]
        )

        running = [True]
        mocker.patch.object(
            LaunchExecutor, "_dayz_process_running", staticmethod(lambda: running[0])
        )
        mocker.patch(
            "core.services.infra.launch.launch_executor.analyze_dayz_logs",
            return_value=DayzLogAnalysisResult(
                signatures=(),
                files_inspected=1,
                files_considered=1,
                latest_log_path=None,
                latest_log_mtime=None,
            ),
        )

        thread = threading.Thread(
            target=ex._monitor_dayz_exit, args=([tmp_path], "221100"), daemon=True
        )
        thread.start()
        running[0] = False
        thread.join(timeout=5)

        assert ex.last_crash_diagnostic is None

    def test_user_stop_is_not_reported_as_crash(
        self, tmp_path: Path, mocker: Any
    ) -> None:
        """Stop DayZ sets the cancel flag; the exit must not be diagnosed."""
        ex = _executor()
        ex.GAME_MONITOR_INTERVAL = 0  # pyright: ignore[reportAttributeAccessIssue]
        ex.GAME_APPEARANCE_POLL_INTERVAL = (
            0  # pyright: ignore[reportAttributeAccessIssue]
        )
        ex.CRASH_DETECTION_THRESHOLD = (
            0.1  # pyright: ignore[reportAttributeAccessIssue]
        )

        running = [True]
        mocker.patch.object(
            LaunchExecutor, "_dayz_process_running", staticmethod(lambda: running[0])
        )
        analyze = mocker.patch(
            "core.services.infra.launch.launch_executor.analyze_dayz_logs"
        )

        thread = threading.Thread(
            target=ex._monitor_dayz_exit, args=([tmp_path], "221100"), daemon=True
        )
        thread.start()
        # Simulate "Stop DayZ": the cancel flag is set, then the process
        # exits — whichever monitor guard fires first, no diagnostic.
        ex._launch_cancelled.set()
        running[0] = False
        thread.join(timeout=5)

        assert ex.last_crash_diagnostic is None
        analyze.assert_not_called()

    def test_process_never_appears_leaves_none(self, mocker: Any) -> None:
        ex = _executor()
        ex.GAME_MONITOR_INTERVAL = 0  # pyright: ignore[reportAttributeAccessIssue]
        ex.GAME_APPEARANCE_POLL_INTERVAL = (
            0  # pyright: ignore[reportAttributeAccessIssue]
        )
        ex.GAME_APPEARANCE_TIMEOUT = 0  # pyright: ignore[reportAttributeAccessIssue]

        mocker.patch.object(
            LaunchExecutor,
            "_dayz_process_running",
            staticmethod(lambda: False),
        )
        mocker.patch(
            "core.services.infra.launch.launch_executor.analyze_dayz_logs",
        )

        ex._monitor_dayz_exit([Path("/does/not/exist")], "221100")
        assert ex.last_crash_diagnostic is None
