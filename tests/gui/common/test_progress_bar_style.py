"""Tests for gui.common.progress_bar_style."""

from __future__ import annotations

from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import QApplication, QProgressBar

from gui.common.progress_bar_style import apply_primary_progress_colors
from gui.theme.colors import (
    action_button_color,
    build_palette,
    install_palette,
)
from gui.theme.palette_engine import PaletteEngine


def _styled_bar() -> QProgressBar:
    bar = QProgressBar()
    apply_primary_progress_colors(bar)
    return bar


class TestApplyPrimaryProgressColors:
    def test_light_theme_text_matches_theme_text(self, qapp: QApplication) -> None:
        """On a light theme the groove text uses the theme text color."""
        install_palette(build_palette(is_dark=False))
        palette = _styled_bar().palette()
        assert palette.color(QPalette.ColorRole.Text).name() == (
            build_palette(is_dark=False).TEXT.lower()
        )

    def test_dark_theme_text_matches_theme_text(self, qapp: QApplication) -> None:
        install_palette(build_palette(is_dark=True))
        palette = _styled_bar().palette()
        assert palette.color(QPalette.ColorRole.Text).name() == (
            build_palette(is_dark=True).TEXT.lower()
        )

    def test_chunk_text_contrasts_the_fill(self, qapp: QApplication) -> None:
        """Text over the filled chunk stays readable on every theme."""
        for is_dark in (True, False):
            install_palette(build_palette(is_dark=is_dark))
            palette = _styled_bar().palette()
            fill = action_button_color()
            assert palette.color(QPalette.ColorRole.Highlight).name() == (fill.lower())
            assert palette.color(QPalette.ColorRole.HighlightedText).name() == (
                PaletteEngine.contrast_text(fill).lower()
            )

    def test_accent_theme_uses_accent_as_fill(self, qapp: QApplication) -> None:
        install_palette(build_palette(is_dark=True, accent_color="#ff8800"))
        palette = _styled_bar().palette()
        assert palette.color(QPalette.ColorRole.Highlight).name() == "#ff8800"
