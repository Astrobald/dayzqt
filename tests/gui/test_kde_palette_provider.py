"""Unit tests for KdePaletteProvider."""

from pathlib import Path

import pytest

from gui.theme.kde_palette_provider import KdePaletteProvider


class TestKdeGlobalsIniPaths:
    """Tests for the kdeglobals path cascade resolution."""

    def test_xdg_env_dirs(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("XDG_CONFIG_DIRS", f"{tmp_path / 'a'}:{tmp_path / 'b'}")
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
        paths = KdePaletteProvider._kde_globals_ini_paths()
        assert paths == [
            tmp_path / "a" / "kdedefaults" / "kdeglobals",
            tmp_path / "b" / "kdedefaults" / "kdeglobals",
            tmp_path / "kdedefaults" / "kdeglobals",
            tmp_path / "a" / "kdeglobals",
            tmp_path / "b" / "kdeglobals",
            tmp_path / "kdeglobals",
        ]

    def test_defaults(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("XDG_CONFIG_DIRS", raising=False)
        monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
        paths = KdePaletteProvider._kde_globals_ini_paths()
        home = Path.home()
        assert paths == [
            Path("/etc/xdg/kdedefaults/kdeglobals"),
            home / ".config" / "kdedefaults" / "kdeglobals",
            Path("/etc/xdg/kdeglobals"),
            home / ".config" / "kdeglobals",
        ]


class TestKdeglobalsParser:
    """Tests for the merged kdeglobals INI parser."""

    def test_reads_temp_ini_file(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
        monkeypatch.delenv("XDG_CONFIG_DIRS", raising=False)
        (tmp_path / "kdeglobals").write_text("[KDE]\nwidgetStyle=Breeze\n")
        parser = KdePaletteProvider._kdeglobals_parser()
        assert parser is not None
        assert parser.get("KDE", "widgetStyle") == "Breeze"

    def test_none_without_files(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
        monkeypatch.delenv("XDG_CONFIG_DIRS", raising=False)
        assert KdePaletteProvider._kdeglobals_parser() is None


class TestKdeWidgetStyleFromIni:
    """Tests for parsing the widgetStyle from the kdeglobals INI."""

    def test_reads_widget_style(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
        monkeypatch.delenv("XDG_CONFIG_DIRS", raising=False)
        (tmp_path / "kdeglobals").write_text("[KDE]\nwidgetStyle = Breeze \n")
        assert KdePaletteProvider._kde_widget_style_from_ini() == "Breeze"

    def test_none_without_kde_group(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
        monkeypatch.delenv("XDG_CONFIG_DIRS", raising=False)
        (tmp_path / "kdeglobals").write_text("[Colors:Window]\n")
        assert KdePaletteProvider._kde_widget_style_from_ini() is None


class TestKdeColorSchemePalette:
    """Tests for building a palette from the kdeglobals INI scheme."""

    def test_builds_palette_from_ini(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
        monkeypatch.delenv("XDG_CONFIG_DIRS", raising=False)
        (tmp_path / "kdeglobals").write_text(
            "[Colors:Window]\nBackgroundNormal=#1a1a2e\n"
        )
        palette = KdePaletteProvider._kde_color_scheme_palette()
        assert palette is not None


class TestPreferredNativeStyleName:
    """Tests for the Native-mode Qt style resolution chain."""

    def test_dayzqt_env_var_has_priority(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("DAYZQT_QT_STYLE", raising=False)
        monkeypatch.delenv("QT_STYLE_OVERRIDE", raising=False)
        monkeypatch.setenv("DAYZQT_QT_STYLE", "kvantum")
        monkeypatch.setenv("QT_STYLE_OVERRIDE", "oxygen")
        monkeypatch.setattr(
            KdePaletteProvider,
            "_registered_style_key",
            lambda desired: {"kvantum": "Kvantum", "oxygen": "Oxygen"}.get(
                desired.lower()
            ),
        )
        assert KdePaletteProvider._preferred_native_style_name() == "Kvantum"

    def test_qt_style_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("DAYZQT_QT_STYLE", raising=False)
        monkeypatch.delenv("QT_STYLE_OVERRIDE", raising=False)
        monkeypatch.setenv("QT_STYLE_OVERRIDE", "oxygen")
        monkeypatch.setattr(
            KdePaletteProvider,
            "_registered_style_key",
            lambda desired: {"oxygen": "Oxygen"}.get(desired.lower()),
        )
        assert KdePaletteProvider._preferred_native_style_name() == "Oxygen"

    def test_unknown_env_var_falls_back_to_fusion(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("DAYZQT_QT_STYLE", raising=False)
        monkeypatch.delenv("QT_STYLE_OVERRIDE", raising=False)
        monkeypatch.setenv("DAYZQT_QT_STYLE", "nonexistent")
        monkeypatch.setattr(
            KdePaletteProvider, "_registered_style_key", lambda desired: None
        )
        assert KdePaletteProvider._preferred_native_style_name() == "Fusion"

    def test_kde_widget_style_used(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("DAYZQT_QT_STYLE", raising=False)
        monkeypatch.delenv("QT_STYLE_OVERRIDE", raising=False)
        monkeypatch.setattr(
            "gui.theme.kde_palette_provider.is_kde_session", lambda: True
        )
        monkeypatch.setattr(KdePaletteProvider, "_kde_widget_style", lambda: "Oxygen")
        monkeypatch.setattr(
            KdePaletteProvider,
            "_registered_style_key",
            lambda desired: {"oxygen": "Oxygen"}.get(desired.lower()),
        )
        assert KdePaletteProvider._preferred_native_style_name() == "Oxygen"
