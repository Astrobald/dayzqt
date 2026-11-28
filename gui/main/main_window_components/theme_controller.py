"""Theme controller for the main window.

This module owns the theme controller, including initial theme application
and real-time theme updates when configuration is saved.
"""

from __future__ import annotations

from typing import Any

from core.utils.safe_logging import get_safe_logger
from gui.common.theme_manager import IThemeManager

logger = get_safe_logger(__name__)


class IThemeController:
    """Interface for theme management."""

    def apply_initial_theme(self) -> None:
        """Apply the configured theme when the main window starts."""
        raise NotImplementedError


class ThemeController(IThemeController):
    """Controls theme application and real-time updates.

    Manages theme application based on preferences and handles real-time
    theme changes when configuration is saved.

    Args:
        theme_manager: Manager for applying themes.
        preferences_controller: Controller for application preferences.

    """

    def __init__(
        self, theme_manager: IThemeManager, preferences_controller: Any
    ) -> None:
        """Initialize the theme controller."""
        self.theme_manager = theme_manager
        self.preferences_controller = preferences_controller
        self.preferences_controller.config_saved.connect(self._on_config_saved)

    def apply_initial_theme(self) -> None:
        """Apply the initial theme based on preferences."""
        self.theme_manager.apply_theme()
        self.theme_manager.update_button_style()

    def _on_config_saved(self) -> None:
        """Handle configuration saved signal to apply theme changes in real-time."""
        self.theme_manager.apply_theme()
        self.theme_manager.update_button_style()
