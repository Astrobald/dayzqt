"""Tests for the Steam client log probes."""

from datetime import datetime, timedelta
from pathlib import Path

from core.services.mods.download.steam_logs import SteamLogMonitor

APP_ID = 221100


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def _write_log(path: Path, entries: list[tuple[datetime, str]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for moment, text in entries:
            f.write(f"[{_stamp(moment)}] {text}\n")
    return path


def _write_workshop_log(path: Path, entries: list[tuple[datetime, str]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for moment, text in entries:
            f.write(f"[{_stamp(moment)}] [AppID {APP_ID}] {text}\n")
    return path


def _monitor(workshop_log: Path | None, content_log: Path | None) -> SteamLogMonitor:
    return SteamLogMonitor(
        content_log_paths=[content_log] if content_log else [],
        workshop_log_paths=[workshop_log] if workshop_log else [],
    )


class TestSteamLogMonitorContentLog:
    """content_log.txt verification state machine."""

    def test_missing_log_reports_empty_snapshot(self, tmp_path: Path) -> None:
        monitor = _monitor(None, tmp_path / "content_log.txt")
        snapshot = monitor.probe(APP_ID, datetime.now().timestamp() - 60)
        assert snapshot.verifying is False
        assert snapshot.job_started is False

    def test_detects_verifying_installed(self, tmp_path: Path) -> None:
        now = datetime.now()
        log = _write_log(
            tmp_path / "logs" / "content_log.txt",
            [
                (now - timedelta(seconds=30), "Client version: 123"),
                (
                    now - timedelta(seconds=20),
                    f"AppID {APP_ID} Workshop update changed : "
                    "Running Update,Verifying Installed",
                ),
            ],
        )
        monitor = _monitor(None, log)
        assert monitor.probe(APP_ID, now.timestamp() - 60).verifying is True

    def test_validation_scan_lines_count_as_verifying(self, tmp_path: Path) -> None:
        now = datetime.now()
        log = _write_log(
            tmp_path / "logs" / "content_log.txt",
            [(now - timedelta(seconds=10), 'Validation: missing file "x.pbo"')],
        )
        monitor = _monitor(None, log)
        assert monitor.probe(APP_ID, now.timestamp() - 60).verifying is True

    def test_download_start_clears_verification(self, tmp_path: Path) -> None:
        now = datetime.now()
        log = _write_log(
            tmp_path / "logs" / "content_log.txt",
            [
                (
                    now - timedelta(seconds=30),
                    f"AppID {APP_ID} Workshop update changed : "
                    "Running Update,Verifying Installed",
                ),
                (now - timedelta(seconds=10), f"AppID {APP_ID} update started : dl"),
                (
                    now - timedelta(seconds=5),
                    f"AppID {APP_ID} Workshop update changed : "
                    "Running Update,Downloading,Staging",
                ),
            ],
        )
        monitor = _monitor(None, log)
        assert monitor.probe(APP_ID, now.timestamp() - 60).verifying is False

    def test_update_finished_clears_verification(self, tmp_path: Path) -> None:
        now = datetime.now()
        log = _write_log(
            tmp_path / "logs" / "content_log.txt",
            [
                (now - timedelta(seconds=30), 'Validation: missing file "x.pbo"'),
                (
                    now - timedelta(seconds=10),
                    f"AppID {APP_ID} Workshop update changed : None",
                ),
            ],
        )
        monitor = _monitor(None, log)
        assert monitor.probe(APP_ID, now.timestamp() - 60).verifying is False

    def test_events_before_session_are_ignored(self, tmp_path: Path) -> None:
        old = datetime.now() - timedelta(hours=2)
        log = _write_log(
            tmp_path / "logs" / "content_log.txt",
            [
                (
                    old,
                    f"AppID {APP_ID} Workshop update changed : "
                    "Running Update,Verifying Installed",
                ),
            ],
        )
        monitor = _monitor(None, log)
        assert monitor.probe(APP_ID, datetime.now().timestamp() - 60).verifying is False

    def test_other_app_ids_do_not_trigger(self, tmp_path: Path) -> None:
        now = datetime.now()
        log = _write_log(
            tmp_path / "logs" / "content_log.txt",
            [
                (
                    now - timedelta(seconds=10),
                    "AppID 999999 Workshop update changed : "
                    "Running Update,Verifying Installed",
                ),
            ],
        )
        monitor = _monitor(None, log)
        assert monitor.probe(APP_ID, now.timestamp() - 60).verifying is False


class TestSteamLogMonitorWorkshopLog:
    """workshop_log.txt job, ack and failure events."""

    def test_full_validation_marks_verifying(self, tmp_path: Path) -> None:
        now = datetime.now()
        log = _write_workshop_log(
            tmp_path / "logs" / "workshop_log.txt",
            [(now - timedelta(seconds=10), "Running full workshop file validation")],
        )
        monitor = _monitor(log, None)
        snapshot = monitor.probe(APP_ID, now.timestamp() - 60)
        assert snapshot.verifying is True

    def test_verifying_job_descriptor(self, tmp_path: Path) -> None:
        now = datetime.now()
        log = _write_workshop_log(
            tmp_path / "logs" / "workshop_log.txt",
            [
                (
                    now - timedelta(seconds=10),
                    "Starting Workshop download job ( updating verifying)",
                )
            ],
        )
        monitor = _monitor(log, None)
        snapshot = monitor.probe(APP_ID, now.timestamp() - 60)
        assert snapshot.verifying is True
        assert snapshot.job_started is True

    def test_downloading_descriptor_clears_verifying(self, tmp_path: Path) -> None:
        now = datetime.now()
        log = _write_workshop_log(
            tmp_path / "logs" / "workshop_log.txt",
            [
                (
                    now - timedelta(seconds=30),
                    "Starting Workshop download job ( updating verifying)",
                ),
                (
                    now - timedelta(seconds=10),
                    "Starting Workshop download job (downloading  )",
                ),
            ],
        )
        monitor = _monitor(log, None)
        snapshot = monitor.probe(APP_ID, now.timestamp() - 60)
        assert snapshot.verifying is False

    def test_finished_job_clears_verifying(self, tmp_path: Path) -> None:
        now = datetime.now()
        log = _write_workshop_log(
            tmp_path / "logs" / "workshop_log.txt",
            [
                (now - timedelta(seconds=30), "Running full workshop file validation"),
                (
                    now - timedelta(seconds=10),
                    "Finished Workshop download job : No Error",
                ),
            ],
        )
        monitor = _monitor(log, None)
        snapshot = monitor.probe(APP_ID, now.timestamp() - 60)
        assert snapshot.verifying is False
        assert snapshot.job_failure is None

    def test_requested_item_is_acked(self, tmp_path: Path) -> None:
        now = datetime.now()
        log = _write_workshop_log(
            tmp_path / "logs" / "workshop_log.txt",
            [
                (now - timedelta(seconds=20), "Download item 12345 requested by app"),
                (
                    now - timedelta(seconds=10),
                    "Starting Workshop download job (requested item 12345 )",
                ),
            ],
        )
        monitor = _monitor(log, None)
        snapshot = monitor.probe(APP_ID, now.timestamp() - 60)
        assert "12345" in snapshot.acked_mods

    def test_failed_item_result(self, tmp_path: Path) -> None:
        now = datetime.now()
        log = _write_workshop_log(
            tmp_path / "logs" / "workshop_log.txt",
            [
                (now - timedelta(seconds=10), "Download item 12345 result : Failure"),
            ],
        )
        monitor = _monitor(log, None)
        snapshot = monitor.probe(APP_ID, now.timestamp() - 60)
        assert snapshot.failed_mods.get("12345") == "Failure"

    def test_failure_before_session_is_not_replayed(self, tmp_path: Path) -> None:
        now = datetime.now()
        log = _write_workshop_log(
            tmp_path / "logs" / "workshop_log.txt",
            [
                (
                    now - timedelta(seconds=100),
                    "Download item 12345 result : No Connection",
                ),
                (
                    now - timedelta(seconds=100),
                    "Finished Workshop download job : No Connection",
                ),
            ],
        )
        monitor = _monitor(log, None)
        snapshot = monitor.probe(APP_ID, now.timestamp() - 60)
        assert snapshot.failed_mods == {}
        assert snapshot.job_failure is None

    def test_ok_item_result_is_not_a_failure(self, tmp_path: Path) -> None:
        now = datetime.now()
        log = _write_workshop_log(
            tmp_path / "logs" / "workshop_log.txt",
            [(now - timedelta(seconds=10), "Download item 12345 result : OK")],
        )
        monitor = _monitor(log, None)
        snapshot = monitor.probe(APP_ID, now.timestamp() - 60)
        assert snapshot.failed_mods == {}

    def test_failed_job_result(self, tmp_path: Path) -> None:
        now = datetime.now()
        log = _write_workshop_log(
            tmp_path / "logs" / "workshop_log.txt",
            [
                (
                    now - timedelta(seconds=10),
                    "Finished Workshop download job : Disk Full",
                ),
            ],
        )
        monitor = _monitor(log, None)
        snapshot = monitor.probe(APP_ID, now.timestamp() - 60)
        assert snapshot.job_failure == "Disk Full"

    def test_update_canceled_reason_is_captured(self, tmp_path: Path) -> None:
        now = datetime.now()
        log = _write_workshop_log(
            tmp_path / "logs" / "workshop_log.txt",
            [
                (
                    now - timedelta(seconds=10),
                    "Update canceled: Failed updating depot 221100 "
                    "(Missing game files)",
                ),
            ],
        )
        monitor = _monitor(log, None)
        snapshot = monitor.probe(APP_ID, now.timestamp() - 60)
        assert snapshot.cancel_reason is not None
        assert "Missing game files" in snapshot.cancel_reason

    def test_delay_notice_is_captured(self, tmp_path: Path) -> None:
        now = datetime.now()
        log = _write_workshop_log(
            tmp_path / "logs" / "workshop_log.txt",
            [
                (
                    now - timedelta(seconds=10),
                    "Delaying next workshop updated 5 minutes "
                    "(last update installed nothing)",
                ),
            ],
        )
        monitor = _monitor(log, None)
        snapshot = monitor.probe(APP_ID, now.timestamp() - 60)
        assert snapshot.delayed is True

    def test_other_app_ids_are_ignored(self, tmp_path: Path) -> None:
        now = datetime.now()
        path = tmp_path / "logs" / "workshop_log.txt"
        path.parent.mkdir(parents=True)
        stamp = _stamp(now - timedelta(seconds=10))
        path.write_text(
            f"[{stamp}] [AppID 999999] Running full workshop file validation\n",
            encoding="utf-8",
        )
        monitor = _monitor(path, None)
        snapshot = monitor.probe(APP_ID, now.timestamp() - 60)
        assert snapshot.verifying is False
        assert snapshot.job_started is False

    def test_delay_notice_without_trailing_d_is_captured(self, tmp_path: Path) -> None:
        """The 'Delaying next workshop update ...' phrasing also matches."""
        now = datetime.now()
        log = _write_workshop_log(
            tmp_path / "logs" / "workshop_log.txt",
            [
                (
                    now - timedelta(seconds=10),
                    "Delaying next workshop update 5 minutes "
                    "(last update installed nothing)",
                ),
            ],
        )
        monitor = _monitor(log, None)
        snapshot = monitor.probe(APP_ID, now.timestamp() - 60)
        assert snapshot.delayed is True

    def test_cache_is_scoped_to_app_and_since(self, tmp_path: Path) -> None:
        """A probe for another AppID within the throttle window rescans.

        The cached snapshot for APP_ID (verifying) must not be served for
        a different AppID whose log lines show no validation.
        """
        now = datetime.now()
        log = _write_workshop_log(
            tmp_path / "logs" / "workshop_log.txt",
            [
                (
                    now - timedelta(seconds=10),
                    "Running full workshop file validation",
                ),
            ],
        )
        monitor = _monitor(log, None)
        since = now.timestamp() - 60
        assert monitor.probe(APP_ID, since).verifying is True
        # Same monitor, different AppID: no validation lines for 730.
        assert monitor.probe(730, since).verifying is False
        # Original pair still served (from its own rescan/cache entry).
        assert monitor.probe(APP_ID, since).verifying is True

    def test_same_pair_probe_returns_cached_snapshot(self, tmp_path: Path) -> None:
        """A repeated probe with the same pair within the throttle window
        returns the cached object even if the log changed meanwhile."""
        now = datetime.now()
        log = _write_workshop_log(
            tmp_path / "logs" / "workshop_log.txt",
            [(now - timedelta(seconds=10), "Running full workshop file validation")],
        )
        monitor = _monitor(log, None)
        since = now.timestamp() - 60
        first = monitor.probe(APP_ID, since)
        _write_workshop_log(
            log,
            [(now - timedelta(seconds=5), "Running full workshop file validation")],
        )
        second = monitor.probe(APP_ID, since)
        assert second is first

    def test_unreadable_workshop_path_yields_empty_snapshot(
        self, tmp_path: Path
    ) -> None:
        """A directory where the log file should be is ignored, not fatal."""
        directory = tmp_path / "workshop_log.txt"
        directory.mkdir(parents=True)
        monitor = _monitor(directory, None)
        snapshot = monitor.probe(APP_ID, datetime.now().timestamp() - 60)
        assert snapshot.verifying is False
        assert snapshot.job_started is False

    def test_truncated_log_drops_partial_first_line(self, tmp_path: Path) -> None:
        """Logs larger than the tail window drop the cut first line only."""
        now = datetime.now()
        log = tmp_path / "logs" / "workshop_log.txt"
        log.parent.mkdir(parents=True)
        stamp = _stamp(now - timedelta(seconds=10))
        padding = "x" * 600_000
        log.write_text(
            f"partial-line-without-newline\n{padding}\n"
            f"[{stamp}] [AppID {APP_ID}] Running full workshop file validation\n",
            encoding="utf-8",
        )
        monitor = _monitor(log, None)
        snapshot = monitor.probe(APP_ID, now.timestamp() - 60)
        assert snapshot.verifying is True

    def test_malformed_timestamp_line_is_skipped(self, tmp_path: Path) -> None:
        """A regex-shaped line with an impossible date is skipped, not fatal."""
        now = datetime.now()
        log = tmp_path / "logs" / "workshop_log.txt"
        log.parent.mkdir(parents=True)
        log.write_text(
            "[2026-13-40 99:99:99] [AppID 221100] Download item 111 requested by app\n"
            f"[{_stamp(now - timedelta(seconds=10))}] [AppID {APP_ID}] "
            "Download item 222 requested by app\n",
            encoding="utf-8",
        )
        monitor = _monitor(log, None)
        snapshot = monitor.probe(APP_ID, now.timestamp() - 60)
        assert "111" not in snapshot.acked_mods
        assert "222" in snapshot.acked_mods

    def test_state_changed_without_update_clears_verifying(
        self, tmp_path: Path
    ) -> None:
        """A non-Update state change ends workshop verification."""
        now = datetime.now()
        log = _write_workshop_log(
            tmp_path / "logs" / "workshop_log.txt",
            [
                (
                    now - timedelta(seconds=30),
                    "Running Update,Verifying Installed",
                ),
                (now - timedelta(seconds=10), "state changed : Fully Installed"),
            ],
        )
        monitor = _monitor(log, None)
        snapshot = monitor.probe(APP_ID, now.timestamp() - 60)
        assert snapshot.verifying is False
