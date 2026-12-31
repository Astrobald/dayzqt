"""Tests for CleanupUnusedModsDialog.

Tests cover:
- Result signal emission
- UI initialization and widget creation
- Unused mods display
- Cleanup task assignment / validation
- Button state management during cleanup
- Progress indicator updates
- Error handling scenarios (success / partial / error)
- Lock release callback
- Signal/slot connection cleanup
"""

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QMenu,
)

from gui.main.cleanup_unused_mods_dialog import (
    CleanupResultSignal,
    CleanupUnusedModsDialog,
)


@pytest.mark.qt_test
class TestCleanupResultSignal:
    """Tests for the result signal helper."""

    def test_signal_emit_reaches_receiver(self) -> None:
        signal = CleanupResultSignal()
        receiver = MagicMock()
        signal.result_ready.connect(receiver)

        payload: dict[str, Any] = {"total_cleaned": 7}
        signal.result_ready.emit(payload)

        receiver.assert_called_once_with(payload)


@pytest.mark.qt_test
class TestCleanupUnusedModsDialogInit:
    """Tests for dialog initialization."""

    def test_init_default_state(self, qapp: Any) -> None:
        theme_manager = MagicMock()
        dialog = CleanupUnusedModsDialog(theme_manager, preferences_controller=None)
        assert isinstance(dialog, QDialog)
        assert dialog.windowTitle() == "Clean Unused Mods"
        assert dialog.isModal()
        assert dialog._unused_mods == set()
        assert dialog._mod_details == {}
        assert dialog._cleanup_task is None
        assert dialog._is_cleaning is False
        assert dialog._lock_release_func is None
        assert isinstance(dialog._result_signal, CleanupResultSignal)

    def test_setup_ui_creates_widgets(self, qapp: Any) -> None:
        theme_manager = MagicMock()
        dialog = CleanupUnusedModsDialog(theme_manager, preferences_controller=None)
        assert dialog._title_label.text() == "<b>Clean Unused Mods</b>"
        assert dialog._progress_bar.isVisible() is False
        assert isinstance(dialog.button_box, QDialogButtonBox)
        ok = dialog.button_box.button(QDialogButtonBox.StandardButton.Ok)
        cancel = dialog.button_box.button(QDialogButtonBox.StandardButton.Cancel)
        assert ok is not None
        assert cancel is not None
        assert dialog.button_box.receivers(dialog.button_box.rejected) > 0


@pytest.mark.qt_test
class TestCleanupUnusedModsDialogDisplay:
    """Tests for unused mods display."""

    def test_set_unused_mods_updates_display(self, qapp: Any) -> None:
        theme_manager = MagicMock()
        dialog = CleanupUnusedModsDialog(theme_manager, preferences_controller=None)
        mod_ids = {"1001", "1002"}
        mod_details: dict[str, Any] = {
            "1001": {"title": "First Mod", "file_size": 102400},
            "1002": {"title": "Second Mod", "file_size": 204800},
        }
        dialog.set_unused_mods(mod_ids, mod_details)

        assert dialog._unused_mods == mod_ids
        assert dialog._mod_details == mod_details
        assert "2 mods not used" in dialog._info_label.text()
        assert "0.3 MB" in dialog._info_label.text()
        assert dialog._list_widget.count() == 2
        texts: set[str] = set()
        for i in range(2):
            label = dialog._row_label(i)
            assert label is not None
            texts.add(label.text())
        assert "1001: First Mod (100 KB)" in texts
        assert "1002: Second Mod (200 KB)" in texts

    def test_set_unused_mods_filters_non_numeric_ids(self, qapp: Any) -> None:
        theme_manager = MagicMock()
        dialog = CleanupUnusedModsDialog(theme_manager, preferences_controller=None)
        mod_ids = {"1001", "abc", "1002", "123xyz"}
        mod_details: dict[str, Any] = {
            "1001": {"title": "First Mod", "file_size": 102400},
            "abc": {"title": "Invalid Mod", "file_size": 51200},
            "1002": {"title": "Second Mod", "file_size": 204800},
        }
        dialog.set_unused_mods(mod_ids, mod_details)

        assert dialog._unused_mods == {"1001", "1002"}
        assert "abc" not in dialog._unused_mods
        assert "123xyz" not in dialog._unused_mods
        assert "abc" not in dialog._mod_details
        assert "1001" in dialog._mod_details
        assert "1002" in dialog._mod_details

    def test_empty_mods_display(self, qapp: Any) -> None:
        theme_manager = MagicMock()
        dialog = CleanupUnusedModsDialog(theme_manager, preferences_controller=None)
        dialog.set_unused_mods(set(), {})
        assert "0 mods not used" in dialog._info_label.text()
        assert "0.0 MB" in dialog._info_label.text()
        # When no unused mods, a message is shown in the list
        assert dialog._list_widget.count() == 1
        item = dialog._list_widget.item(0)
        assert item is not None
        assert "No unused mods found" in item.text()
        # Ok button must be disabled — there is nothing to clean.
        ok_btn = dialog.button_box.button(QDialogButtonBox.StandardButton.Ok)
        assert ok_btn is not None
        assert ok_btn.isEnabled() is False
        # Cancel button is relabelled to Close since no action is pending.
        cancel_btn = dialog.button_box.button(QDialogButtonBox.StandardButton.Cancel)
        assert cancel_btn is not None
        assert cancel_btn.text() == "Close"

    def test_unused_mods_without_details_shows_warning(self, qapp: Any) -> None:
        theme_manager = MagicMock()
        dialog = CleanupUnusedModsDialog(theme_manager, preferences_controller=None)
        mod_ids = {"1001", "1002"}
        mod_details: dict[str, Any] = {}
        dialog.set_unused_mods(mod_ids, mod_details)

        assert dialog._unused_mods == mod_ids
        assert dialog._mod_details == {}
        assert "2 mods not used" in dialog._info_label.text()
        assert "0.0 MB" in dialog._info_label.text()
        # Should show the mods without details (mod IDs without names)
        assert dialog._list_widget.count() == 2
        item1 = dialog._list_widget.item(0)
        item2 = dialog._list_widget.item(1)
        assert item1 is not None
        assert item2 is not None
        texts = {
            label.text()
            for label in (dialog._row_label(0), dialog._row_label(1))
            if label
        }
        assert "1001: Unknown (0 KB)" in texts
        assert "1002: Unknown (0 KB)" in texts


