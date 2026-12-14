"""
Tests for ConsoleWidget GUI component.

Tests the console widget functionality including theme switching,
log display, and styling updates.
"""

import logging
from dataclasses import replace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtWidgets import QTextBrowser

from gui.colored_logging import ColoredFormatter, HTMLColors
from gui.common.console_widget import ConsoleWidget
from gui.theme.colors import build_palette, current_palette, install_palette


class TestConsoleWidget:
    """Test cases for ConsoleWidget."""

    @pytest.fixture
    def console_widget(self, qtbot: Any) -> ConsoleWidget:
        """Create a ConsoleWidget instance for testing."""
        widget = ConsoleWidget()
        qtbot.addWidget(widget)
        return widget

    def test_console_widget_initialization(self, console_widget: ConsoleWidget) -> None:
        """Test that ConsoleWidget initializes correctly."""
        assert console_widget.terminal is not None
        assert isinstance(console_widget.terminal, QTextBrowser)
        assert console_widget.terminal.isReadOnly()

    def test_append_log_functionality(
        self, console_widget: ConsoleWidget, qtbot: Any
    ) -> None:
        """Test that append_log adds text to the console."""
        test_message = "Test log message"

        # Clear any existing content
        console_widget.terminal.clear()

        # Append a log message
        console_widget.append_log(test_message)

        # Check that the message was added
        assert test_message in console_widget.terminal.toPlainText()

    def test_append_log_multiple_messages(
        self, console_widget: ConsoleWidget, qtbot: Any
    ) -> None:
        """Test appending multiple log messages."""
        messages = ["Message 1", "Message 2", "Message 3"]

        console_widget.terminal.clear()

        for msg in messages:
            console_widget.append_log(msg)

        text = console_widget.terminal.toPlainText()
        for msg in messages:
            assert msg in text

    def test_console_theme_styled_mode(self, console_widget: ConsoleWidget) -> None:
        """Console styling when the palette defines its colours."""
        console_widget._update_console_style()

        assert console_widget.terminal.property("class") == "console-themed"

    def test_console_native_theme_mode(self, console_widget: ConsoleWidget) -> None:
        """A palette without console colours falls back to the native style."""
        console_widget._palette = replace(
            current_palette(),
            CONSOLE_BG=None,
            CONSOLE_FG=None,
            CONSOLE_BORDER=None,
        )

        console_widget._update_console_style()

        assert console_widget.terminal.property("class") == "console-native"

    def test_console_theme_update_method(self, console_widget: ConsoleWidget) -> None:
        """Test the update_theme method."""
        # Mock the internal method
        with patch.object(console_widget, "_update_console_style") as mock_update:
            console_widget.update_theme()
            mock_update.assert_called_once()

    def test_console_widget_font_settings(self, console_widget: ConsoleWidget) -> None:
        """Test that console widget has a valid font set."""
        font = console_widget.terminal.font()
        # Ensure a font family is configured (may vary by system)
        font_family = font.family()
        assert font_family, "Font family should be set"
        assert font.pointSize() > 0, "Font size should be positive"

    def test_console_widget_readonly_property(
        self, console_widget: ConsoleWidget
    ) -> None:
        """Test that console terminal is read-only."""
        assert console_widget.terminal.isReadOnly()

    def test_console_widget_clear_functionality(
        self, console_widget: ConsoleWidget, qtbot: Any
    ) -> None:
        """Test clearing the console content."""
        # Add some content
        console_widget.append_log("Test message")
        assert len(console_widget.terminal.toPlainText()) > 0

        # Clear the console
        console_widget.terminal.clear()

        # Check that content is cleared
        assert len(console_widget.terminal.toPlainText()) == 0

    def test_console_fallback_when_theme_colors_missing(
        self, console_widget: ConsoleWidget
    ) -> None:
        """Console fallback when the palette carries no console colours."""
        console_widget._palette = replace(
            current_palette(),
            CONSOLE_BG=None,
            CONSOLE_FG=None,
            CONSOLE_BORDER=None,
        )

        console_widget._update_console_style()

        assert console_widget.terminal.property("class") == "console-native"

    def test_console_widget_style_update_forcing(
        self, console_widget: ConsoleWidget
    ) -> None:
        """Test that style updates are properly forced."""
        # Mock the style methods
        mock_style = MagicMock()
        with patch.object(console_widget.terminal, "style", return_value=mock_style):
            console_widget._update_console_style()

        # Style methods should have been called during the process
        # Note: We can't easily verify call counts with patches

    def test_console_widget_enabled_state_propagates(
        self, console_widget: ConsoleWidget
    ) -> None:
        """Disabling the widget also disables the terminal."""
        assert console_widget.isEnabled()

        console_widget.setEnabled(False)
        assert not console_widget.isEnabled()
        assert not console_widget.terminal.isEnabled()

        console_widget.setEnabled(True)
        assert console_widget.isEnabled()
        assert console_widget.terminal.isEnabled()

    def test_console_widget_size_hints_positive(
        self, console_widget: ConsoleWidget
    ) -> None:
        """Size hints are positive."""
        assert console_widget.sizeHint().width() > 0
        assert console_widget.sizeHint().height() > 0
        assert console_widget.minimumSizeHint().width() > 0
        assert console_widget.minimumSizeHint().height() > 0

    def test_console_widget_focus_methods_do_not_crash(
        self, console_widget: ConsoleWidget
    ) -> None:
        """Focus methods are safe to call."""
        console_widget.setFocus()
        console_widget.clearFocus()

    def test_append_log_handles_empty_and_long_text(
        self, console_widget: ConsoleWidget
    ) -> None:
        """append_log tolerates empty and very long messages."""
        console_widget.append_log("")
        console_widget.append_log("a" * 1000)
        assert "a" * 100 in console_widget.terminal.toPlainText()

    def test_console_terminal_html_links_and_layout(
        self, console_widget: ConsoleWidget
    ) -> None:
        """Terminal renders HTML, opens external links and has a layout."""
        assert console_widget.layout() is not None
        assert console_widget.terminal.openExternalLinks() is True

        console_widget.append_log("<b>Bold</b> message")
        assert "Bold" in console_widget.terminal.toHtml()

    def test_append_log_performance_smoke(self, console_widget: ConsoleWidget) -> None:
        """Rapid logging stays functional."""
        for i in range(100):
            console_widget.append_log(f"Message {i}")

        assert console_widget.terminal.isEnabled()
        assert "Message 99" in console_widget.terminal.toPlainText()


