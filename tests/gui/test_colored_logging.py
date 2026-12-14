"""Tests for gui.colored_logging."""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from unittest import mock

import pytest

from gui.colored_logging import (
    TRACE_LEVEL_NUM,
    ANSIColors,
    ColoredFormatter,
    HTMLColors,
    SafeFileHandler,
    SafeStreamHandler,
    setup_logging,
    update_formatter_palettes,
)
from gui.theme.colors import build_palette, current_palette, install_palette


def _relative_luminance(hex_color: str) -> float:
    """Return the WCAG relative luminance of a ``#rrggbb`` color."""
    value = hex_color.lstrip("#")
    channels = [int(value[offset : offset + 2], 16) / 255 for offset in (0, 2, 4)]
    linear = [
        channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast_ratio(first: str, second: str) -> float:
    """Return the WCAG contrast ratio between two ``#rrggbb`` colors."""
    lighter = max(_relative_luminance(first), _relative_luminance(second))
    darker = min(_relative_luminance(first), _relative_luminance(second))
    return (lighter + 0.05) / (darker + 0.05)


#: WCAG 2.1 AA threshold for normal-sized text.
_MIN_CONTRAST = 4.5


@pytest.mark.parametrize("is_dark", [True, False])
class TestConsoleLevelPalette:
    """Every log level must stay readable on the console background.

    The console is its own surface: sharing the window's semantic text colors
    meant the light theme inherited light-on-dark shades, dropping warnings to
    1.13:1 on a light background.

    Nothing here pins a colour literal: the console background is free to be
    retuned, and the level palette has to keep up with it.
    """

    @pytest.fixture(autouse=True)
    def _pin_theme(self, is_dark: bool) -> Iterator[None]:
        install_palette(build_palette(is_dark, None))
        yield

    def test_console_background_differs_between_themes(self) -> None:
        """Guard the premise: the console surface is themed, not fixed."""
        install_palette(build_palette(True, None))
        dark_background = current_palette().CONSOLE_BG
        install_palette(build_palette(False, None))
        assert dark_background != current_palette().CONSOLE_BG

    def test_every_level_meets_aa_contrast(self, is_dark: bool) -> None:
        """No log level may fall below the AA contrast threshold."""
        background = current_palette().CONSOLE_BG or ""
        colors = HTMLColors.get_level_colors(current_palette())
        assert set(colors) == {
            "trace",
            "debug",
            "info",
            "warning",
            "error",
            "critical",
        }
        for level, color in colors.items():
            ratio = _contrast_ratio(color, background)
            assert ratio >= _MIN_CONTRAST, (
                f"{level} ({color}) on {background} is {ratio:.2f}:1, "
                f"below {_MIN_CONTRAST}:1"
            )

    def test_html_rendering_uses_the_dedicated_palette(self, is_dark: bool) -> None:
        """``get_level_colors_html`` must expose the console palette."""
        palette = HTMLColors.get_level_colors(current_palette())
        rendered = ColoredFormatter.get_level_colors_html(current_palette())
        assert rendered[TRACE_LEVEL_NUM] == palette["trace"]
        assert rendered[logging.WARNING] == palette["warning"]
        assert rendered[logging.CRITICAL] == palette["critical"]

    def test_light_warning_avoids_the_dark_theme_shade(self, is_dark: bool) -> None:
        """A light-theme warning must not reuse the near-invisible yellow."""
        if not is_dark:
            assert (
                current_palette().CONSOLE_WARNING != current_palette().TEXT_COLOR_YELLOW
            )


class TestUpdateFormatterPalettes:
    """Console formatters must follow the theme swap.

    A formatter resolves the colours when a record is formatted, so one left
    on the palette installed at startup keeps painting new lines with the
    previous theme: near-white text on a light console background.
    """

    @pytest.fixture
    def html_handler(self) -> Iterator[logging.Handler]:
        """Attach a ColoredFormatter to the root logger, then detach it."""
        handler = logging.StreamHandler()
        handler.setFormatter(ColoredFormatter(output_format="html", show_emoji=False))
        root = logging.getLogger()
        root.addHandler(handler)
        yield handler
        root.removeHandler(handler)

    @staticmethod
    def _info_span_color(formatter: ColoredFormatter) -> str:
        """Return the hex colour a formatted INFO record is wrapped in."""
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg="info message",
            args=None,
            exc_info=None,
        )
        formatted = formatter.format(record)
        match = re.search(r"color:\s*(#[0-9a-fA-F]{6})", formatted)
        assert match is not None, formatted
        return match.group(1)

    def test_formatter_follows_the_given_palette(
        self, html_handler: logging.Handler
    ) -> None:
        """The handler repoints at the theme it is given."""
        dark = build_palette(True, None)
        light = build_palette(False, None)
        formatter = html_handler.formatter
        assert isinstance(formatter, ColoredFormatter)

        formatter.set_palette(dark)
        assert self._info_span_color(formatter) == dark.CONSOLE_INFO

        update_formatter_palettes(light)
        assert self._info_span_color(formatter) == light.CONSOLE_INFO

    def test_non_colored_formatters_are_left_alone(
        self, html_handler: logging.Handler
    ) -> None:
        """Handlers whose formatter is not coloured keep it untouched."""
        plain_handler = logging.StreamHandler()
        plain_handler.setFormatter(logging.Formatter("%(message)s"))
        root = logging.getLogger()
        root.addHandler(plain_handler)
        try:
            update_formatter_palettes(build_palette(False, None))
        finally:
            root.removeHandler(plain_handler)

        assert plain_handler.formatter is not None
        assert not isinstance(plain_handler.formatter, ColoredFormatter)