@pytest.mark.qt_test
class TestCleanupUnusedModsDialogLoading:
    """Tests for the async fetch loading state (R16, non-blocking UI)."""

    def test_show_loading_disables_confirm(self, qapp: Any) -> None:
        from PyQt6.QtWidgets import QDialogButtonBox

        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show()
        dialog.show_loading("Scanning...")

        assert dialog._is_loading is True
        assert dialog._progress_bar.isVisible() is True
        assert dialog._progress_bar.minimum() == 0
        assert dialog._progress_bar.maximum() == 0
        ok_btn = dialog.button_box.button(QDialogButtonBox.StandardButton.Ok)
        assert ok_btn is not None
        assert ok_btn.isEnabled() is False

    def test_confirm_ignored_while_loading(self, qapp: Any) -> None:
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)

        async def task(progress: Any = None) -> dict[str, Any]:
            return {"total_cleaned": 0}

        dialog._cleanup_task = task
        dialog.show_loading("Scanning...")
        dialog._on_confirm_clicked()
        assert dialog._is_cleaning is False

    def test_set_unused_mods_clears_loading(self, qapp: Any) -> None:
        from PyQt6.QtWidgets import QDialogButtonBox

        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show_loading("Scanning...")
        dialog.set_unused_mods({"1001"}, {"1001": {"title": "M", "file_size": 10}})

        assert dialog._is_loading is False
        assert dialog._progress_bar.maximum() == 100
        ok_btn = dialog.button_box.button(QDialogButtonBox.StandardButton.Ok)
        assert ok_btn is not None
        assert ok_btn.isEnabled() is True

    def test_show_fetch_error(self, qapp: Any) -> None:
        from PyQt6.QtWidgets import QDialogButtonBox

        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show_loading("Scanning...")
        dialog.show_fetch_error("boom")

        assert dialog._is_loading is False
        assert "boom" in dialog._status_label.text()
        ok_btn = dialog.button_box.button(QDialogButtonBox.StandardButton.Ok)
        assert ok_btn is not None
        assert ok_btn.isEnabled() is False

    def test_fetch_signals_emit(self, qapp: Any) -> None:
        from gui.main.cleanup_unused_mods_dialog import CleanupFetchSignals

        signals = CleanupFetchSignals()
        received: list[Any] = []
        failed: list[str] = []
        signals.fetch_ready.connect(received.append)
        signals.fetch_failed.connect(failed.append)

        payload: dict[str, Any] = {"installed": set(), "details": {}}
        signals.fetch_ready.emit(payload)
        signals.fetch_failed.emit("oops")

        assert received == [payload]
        assert failed == ["oops"]


