"""Tests for DownloadProgressModel."""

from __future__ import annotations

from gui.server_browser.server_mods_list_widget.progress_model import (
    DownloadProgressModel,
)


class TestRecord:
    def test_record_stores_state(self) -> None:
        model = DownloadProgressModel()
        entry = model.record("m1", 40, "Downloading", 400, 1000)
        assert entry is not None
        assert entry.reported
        assert entry.percentage == 40
        assert entry.current_size == 400
        assert entry.last_emitted_percentage == 40
        assert entry.last_emitted_size == 400

    def test_negative_percentage_marks_error(self) -> None:
        model = DownloadProgressModel()
        entry = model.record("m1", -1, "Error", 0, 0)
        assert entry is not None and entry.is_error

    def test_non_negative_clears_error(self) -> None:
        model = DownloadProgressModel()
        model.record("m1", -1, "Error", 0, 0)
        model.record("m1", 10, "", 0, 0)
        entry = model.get("m1")
        assert entry is not None and not entry.is_error


class TestThrottle:
    def test_sub_threshold_update_returns_none(self) -> None:
        model = DownloadProgressModel()
        model.record("m1", 50, "", 0, 1000)
        assert model.record("m1", 50, "", 512 * 1024, 1000) is None

    def test_size_delta_over_1mib_passes(self) -> None:
        model = DownloadProgressModel()
        model.record("m1", 50, "", 0, 1000)
        assert model.record("m1", 50, "", 2 * 1024 * 1024, 1000) is not None

    def test_percent_delta_over_1_passes(self) -> None:
        model = DownloadProgressModel()
        model.record("m1", 50, "", 0, 1000)
        assert model.record("m1", 51, "", 0, 1000) is not None

    def test_completion_always_passes(self) -> None:
        model = DownloadProgressModel()
        model.record("m1", 50, "", 0, 1000)
        assert model.record("m1", 100, "Completed", 1000, 1000) is not None

    def test_repeated_identical_100_percent_is_throttled(self) -> None:
        """The temp probe holds 100% for the whole INSTALLING phase."""
        model = DownloadProgressModel()
        assert model.record("m1", 100, "Installing...", 1000, 1000) is not None
        assert model.record("m1", 100, "Installing...", 1000, 1000) is None
        # A phase/message change still passes at 100%.
        assert model.record("m1", 100, "Completed", 1000, 1000) is not None

    def test_unchanged_zero_emitted_once(self) -> None:
        model = DownloadProgressModel()
        assert model.record("m1", 0, "Pending", 0, 1000) is not None
        assert model.record("m1", 0, "Pending", 0, 1000) is None

    def test_throttled_update_is_dropped_entirely(self) -> None:
        model = DownloadProgressModel()
        model.record("m1", 50, "", 100, 1000)
        model.record("m1", 50, "", 200, 1000)
        entry = model.get("m1")
        assert entry is not None
        assert entry.message == ""
        assert entry.current_size == 100

    def test_message_change_bypasses_throttle(self) -> None:
        model = DownloadProgressModel()
        model.record("m1", 50, "", 100, 1000)
        assert model.record("m1", 50, "Installing...", 100, 1000) is not None
        assert model.record("m1", 50, "Installing...", 100, 1000) is None

    def test_finalizing_threshold_lowers_to_256kib_near_completion(self) -> None:
        """At >=95% a 256 KiB..1 MiB delta is no longer throttled."""
        model = DownloadProgressModel()
        model.record("m1", 95, "", 0, 1000)
        # 300 KiB > 256 KiB threshold: passes even though < 1 MiB.
        assert model.record("m1", 95, "", 300 * 1024, 1000) is not None

    def test_sub_finalizing_threshold_throttled_near_completion(self) -> None:
        """Below 256 KiB at >=95% the update is still throttled."""
        model = DownloadProgressModel()
        model.record("m1", 95, "", 0, 1000)
        assert model.record("m1", 95, "", 200 * 1024, 1000) is None

    def test_size_change_time_refreshed_even_when_throttled(self) -> None:
        """The stall clock advances on every byte change, throttled or not."""
        model = DownloadProgressModel()
        model.record("m1", 50, "", 0, 1000)
        entry = model.get("m1")
        assert entry is not None
        first_change = entry.last_size_change_time
        # A sub-threshold change is throttled but must still refresh the clock.
        assert model.record("m1", 50, "", 100, 1000) is None
        assert entry.last_size_change_time >= first_change
        assert entry.last_seen_size == 100


