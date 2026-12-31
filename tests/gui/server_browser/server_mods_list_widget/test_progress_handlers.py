"""Tests for ProgressHandlers."""

from __future__ import annotations

from collections.abc import Awaitable
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtWidgets import (
    QApplication,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
)

from core.types.mod_operation_result import ModOperationResult
from gui.server_browser.server_mods_list_widget.progress_cell_widget import (
    ProgressCellWidget,
)
from gui.server_browser.server_mods_list_widget.progress_handlers import (
    ProgressHandlers,
)


@pytest.fixture
def mock_parent(qapp: QApplication) -> MagicMock:
    """Create a mock parent widget with a QTableWidget."""
    parent = MagicMock()
    parent.mod_table = MagicMock()
    parent.mod_table.item.return_value = MagicMock(spec=QTableWidgetItem)
    parent.mod_table.rowCount.return_value = 3
    parent.mod_table.setCellWidget = MagicMock()
    parent.mod_table.setItem = MagicMock()
    parent.mod_table.item = MagicMock(
        side_effect=lambda row, col: (
            QTableWidgetItem(f"Mod at row {row}")
            if col == 0
            else MagicMock(spec=QTableWidgetItem)
        )
    )
    parent._show_message_box = MagicMock()
    parent.installed_mods_tracker = MagicMock()
    parent.installed_mods_tracker.as_list.return_value = []
    parent.progress_manager = MagicMock()
    parent.progress_manager.reset_ui = MagicMock()
    parent._current_mods = []
    return parent


@pytest.fixture
def handlers(mock_parent: MagicMock) -> ProgressHandlers:
    """Create ProgressHandlers with a mocked parent."""
    return ProgressHandlers(mock_parent)


def _make_widget_mock(maximum: int = 100) -> MagicMock:
    """Create a mock ProgressCellWidget with a configured progress bar."""
    widget = MagicMock(name="ProgressCellWidget")
    widget.progress_bar.maximum.return_value = maximum
    return widget


