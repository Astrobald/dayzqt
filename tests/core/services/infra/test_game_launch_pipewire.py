"""Regression tests for PipeWire settings restoration monitoring.

These cover the two-phase monitor introduced to avoid restoring the
ultra-low-latency PipeWire settings prematurely: the game process must
first *appear* (Steam/Proton can be slow to spawn it) before the monitor
starts waiting for it to *disappear*.
"""

import threading
from typing import Any

from core.services.infra.launch.launch_executor import LaunchExecutor


def _drain_monitor_threads(before: set[threading.Thread]) -> None:
    """Join every thread spawned since ``before`` was captured."""
    for thread in set(threading.enumerate()) - before:
        thread.join(timeout=5)


def test_pipewire_restoration_waits_for_game_to_appear(mocker: Any) -> None:
    """Restoration only fires after the game appears *and* then exits.

    Regression: previously a single empty ``pgrep`` a few seconds after
    launch was interpreted as "game ended" and restored immediately.
    """
    executor = LaunchExecutor.__new__(LaunchExecutor)
    executor.GAME_MONITOR_INTERVAL = 0  # pyright: ignore[reportAttributeAccessIssue]
    executor.GAME_APPEARANCE_POLL_INTERVAL = (
        0  # pyright: ignore[reportAttributeAccessIssue]
    )
    executor.GAME_APPEARANCE_TIMEOUT = 30  # pyright: ignore[reportAttributeAccessIssue]

    # not appeared, appeared, still running, exited
    pgrep_stdout = iter(["", "1234", "1234", ""])

    def fake_run(cmd: list[str], *args: Any, **kwargs: Any) -> Any:
        result = mocker.MagicMock()
        result.stdout = next(pgrep_stdout) if cmd[0] == "pgrep" else ""
        return result

    run_mock = mocker.patch("subprocess.run", side_effect=fake_run)

    before = set(threading.enumerate())
    executor._schedule_pipewire_restoration(
        {"clock.force-rate": "0", "clock.force-quantum": "0"}
    )
    _drain_monitor_threads(before)

    pw_calls = [c for c in run_mock.call_args_list if c.args[0][0] == "pw-metadata"]
    assert len(pw_calls) == 2  # force-rate + force-quantum restored


def test_pipewire_restoration_restores_after_appearance_timeout(mocker: Any) -> None:
    """If the game never appears, settings are restored as a safety net."""
    executor = LaunchExecutor.__new__(LaunchExecutor)
    executor.GAME_MONITOR_INTERVAL = 0  # pyright: ignore[reportAttributeAccessIssue]
    executor.GAME_APPEARANCE_POLL_INTERVAL = (
        0  # pyright: ignore[reportAttributeAccessIssue]
    )
    executor.GAME_APPEARANCE_TIMEOUT = (  # pyright: ignore[reportAttributeAccessIssue]
        0  # deadline already passed
    )

    def fake_run(cmd: list[str], *args: Any, **kwargs: Any) -> Any:
        result = mocker.MagicMock()
        result.stdout = ""
        return result

    run_mock = mocker.patch("subprocess.run", side_effect=fake_run)

    before = set(threading.enumerate())
    executor._schedule_pipewire_restoration({"clock.force-rate": "0"})
    _drain_monitor_threads(before)

    pw_calls = [c for c in run_mock.call_args_list if c.args[0][0] == "pw-metadata"]
    assert len(pw_calls) == 2  # both force-rate and force-quantum reset to "0"
