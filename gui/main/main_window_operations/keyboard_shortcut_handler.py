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

    Manages F11 (fullscreen), Ctrl+M (minimize), Escape (exit fullscreen),
    Ctrl+F (focus server browser search + switch to browser tab) and
    Ctrl+R (refresh server list).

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

        # Ctrl+F: focus the server browser search field and switch to the
        # browser tab when another tab is active.
        search_shortcut = QShortcut(QKeySequence("Ctrl+F"), self._main_window)
        search_shortcut.activated.connect(self._focus_server_browser_search)

        # Ctrl+R: refresh the server list.
        refresh_shortcut = QShortcut(QKeySequence("Ctrl+R"), self._main_window)
        refresh_shortcut.activated.connect(self._refresh_server_list)

        logger.debug("Keyboard shortcuts configured")

    def _get_browser_tab(self) -> Any | None:
        """Return the server browser tab, or None when not available."""
        tab_coordinator = getattr(self._main_window, "tab_coordinator", None)
        if tab_coordinator is None:
            return None
        return tab_coordinator.get_server_browser_tab()

    def _switch_to_browser_tab(self) -> None:
        """Make the server browser tab the active tab, when present."""
        tab = self._get_browser_tab()
        if tab is None:
            return
        tabs = getattr(self._main_window, "tabs", None)
        if tabs is None:
            return
        for index in range(tabs.count()):
            if tabs.widget(index) is tab:
                tabs.setCurrentIndex(index)
                break

    def _focus_server_browser_search(self) -> None:
        """Switch to the browser tab and focus its search field."""
        tab = self._get_browser_tab()
        if tab is None:
            return
        self._switch_to_browser_tab()
        filters = getattr(tab, "server_filters_widget", None)
        search_edit = (
            getattr(filters, "search_edit", None) if filters is not None else None
        )
        if search_edit is not None:
            search_edit.setFocus()
            logger.debug("Focused server browser search field")

    def _refresh_server_list(self) -> None:
        """Refresh the server list from the browser tab controller."""
        tab = self._get_browser_tab()
        if tab is None:
            return
        controller = getattr(tab, "controller", None)
        refresh = getattr(controller, "refresh_servers", None)
        if callable(refresh):
            refresh(force_refresh=True)
            logger.debug("Refreshed server list via Ctrl+R")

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
