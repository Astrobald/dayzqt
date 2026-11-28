"""Unit tests for PaletteEngine WCAG color accessibility methods.

Tests the luminance calculation, contrast ratio, and contrasting text color
selection, which were moved from ``gui/common/custom_title_bar.py``.
"""

from PyQt6.QtGui import QColor

from gui.theme.palette_engine import PaletteEngine


class TestGetWcagLuminance:
    def test_pure_black_luminance(self) -> None:
        assert PaletteEngine.get_wcag_luminance(QColor(0, 0, 0)) == 0.0

    def test_pure_white_luminance(self) -> None:
        assert PaletteEngine.get_wcag_luminance(QColor(255, 255, 255)) == 1.0

    def test_mid_gray_luminance_is_halfish(self) -> None:
        luminance = PaletteEngine.get_wcag_luminance(QColor(128, 128, 128))
        assert 0.15 < luminance < 0.25

    def test_red_luminance(self) -> None:
        luminance = PaletteEngine.get_wcag_luminance(QColor(255, 0, 0))
        assert luminance > 0.2
        assert luminance < 0.3


class TestGetContrastRatio:
    def test_black_on_white_is_21(self) -> None:
        ratio = PaletteEngine.get_contrast_ratio(0.0, 1.0)
        assert ratio == 21.0

    def test_same_luminance_is_1(self) -> None:
        ratio = PaletteEngine.get_contrast_ratio(0.5, 0.5)
        assert ratio == 1.0

    def test_always_at_least_one(self) -> None:
        ratio = PaletteEngine.get_contrast_ratio(0.3, 0.9)
        assert ratio >= 1.0

    def test_order_does_not_matter(self) -> None:
        r1 = PaletteEngine.get_contrast_ratio(0.2, 0.8)
        r2 = PaletteEngine.get_contrast_ratio(0.8, 0.2)
        assert r1 == r2


class TestGetContrastingTextColor:
    def test_black_background_returns_white(self) -> None:
        assert PaletteEngine.get_contrasting_text_color(QColor(0, 0, 0)) == "#ffffff"

    def test_white_background_returns_black(self) -> None:
        assert (
            PaletteEngine.get_contrasting_text_color(QColor(255, 255, 255)) == "#000000"
        )

    def test_dark_background_returns_white(self) -> None:
        assert PaletteEngine.get_contrasting_text_color(QColor(45, 45, 45)) == "#ffffff"

    def test_light_background_returns_black(self) -> None:
        assert (
            PaletteEngine.get_contrasting_text_color(QColor(200, 200, 200)) == "#000000"
        )

    def test_mid_gray_returns_white(self) -> None:
        """A mid-dark gray has higher contrast with white than black."""
        gray_lum = PaletteEngine.get_wcag_luminance(QColor(100, 100, 100))
        contrast_white = PaletteEngine.get_contrast_ratio(gray_lum, 1.0)
        contrast_black = PaletteEngine.get_contrast_ratio(gray_lum, 0.0)
        assert contrast_white > contrast_black
        assert (
            PaletteEngine.get_contrasting_text_color(QColor(100, 100, 100)) == "#ffffff"
        )
