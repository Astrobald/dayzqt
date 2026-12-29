"""Theming widgets and helpers built on top of the ``gui.theme`` engine.

This package hosts the presentation-layer consumers of the theme engine:
the theme manager widget and the font utilities. The palette engine
itself stays in :mod:`gui.theme`.
"""

from .font_utils import (
    FontManager,
    get_console_font_css,
    get_console_font_size,
    get_font_css,
    get_font_manager,
    get_header_font_css,
    get_monospace_font_css,
    get_system_font_css,
    get_system_font_size,
    get_title_font_css,
    initialize_font_manager,
)
from .theme_manager import IThemeManager, ThemeManager, get_available_themes

__all__ = [
    "FontManager",
    "IThemeManager",
    "ThemeManager",
    "get_available_themes",
    "get_console_font_css",
    "get_console_font_size",
    "get_font_css",
    "get_font_manager",
    "get_header_font_css",
    "get_monospace_font_css",
    "get_system_font_css",
    "get_system_font_size",
    "get_title_font_css",
    "initialize_font_manager",
]
