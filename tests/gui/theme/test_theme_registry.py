"""Tests for gui.theme.theme_registry — JSON-driven theme definitions."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gui.theme.colors import ThemePalette
from gui.theme.theme_registry import (
    ThemeDefinition,
    build_theme_palette,
    get_available_themes,
    list_theme_definitions,
    load_theme_definition,
    resolve_theme,
)


def _write_theme(directory: Path, filename: str, data: dict[str, object]) -> Path:
    path = directory / filename
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.fixture
def theme_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "themes"
    directory.mkdir()
    return directory


class TestLoadThemeDefinition:
    """Validation of a single theme JSON file."""

    def test_valid_theme_loads(self, theme_dir: Path) -> None:
        path = _write_theme(
            theme_dir,
            "ocean.json",
            {
                "name": "Ocean",
                "is_dark": True,
                "accent_color": "#00bcd4",
                "overrides": {"BASE": "#0a1a2f", "TEXT": "#e0f7fa"},
            },
        )
        definition = load_theme_definition(path)
        assert definition is not None
        assert definition.name == "Ocean"
        assert definition.is_dark is True
        assert definition.accent_color == "#00bcd4"
        assert definition.overrides["BASE"] == "#0a1a2f"

    def test_missing_name_is_rejected(self, theme_dir: Path) -> None:
        path = _write_theme(theme_dir, "bad.json", {"is_dark": True})
        assert load_theme_definition(path) is None

    def test_reserved_name_is_rejected(self, theme_dir: Path) -> None:
        path = _write_theme(theme_dir, "dark.json", {"name": "Dark", "is_dark": True})
        assert load_theme_definition(path) is None

    def test_native_is_rejected_even_for_user_dir(self, theme_dir: Path) -> None:
        path = _write_theme(
            theme_dir, "native.json", {"name": "Native", "is_dark": True}
        )
        assert load_theme_definition(path, allow_builtin_names=True) is None

    def test_missing_is_dark_is_rejected(self, theme_dir: Path) -> None:
        path = _write_theme(theme_dir, "bad.json", {"name": "Bad"})
        assert load_theme_definition(path) is None

    def test_invalid_json_is_rejected(self, theme_dir: Path) -> None:
        path = theme_dir / "broken.json"
        path.write_text("{not json", encoding="utf-8")
        assert load_theme_definition(path) is None

    def test_invalid_override_keys_are_dropped(
        self, theme_dir: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        path = _write_theme(
            theme_dir,
            "mixed.json",
            {
                "name": "Mixed",
                "is_dark": False,
                "overrides": {
                    "BASE": "#ffffff",
                    "NOT_A_FIELD": "#000000",
                    "TEXT": "red",
                    "is_dark": False,
                },
            },
        )
        definition = load_theme_definition(path)
        assert definition is not None
        assert definition.overrides == {"BASE": "#ffffff"}

    def test_nullable_and_tuple_overrides(self, theme_dir: Path) -> None:
        path = _write_theme(
            theme_dir,
            "nullable.json",
            {
                "name": "Nullable",
                "is_dark": True,
                "overrides": {
                    "CONSOLE_BG": None,
                    "SERVER_LIST_FAVORITE_BG": [255, 0, 0, 64],
                },
            },
        )
        definition = load_theme_definition(path)
        assert definition is not None
        assert definition.overrides["CONSOLE_BG"] is None
        assert definition.overrides["SERVER_LIST_FAVORITE_BG"] == [255, 0, 0, 64]


class TestThemeRegistry:
    """Resolution, listing and palette building across search dirs."""

    def test_builtin_themes_resolve(self) -> None:
        assert resolve_theme("Light") == ThemeDefinition(
            "Light", is_dark=False, sync_highlight=True
        )
        assert resolve_theme("Dark") == ThemeDefinition(
            "Dark", is_dark=True, sync_highlight=True
        )
        assert resolve_theme("Native") is None

    def test_user_dir_can_redefine_light_and_dark(
        self, theme_dir: Path, tmp_path: Path
    ) -> None:
        bundled = tmp_path / "bundled"
        bundled.mkdir()
        _write_theme(
            theme_dir,
            "dark.json",
            {
                "name": "Dark",
                "is_dark": True,
                "overrides": {"BASE": "#101418"},
            },
        )
        _write_theme(
            theme_dir,
            "light.json",
            {"name": "Light", "is_dark": False, "overrides": {"BASE": "#fdfdfd"}},
        )
        dirs = [bundled, theme_dir]
        dark = resolve_theme("Dark", dirs)
        light = resolve_theme("Light", dirs)
        assert dark is not None and dark.overrides["BASE"] == "#101418"
        assert light is not None and light.overrides["BASE"] == "#fdfdfd"
        # Custom redefinitions keep their built-in menu slots: no duplicates.
        assert get_available_themes(dirs) == ["Native", "Light", "Dark"]
        # JSON themes keep sync_highlight=False; HIGHLIGHT still follows
        # PRIMARY at palette build time unless explicitly overridden.
        assert dark.sync_highlight is False

    def test_builtin_names_rejected_outside_user_dir(
        self, theme_dir: Path, tmp_path: Path
    ) -> None:
        bundled = tmp_path / "bundled"
        bundled.mkdir()
        _write_theme(bundled, "dark.json", {"name": "Dark", "is_dark": True})
        dirs = [bundled, theme_dir]
        # The bundled-position file is rejected; the built-in fallback wins.
        dark = resolve_theme("Dark", dirs)
        assert dark is not None
        assert dark.overrides == {}
        assert dark.sync_highlight is True

    def test_invalid_user_dark_falls_back_to_builtin(
        self, theme_dir: Path, tmp_path: Path
    ) -> None:
        bundled = tmp_path / "bundled"
        bundled.mkdir()
        _write_theme(theme_dir, "dark.json", {"name": "Dark"})  # no is_dark
        dirs = [bundled, theme_dir]
        dark = resolve_theme("Dark", dirs)
        assert dark is not None
        assert dark.overrides == {}
        assert dark.sync_highlight is True

    def test_unknown_theme_returns_none(self, theme_dir: Path) -> None:
        assert resolve_theme("Nope", [theme_dir]) is None

    def test_json_theme_resolves_and_builds(self, theme_dir: Path) -> None:
        _write_theme(
            theme_dir,
            "ocean.json",
            {
                "name": "Ocean",
                "is_dark": True,
                "overrides": {"BASE": "#0a1a2f"},
            },
        )
        palette = build_theme_palette("Ocean", [theme_dir])
        assert isinstance(palette, ThemePalette)
        assert palette.is_dark is True
        assert palette.BASE == "#0a1a2f"

    def test_user_dir_overrides_bundled_name(
        self, theme_dir: Path, tmp_path: Path
    ) -> None:
        bundled = tmp_path / "bundled"
        bundled.mkdir()
        _write_theme(bundled, "ocean.json", {"name": "Ocean", "is_dark": True})
        _write_theme(
            theme_dir,
            "ocean.json",
            {"name": "Ocean", "is_dark": False, "overrides": {"BASE": "#fafafa"}},
        )
        dirs = [bundled, theme_dir]
        definition = resolve_theme("Ocean", dirs)
        assert definition is not None
        assert definition.is_dark is False
        assert len(list_theme_definitions(dirs)) == 1

    def test_available_themes_lists_builtins_then_custom(self, theme_dir: Path) -> None:
        _write_theme(theme_dir, "zebra.json", {"name": "Zebra", "is_dark": True})
        _write_theme(theme_dir, "apple.json", {"name": "Apple", "is_dark": False})
        assert get_available_themes([theme_dir]) == [
            "Native",
            "Light",
            "Dark",
            "Apple",
            "Zebra",
        ]

    def test_json_theme_highlight_follows_primary(self, theme_dir: Path) -> None:
        """A JSON theme overriding PRIMARY without HIGHLIGHT/accent stays
        coherent: widget highlights match the QSS selection color."""
        _write_theme(
            theme_dir,
            "coherent.json",
            {
                "name": "Coherent",
                "is_dark": True,
                "overrides": {"PRIMARY": "#ff0000"},
            },
        )
        palette = build_theme_palette("Coherent", [theme_dir])
        assert palette.HIGHLIGHT == "#ff0000"

    def test_json_theme_explicit_highlight_wins(self, theme_dir: Path) -> None:
        """An explicit HIGHLIGHT override is never overwritten by PRIMARY."""
        _write_theme(
            theme_dir,
            "explicit.json",
            {
                "name": "Explicit",
                "is_dark": True,
                "overrides": {"PRIMARY": "#ff0000", "HIGHLIGHT": "#00ff00"},
            },
        )
        palette = build_theme_palette("Explicit", [theme_dir])
        assert palette.HIGHLIGHT == "#00ff00"
        assert palette.PRIMARY == "#ff0000"

    def test_brume_theme_is_shipped_as_json(self) -> None:
        """The bundled Brume theme resolves through the registry."""
        definition = resolve_theme("Brume")
        assert definition is not None
        assert definition.is_dark is True
        palette = definition.build_palette()
        assert palette.BASE == "#171a21"
        assert palette.HIGHLIGHT == "#7cb342"
        assert palette.PRIMARY == "#7cb342"

    def test_build_theme_palette_raises_on_unknown(self, theme_dir: Path) -> None:
        with pytest.raises(KeyError):
            build_theme_palette("Missing", [theme_dir])


class TestLoadThemeDefinitionEdgeCases:
    """Additional validation branches of load_theme_definition."""

    def test_top_level_json_must_be_object(
        self, theme_dir: Path, tmp_path: Path
    ) -> None:
        """A JSON array at top level is rejected and reported."""
        path = theme_dir / "list.json"
        path.write_text("[1, 2, 3]", encoding="utf-8")
        errors: list[str] = []

        definition = load_theme_definition(path, errors=errors)

        assert definition is None
        assert errors and "list.json" in errors[0]

    def test_non_object_overrides_are_ignored(self, theme_dir: Path) -> None:
        """'overrides' that is not an object yields an empty mapping."""
        path = _write_theme(
            theme_dir,
            "bad_overrides.json",
            {
                "name": "BadOverrides",
                "is_dark": True,
                "overrides": ["BASE", "#000000"],
            },
        )
        definition = load_theme_definition(path)
        assert definition is not None
        assert definition.overrides == {}

    def test_invalid_accent_color_is_rejected(self, theme_dir: Path) -> None:
        """accent_color must be a #rrggbb string."""
        for bad in ("red", "#12345", "#gggggg", 42):
            path = _write_theme(
                theme_dir,
                "bad_accent.json",
                {"name": "BadAccent", "is_dark": True, "accent_color": bad},
            )
            assert load_theme_definition(path) is None

    def test_non_string_description_falls_back_to_empty(self, theme_dir: Path) -> None:
        """A non-string description becomes an empty string."""
        path = _write_theme(
            theme_dir,
            "desc.json",
            {
                "name": "Desc",
                "is_dark": False,
                "description": 123,
            },
        )
        definition = load_theme_definition(path)
        assert definition is not None
        assert definition.description == ""

    @pytest.mark.parametrize(
        "value",
        [
            "red",  # not a list
            [255, 0, 0],  # BG needs 4 components
            [255, 0, 0, 64, 1],  # too many
            [255, 0, 0, 300],  # component out of range
            [255, 0, "x", 64],  # non-int component
        ],
    )
    def test_invalid_tuple_override_is_dropped(
        self, theme_dir: Path, value: object
    ) -> None:
        """Malformed SERVER_LIST_FAVORITE_BG values are ignored."""
        path = _write_theme(
            theme_dir,
            "tuple.json",
            {
                "name": "Tuple",
                "is_dark": True,
                "overrides": {"SERVER_LIST_FAVORITE_BG": value},
            },
        )
        definition = load_theme_definition(path)
        assert definition is not None
        assert "SERVER_LIST_FAVORITE_BG" not in definition.overrides

    def test_tuple_override_becomes_tuple_in_palette(self, theme_dir: Path) -> None:
        """A valid list override is converted to a tuple at build time."""
        _write_theme(
            theme_dir,
            "fav.json",
            {
                "name": "Fav",
                "is_dark": True,
                "overrides": {
                    "SERVER_LIST_FAVORITE_BG": [255, 0, 0, 64],
                    "SERVER_LIST_FAVORITE_FG": [1, 2, 3],
                },
            },
        )
        palette = build_theme_palette("Fav", [theme_dir])
        assert palette.SERVER_LIST_FAVORITE_BG == (255, 0, 0, 64)
        assert palette.SERVER_LIST_FAVORITE_FG == (1, 2, 3)


