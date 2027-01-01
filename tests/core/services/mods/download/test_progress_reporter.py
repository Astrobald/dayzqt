"""Tests for the progress reporter."""

import types
from pathlib import Path

import pytest

from core.services.mods.download.mod_cycle_evaluator import ModMonitorState
from core.services.mods.download.progress_reporter import (
    ProgressReporter,
    ProgressThresholds,
)
from core.types.mod_progress import ModDownloadPhase

MOD_ID = "12345"
LIBRARY = [Path("/steam")]


class _FakeClock:
    """Controllable clock for the reporter."""

    def __init__(self, now: float = 0.0) -> None:
        self.now = now

    def time(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _FakeValidator:
    """Validator fake returning a fixed temp-folder probe result."""

    def __init__(
        self, progress: tuple[int, int, int] | None = None, app_id: int = 221100
    ) -> None:
        self.app_id = app_id
        self.progress = progress
        self.calls: list[tuple[str, list[Path], int, int]] = []

    def get_download_progress_from_temp_folders(
        self,
        mod_id: str,
        library_paths: list[Path],
        expected_size: int,
        app_id: int,
    ) -> tuple[int, int, int] | None:
        self.calls.append((mod_id, library_paths, expected_size, app_id))
        return self.progress


def _reporter(
    validator: _FakeValidator,
    monkeypatch: pytest.MonkeyPatch,
    clock: _FakeClock,
    *,
    temp_probe_interval: float = 1.0,
    install_stable: float = 5.0,
    finalizing_percent: int = 99,
    remaining_status_throttle: float = 5.0,
) -> ProgressReporter:
    monkeypatch.setattr(
        "core.services.mods.download.progress_reporter.time",
        types.SimpleNamespace(time=clock.time),
    )
    config = ProgressThresholds(
        temp_probe_interval=temp_probe_interval,
        install_stable=install_stable,
        finalizing_percent=finalizing_percent,
        remaining_status_throttle=remaining_status_throttle,
    )
    return ProgressReporter(validator=validator, thresholds=lambda: config)


class TestProbeTempProgress:
    """Temp-folder probe throttling and state updates."""

    @pytest.mark.asyncio
    async def test_probe_is_throttled_and_reuses_last_result(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        clock = _FakeClock(100.0)
        validator = _FakeValidator((100, 1000, 10))
        reporter = _reporter(validator, monkeypatch, clock, temp_probe_interval=5.0)
        state = ModMonitorState()

        first = await reporter._probe_temp_progress(MOD_ID, LIBRARY, 1000, state)
        assert first == (100, 1000, 10)
        assert validator.calls == [(MOD_ID, LIBRARY, 1000, 221100)]
        assert state.last_temp_probe_time == 100.0

        clock.advance(2.0)
        validator.progress = (200, 1000, 20)
        second = await reporter._probe_temp_progress(MOD_ID, LIBRARY, 1000, state)
        assert second == (100, 1000, 10)
        assert len(validator.calls) == 1

        clock.advance(3.0)
        third = await reporter._probe_temp_progress(MOD_ID, LIBRARY, 1000, state)
        assert third == (200, 1000, 20)
        assert len(validator.calls) == 2
        assert state.last_temp_progress == (200, 1000, 20)

    @pytest.mark.asyncio
    async def test_full_temp_size_plateau_starts_on_second_full_probe(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        clock = _FakeClock(100.0)
        validator = _FakeValidator((1000, 1000, 100))
        reporter = _reporter(validator, monkeypatch, clock, temp_probe_interval=1.0)
        state = ModMonitorState()

        await reporter._probe_temp_progress(MOD_ID, LIBRARY, 1000, state)
        assert state.temp_plateau_since is None

        clock.advance(1.0)
        await reporter._probe_temp_progress(MOD_ID, LIBRARY, 1000, state)
        assert state.temp_plateau_since == 101.0

        clock.advance(1.0)
        await reporter._probe_temp_progress(MOD_ID, LIBRARY, 1000, state)
        assert state.temp_plateau_since == 101.0


class TestUpdateInstallPlateau:
    """Install plateau detection and reset rules."""

    def test_no_progress_resets_the_plateau(self) -> None:
        state = ModMonitorState(temp_plateau_since=50.0)
        assert (
            ProgressReporter._update_install_plateau(
                state, None, (1000, 1000, 100), 1000, 60.0
            )
            is None
        )

    def test_zero_expected_size_resets_the_plateau(self) -> None:
        state = ModMonitorState(temp_plateau_since=50.0)
        assert (
            ProgressReporter._update_install_plateau(
                state, (1000, 1000, 100), (1000, 1000, 100), 0, 60.0
            )
            is None
        )

    def test_growing_size_resets_the_plateau(self) -> None:
        state = ModMonitorState(temp_plateau_since=50.0)
        assert (
            ProgressReporter._update_install_plateau(
                state, (1000, 1000, 100), (900, 1000, 90), 1000, 60.0
            )
            is None
        )

    def test_below_expected_size_resets_the_plateau(self) -> None:
        state = ModMonitorState(temp_plateau_since=50.0)
        assert (
            ProgressReporter._update_install_plateau(
                state, (500, 1000, 50), (500, 1000, 50), 1000, 60.0
            )
            is None
        )

    def test_no_previous_probe_does_not_start_a_plateau(self) -> None:
        state = ModMonitorState()
        assert (
            ProgressReporter._update_install_plateau(
                state, (1000, 1000, 100), None, 1000, 60.0
            )
            is None
        )

    def test_stable_full_size_starts_the_plateau(self) -> None:
        state = ModMonitorState()
        assert (
            ProgressReporter._update_install_plateau(
                state, (1000, 1000, 100), (1000, 1000, 100), 1000, 60.0
            )
            == 60.0
        )

    def test_running_plateau_start_is_kept(self) -> None:
        state = ModMonitorState(temp_plateau_since=50.0)
        assert (
            ProgressReporter._update_install_plateau(
                state, (1000, 1000, 100), (1000, 1000, 100), 1000, 60.0
            )
            == 50.0
        )


class TestIsInstalling:
    """Installation detection from the plateau age."""

    def test_no_plateau_is_not_installing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        clock = _FakeClock(200.0)
        reporter = _reporter(_FakeValidator(), monkeypatch, clock, install_stable=5.0)
        assert reporter._is_installing(ModMonitorState()) is False

    def test_installing_once_the_stable_delay_elapsed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        clock = _FakeClock(200.0)
        reporter = _reporter(_FakeValidator(), monkeypatch, clock, install_stable=5.0)
        state = ModMonitorState(temp_plateau_since=195.0)

        assert reporter._is_installing(state) is True

    def test_not_installing_before_the_stable_delay(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        clock = _FakeClock(200.0)
        reporter = _reporter(_FakeValidator(), monkeypatch, clock, install_stable=5.0)
        state = ModMonitorState(temp_plateau_since=196.0)

        assert reporter._is_installing(state) is False


class TestProgressPhase:
    """Progress phase priority and thresholds."""

    def test_installing_wins_over_finalizing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        clock = _FakeClock(200.0)
        reporter = _reporter(
            _FakeValidator(),
            monkeypatch,
            clock,
            install_stable=5.0,
            finalizing_percent=99,
        )
        state = ModMonitorState(temp_plateau_since=100.0)

        assert reporter._progress_phase(state, 50) == ModDownloadPhase.INSTALLING

    def test_finalizing_from_finalizing_percent(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        clock = _FakeClock(200.0)
        reporter = _reporter(
            _FakeValidator(),
            monkeypatch,
            clock,
            install_stable=5.0,
            finalizing_percent=99,
        )
        state = ModMonitorState()

        assert reporter._progress_phase(state, 99) == ModDownloadPhase.FINALIZING
        assert reporter._progress_phase(state, 100) == ModDownloadPhase.FINALIZING

    def test_downloading_below_finalizing_percent(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        clock = _FakeClock(200.0)
        reporter = _reporter(
            _FakeValidator(),
            monkeypatch,
            clock,
            install_stable=5.0,
            finalizing_percent=99,
        )
        state = ModMonitorState(temp_plateau_since=199.0)

        assert reporter._progress_phase(state, 98) == ModDownloadPhase.DOWNLOADING


class TestLogProgressChange:
    """Progress-change deduplication."""

    def test_identical_progress_is_deduplicated(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        reporter = _reporter(_FakeValidator(), monkeypatch, _FakeClock())
        state = ModMonitorState()

        assert reporter._log_progress_change(state, 40) is True
        assert reporter._log_progress_change(state, 40) is False
        assert reporter._log_progress_change(state, 41) is True
        assert state.last_reported_progress == 41


class TestEmitRemainingTime:
    """Remaining-time status formatting and throttling."""

    def test_message_is_formatted_in_minutes_and_seconds(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        clock = _FakeClock(100.0)
        reporter = _reporter(
            _FakeValidator(), monkeypatch, clock, remaining_status_throttle=5.0
        )
        state = ModMonitorState()
        messages: list[str] = []

        reporter._emit_remaining_time(MOD_ID, 125.0, state, messages.append)

        assert messages == ["Mod 12345: ~2m 5s remaining"]
        assert state.last_remaining_status_time == 100.0

    def test_repeated_emission_is_throttled(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        clock = _FakeClock(100.0)
        reporter = _reporter(
            _FakeValidator(), monkeypatch, clock, remaining_status_throttle=5.0
        )
        state = ModMonitorState()
        messages: list[str] = []

        reporter._emit_remaining_time(MOD_ID, 125.0, state, messages.append)
        clock.advance(4.0)
        reporter._emit_remaining_time(MOD_ID, 121.0, state, messages.append)

        assert len(messages) == 1

        clock.advance(1.0)
        reporter._emit_remaining_time(MOD_ID, 120.0, state, messages.append)

        assert messages == [
            "Mod 12345: ~2m 5s remaining",
            "Mod 12345: ~2m 0s remaining",
        ]
        assert state.last_remaining_status_time == 105.0
