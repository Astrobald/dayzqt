"""Shared styling helper for progress bars.

Keeps every progress bar on the theme primary fill with readable text on
both sides of the chunk boundary, matching the launch action button across
all themes.
"""

from __future__ import annotations

from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QProgressBar, QStyle, QStyleFactory

from gui.theme.colors import action_button_color, theme_text_color
from gui.theme.palette_engine import PaletteEngine

_FUSION_STYLE: QStyle | None = None


def _fusion_style() -> QStyle | None:
    """Return the shared Fusion style, creating it on first use.

    Fusion is the only style that splits the progress-bar text at the
    chunk boundary (``HighlightedText`` over the fill, ``Text`` over the
    groove); native styles such as Breeze paint a single text color.
    """
    global _FUSION_STYLE
    if _FUSION_STYLE is None:
        _FUSION_STYLE = QStyleFactory.create("Fusion")
    return _FUSION_STYLE


def apply_primary_progress_colors(progress_bar: QProgressBar) -> None:
    """Paint ``progress_bar`` with the fixed action-button fill.

    The widget is pinned to the shared Fusion style so the rendering does
    not depend on the active application style. ``Highlight`` drives the
    chunk fill; the format text is split at the chunk boundary:
    ``HighlightedText`` covers the filled part (contrast of the fill) and
    ``Text`` the groove, where it uses the theme text color so it stays
    readable on light themes.

    Args:
        progress_bar: The progress bar to restyle.
    """
    style = _fusion_style()
    if style is not None:
        progress_bar.setStyle(style)
    palette = progress_bar.palette()
    color = action_button_color()
    palette.setColor(QPalette.ColorRole.Highlight, QColor(color))
    palette.setColor(
        QPalette.ColorRole.HighlightedText,
        QColor(PaletteEngine.contrast_text(color)),
    )
    palette.setColor(QPalette.ColorRole.Text, QColor(theme_text_color()))
    progress_bar.setPalette(palette)
