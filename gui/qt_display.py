"""Qt platform detection and configuration based on the display server."""

from __future__ import annotations

import logging
import os
import subprocess
from typing import Any

from core.config.default_config import DefaultConfig
from core.utils.display_detection import is_wayland_session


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
