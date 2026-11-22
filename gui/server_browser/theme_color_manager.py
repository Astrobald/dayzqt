"""Theme Color Manager for Server Status.

This module provides theme-based color management for server UI elements,
extracted from selected_server_components to break cyclic import with
server_display_formatter.
"""

from PyQt6.QtWidgets import QLabel

from gui.server_browser.input_validator import InputValidator
from gui.theme.colors import ThemePalette


class ServerThemeColorManager:
    """Centralized color management for selected server components.

    Every method takes the palette to paint from: these helpers are static, so
    the caller owns the choice and no colour is resolved from global state.
    """

    @staticmethod
    def _set_label_color(label: QLabel, color: str | None) -> None:
        """Set label color safely with fallback to default.

        Note: Only text color is applied, no background or border color.
        This prevents contrast issues with the theme's selection color.
        """
        if color:
            # Only set text color with transparent background
            label.setStyleSheet(f"color: {color}; background: transparent;")
        else:
            # Clear color but keep transparent background
            label.setStyleSheet("background: transparent;")

    @staticmethod
    def update_vac_color(
        palette: ThemePalette, label: QLabel, vac_status: bool | None
    ) -> None:
        """Update VAC status label color.

        Args:
            palette: Theme to take the semantic colours from.
            label: Label to repaint.
            vac_status: Whether the server is VAC secured.

        """
        if vac_status is True:
            ServerThemeColorManager._set_label_color(label, palette.TEXT_COLOR_GREEN)
        elif vac_status is False:
            ServerThemeColorManager._set_label_color(label, palette.TEXT_COLOR_RED)
        else:
            ServerThemeColorManager._set_label_color(label, None)

    @staticmethod
    def update_password_color(
        palette: ThemePalette, label: QLabel, passworded: bool | None
    ) -> None:
        """Update password-protection label color.

        Args:
            palette: Theme to take the semantic colours from.
            label: Label to repaint.
            passworded: Whether the server requires a password.

        """
        if passworded is True:
            ServerThemeColorManager._set_label_color(label, palette.TEXT_COLOR_ORANGE)
        else:
            ServerThemeColorManager._set_label_color(label, None)

    @staticmethod
    def update_status_color(palette: ThemePalette, label: QLabel, status: str) -> None:
        """Update server status label color.

        Args:
            palette: Theme to take the semantic colours from.
            label: Label to repaint.
            status: Server status as reported by the API.

        """
        status_lower = status.lower()
        if status_lower == "online":
            ServerThemeColorManager._set_label_color(label, palette.TEXT_COLOR_GREEN)
        elif status_lower == "offline":
            ServerThemeColorManager._set_label_color(label, palette.TEXT_COLOR_RED)
        else:
            ServerThemeColorManager._set_label_color(label, None)

    @staticmethod
    def update_ping_color(
        palette: ThemePalette, label: QLabel, ping_value: int | None
    ) -> None:
        """Update ping label color based on value.

        Args:
            palette: Theme to take the semantic colours from.
            label: Label to repaint.
            ping_value: Round-trip time in milliseconds.

        """
        ping_int = InputValidator.safe_int_conversion(ping_value, 0, "ping")

        if ping_int < 100:
            ServerThemeColorManager._set_label_color(label, palette.TEXT_COLOR_GREEN)
        elif ping_int < 200:
            ServerThemeColorManager._set_label_color(label, palette.TEXT_COLOR_ORANGE)
        else:
            ServerThemeColorManager._set_label_color(label, palette.TEXT_COLOR_RED)
