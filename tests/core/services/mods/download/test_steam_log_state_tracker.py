"""Tests for the Steam log state tracker."""

import time
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from core.services.mods.download.mod_cycle_evaluator import (
    ModCycleOutcome,
    ModMonitorState,
)
from core.services.mods.download.steam_log_state_tracker import (
    SteamLogStateTracker,
    SteamLogThresholds,
)
from core.services.mods.download.steam_logs import SteamLogSnapshot
from core.types.mod_progress import ModDownloadPhase, ModProgress

MOD_ID = "12345"
APP_ID = 221100


def _tracker(
    thresholds: SteamLogThresholds | None = None,
) -> SteamLogStateTracker:
    return SteamLogStateTracker(
        steam_integration=None,
        get_app_id=lambda: APP_ID,
        thresholds=lambda: thresholds or SteamLogThresholds(),
    )


def _event(
    phase: ModDownloadPhase = ModDownloadPhase.DOWNLOADING,
    percent: int = 0,
) -> ModProgress:
    return ModProgress(mod_id=MOD_ID, phase=phase, percent=percent, total=1000)


def _outcome(event: ModProgress | None = None) -> ModCycleOutcome:
    return ModCycleOutcome(event=event if event is not None else _event())


class TestFailureReason:
    """Failure reason extraction from a snapshot."""

    def test_no_snapshot_has_no_reason(self) -> None:
        assert SteamLogStateTracker.failure_reason(None, MOD_ID) is None

    def test_per_mod_failure_wins_over_job_failure(self) -> None:
        snapshot = SteamLogSnapshot(
            failed_mods={MOD_ID: "Failure"},
            job_failure="More error",
        )
        assert SteamLogStateTracker.failure_reason(snapshot, MOD_ID) == "Failure"

    def test_job_failure_applies_to_any_mod(self) -> None:
        snapshot = SteamLogSnapshot(job_failure="No Connection")
        assert SteamLogStateTracker.failure_reason(snapshot, MOD_ID) == "No Connection"

    def test_snapshot_without_failure_has_no_reason(self) -> None:
        assert SteamLogStateTracker.failure_reason(SteamLogSnapshot(), MOD_ID) is None


class TestApplyLogStateFailures:
    """Steam-reported failures fail the mod early."""

    def test_per_mod_failure_fails_the_mod(self) -> None:
        tracker = _tracker()
        state = ModMonitorState()
        event = _event()
        snapshot = SteamLogSnapshot(failed_mods={MOD_ID: "Failure"})

        outcome, applied = tracker.apply_log_state(
            _outcome(event), event, MOD_ID, 1000, state, snapshot, time.time(), None
        )

        assert outcome.failed is True
        assert applied.phase == ModDownloadPhase.FAILED
        assert applied.percent == -1
        assert "Failure" in (applied.message or "")
        assert state.steam_failure_logged is True

    def test_job_failure_fails_a_mod_it_did_not_name(self) -> None:
        tracker = _tracker()
        state = ModMonitorState()
        event = _event()
        snapshot = SteamLogSnapshot(job_failure="No Connection")

        outcome, applied = tracker.apply_log_state(
            _outcome(event), event, MOD_ID, 1000, state, snapshot, time.time(), None
        )

        assert outcome.failed is True
        assert "No Connection" in (applied.message or "")

    def test_no_failure_leaves_the_outcome_untouched(self) -> None:
        tracker = _tracker()
        state = ModMonitorState()
        event = _event()
        outcome = _outcome(event)

        applied_outcome, applied = tracker.apply_log_state(
            outcome,
            event,
            MOD_ID,
            1000,
            state,
            SteamLogSnapshot(job_started=True),
            time.time(),
            None,
        )

        assert applied_outcome is outcome
        assert applied == event


class TestApplyLogStateVerifying:
    """VALIDATING relabelling while the client verifies installed files."""

    def test_pre_download_phase_is_relabelled(self) -> None:
        tracker = _tracker()
        state = ModMonitorState()
        event = _event(ModDownloadPhase.WAITING_FOR_STEAM, percent=0)

        outcome, applied = tracker.apply_log_state(
            _outcome(event),
            event,
            MOD_ID,
            1000,
            state,
            SteamLogSnapshot(verifying=True, job_started=True),
            time.time(),
            None,
        )

        assert outcome.failed is False
        assert applied.phase == ModDownloadPhase.VALIDATING
        assert state.verifying_logged is True

    def test_transfer_in_progress_is_not_relabelled(self) -> None:
        tracker = _tracker()
        state = ModMonitorState()
        event = _event(ModDownloadPhase.DOWNLOADING, percent=42)

        _outcome_value, applied = tracker.apply_log_state(
            _outcome(event),
            event,
            MOD_ID,
            1000,
            state,
            SteamLogSnapshot(verifying=True, job_started=True),
            time.time(),
            None,
        )

        assert applied.phase == ModDownloadPhase.DOWNLOADING

    def test_late_phase_is_not_relabelled(self) -> None:
        tracker = _tracker()
        state = ModMonitorState()
        event = _event(ModDownloadPhase.INSTALLING, percent=0)

        _outcome_value, applied = tracker.apply_log_state(
            _outcome(event),
            event,
            MOD_ID,
            1000,
            state,
            SteamLogSnapshot(verifying=True, job_started=True),
            time.time(),
            None,
        )

        assert applied.phase == ModDownloadPhase.INSTALLING
        assert state.verifying_logged is False


