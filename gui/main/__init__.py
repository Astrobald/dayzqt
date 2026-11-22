"""Main GUI components module for DayZQt interface.

This module provides the core GUI components for the DayZQt main interface including
the main window, settings management, and supporting UI infrastructure.

Key Components:
    - MainWindow: Primary application interface with tabbed layout.
    - MainWindowComponents: Specialized UI managers (status, menu, tabs, themes).
    - SettingsWindow: Comprehensive configuration interface.

Architecture:
    - MainWindow: Root widget containing all application UI elements.
    - Component Managers: Controllers for menu, status, tabs, themes.
    - Settings System: Modular configuration pages with validation.
    - Event Coordination: Signal/slot communication between components.
"""

from .main_window import MainWindow
from .main_window_components import (
    IMenuBarManager,
    IStatusBarManager,
    ITabCoordinator,
    IThemeController,
    MenuBarManager,
    StatusBarManager,
    TabCoordinator,
    ThemeController,
)
from .settings_window import SettingsWindow

__all__ = [
    "IMenuBarManager",
    "IStatusBarManager",
    "ITabCoordinator",
    "IThemeController",
    "MainWindow",
    "MenuBarManager",
    "SettingsWindow",
    "StatusBarManager",
    "TabCoordinator",
    "ThemeController",
]