@pytest.mark.qt_test
class TestCleanupUnusedModsDialogConfig:
    """Tests for task / lock configuration setters."""

    def test_set_cleanup_task(self, qapp: Any) -> None:
        theme_manager = MagicMock()
        dialog = CleanupUnusedModsDialog(theme_manager, preferences_controller=None)

        async def task(progress: Any = None) -> dict[str, Any]:
            return {"total_cleaned": 0}

        dialog.set_cleanup_task(task)
        assert dialog._cleanup_task is task

    def test_set_lock_release_func(self, qapp: Any) -> None:
        theme_manager = MagicMock()
        dialog = CleanupUnusedModsDialog(theme_manager, preferences_controller=None)
        func = MagicMock()
        dialog.set_lock_release_func(func)
        assert dialog._lock_release_func is func


@pytest.mark.qt_test
class TestCleanupUnusedModsDialogConfirm:
    """Tests for the confirm-click flow (state only, no async runtime)."""

    def test_confirm_no_task_does_nothing(self, qapp: Any) -> None:
        theme_manager = MagicMock()
        dialog = CleanupUnusedModsDialog(theme_manager, preferences_controller=None)
        dialog._cleanup_task = None
        dialog._on_confirm_clicked()
        assert dialog._is_cleaning is False

    def test_confirm_already_cleaning_does_nothing(self, qapp: Any) -> None:
        theme_manager = MagicMock()
        dialog = CleanupUnusedModsDialog(theme_manager, preferences_controller=None)
        dialog._is_cleaning = True

        async def task(progress: Any = None) -> dict[str, Any]:
            return {"total_cleaned": 0}

        dialog._cleanup_task = task
        # Already cleaning -> stays cleaning, no re-trigger
        dialog._on_confirm_clicked()
        assert dialog._is_cleaning is True

    def test_confirm_with_task_starts_cleanup(self, qapp: Any) -> None:
        theme_manager = MagicMock()
        dialog = CleanupUnusedModsDialog(theme_manager, preferences_controller=None)

        async def task(progress: Any = None) -> dict[str, Any]:
            return {"total_cleaned": 0}

        dialog._cleanup_task = task
        set_visible_calls: list[bool] = []

        real_set_visible = dialog._progress_bar.setVisible

        def spy_set_visible(value: bool) -> None:
            set_visible_calls.append(value)
            real_set_visible(value)

        dialog._progress_bar.setVisible = spy_set_visible  # type: ignore[method-assign, assignment]

        # _run_cleanup is now called directly (no QTimer.singleShot),
        # but it uses async_runtime which may not be available in tests.
        # We patch it to avoid the RuntimeError.
        mock_async = MagicMock()
        with patch(
            "gui.main.cleanup_unused_mods_dialog.AsyncRuntime",
            return_value=mock_async,
        ):
            mock_async.submit_coroutine.return_value.add_done_callback = MagicMock()
            dialog._on_confirm_clicked()

        assert dialog._is_cleaning is True
        assert set_visible_calls and set_visible_calls[-1] is True
        ok = dialog.button_box.button(QDialogButtonBox.StandardButton.Ok)
        cancel = dialog.button_box.button(QDialogButtonBox.StandardButton.Cancel)
        assert ok is not None and ok.isEnabled() is False
        assert cancel is not None and cancel.isEnabled() is False

    def test_run_cleanup_runtime_error_sets_status(self, qapp: Any) -> None:
        theme_manager = MagicMock()
        dialog = CleanupUnusedModsDialog(theme_manager, preferences_controller=None)

        async def task(progress: Any = None) -> dict[str, Any]:
            return {"total_cleaned": 0}

        dialog._cleanup_task = task

        with patch(
            "core.async_runtime.async_runtime.submit_coroutine",
            side_effect=RuntimeError("AsyncRuntime not available"),
        ):
            dialog._run_cleanup()

        # The status label is set in the implementation when RuntimeError occurs
        # The message should contain "AsyncRuntime not available"
        assert (
            dialog._status_label.text() == "Cleanup failed: AsyncRuntime not available"
        )
        assert dialog._progress_bar.value() == 0

    def test_run_cleanup_runtime_error_ok_button_dismisses(self, qapp: Any) -> None:
        theme_manager = MagicMock()
        dialog = CleanupUnusedModsDialog(theme_manager, preferences_controller=None)

        async def task(progress: Any = None) -> dict[str, Any]:
            return {"total_cleaned": 0}

        dialog._cleanup_task = task

        with patch(
            "core.async_runtime.async_runtime.submit_coroutine",
            side_effect=RuntimeError("AsyncRuntime not available"),
        ):
            dialog._run_cleanup()

        ok = dialog.button_box.button(QDialogButtonBox.StandardButton.Ok)
        assert ok is not None
        assert ok.isEnabled()
        ok.click()
        assert dialog.result() == QDialog.DialogCode.Accepted

    def test_run_cleanup_refusal_never_invokes_task_factory(self, qapp: Any) -> None:
        """A refused runtime submission must not instantiate the coroutine.

        The task is submitted in factory form, so AsyncRuntime refusing
        before scheduling leaves nothing never-awaited behind.
        """
        theme_manager = MagicMock()
        dialog = CleanupUnusedModsDialog(theme_manager, preferences_controller=None)

        async def _coro() -> dict[str, Any]:
            return {"total_cleaned": 0}

        factory = MagicMock(side_effect=lambda progress: _coro())
        dialog._cleanup_task = factory

        with patch(
            "core.async_runtime.async_runtime.submit_coroutine",
            side_effect=RuntimeError("AsyncRuntime not available"),
        ):
            dialog._run_cleanup()

        factory.assert_not_called()

    def test_run_cleanup_no_task_does_nothing(self, qapp: Any) -> None:
        theme_manager = MagicMock()
        dialog = CleanupUnusedModsDialog(theme_manager, preferences_controller=None)
        dialog._cleanup_task = None

        dialog._run_cleanup()

        assert dialog._is_cleaning is False


