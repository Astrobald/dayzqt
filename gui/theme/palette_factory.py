"""QPalette builders for the resolved application theme.

Each builder reads the installed :class:`ThemePalette` (via
:func:`gui.theme.colors.current_palette`) and produces the ``QPalette`` that
Fusion uses to paint native widgets. The input surface (:func:`input_surface`)
is shared by the dark and light palettes so checkbox/radio indicators stay
visible.
"""

import dataclasses
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPalette

from gui.theme.colors import ThemePalette, build_palette, current_palette
from gui.theme.palette_engine import PaletteEngine

__all__ = [
    "build_dark_palette",
    "build_light_palette",
    "build_native_palette",
    "input_surface",
    "theme_palette_from_qpalette",
]


def input_surface(colors: ThemePalette) -> QColor:
    """Return the palette Base role: the fill Fusion gives input fields.

    One step away from Window so the checkbox/radio indicators, which
    Fusion also paints with Base, stay visible on the window surface.
    """
    if colors.is_dark:
        return QColor(colors.SURFACE0)
    return QColor(colors.PURE_WHITE)


def build_dark_palette() -> QPalette:
    """Build a dark Fusion palette from the installed theme colors."""
    colors = current_palette()
    palette = QPalette()
    bg = QColor(colors.BASE)
    text = QColor(colors.TEXT)
    accent = QColor(colors.HIGHLIGHT)
    disabled_bg = QColor(colors.SURFACE0)
    disabled_button_fill = QColor(colors.DISABLED_FILL)
    disabled_text = QColor(colors.SUBTEXT0)
    dark = QColor("#000000")
    # Fusion paints checkbox/radio indicators with Base. Keeping Base equal
    # to Window makes unchecked indicators vanish into the background, so
    # the input surface is kept one step lighter than the window.
    input_bg = input_surface(colors)

    palette.setColor(QPalette.ColorRole.Window, bg)
    palette.setColor(QPalette.ColorRole.WindowText, text)
    palette.setColor(QPalette.ColorRole.Base, input_bg)
    palette.setColor(QPalette.ColorRole.AlternateBase, input_bg)
    palette.setColor(QPalette.ColorRole.Text, text)
    palette.setColor(QPalette.ColorRole.Button, bg)
    palette.setColor(QPalette.ColorRole.ButtonText, text)
    palette.setColor(QPalette.ColorRole.ToolTipBase, bg)
    palette.setColor(QPalette.ColorRole.ToolTipText, text)
    palette.setColor(QPalette.ColorRole.Highlight, accent)
    palette.setColor(
        QPalette.ColorRole.HighlightedText,
        QColor(PaletteEngine.contrast_text(colors.HIGHLIGHT)),
    )
    palette.setColor(QPalette.ColorRole.Link, accent)
    palette.setColor(QPalette.ColorRole.LinkVisited, accent)
    # Qt's default PlaceholderText is black, which is invisible on dark
    # surfaces; SUBTEXT0 keeps hints readable without competing with input.
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(colors.SUBTEXT0))

    palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.Window, disabled_bg
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, disabled_text
    )
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Base, disabled_bg)
    palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.AlternateBase, disabled_bg
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, disabled_text
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled,
        QPalette.ColorRole.Button,
        disabled_button_fill,
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, disabled_text
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.ToolTipBase, disabled_bg
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.ToolTipText, disabled_text
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled,
        QPalette.ColorRole.Highlight,
        accent.darker(150),
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled,
        QPalette.ColorRole.HighlightedText,
        disabled_text,
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled,
        QPalette.ColorRole.PlaceholderText,
        disabled_text,
    )

    # The Light role paints bevel highlights (e.g. the bottom edge of
    # document-mode tabs); pure white would draw a glaring line on dark
    # themes, so a subtle raised surface is used instead. Midlight/Mid
    # follow the same surface ramp as the light builder so bevels track
    # the installed theme instead of fixed grays.
    palette.setColor(QPalette.ColorRole.Light, QColor(colors.SURFACE0))
    palette.setColor(QPalette.ColorRole.Midlight, QColor(colors.SURFACE1))
    palette.setColor(QPalette.ColorRole.Dark, dark)
    palette.setColor(QPalette.ColorRole.Mid, QColor(colors.SURFACE0))
    palette.setColor(QPalette.ColorRole.BrightText, Qt.GlobalColor.red)

    return palette