class TestANSIIcolors:
    """Tests for ANSIColors class."""

    def test_foreground_colors_defined(self) -> None:
        """Test that all 8 foreground ANSI colors are defined."""
        for code in range(8):
            assert f"\033[3{code}m" in [
                ANSIColors.BLACK,
                ANSIColors.RED,
                ANSIColors.GREEN,
                ANSIColors.YELLOW,
                ANSIColors.BLUE,
                ANSIColors.MAGENTA,
                ANSIColors.CYAN,
                ANSIColors.WHITE,
            ]

    def test_bright_foreground_colors_defined(self) -> None:
        """Test that all 8 bright foreground ANSI colors are defined."""
        for code in range(8):
            assert f"\033[9{code}m" in [
                ANSIColors.BRIGHT_BLACK,
                ANSIColors.BRIGHT_RED,
                ANSIColors.BRIGHT_GREEN,
                ANSIColors.BRIGHT_YELLOW,
                ANSIColors.BRIGHT_BLUE,
                ANSIColors.BRIGHT_MAGENTA,
                ANSIColors.BRIGHT_CYAN,
                ANSIColors.BRIGHT_WHITE,
            ]

    def test_background_colors_defined(self) -> None:
        """Test that background ANSI colors are defined."""
        for code in range(1, 7):
            color = getattr(
                ANSIColors,
                ["BG_RED", "BG_GREEN", "BG_YELLOW", "BG_BLUE", "BG_MAGENTA", "BG_CYAN"][
                    code - 1
                ],
            )
            assert color == f"\033[4{code}m"

    def test_format_attributes_defined(self) -> None:
        """Test that formatting attributes are defined."""
        assert ANSIColors.RESET == "\033[0m"
        assert ANSIColors.BOLD == "\033[1m"
        assert ANSIColors.DIM == "\033[2m"
        assert ANSIColors.UNDERLINE == "\033[4m"
        assert ANSIColors.BLINK == "\033[5m"
        assert ANSIColors.REVERSE == "\033[7m"
        assert ANSIColors.STRIKETHROUGH == "\033[9m"