@pytest.mark.qt_test
class TestCleanupUnusedModsDialogFinished:
    """Tests for cleanup completion handling."""

    def _make_dialog(
        self, qapp: Any
    ) -> tuple[CleanupUnusedModsDialog, MagicMock, MagicMock, MagicMock]:
        theme_manager = MagicMock()
        dialog = CleanupUnusedModsDialog(theme_manager, preferences_controller=None)
        status_label = MagicMock()
        progress_bar = MagicMock()
        button_box = MagicMock()
        ok_btn = MagicMock()
        button_box.button.return_value = ok_btn
        dialog._status_label = status_label
        dialog._progress_bar = progress_bar
        dialog.button_box = button_box
        return dialog, status_label, progress_bar, button_box

    def test_finished_success(self, qapp: Any) -> None:
        dialog, status_label, progress_bar, button_box = self._make_dialog(qapp)
        dialog._on_cleanup_finished({"total_cleaned": 10})
        status_label.setText.assert_called_once_with(
            "Cleanup complete. 10 mods removed."
        )
        progress_bar.setValue.assert_called_once_with(100)
        button_box.setStandardButtons.assert_called_once_with(
            QDialogButtonBox.StandardButton.Ok
        )

    def test_finished_partial(self, qapp: Any) -> None:
        dialog, status_label, progress_bar, _ = self._make_dialog(qapp)
        dialog._on_cleanup_finished(
            {"total_cleaned": 5, "failed_deletions": ["a", "b"]}
        )
        status_label.setText.assert_called_once_with(
            "Cleanup incomplete. 5 mods cleaned, 2 failed."
        )
        progress_bar.setValue.assert_called_once_with(100)

    def test_finished_error(self, qapp: Any) -> None:
        dialog, status_label, progress_bar, _ = self._make_dialog(qapp)
        dialog._on_cleanup_finished({"error": "boom"})
        status_label.setText.assert_called_once_with("Cleanup failed: boom")
        progress_bar.setValue.assert_called_once_with(0)

    def test_finished_calls_lock_release(self, qapp: Any) -> None:
        dialog, _, _, _ = self._make_dialog(qapp)
        lock = MagicMock()
        dialog._lock_release_func = lock
        dialog._on_cleanup_finished({"total_cleaned": 1})
        lock.assert_called_once()

    def test_finished_error_calls_lock_release(self, qapp: Any) -> None:
        dialog, _, _, _ = self._make_dialog(qapp)
        lock = MagicMock()
        dialog._lock_release_func = lock
        dialog._on_cleanup_finished({"error": "test error"})
        lock.assert_called_once()

    def test_signal_connections_on_init(self, qapp: Any) -> None:
        """Test that signals are properly connected during initialization."""
        theme_manager = MagicMock()
        dialog = CleanupUnusedModsDialog(theme_manager, preferences_controller=None)
        # Verify that the dialog has connected signals
        assert dialog._result_signal is not None
        assert hasattr(dialog._result_signal, "result_ready")

    def test_button_box_buttons_exist(self, qapp: Any) -> None:
        """Test that standard buttons exist in button box."""
        theme_manager = MagicMock()
        dialog = CleanupUnusedModsDialog(theme_manager, preferences_controller=None)
        ok = dialog.button_box.button(QDialogButtonBox.StandardButton.Ok)
        cancel = dialog.button_box.button(QDialogButtonBox.StandardButton.Cancel)
        assert ok is not None
        assert cancel is not None

    def test_info_label_initial_state(self, qapp: Any) -> None:
        """Test that info label starts with appropriate text after setting empty mods."""
        theme_manager = MagicMock()
        dialog = CleanupUnusedModsDialog(theme_manager, preferences_controller=None)
        dialog.set_unused_mods(set(), {})
        assert "0 mods not used" in dialog._info_label.text()
        assert "0.0 MB" in dialog._info_label.text()


