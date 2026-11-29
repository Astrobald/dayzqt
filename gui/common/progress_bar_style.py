"""Shared styling helper for progress bars.

Keeps every progress progress_bar on the theme primary fill with a contrasting
text color, matching the launch action button across all themes.
"""

from __future__ import annotations

from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QProgressBar

from gui.theme.palette_engine import PaletteEngine


def apply_primary_progress_colors(
    progress_bar: QProgressBar, primary_color: str
) -> None:
    """Paint ``progress_bar`` with the theme primary fill and contrast text.

    Only palette roles are set, so the widget keeps the native Fusion
    rendering. ``Highlight`` drives the chunk fill and ``Text`` the
    format text under Fusion — the same pair the action button derives
    from ``PRIMARY``.

    Args:
        progress_bar: The progress bar to restyle.
        primary_color: ``#rrggbb`` primary color of the active theme.
    """
    palette = progress_bar.palette()
    palette.setColor(QPalette.ColorRole.Highlight, QColor(primary_color))
    palette.setColor(
        QPalette.ColorRole.Text,
        QColor(PaletteEngine.contrast_text(primary_color)),
    )
    progress_bar.setPalette(palette)
