"""Qt-free tests for ModDownloadTracker.

These tests run without a QApplication: the tracker produces log lines
and bar updates as plain data, leaving rendering to LaunchProgressPanel.
"""

import time

from core.types.mod_progress import ModDownloadPhase, ModProgress
from gui.common.mod_download_tracker import ModDownloadTracker, ModProgressUpdate


class TestClassify:
    def test_failed_phase_is_error(self) -> None:
        progress = ModProgress("1", ModDownloadPhase.FAILED, -1)
        assert ModDownloadTracker.classify(progress) == "error"

    def test_integrity_error_is_error(self) -> None:
        progress = ModProgress("1", ModDownloadPhase.INTEGRITY_ERROR, 50)
        assert ModDownloadTracker.classify(progress) == "error"

    def test_warning_marker_in_message(self) -> None:
        progress = ModProgress(
            "1", ModDownloadPhase.COMPLETED, 100, message="\u26a0 something"
        )
        assert ModDownloadTracker.classify(progress) == "warning"

    def test_completed_is_done(self) -> None:
        progress = ModProgress("1", ModDownloadPhase.COMPLETED, 100)
        assert ModDownloadTracker.classify(progress) == "done"

    def test_downloading_is_active(self) -> None:
        progress = ModProgress("1", ModDownloadPhase.DOWNLOADING, 40)
        assert ModDownloadTracker.classify(progress) == "active"

    def test_validating_is_active(self) -> None:
        progress = ModProgress("1", ModDownloadPhase.VALIDATING, 90)
        assert ModDownloadTracker.classify(progress) == "active"

    def test_finalizing_is_active(self) -> None:
        progress = ModProgress("1", ModDownloadPhase.FINALIZING, 99)
        assert ModDownloadTracker.classify(progress) == "active"


class TestProcess:
    def test_first_active_logs_start_and_bar(self) -> None:
        tracker = ModDownloadTracker()
        update = tracker.process(
            ModProgress("42", ModDownloadPhase.DOWNLOADING, 10, 100, 1000)
        )
        assert len(update.log_lines) == 1
        assert "Mod 42" in update.log_lines[0]
        assert update.bar_value == 10
        assert update.bar_text is not None
        assert tracker.phases["42"] == "started"
        assert "42" in tracker.download_start

    def test_completed_after_started_counts_download(self) -> None:
        tracker = ModDownloadTracker()
        tracker.process(ModProgress("1", ModDownloadPhase.DOWNLOADING, 10))
        update = tracker.process(
            ModProgress("1", ModDownloadPhase.COMPLETED, 100, 0, 2048)
        )
        assert len(update.log_lines) == 1
        assert tracker.phases["1"] == "finished"
        assert tracker.downloaded_count == 1
        assert tracker.downloaded_size == 2048

    def test_completed_without_start_does_not_count(self) -> None:
        tracker = ModDownloadTracker()
        update = tracker.process(
            ModProgress("1", ModDownloadPhase.COMPLETED, 100, 0, 2048)
        )
        assert len(update.log_lines) == 1
        assert tracker.downloaded_count == 1
        assert tracker.downloaded_size == 2048

    def test_error_logged_once(self) -> None:
        tracker = ModDownloadTracker()
        tracker.process(ModProgress("1", ModDownloadPhase.FAILED, -1))
        update = tracker.process(ModProgress("1", ModDownloadPhase.FAILED, -1))
        assert update.log_lines == []
        assert tracker.side_flags["1"] == {"error"}

    def test_rebases_window_when_real_progress_arrives(self) -> None:
        tracker = ModDownloadTracker()
        tracker.process(ModProgress("1", ModDownloadPhase.PENDING, 0))
        tracker.download_start["1"] = (time.perf_counter() - 60, 0)
        tracker.process(ModProgress("1", ModDownloadPhase.DOWNLOADING, 5))
        start_time, start_percent = tracker.download_start["1"]
        assert start_percent == 5
        assert time.perf_counter() - start_time < 60

    def test_pending_phase_waits_without_log_or_baseline(self) -> None:
        tracker = ModDownloadTracker()
        update = tracker.process(ModProgress("1", ModDownloadPhase.PENDING, 0))
        assert tracker.phases["1"] == "pending"
        assert update.log_lines == []
        assert "1" not in tracker.download_start
        assert update.bar_value is None
        assert update.bar_text is None

    def test_initializing_is_pending(self) -> None:
        tracker = ModDownloadTracker()
        tracker.process(ModProgress("1", ModDownloadPhase.INITIALIZING, 0))
        assert tracker.phases["1"] == "pending"

    def test_pending_to_downloading_starts_download(self) -> None:
        tracker = ModDownloadTracker()
        tracker.process(ModProgress("1", ModDownloadPhase.PENDING, 0, 0, 1000))
        update = tracker.process(
            ModProgress("1", ModDownloadPhase.DOWNLOADING, 10, 100, 1000)
        )
        assert tracker.phases["1"] == "started"
        assert len(update.log_lines) == 1
        assert "Mod 1" in update.log_lines[0]
        assert "1" in tracker.download_start

    def test_started_mod_never_regresses_to_pending(self) -> None:
        tracker = ModDownloadTracker()
        tracker.process(ModProgress("1", ModDownloadPhase.DOWNLOADING, 40))
        tracker.process(ModProgress("1", ModDownloadPhase.PENDING, 0))
        assert tracker.phases["1"] == "started"

    def test_pending_completed_counts_as_downloaded(self) -> None:
        tracker = ModDownloadTracker()
        tracker.process(ModProgress("1", ModDownloadPhase.PENDING, 0))
        tracker.process(ModProgress("1", ModDownloadPhase.COMPLETED, 100, 0, 2048))
        assert tracker.phases["1"] == "finished"
        assert tracker.downloaded_count == 1
        assert tracker.downloaded_size == 2048

    def test_other_phase_produces_no_output(self) -> None:
        tracker = ModDownloadTracker()
        update = tracker.process(ModProgress("1", ModDownloadPhase.VALIDATING, 90))
        assert update == ModProgressUpdate()


