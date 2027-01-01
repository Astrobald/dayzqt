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
from dataclasses import dataclass
from pathlib import Path

# Validate Python version before importing project modules: they (and this
# file's own annotations) require 3.12+ syntax, so the check must run first
# for the friendly error message to be reachable on older interpreters.
if sys.version_info[:2] < (3, 12):  # noqa: UP036
    print(f"Error: Python 3.12 or higher is required. Current version: {sys.version}")
    print("Please upgrade your Python installation.")
    sys.exit(1)

from core.config.app_config import AppConfig
from core.i18n import _, setup_i18n
from core.utils.global_excepthook import install_global_excepthooks
from core.utils.process_name import set_process_name
from core.utils.safe_logging import SanitizingLogFilter, get_safe_logger


# Parse CLI arguments early to provide help and determine log level
def _parse_args(
    argv: list[str] | None = None,
) -> tuple[argparse.Namespace, list[str]]:
    """Parse CLI arguments, returning unknown args for the frontend."""
    parser = argparse.ArgumentParser(
        description=_("DayZQt - DayZ Server Browser and Mod Manager"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=_("""
Examples:
  %(prog)s                    # Start with default log level (WARNING)
  %(prog)s --verbose          # Start with DEBUG level logs
  %(prog)s --trace            # Start with TRACE level (very verbose)
  %(prog)s --quiet            # Start with WARNING level only
  %(prog)s --force-wayland    # Force Wayland backend on Linux
  %(prog)s --force-x11        # Force X11 backend on Linux
        """),
    )
    level_group = parser.add_mutually_exclusive_group()
    level_group.add_argument(
        "--trace",
        action="store_true",
        help=_("Enable TRACE level logging (very verbose, for deep debugging)"),
    )
    level_group.add_argument(
        "--verbose",
        action="store_true",
        help=_("Enable DEBUG level logging (detailed)"),
    )
    level_group.add_argument(
        "--quiet",
        action="store_true",
        help=_("Enable WARNING level logging only (default)"),
    )
    level_group.add_argument(
        "--silent",
        action="store_true",
        help=_("Enable ERROR level logging only (minimal)"),
    )
    platform_group = parser.add_mutually_exclusive_group()
    platform_group.add_argument(
        "--force-x11",
        action="store_true",
        help=_("Force X11 (xcb) backend on Linux (overrides auto-detection)"),
    )
    platform_group.add_argument(
        "--force-wayland",
        action="store_true",
        help=_("Force Wayland backend on Linux (overrides auto-detection)"),
    )
    platform_group.add_argument(
        "--no-wayland",
        action="store_true",
        help=_("Disable Wayland (same as --force-x11)"),
    )
    parser.add_argument(
        "--log-file",
        type=str,
        metavar="PATH",
        help=_(
            "Save logs to a file at the effective log level "
            "(useful for debugging or archiving)"
        ),
    )
    parser.add_argument(
        "--frontend",
        default=None,
        metavar="NAME",
        help=_("Frontend to use: qt, gtk, js or cli (default: qt)"),
    )
    return parser.parse_known_args(argv)


# Custom level below DEBUG, used by --trace
TRACE_LEVEL = 5


@dataclass(frozen=True)
class _Bootstrap:
    """Result of one-time process initialization performed by ``main``."""

    args: argparse.Namespace
    unknown_args: list[str]
    log_level_override: int | None
    cli_platform: str | None


_BOOTSTRAP: _Bootstrap | None = None


def _bootstrap(argv: list[str] | None = None) -> _Bootstrap:
    """Parse arguments and apply process-wide setup, once per process.

    Everything with a side effect (argv parsing, file logging, log level,
    exception hooks, ``QT_QPA_PLATFORM`` cleanup) lives here so that
    ``import main`` stays side-effect free and the module can be tested.
    """
    global _BOOTSTRAP
    if _BOOTSTRAP is not None:
        return _BOOTSTRAP

    args, unknown_args = _parse_args(argv)

    # Ensure SSL certificate verification works inside the AppImage: the
    # embedded Python may not find the system CA bundle on some host
    # distributions, causing ``SSLCertVerificationError`` on HTTPS requests
    # (e.g. Steam store connectivity check). Point SSL_CERT_FILE /
    # REQUESTS_CA_BUNDLE at the system bundle when available, before any
    # network session is created.
    user_ca_env = (
        os.environ.get("SSL_CERT_FILE")
        or os.environ.get("SSL_CERT_DIR")
        or os.environ.get("REQUESTS_CA_BUNDLE")
        or os.environ.get("CURL_CA_BUNDLE")
    )
    if not user_ca_env:
        for ca_bundle in (
            "/etc/ssl/certs/ca-certificates.crt",  # Debian/Ubuntu
            "/etc/pki/tls/certs/ca-bundle.crt",  # RHEL/Fedora
        ):
            if os.path.exists(ca_bundle):
                os.environ["SSL_CERT_FILE"] = ca_bundle
                os.environ["REQUESTS_CA_BUNDLE"] = ca_bundle
                break

    # Determine log level from CLI flags (default: WARNING for production)
    log_level_override = _get_cli_log_level(args)
    # Early log level: use CLI override if provided, else default WARNING
    early_log_level = (
        log_level_override if log_level_override is not None else logging.WARNING
    )
    logging.getLogger().setLevel(early_log_level)

    # Disable verbose qasync logs that pollute the output
    logging.getLogger("qasync").setLevel(logging.WARNING)

    # Install global exception hooks (sys.excepthook + threading.excepthook).
    # The asyncio handler is wired up later in gui/__init__.py once qasync
    # has created the event loop, so the QMessageBox path activates then.
    install_global_excepthooks()

    # Setup file logging if --log-file is provided.
    # The handler accepts every level, but records below the effective log
    # level are never created by the loggers, so the file captures the same
    # records as the console at the configured level.
    if args.log_file:
        log_file_path = Path(args.log_file).expanduser()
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
            print(
                _("Error: cannot open log file {}: {}").format(log_file_path, exc),
                file=sys.stderr,
            )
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
        print(
            _("Logging to file: {} (max {}MB, {} backups)").format(
                log_file_path,
                max_bytes // 1024 // 1024,
                backup_count,
            ),
            file=sys.stderr,
        )

    # Process Wayland-related CLI flags: the forced platform is passed
    # explicitly to the frontend entry point so it takes priority over the
    # user preference and environment detection (handled in gui/__init__.py).
    # Clean up invalid QT_QPA_PLATFORM values from environment
    existing_platform = (
        os.environ.get("QT_QPA_PLATFORM", "").strip().strip('"').strip("'")
    )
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
    elif existing_platform and os.environ.get("QT_QPA_PLATFORM") != existing_platform:
        # Valid once normalized (quotes/whitespace stripped): write the
        # cleaned value back so Qt does not look up a literally quoted plugin.
        os.environ["QT_QPA_PLATFORM"] = existing_platform

    # Suppress noisy Wayland text-input warnings; must be set before Qt starts.
    os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.wayland.textinput=false")

    cli_platform: str | None = None
    if args.force_x11 or args.no_wayland:
        cli_platform = "xcb"
    elif args.force_wayland:
        cli_platform = "wayland"

    _BOOTSTRAP = _Bootstrap(args, unknown_args, log_level_override, cli_platform)
    return _BOOTSTRAP


def _get_cli_log_level(args: argparse.Namespace) -> int | None:
    """Determine log level from parsed CLI arguments."""
    if args.trace:
        return TRACE_LEVEL
    if args.verbose:
        return logging.DEBUG
    if args.silent:
        return logging.ERROR
    if args.quiet:
        return logging.WARNING
    return None  # No flag specified, use default


# Create a named logger for the main application with safe sanitization
logger = get_safe_logger("DayZQt")


def _ensure_stderr_writable() -> None:
    """Redirect stderr to devnull when it is missing or unusable.

    Windowed builds (e.g. the AppImage) can launch without a console;
    when stderr is a closed pipe every write raises BrokenPipeError and
    surfaces through the global excepthook. Probe once and fall back to
    ``os.devnull`` so later writers stay silent instead of crashing.
    """
    if sys.stderr is None:
        devnull_fd = os.open(os.devnull, os.O_WRONLY)
        sys.stderr = os.fdopen(devnull_fd, "w", encoding="utf-8")
        return
    try:
        sys.stderr.write("")
        sys.stderr.flush()
    except (OSError, ValueError):
        devnull_fd = os.open(os.devnull, os.O_WRONLY)
        sys.stderr = os.fdopen(devnull_fd, "w", encoding="utf-8")


def _resolve_frontend(args: argparse.Namespace, unknown_args: list[str]) -> str:
    """Determine which frontend to launch.

    Priority: ``--frontend`` flag > ``FRONTEND`` env var > CLI command
    detection > default ``qt``. Explicit frontend names are matched
    case-insensitively (``--frontend QT`` selects the Qt frontend).
    When no frontend is explicitly chosen and the first positional
    argument matches a known CLI command, the CLI is selected so
    ``dayzqt servers list`` does not silently open the GUI.
    """
    explicit = args.frontend or os.environ.get("FRONTEND")
    if explicit:
        return explicit.strip().lower()
    if unknown_args:
        from core.cli.main import looks_like_cli_invocation

        if looks_like_cli_invocation(unknown_args):
            return "cli"
    return "qt"


def _cli_argv(args: argparse.Namespace, unknown_args: list[str]) -> list[str]:
    """Return the argv handed to the CLI frontend.

    ``--verbose``/``--trace`` are consumed by this module's own parser
    (GUI log level), so without re-injecting ``-v`` the CLI would lose
    the requested debug logging that ``dayzqt-cli -v`` honors. The
    short flag must precede the subcommand to be parsed as a CLI global.
    """
    argv = list(unknown_args)
    if (args.verbose or args.trace) and "-v" not in argv and "--verbose" not in argv:
        argv.insert(0, "-v")
    return argv


def main(argv: list[str] | None = None) -> int:
    """Run the main entry point for the DayZQt application.

    Resolves the requested frontend and dispatches to it. Falls back to the
    CLI when the chosen frontend is unavailable (e.g. Qt not installed).

    Args:
        argv: Optional argument list overriding ``sys.argv[1:]``; mainly
            for tests. ``None`` parses the real process arguments.

    Returns:
        Process exit code.

    """
    _ensure_stderr_writable()

    # Load translations before argument parsing: parser help and
    # descriptions use translated msgids. The GUI frontend calls
    # setup_i18n again with the same resolved preference (idempotent).
    setup_i18n(AppConfig.get_stored_preference("LANGUAGE"))

    state = _bootstrap(argv)

    # Set process name for better system identification
    set_process_name("dayzqt")

    frontend = _resolve_frontend(state.args, state.unknown_args)

    if frontend == "cli":
        from core.cli.main import main as cli_main

        return cli_main(_cli_argv(state.args, state.unknown_args))

    try:
        from gui import resolve

        entry = resolve(frontend)
    except (ImportError, KeyError) as exc:
        # ``resolve`` raises KeyError for an unregistered frontend name
        # (e.g. ``--frontend bogus`` or ``FRONTEND=bogus``) and ImportError
        # when a registered toolkit is missing; both mean "unavailable".
        logger.warning(
            "Frontend '%s' unavailable (%s); falling back to CLI", frontend, exc
        )
        from core.cli.main import main as cli_main

        return cli_main(_cli_argv(state.args, state.unknown_args))

    if frontend == "qt":
        from gui.common.log_buffer import LogBuffer

        startup_log_buffer = LogBuffer()
        startup_log_buffer.addFilter(SanitizingLogFilter())
        logging.getLogger().addHandler(startup_log_buffer)
        entry(
            startup_log_buffer,
            log_level=state.log_level_override,
            cli_platform=state.cli_platform,
        )
    else:
        entry()
    return 0


if __name__ == "__main__":
    sys.exit(main())