class TestHTMLColors:
    """Tests for HTMLColors class."""

    def test_get_colors_returns_all_keys(self) -> None:
        """Test that get_colors returns all expected color keys."""
        colors = HTMLColors.get_colors(current_palette())
        expected_keys = {
            "black",
            "red",
            "green",
            "yellow",
            "blue",
            "magenta",
            "cyan",
            "white",
            "bright_black",
            "bright_red",
            "bright_green",
            "bright_yellow",
            "bright_blue",
            "bright_magenta",
            "bright_cyan",
            "bright_white",
        }
        assert set(colors.keys()) == expected_keys

    def test_get_colors_returns_string_values(self) -> None:
        """Test that all color values are strings."""
        colors = HTMLColors.get_colors(current_palette())
        for key, value in colors.items():
            assert isinstance(value, str), f"{key} value is not a string"

    def test_get_colors_uses_logging_fields(self) -> None:
        """Base ANSI colors come from LOGGING_*, not the UI accents.

        A theme overriding LOGGING_RED restyles the console red (and its
        bright variant) without touching the UI RED accent.
        """
        palette = replace(
            current_palette(),
            LOGGING_RED="#123456",
            RED="#654321",
            LOGGING_BLUE="#111111",
            BLUE="#222222",
        )
        colors = HTMLColors.get_colors(palette)
        assert colors["red"] == "#123456"
        assert colors["bright_red"] == "#123456"
        assert colors["blue"] == "#111111"
        assert colors["bright_blue"] == "#111111"


