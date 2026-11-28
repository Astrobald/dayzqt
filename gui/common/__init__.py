"""GUI Common Components - Shared Utilities and Base Classes.

This package contains commonly used GUI components and utilities that are shared
across different parts of the application. These components provide foundational
functionality for UI construction, theming, event handling, and user interaction.

The modules in this package are designed to be reusable and independent of specific
UI sections, making them suitable for use throughout the application.

Modules:
    - base_dialog: Base dialog implementation with common functionality
    - base_settings_page: Base settings page with validation and persistence
    - base_filters_widget: Base filters widget with common filtering operations
    - theme_manager: Theme management and styling utilities
    - async_dialog: Asynchronous dialog handling
    - background_worker: Background task execution utilities
    - constants: Shared GUI constants (UI dimensions, frame object names)
    - console_widget: Console output display widget
    - custom_title_bar: Custom title bar implementation
    - font_utils: Font utility functions
    - input_validator: Input validation utilities
    - launch_coordinator: Game launch coordination
    - log_buffer: Log message buffering
    - log_handler: Log message handling
    - mod_info_manager: Mod information management
    - password_line_edit: Password input field
    - progress_manager: Progress tracking utilities
    - qt_abc: Abstract base classes for Qt components
    - workers: Worker thread utilities
"""

from .async_dialog import AsyncOperationDialog
from .background_worker import (
    TaskExecutor,
    ThreadMonitor,
    Worker,
    WorkerSignals,
    managed_worker,
)

# Import the main classes to make them available at the package level
from .base_dialog import BaseDialog
from .base_filters_widget import BaseFiltersWidget
from .base_settings_page import BaseSettingsPage
from .console_widget import ConsoleWidget
from .constants import UIConstants
from .custom_title_bar import CustomTitleBar
from .font_utils import (
    get_font_css,
    get_header_font_css,
    get_title_font_css,
    initialize_font_manager,
)
from .input_validator import InputValidator
from .launch_coordinator import LaunchCoordinator
from .log_buffer import LogBuffer
from .log_handler import QtLogHandler
from .mod_info_manager import ModInfoManager
from .password_line_edit import PasswordLineEdit
from .progress_manager import ProgressManager
from .qt_abc import QtABCMeta
from .theme_manager import IThemeManager, ThemeManager, get_available_themes

# Define what gets imported with "from gui.common import *"
__all__ = [
    "AsyncOperationDialog",
    "BaseDialog",
    "BaseFiltersWidget",
    "BaseSettingsPage",
    "ConsoleWidget",
    "CustomTitleBar",
    "IThemeManager",
    "InputValidator",
    "LaunchCoordinator",
    "LogBuffer",
    "ModInfoManager",
    "PasswordLineEdit",
    "ProgressManager",
    "QtABCMeta",
    "QtLogHandler",
    "TaskExecutor",
    "ThemeManager",
    "ThreadMonitor",
    "UIConstants",
    "Worker",
    "WorkerSignals",
    "get_available_themes",
    "get_font_css",
    "get_header_font_css",
    "get_title_font_css",
    "initialize_font_manager",
    "managed_worker",
]
