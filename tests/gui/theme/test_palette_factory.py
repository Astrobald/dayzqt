"""Tests for gui.theme.palette_factory — QPalette builders and derivation."""

import pytest
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication

from gui.theme.colors import build_palette
from gui.theme.palette_engine import PaletteEngine
from gui.theme.palette_factory import theme_palette_from_qpalette


def _palette_with(
    window: str = "#112233",
    window_text: str = "#aabbcc",
    highlight: str = "#336699",
    placeholder: str = "#445566",
) -> QPalette:
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(window))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(window_text))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(highlight))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(placeholder))
    return palette


class TestThemePaletteFromQPalette:
    def test_samples_neutral_ramp_from_style_palette(self, qapp: QApplication) -> None:
        """Window/WindowText/PlaceholderText feed the neutral surface ramp."""
        palette = theme_palette_from_qpalette(
            _palette_with(), is_dark=True, accent_color=None
        )

        assert palette.BASE == "#112233"
        assert palette.TEXT == "#aabbcc"
        assert palette.HIGHLIGHT == "#336699"
        assert palette.accent_color == "#336699"
        assert palette.SUBTEXT0 == "#445566"
        assert palette.PLACEHOLDER_FG == "#445566"
        assert palette.LIST_BACKGROUND == "#112233"

    def test_accent_color_overrides_sampled_highlight(self, qapp: QApplication) -> None:
        """An explicit system accent wins over the style's Highlight."""
        palette = theme_palette_from_qpalette(
            _palette_with(), is_dark=False, accent_color="#ff8800"
        )

        assert palette.HIGHLIGHT == "#ff8800"
        assert palette.accent_color == "#ff8800"

    def test_invalid_colors_fall_back_to_base_palette(self, qapp: QApplication) -> None:
        """Invalid role colors fall back to build_palette-derived values."""
        qpalette = QPalette()
        for role in (
            QPalette.ColorRole.Window,
            QPalette.ColorRole.WindowText,
            QPalette.ColorRole.Highlight,
            QPalette.ColorRole.PlaceholderText,
        ):
            qpalette.setColor(role, QColor())

        palette = theme_palette_from_qpalette(qpalette, is_dark=True, accent_color=None)
        base = build_palette(is_dark=True, accent_color=None)

        assert palette.BASE == base.BASE
        assert palette.HIGHLIGHT == base.HIGHLIGHT
        # Text falls back to a contrast color against the window surface.
        assert PaletteEngine.contrast_text(base.BASE) == palette.TEXT
        # Placeholder falls back to a text/window mix.
        assert (
            PaletteEngine.mix_hex(palette.TEXT, palette.BASE, 0.55) == palette.SUBTEXT0
        )

    @pytest.mark.parametrize(
        ("is_dark", "expected_console_bg"),
        [(True, None), (False, "#ffffff")],
    )
    def test_console_surface_depends_on_darkness(
        self, qapp: QApplication, is_dark: bool, expected_console_bg: str | None
    ) -> None:
        """Light themes keep a white console; dark themes darken the window."""
        palette = theme_palette_from_qpalette(
            _palette_with(window="#101010"), is_dark=is_dark, accent_color=None
        )

        if is_dark:
            assert palette.CONSOLE_BG != "#ffffff"
        else:
            assert expected_console_bg == palette.CONSOLE_BG


class TestDarkBevelRoles:
    """Dark bevel roles derive from the palette surfaces, not fixed grays."""

    def test_midlight_and_mid_follow_surfaces(self, qapp: QApplication) -> None:
        """Midlight tracks SURFACE1 and Mid tracks SURFACE0 of the theme."""
        from gui.theme.colors import current_palette, install_palette
        from gui.theme.palette_factory import build_dark_palette

        previous = current_palette()
        try:
            installed = build_palette(True)
            install_palette(installed)
            palette = build_dark_palette()
            assert (
                palette.color(QPalette.ColorRole.Midlight).name() == installed.SURFACE1
            )
            assert palette.color(QPalette.ColorRole.Mid).name() == installed.SURFACE0
        finally:
            install_palette(previous)
