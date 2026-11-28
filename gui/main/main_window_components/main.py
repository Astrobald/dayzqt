"""Main window components main module.

This module provides the interfaces and main classes for the main window
component managers, orchestrating the status bar, menu bar, tabs, and theme.
"""

from __future__ import annotations

from core.utils.safe_logging import get_safe_logger
from gui.main.main_window_components.menu_bar import IMenuBarManager, MenuBarManager
from gui.main.main_window_components.status_bar import (
    IStatusBarManager,
    StatusBarManager,
)
from gui.main.main_window_components.tab_coordinator import (
    ITabCoordinator,
    TabCoordinator,
)
from gui.main.main_window_components.theme_controller import (
    IThemeController,
    ThemeController,
)

logger = get_safe_logger(__name__)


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