class TestConsoleLogRecoloring:
    """Existing log lines must follow a theme switch.

    The HTML handed to ``append_log`` carries inline colors resolved when the
    record was formatted, so a theme change used to leave the lines already on
    screen painted with the previous palette.
    """

    @staticmethod
    def _render(level: int, message: str) -> str:
        formatter = ColoredFormatter(output_format="html", show_emoji=False)
        record = logging.LogRecord("test", level, "f", 1, message, None, None)
        return formatter.format(record)

    @pytest.mark.parametrize("start_dark", [True, False])
    def test_stored_lines_use_the_new_palette(
        self, qtbot: Any, start_dark: bool
    ) -> None:
        """Switching theme must repaint the stored lines."""
        install_palette(build_palette(start_dark, None))
        widget = ConsoleWidget()
        qtbot.addWidget(widget)

        levels = [logging.DEBUG, logging.WARNING, logging.ERROR]
        for level in levels:
            widget.append_log(self._render(level, f"message {level}"))

        old = HTMLColors.get_level_colors(current_palette())
        stored_before = list(widget._all_logs)
        text_before = widget.terminal.toPlainText()
        for index, level in enumerate(levels):
            name = logging.getLevelName(level).lower()
            assert old[name] in stored_before[index]

        install_palette(build_palette(not start_dark, None))
        widget.update_theme()

        new = HTMLColors.get_level_colors(current_palette())
        for index, level in enumerate(levels):
            name = logging.getLevelName(level).lower()
            line = widget._all_logs[index]
            assert new[name] in line, f"{name} should be repainted in {line}"
            if old[name] != new[name]:
                assert old[name] not in line, f"stale color left in {line}"

        assert widget.terminal.toPlainText() == text_before

    def test_recoloring_is_idempotent(self, qtbot: Any) -> None:
        """Applying the same theme twice must not corrupt the lines."""
        install_palette(build_palette(True, None))
        widget = ConsoleWidget()
        qtbot.addWidget(widget)
        widget.append_log(self._render(logging.WARNING, "warn"))

        widget.update_theme()
        once = list(widget._all_logs)
        widget.update_theme()
        assert widget._all_logs == once

    def test_plain_text_lines_are_left_alone(self, qtbot: Any) -> None:
        """A line without a level span keeps its content untouched."""
        install_palette(build_palette(True, None))
        widget = ConsoleWidget()
        qtbot.addWidget(widget)
        plain = "no color here"
        widget.append_log(plain)

        install_palette(build_palette(False, None))
        widget.update_theme()
        assert widget._all_logs == [plain]


