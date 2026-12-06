"""DayZQt - Main Application Entry Point.

This module serves as the primary entry point for the DayZQt application.
It handles initial setup, logging configuration, and delegates to the Qt GUI layer.

Responsibilities:
- Validate Python version (minimum 3.12 required)
- Configure Qt environment settings (Wayland logging suppression)
- Initialize early logging with buffer for startup messages
- Set up application logger with appropriate level
- Launch the Qt GUI application with captured startup logs

The main() function provides a clean separation between initialization logic
and the GUI application startup, ensuring all startup messages are captured
and displayed to the user.
"""

import argparse
import logging
import logging.handlers
import os
import sys
from pathlib import Path

# Validate Python version before importing project modules: they (and this
# file's own annotations) require 3.12+ syntax, so the check must run first
# for the friendly error message to be reachable on older interpreters.
if sys.version_info[:2] < (3, 12):  # noqa: UP036
    print(f"Error: Python 3.12 or higher is required. Current version: {sys.version}")
    print("Please upgrade your Python installation.")
    sys.exit(1)

from core.utils.global_excepthook import install_global_excepthooks
from core.utils.process_name import set_process_name
from core.utils.safe_logging import SanitizingLogFilter, get_safe_logger


# Parse CLI arguments early to provide help and determine log level
def _parse_args() -> tuple[argparse.Namespace, list[str]]:
    """Parse CLI arguments, returning unknown args for the frontend."""
    parser = argparse.ArgumentParser(
        description="DayZQt - DayZ Server Browser and Mod Manager",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s                    # Start with default log level (WARNING)
  %(prog)s --verbose          # Start with DEBUG level logs
  %(prog)s --trace            # Start with TRACE level (very verbose)
  %(prog)s --quiet            # Start with WARNING level only
  %(prog)s --force-wayland    # Force Wayland backend on Linux
  %(prog)s --force-x11        # Force X11 backend on Linux
        """,
    )
    level_group = parser.add_mutually_exclusive_group()
    level_group.add_argument(
        "--trace",
        action="store_true",
        help="Enable TRACE level logging (very verbose, for deep debugging)",
    )
    level_group.add_argument(
        "--verbose",
        action="store_true",
        help="Enable DEBUG level logging (detailed)",
    )
    level_group.add_argument(
        "--quiet",
        action="store_true",
        help="Enable WARNING level logging only (default)",
    )
    level_group.add_argument(
        "--silent",
        action="store_true",
        help="Enable ERROR level logging only (minimal)",
    )
    platform_group = parser.add_mutually_exclusive_group()
    platform_group.add_argument(
        "--force-x11",
        action="store_true",
        help="Force X11 (xcb) backend on Linux (overrides auto-detection)",
    )
    platform_group.add_argument(
        "--force-wayland",
        action="store_true",
        help="Force Wayland backend on Linux (overrides auto-detection)",
    )
    platform_group.add_argument(
        "--no-wayland",
        action="store_true",
        help="Disable Wayland (same as --force-x11)",
    )
    parser.add_argument(
        "--log-file",
        type=str,
        metavar="PATH",
        help="Save logs to a file at the effective log level "
        "(useful for debugging or archiving)",
    )
    parser.add_argument(
        "--frontend",
        default=None,
        metavar="NAME",
        help="Frontend to use: qt, gtk, js or cli (default: qt)",
    )
    return parser.parse_known_args()


_args, _unknown_args = _parse_args()

# Setup file logging if --log-file is provided.
# The handler accepts every level, but records below the effective log
# level are never created by the loggers, so the file captures the same
# records as the console at the configured level.
if _args.log_file:
    log_file_path = Path(_args.log_file).expanduser()
    try:
        log_file_path.parent.mkdir(parents=True, exist_ok=True)

        # Use rotating file handler to prevent unlimited log growth
        # Keep 5 backups of 10MB each = 50MB max total
        max_bytes = 10 * 1024 * 1024  # 10MB
        backup_count = 5

        file_handler = logging.handlers.RotatingFileHandler(
            log_file_path,
            mode="a",  # append mode for rotation
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
        )
    except OSError as exc:
        print(f"Error: cannot open log file {log_file_path}: {exc}", file=sys.stderr)
        sys.exit(1)
    file_handler.setLevel(5)  # TRACE_LEVEL (custom level below DEBUG)
    # Use a simple formatter for file logs
    file_formatter = logging.Formatter(
        "%(asctime)s [%(levelname)-8s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    file_handler.setFormatter(file_formatter)
    file_handler.addFilter(SanitizingLogFilter())
    logging.getLogger().addHandler(file_handler)
    _safe_logger = get_safe_logger("DayZQt")
    _safe_logger.info(
        f"Logging to file: {log_file_path} (max {max_bytes // 1024 // 1024}MB, {backup_count} backups)"
    )


# Create and attach the log buffer immediately to capture startup logs
# (created lazily in the Qt branch so importing this module never needs Qt).

# Determine log level from CLI flags (default: WARNING for production)
TRACE_LEVEL = 5  # custom level below DEBUG


def _get_cli_log_level() -> int | None:
    """Determine log level from parsed CLI arguments."""
    if _args.trace:
        return TRACE_LEVEL
    if _args.verbose:
        return logging.DEBUG
    if _args.silent:
        return logging.ERROR
    if _args.quiet:
        return logging.WARNING
    return None  # No flag specified, use default


_cli_log_level_override = _get_cli_log_level()
# Early log level: use CLI override if provided, else default WARNING
_early_log_level = (
    _cli_log_level_override if _cli_log_level_override is not None else logging.WARNING
)
logging.getLogger().setLevel(_early_log_level)

# Disable verbose qasync logs that pollute the output
logging.getLogger("qasync").setLevel(logging.WARNING)

# Create a named logger for the main application with safe sanitization
logger = get_safe_logger("DayZQt")

# Install global exception hooks (sys.excepthook + threading.excepthook).
# The asyncio handler is wired up later in gui/__init__.py once qasync
# has created the event loop, so the QMessageBox path activates then.
install_global_excepthooks()

# Process Wayland-related CLI flags: the forced platform is passed
# explicitly to main_qt() so it takes priority over the user preference
# and environment detection (handled in gui/__init__.py).
# Clean up invalid QT_QPA_PLATFORM values from environment
existing_platform = os.environ.get("QT_QPA_PLATFORM", "").strip().strip('"').strip("'")
valid_plugins = {
    "auto",
    "xcb",
    "xcb-egl",
    "wayland",
    "wayland-egl",
    "offscreen",
    "minimal",
    "vnc",
    "eglfs",
}
if existing_platform and existing_platform not in valid_plugins:
    # Remove invalid platform value to let gui/__init__.py handle detection
    del os.environ["QT_QPA_PLATFORM"]

# Suppress noisy Wayland text-input warnings; must be set before Qt starts.
os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.wayland.textinput=false")

_cli_platform: str | None = None
if _args.force_x11 or _args.no_wayland:
    _cli_platform = "xcb"
elif _args.force_wayland:
    _cli_platform = "wayland"


def _resolve_frontend() -> str:
    """Determine which frontend to launch.

    Priority: ``--frontend`` flag > ``FRONTEND`` env var > CLI command
    detection > default ``qt``. When no frontend is explicitly chosen and
    the first positional argument matches a known CLI command, the CLI is
    selected so ``dayzqt servers list`` does not silently open the GUI.
    """
    explicit = _args.frontend or os.environ.get("FRONTEND")
    if explicit:
        return explicit
    if _unknown_args:
        from core.cli.main import looks_like_cli_invocation

        if looks_like_cli_invocation(_unknown_args):
            return "cli"
    return "qt"


def main() -> int:
    """Run the main entry point for the DayZQt application.

    Resolves the requested frontend and dispatches to it. Falls back to the
    CLI when the chosen frontend is unavailable (e.g. Qt not installed).

    Returns:
        Process exit code.

    """
    # Set process name for better system identification
    set_process_name("dayzqt")

    frontend = _resolve_frontend()

    if frontend == "cli":
        from core.cli.main import main as cli_main

        return cli_main(_unknown_args)

    try:
        from gui import resolve

        entry = resolve(frontend)
    except ImportError as exc:
        logger.warning(
            "Frontend '%s' unavailable (%s); falling back to CLI", frontend, exc
        )
        from core.cli.main import main as cli_main

        return cli_main(_unknown_args)

    if frontend == "qt":
        from gui.common.log_buffer import LogBuffer

        startup_log_buffer = LogBuffer()
        startup_log_buffer.addFilter(SanitizingLogFilter())
        logging.getLogger().addHandler(startup_log_buffer)
        entry(
            startup_log_buffer,
            log_level=_cli_log_level_override,
            cli_platform=_cli_platform,
        )
    else:
        entry()
    return 0


if __name__ == "__main__":
    sys.exit(main())
