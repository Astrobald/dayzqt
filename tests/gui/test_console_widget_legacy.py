"""
Tests for console_widget module.

Tests ConsoleWidget class for application log display.
"""

from typing import Any

import pytest

from gui.common.console_widget import ConsoleWidget


class TestConsoleWidget:
    """Tests for ConsoleWidget class."""

    @pytest.fixture
    def widget(self, qapp: Any) -> ConsoleWidget:
        """Create ConsoleWidget instance."""
        return ConsoleWidget()

    def test_initialization(self, widget: ConsoleWidget) -> None:
        """Test widget initialization."""
        assert widget is not None
        assert hasattr(widget, "terminal")

    def test_terminal_is_readonly(self, widget: ConsoleWidget) -> None:
        """Test that terminal is read-only."""
        assert widget.terminal.isReadOnly() is True

    def test_terminal_supports_external_links(self, widget: ConsoleWidget) -> None:
        """Test that terminal supports external links."""
        assert widget.terminal.openExternalLinks() is True

    def test_append_log(self, widget: ConsoleWidget) -> None:
        """Test appending log messages."""
        test_message = "<span style='color: green;'>Test log message</span>"
        widget.append_log(test_message)
        # Verify message was appended
        content = widget.terminal.toPlainText()
        assert "Test log message" in content

    def test_append_log_html_formatting(self, widget: ConsoleWidget) -> None:
        """Test appending HTML formatted logs."""
        html_message = "<b>Bold</b> <i>Italic</i> <span color='red'>Red</span>"
        widget.append_log(html_message)
        # The message should be in the terminal
        content = widget.terminal.toHtml()
        assert "Bold" in content

    def test_update_theme(self, widget: ConsoleWidget) -> None:
        """Test theme update."""
        # Should not crash
        widget.update_theme()

    def test_console_has_layout(self, widget: ConsoleWidget) -> None:
        """Test that widget has a layout."""
        layout = widget.layout()
        assert layout is not None