@pytest.mark.qt_test
class TestCleanupUnusedModsDialogRunCleanup:
    """Tests for future completion handling, display warnings, and exec wiring."""

    @staticmethod
    def _drain_events(qapp: Any, captured: list[Any]) -> None:
        for _ in range(200):
            qapp.sendPostedEvents()
            qapp.processEvents()
            if captured:
                break

    def test_emit_result_ready_emits_signal(self, qapp: Any) -> None:
        dialog = CleanupUnusedModsDialog(MagicMock())
        receiver = MagicMock()
        dialog._result_signal.result_ready.connect(receiver)
        dialog._result_signal.emit_result_ready({"total_cleaned": 1})
        receiver.assert_called_once_with({"total_cleaned": 1})

    def test_update_display_warning_when_list_empty(self, qapp: Any) -> None:
        dialog = CleanupUnusedModsDialog(MagicMock())
        dialog._unused_mods = {"999"}
        dialog._mod_details = {}
        dialog._list_widget = MagicMock()
        dialog._list_widget.count.return_value = 0
        dialog._update_display()
        assert dialog._list_widget.addItem.call_count == 2
        warning_item = dialog._list_widget.addItem.call_args_list[-1][0][0]
        assert "Warning" in warning_item.text()

    def test_run_cleanup_success_delivers_result(self, qapp: Any) -> None:
        dialog = CleanupUnusedModsDialog(MagicMock())

        async def task(progress: Any = None) -> dict[str, Any]:
            return {"total_cleaned": 3}

        dialog._cleanup_task = task

        fut = MagicMock()
        fut.cancelled.return_value = False
        fut.exception.return_value = None
        fut.result.return_value = {"total_cleaned": 3}

        captured: list[Any] = []
        dialog._result_signal.result_ready.connect(
            lambda result: captured.append(result)
        )

        with patch(
            "core.async_runtime.async_runtime.submit_coroutine",
            return_value=fut,
        ):
            dialog._run_cleanup()

        callback = fut.add_done_callback.call_args[0][0]
        callback(fut)
        self._drain_events(qapp, captured)
        assert captured == [{"total_cleaned": 3}]

    def test_run_cleanup_future_done_cancelled(self, qapp: Any) -> None:
        dialog = CleanupUnusedModsDialog(MagicMock())

        async def task(progress: Any = None) -> dict[str, Any]:
            return {"total_cleaned": 3}

        dialog._cleanup_task = task

        fut = MagicMock()
        fut.cancelled.return_value = True

        captured: list[Any] = []
        dialog._result_signal.result_ready.connect(
            lambda result: captured.append(result)
        )

        with patch(
            "core.async_runtime.async_runtime.submit_coroutine",
            return_value=fut,
        ):
            dialog._run_cleanup()

        callback = fut.add_done_callback.call_args[0][0]
        callback(fut)
        self._drain_events(qapp, captured)
        assert captured == [{"error": "Operation cancelled", "total_cleaned": 0}]

    def test_run_cleanup_future_done_exception(self, qapp: Any) -> None:
        dialog = CleanupUnusedModsDialog(MagicMock())

        async def task(progress: Any = None) -> dict[str, Any]:
            return {"total_cleaned": 3}

        dialog._cleanup_task = task

        fut = MagicMock()
        fut.cancelled.return_value = False
        fut.exception.return_value = ValueError("boom")

        captured: list[Any] = []
        dialog._result_signal.result_ready.connect(
            lambda result: captured.append(result)
        )

        with patch(
            "core.async_runtime.async_runtime.submit_coroutine",
            return_value=fut,
        ):
            dialog._run_cleanup()

        callback = fut.add_done_callback.call_args[0][0]
        callback(fut)
        self._drain_events(qapp, captured)
        assert captured == [{"error": "boom", "total_cleaned": 0}]

    def test_run_cleanup_future_done_closure_error(self, qapp: Any) -> None:
        dialog = CleanupUnusedModsDialog(MagicMock())

        async def task(progress: Any = None) -> dict[str, Any]:
            return {"total_cleaned": 3}

        dialog._cleanup_task = task

        fut = MagicMock()
        fut.cancelled.side_effect = AttributeError("closed")

        captured: list[Any] = []
        dialog._result_signal.result_ready.connect(
            lambda result: captured.append(result)
        )

        with patch(
            "core.async_runtime.async_runtime.submit_coroutine",
            return_value=fut,
        ):
            dialog._run_cleanup()

        callback = fut.add_done_callback.call_args[0][0]
        callback(fut)
        self._drain_events(qapp, captured)
        assert captured == [{"error": "closed", "total_cleaned": 0}]

    def test_exec_connects_ok_button(self, qapp: Any) -> None:
        dialog = CleanupUnusedModsDialog(MagicMock())

        with (
            patch.object(QDialog, "exec", return_value=1),
            patch.object(dialog, "_on_confirm_clicked") as mock_confirm,
        ):
            result = dialog.exec()

        assert result == 1
        ok = dialog.button_box.button(QDialogButtonBox.StandardButton.Ok)
        assert ok is not None
        ok.click()
        mock_confirm.assert_called_once()


