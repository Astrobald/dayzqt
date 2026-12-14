"""Centralizes color definitions used across the application.

The theme lives in an immutable :class:`ThemePalette`. No caller can mutate a
colour in place: a theme change swaps the whole palette in one assignment via
:func:`install_palette`, and every reader goes through
:func:`current_palette`.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any


@dataclass(frozen=True)
class ThemePalette:
    """Immutable set of colours for one resolved theme.

    Surface hierarchy (Catppuccin):

    CRUST  → outermost window edge / title-bar inactive frame (unused in practice)
    MANTLE → secondary surface; SettingsWindow scrollable surface color
    BASE   → main window background, dialog background; source of the native
             input frame (Fusion outlines inputs with Window.darker(140))
    OVERLAY1→ QGroupBox/QSeparator borders
    OVERLAY2→ QSplitter handle background, hover states
    DISABLED_FILL → disabled button fill, kept distinct from SURFACE0
    SURFACE0 → input field fill (dark) / list alternate rows, OVERLAY1 dark
              / table grid
    SURFACE1 → table alternate rows, table header
    SURFACE2 → table item hover background
    OVERLAY0 → OVERLAY0 dark / dialog border
    TEXT     → primary text throughout

    Some fields (``MOD_STATUS_*``, ``MOD_UNUSED_*``, ``PLAYER_*``) have no
    internal consumer today; they are kept as extension slots so JSON themes
    can still define them without being rejected by the registry.

    The same applies to the ``LOGGING_BRIGHT_*`` fields (the bright ANSI
    colours currently mirror their base ``LOGGING_*`` colours), to
    ``GRAY_DARK``, and to ``TEXT_COLOR_BLUE``/``TEXT_COLOR_CYAN``/
    ``TEXT_COLOR_PURPLE``/``TEXT_COLOR_YELLOW`` (the other ``TEXT_COLOR_*``
    fields are consumed). ``TOOLTIP_BACKGROUND`` is optional: ``None`` means
    the tooltip stylesheet derives its background from the surface and
    highlight colours.
    """

    is_dark: bool = True
    accent_color: str | None = None

    BASE: str = "#222226"
    BLUE: str = "#2196f3"
    CONSOLE_BG: str | None = "#2b2b2b"
    CONSOLE_BORDER: str | None = "#444"
    CONSOLE_CRITICAL: str = "#ce93d8"
    CONSOLE_DEBUG: str = "#4dd0e1"
    CONSOLE_ERROR: str = "#ef5350"
    CONSOLE_FG: str | None = "#f0f0f0"
    CONSOLE_INFO: str = "#f0f0f0"
    CONSOLE_TRACE: str = "#9e9e9e"
    CONSOLE_WARNING: str = "#ffca28"
    CRUST: str = "#1e1e1e"
    CYAN: str = "#00bcd4"
    DISABLED_FILL: str = "#3d3d3d"
    FRAME_COLOR: str = "#808080"
    GRAY: str = "#808080"
    GRAY_DARK: str = "#888888"
    GREEN: str = "#4caf50"
    HIGHLIGHT: str = "#007acc"
    LIST_ALTERNATE_BACKGROUND: str = "#26262a"
    LIST_BACKGROUND: str = "#222226"
    LIST_GRID_COLOR: str = "#2e2e33"
    LOGGING_BLACK: str = "#000000"
    LOGGING_BLUE: str = "#2196f3"
    LOGGING_BRIGHT_BLACK: str = "#808080"
    LOGGING_BRIGHT_BLUE: str = "#8080FF"
    LOGGING_BRIGHT_CYAN: str = "#80FFFF"
    LOGGING_BRIGHT_GREEN: str = "#FF8080"
    LOGGING_BRIGHT_MAGENTA: str = "#FF80FF"
    LOGGING_BRIGHT_RED: str = "#FF8080"
    LOGGING_BRIGHT_WHITE: str = "#E0E0E0"
    LOGGING_BRIGHT_YELLOW: str = "#FFFF80"
    LOGGING_CYAN: str = "#00bcd4"
    LOGGING_GREEN: str = "#4caf50"
    LOGGING_MAGENTA: str = "#9c27b0"
    LOGGING_RED: str = "#f44336"
    LOGGING_WHITE: str = "#FFFFFF"
    LOGGING_YELLOW: str = "#ffeb3b"
    MAGENTA: str = "#9c27b0"
    MANTLE: str = "#252526"
    MOD_STATUS_GHOST: str = "#808080"
    MOD_STATUS_INSTALLED: str | None = "#4caf50"
    MOD_STATUS_RELIC: str | None = "#ce93d8"
    MOD_STATUS_UPDATE: str = "#ff8c00"
    MOD_UNUSED_BG: str | None = "#3a3a2a"
    MOD_UNUSED_FG: str | None = "#a0a090"
    ORANGE: str = "#ff8c00"
    OVERLAY0: str = "#2d2d2d"
    OVERLAY1: str = "#3d3d3d"
    OVERLAY2: str = "#4d4d4d"
    PLACEHOLDER_FG: str = "#808080"
    PLAYER_HIDDEN_NAME_COLOR: str | None = "#808080"
    PLAYER_NOTE_COLOR: str | None = "#808080"
    PRIMARY: str = "#007acc"
    PURE_BLACK: str = "#000000"
    PURE_WHITE: str = "#ffffff"
    RED: str = "#f44336"
    SECONDARY: str = "#808080"
    SERVER_LIST_FAVORITE_BG: tuple[int, int, int, int] | None = None
    SERVER_LIST_FAVORITE_FG: tuple[int, int, int] | None = None
    SETTINGS_SURFACE: str = "#2c2c30"
    SUBTEXT0: str = "#808080"
    SUBTEXT1: str = "#b3b3b3"
    SURFACE0: str = "#3d3d3d"
    SURFACE1: str = "#4d4d4d"
    SURFACE2: str = "#5d5d5d"
    TEXT: str = "#f0f0f0"
    TEXT_COLOR_BLUE: str = "#2196f3"
    TEXT_COLOR_CYAN: str = "#00bcd4"
    TEXT_COLOR_GREEN: str = "#4caf50"
    TEXT_COLOR_ORANGE: str = "#ff8c00"
    TEXT_COLOR_PURPLE: str = "#9c27b0"
    TEXT_COLOR_RED: str = "#f44336"
    TEXT_COLOR_YELLOW: str = "#ffeb3b"
    TOOLTIP_BACKGROUND: str | None = None
    TOOLTIP_FOREGROUND: str = "#ffffff"
    YELLOW: str = "#ffeb3b"


def build_palette(is_dark: bool, accent_color: str | None = None) -> ThemePalette:
    """Build the palette for a theme. Pure: nothing outside it is modified.

    Args:
        is_dark: True for a dark theme, False for a light one.
        accent_color: System accent colour of the Native theme, if any.

    Returns:
        The frozen palette for this theme.

    """
    overrides: dict[str, Any] = {}
    if is_dark:
        overrides["ORANGE"] = "#ff8c00"
        overrides["GRAY"] = "#808080"
        overrides["GRAY_DARK"] = "#888888"
        overrides["BASE"] = "#222226"
        overrides["TEXT"] = "#f0f0f0"
        overrides["TEXT_COLOR_GREEN"] = "#66bb6a"
        overrides["TEXT_COLOR_RED"] = "#ef5350"
        overrides["TEXT_COLOR_ORANGE"] = "#ffa726"
        overrides["MOD_STATUS_RELIC"] = "#ce93d8"
        overrides["MOD_STATUS_INSTALLED"] = "#66bb6a"
        overrides["MOD_UNUSED_BG"] = None
        overrides["MOD_UNUSED_FG"] = None
        overrides["SERVER_LIST_FAVORITE_BG"] = None
        overrides["SERVER_LIST_FAVORITE_FG"] = None
        overrides["TOOLTIP_FOREGROUND"] = "#f0f0f0"
        overrides["SURFACE0"] = "#3d3d3d"
        overrides["DISABLED_FILL"] = "#3d3d3d"
        overrides["SURFACE1"] = "#4d4d4d"
        overrides["SURFACE2"] = "#5d5d5d"
        overrides["OVERLAY0"] = "#2d2d2d"
        overrides["OVERLAY1"] = "#3d3d3d"
        overrides["OVERLAY2"] = "#4d4d4d"
        overrides["SUBTEXT0"] = "#808080"
        overrides["SUBTEXT1"] = "#b3b3b3"
        overrides["FRAME_COLOR"] = "#1a1a1a"
        overrides["MANTLE"] = "#252526"
        overrides["CRUST"] = "#1e1e1e"
        overrides["LIST_BACKGROUND"] = "#222226"
        overrides["LIST_ALTERNATE_BACKGROUND"] = "#26262a"
        overrides["LIST_GRID_COLOR"] = "#2e2e33"
        overrides["SETTINGS_SURFACE"] = "#2c2c30"
        overrides["CONSOLE_BG"] = "#222226"
        overrides["CONSOLE_FG"] = "#f0f0f0"
        overrides["CONSOLE_BORDER"] = "#444444"
        overrides["CONSOLE_TRACE"] = "#9e9e9e"
        overrides["CONSOLE_DEBUG"] = "#4dd0e1"
        overrides["CONSOLE_INFO"] = "#f0f0f0"
        overrides["CONSOLE_WARNING"] = "#ffca28"
        overrides["CONSOLE_ERROR"] = "#ef5350"
        overrides["CONSOLE_CRITICAL"] = "#ce93d8"
        overrides["PLAYER_NOTE_COLOR"] = None
        overrides["PLAYER_HIDDEN_NAME_COLOR"] = None
    else:
        overrides["ORANGE"] = "#e65100"
        overrides["GRAY"] = "#757575"
        overrides["GRAY_DARK"] = "#616161"
        overrides["BASE"] = "#f5f5f5"
        overrides["TEXT"] = "#333333"
        overrides["TEXT_COLOR_GREEN"] = "#2e7d32"
        overrides["TEXT_COLOR_RED"] = "#c62828"
        overrides["TEXT_COLOR_ORANGE"] = "#e65100"
        overrides["MOD_STATUS_RELIC"] = "#ce93d8"
        overrides["MOD_STATUS_INSTALLED"] = "#66bb6a"
        overrides["MOD_UNUSED_BG"] = None
        overrides["MOD_UNUSED_FG"] = None
        overrides["SERVER_LIST_FAVORITE_BG"] = None
        overrides["SERVER_LIST_FAVORITE_FG"] = None
        overrides["TOOLTIP_FOREGROUND"] = "#000000"
        overrides["SURFACE0"] = "#dbdbdb"
        overrides["DISABLED_FILL"] = "#f5f5f5"
        overrides["SURFACE1"] = "#e0e0e0"
        overrides["SURFACE2"] = "#f2f2f4"
        overrides["OVERLAY0"] = "#f5f5f5"
        overrides["OVERLAY1"] = "#eeeeee"
        overrides["OVERLAY2"] = "#e0e0e0"
        overrides["SUBTEXT0"] = "#808080"
        overrides["SUBTEXT1"] = "#555555"
        overrides["FRAME_COLOR"] = "#a0a0a0"
        overrides["MANTLE"] = "#fafafa"
        overrides["CRUST"] = "#f5f5f5"
        overrides["LIST_BACKGROUND"] = "#ffffff"
        overrides["LIST_ALTERNATE_BACKGROUND"] = "#fafafa"
        overrides["LIST_GRID_COLOR"] = "#dcdcdc"
        overrides["SETTINGS_SURFACE"] = "#f5f5f5"
        overrides["CONSOLE_BG"] = "#f5f5f5"
        overrides["CONSOLE_FG"] = "#333333"
        overrides["CONSOLE_BORDER"] = "#cccccc"
        overrides["CONSOLE_TRACE"] = "#6b6b6b"
        overrides["CONSOLE_DEBUG"] = "#00708a"
        overrides["CONSOLE_INFO"] = "#333333"
        overrides["CONSOLE_WARNING"] = "#8a5a00"
        overrides["CONSOLE_ERROR"] = "#b3261e"
        overrides["CONSOLE_CRITICAL"] = "#8e24aa"
        overrides["PLAYER_NOTE_COLOR"] = None
        overrides["PLAYER_HIDDEN_NAME_COLOR"] = None
    if accent_color:
        overrides["HIGHLIGHT"] = accent_color
    return ThemePalette(is_dark=is_dark, accent_color=accent_color, **overrides)


_current: ThemePalette = ThemePalette()


def current_palette() -> ThemePalette:
    """Return the palette currently installed."""
    return _current


def install_palette(palette: ThemePalette) -> None:
    """Install ``palette`` as the current theme, in a single assignment."""
    global _current
    _current = palette


def install_favorite_colors(
    background: tuple[int, int, int, int] | None,
    foreground: tuple[int, int, int] | None,
) -> None:
    """Install the favorite-row tints derived from the current palette."""
    global _current
    _current = replace(
        _current,
        SERVER_LIST_FAVORITE_BG=background,
        SERVER_LIST_FAVORITE_FG=foreground,
    )


def install_highlight(color: str) -> None:
    """Install the accent colour used for selections and focus rings."""
    global _current
    _current = replace(_current, HIGHLIGHT=color)


def theme_primary_color() -> str:
    """Return the theme's primary accent as a ``#rrggbb`` string.

    Palettes declaring an ``accent_color`` (Native, or a JSON theme with an
    explicit accent) use ``HIGHLIGHT``; every other theme uses ``PRIMARY``.
    """
    palette = current_palette()
    if palette.accent_color is not None:
        return palette.HIGHLIGHT
    return palette.PRIMARY


def theme_text_color() -> str:
    """Return the theme's primary text color as a ``#rrggbb`` string."""
    return current_palette().TEXT


#: Fixed fill colour shared by the right-panel action button and global progress bars.
ACTION_BUTTON_COLOR: str = "#007acc"


def action_button_color() -> str:
    """Return the fill colour for the right-panel action button and progress bars.

    Palettes declaring an ``accent_color`` use it; every other theme uses
    the fixed :data:`ACTION_BUTTON_COLOR`.
    """
    palette = current_palette()
    if palette.accent_color is not None:
        return palette.accent_color
    return ACTION_BUTTON_COLOR
