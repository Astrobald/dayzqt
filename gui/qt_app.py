"""Qt application bootstrap: main_qt, application configuration and error dialogs."""

from __future__ import annotations

import asyncio
import contextlib
import sys
from typing import Any

from gui.colored_logging import ColoredFormatter
from gui.common.log_buffer import LogBuffer
from gui.composition_root import create_application_context
from gui.theme.colors import current_palette

from .app_logging import setup_application_logging
from .qt_display import detect_and_configure_display_server
from .qt_messages import install_qt_message_handler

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
    from .theming.font_utils import initialize_font_manager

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

    _, log_level_str, gui_handler, logger = setup_application_logging(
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