@pytest.mark.qt_test
class TestCleanupUnusedModsDialogTitleBar:
    """Regression tests: the dialog must carry the custom title bar."""

    def test_title_bar_created_without_preferences_controller(self, qapp: Any) -> None:
        """force_custom_title_bar applies even with no preferences injected."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        assert dialog._title_bar_controller is not None
        title_bar = dialog._title_bar_controller.get_custom_title_bar()
        assert title_bar is not None
        # The title bar is placed in the dialog frame container's layout.
        frame = getattr(dialog, "_frame_container", None)
        layout = frame.layout() if frame is not None else dialog.layout()
        assert layout is not None
        item = layout.itemAt(0)
        assert item is not None
        assert item.widget() is title_bar
        dialog.deleteLater()

    def test_title_bar_created_with_preferences_controller(self, qapp: Any) -> None:
        dialog = CleanupUnusedModsDialog(
            MagicMock(), preferences_controller=MagicMock()
        )
        assert dialog._title_bar_controller is not None
        dialog.deleteLater()


class TestCleanupUnusedModsKeptMods:
    """Tests for the 'kept by favorites' display."""

    def test_set_kept_mods_shows_ids(self, qapp: Any) -> None:
        """Kept mods are listed with their IDs."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show()

        dialog.set_kept_mods({"1559212036", "1565871491"}, {})

        assert dialog._kept_label.isVisible() is True
        text = dialog._kept_label.text()
        assert "Kept: 2 mod(s)" in text
        assert "1559212036" in text
        assert "1565871491" in text

    def test_set_kept_mods_prefers_titles(self, qapp: Any) -> None:
        """Kept mods use the workshop title when available."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)

        dialog.set_kept_mods({"1559212036"}, {"1559212036": {"title": "CF"}})

        assert "CF (1559212036)" in dialog._kept_label.text()

    def test_set_kept_mods_empty_hides_label(self, qapp: Any) -> None:
        """Label stays hidden when there is nothing to keep."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show()

        dialog.set_kept_mods(set(), {})

        assert dialog._kept_label.isVisible() is False
        assert dialog._kept_label.text() == ""

    def test_set_unused_mods_resets_kept_label(self, qapp: Any) -> None:
        """A new fetch hides the previously displayed kept mods."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show()
        dialog.set_kept_mods({"1559212036"}, {})

        dialog.set_unused_mods({"1565871491"}, {})

        assert dialog._kept_label.isVisible() is False


class TestCleanupFinishedSteamRunning:
    """Tests for the Steam-running completion message."""

    def _make_dialog(self, qapp: Any) -> tuple[CleanupUnusedModsDialog, MagicMock]:
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        status_label = MagicMock()
        progress_bar = MagicMock()
        button_box = MagicMock()
        ok_btn = MagicMock()
        button_box.button.return_value = ok_btn
        dialog._status_label = status_label
        dialog._progress_bar = progress_bar
        dialog.button_box = button_box
        return dialog, status_label

    def test_finished_steam_running(self, qapp: Any) -> None:
        """Steam running is reported instead of a successful removal."""
        dialog, status_label = self._make_dialog(qapp)

        dialog._on_cleanup_finished(
            {
                "total_cleaned": 3,
                "steam_running": True,
                "unsubscribed": ["1559212036", "1565871491", "1602372402"],
            }
        )

        message = status_label.setText.call_args[0][0]
        assert "Steam is running" in message
        assert "3 mod(s)" in message
        assert "Close Steam" in message


class TestCleanupSteamShutdownOption:
    """Tests for the 'Close Steam' option in the cleanup dialog."""

    def test_option_hidden_by_default(self, qapp: Any) -> None:
        """The option is not shown until Steam is known to be running."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)

        assert dialog._steam_shutdown_checkbox.isVisible() is False
        assert dialog.steam_shutdown_requested is False

    def test_show_option_when_steam_running(self, qapp: Any) -> None:
        """The option appears checked by default when Steam is running."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show()

        dialog.show_steam_shutdown_option()

        assert dialog._steam_shutdown_checkbox.isVisible() is True
        assert dialog._steam_shutdown_checkbox.isChecked() is True

    def test_requested_option(self, qapp: Any) -> None:
        """The property reports the user's choice."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show_steam_shutdown_option()

        # Checked by default once the option is offered.
        assert dialog.steam_shutdown_requested is True
        dialog._steam_shutdown_checkbox.setChecked(False)
        assert dialog.steam_shutdown_requested is False
        dialog._steam_shutdown_checkbox.setChecked(True)
        assert dialog.steam_shutdown_requested is True

    def test_set_unused_mods_resets_option(self, qapp: Any) -> None:
        """A new fetch hides the option again."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show()
        dialog.show_steam_shutdown_option()
        dialog._steam_shutdown_checkbox.setChecked(True)

        dialog.set_unused_mods({"1565871491"}, {})

        assert dialog._steam_shutdown_checkbox.isVisible() is False
        assert dialog.steam_shutdown_requested is False

    def test_finished_reports_steam_restart(self, qapp: Any) -> None:
        """Success mentions that the app closed and restarted Steam."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        status_label = MagicMock()
        dialog._status_label = status_label
        dialog._progress_bar = MagicMock()

        dialog._on_cleanup_finished(
            {
                "total_cleaned": 3,
                "unsubscribed": ["1111111111", "2222222222", "3333333333"],
                "steam_closed_by_app": True,
            }
        )

        message = status_label.setText.call_args[0][0]
        assert "Steam was closed for the cleanup and restarted" in message


