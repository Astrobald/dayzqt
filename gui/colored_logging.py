"""Colored logging utilities for DayZQt.

Provides ANSI and HTML color codes and a custom formatter for enhanced
log readability. Supports dynamic theme-based color mapping for Qt applications.

Classes:
    ANSIColors: ANSI color codes for terminal output.
    HTMLColors: HTML color codes for rich text widgets.
    SafeFileHandler: File handler that safely handles closed file streams.
    ColoredFormatter: Formatter that adds color to log messages.

Functions:
    setup_logging: Set up colored logging for the application.
"""

import contextlib
import html
import logging
import sys
from collections.abc import Callable
from typing import Any, ClassVar, Literal, TextIO

from gui.theme.colors import ThemePalette, current_palette

TRACE_LEVEL_NUM = 5
logging.addLevelName(TRACE_LEVEL_NUM, "TRACE")


def trace(self: logging.Logger, message: str, *args: Any, **kwargs: Any) -> None:
    """Log a message with TRACE level (more verbose than DEBUG)."""
    if self.isEnabledFor(TRACE_LEVEL_NUM):
        self._log(TRACE_LEVEL_NUM, message, args, **kwargs)


logging.Logger.trace = trace  # type: ignore[attr-defined]


class ANSIColors:
    """ANSI color codes for terminal output."""

    BLACK, RED, GREEN, YELLOW, BLUE, MAGENTA, CYAN, WHITE = (
        f"\033[3{i}m" for i in range(8)
    )
    (
        BRIGHT_BLACK,
        BRIGHT_RED,
        BRIGHT_GREEN,
        BRIGHT_YELLOW,
        BRIGHT_BLUE,
        BRIGHT_MAGENTA,
        BRIGHT_CYAN,
        BRIGHT_WHITE,
    ) = (f"\033[9{i}m" for i in range(8))
    BG_RED, BG_GREEN, BG_YELLOW, BG_BLUE, BG_MAGENTA, BG_CYAN = (
        f"\033[4{i}m" for i in range(1, 7)
    )
    RESET, BOLD, DIM, UNDERLINE, BLINK, REVERSE, STRIKETHROUGH = (
        "\033[0m",
        "\033[1m",
        "\033[2m",
        "\033[4m",
        "\033[5m",
        "\033[7m",
        "\033[9m",
    )


class HTMLColors:
    """HTML color codes for rich text widgets.

    Both accessors take the palette they render with. Nothing here reads the
    installed theme: a formatter given a palette always produces the same
    output, whatever the application happens to be themed with.
    """

    @classmethod
    def get_colors(cls, palette: ThemePalette) -> dict[str, str]:
        """Get the ANSI-mirroring colour mapping for ``palette``.

        The eight base colours come from the dedicated ``LOGGING_*``
        fields so a theme can restyle the console ANSI colours without
        touching the UI accents. The bright variants mirror their base
        ``LOGGING_*``/``GRAY``/``TEXT`` colours; the ``LOGGING_BRIGHT_*``
        palette fields are reserved slots with no consumer yet.
        """
        return {
            "black": palette.LOGGING_BLACK,
            "red": palette.LOGGING_RED,
            "green": palette.LOGGING_GREEN,
            "yellow": palette.LOGGING_YELLOW,
            "blue": palette.LOGGING_BLUE,
            "magenta": palette.LOGGING_MAGENTA,
            "cyan": palette.LOGGING_CYAN,
            "white": palette.LOGGING_WHITE,
            "bright_black": palette.GRAY,
            "bright_red": palette.LOGGING_RED,
            "bright_green": palette.LOGGING_GREEN,
            "bright_yellow": palette.LOGGING_YELLOW,
            "bright_blue": palette.LOGGING_BLUE,
            "bright_magenta": palette.LOGGING_MAGENTA,
            "bright_cyan": palette.LOGGING_CYAN,
            "bright_white": palette.TEXT,
        }

    @classmethod
    def get_level_colors(cls, palette: ThemePalette) -> dict[str, str]:
        """Return the console log-level palette for ``palette``.

        Distinct from :meth:`get_colors`, which mirrors the ANSI palette. The
        console renders on ``CONSOLE_BG``, a surface of its own, so the level
        colors come from dedicated tokens chosen for that background instead
        of the window's semantic text colors.
        """
        return {
            "trace": palette.CONSOLE_TRACE,
            "debug": palette.CONSOLE_DEBUG,
            "info": palette.CONSOLE_INFO,
            "warning": palette.CONSOLE_WARNING,
            "error": palette.CONSOLE_ERROR,
            "critical": palette.CONSOLE_CRITICAL,
        }