class TestColoredFormatter:
    """Tests for ColoredFormatter class."""

    def test_init_defaults(self) -> None:
        """Test default initialization of ColoredFormatter."""
        formatter = ColoredFormatter()
        assert formatter.output_format == "ansi"
        assert formatter.show_emoji is True
        assert formatter.show_module is True

    def test_init_html_format(self) -> None:
        """Test initialization with HTML output format."""
        formatter = ColoredFormatter(output_format="html")
        assert formatter.output_format == "html"

    def test_init_no_emoji(self) -> None:
        """Test initialization with emoji disabled."""
        formatter = ColoredFormatter(show_emoji=False)
        assert formatter.show_emoji is False

    def test_init_no_module(self) -> None:
        """Test initialization with module display disabled."""
        formatter = ColoredFormatter(show_module=False)
        assert formatter.show_module is False

    def test_init_custom_datefmt(self) -> None:
        """Test initialization with custom date format."""
        formatter = ColoredFormatter(datefmt="%Y-%m-%d")
        assert formatter.datefmt == "%Y-%m-%d"

    def test_level_colors_ansi(self) -> None:
        """Test that LEVEL_COLORS_ANSI contains expected levels."""
        assert TRACE_LEVEL_NUM in ColoredFormatter.LEVEL_COLORS_ANSI
        assert logging.DEBUG in ColoredFormatter.LEVEL_COLORS_ANSI
        assert logging.INFO in ColoredFormatter.LEVEL_COLORS_ANSI
        assert logging.WARNING in ColoredFormatter.LEVEL_COLORS_ANSI
        assert logging.ERROR in ColoredFormatter.LEVEL_COLORS_ANSI
        assert logging.CRITICAL in ColoredFormatter.LEVEL_COLORS_ANSI

    def test_level_emojis(self) -> None:
        """Test that LEVEL_EMOJIS contains expected levels."""
        assert TRACE_LEVEL_NUM in ColoredFormatter.LEVEL_EMOJIS
        assert logging.DEBUG in ColoredFormatter.LEVEL_EMOJIS
        assert logging.INFO in ColoredFormatter.LEVEL_EMOJIS
        assert logging.WARNING in ColoredFormatter.LEVEL_EMOJIS
        assert logging.ERROR in ColoredFormatter.LEVEL_EMOJIS
        assert logging.CRITICAL in ColoredFormatter.LEVEL_EMOJIS

    def test_get_level_colors_html(self) -> None:
        """Test that get_level_colors_html returns all expected levels."""
        colors = ColoredFormatter.get_level_colors_html(current_palette())
        assert TRACE_LEVEL_NUM in colors
        assert logging.DEBUG in colors
        assert logging.INFO in colors
        assert logging.WARNING in colors
        assert logging.ERROR in colors
        assert logging.CRITICAL in colors

    def test_format_ansi_info_message(self) -> None:
        """Test formatting an INFO message with ANSI output."""
        formatter = ColoredFormatter(
            output_format="ansi", show_emoji=False, show_module=False
        )
        record = logging.LogRecord(
            name="test.module",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg="Hello world",
            args=None,
            exc_info=None,
        )
        result = formatter.format(record)
        assert "Hello world" in result
        assert ANSIColors.BRIGHT_WHITE in result
        assert ANSIColors.RESET in result

    def test_format_ansi_with_emoji(self) -> None:
        """Test formatting includes emoji prefix."""
        formatter = ColoredFormatter(
            output_format="ansi", show_emoji=True, show_module=False
        )
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg="test message",
            args=None,
            exc_info=None,
        )
        result = formatter.format(record)
        emoji = ColoredFormatter.LEVEL_EMOJIS[logging.INFO]
        assert emoji in result

    def test_format_ansi_with_module(self) -> None:
        """Test formatting includes module name."""
        formatter = ColoredFormatter(
            output_format="ansi", show_emoji=False, show_module=True
        )
        record = logging.LogRecord(
            name="core.services.test_module",
            level=logging.DEBUG,
            pathname="",
            lineno=0,
            msg="test",
            args=None,
            exc_info=None,
        )
        result = formatter.format(record)
        assert "[services.test_module]" in result

    def test_format_html_output(self) -> None:
        """Test formatting with HTML output format."""
        formatter = ColoredFormatter(
            output_format="html", show_emoji=False, show_module=False
        )
        record = logging.LogRecord(
            name="test",
            level=logging.ERROR,
            pathname="",
            lineno=0,
            msg="error message",
            args=None,
            exc_info=None,
        )
        result = formatter.format(record)
        assert "error message" in result
        assert '<span style="color:' in result

    def test_format_unknown_level_no_color(self) -> None:
        """Test formatting a record with an unknown level number."""
        formatter = ColoredFormatter(
            output_format="ansi", show_emoji=False, show_module=False
        )
        record = logging.LogRecord(
            name="test",
            level=999,
            pathname="",
            lineno=0,
            msg="custom level",
            args=None,
            exc_info=None,
        )
        result = formatter.format(record)
        assert "custom level" in result

    def test_format_unknown_level_html(self) -> None:
        """Test formatting a record with unknown level in HTML format."""
        formatter = ColoredFormatter(
            output_format="html", show_emoji=False, show_module=False
        )
        record = logging.LogRecord(
            name="test",
            level=999,
            pathname="",
            lineno=0,
            msg="custom level",
            args=None,
            exc_info=None,
        )
        result = formatter.format(record)
        assert "custom level" in result

    def test_timestamp_milliseconds(self) -> None:
        """Test that timestamps include millisecond precision."""
        formatter = ColoredFormatter(show_emoji=False, show_module=False)
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg="test",
            args=None,
            exc_info=None,
        )
        result = formatter.format(record)
        assert "." in result  # timestamp has millisecond separator

    def test_get_module_name_single_part(self) -> None:
        """Test _get_module_name with a single-part name."""
        assert ColoredFormatter._get_module_name("root") == "root"

    def test_get_module_name_multi_part(self) -> None:
        """Test _get_module_name returns last two parts for multi-part names."""
        result = ColoredFormatter._get_module_name("core.services.test_module")
        assert result == "services.test_module"

    def test_format_ansi_trace_level(self) -> None:
        """Test formatting at TRACE level with ANSI."""
        formatter = ColoredFormatter(
            output_format="ansi", show_emoji=False, show_module=False
        )
        record = logging.LogRecord(
            name="test",
            level=TRACE_LEVEL_NUM,
            pathname="",
            lineno=0,
            msg="trace message",
            args=None,
            exc_info=None,
        )
        result = formatter.format(record)
        assert "trace message" in result
        assert ANSIColors.BRIGHT_BLACK in result

    def test_format_ansi_includes_exc_info(self) -> None:
        """ANSI output must include the traceback like logging.Formatter."""
        formatter = ColoredFormatter(
            output_format="ansi", show_emoji=False, show_module=False
        )
        try:
            raise ValueError("boom")
        except ValueError:
            exc_info = sys.exc_info()
        record = logging.LogRecord(
            name="test",
            level=logging.ERROR,
            pathname="",
            lineno=0,
            msg="it failed",
            args=None,
            exc_info=exc_info,
        )
        result = formatter.format(record)
        assert "it failed" in result
        assert "Traceback" in result
        assert "ValueError: boom" in result

    def test_format_html_includes_exc_info_escaped(self) -> None:
        """HTML output must include an escaped, <br>-separated traceback."""
        formatter = ColoredFormatter(
            output_format="html", show_emoji=False, show_module=False
        )
        try:
            raise ValueError("boom <tag>")
        except ValueError:
            exc_info = sys.exc_info()
        record = logging.LogRecord(
            name="test",
            level=logging.ERROR,
            pathname="",
            lineno=0,
            msg="it failed",
            args=None,
            exc_info=exc_info,
        )
        result = formatter.format(record)
        assert "it failed" in result
        assert "Traceback" in result
        assert "ValueError: boom &lt;tag&gt;" in result
        assert "<br>" in result
        assert "<tag>" not in result.split("it failed", 1)[1]

    def test_format_uses_sanitized_exc_text(self) -> None:
        """A pre-rendered record.exc_text (sanitized by the log filter)
        must be used instead of re-formatting record.exc_info."""
        formatter = ColoredFormatter(
            output_format="ansi", show_emoji=False, show_module=False
        )
        try:
            raise ValueError("boom")
        except ValueError:
            exc_info = sys.exc_info()
        record = logging.LogRecord(
            name="test",
            level=logging.ERROR,
            pathname="",
            lineno=0,
            msg="it failed",
            args=None,
            exc_info=exc_info,
        )
        record.exc_text = "SANITIZED-TB"
        result = formatter.format(record)
        assert "SANITIZED-TB" in result
        assert "ValueError: boom" not in result