def _clipboard() -> Any:
    """Return the application clipboard, typed as non-optional for tests."""
    clipboard = QApplication.clipboard()
    assert clipboard is not None
    return clipboard


class TestCleanupModIdSelection:
    """Tests for selecting and copying mod IDs in the cleanup list."""

    def test_items_are_selectable_by_mouse(self, qapp: Any) -> None:
        """Each row is a label with a mouse-selectable text."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show()

        dialog.set_unused_mods(
            {"1559212036", "1565871491"}, {"1559212036": {"title": "CF"}}
        )

        labels = [
            dialog._list_widget.itemWidget(dialog._list_widget.item(i))
            for i in range(dialog._list_widget.count())
        ]
        assert labels, "no item widgets"
        for label in labels:
            assert isinstance(label, QLabel)
            flags = label.textInteractionFlags()
            assert Qt.TextInteractionFlag.TextSelectableByMouse in (
                flags & Qt.TextInteractionFlag.TextSelectableByMouse
            ) or bool(flags & Qt.TextInteractionFlag.TextSelectableByMouse)

    def test_row_shows_id_first(self, qapp: Any) -> None:
        """The mod ID starts the row text so it is easy to select."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show()

        dialog.set_unused_mods(
            {"1559212036"}, {"1559212036": {"title": "CF", "file_size": 2048}}
        )

        label = dialog._row_label(0)
        assert label is not None
        assert label.text().startswith("1559212036: CF (2 KB)")

    def test_copy_mod_id(self, qapp: Any) -> None:
        """Ctrl+C copies the mod ID of the current row."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show()
        dialog.set_unused_mods({"1559212036"}, {})
        dialog._list_widget.setCurrentRow(0)
        clipboard = _clipboard()
        clipboard.clear()

        dialog._copy_mod_id()

        assert clipboard.text() == "1559212036"
        assert "1559212036" in dialog._status_label.text()

    def test_copy_selected_text(self, qapp: Any) -> None:
        """A mouse selection is copied verbatim."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show()
        dialog.set_unused_mods({"1559212036"}, {})
        dialog._list_widget.setCurrentRow(0)
        label = dialog._row_label(0)
        assert label is not None
        label.setFocus()
        label.setSelection(0, 10)
        clipboard = _clipboard()
        clipboard.clear()

        copied = dialog._copy_selected_text()

        assert copied is True
        assert clipboard.text() == label.selectedText()

    def test_copy_selection_empty_returns_false(self, qapp: Any) -> None:
        """No selection: nothing is copied."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show()
        dialog.set_unused_mods({"1559212036"}, {})
        clipboard = _clipboard()
        clipboard.clear()

        assert dialog._copy_selected_text() is False
        assert clipboard.text() == ""

    def test_copy_all_ids(self, qapp: Any) -> None:
        """All IDs are copied, one per line."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show()
        dialog.set_unused_mods({"1559212036", "1565871491"}, {})
        clipboard = _clipboard()
        clipboard.clear()

        dialog._copy_all_ids()

        assert clipboard.text() == "1559212036\n1565871491"

    def test_copy_mod_id_no_row(self, qapp: Any) -> None:
        """No current row: nothing is copied."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show()
        dialog.set_unused_mods({"1559212036"}, {})
        clipboard = _clipboard()
        clipboard.clear()

        assert dialog._copy_mod_id() is False
        assert clipboard.text() == ""

    def test_ctrl_c_prefers_selection_then_id(self, qapp: Any) -> None:
        """Ctrl+C copies the selection when there is one, else the ID."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show()
        dialog.set_unused_mods({"1559212036"}, {})
        dialog._list_widget.setCurrentRow(0)
        clipboard = _clipboard()
        clipboard.clear()

        event = QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_C,
            Qt.KeyboardModifier.ControlModifier,
        )
        dialog._list_widget.keyPressEvent(event)

        # Sans selection a la souris, l'ID est copié
        assert clipboard.text() == "1559212036"

    def test_context_menu_shown(self, qapp: Any) -> None:
        """A right-click on a row opens the copy menu."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show()
        dialog.set_unused_mods({"1559212036"}, {})

        with patch.object(QMenu, "exec") as mock_exec:
            rect = dialog._list_widget.visualItemRect(dialog._list_widget.item(0))
            dialog._show_copy_menu(rect.topLeft())

        mock_exec.assert_called_once()


class TestCleanupProgressReporting:
    """The progress bar must advance during the cleanup, not only at the end."""

    def test_progress_signal_connected(self, qapp: Any) -> None:
        """The progress signal updates the bar in the Qt thread."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show()
        dialog._is_cleaning = True
        dialog._progress_bar.setRange(0, 100)
        dialog._progress_bar.setValue(0)

        dialog._on_cleanup_progress(50)

        assert dialog._progress_bar.value() == 50

    def test_progress_clamped(self, qapp: Any) -> None:
        """Out-of-range values are clamped to 0-100."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show()
        dialog._is_cleaning = True

        dialog._on_cleanup_progress(250)
        assert dialog._progress_bar.value() == 100
        dialog._on_cleanup_progress(-10)
        assert dialog._progress_bar.value() == 0

    def test_progress_ignored_when_not_cleaning(self, qapp: Any) -> None:
        """A late update after completion does not move the bar."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show()
        dialog._is_cleaning = False
        dialog._progress_bar.setValue(0)

        dialog._on_cleanup_progress(70)

        assert dialog._progress_bar.value() == 0

    def test_progress_callback_emits_signal(self, qapp: Any) -> None:
        """The callback marshals (done, total) to the Qt thread."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show()
        seen: list[int] = []
        dialog._result_signal.progress_ready.connect(seen.append)

        callback = dialog._make_progress_callback()
        callback(21, 42)
        _drain(qapp)

        assert seen == [50]

    def test_progress_callback_ignores_zero_total(self, qapp: Any) -> None:
        """A zero total does not divide by zero."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show()
        seen: list[int] = []
        dialog._result_signal.progress_ready.connect(seen.append)

        callback = dialog._make_progress_callback()
        callback(0, 0)
        _drain(qapp)

        assert seen == []

    def test_progress_callback_reaches_100(self, qapp: Any) -> None:
        """The last report sets the bar to 100%."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        dialog.show()
        seen: list[int] = []
        dialog._result_signal.progress_ready.connect(seen.append)

        callback = dialog._make_progress_callback()
        callback(42, 42)
        _drain(qapp)

        assert seen == [100]


def _drain(qapp: Any) -> None:
    """Process pending Qt events so queued calls are delivered."""
    qapp.processEvents()