class TestApplyLogStateAckWarning:
    """Acknowledgement warning after the grace period."""

    def test_warning_is_emitted_once_after_grace(self) -> None:
        tracker = _tracker(SteamLogThresholds(ack_grace=10.0))
        state = ModMonitorState()
        event = _event()
        statuses: list[str] = []
        snapshot = SteamLogSnapshot()
        start = time.time() - 60.0

        for _ in range(2):
            tracker.apply_log_state(
                _outcome(event),
                event,
                MOD_ID,
                1000,
                state,
                snapshot,
                start,
                statuses.append,
            )

        assert len(statuses) == 1
        assert "acknowledged" in statuses[0]
        assert state.ack_warned is True

    def test_no_warning_before_grace(self) -> None:
        tracker = _tracker(SteamLogThresholds(ack_grace=90.0))
        state = ModMonitorState()
        event = _event()
        statuses: list[str] = []

        tracker.apply_log_state(
            _outcome(event),
            event,
            MOD_ID,
            1000,
            state,
            SteamLogSnapshot(),
            time.time(),
            statuses.append,
        )

        assert statuses == []
        assert state.ack_warned is False

    def test_acknowledged_mod_is_not_warned(self) -> None:
        tracker = _tracker(SteamLogThresholds(ack_grace=0.0))
        state = ModMonitorState()
        event = _event()
        statuses: list[str] = []

        tracker.apply_log_state(
            _outcome(event),
            event,
            MOD_ID,
            1000,
            state,
            SteamLogSnapshot(acked_mods=frozenset({MOD_ID})),
            time.time(),
            statuses.append,
        )

        assert statuses == []


class TestApplyLogStateDelayed:
    """Delayed-update status callback."""

    def test_delayed_status_is_reported_once_per_session(self) -> None:
        tracker = _tracker()
        state = ModMonitorState()
        event = _event()
        statuses: list[str] = []
        snapshot = SteamLogSnapshot(delayed=True)

        for _ in range(2):
            tracker.apply_log_state(
                _outcome(event),
                event,
                MOD_ID,
                1000,
                state,
                snapshot,
                time.time(),
                statuses.append,
            )

        assert len(statuses) == 1
        assert tracker.delay_notified is True

    def test_reset_session_rearms_the_delayed_status(self) -> None:
        tracker = _tracker()
        state = ModMonitorState()
        event = _event()
        statuses: list[str] = []
        snapshot = SteamLogSnapshot(delayed=True)

        tracker.apply_log_state(
            _outcome(event),
            event,
            MOD_ID,
            1000,
            state,
            snapshot,
            time.time(),
            statuses.append,
        )
        tracker.reset_session(time.time())
        tracker.apply_log_state(
            _outcome(event),
            event,
            MOD_ID,
            1000,
            state,
            snapshot,
            time.time(),
            statuses.append,
        )

        assert len(statuses) == 2