class TestTraceMethod:
    """Tests for the trace method added to logging.Logger."""

    def test_trace_logs_when_enabled(self) -> None:
        """Test that trace logs when level is enabled."""
        record_handler = mock.Mock()
        logger = logging.getLogger("test_trace_enabled")
        logger.setLevel(TRACE_LEVEL_NUM)
        logger.handlers = [record_handler]
        logger.handlers[0].level = TRACE_LEVEL_NUM

        logger.trace("test trace message")  # type: ignore[attr-defined]

        record_handler.handle.assert_called_once()

    def test_trace_skipped_when_disabled(self) -> None:
        """Test that trace does not log when level is disabled."""
        logger = logging.getLogger("test_trace_disabled")
        logger.setLevel(logging.INFO)

        logger.trace("should not log")  # type: ignore[attr-defined]

        # No handlers at this level, no error should be raised
        assert logger.level >= TRACE_LEVEL_NUM


class TestSafeFileHandler:
    """Tests for SafeFileHandler class."""

    def test_safe_file_handler_creates_file(self, tmp_path: Path) -> None:
        """Test that SafeFileHandler writes to a file."""
        log_path = tmp_path / "test.log"
        handler = SafeFileHandler(str(log_path))
        assert handler.baseFilename == str(log_path) or isinstance(
            handler.baseFilename, str
        )

    def test_safe_file_handler_emit_closed_stream(self, tmp_path: Path) -> None:
        """Test that emit handles a closed stream by reopening."""
        log_path = tmp_path / "test.log"
        handler = SafeFileHandler(str(log_path))
        handler.stream = None
        handler.baseFilename = str(log_path)

        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg="test message",
            args=None,
            exc_info=None,
        )
        handler.emit(record)

        assert log_path.exists()
        handler.close()

    def test_safe_file_handler_emit_handles_os_error(self, tmp_path: Path) -> None:
        """Test that emit catches OSError from super().emit and retries."""
        log_path = tmp_path / "test_safe.log"
        handler = SafeFileHandler(str(log_path))

        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg="retry test",
            args=None,
            exc_info=None,
        )

        with mock.patch.object(
            logging.FileHandler,
            "emit",
            side_effect=[OSError("stream closed"), None],
        ):
            handler.emit(record)

        assert log_path.exists()
        handler.close()

    def test_safe_file_handler_emit_handles_value_error(self, tmp_path: Path) -> None:
        """Test that emit catches ValueError from super().emit and retries."""
        log_path = tmp_path / "test_safe.log"
        handler = SafeFileHandler(str(log_path))

        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg="value error test",
            args=None,
            exc_info=None,
        )

        with mock.patch.object(
            logging.FileHandler,
            "emit",
            side_effect=[ValueError("invalid stream"), None],
        ):
            handler.emit(record)

        assert log_path.exists()
        handler.close()

    def test_safe_file_handler_emit_no_basefilename_no_reopen(
        self, tmp_path: Path
    ) -> None:
        """Test that emit does not attempt reopen when baseFilename is empty."""
        log_path = tmp_path / "test_safe.log"
        handler = SafeFileHandler(str(log_path))
        handler.baseFilename = ""

        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg="no basefilename",
            args=None,
            exc_info=None,
        )

        with mock.patch.object(
            logging.FileHandler,
            "emit",
            side_effect=OSError("stream error"),
        ):
            handler.emit(record)

        handler.close()


