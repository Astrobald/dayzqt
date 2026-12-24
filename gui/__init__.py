"""Qt-based GUI implementation for DayZQt."""

import asyncio
import contextlib
import logging
import os
import subprocess
import sys
from typing import Any

from core.config.default_config import DefaultConfig
from core.controllers.preferences_controller import PreferencesController
from core.utils.display_detection import is_wayland_session
from gui.colored_logging import (
    TRACE_LEVEL_NUM,
    ColoredFormatter,
    SafeStreamHandler,
    setup_logging,
)
from gui.common.log_buffer import LogBuffer
from gui.composition_root import create_application_context
from gui.theme.colors import current_palette

_error_dialogs: list[Any] = []


def _drop_error_dialog(box: Any) -> None:
    """Release the fallback reference of a closed error dialog."""
    with contextlib.suppress(ValueError):
        _error_dialogs.remove(box)


def _show_error_dialog(title: str, message: str, details: str) -> None:
    """Surface a non-blocking QMessageBox for unhandled exceptions.

    Uses ``QMessageBox.show()`` instead of ``exec()`` because we are inside
    an exception hook and must never raise.
    """
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QApplication, QMessageBox

    box = QMessageBox()
    box.setIcon(QMessageBox.Icon.Critical)
    box.setWindowTitle(title)
    box.setText(message)
    box.setDetailedText(details)
    box.setStandardButtons(QMessageBox.StandardButton.Ok)
    box.setWindowModality(Qt.WindowModality.NonModal)

    # Keep the dialog alive: a parentless top-level widget is owned by
    # Python and would be destroyed as soon as this function returns.
    parent = QApplication.activeWindow()
    if parent is not None:
        box.setParent(parent)
    else:
        _error_dialogs.append(box)
        box.finished.connect(lambda *_args: _drop_error_dialog(box))

    box.show()


def detect_and_configure_display_server(
    preferences_controller: Any | None = None,
    cli_platform: str | None = None,
) -> None:
    """Detect the active display server (X11 or Wayland) and configure Qt platform plugin.

    Priority:
    1. CLI flags (--force-x11, --force-wayland) passed as ``cli_platform``
    2. User preference from config file (QT_PLATFORM setting)
    3. Check for X11 via DISPLAY variable
    4. Check for Wayland via WAYLAND_DISPLAY
    5. Try loginctl detection
    6. Default to xcb for safety
    """
    logger = logging.getLogger("DayZQt")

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

    # 1. CLI flags take top priority over preferences and environment
    if cli_platform and cli_platform != "auto":
        if cli_platform in valid_plugins:
            os.environ["QT_QPA_PLATFORM"] = cli_platform
            logger.info("Using CLI-forced Qt platform: %s", cli_platform)
            return
        logger.warning("Invalid CLI Qt platform %r, ignoring", cli_platform)

    # 2. Check user preference from config file FIRST (takes priority over environment)
    user_platform = DefaultConfig.QT_PLATFORM
    if preferences_controller is not None:
        user_platform = preferences_controller.get(
            "QT_PLATFORM", DefaultConfig.QT_PLATFORM
        )
    if user_platform and user_platform in valid_plugins:
        if user_platform == "auto":
            # Perform auto-detection using our logic below
            logger.info("Using auto-detection for Qt platform")
            # Remove any existing QT_QPA_PLATFORM to force our detection
            if "QT_QPA_PLATFORM" in os.environ:
                del os.environ["QT_QPA_PLATFORM"]
                logger.info("Removed existing QT_QPA_PLATFORM for auto-detection")
            # Continue to auto-detection logic below
        else:
            os.environ["QT_QPA_PLATFORM"] = user_platform
            logger.info(
                "Using user-configured QT_PLATFORM from preferences: %s", user_platform
            )
            return
    elif user_platform:
        logger.warning(
            "Invalid QT_PLATFORM in preferences: %r, ignoring", user_platform
        )

    # Check existing configuration - only respect if it's a valid single value
    existing = os.environ.get("QT_QPA_PLATFORM", "").strip().strip('"').strip("'")

    if existing and existing in valid_plugins:
        if existing == "auto":
            # Respect existing "auto" setting - perform our detection
            logger.info("QT_QPA_PLATFORM already set to auto, performing detection")
            # Continue to auto-detection logic below
        else:
            logger.info("QT_QPA_PLATFORM already set to: %s", existing)
            return
    elif existing:
        logger.warning("Ignoring invalid QT_QPA_PLATFORM value: %r", existing)

    display = os.environ.get("DISPLAY")

    # Check for Wayland first (GNOME Wayland provides XWayland, so DISPLAY exists)
    if is_wayland_session():
        os.environ["QT_QPA_PLATFORM"] = "wayland"
        logger.info("Display server: Wayland")
        return

    # Check for X11 (pure X11 session)
    if display:
        os.environ["QT_QPA_PLATFORM"] = "xcb"
        logger.info("Display server: X11 (DISPLAY=%s)", display)
        return

    # Try to detect via loginctl
    try:
        result = subprocess.run(
            ["loginctl", "show-session", "self", "-p", "Type", "--value"],
            capture_output=True,
            text=True,
            timeout=2,
        )
        session_type = result.stdout.strip().lower()
        if "x11" in session_type or "xorg" in session_type:
            os.environ["QT_QPA_PLATFORM"] = "xcb"
            logger.info("Display server: X11 (session type: %s)", session_type)
            return
        elif "wayland" in session_type:
            os.environ["QT_QPA_PLATFORM"] = "wayland"
            logger.info("Display server: Wayland (session type: %s)", session_type)
            return
    except (subprocess.TimeoutExpired, FileNotFoundError, subprocess.SubprocessError):
        pass

    # Default to xcb for safety
    logger.warning("Could not detect display server, defaulting to xcb")
    os.environ["QT_QPA_PLATFORM"] = "xcb"


