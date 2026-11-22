"""GUI Constants - Centralized Application Values.

This module defines constants used across GUI components to ensure
consistency and avoid duplication. Values are categorized by usage context.
"""

from core.config.default_config import DefaultConfig


class UIConstants:
    """Static class containing UI dimension constants.

    Centralizes magic numbers for consistent styling across the application.
    """

    TITLE_BAR_HEIGHT = DefaultConfig.WIDGET_TITLE_BAR_HEIGHT
    TITLE_BAR_BUTTON_SIZE = DefaultConfig.WIDGET_TITLE_BAR_BUTTON_SIZE
    TITLE_BAR_ICON_SIZE = DefaultConfig.WIDGET_TITLE_BAR_ICON_SIZE
    TITLE_BAR_LAYOUT_MARGIN_LEFT = DefaultConfig.WIDGET_TITLE_BAR_LAYOUT_MARGIN_LEFT
    TITLE_BAR_ICON_SPACING = DefaultConfig.WIDGET_TITLE_BAR_ICON_SPACING

    DIALOG_CONTENT_MARGIN = 20
    DIALOG_CONTENT_SPACING = 10

    APP_FRAME_INSET = 4
    APP_FRAME_OBJECT_NAME = "app-frame"
    DIALOG_FRAME_OBJECT_NAME = "dialog-frame"