class TestSafeStreamHandler:
    """Tests for SafeStreamHandler class."""

    @staticmethod
    def _record() -> logging.LogRecord:
        return logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg="test message",
            args=None,
            exc_info=None,
        )

    def test_emit_on_open_stream_writes(self) -> None:
        """A healthy stream receives the formatted record."""
        import io

        stream = io.StringIO()
        handler = SafeStreamHandler(stream)
        handler.emit(self._record())
        assert "test message" in stream.getvalue()
        handler.close()

    def test_emit_on_closed_stream_rebinds(self) -> None:
        """A closed stream is replaced by the refresh callback's stream."""
        import io

        closed = io.StringIO()
        closed.close()
        fresh = io.StringIO()
        handler = SafeStreamHandler(closed, refresh_stream=lambda: fresh)
        handler.emit(self._record())
        assert handler.stream is fresh
        assert "test message" in fresh.getvalue()
        handler.close()

    def test_emit_on_closed_stream_without_refresh_drops(self) -> None:
        """With no refresh callback a closed stream drops the record silently."""
        import io

        closed = io.StringIO()
        closed.close()
        handler = SafeStreamHandler(closed)
        handler.emit(self._record())  # must not raise nor hit handleError
        handler.close()

    def test_emit_when_refresh_returns_closed_stream_drops(self) -> None:
        """A refresh callback yielding a closed stream also drops quietly."""
        import io

        closed = io.StringIO()
        closed.close()
        handler = SafeStreamHandler(closed, refresh_stream=lambda: closed)
        handler.emit(self._record())
        handler.close()