def install_qt_message_handler() -> None:
    """Install a custom Qt message handler to filter noisy debug messages.

    Suppresses qt.qpa.* debug messages while allowing warnings and errors through.
    This must be called before creating QApplication.
    """
    from PyQt6.QtCore import QMessageLogContext, QtMsgType, qInstallMessageHandler

    # Store the original handler so we can delegate to it
    original_handler = qInstallMessageHandler(None)

    def qt_message_handler(
        msg_type: QtMsgType, log_context: QMessageLogContext, message: str | None
    ) -> None:
        """Filter Qt debug messages to reduce log pollution.

        Args:
            msg_type: Type of Qt message (Debug, Warning, Critical, Fatal)
            log_context: Context information (category, file, line, etc.)
            message: The actual message text (can be None)

        """
        category = log_context.category if log_context.category else ""
        message_text = message or ""

        # Only filter debug messages from qt.qpa category
        if msg_type == QtMsgType.QtDebugMsg and category.startswith("qt.qpa"):
            # Silently drop noisy QPA debug messages
            return

        # Drop harmless QtWayland IME focus notices: upstream noise emitted
        # when a text-input surface loses focus (no functional impact).
        if msg_type in (QtMsgType.QtInfoMsg, QtMsgType.QtWarningMsg) and (
            (category == "qt.qpa.wayland.textinput" and "is focused" in message_text)
            or "QWaylandTextInput" in message_text
            or "leave event for surface" in message_text
        ):
            return

        # Delegate to the original handler for all other messages. When no
        # custom handler was installed previously (original_handler is None),
        # fall back to Qt's default behavior of writing to stderr so warnings
        # and errors are not silently dropped.
        if original_handler is not None:
            original_handler(msg_type, log_context, message)
        elif message and sys.stderr is not None:
            try:
                sys.stderr.write(f"{message}\n")
                sys.stderr.flush()
            except OSError:
                # stderr may be a closed pipe (e.g. piped output whose
                # reader exited); dropping the message beats crashing
                # the application from a Qt message callback.
                pass

    qInstallMessageHandler(qt_message_handler)


