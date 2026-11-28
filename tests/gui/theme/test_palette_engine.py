"""Unit tests for PaletteEngine — pure color-calculation utilities.

These functions operate on hex-strings only, so no QApplication is needed.
"""

from gui.theme.palette_engine import PaletteEngine


class TestHexToRgbTuple:
    def test_standard_color(self) -> None:
        assert PaletteEngine.hex_to_rgb_tuple("#3584e4") == (0x35, 0x84, 0xE4)

    def test_black(self) -> None:
        assert PaletteEngine.hex_to_rgb_tuple("#000000") == (0, 0, 0)

    def test_white(self) -> None:
        assert PaletteEngine.hex_to_rgb_tuple("#ffffff") == (255, 255, 255)


class TestHexToRgbaTuple:
    def test_with_alpha(self) -> None:
        assert PaletteEngine.hex_to_rgba_tuple("#3584e4", 0.5) == (
            0x35,
            0x84,
            0xE4,
            128,
        )

    def test_full_alpha(self) -> None:
        assert PaletteEngine.hex_to_rgba_tuple("#ff0000", 1.0) == (255, 0, 0, 255)

    def test_zero_alpha(self) -> None:
        assert PaletteEngine.hex_to_rgba_tuple("#00ff00", 0.0) == (0, 255, 0, 0)

    def test_default_alpha(self) -> None:
        assert PaletteEngine.hex_to_rgba_tuple("#000000") == (0, 0, 0, 255)


class TestShadeHex:
    def test_normal_shade(self) -> None:
        assert PaletteEngine.shade_hex("#3584e4", 0.85) == "#2d70c1"

    def test_short_color_returns_unchanged(self) -> None:
        assert PaletteEngine.shade_hex("#fff", 0.85) == "fff"

    def test_clamped_factor(self) -> None:
        result = PaletteEngine.shade_hex("#ff0000", 5.0)
        assert result == "#ff0000"

    def test_zero_factor_clamps_to_zero(self) -> None:
        result = PaletteEngine.shade_hex("#ff0000", 0.0)
        assert result == "#000000"

    def test_negative_factor_clamps_to_zero(self) -> None:
        result = PaletteEngine.shade_hex("#808080", -1.0)
        assert result == "#000000"


class TestContrastText:
    def test_black_background_returns_white(self) -> None:
        assert PaletteEngine.contrast_text("#000000") == "#ffffff"

    def test_dark_green_returns_white(self) -> None:
        assert PaletteEngine.contrast_text("#1b5e20") == "#ffffff"

    def test_white_background_returns_black(self) -> None:
        assert PaletteEngine.contrast_text("#ffffff") == "#000000"

    def test_light_green_returns_black(self) -> None:
        assert PaletteEngine.contrast_text("#7cb342") == "#000000"

    def test_medium_gray_returns_white(self) -> None:
        assert PaletteEngine.contrast_text("#808080") == "#ffffff"

    def test_short_color_returns_black(self) -> None:
        assert PaletteEngine.contrast_text("#fff") == "#000000"


class TestMixHex:
    def test_midpoint_blend(self) -> None:
        assert PaletteEngine.mix_hex("#000000", "#ffffff", 0.5) == "#808080"

    def test_zero_ratio_returns_first(self) -> None:
        assert PaletteEngine.mix_hex("#000000", "#ffffff", 0.0) == "#000000"

    def test_one_ratio_returns_second(self) -> None:
        assert PaletteEngine.mix_hex("#000000", "#ffffff", 1.0) == "#ffffff"

    def test_clamps_high_ratio(self) -> None:
        assert PaletteEngine.mix_hex("#000000", "#ffffff", 5.0) == "#ffffff"

    def test_clamps_negative_ratio(self) -> None:
        assert PaletteEngine.mix_hex("#000000", "#ffffff", -1.0) == "#000000"

    def test_invalid_short_color_returns_first(self) -> None:
        result = PaletteEngine.mix_hex("#fff", "#ffffff", 0.5)
        assert result == "#fff"


class TestRgba:
    def test_standard_rgba(self) -> None:
        assert PaletteEngine.rgba("#3584e4", 0.5) == "rgba(53, 132, 228, 0.5)"

    def test_short_color_returns_input(self) -> None:
        assert PaletteEngine.rgba("#fff", 0.5) == "#fff"

    def test_full_opacity(self) -> None:
        assert PaletteEngine.rgba("#000000", 1.0) == "rgba(0, 0, 0, 1)"

    def test_zero_opacity(self) -> None:
        assert PaletteEngine.rgba("#ff0000", 0.0) == "rgba(255, 0, 0, 0)"


class TestFindUnresolvedPlaceholders:
    def test_detects_tokens(self) -> None:
        stylesheet = "QPushButton {color: {text_color}; background: {bg}}"
        found = PaletteEngine.find_unresolved_placeholders(stylesheet)
        assert found == ["{bg}", "{text_color}"]

    def test_empty_when_no_tokens(self) -> None:
        assert PaletteEngine.find_unresolved_placeholders("QPushButton {}") == []

    def test_sorted_output(self) -> None:
        stylesheet = "{zebra} {apple} {mango}"
        result = PaletteEngine.find_unresolved_placeholders(stylesheet)
        assert result == ["{apple}", "{mango}", "{zebra}"]

    def test_deduplicates(self) -> None:
        stylesheet = "{color} {color} {color}"
        result = PaletteEngine.find_unresolved_placeholders(stylesheet)
        assert result == ["{color}"]
