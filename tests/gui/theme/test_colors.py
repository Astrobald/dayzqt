"""Tests for gui.theme.colors.

Pins the install/swap contract of the theme palette: ``install_palette``
replaces the installed palette whole, in one assignment, so a reader always
sees exactly the last installed theme.
"""

from __future__ import annotations

import pytest

from gui.theme.colors import (
    BRUME_ACCENT,
    build_palette,
    current_palette,
    install_palette,
)
from gui.theme.theme_registry import build_theme_palette

FLASH_GREEN = "#7cb342"


class TestPaletteInstallContract:
    """Characterization of the palette contract.

    ``install_palette`` swaps the installed :class:`ThemePalette` in a single
    assignment, so a reader that does not install first sees the last
    installed theme. These tests pin that behaviour so the ordering contract
    documented in ``gui.theme.colors`` cannot drift unnoticed.
    """

    def test_install_replaces_every_colour(self) -> None:
        """An install must overwrite, never merge with the previous theme."""
        install_palette(build_palette(True))
        dark_surface = current_palette().CONSOLE_BG
        dark_text = current_palette().TEXT

        install_palette(build_palette(False))

        assert current_palette().is_dark is False
        assert dark_surface != current_palette().CONSOLE_BG
        assert dark_text != current_palette().TEXT

    def test_reading_without_installing_yields_the_previous_theme(self) -> None:
        """Reads without an install return the last installed palette."""
        install_palette(build_palette(False))
        light_base = current_palette().BASE
        light_text = current_palette().TEXT

        # No install happens here: the palette still holds the light theme.
        assert light_base == current_palette().BASE
        assert light_text == current_palette().TEXT
        assert current_palette().is_dark is False


class TestBrumePalette:
    """Characterization of the Brume (Steam-inspired) scheme."""

    def test_brume_is_a_dark_blue_grey_scheme(self) -> None:
        palette = build_theme_palette("Brume")
        assert palette.is_dark is True
        assert palette.accent_color == BRUME_ACCENT
        assert palette.HIGHLIGHT == BRUME_ACCENT
        # Steam-anchored surfaces, distinct from the standard dark scheme.
        assert palette.BASE == "#171a21"
        assert palette.BASE != build_palette(True).BASE
        # The input surface must stay apart from the window base.
        assert palette.SURFACE0 != palette.BASE
        # Brume-specific overrides.
        assert palette.SURFACE0 == "#1c2126"
        assert palette.SETTINGS_SURFACE == "#22282f"
        assert palette.PRIMARY == FLASH_GREEN
        # The disabled button fill is decoupled from the input fill.
        assert palette.DISABLED_FILL == "#272b33"
        assert palette.DISABLED_FILL != palette.SURFACE0

    def test_brume_semantic_colours(self) -> None:
        palette = build_theme_palette("Brume")
        dark = build_palette(True)
        assert palette.TEXT_COLOR_GREEN == FLASH_GREEN
        assert palette.MOD_STATUS_INSTALLED == FLASH_GREEN
        # The orange stays its own colour, distinct from the light accent.
        assert palette.TEXT_COLOR_ORANGE != palette.HIGHLIGHT
        assert palette.TEXT_COLOR_RED == dark.TEXT_COLOR_RED
        assert palette.CONSOLE_ERROR == dark.CONSOLE_ERROR

    def test_disabled_fill_matches_the_input_fill_outside_brume(self) -> None:
        """Standard themes keep the disabled button fill on SURFACE0."""
        dark = build_palette(True)
        light = build_palette(False)
        assert dark.DISABLED_FILL == dark.SURFACE0
        assert light.DISABLED_FILL == light.BASE

    def test_brume_palette_is_frozen(self) -> None:
        with pytest.raises(AttributeError):
            build_theme_palette("Brume").BASE = "#000000"  # type: ignore[misc]