class TestTooltipBackground:
    """TOOLTIP_BACKGROUND is optional: explicit value wins, else derived."""

    def test_builtin_palettes_leave_tooltip_background_unset(self) -> None:
        """Light/Dark leave it None so the stylesheet derives the blend."""
        from gui.theme.colors import build_palette

        assert build_palette(False).TOOLTIP_BACKGROUND is None
        assert build_palette(True).TOOLTIP_BACKGROUND is None

    def test_explicit_tooltip_background_reaches_stylesheet(
        self, theme_dir: Path
    ) -> None:
        """A JSON tooltip background is used verbatim by the stylesheet."""
        from gui.theme.colors import current_palette, install_palette
        from gui.theme.stylesheet_builder import ThemeStylesheetBuilder

        _write_theme(
            theme_dir,
            "tipbg.json",
            {
                "name": "TipBg",
                "is_dark": True,
                "overrides": {"TOOLTIP_BACKGROUND": "#171a21"},
            },
        )
        palette = build_theme_palette("TipBg", [theme_dir])
        assert palette.TOOLTIP_BACKGROUND == "#171a21"
        previous = current_palette()
        try:
            install_palette(palette)
            assert "#171a21" in ThemeStylesheetBuilder.tooltip_stylesheet()
        finally:
            install_palette(previous)

    def test_null_tooltip_background_accepted(self, theme_dir: Path) -> None:
        """null is a legal override for the nullable tooltip field."""
        _write_theme(
            theme_dir,
            "nulltip.json",
            {
                "name": "NullTip",
                "is_dark": True,
                "overrides": {"TOOLTIP_BACKGROUND": None},
            },
        )
        palette = build_theme_palette("NullTip", [theme_dir])
        assert palette.TOOLTIP_BACKGROUND is None

    @pytest.mark.parametrize(
        ("theme", "border_lighter"),
        [("Brume", True), ("Dark", True), ("Light", False)],
    )
    def test_tooltip_border_contrasts_with_fill(
        self, theme: str, border_lighter: bool
    ) -> None:
        """Dark-theme borders read lighter than the fill; light ones darker."""
        import re

        from gui.theme.colors import current_palette, install_palette
        from gui.theme.palette_engine import PaletteEngine
        from gui.theme.stylesheet_builder import ThemeStylesheetBuilder

        previous = current_palette()
        try:
            install_palette(build_theme_palette(theme))
            css = ThemeStylesheetBuilder.tooltip_stylesheet()
            bg = re.search(r"background-color:\s*(#[0-9a-fA-F]{6})", css)
            border = re.search(r"border:\s*1px solid\s*(#[0-9a-fA-F]{6})", css)
            assert bg is not None and border is not None
            bg_luminance = PaletteEngine.relative_luminance(
                *PaletteEngine.hex_to_rgb_tuple(bg.group(1))
            )
            border_luminance = PaletteEngine.relative_luminance(
                *PaletteEngine.hex_to_rgb_tuple(border.group(1))
            )
            if border_lighter:
                assert border_luminance > bg_luminance + 0.05
            else:
                assert border_luminance < bg_luminance
            if theme == "Dark":
                # The Dark border lightens the muted blue-grey fill toward
                # white instead of saturating toward the primary blue.
                from PyQt6.QtGui import QColor

                saturation = QColor(border.group(1)).getHsv()[1]
                assert saturation < 128
        finally:
            install_palette(previous)