class SafeFileHandler(logging.FileHandler):
    """A file handler that safely handles closed file streams."""

    def emit(self, record: logging.LogRecord) -> None:
        """Emit a record, reopening the stream if it was closed."""
        try:
            if self.stream is None or self.stream.closed:
                self.stream = self._open()
            super().emit(record)
        except (OSError, ValueError):
            if self.baseFilename:
                with contextlib.suppress(OSError, ValueError):
                    self.stream = self._open()
                    super().emit(record)


class SafeStreamHandler(logging.StreamHandler[TextIO]):
    """Stream handler resilient to closed or replaced streams.

    Test harnesses and ``contextlib.redirect_stdout`` swap ``sys.stdout`` /
    ``sys.stderr`` for capture objects that are closed at teardown; a plain
    ``StreamHandler`` keeps the stale reference and every later record
    triggers ``handleError`` noise ("Logging error"). On a closed stream the
    handler rebinds to the stream returned by ``refresh_stream`` when
    provided, and drops the record when no writable stream is available.
    """

    def __init__(
        self,
        stream: TextIO | None = None,
        refresh_stream: Callable[[], TextIO | None] | None = None,
    ) -> None:
        """Initialize with an optional stream rebind callback."""
        super().__init__(stream)
        self._refresh_stream = refresh_stream

    def emit(self, record: logging.LogRecord) -> None:
        """Emit a record, rebinding or dropping on a closed/replaced stream."""
        stream = self.stream
        candidate = None
        if self._refresh_stream is not None:
            try:
                candidate = self._refresh_stream()
            except Exception:  # pylint: disable=broad-exception-caught
                candidate = None
        # Stream is closed, or candidate is a new (replaced) stream
        if getattr(stream, "closed", False) or (
            candidate is not None and candidate is not stream
        ):
            if candidate is None or getattr(candidate, "closed", False):
                return
            self.stream = candidate
        super().emit(record)