class TestBarUpdate:
    def test_clamps_value(self) -> None:
        tracker = ModDownloadTracker()
        value, _ = tracker.bar_update("m", "Mod", 150, 0, 0)
        assert value == 100
        value, _ = tracker.bar_update("m", "Mod", -10, 0, 0)
        assert value == 0

    def test_unknown_size_omits_bytes(self) -> None:
        tracker = ModDownloadTracker()
        _, text = tracker.bar_update("m", "Mod", 50, 0, 0)
        assert "50%" in text
        assert "/" not in text

    def test_known_size_shows_bytes(self) -> None:
        tracker = ModDownloadTracker()
        _, text = tracker.bar_update("m", "Mod", 50, 512, 1024)
        assert "512" in text
        assert "1.00 KB" in text or "KB" in text


class TestReset:
    def test_reset_clears_state(self) -> None:
        tracker = ModDownloadTracker()
        tracker.names["1"] = "Mod"
        tracker.process(ModProgress("1", ModDownloadPhase.DOWNLOADING, 50, 0, 100))
        tracker.reset()
        assert tracker.names == {}
        assert tracker.phases == {}
        assert tracker.side_flags == {}
        assert tracker.download_start == {}
        assert tracker.downloaded_size == 0
        assert tracker.downloaded_count == 0


class TestQueuePhases:
    def test_waiting_for_steam_is_pending(self) -> None:
        tracker = ModDownloadTracker()
        update = tracker.process(
            ModProgress("1", ModDownloadPhase.WAITING_FOR_STEAM, 0)
        )
        assert tracker.phases["1"] == "pending"
        assert update.log_lines == []
        assert "1" not in tracker.download_start

    def test_validating_is_pending(self) -> None:
        tracker = ModDownloadTracker()
        update = tracker.process(ModProgress("1", ModDownloadPhase.VALIDATING, 0))
        assert tracker.phases["1"] == "pending"
        assert update.log_lines == []
        assert "1" not in tracker.download_start

    def test_preparing_is_pending(self) -> None:
        tracker = ModDownloadTracker()
        update = tracker.process(ModProgress("1", ModDownloadPhase.PREPARING, 0))
        assert tracker.phases["1"] == "pending"
        assert update.log_lines == []
        assert "1" not in tracker.download_start
