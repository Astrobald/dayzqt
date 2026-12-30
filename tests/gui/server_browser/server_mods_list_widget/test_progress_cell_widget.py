"""Tests for ProgressCellWidget."""

from __future__ import annotations

import pytest
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication

from gui.server_browser.server_mods_list_widget.progress_cell_widget import (
    ProgressCellWidget,
    format_size,
)
from gui.theme.colors import action_button_color, current_palette


@pytest.fixture
def widget(qapp: QApplication) -> ProgressCellWidget:
    """Create a ProgressCellWidget instance."""
    return ProgressCellWidget()


class TestFormatSize:
    """Tests for the format_size helper."""

    @pytest.mark.parametrize(
        "size_bytes, expected",
        [
            (0, "0 B"),
            (512, "512 B"),
            (1023, "1023 B"),
            (1024, "1.0 KB"),
            (1536, "1.5 KB"),
            (1048576, "1.0 MB"),
            (14185518, "13.5 MB"),
            (763818054, "728.4 MB"),
            (1073741824, "1.0 GB"),
        ],
    )
    def test_format_size(self, size_bytes: int, expected: str) -> None:
        """Size formatting produces human-readable strings."""
        assert format_size(size_bytes) == expected


class TestProgressCellWidget:
    """Tests for ProgressCellWidget."""

    def test_init_default_state(self, widget: ProgressCellWidget) -> None:
        """Widget initializes with default state."""
        assert widget.progress_bar.value() == 0
        assert widget.progress_bar.maximum() == 100
        assert widget.progress_bar.minimum() == 0
        assert widget.progress_bar.text() == "0%"

    def test_init_height(self, widget: ProgressCellWidget) -> None:
        """Widget has fixed height of 20px."""
        assert widget.progress_bar.minimumHeight() == 20
        assert widget.progress_bar.maximumHeight() == 20

    def test_update_progress_percentage_only(self, widget: ProgressCellWidget) -> None:
        """update_progress displays percentage when no size info."""
        widget.update_progress(75)
        assert widget.progress_bar.value() == 75
        assert widget.progress_bar.text() == "75%"

    def test_update_progress_with_size_info(self, widget: ProgressCellWidget) -> None:
        """update_progress displays percentage and size when size info provided."""
        widget.update_progress(45, current_size=7430000, total_size=14185518)
        assert widget.progress_bar.value() == 45
        assert "45%" in widget.progress_bar.text()
        assert "MB" in widget.progress_bar.text()

    def test_update_progress_with_message(self, widget: ProgressCellWidget) -> None:
        """update_progress uses message when provided."""
        widget.update_progress(50, message="Downloading...")
        assert widget.progress_bar.value() == 50
        assert widget.progress_bar.text() == "Downloading..."

    def test_update_progress_message_overrides_size(
        self, widget: ProgressCellWidget
    ) -> None:
        """Message takes priority over size info in format."""
        widget.update_progress(
            80, message="Validating...", current_size=100, total_size=200
        )
        assert widget.progress_bar.text() == "Validating..."

    def test_set_indeterminate(self, widget: ProgressCellWidget) -> None:
        """set_indeterminate switches to indeterminate mode."""
        widget.set_indeterminate("Starting...")
        assert widget.progress_bar.maximum() == 0

    def test_set_determinate(self, widget: ProgressCellWidget) -> None:
        """set_determinate switches to determinate mode."""
        widget.set_indeterminate("Starting...")
        widget.set_determinate(100)
        assert widget.progress_bar.maximum() == 100
        assert widget.progress_bar.value() == 0

    def test_set_determinate_custom_maximum(self, widget: ProgressCellWidget) -> None:
        """set_determinate accepts custom maximum."""
        widget.set_determinate(50)
        assert widget.progress_bar.maximum() == 50

    def test_reset(self, widget: ProgressCellWidget) -> None:
        """reset restores initial state."""
        widget.update_progress(85, message="Done")
        widget.reset()
        assert widget.progress_bar.value() == 0
        assert widget.progress_bar.maximum() == 100
        assert widget.progress_bar.text() == "0%"

    def test_update_progress_after_reset(self, widget: ProgressCellWidget) -> None:
        """Progress can be updated after reset."""
        widget.update_progress(50)
        widget.reset()
        widget.update_progress(75)
        assert widget.progress_bar.value() == 75
        assert widget.progress_bar.text() == "75%"

    def test_error_state_shows_message(self, widget: ProgressCellWidget) -> None:
        """Negative percentage renders an error state with message."""
        widget.update_progress(-1, "Integrity Error")
        assert widget.progress_bar.value() == 0
        assert "Error: Integrity Error" in widget.progress_bar.text()

    def test_refresh_colors_restores_primary(self, widget: ProgressCellWidget) -> None:
        """refresh_colors re-applies the theme fill on a normal bar."""
        palette = widget.progress_bar.palette()
        palette.setColor(QPalette.ColorRole.Highlight, QColor("#123456"))
        widget.progress_bar.setPalette(palette)
        widget.refresh_colors()
        highlight = widget.progress_bar.palette().color(QPalette.ColorRole.Highlight)
        assert highlight.name() == QColor(action_button_color()).name()

    def test_refresh_colors_preserves_error_state(
        self, widget: ProgressCellWidget
    ) -> None:
        """refresh_colors keeps the error fill while the error is active."""
        widget.update_progress(-1, "Integrity Error")
        widget.refresh_colors()
        highlight = widget.progress_bar.palette().color(QPalette.ColorRole.Highlight)
        assert highlight.name() == QColor(current_palette().TEXT_COLOR_RED).name()
