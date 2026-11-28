"""QPalette builders for the resolved application theme.

Each builder reads the installed :class:`ThemePalette` (via
:func:`gui.theme.colors.current_palette`) and produces the ``QPalette`` that
Fusion uses to paint native widgets. The input surface (:func:`input_surface`)
is shared by the dark and light palettes so checkbox/radio indicators stay
visible.
"""

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPalette

from gui.theme.colors import ThemePalette, current_palette
from gui.theme.palette_engine import PaletteEngine

__all__ = [
    "build_dark_palette",
    "build_light_palette",
    "build_native_palette",
    "input_surface",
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
    light = QColor(colors.PURE_WHITE)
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

    palette.setColor(QPalette.ColorRole.Light, light)
    palette.setColor(QPalette.ColorRole.Midlight, QColor("#353535"))
    palette.setColor(QPalette.ColorRole.Dark, dark)
    palette.setColor(QPalette.ColorRole.Mid, QColor("#333333"))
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

    palette.setColor(QPalette.ColorRole.Light, light)
    palette.setColor(QPalette.ColorRole.Midlight, midlight)
    palette.setColor(QPalette.ColorRole.Dark, dark)
    palette.setColor(QPalette.ColorRole.Mid, mid)
    palette.setColor(QPalette.ColorRole.BrightText, Qt.GlobalColor.red)

    return palette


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