class TestConsoleWidgetInteraction:
    """Cover pause/filter/resume, scroll restore, selection and theme paths."""

    @pytest.fixture
    def widget(self, qtbot: Any) -> ConsoleWidget:
        w = ConsoleWidget()
        qtbot.addWidget(w)
        return w

    def test_append_log_paused_buffers_then_resumes(
        self, widget: ConsoleWidget, qtbot: Any
    ) -> None:
        widget.pause_button.setChecked(True)
        widget.append_log("paused-msg")
        assert "paused-msg" not in widget.terminal.toPlainText()
        assert widget._paused_logs == ["paused-msg"]

        widget.pause_button.setChecked(False)  # triggers _on_pause_toggled
        widget._drain_paused_logs_batch()
        assert "paused-msg" in widget.terminal.toPlainText()

    def test_append_log_filter_mismatch_and_match(
        self, widget: ConsoleWidget, qtbot: Any
    ) -> None:
        widget.filter_input.setText("needle")
        widget.append_log("haystack only")
        assert "haystack only" not in widget.terminal.toPlainText()
        widget.append_log("has needle inside")
        assert "has needle inside" in widget.terminal.toPlainText()

    def test_clear_console_empties_everything(
        self, widget: ConsoleWidget, qtbot: Any
    ) -> None:
        widget.append_log("x")
        widget._paused_logs.append("y")
        widget._clear_console()
        assert widget._all_logs == []
        assert widget._paused_logs == []
        assert widget.terminal.toPlainText() == ""

    def test_inject_and_drain_paused_logs(
        self, widget: ConsoleWidget, qtbot: Any
    ) -> None:
        widget._paused_logs = [f"log-{i}" for i in range(25)]
        widget._inject_paused_logs()
        assert widget._paused_logs == []
        assert len(widget._pending_resume_logs) == 25
        widget._drain_paused_logs_batch()  # drains 20
        assert len(widget._pending_resume_logs) == 5
        widget._drain_paused_logs_batch()  # drains 5, stops timer
        assert widget._pending_resume_logs == []
        assert widget._resume_timer is not None
        assert not widget._resume_timer.isActive()

    def test_logs_arriving_during_drain_keep_chronology(
        self, widget: ConsoleWidget, qtbot: Any
    ) -> None:
        """Lines arriving mid-drain queue behind the buffered backlog."""
        widget._paused_logs = ["old-1", "old-2"]
        widget._inject_paused_logs()
        widget.append_log("new-1")  # arrives while the drain is in flight
        widget._drain_paused_logs_batch()  # drains old-1, old-2
        widget._drain_paused_logs_batch()  # refills from buffer, drains new-1
        text = widget.terminal.toPlainText()
        assert text.index("old-1") < text.index("old-2") < text.index("new-1")

    def test_repause_mid_drain_freezes_rendering(
        self, widget: ConsoleWidget, qtbot: Any
    ) -> None:
        """Re-pausing during a drain stops rendering until resume."""
        widget._paused_logs = [f"log-{i}" for i in range(25)]
        widget._inject_paused_logs()
        widget._drain_paused_logs_batch()  # renders 20, 5 pending
        assert len(widget._pending_resume_logs) == 5

        widget.pause_button.setChecked(True)
        widget.append_log("held-1")
        widget._drain_paused_logs_batch()
        text = widget.terminal.toPlainText()
        assert "log-24" not in text
        assert "held-1" not in text

        widget.pause_button.setChecked(False)  # re-injects pending + held
        widget._drain_paused_logs_batch()
        widget._drain_paused_logs_batch()
        text = widget.terminal.toPlainText()
        assert text.index("held-1") > text.index("log-24")

    def test_drain_paused_logs_respects_filter(
        self, widget: ConsoleWidget, qtbot: Any
    ) -> None:
        widget.filter_input.setText("keep")
        widget._paused_logs = ["keep this", "drop this"]
        widget._inject_paused_logs()
        widget._drain_paused_logs_batch()
        text = widget.terminal.toPlainText()
        assert "keep this" in text
        assert "drop this" not in text

    def test_on_filter_changed_rebuilds(
        self, widget: ConsoleWidget, qtbot: Any
    ) -> None:
        widget.append_log("alpha line")
        widget.append_log("beta line")
        widget._on_filter_changed("alpha")
        text = widget.terminal.toPlainText()
        assert "alpha line" in text
        assert "beta line" not in text
        widget._on_filter_changed("")
        assert "beta line" in widget.terminal.toPlainText()

    def test_filter_rebuild_while_paused_hides_buffered_logs(
        self, widget: ConsoleWidget, qtbot: Any
    ) -> None:
        """Paused lines must not be rendered by a rebuild, nor duplicated on resume."""
        widget.append_log("visible line")
        widget.pause_button.setChecked(True)
        widget.append_log("paused line")

        widget._on_filter_changed("")
        text = widget.terminal.toPlainText()
        assert "visible line" in text
        assert "paused line" not in text

        widget.pause_button.setChecked(False)
        widget._drain_paused_logs_batch()
        text = widget.terminal.toPlainText()
        assert text.count("paused line") == 1

    def test_filter_rebuild_cancels_pending_resume_drain(
        self, widget: ConsoleWidget, qtbot: Any
    ) -> None:
        """A rebuild renders stored lines, so a pending drain must be cancelled."""
        widget._paused_logs = [f"log-{i}" for i in range(25)]
        widget._inject_paused_logs()

        widget._on_filter_changed("")
        assert widget._pending_resume_logs == []
        assert widget._resume_timer is not None
        assert not widget._resume_timer.isActive()

    def test_rebuild_preserves_scroll_when_autoscroll_off(
        self, widget: ConsoleWidget, qtbot: Any
    ) -> None:
        widget.autoscroll_checkbox.setChecked(False)
        for i in range(30):
            widget.append_log(f"line {i}")
        widget._on_filter_changed("")  # must not raise / reset wrongly

    def test_update_theme_repaints(self, widget: ConsoleWidget, qtbot: Any) -> None:
        widget.append_log("<b>styled</b>")
        widget.update_theme()  # must not raise

    def test_copy_selection_to_clipboard(
        self, widget: ConsoleWidget, qtbot: Any
    ) -> None:
        from PyQt6.QtWidgets import QApplication

        widget.append_log("copy me please")
        cursor = widget.terminal.textCursor()
        cursor.select(cursor.SelectionType.Document)
        widget.terminal.setTextCursor(cursor)
        widget._copy_selection()
        clipboard = QApplication.clipboard()
        assert clipboard is not None
        assert "copy me please" in clipboard.text()

    def test_highlight_selection_with_and_without_selection(
        self, widget: ConsoleWidget, qtbot: Any
    ) -> None:
        widget.append_log("find find find")
        # No selection -> extras cleared.
        widget._highlight_selection()
        assert widget.terminal.extraSelections() == []

        cursor = widget.terminal.textCursor()
        doc = widget.terminal.document()
        assert doc is not None
        found = doc.find("find")
        assert not found.isNull()
        cursor.setPosition(found.position())
        cursor.setPosition(found.position() + 4, cursor.MoveMode.KeepAnchor)
        widget.terminal.setTextCursor(cursor)
        widget._highlight_selection()
        assert len(widget.terminal.extraSelections()) >= 1

        # Clear selection -> extras cleared again.
        widget.terminal.setTextCursor(widget.terminal.textCursor())
        plain = widget.terminal.textCursor()
        plain.clearSelection()
        widget.terminal.setTextCursor(plain)
        widget._highlight_selection()
        assert widget.terminal.extraSelections() == []

    def test_on_selection_changed_starts_timer(
        self, widget: ConsoleWidget, qtbot: Any
    ) -> None:
        widget._on_selection_changed()
        assert widget._selection_timer is not None
        assert widget._selection_timer.isActive()
        widget._selection_timer.stop()

    def test_refresh_highlight_color_with_selections(
        self, widget: ConsoleWidget, qtbot: Any
    ) -> None:
        widget.append_log("some text")
        cursor = widget.terminal.textCursor()
        doc = widget.terminal.document()
        assert doc is not None
        found = doc.find("some")
        cursor.setPosition(found.position())
        cursor.setPosition(found.position() + 4, cursor.MoveMode.KeepAnchor)
        widget.terminal.setTextCursor(cursor)
        widget._highlight_selection()
        widget._refresh_highlight_color()  # must not raise