def _setup_application_logging(
    startup_log_buffer: LogBuffer,
    log_level: int | None,
    preferences_controller: PreferencesController,
) -> tuple[int, str, Any, logging.Logger]:
    """Determine the effective log level and install the logging handlers.

    Returns:
        Tuple of the effective log level, its display name, the GUI
        log handler, and the root logger.

    """
    # Determine effective log level: CLI override takes precedence over preferences
    if log_level is None:
        raw = preferences_controller.get("log_level", DefaultConfig.LOG_LEVEL)
        if str(raw).upper() == "TRACE":
            effective_log_level = TRACE_LEVEL_NUM
        else:
            effective_log_level = getattr(logging, str(raw).upper(), logging.INFO)
    else:
        effective_log_level = log_level

    # Map numeric level to string name for display (used below)
    level_names = {
        TRACE_LEVEL_NUM: "TRACE",
        logging.DEBUG: "DEBUG",
        logging.INFO: "INFO",
        logging.WARNING: "WARNING",
        logging.ERROR: "ERROR",
        logging.CRITICAL: "CRITICAL",
    }
    log_level_str = level_names.get(effective_log_level, str(effective_log_level))

    # Preserve existing file handler if present (from main.py --log-file)
    root_logger = logging.getLogger()
    file_handler = None
    for handler in root_logger.handlers[:]:
        if isinstance(handler, logging.FileHandler):
            file_handler = handler
            root_logger.removeHandler(handler)
            break

    from gui.common.log_handler import QtLogHandler

    terminal_handler = SafeStreamHandler(sys.stderr, refresh_stream=lambda: sys.stderr)
    terminal_handler.setFormatter(
        ColoredFormatter(output_format="ansi", show_emoji=True)
    )

    # Create QtLogHandler using the existing buffer
    gui_handler = QtLogHandler(log_buffer=startup_log_buffer)
    gui_handler.setFormatter(ColoredFormatter(output_format="html", show_emoji=False))

    # Re-configure logging with our handlers
    setup_logging(
        level=effective_log_level, output_format="ansi", show_emoji=True, log_file=None
    )
    logger = logging.getLogger()

    # Remove the console handler added by setup_logging() since we'll add our own
    for handler in logger.handlers[:]:
        if isinstance(handler, logging.StreamHandler) and not isinstance(
            handler, QtLogHandler
        ):
            logger.removeHandler(handler)

    # Add our custom terminal handler to stderr
    logger.addHandler(terminal_handler)
    logger.addHandler(gui_handler)

    # Restore file handler if it was preserved
    if file_handler is not None:
        logger.addHandler(file_handler)

    # Add sanitizing filter to all handlers AFTER handler creation
    from core.utils.safe_logging import add_sanitizing_filter_to_handlers

    add_sanitizing_filter_to_handlers()

    logger = logging.getLogger("DayZQt")
    logger.debug("=" * 60)
    logger.debug("\U0001f680 Welcome to DayZQt!")
    logger.debug("=" * 60)

    # Reduce HTTP library verbosity
    for logger_name in ["urllib3", "urllib3.connectionpool", "requests"]:
        logging.getLogger(logger_name).setLevel(logging.WARNING)

    return effective_log_level, log_level_str, gui_handler, logger


def _configure_qt_application(app: Any) -> None:
    """Apply locale, icon, qasync loop, exception hooks, and font manager.

    Args:
        app: The QApplication instance to configure.

    """
    # Align the Qt locale with the resolved UI language so Qt-provided
    # strings match the UI.
    from PyQt6.QtCore import QLocale, Qt

    from core.i18n import current_language

    QLocale.setDefault(QLocale(current_language()))

    # QLocale alone does not flip widget layouts: set the application
    # layout direction explicitly for right-to-left languages (Arabic).
    if QLocale().textDirection() == Qt.LayoutDirection.RightToLeft:
        app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

    # Set application icon for taskbar/dock display
    from pathlib import Path

    from PyQt6.QtGui import QIcon

    app_icon_path = Path(__file__).parent / "resources" / "images" / "dayzqt_512.png"
    if app_icon_path.exists():
        app.setWindowIcon(QIcon(str(app_icon_path)))
    else:
        app.setWindowIcon(QIcon.fromTheme("applications-games"))

    # Use qasync to integrate asyncio with Qt event loop
    import qasync

    loop = qasync.QEventLoop(app)
    asyncio.set_event_loop(loop)

    # Re-install global exception hooks now that an event loop exists, so the
    # asyncio handler is wired up to this loop. (Earlier install in main.py
    # skipped it because no loop was running yet.)
    from core.utils.global_excepthook import (
        install_global_excepthooks,
        set_user_dialog_shower,
    )

    install_global_excepthooks()
    set_user_dialog_shower(_show_error_dialog)

    # Initialize font manager now that QApplication exists
    from .common import initialize_font_manager

    initialize_font_manager()


