"""Main window components main module.

This module provides the interfaces and main classes for the main window
component managers, orchestrating the status bar, menu bar, tabs, and theme.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any

from PyQt6.QtWidgets import QMainWindow, QStatusBar

from core.utils.safe_logging import get_safe_logger
from gui.main.main_window_components.menu_bar import MenuBarManager
from gui.main.main_window_components.status_bar import StatusBarManager
from gui.main.main_window_components.tab_coordinator import TabCoordinator
from gui.main.main_window_components.theme_controller import ThemeController

logger = get_safe_logger(__name__)


class IStatusBarManager(ABC):
    """Interface for managing the main window status bar."""

    @abstractmethod
    def setup_status_bar(self, status_bar: QStatusBar) -> None:
        """Populate the given status bar with the status indicators."""
        raise NotImplementedError

    @abstractmethod
    def update_steam_status(self) -> None:
        """Update the Steam connection status in the status bar."""
        raise NotImplementedError

    @abstractmethod
    def cleanup(self) -> None:
        """Clean up status bar resources."""
        raise NotImplementedError

    @abstractmethod
    def update_worker_count(self, count: int) -> None:
        """Update the worker count indicator."""
        raise NotImplementedError

    @abstractmethod
    def update_cache_freshness(self, age_seconds: int | None) -> None:
        """Update the cache freshness indicator."""
        raise NotImplementedError


class IMenuBarManager(ABC):
    """Interface for managing the main window menu bar."""

    custom_menu_bar: Any | None

    @abstractmethod
    def setup_menu_bar(
        self, main_window: QMainWindow, hide_native: bool = False
    ) -> None:
        """Set up the menu bar on the main window."""
        raise NotImplementedError

    @abstractmethod
    def connect_settings_handler(self, handler: Callable[[], None]) -> None:
        """Connect the settings action handler."""
        raise NotImplementedError

    @abstractmethod
    def connect_verify_files_handler(self, handler: Callable[[], None]) -> None:
        """Connect the verify files action handler."""
        raise NotImplementedError

    @abstractmethod
    def connect_kill_dayz_handler(self, handler: Callable[[], None]) -> None:
        """Connect the kill dayz action handler."""
        raise NotImplementedError

    @abstractmethod
    def connect_force_update_mods_handler(self, handler: Callable[[], None]) -> None:
        """Connect the force update mods action handler."""
        raise NotImplementedError

    @abstractmethod
    def connect_clean_unused_mods_handler(self, handler: Callable[[], None]) -> None:
        """Connect the clean unused mods action handler."""
        raise NotImplementedError

    @abstractmethod
    def connect_remove_acf_entry_handler(self, handler: Callable[[], None]) -> None:
        """Connect the remove acf entry action handler."""
        raise NotImplementedError

    @abstractmethod
    def connect_toggle_console_tab_handler(
        self, handler: Callable[[bool], None]
    ) -> None:
        """Connect the toggle console tab action handler."""
        raise NotImplementedError

    @abstractmethod
    def connect_exit_handler(self, handler: Callable[[], None]) -> None:
        """Connect the exit action handler."""
        raise NotImplementedError

    @abstractmethod
    def connect_theme_change_handler(self, handler: Callable[[str], None]) -> None:
        """Connect the theme change action handler."""
        raise NotImplementedError

    @abstractmethod
    def update_theme_checkmarks(self, current_theme: str) -> None:
        """Update the theme menu checkmarks to reflect the current theme."""
        raise NotImplementedError

    @abstractmethod
    def connect_about_handler(self, handler: Callable[[], None]) -> None:
        """Connect the about action handler."""
        raise NotImplementedError

    @abstractmethod
    def set_console_tab_checked(self, checked: bool) -> None:
        """Set the checked state of the console tab menu action."""
        raise NotImplementedError


class ITabCoordinator(ABC):
    """Interface for coordinating tab management."""

    server_source: Any

    @abstractmethod
    def setup_tabs(self, tab_widget: Any) -> None:
        """Set up the tabs in the given tab widget."""
        raise NotImplementedError

    @abstractmethod
    def create_server_browser_tab(self, ctx: Any = None) -> Any:
        """Create and return the server browser tab."""
        raise NotImplementedError

    @abstractmethod
    def get_server_browser_tab(self) -> Any | None:
        """Get the server browser tab, if any."""
        raise NotImplementedError

    @abstractmethod
    def setup_console_tab(self, console_widget: Any, tab_widget: Any) -> None:
        """Set up the console tab in the given tab widget."""
        raise NotImplementedError

    @abstractmethod
    def toggle_console_tab_visibility(self, tab_widget: Any, show: bool) -> None:
        """Show or hide the console tab in the tab widget."""
        raise NotImplementedError


class IThemeController(ABC):
    """Interface for theme management."""

    @abstractmethod
    def apply_initial_theme(self) -> None:
        """Apply the initial application theme."""
        raise NotImplementedError


__all__ = [
    "IMenuBarManager",
    "IStatusBarManager",
    "ITabCoordinator",
    "IThemeController",
    "MenuBarManager",
    "StatusBarManager",
    "TabCoordinator",
    "ThemeController",
]
