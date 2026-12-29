"""Application logging setup for the Qt frontend."""

from __future__ import annotations

import logging
import sys
from typing import Any

from core.config.default_config import DefaultConfig
from core.controllers.preferences_controller import PreferencesController
from gui.colored_logging import (
    TRACE_LEVEL_NUM,
    ColoredFormatter,
    SafeStreamHandler,
    setup_logging,
)
from gui.common.log_buffer import LogBuffer


def setup_application_logging(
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