def build_light_palette() -> QPalette:
    """Build a light Fusion palette from the installed theme colors."""
    colors = current_palette()
    palette = QPalette()
    bg = QColor(colors.BASE)
    text = QColor(colors.TEXT)
    accent = QColor(colors.HIGHLIGHT)
    disabled_bg = QColor(colors.SURFACE0)
    disabled_text = QColor(colors.SUBTEXT0)
    light = QColor(colors.PURE_WHITE)
    dark = QColor(colors.TEXT)
    midlight = QColor(colors.SURFACE1)
    mid = QColor(colors.SURFACE0)
    # Same rationale as the dark palette: Base paints the checkbox/radio
    # indicators, so it must differ from Window to stay visible.
    input_bg = input_surface(colors)

    palette.setColor(QPalette.ColorRole.Window, bg)
    palette.setColor(QPalette.ColorRole.WindowText, text)
    palette.setColor(QPalette.ColorRole.Base, input_bg)
    palette.setColor(QPalette.ColorRole.AlternateBase, input_bg)
    palette.setColor(QPalette.ColorRole.Text, text)
    palette.setColor(QPalette.ColorRole.Button, bg)
    palette.setColor(QPalette.ColorRole.ButtonText, text)
    palette.setColor(QPalette.ColorRole.ToolTipBase, light)
    palette.setColor(QPalette.ColorRole.ToolTipText, dark)
    palette.setColor(QPalette.ColorRole.Highlight, accent)
    palette.setColor(
        QPalette.ColorRole.HighlightedText,
        QColor(PaletteEngine.contrast_text(colors.HIGHLIGHT)),
    )
    palette.setColor(QPalette.ColorRole.Link, accent)
    palette.setColor(QPalette.ColorRole.LinkVisited, accent)
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(colors.SUBTEXT0))

    palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.Window, disabled_bg
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, disabled_text
    )
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Base, disabled_bg)
    palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.AlternateBase, disabled_bg
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, disabled_text
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.Button, disabled_bg
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, disabled_text
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.ToolTipBase, disabled_bg
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.ToolTipText, disabled_text
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled,
        QPalette.ColorRole.Highlight,
        accent.lighter(150),
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled,
        QPalette.ColorRole.HighlightedText,
        disabled_text,
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled,
        QPalette.ColorRole.PlaceholderText,
        disabled_text,
    )

    palette.setColor(QPalette.ColorRole.Light, light)
    palette.setColor(QPalette.ColorRole.Midlight, midlight)
    palette.setColor(QPalette.ColorRole.Dark, dark)
    palette.setColor(QPalette.ColorRole.Mid, mid)
    palette.setColor(QPalette.ColorRole.BrightText, Qt.GlobalColor.red)

    return palette


def _role_color(qpalette: QPalette, role: QPalette.ColorRole) -> QColor | None:
    """Return the active-group color for ``role``, or None when invalid."""
    color = qpalette.color(role)
    return color if color.isValid() else None


def theme_palette_from_qpalette(
    qpalette: QPalette, is_dark: bool, accent_color: str | None
) -> ThemePalette:
    """Derive a :class:`ThemePalette` from a style's own ``QPalette``.

    Native mode samples ``QStyle.standardPalette()`` so the QSS follows the
    colors of the Qt style in use (Breeze, Oxygen, ...) instead of the fixed
    DayZQt grays. Semantic colors (status, logging, text accents) keep the
    values of :func:`build_palette`; only the neutral surface/text ramp is
    sampled. When no system accent is provided, the style's own highlight
    becomes the accent so buttons and selections stay coherent.
    """
    base = build_palette(is_dark, accent_color)
    window_color = _role_color(qpalette, QPalette.ColorRole.Window)
    if window_color is None:
        window_color = QColor(base.BASE)
    window = window_color.name()

    text_color = _role_color(qpalette, QPalette.ColorRole.WindowText)
    text = (
        text_color.name()
        if text_color is not None
        else PaletteEngine.contrast_text(window)
    )

    highlight_color = _role_color(qpalette, QPalette.ColorRole.Highlight)
    sampled_highlight = (
        highlight_color.name() if highlight_color is not None else base.HIGHLIGHT
    )
    placeholder = _role_color(qpalette, QPalette.ColorRole.PlaceholderText)
    subtext0 = (
        placeholder.name()
        if placeholder is not None
        else PaletteEngine.mix_hex(text, window, 0.55)
    )

    def lifted(ratio: float) -> str:
        return PaletteEngine.mix_hex(window, text, ratio)

    def darkened(ratio: float) -> str:
        return PaletteEngine.mix_hex(window, "#000000", ratio)

    overrides: dict[str, Any] = {
        "BASE": window,
        "TEXT": text,
        "HIGHLIGHT": accent_color or sampled_highlight,
        "accent_color": accent_color or sampled_highlight,
        "MANTLE": lifted(0.03),
        "CRUST": darkened(0.12) if is_dark else window,
        "SURFACE0": lifted(0.10),
        "SURFACE1": lifted(0.16),
        "SURFACE2": lifted(0.22),
        "OVERLAY0": lifted(0.05),
        "OVERLAY1": lifted(0.10),
        "OVERLAY2": lifted(0.16),
        "DISABLED_FILL": lifted(0.12),
        "SETTINGS_SURFACE": lifted(0.05),
        "FRAME_COLOR": darkened(0.35) if is_dark else lifted(0.35),
        "GRAY": PaletteEngine.mix_hex(text, window, 0.5),
        "GRAY_DARK": PaletteEngine.mix_hex(text, window, 0.7),
        "SUBTEXT0": subtext0,
        "SUBTEXT1": PaletteEngine.mix_hex(text, window, 0.3),
        "PLACEHOLDER_FG": subtext0,
        "LIST_BACKGROUND": window,
        "LIST_ALTERNATE_BACKGROUND": lifted(0.04),
        "LIST_GRID_COLOR": lifted(0.07),
        "TOOLTIP_FOREGROUND": text,
        "CONSOLE_BG": darkened(0.30) if is_dark else "#ffffff",
        "CONSOLE_FG": text,
        "CONSOLE_BORDER": lifted(0.30),
    }
    return dataclasses.replace(base, **overrides)


def build_native_palette() -> QPalette:
    """Build a Fusion palette for the native theme.

    Reads the installed palette, which is set before calling this function
    via install_palette(build_palette(is_dark, accent_color)).
    """
    colors = current_palette()
    if not colors.is_dark:
        palette = QPalette()
        palette.setColor(QPalette.ColorRole.Highlight, QColor(colors.HIGHLIGHT))
        palette.setColor(
            QPalette.ColorRole.HighlightedText,
            QColor(PaletteEngine.contrast_text(colors.HIGHLIGHT)),
        )
        return palette
    return build_dark_palette()