class TestTrackSteamBusy:
    """Steam-busy heuristics for a mod without activity."""

    def test_busy_status_is_reported_once(self) -> None:
        tracker = _tracker(SteamLogThresholds(never_started=600.0, unresponsive=900.0))
        state = ModMonitorState(steam_busy_since=time.time() - 60.0)
        events: list[ModProgress] = []
        timed_out: set[str] = set()

        for _ in range(2):
            tracker.track_steam_busy(
                MOD_ID, state, False, 1000, None, None, events.append, timed_out
            )

        assert len(events) == 1
        assert events[0].phase == ModDownloadPhase.WAITING_FOR_STEAM
        assert state.steam_busy_logged is True
        assert timed_out == set()

    def test_never_started_mod_is_dropped(self) -> None:
        tracker = _tracker(SteamLogThresholds(never_started=5.0, unresponsive=900.0))
        state = ModMonitorState(steam_busy_since=time.time() - 30.0)
        statuses: list[str] = []
        timed_out: set[str] = set()

        tracker.track_steam_busy(
            MOD_ID, state, False, 1000, None, statuses.append, None, timed_out
        )

        assert MOD_ID in timed_out
        assert any("re-issuing" in status for status in statuses)

    def test_acked_mod_is_not_dropped_before_unresponsive_timeout(self) -> None:
        tracker = _tracker(SteamLogThresholds(never_started=5.0, unresponsive=900.0))
        state = ModMonitorState(steam_busy_since=time.time() - 30.0)
        statuses: list[str] = []
        timed_out: set[str] = set()
        snapshot = SteamLogSnapshot(acked_mods=frozenset({MOD_ID}))

        tracker.track_steam_busy(
            MOD_ID, state, False, 1000, snapshot, statuses.append, None, timed_out
        )

        assert timed_out == set()
        assert not any("re-issuing" in status for status in statuses)

    def test_unresponsive_steam_aborts_the_mod(self) -> None:
        tracker = _tracker(SteamLogThresholds(never_started=900.0, unresponsive=5.0))
        state = ModMonitorState(
            ever_had_activity=True, steam_busy_since=time.time() - 30
        )
        statuses: list[str] = []
        events: list[ModProgress] = []
        timed_out: set[str] = set()

        tracker.track_steam_busy(
            MOD_ID,
            state,
            False,
            1000,
            None,
            statuses.append,
            events.append,
            timed_out,
        )

        assert MOD_ID in timed_out
        assert any(event.phase == ModDownloadPhase.FAILED for event in events)
        assert any("did not respond" in status for status in statuses)

    def test_activity_resets_the_busy_state(self) -> None:
        tracker = _tracker()
        state = ModMonitorState(
            steam_busy_since=time.time() - 60.0, steam_busy_logged=True
        )
        timed_out: set[str] = set()

        tracker.track_steam_busy(MOD_ID, state, True, 1000, None, None, None, timed_out)

        assert state.steam_busy_since is None
        assert state.steam_busy_logged is False
        assert timed_out == set()


class TestSessionProbing:
    """Log resolution and snapshot probing."""

    @pytest.mark.asyncio
    async def test_snapshot_without_monitor_is_none(self) -> None:
        tracker = _tracker()
        tracker.reset_session(time.time())

        assert await tracker.snapshot() is None

    @pytest.mark.asyncio
    async def test_snapshot_without_session_start_is_none(self, tmp_path: Path) -> None:
        tracker = _tracker()
        steam_integration = Mock()
        steam_integration.find_steam_path = AsyncMock(return_value=tmp_path)
        tracker.steam_integration = steam_integration
        await tracker.setup_monitor([tmp_path / "lib"])

        assert await tracker.snapshot() is None

    @pytest.mark.asyncio
    async def test_snapshot_reports_the_workshop_log_failure(
        self, tmp_path: Path
    ) -> None:
        steam_root = tmp_path / "steam"
        workshop_log = steam_root / "logs" / "workshop_log.txt"
        workshop_log.parent.mkdir(parents=True)
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        workshop_log.write_text(
            f"[{stamp}] [AppID {APP_ID}] Download item {MOD_ID} result : Failure\n",
            encoding="utf-8",
        )
        steam_integration = Mock()
        steam_integration.find_steam_path = AsyncMock(return_value=steam_root)
        tracker = SteamLogStateTracker(
            steam_integration=steam_integration,
            get_app_id=lambda: APP_ID,
        )
        tracker.reset_session(time.time())
        await tracker.setup_monitor([tmp_path / "lib"])

        snapshot = await tracker.snapshot()

        assert snapshot is not None
        assert snapshot.failed_mods.get(MOD_ID) == "Failure"

    @pytest.mark.asyncio
    async def test_snapshot_probe_failure_returns_none(self) -> None:
        tracker = _tracker()
        tracker.reset_session(time.time())
        monitor = Mock()
        monitor.probe.side_effect = OSError("log unreadable")
        tracker._steam_log_monitor = monitor

        assert await tracker.snapshot() is None

    @pytest.mark.asyncio
    async def test_setup_failure_leaves_the_feature_disabled(self) -> None:
        steam_integration = Mock()
        steam_integration.find_steam_path = AsyncMock(
            side_effect=RuntimeError("no steam")
        )
        tracker = SteamLogStateTracker(
            steam_integration=steam_integration,
            get_app_id=lambda: APP_ID,
        )
        tracker.reset_session(time.time())

        await tracker.setup_monitor([Path("/nonexistent")])

        assert await tracker.snapshot() is None