class TestGlobalAverage:
    def test_nothing_to_count_returns_none(self) -> None:
        model = DownloadProgressModel()
        assert model.global_average(set()) is None

    def test_active_mod_without_entry_counts_zero(self) -> None:
        model = DownloadProgressModel()
        assert model.global_average({"m1"}) == 0

    def test_mean_over_active_entries(self) -> None:
        model = DownloadProgressModel()
        model.record("a", 50, "", 0, 0)
        model.record("b", 100, "", 0, 0)
        assert model.global_average({"a", "b"}) == 75

    def test_completed_mod_counts_100_without_widget(self) -> None:
        model = DownloadProgressModel()
        model.record("a", 50, "", 0, 0)
        model.mark_completed("done")
        assert model.global_average({"a"}) == 75

    def test_error_mods_excluded(self) -> None:
        model = DownloadProgressModel()
        model.record("ok", 80, "", 0, 0)
        model.record("bad", -1, "Error", 0, 0)
        assert model.global_average({"ok", "bad"}) == 80

    def test_percentage_clamped(self) -> None:
        model = DownloadProgressModel()
        model.record("a", 150, "", 0, 0)
        model.record("b", -5, "", 0, 0)  # negative => error, excluded
        assert model.global_average({"a", "b"}) == 100

    def test_all_errors_returns_none(self) -> None:
        model = DownloadProgressModel()
        model.record("bad", -1, "Error", 0, 0)
        assert model.global_average({"bad"}) is None


class TestGlobalProgress:
    def test_weighted_by_downloaded_bytes(self) -> None:
        """A large mod dominates the global progress over small ones."""
        model = DownloadProgressModel()
        model.record("small", 100, "", 100, 100)
        model.record("big", 50, "", 450, 900)
        # Bytes: (100 + 450) / (100 + 900) = 55 %, not the 75 % mean.
        assert model.global_progress({"small", "big"}) == 55
        assert model.global_average({"small", "big"}) == 75

    def test_completed_mod_counts_full_size(self) -> None:
        model = DownloadProgressModel()
        model.record("done", 100, "", 900, 900)
        model.mark_completed("done")
        model.record("active", 50, "", 50, 100)
        # (900 + 50) / (900 + 100) = 95 %.
        assert model.global_progress({"active"}) == 95

    def test_falls_back_to_mean_when_size_unknown(self) -> None:
        model = DownloadProgressModel()
        model.record("sized", 50, "", 500, 1000)
        model.record("unsized", 100, "", 0, 0)
        # "unsized" has no total: the byte weighting cannot apply.
        assert model.global_progress({"sized", "unsized"}) == 75

    def test_active_mod_without_entry_falls_back(self) -> None:
        model = DownloadProgressModel()
        model.record("a", 50, "", 500, 1000)
        assert model.global_progress({"a", "pending"}) == 25

    def test_nothing_to_count_returns_none(self) -> None:
        model = DownloadProgressModel()
        assert model.global_progress(set()) is None


class TestLifecycle:
    def test_clear_error(self) -> None:
        model = DownloadProgressModel()
        model.record("m1", -1, "Error", 0, 0)
        model.clear_error("m1")
        entry = model.get("m1")
        assert entry is not None and not entry.is_error

    def test_clear_drops_everything(self) -> None:
        model = DownloadProgressModel()
        model.record("m1", 50, "", 0, 0)
        model.mark_completed("done")
        model.clear()
        assert model.get("m1") is None
        assert model.get("done") is None
