"""Palette color calculation engine — testable color utilities.

Qt-based color helpers that compute contrast ratios, blend colors, shade
colors, and detect unresolved QSS placeholders.

These functions operate on plain ``#rrggbb`` strings or :class:`~PyQt6.QtGui.QColor`
objects. The engine lives in the presentation layer: nothing in ``core/``
imports it.
"""

import math
import re

from PyQt6.QtGui import QColor

__all__ = ["PaletteEngine"]

#: Luminance below which a color counts as dark for theme detection.
DARK_LUMINANCE_THRESHOLD = 0.5

#: Luminance threshold used by :meth:`PaletteEngine.contrast_text`.
CONTRAST_LUMINANCE_THRESHOLD = 0.55


class PaletteEngine:
    """Pure color-calculation utilities for palette and stylesheet generation.

    All methods are static and accept only plain strings (hex colors or
    CSS/QSS text), making them trivially testable without a GUI context.
    """

    @staticmethod
    def hex_to_rgb_tuple(hex_color: str) -> tuple[int, int, int]:
        """Convert hex color string to RGB tuple."""
        clean = hex_color.lstrip("#")
        return (
            int(clean[0:2], 16),
            int(clean[2:4], 16),
            int(clean[4:6], 16),
        )

    @staticmethod
    def hex_to_rgba_tuple(
        hex_color: str, alpha: float = 1.0
    ) -> tuple[int, int, int, int]:
        """Convert hex color string to RGBA tuple with alpha (0.0-1.0)."""
        r, g, b = PaletteEngine.hex_to_rgb_tuple(hex_color)
        return (r, g, b, round(alpha * 255))

    @staticmethod
    def relative_luminance(red: int, green: int, blue: int) -> float:
        """Return the perceived luminance of an RGB color in ``[0.0, 1.0]``."""
        return (0.299 * red + 0.587 * green + 0.114 * blue) / 255.0

    @staticmethod
    def is_dark_rgb(red: int, green: int, blue: int) -> bool:
        """Return True when the RGB color counts as dark for theming."""
        return (
            PaletteEngine.relative_luminance(red, green, blue)
            < DARK_LUMINANCE_THRESHOLD
        )

    @staticmethod
    def shade_hex(hex_color: str, factor: float) -> str:
        """Scale a ``#rrggbb`` color by ``factor`` for hover/press shades."""
        hex_color = hex_color.lstrip("#")
        if len(hex_color) != 6:
            return hex_color
        red = max(0, min(255, int(int(hex_color[0:2], 16) * factor)))
        green = max(0, min(255, int(int(hex_color[2:4], 16) * factor)))
        blue = max(0, min(255, int(int(hex_color[4:6], 16) * factor)))
        return f"#{red:02x}{green:02x}{blue:02x}"

    @staticmethod
    def contrast_text(hex_color: str) -> str:
        """Return white or black text depending on background luminance."""
        hex_color = hex_color.lstrip("#")
        if len(hex_color) != 6:
            return "#000000"
        red = int(hex_color[0:2], 16)
        green = int(hex_color[2:4], 16)
        blue = int(hex_color[4:6], 16)
        luminance = PaletteEngine.relative_luminance(red, green, blue)
        return "#ffffff" if luminance < CONTRAST_LUMINANCE_THRESHOLD else "#000000"

    @staticmethod
    def mix_hex(hex_color: str, other_hex: str, ratio: float) -> str:
        """Blend ``hex_color`` toward ``other_hex`` by ``ratio`` (0.0 to 1.0)."""
        ratio = max(0.0, min(1.0, ratio))
        first = hex_color.lstrip("#")
        second = other_hex.lstrip("#")
        if len(first) != 6 or len(second) != 6:
            return hex_color
        channels = []
        for offset in (0, 2, 4):
            start = int(first[offset : offset + 2], 16)
            end = int(second[offset : offset + 2], 16)
            channels.append(round(start + (end - start) * ratio))
        return "#" + "".join(f"{channel:02x}" for channel in channels)

    @staticmethod
    def rgba(hex_color: str, alpha: float) -> str:
        """Build a CSS ``rgba()`` string from a ``#rrggbb`` color."""
        value = hex_color.lstrip("#")
        if len(value) != 6:
            return hex_color
        red = int(value[0:2], 16)
        green = int(value[2:4], 16)
        blue = int(value[4:6], 16)
        return f"rgba({red}, {green}, {blue}, {alpha:g})"

    @staticmethod
    def find_unresolved_placeholders(stylesheet: str) -> list[str]:
        """Return the ``{placeholder}`` tokens left in a stylesheet.

        Qt discards the whole stylesheet when it meets an invalid token, so an
        unresolved placeholder silently drops every rule of the theme.
        """
        return sorted(set(re.findall(r"\{[a-z0-9_]+\}", stylesheet)))

    @staticmethod
    def get_wcag_luminance(color: QColor) -> float:
        """Calculate relative luminance according to WCAG 2.1.

        Args:
            color: QColor to analyze.

        Returns:
            Relative luminance value between 0.0 and 1.0.

        """

        def _channel_luminance(channel: float) -> float:
            """Convert sRGB channel to linear RGB."""
            if channel <= 0.03928:
                return channel / 12.92
            return math.pow((channel + 0.055) / 1.055, 2.4)

        r = _channel_luminance(color.red() / 255.0)
        g = _channel_luminance(color.green() / 255.0)
        b = _channel_luminance(color.blue() / 255.0)

        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    @staticmethod
    def get_contrast_ratio(luminance1: float, luminance2: float) -> float:
        """Calculate contrast ratio according to WCAG 2.1.

        Args:
            luminance1: Relative luminance of first color.
            luminance2: Relative luminance of second color.

        Returns:
            Contrast ratio (always >= 1.0).

        """
        lighter = max(luminance1, luminance2)
        darker = min(luminance1, luminance2)
        return (lighter + 0.05) / (darker + 0.05)

    @staticmethod
    def get_contrasting_text_color(bg_color: QColor) -> str:
        """Return the best contrasting text color for the given background color.

        Uses WCAG 2.1 contrast ratio to determine whether white or black text
        provides better contrast.

        Args:
            bg_color: Background color to analyze.

        Returns:
            Hex color code for the best contrasting text color.

        """
        bg_luminance = PaletteEngine.get_wcag_luminance(bg_color)
        white_luminance = 1.0
        contrast_with_white = PaletteEngine.get_contrast_ratio(
            bg_luminance, white_luminance
        )
        black_luminance = 0.0
        contrast_with_black = PaletteEngine.get_contrast_ratio(
            bg_luminance, black_luminance
        )
        return "#ffffff" if contrast_with_white >= contrast_with_black else "#000000"
