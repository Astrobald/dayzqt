"""MainWindow operations handlers - extracted from MainWindow for better organization.

This module contains the handler classes that manage specific operations
in the main window, reducing its complexity and improving maintainability.

Classes:
    ModOperationsHandler: Handles mod-related menu actions (force update, clean unused)
    AcfManagementHandler: Handles ACF file management operations
    SettingsApplier: Applies settings changes in real-time
    ServerSourceHandler: Handles server source configuration changes
"""

from __future__ import annotations

from typing import Any

from PyQt6.QtGui import QKeySequence, QShortcut

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class KeyboardShortcutHandler:
    """Handles keyboard shortcuts for the main window.

    Manages F11 (fullscreen), Ctrl+M (minimize), and Escape (exit fullscreen).

    Args:
        main_window: The main window instance to control.

    """

    def __init__(self, main_window: Any) -> None:
        """Initialize the KeyboardShortcutHandler."""
        self._main_window = main_window

    def setup(self) -> None:
        """Set up keyboard shortcuts for window management."""
        # F11: Toggle fullscreen
        fullscreen_shortcut = QShortcut(
            QKeySequence.StandardKey.FullScreen, self._main_window
        )
        fullscreen_shortcut.activated.connect(self._toggle_fullscreen)

        # Ctrl+M: Minimize window
        minimize_shortcut = QShortcut(QKeySequence("Ctrl+M"), self._main_window)
        minimize_shortcut.activated.connect(self._main_window.showMinimized)

        # Escape: Exit fullscreen
        escape_shortcut = QShortcut(QKeySequence.StandardKey.Cancel, self._main_window)
        escape_shortcut.activated.connect(self._exit_fullscreen)

        logger.debug("Keyboard shortcuts configured")

    def _toggle_fullscreen(self) -> None:
        """Toggle fullscreen mode."""
        if self._main_window.isFullScreen():
            self._main_window.showNormal()
        else:
            self._main_window.showFullScreen()
        logger.debug(f"Fullscreen toggled: {self._main_window.isFullScreen()}")

    def _exit_fullscreen(self) -> None:
        """Exit fullscreen mode if currently fullscreen."""
        if self._main_window.isFullScreen():
            self._main_window.showNormal()
            logger.debug("Exited fullscreen mode")