def main_qt(
    startup_log_buffer: LogBuffer | None = None,
    log_level: int | None = None,
    cli_platform: str | None = None,
) -> None:
    """Qt-based GUI entry point for the DayZQt application.

    Args:
        startup_log_buffer: Optional LogBuffer containing logs captured during startup.
        log_level: Optional log level override (from CLI). If None, uses user preferences.
        cli_platform: Optional Qt platform forced by CLI flags
            (``--force-x11`` → "xcb", ``--force-wayland`` → "wayland").

    """
    # Import Qt components here to avoid conflicts with GTK
    from pathlib import Path

    from PyQt6.QtWidgets import QApplication

    from gui.main.main_window import MainWindow

    # Install Qt message handler BEFORE creating QApplication
    # to filter noisy platform plugin debug messages
    install_qt_message_handler()

    # If no buffer provided (e.g. direct call), create one
    if startup_log_buffer is None:
        startup_log_buffer = LogBuffer()

    ctx = create_application_context()

    preferences_controller = ctx.get("preferences_controller")

    # Load UI translations once at startup, before any widget is created.
    # Language resolution: user preference > system locale > English.
    from core.i18n import setup_i18n

    setup_i18n(preferences_controller.get("LANGUAGE", ""))

    _, log_level_str, gui_handler, logger = _setup_application_logging(
        startup_log_buffer, log_level, preferences_controller
    )

    # Initialize Steam API client early
    ctx.get("steam_user_api_client")

    # Configure Qt platform plugin based on display server
    detect_and_configure_display_server(preferences_controller, cli_platform)

    logger.info("DayZQt GUI starting...")
    logger.info("Log level set to: %s", log_level_str)

    # Enable HiDPI scaling for high-resolution displays
    from PyQt6.QtCore import Qt

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    # Set application name BEFORE creating QApplication (needed for GNOME
    # taskbar icon matching via WM_CLASS / .desktop file).
    QApplication.setApplicationName("dayzqt")
    QApplication.setApplicationDisplayName("DayZQt")
    QApplication.setDesktopFileName("dayzqt")

    app = QApplication(sys.argv)

    # Align the Qt locale with the resolved UI language so Qt-provided
    # strings match the UI.
    _configure_qt_application(app)

    # Use qasync to integrate asyncio with Qt event loop
    import qasync

    loop = qasync.QEventLoop(app)
    asyncio.set_event_loop(loop)

    # 1. Create the main window (UI is built synchronously in __init__)
    win = MainWindow(ctx=ctx)

    # 2. Connect the signal for live logging FIRST so no records are lost
    gui_handler.new_record.connect(win.append_log)

    # 3. Consume all buffered logs (from startup and window init) and display them
    # consume_buffer_formatted() will format records using the handler's formatter (HTML)
    buffered_logs = gui_handler.consume_buffer_formatted()
    for log_msg in buffered_logs:
        win.append_log(log_msg)

    # 4. Keep the log formatter on the installed palette: it renders the
    # HTML console colours, which change with the theme.
    def _retheme_log_formatter() -> None:
        formatter = gui_handler.formatter
        if isinstance(formatter, ColoredFormatter):
            formatter.set_palette(current_palette())

    theme_manager = ctx.get("theme_manager")
    if theme_manager is not None:
        theme_manager.register_theme_change_callback(_retheme_log_formatter)

    # Start automatic download of MaxMind database if missing
    try:
        download_service = ctx.get("maxmind_download_service")
        if not download_service.is_database_available():
            logger.info("MaxMind database not found, starting automatic download...")
            # Get AsyncRuntime via ApplicationContext
            async_runtime_service = ctx.get("async_runtime")

            def _retrigger_visible_page_geolocation(window: Any) -> None:
                """Re-run geolocation for the visible page after a DB reload."""
                try:
                    tab = window.tab_coordinator.get_server_browser_tab()
                    controller = getattr(tab, "controller", None)
                    if controller is not None and hasattr(
                        controller, "_start_geolocation_for_page"
                    ):
                        controller._start_geolocation_for_page()
                except Exception as e:  # pylint: disable=broad-exception-caught
                    logger.debug("Could not retrigger page geolocation: %s", e)

            async def download_maxmind() -> None:
                """Download MaxMind database with progress."""

                def progress_callback(
                    downloaded: int, total: int, message: str
                ) -> None:
                    if total > 0:
                        percent = (downloaded / total) * 100
                        logger.info("MaxMind download: %.1f%% - %s", percent, message)
                    else:
                        logger.info("MaxMind download: %s", message)

                success, result = await download_service.download_database(
                    progress_callback=progress_callback
                )
                if success:
                    logger.info("MaxMind database downloaded successfully: %s", result)
                    # Reload geolocation service to use new database; a
                    # service not yet created will load it at init anyway.
                    geo_service = ctx.get_initialized("geolocation_service")
                    if geo_service is None:
                        # The service may already exist as a singleton without
                        # having been resolved through the context factory.
                        try:
                            from core.services.geolocation.geolocation_service.main import (
                                GeolocationService,
                            )

                            geo_service = GeolocationService.get_instance()
                        except Exception:  # pylint: disable=broad-exception-caught
                            geo_service = None
                    if geo_service is not None:
                        geo_service.reload_database()
                        _retrigger_visible_page_geolocation(win)
                else:
                    logger.error("MaxMind download failed: %s", result)

            # Submit download task to AsyncRuntime
            async_runtime_service.submit_coroutine(download_maxmind())
        else:
            logger.info("MaxMind database already available, skipping download")
    except (AttributeError, RuntimeError, OSError, ValueError) as e:
        logger.error("Failed to start MaxMind download: %s", e, exc_info=True)

    # Show first-run welcome dialog if applicable
    if preferences_controller.is_first_run():
        from PyQt6.QtWidgets import QDialog

        from gui.main.first_run_dialog import FirstRunDialog

        steam_path = preferences_controller.get("STEAM_PATH")
        game_path = preferences_controller.get("GAME_PATH")
        dialog = FirstRunDialog(
            theme_manager=ctx.get("theme_manager"),
            steam_path=Path(steam_path) if steam_path else None,
            game_path=Path(game_path) if game_path else None,
            preferences_controller=preferences_controller,
            parent=None,
        )
        result = dialog.exec()
        if result == QDialog.DialogCode.Accepted:
            win.on_settings_clicked()
        preferences_controller.mark_first_run_shown()

    win.show()

    # Surface critical services that failed during startup initialization
    from gui.composition_root import notify_startup_service_errors

    notify_startup_service_errors(parent=win, ctx=ctx)

    with loop:
        sys.exit(loop.run_forever())


# Frontend registry: maps a frontend name to its entry point (``module:attr``).
# Resolution is lazy so importing ``gui`` never pulls in GTK/JS toolkits.
_FRONTENDS: dict[str, str] = {
    "qt": "gui:main_qt",
}


def list_frontends() -> list[str]:
    """Return the sorted list of registered frontend names."""
    return sorted(_FRONTENDS)


def resolve(name: str) -> Any:
    """Resolve a frontend entry point by name.

    Args:
        name: Frontend identifier (see :func:`list_frontends`).

    Returns:
        The frontend entry point callable.

    Raises:
        KeyError: If the frontend is not registered.

    """
    import importlib

    if name not in _FRONTENDS:
        raise KeyError(
            f"Unknown frontend '{name}'. Available: {', '.join(list_frontends())}"
        )
    module_path, attr = _FRONTENDS[name].split(":")
    module = importlib.import_module(module_path)
    return getattr(module, attr)