class TestMarkModInstalled:
    """Tests for mark_mod_installed."""

    def test_mark_mod_installed_updates_status(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """A completed download updates the status cell to Installed."""
        name_item = QTableWidgetItem("Mod name")
        name_item.setToolTip("tooltip with Workshop ID: 123 inside")
        status_item = MagicMock(spec=QTableWidgetItem)
        mock_parent.mod_table.item.side_effect = lambda row, col: (
            name_item if col == 0 else status_item
        )

        handlers._progress_widgets["123"] = MagicMock(spec=ProgressCellWidget)
        handlers.mark_mod_installed("123")

        status_item.setText.assert_called_once_with("\u2713 Installed")
        mock_parent.installed_mods_tracker.add.assert_called_once_with("123")

        # Progress widget cleaned up
        assert "123" not in handlers._progress_widgets


class TestUpdateModProgress:
    """Tests for update_mod_progress method."""

    def test_update_mod_progress_no_widget(self, handlers: ProgressHandlers) -> None:
        """update_mod_progress records state even without a widget."""
        handlers.update_mod_progress("nonexistent", 50, "", 100, 200)
        entry = handlers._model.get("nonexistent")
        assert entry is not None
        assert entry.percentage == 50
        assert entry.reported

    def test_update_before_widget_is_replayed_on_setup(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """A callback arriving before the cell widget is not lost."""
        # Progress arrives while the setup timer has not fired yet.
        handlers.update_mod_progress("m1", 40, "Downloading", 400, 1000)

        item = MagicMock(spec=QTableWidgetItem)
        item.toolTip.return_value = "Workshop ID: m1"
        mock_parent.mod_table.rowCount.return_value = 1
        mock_parent.mod_table.item.side_effect = lambda row, col: (
            item if col == 0 else MagicMock(spec=QTableWidgetItem)
        )

        with patch(
            "gui.server_browser.server_mods_list_widget.progress_handlers.ProgressCellWidget"
        ) as mock_pcw_class:
            mock_widget = _make_widget_mock(maximum=100)
            mock_pcw_class.return_value = mock_widget
            assert handlers.setup_mod_progress("m1") is True

        # The widget replays the recorded state instead of starting at 0%.
        mock_widget.update_progress.assert_called_once_with(
            40, "Downloading", 400, 1000
        )
        mock_widget.set_indeterminate.assert_not_called()

    def test_update_mod_progress_existing_widget(
        self, handlers: ProgressHandlers
    ) -> None:
        """update_mod_progress updates an existing widget."""
        widget = _make_widget_mock()
        handlers._progress_widgets["12345"] = cast(ProgressCellWidget, widget)
        handlers.update_mod_progress("12345", 75, "", 500, 1000)

        widget.update_progress.assert_called_once_with(75, "", 500, 1000)

    def test_update_mod_progress_switches_determinate(
        self, handlers: ProgressHandlers
    ) -> None:
        """update_mod_progress switches from indeterminate to determinate."""
        widget = _make_widget_mock(maximum=0)  # Indeterminate
        handlers._progress_widgets["12345"] = cast(ProgressCellWidget, widget)
        handlers.update_mod_progress("12345", 50, "", 0, 0)

        widget.set_determinate.assert_called_once_with(100)
        widget.update_progress.assert_called_once_with(50, "", 0, 0)

    def test_update_mod_progress_keeps_determinate(
        self, handlers: ProgressHandlers
    ) -> None:
        """update_mod_progress does not call set_determinate if already determinate."""
        widget = _make_widget_mock(maximum=100)  # Already determinate
        handlers._progress_widgets["12345"] = cast(ProgressCellWidget, widget)
        handlers.update_mod_progress("12345", 75, "Downloading", 500, 1000)

        widget.set_determinate.assert_not_called()
        widget.update_progress.assert_called_once_with(75, "Downloading", 500, 1000)

    def test_throttle_ignores_sub_threshold_size_delta(
        self, handlers: ProgressHandlers
    ) -> None:
        """Same percentage with <1 MiB progress is dropped."""
        widget = _make_widget_mock(maximum=100)
        handlers._progress_widgets["m1"] = cast(ProgressCellWidget, widget)
        handlers.update_mod_progress("m1", 50, "", 0, 1000)
        widget.update_progress.reset_mock()

        # sub-mib delta, same percentage
        handlers.update_mod_progress("m1", 50, "", 1024 * 512, 1000)
        widget.update_progress.assert_not_called()

    def test_throttle_allows_size_delta(self, handlers: ProgressHandlers) -> None:
        """Same percentage with >=1 MiB progress is forwarded."""
        widget = _make_widget_mock(maximum=100)
        handlers._progress_widgets["m1"] = cast(ProgressCellWidget, widget)
        handlers.update_mod_progress("m1", 50, "", 0, 1000)
        widget.update_progress.reset_mock()

        handlers.update_mod_progress("m1", 50, "", 2 * 1024 * 1024, 1000)
        widget.update_progress.assert_called_once_with(50, "", 2 * 1024 * 1024, 1000)

    def test_finalizing_message_after_stall_at_99(
        self, handlers: ProgressHandlers
    ) -> None:
        """A 99% download whose bytes stall >3s shows 'Finalizing...'."""
        import time as _time

        widget = _make_widget_mock(maximum=100)
        handlers._progress_widgets["m1"] = cast(ProgressCellWidget, widget)
        handlers.update_mod_progress("m1", 99, "Downloading", 1000, 1000)
        widget.update_progress.reset_mock()

        # Simulate 4 s without byte progress.
        entry = handlers._model.get("m1")
        assert entry is not None
        entry.last_size_change_time = _time.monotonic() - 4.0

        handlers.update_mod_progress("m1", 99, "Downloading", 1000, 1000)
        widget.update_progress.assert_called_once_with(99, "Finalizing...", 1000, 1000)

    def test_no_finalizing_message_before_stall(
        self, handlers: ProgressHandlers
    ) -> None:
        """A 99% download still moving bytes keeps its normal message."""
        widget = _make_widget_mock(maximum=100)
        handlers._progress_widgets["m1"] = cast(ProgressCellWidget, widget)
        handlers.update_mod_progress("m1", 99, "Downloading", 1000, 1000)
        widget.update_progress.reset_mock()

        # Bytes just moved: the stall clock is fresh, no finalizing message.
        handlers.update_mod_progress("m1", 99, "Downloading", 400 * 1024, 1000)
        widget.update_progress.assert_called_once_with(
            99, "Downloading", 400 * 1024, 1000
        )

    def test_precreated_entry_not_finalizing_while_bytes_move(
        self, handlers: ProgressHandlers
    ) -> None:
        """An entry created at setup is not considered stalled on first bytes."""
        widget = _make_widget_mock(maximum=100)
        handlers._progress_widgets["m1"] = cast(ProgressCellWidget, widget)
        handlers._model.entry("m1")

        handlers.update_mod_progress(
            "m1", 99, "Downloading", 5 * 1024 * 1024, 10 * 1024 * 1024
        )

        widget.update_progress.assert_called_once()
        assert widget.update_progress.call_args[0][1] == "Downloading"

    def test_finalizing_message_sticks_when_bytes_resume(
        self, handlers: ProgressHandlers
    ) -> None:
        """Once finalizing is shown, a slow byte growth keeps the label."""
        import time as _time

        widget = _make_widget_mock(maximum=100)
        handlers._progress_widgets["m1"] = cast(ProgressCellWidget, widget)
        handlers.update_mod_progress("m1", 99, "Downloading", 1000, 1000)
        entry = handlers._model.get("m1")
        assert entry is not None
        entry.last_size_change_time = _time.monotonic() - 4.0
        handlers.update_mod_progress("m1", 99, "Downloading", 1000, 1000)
        widget.update_progress.reset_mock()

        handlers.update_mod_progress("m1", 99, "Downloading", 2 * 1024 * 1024, 1000)
        widget.update_progress.assert_called_once_with(
            99, "Finalizing...", 2 * 1024 * 1024, 1000
        )

    def test_finalizing_flag_clears_on_phase_change(
        self, handlers: ProgressHandlers
    ) -> None:
        """Reaching 100% in another phase clears the sticky finalizing label."""
        import time as _time

        widget = _make_widget_mock(maximum=100)
        handlers._progress_widgets["m1"] = cast(ProgressCellWidget, widget)
        handlers.update_mod_progress("m1", 99, "", 1000, 1000)
        entry = handlers._model.get("m1")
        assert entry is not None
        entry.last_size_change_time = _time.monotonic() - 4.0
        handlers.update_mod_progress("m1", 99, "", 1000, 1000)
        widget.update_progress.reset_mock()

        handlers.update_mod_progress("m1", 100, "Installing...", 1000, 1000)
        widget.update_progress.assert_called_once_with(100, "Installing...", 1000, 1000)
        widget.update_progress.reset_mock()

        # Back to 99% with fresh bytes must not resurrect the old label.
        entry.last_size_change_time = _time.monotonic()
        handlers.update_mod_progress("m1", 99, "", 3 * 1024 * 1024, 1000)
        widget.update_progress.assert_called_once_with(99, "", 3 * 1024 * 1024, 1000)

    def test_r17_unchanged_zero_percentage_is_emitted_once(
        self, handlers: ProgressHandlers
    ) -> None:
        """R17: an unchanged 0% is not re-emitted on every polling cycle."""
        widget = _make_widget_mock(maximum=100)
        handlers._progress_widgets["m1"] = cast(ProgressCellWidget, widget)

        handlers.update_mod_progress("m1", 0, "Initializing", 0, 1000)
        assert widget.update_progress.call_count == 1
        widget.update_progress.reset_mock()

        for _ in range(5):
            handlers.update_mod_progress("m1", 0, "Initializing", 0, 1000)
        widget.update_progress.assert_not_called()

    def test_r17_completion_is_always_emitted(self, handlers: ProgressHandlers) -> None:
        """R17: the 100% completion is never throttled away."""
        widget = _make_widget_mock(maximum=100)
        handlers._progress_widgets["m1"] = cast(ProgressCellWidget, widget)

        handlers.update_mod_progress("m1", 0, "Initializing", 0, 1000)
        widget.update_progress.reset_mock()

        handlers.update_mod_progress("m1", 100, "Completed", 1000, 1000)
        widget.update_progress.assert_called_once_with(100, "Completed", 1000, 1000)

    def test_r17_new_widget_resets_the_throttle(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """R17: a freshly created widget receives its first update."""
        item = MagicMock(spec=QTableWidgetItem)
        item.toolTip.return_value = "Workshop ID: m1"
        mock_parent.mod_table.rowCount.return_value = 1
        mock_parent.mod_table.item.side_effect = lambda row, col: (
            item if col == 0 else MagicMock(spec=QTableWidgetItem)
        )

        with patch(
            "gui.server_browser.server_mods_list_widget.progress_handlers.ProgressCellWidget"
        ) as mock_pcw_class:
            mock_widget = _make_widget_mock(maximum=100)
            mock_pcw_class.return_value = mock_widget
            handlers.setup_mod_progress("m1")

        handlers.update_mod_progress("m1", 0, "Initializing", 0, 1000)
        mock_widget.update_progress.assert_called_once()

    def test_error_state_marks_excluded_from_global(
        self, handlers: ProgressHandlers
    ) -> None:
        """A negative percentage records the mod as errored."""
        widget = _make_widget_mock(maximum=100)
        handlers._progress_widgets["m1"] = cast(ProgressCellWidget, widget)
        handlers.update_mod_progress("m1", -1, "Error", 0, 0)
        entry = handlers._model.get("m1")
        assert entry is not None and entry.is_error
        # ProgressCellWidget.update_progress called with clamped value.
        widget.update_progress.assert_called_once_with(-1, "Error", 0, 0)
        handlers.restore_mod_status("m1")
        entry = handlers._model.get("m1")
        assert entry is not None and not entry.is_error

    def test_global_progress_excludes_error_mods(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """Errored mods do not drag down the global average."""
        ok_widget = _make_widget_mock(maximum=100)
        handlers._progress_widgets["ok"] = cast(ProgressCellWidget, ok_widget)
        handlers._progress_widgets["err"] = cast(
            ProgressCellWidget, _make_widget_mock()
        )
        handlers.update_mod_progress("ok", 50, "", 500, 1000)
        handlers.update_mod_progress("err", -1, "Error", 0, 0)
        # The errored mod must be excluded, leaving only "ok" (50).
        mock_parent.progress_bar.setValue.assert_called_with(50)


class TestRestoreAllModStatuses:
    """Tests for restore_all_mod_statuses."""

    def test_restore_all_mod_statuses(self, handlers: ProgressHandlers) -> None:
        """restore_all_mod_statuses restores all active widgets."""
        handlers._progress_widgets["mod1"] = cast(ProgressCellWidget, MagicMock())
        handlers._progress_widgets["mod2"] = cast(ProgressCellWidget, MagicMock())
        handlers._progress_widgets["mod3"] = cast(ProgressCellWidget, MagicMock())

        with patch.object(handlers, "restore_mod_status") as mock_restore:
            handlers.restore_all_mod_statuses()

        assert mock_restore.call_count == 3


class TestRestyleProgressWidgets:
    """Tests for restyle_progress_widgets."""

    def test_restyle_calls_refresh_colors_on_each_widget(
        self, handlers: ProgressHandlers
    ) -> None:
        """Every active progress widget gets its theme colors re-applied."""
        w1 = MagicMock(spec=ProgressCellWidget)
        w2 = MagicMock(spec=ProgressCellWidget)
        handlers._progress_widgets["mod1"] = cast(ProgressCellWidget, w1)
        handlers._progress_widgets["mod2"] = cast(ProgressCellWidget, w2)

        handlers.restyle_progress_widgets()

        w1.refresh_colors.assert_called_once_with()
        w2.refresh_colors.assert_called_once_with()

    def test_restyle_survives_deleted_widget(self, handlers: ProgressHandlers) -> None:
        """A widget already deleted by Qt does not break the restyle loop."""
        dead = MagicMock(spec=ProgressCellWidget)
        dead.refresh_colors.side_effect = RuntimeError("wrapped C/C++ object")
        alive = MagicMock(spec=ProgressCellWidget)
        handlers._progress_widgets["dead"] = cast(ProgressCellWidget, dead)
        handlers._progress_widgets["alive"] = cast(ProgressCellWidget, alive)

        handlers.restyle_progress_widgets()

        alive.refresh_colors.assert_called_once_with()


class TestProgressWidgetTracking:
    """Tests for progress widget tracking."""

    def test_progress_widgets_start_empty(self, handlers: ProgressHandlers) -> None:
        """Progress widgets dict starts empty."""
        assert handlers._progress_widgets == {}


class TestSetupModProgress:
    """Tests for setup_mod_progress."""

    def _make_handler(self, mock_parent: MagicMock) -> ProgressHandlers:
        return ProgressHandlers(mock_parent)

    def test_setup_mod_progress_already_exists(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """setup_mod_progress returns False when widget already exists (line 88)."""
        widget = MagicMock(spec=ProgressCellWidget)
        handlers._progress_widgets["123"] = cast(ProgressCellWidget, widget)
        result = handlers.setup_mod_progress("123")
        assert result is False

    def test_setup_mod_progress_row_not_found(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """setup_mod_progress returns False when row is None (lines 92-94)."""
        # Configure mock_parent to return None from item() so _find_mod_row returns None
        mock_parent.mod_table.item.return_value = None
        mock_parent.mod_table.rowCount.return_value = 0
        result = handlers.setup_mod_progress("nonexistent")
        assert result is False

    def test_setup_mod_progress_no_original_item(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """setup_mod_progress logs warning when no original name item (lines 101-104)."""
        # _find_mod_row finds a row (needs item(row,0).toolTip())
        item_with_tooltip = MagicMock(spec=QTableWidgetItem)
        item_with_tooltip.toolTip.return_value = "Workshop ID: 999"
        mock_parent.mod_table.rowCount.return_value = 1
        # First call returns item_with_tooltip (for _find_mod_row), second returns None
        mock_parent.mod_table.item.side_effect = [item_with_tooltip, None]
        with patch(
            "gui.server_browser.server_mods_list_widget.progress_handlers.ProgressCellWidget"
        ):
            result = handlers.setup_mod_progress("999")
        assert result is True
        assert "999" in handlers._progress_widgets

    def test_setup_mod_progress_success(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """setup_mod_progress overlays the progress widget, keeping the name item."""
        original_item = MagicMock(spec=QTableWidgetItem)
        original_item.toolTip.return_value = "Workshop ID: abc"
        mock_parent.mod_table.rowCount.return_value = 1
        mock_parent.mod_table.item.side_effect = lambda row, col: (
            original_item if col == 0 else MagicMock(spec=QTableWidgetItem)
        )

        with patch(
            "gui.server_browser.server_mods_list_widget.progress_handlers.ProgressCellWidget"
        ) as mock_pcw_class:
            mock_widget = MagicMock(spec=ProgressCellWidget)
            mock_pcw_class.return_value = mock_widget
            result = handlers.setup_mod_progress("abc")

        assert result is True
        assert "abc" in handlers._progress_widgets
        # The name item stays owned by the table (regression: Cause 4).
        mock_parent.mod_table.setItem.assert_not_called()
        mock_parent.mod_table.takeItem.assert_not_called()
        mock_pcw_class.assert_called_once_with(mock_parent)
        mock_widget.set_indeterminate.assert_called_once_with("Downloading...")
        mock_parent.mod_table.setCellWidget.assert_called_once_with(0, 0, mock_widget)

    def test_setup_mod_progress_finds_correct_row(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """_find_mod_row iterates all rows to find the matching Workshop ID (lines 210-215)."""
        items = []
        for i in range(3):
            item = MagicMock(spec=QTableWidgetItem)
            if i == 1:
                item.toolTip.return_value = "Workshop ID: target"
            else:
                item.toolTip.return_value = "some other tooltip"
            items.append(item)

        mock_parent.mod_table.rowCount.return_value = 3
        mock_parent.mod_table.item.side_effect = lambda row, col: (
            items[row] if col == 0 else MagicMock(spec=QTableWidgetItem)
        )

        with patch(
            "gui.server_browser.server_mods_list_widget.progress_handlers.ProgressCellWidget"
        ):
            result = handlers.setup_mod_progress("target")

        assert result is True

    def test_setup_mod_progress_tooltip_prefix_collision(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """A "Workshop ID: 1234" tooltip must not match mod "123"."""
        item = MagicMock(spec=QTableWidgetItem)
        item.toolTip.return_value = "Workshop ID: 1234"
        item.data.return_value = None
        mock_parent.mod_table.rowCount.return_value = 1
        mock_parent.mod_table.item.side_effect = lambda row, col: (
            item if col == 0 else MagicMock(spec=QTableWidgetItem)
        )

        with patch(
            "gui.server_browser.server_mods_list_widget.progress_handlers.ProgressCellWidget"
        ):
            result = handlers.setup_mod_progress("123")

        assert result is False


class TestRestoreModStatus:
    """Tests for restore_mod_status."""

    def test_restore_mod_status_row_not_found(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """restore_mod_status returns early when row is None (lines 156-158)."""
        mock_parent.mod_table.rowCount.return_value = 0
        handlers.restore_mod_status("nonexistent")
        mock_parent.mod_table.setCellWidget.assert_not_called()

    def test_restore_mod_status_removes_cell_widget(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """restore_mod_status removes the cell widget and its tracked reference."""
        item = MagicMock(spec=QTableWidgetItem)
        item.toolTip.return_value = "Workshop ID: 456"
        mock_parent.mod_table.rowCount.return_value = 1
        mock_parent.mod_table.item.side_effect = lambda row, col: (
            item if col == 0 else MagicMock(spec=QTableWidgetItem)
        )
        handlers._progress_widgets["456"] = MagicMock(spec=ProgressCellWidget)

        handlers.restore_mod_status("456")
        mock_parent.mod_table.setCellWidget.assert_called_once_with(0, 0, None)
        mock_parent.mod_table.setItem.assert_not_called()
        assert "456" not in handlers._progress_widgets

    def test_restore_mod_status_never_calls_set_item(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """Regression (Cause 4): setItem() would destroy the C++ name item."""
        item = MagicMock(spec=QTableWidgetItem)
        item.toolTip.return_value = "Workshop ID: 789"
        mock_parent.mod_table.rowCount.return_value = 1
        mock_parent.mod_table.item.side_effect = lambda row, col: (
            item if col == 0 else MagicMock(spec=QTableWidgetItem)
        )
        handlers._progress_widgets["789"] = MagicMock(spec=ProgressCellWidget)

        handlers.restore_mod_status("789")

        mock_parent.mod_table.setCellWidget.assert_called_once_with(0, 0, None)
        mock_parent.mod_table.setItem.assert_not_called()
        mock_parent.mod_table.takeItem.assert_not_called()
        assert "789" not in handlers._progress_widgets


class TestMarkModInstalledFull:
    """Tests for mark_mod_installed additional paths."""

    def test_mark_mod_installed_row_not_found(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """mark_mod_installed returns early when row is None (line 187)."""
        mock_parent.mod_table.rowCount.return_value = 0
        handlers._progress_widgets["123"] = MagicMock(spec=ProgressCellWidget)
        handlers.mark_mod_installed("123")
        mock_parent.mod_table.item.assert_not_called()  # setItem not called

    def test_mark_mod_installed_status_item_none(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """mark_mod_installed returns early when status_item is None (line 191)."""
        name_item = QTableWidgetItem("Mod name")
        name_item.setToolTip("Workshop ID: 123")
        mock_parent.mod_table.rowCount.return_value = 1
        mock_parent.mod_table.item.side_effect = lambda row, col: (
            name_item if col == 0 else None
        )
        handlers._progress_widgets["123"] = MagicMock(spec=ProgressCellWidget)
        handlers.mark_mod_installed("123")
        # Should not call setForeground or setText on status item
        mock_parent.installed_mods_tracker.add.assert_called_once_with("123")


class TestOnProgressError:
    """Tests for on_progress_error."""

    def test_on_progress_error_shows_message_box(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """on_progress_error calls _show_message_box with Critical icon (lines 218-224)."""
        with patch.object(handlers, "_finish_operation_ui"):
            handlers.on_progress_error("Network failure")
        mock_parent._show_message_box.assert_called_once_with(
            QMessageBox.Icon.Critical, "Error", "Download error: Network failure"
        )


class TestOnModFinished:
    """Tests for on_mod_finished fallback handler."""

    def test_on_mod_finished_updates_progress_and_restores(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """on_mod_finished updates to 100% and restores status (lines 235-240)."""
        widget = _make_widget_mock()
        handlers._progress_widgets["mod1"] = cast(ProgressCellWidget, widget)
        # _find_mod_row needs to find the row
        item = MagicMock(spec=QTableWidgetItem)
        item.toolTip.return_value = "Workshop ID: mod1"
        mock_parent.mod_table.rowCount.return_value = 1
        mock_parent.mod_table.item.side_effect = lambda row, col: (
            item if col == 0 else MagicMock(spec=QTableWidgetItem)
        )

        with patch.object(handlers, "restore_mod_status") as mock_restore:
            handlers.on_mod_finished("mod1")

        widget.update_progress.assert_called_once_with(100, "Completed", 0, 0)
        mock_restore.assert_called_once_with("mod1")

    def test_on_mod_finished_no_widget_updates(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """on_mod_finished handles mod_id not in _progress_widgets (line 237 check)."""
        # mod_id not in _progress_widgets, so update_mod_progress won't be called
        item = MagicMock(spec=QTableWidgetItem)
        item.toolTip.return_value = "Workshop ID: mod_unknown"
        mock_parent.mod_table.rowCount.return_value = 1
        mock_parent.mod_table.item.side_effect = lambda row, col: (
            item if col == 0 else MagicMock(spec=QTableWidgetItem)
        )

        with patch.object(handlers, "restore_mod_status") as mock_restore:
            handlers.on_mod_finished("mod_unknown")

        mock_restore.assert_called_once_with("mod_unknown")


class TestShowCompletionMessage:
    """Tests for show_completion_message."""

    def test_show_completion_message_success_with_mods(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """show_completion_message shows success dialog with installed mods (lines 283-299)."""
        mock_parent.installed_mods_tracker.as_list.return_value = ["mod1", "mod2"]
        mock_parent._current_mods = [
            {"mod_id": "mod1", "mod_name": "First Mod"},
            {"mod_id": "mod2", "mod_name": "Second Mod"},
        ]

        handlers.show_completion_message(True, "Success")
        mock_parent._show_message_box.assert_called()
        args = mock_parent._show_message_box.call_args[0]
        assert "Successfully installed/updated 2 mods" in args[2]

    def test_show_completion_message_success_no_mods(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """show_completion_message shows 'No Updates Needed' dialog (lines 274-281)."""
        mock_parent.installed_mods_tracker.as_list.return_value = []

        handlers.show_completion_message(True, "No updates")
        mock_parent._show_message_box.assert_called_once()
        args = mock_parent._show_message_box.call_args[0]
        assert args[1] == "No Updates Needed"
        assert "All server mods are already installed and up-to-date" in args[2]

    def test_show_completion_message_partial_failure(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """show_completion_message delegates to _show_partial_failure on failure (line 271)."""
        mock_parent.installed_mods_tracker.as_list.return_value = ["mod1"]
        mock_parent._current_mods = [{"mod_id": "mod1", "mod_name": "First Mod"}]

        with patch.object(handlers, "_show_partial_failure") as mock_partial:
            handlers.show_completion_message(False, "Download failed")
        mock_partial.assert_called_once_with(["mod1"], "Download failed")


class TestShowPartialFailure:
    """Tests for _show_partial_failure."""

    def test_show_partial_failure_with_mods(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """_show_partial_failure lists installed mods (lines 311-314)."""
        mock_parent._current_mods = [{"mod_id": "mod1", "mod_name": "First Mod"}]

        handlers._show_partial_failure(["mod1"], "Some error")
        mock_parent._show_message_box.assert_called_once()
        args = mock_parent._show_message_box.call_args[0]
        assert args[1] == "Update Partially Failed"

    def test_show_partial_failure_no_mods(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """_show_partial_failure shows 'None' when no mods installed (line 316)."""
        handlers._show_partial_failure([], "Some error")
        args = mock_parent._show_message_box.call_args[0]
        assert "<i>None</i>" in args[2]

    def test_show_partial_failure_empty_message(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """_show_partial_failure handles empty message (line 307)."""
        handlers._show_partial_failure([], "")
        args = mock_parent._show_message_box.call_args[0]
        assert "Unknown error occurred" in args[2]

    def test_show_partial_failure_mod_not_in_current_mods(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """_show_partial_failure falls back to 'Mod {id}' when mod not found (line 336)."""
        mock_parent._current_mods = [{"mod_id": "other", "mod_name": "Other Mod"}]
        handlers._show_partial_failure(["unknown_mod"], "Some error")
        args = mock_parent._show_message_box.call_args[0]
        assert "Mod unknown_mod" in args[2]


class TestFinishOperationUI:
    """Tests for _finish_operation_ui."""

    def test_finish_operation_ui_resets_ui_and_restores_statuses(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """_finish_operation_ui resets UI, restores statuses, emits signal."""
        mock_parent.progress_manager.reset_ui = MagicMock()
        handlers._progress_widgets["mod1"] = MagicMock(spec=ProgressCellWidget)

        with patch.object(handlers, "restore_all_mod_statuses"):
            handlers._finish_operation_ui()
        mock_parent.progress_manager.reset_ui.assert_called_once()
        mock_parent.mods_status_changed.emit.assert_called_once()

    def test_finish_operation_ui_resyncs_action_button(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """_finish_operation_ui always re-syncs the parent action button.

        Regression (doc 07 V2): without this unconditional emission, an
        operation whose post-refresh fails (or returns no data) leaves the
        button stuck on ``\u23f3 Preparing launch...`` (disabled).
        """
        mock_parent.progress_manager.reset_ui = MagicMock()

        with patch.object(handlers, "restore_all_mod_statuses"):
            handlers._finish_operation_ui()

        mock_parent.mods_status_changed.emit.assert_called_once()

        mock_parent.mods_status_changed.emit.assert_called_once()


class TestControllerUpdateFinished:
    """Tests for async_controller_update_finished."""

    def _make_result(self, **kwargs: Any) -> MagicMock:
        result = MagicMock(spec=ModOperationResult)
        result.success_count = kwargs.get("success_count", 0)
        result.fail_count = kwargs.get("fail_count", 0)
        result.succeeded_ids = kwargs.get("succeeded_ids", set())
        result.error_code = kwargs.get("error_code", 0)
        result.is_global_error = kwargs.get("is_global_error", False)
        return result

    def _run_async(self, coro: Awaitable[None]) -> None:
        """Run a coroutine to completion in a fresh event loop."""
        import asyncio

        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(coro)
        finally:
            loop.close()

    def test_controller_update_inconsistent_state(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """Logs error when success_count > 0 but succeeded_ids empty (lines 367-373)."""
        result = self._make_result(success_count=3, succeeded_ids=set())
        with (
            patch.object(handlers, "_finish_operation_ui"),
            patch(
                "gui.server_browser.server_mods_list_widget.progress_handlers.show_toast"
            ),
        ):
            self._run_async(handlers.async_controller_update_finished(result))

    def test_controller_update_global_error(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """Global error shows message box and finishes (lines 375-383)."""
        result = self._make_result(is_global_error=True, error_code=42)
        with (
            patch.object(handlers, "_finish_operation_ui"),
            patch(
                "gui.server_browser.server_mods_list_widget.progress_handlers.show_toast"
            ),
        ):
            self._run_async(handlers.async_controller_update_finished(result, ["mod1"]))
        mock_parent._show_message_box.assert_called_once()
        args = mock_parent._show_message_box.call_args[0]
        assert "mod operation aborted" in args[2].lower()

    def test_controller_update_succeeded_ids_added(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """Succeeding controller adds IDs to installed_mods_tracker and schedules refresh (delay)."""
        mock_parent._current_mod_ids = ["mod1", "mod2"]
        result = self._make_result(success_count=2, succeeded_ids={"mod1", "mod2"})

        with (
            patch.object(handlers, "_finish_operation_ui"),
            patch("PyQt6.QtCore.QTimer.singleShot") as mock_timer,
            patch(
                "gui.server_browser.server_mods_list_widget.progress_handlers.show_toast"
            ),
        ):
            self._run_async(
                handlers.async_controller_update_finished(result, ["mod1", "mod2"])
            )

        mock_parent.installed_mods_tracker.extend.assert_called_once_with(
            {"mod1", "mod2"}
        )
        # QTimer.singleShot should be called for delayed refresh
        call_args = mock_timer.call_args
        assert call_args[0][0] == 100
        callback = call_args[0][1]
        callback()
        mock_parent.request_invalidate.assert_called_once_with(
            reason="controller_update_finished"
        )
        mock_parent.request_refresh.assert_called_once_with(
            ["mod1", "mod2"],
            force_refresh=False,
            reason="controller_update_finished",
        )

    def test_controller_update_no_updates_message(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """Shows no-updates message when success and fail counts are 0 (lines 400-401)."""
        mock_parent._current_mod_ids = ["mod1"]
        result = self._make_result(success_count=0, fail_count=0, succeeded_ids=set())

        mock_parent._show_completion_message = (
            lambda s, m: handlers._show_completion_message_guarded(s, m)
        )

        with (
            patch.object(handlers, "_finish_operation_ui"),
            patch(
                "gui.server_browser.server_mods_list_widget.progress_handlers.show_toast"
            ),
        ):
            self._run_async(handlers.async_controller_update_finished(result, ["mod1"]))
        mock_parent._show_message_box.assert_called()
        args = mock_parent._show_message_box.call_args[0]
        assert args[1] == "No Updates Needed"

    def test_controller_update_no_current_mod_ids(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """Skips request_invalidate when _current_mod_ids is empty (line 393 check)."""
        mock_parent._current_mod_ids = None
        result = self._make_result(success_count=1, succeeded_ids={"mod1"})

        with (
            patch.object(handlers, "_finish_operation_ui"),
            patch(
                "gui.server_browser.server_mods_list_widget.progress_handlers.show_toast"
            ),
        ):
            self._run_async(handlers.async_controller_update_finished(result, ["mod1"]))
        mock_parent.installed_mods_tracker.extend.assert_called_once_with({"mod1"})
        mock_parent.request_invalidate.assert_not_called()

    def test_controller_update_partial_failure_reports_failure(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """A batch with successes and failures must not report full success."""
        mock_parent._current_mod_ids = ["mod1", "mod2"]
        result = self._make_result(
            success_count=1, fail_count=1, succeeded_ids={"mod1"}
        )
        with (
            patch.object(handlers, "_finish_operation_ui"),
            patch(
                "gui.server_browser.server_mods_list_widget.progress_handlers.show_toast"
            ),
        ):
            self._run_async(
                handlers.async_controller_update_finished(result, ["mod1", "mod2"])
            )
        mock_parent._show_completion_message.assert_called_once()
        assert mock_parent._show_completion_message.call_args[0][0] is False


class TestShowNoUpdatesMessage:
    """Tests for show_no_updates_message."""

    def test_show_no_updates_message(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """show_no_updates_message shows Information dialog (lines 430-436)."""
        handlers.show_no_updates_message()
        mock_parent._show_message_box.assert_called_once_with(
            QMessageBox.Icon.Information,
            "No Updates Needed",
            "All server mods are already installed and up-to-date.",
        )


class TestProgressRestoreRegression:
    """End-to-end regression tests on a real QTableWidget (Cause 4)."""

    def test_full_cycle_keeps_name_item_alive(self, qapp: QApplication) -> None:
        """setup + restore must never destroy the underlying name item."""
        table = QTableWidget(1, 2)
        name_item = QTableWidgetItem("Some mod")
        name_item.setToolTip("Workshop ID: 123")
        table.setItem(0, 0, name_item)
        table.setItem(0, 1, QTableWidgetItem("Installed"))

        parent = MagicMock()
        parent.mod_table = table
        handlers = ProgressHandlers(parent)

        created: list[ProgressCellWidget] = []

        def _make_progress_widget(_parent: object) -> ProgressCellWidget:
            """Build a real progress widget kept alive by the test."""
            widget = ProgressCellWidget(table)
            created.append(widget)
            return widget

        with patch(
            "gui.server_browser.server_mods_list_widget.progress_handlers."
            "ProgressCellWidget",
            side_effect=_make_progress_widget,
        ):
            assert handlers.setup_mod_progress("123") is True
            assert table.cellWidget(0, 0) is not None
            # The original item is still owned by the table, untouched.
            assert table.item(0, 0) is name_item

            # Must not raise "wrapped C/C++ object ... has been deleted".
            handlers.restore_mod_status("123")

        assert table.cellWidget(0, 0) is None
        restored_item = table.item(0, 0)
        assert restored_item is not None
        assert restored_item.text() == "Some mod"
        assert "123" not in handlers._progress_widgets


class TestGlobalProgressAggregation:
    """Tests for _update_global_progress edge branches."""

    def test_no_widgets_returns_early(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """Empty widget dict leaves the global bar untouched."""
        handlers._update_global_progress()
        mock_parent.progress_bar.setValue.assert_not_called()
        mock_parent.progress_bar.setVisible.assert_not_called()

    def test_global_progress_shows_bar_when_aggregate_exists(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """The global bar becomes visible once an aggregate is computed."""
        handlers._progress_widgets["active"] = _make_widget_mock()
        handlers._model.record("active", 50, "", 0, 0)
        handlers._update_global_progress()
        mock_parent.progress_bar.setVisible.assert_called_once_with(True)

    def test_completed_mods_count_toward_average(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """Finished mods contribute 100% even after widget removal."""
        handlers._progress_widgets["active"] = _make_widget_mock()
        handlers._model.record("active", 50, "", 0, 0)
        handlers._model.mark_completed("done")
        handlers._update_global_progress()
        # (50 + 100) / 2 = 75
        mock_parent.progress_bar.setValue.assert_called_once_with(75)

    def test_completed_mod_in_error_set_excluded(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """Errored mods are skipped in both active and completed states."""
        handlers._progress_widgets["active"] = _make_widget_mock()
        handlers._model.record("active", 40, "", 0, 0)
        handlers._model.record("active", -1, "Error", 0, 0)
        handlers._model.mark_completed("done_err")
        handlers._model.record("done_err", -1, "Error", 0, 0)
        handlers._update_global_progress()
        mock_parent.progress_bar.setRange.assert_not_called()

    def test_error_widget_skipped_but_counted(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """Error mods are excluded entirely: 80 / 1 = 80."""
        handlers._progress_widgets["ok"] = _make_widget_mock()
        handlers._progress_widgets["bad"] = _make_widget_mock()
        handlers._model.record("ok", 80, "", 0, 0)
        handlers._model.record("bad", -1, "Error", 0, 0)
        handlers._update_global_progress()
        mock_parent.progress_bar.setValue.assert_called_once_with(80)


class TestSetupProgressCompletedReset:
    def test_completed_mods_cleared_on_new_batch(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """A new batch with no active widgets resets the progress model."""
        handlers._model.mark_completed("old_done")
        # _find_mod_row returns None → early False after the clear
        mock_parent.mod_table.item.return_value = None
        handlers.setup_mod_progress("new_mod")
        assert handlers._model.get("old_done") is None


class TestFindModRowStoredId:
    def test_stored_user_role_id_matches(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """Item data (UserRole) match returns the row without tooltip."""
        item = QTableWidgetItem("Mod")
        from PyQt6.QtCore import Qt

        item.setData(int(Qt.ItemDataRole.UserRole), "target_id")
        mock_parent.mod_table.item.side_effect = lambda row, col: (
            item if col == 0 else MagicMock()
        )
        mock_parent.mod_table.rowCount.return_value = 1
        assert handlers._find_mod_row("target_id") == 0
        assert handlers._find_mod_row("other") is None


class TestShowCompletionMessageError:
    def test_show_completion_message_exception_still_finishes(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        """Exception in show_completion_message is logged; UI still finishes."""
        handlers.show_completion_message = MagicMock(  # type: ignore[method-assign]
            side_effect=RuntimeError("dialog gone")
        )
        with patch.object(handlers, "_finish_operation_ui") as finish:
            handlers._show_completion_message_guarded(True, "done")
        finish.assert_called_once()


class TestBuildCompletionMessage:
    """Direct tests for _build_completion_message branches."""

    def _result(self, **kwargs: Any) -> MagicMock:
        result = MagicMock(spec=ModOperationResult)
        result.success_count = kwargs.get("success_count", 0)
        result.fail_count = kwargs.get("fail_count", 0)
        result.error_code = kwargs.get("error_code", 0)
        result.is_global_error = kwargs.get("is_global_error", False)
        return result

    def test_mixed_result_with_requested(self, handlers: ProgressHandlers) -> None:
        result = self._result(success_count=2, fail_count=1)
        msg = handlers._build_completion_message(result, ["a", "b", "c"])
        assert "Completed: 2 mods installed" in msg
        assert "Failed: 1 mod" in msg
        assert "Requested: 3 mods" in msg

    def test_mixed_result_without_requested(self, handlers: ProgressHandlers) -> None:
        result = self._result(success_count=1, fail_count=2)
        msg = handlers._build_completion_message(result, [])
        assert "Requested" not in msg


class TestControllerUpdateToastBranches:
    """Toast level selection in async_controller_update_finished."""

    def _run_async(self, coro: Awaitable[None]) -> None:
        import asyncio

        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(coro)
        finally:
            loop.close()

    def _result(self, **kwargs: Any) -> MagicMock:
        result = MagicMock(spec=ModOperationResult)
        result.success_count = kwargs.get("success_count", 0)
        result.fail_count = kwargs.get("fail_count", 0)
        result.succeeded_ids = kwargs.get("succeeded_ids", set())
        result.error_code = kwargs.get("error_code", 0)
        result.is_global_error = kwargs.get("is_global_error", False)
        return result

    def test_all_failed_toast_error(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        mock_parent._current_mod_ids = []
        result = self._result(success_count=0, fail_count=3)
        with (
            patch.object(handlers, "_finish_operation_ui"),
            patch(
                "gui.server_browser.server_mods_list_widget.progress_handlers.show_toast"
            ) as toast,
        ):
            self._run_async(handlers.async_controller_update_finished(result, ["m1"]))
        toast.assert_called_once()
        assert "All 3 mods failed" in toast.call_args.args[0]

    def test_partial_failure_toast_warning(
        self, handlers: ProgressHandlers, mock_parent: MagicMock
    ) -> None:
        mock_parent._current_mod_ids = []
        result = self._result(success_count=2, fail_count=1, succeeded_ids={"m1"})
        with (
            patch.object(handlers, "_finish_operation_ui"),
            patch(
                "gui.server_browser.server_mods_list_widget.progress_handlers.show_toast"
            ) as toast,
        ):
            self._run_async(handlers.async_controller_update_finished(result, ["m1"]))
        toast.assert_called_once()
        assert "2 succeeded, 1 failed" in toast.call_args.args[0]