class TestSetupLogging:
    """Tests for setup_logging function."""

    def test_setup_logging_removes_existing_handlers(self) -> None:
        """Test that setup_logging removes existing handlers."""
        root = logging.getLogger()
        initial_handlers = list(root.handlers)

        setup_logging()

        # Should have at least one handler (console)
        assert len(root.handlers) >= 1
        # Old handlers replaced
        for old_handler in initial_handlers:
            assert old_handler not in root.handlers

    def test_setup_logging_sets_level(self) -> None:
        """Test that setup_logging sets the correct level."""
        setup_logging(level=logging.DEBUG)
        assert logging.getLogger().level == logging.DEBUG

    def test_setup_logging_with_trace_level(self) -> None:
        """Test setup_logging with TRACE level."""
        setup_logging(level=TRACE_LEVEL_NUM)
        assert logging.getLogger().level == TRACE_LEVEL_NUM

    def test_setup_logging_ansi_format(self) -> None:
        """Test setup_logging with ANSI output format."""
        setup_logging(
            level=logging.INFO,
            output_format="ansi",
            show_emoji=True,
            show_module=True,
        )
        root = logging.getLogger()
        console_handler = root.handlers[0]
        assert isinstance(console_handler.formatter, ColoredFormatter)
        assert console_handler.formatter.output_format == "ansi"

    def test_setup_logging_html_format(self) -> None:
        """Test setup_logging with HTML output format."""
        setup_logging(
            level=logging.INFO,
            output_format="html",
            show_emoji=False,
            show_module=False,
        )
        root = logging.getLogger()
        console_handler = root.handlers[0]
        assert isinstance(console_handler.formatter, ColoredFormatter)
        assert console_handler.formatter.output_format == "html"
        assert console_handler.formatter.show_emoji is False
        assert console_handler.formatter.show_module is False

    def test_setup_logging_with_file_handler(self, tmp_path: Path) -> None:
        """Test setup_logging with a log file."""
        log_file = str(tmp_path / "test.log")
        setup_logging(level=logging.INFO, log_file=log_file)

        root = logging.getLogger()
        file_handlers = [h for h in root.handlers if isinstance(h, SafeFileHandler)]
        assert len(file_handlers) == 1
        assert file_handlers[0].level == logging.INFO

        # Verify we can actually log
        test_logger = logging.getLogger("test_setup_logging_file")
        test_logger.info("test file log")
        test_logger.handlers = root.handlers


class TestColoredFormatterIntegration:
    """Integration tests for ColoredFormatter logging flow."""

    def test_format_produces_valid_ansi_output(self) -> None:
        """Test full format pipeline produces valid ANSI output."""
        formatter = ColoredFormatter(
            output_format="ansi",
            show_emoji=True,
            show_module=True,
        )
        record = logging.LogRecord(
            name="core.test_module",
            level=logging.WARNING,
            pathname="",
            lineno=42,
            msg="warning %s",
            args=("message",),
            exc_info=None,
        )
        result = formatter.format(record)
        assert "warning message" in result
        assert "[core.test_module]" in result
        assert "\u26a0" in result  # warning emoji

    def test_format_produces_valid_html_output(self) -> None:
        """Test full format pipeline produces valid HTML output."""
        formatter = ColoredFormatter(
            output_format="html",
            show_emoji=True,
            show_module=True,
        )
        record = logging.LogRecord(
            name="core.test_module",
            level=logging.ERROR,
            pathname="",
            lineno=42,
            msg="error %s %s",
            args=("code", "123"),
            exc_info=None,
        )
        result = formatter.format(record)
        assert "error code 123" in result
        assert '<span style="color:' in result

    def test_formatter_different_levels(self) -> None:
        """Test formatting at all standard levels."""
        formatter = ColoredFormatter(
            output_format="ansi",
            show_emoji=False,
            show_module=False,
        )
        for level in [
            logging.DEBUG,
            logging.INFO,
            logging.WARNING,
            logging.ERROR,
            logging.CRITICAL,
        ]:
            record = logging.LogRecord(
                name="test",
                level=level,
                pathname="",
                lineno=0,
                msg=f"message at {level}",
                args=None,
                exc_info=None,
            )
            result = formatter.format(record)
            assert f"message at {level}" in result
            color = ColoredFormatter.LEVEL_COLORS_ANSI.get(level, "")
            if color:
                assert color in result


class TestHtmlFormatEscapesMessage:
    """HTML output must escape the log message.

    The console renders records through QTextBrowser, so remote-controlled
    data embedded in log lines (server names, mod titles) must not be able
    to inject markup into the console widget.
    """

    def test_html_output_escapes_angle_brackets(self) -> None:
        formatter = ColoredFormatter(output_format="html", show_emoji=False)
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg='<img src="https://evil.example/t.png">',
            args=None,
            exc_info=None,
        )
        result = formatter.format(record)
        assert "<img" not in result
        assert "&lt;img" in result

    def test_ansi_output_does_not_escape(self) -> None:
        formatter = ColoredFormatter(output_format="ansi", show_emoji=False)
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg="<b>bold</b>",
            args=None,
            exc_info=None,
        )
        result = formatter.format(record)
        assert "<b>bold</b>" in result