class ColoredFormatter(logging.Formatter):
    """A formatter that adds color to log messages for better readability."""

    OUTPUT_FORMAT = Literal["ansi", "html"]

    LEVEL_COLORS_ANSI: ClassVar[dict[int, str]] = {
        TRACE_LEVEL_NUM: ANSIColors.BRIGHT_BLACK,  # TRACE: dim gray
        logging.DEBUG: ANSIColors.CYAN,
        logging.INFO: ANSIColors.BRIGHT_WHITE,
        logging.WARNING: ANSIColors.BRIGHT_YELLOW,
        logging.ERROR: ANSIColors.BRIGHT_RED,
        logging.CRITICAL: ANSIColors.BRIGHT_MAGENTA + ANSIColors.BOLD,
    }

    def set_palette(self, palette: ThemePalette) -> None:
        """Repoint the formatter at another theme, for records still to come."""
        self.palette = palette

    @classmethod
    def get_level_colors_html(cls, palette: ThemePalette) -> dict[int, str]:
        """Get the HTML level colours for ``palette``.

        Sources the console level palette, not the ANSI one: the console is
        its own surface and the ANSI shades are tuned for a terminal.
        """
        colors = HTMLColors.get_level_colors(palette)
        return {
            TRACE_LEVEL_NUM: colors["trace"],
            logging.DEBUG: colors["debug"],
            logging.INFO: colors["info"],
            logging.WARNING: colors["warning"],
            logging.ERROR: colors["error"],
            logging.CRITICAL: colors["critical"],
        }

    LEVEL_EMOJIS: ClassVar[dict[int, str]] = {
        TRACE_LEVEL_NUM: "\U0001fae3",  # TRACE: very verbose
        logging.DEBUG: "\U0001f50d",
        logging.INFO: "[i]",
        logging.WARNING: "\u26a0\ufe0f",
        logging.ERROR: "\u274c",
        logging.CRITICAL: "\U0001f6a8",
    }

    def __init__(
        self,
        output_format: OUTPUT_FORMAT = "ansi",
        show_emoji: bool = True,
        show_module: bool = True,
        datefmt: str | None = None,
        palette: ThemePalette | None = None,
    ) -> None:
        """Initialize the colored formatter.

        Args:
            output_format: "ansi" for terminal, "html" for rich text
            show_emoji: Whether to show emoji indicators
            show_module: Whether to show module names
            datefmt: Date format string (default: None → HH:MM:SS.mmm)
            palette: Theme used for the HTML level colors. Defaults to the
                palette installed at construction; use :meth:`set_palette`
                when the theme changes so later records follow the new one.

        """
        super().__init__(datefmt=datefmt)
        self.palette = palette if palette is not None else current_palette()
        self.output_format = output_format
        self.show_emoji = show_emoji
        self.show_module = show_module

    def format(self, record: logging.LogRecord) -> str:
        """Format a log record with colors and optional metadata."""
        if self.datefmt is not None:
            timestamp = self.formatTime(record, self.datefmt)
        else:
            import datetime

            dt = datetime.datetime.fromtimestamp(record.created)
            timestamp = dt.strftime("%H:%M:%S") + f".{dt.microsecond // 1000:03d}"

        formatted = record.getMessage()
        if self.output_format == "html":
            formatted = html.escape(formatted)

        if self.show_module and record.name:
            module_name = self._get_module_name(record.name)
            if module_name:
                formatted = f"[{module_name}] {formatted}"

        if self.show_emoji:
            emoji = self.LEVEL_EMOJIS.get(record.levelno, "")
            formatted = f"{emoji} {formatted}"

        formatted = f"{timestamp} {formatted}"

        if self.output_format == "ansi":
            color = self.LEVEL_COLORS_ANSI.get(record.levelno, "")
            reset = ANSIColors.RESET if color else ""
            formatted = f"{color}{formatted}{reset}"
        elif self.output_format == "html":
            level_colors = self.get_level_colors_html(self.palette)
            color = level_colors.get(record.levelno, "")
            if color:
                formatted = f'<span style="color: {color}">{formatted}</span>'

        if record.exc_info:
            exc_text = record.exc_text
            if exc_text is None:
                exc_text = self.formatException(record.exc_info)
            if exc_text:
                formatted = self._append_block_text(formatted, exc_text)
        if record.stack_info:
            formatted = self._append_block_text(
                formatted, self.formatStack(record.stack_info)
            )

        return formatted

    def _append_block_text(self, formatted: str, block: str) -> str:
        """Append a multi-line block (traceback, stack) to a formatted record.

        ANSI output gets raw newlines; HTML output gets escaped text with
        ``<br>`` so the QTextEdit console renders each line.
        """
        if self.output_format == "html":
            escaped = html.escape(block).replace("\n", "<br>")
            return f"{formatted}<br>{escaped}"
        return f"{formatted}\n{block}"

    @staticmethod
    def _get_module_name(full_module_name: str) -> str:
        """Extract a readable module name from the full module path."""
        parts = full_module_name.split(".")
        if len(parts) > 1:
            return ".".join(parts[-2:])
        return full_module_name


def update_formatter_palettes(palette: ThemePalette) -> None:
    """Repoint every console formatter of the root logger at ``palette``.

    A :class:`ColoredFormatter` resolves the console colours when a record
    is formatted, so a handler installed before the theme is applied — or
    left unchanged by a later theme switch — keeps painting new lines with
    the previous palette. The console then shows near-white text on a light
    background.

    Args:
        palette: Theme the console records must be rendered with.

    """
    for handler in logging.getLogger().handlers:
        formatter = handler.formatter
        if isinstance(formatter, ColoredFormatter):
            formatter.set_palette(palette)


def setup_logging(
    level: int = logging.INFO,
    output_format: ColoredFormatter.OUTPUT_FORMAT = "ansi",
    show_emoji: bool = True,
    show_module: bool = True,
    log_file: str | None = None,
) -> None:
    """Set up colored logging for the application.

    Args:
        level: Logging level (default: INFO)
        output_format: "ansi" for terminal, "html" for rich text
        show_emoji: Whether to show emoji indicators
        show_module: Whether to show module names
        log_file: Optional log file path

    """
    root_logger = logging.getLogger()
    root_logger.setLevel(level)

    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)

    console_handler = SafeStreamHandler(sys.stdout, refresh_stream=lambda: sys.stdout)
    console_handler.setLevel(level)
    console_formatter = ColoredFormatter(
        output_format=output_format,
        show_emoji=show_emoji,
        show_module=show_module,
    )
    console_handler.setFormatter(console_formatter)
    root_logger.addHandler(console_handler)

    if log_file:
        file_handler = SafeFileHandler(log_file)
        file_handler.setLevel(level)
        file_formatter = logging.Formatter(
            "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
        )
        file_handler.setFormatter(file_formatter)
        root_logger.addHandler(file_handler)
