"""Tests for OS theme detection probes (gsettings/xfconf/kreadconfig mocks)."""

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication

from gui.theme import system_theme_detector as std


def _probe_result(stdout: str = "", returncode: int = 0) -> MagicMock:
    result = MagicMock()
    result.stdout = stdout
    result.returncode = returncode
    return result


class TestRunProbe:
    def test_success_returns_stripped_stdout(self) -> None:
        with patch(
            "gui.theme.system_theme_detector.subprocess.run",
            return_value=_probe_result("  value  \n"),
        ):
            assert std._run_probe(["cmd"]) == "value"

    def test_nonzero_returncode_returns_none(self) -> None:
        with patch(
            "gui.theme.system_theme_detector.subprocess.run",
            return_value=_probe_result("x", returncode=1),
        ):
            assert std._run_probe(["cmd"]) is None

    def test_missing_binary_returns_none(self) -> None:
        with patch(
            "gui.theme.system_theme_detector.subprocess.run",
            side_effect=FileNotFoundError,
        ):
            assert std._run_probe(["cmd"]) is None


class TestNormalizeAccentValue:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("'#ff0000'", "#ff0000"),
            ("#00FF00", "#00FF00"),
            ("'blue'", "#3584e4"),
            ("teal", "#0085a3"),
            ("'unknown'", None),
            ("not-a-color", None),
        ],
    )
    def test_normalization(self, raw: str, expected: str | None) -> None:
        assert std._normalize_accent_value(raw) == expected


class TestAccentDetection:
    def test_gnome_accent_hit(self) -> None:
        with patch.object(std, "_run_probe", return_value="'green'") as probe:
            assert std._detect_gnome_accent() == "#28965b"
        assert "accent-color" in probe.call_args[0][0]

    def test_gnome_accent_probe_failure(self) -> None:
        with patch.object(std, "_run_probe", return_value=None):
            assert std._detect_gnome_accent() is None

    def test_cinnamon_accent(self) -> None:
        with patch.object(std, "_run_probe", return_value="'red'"):
            assert std._detect_cinnamon_accent() == "#c0392b"

    def test_cinnamon_accent_failure(self) -> None:
        with patch.object(std, "_run_probe", return_value=None):
            assert std._detect_cinnamon_accent() is None

    def test_kde_accent_from_kreadconfig6(self) -> None:
        values = iter(["#aabbccdd", None])
        with patch.object(std, "_run_probe", side_effect=lambda cmd: next(values)):
            # 8-digit hex is AARRGGBB: the leading alpha byte is dropped.
            assert std._detect_kde_accent() == "#bbccdd"

    def test_kde_accent_strips_quotes_and_hash(self) -> None:
        with patch.object(std, "_run_probe", return_value="'#112233'"):
            assert std._detect_kde_accent() == "#112233"

    def test_kde_accent_invalid_value(self) -> None:
        with patch.object(std, "_run_probe", return_value="garbage"):
            assert std._detect_kde_accent() is None

    def test_kde_accent_all_fail(self) -> None:
        with patch.object(std, "_run_probe", return_value=None):
            assert std._detect_kde_accent() is None

    def test_read_kde_config_falls_back_to_kreadconfig5(self) -> None:
        values = iter([None, "oxygen"])
        with patch.object(std, "_run_probe", side_effect=lambda cmd: next(values)):
            assert std.read_kde_config("KDE", "widgetStyle") == "oxygen"

    def test_read_kde_config_skips_blank_values(self) -> None:
        values = iter(["   ", "Breeze"])
        with patch.object(std, "_run_probe", side_effect=lambda cmd: next(values)):
            assert std.read_kde_config("KDE", "widgetStyle") == "Breeze"

    def test_detect_accent_gnome_short_circuits(self) -> None:
        env = {"XDG_CURRENT_DESKTOP": "GNOME", "KDE_FULL_SESSION": "1"}
        with (
            patch.object(std, "_run_probe", return_value="'blue'"),
            patch.dict("os.environ", env, clear=False),
        ):
            assert std.detect_system_accent_color() == "#3584e4"

    def test_detect_accent_cinnamon_desktop(self) -> None:
        env = {"XDG_CURRENT_DESKTOP": "X-Cinnamon", "KDE_FULL_SESSION": ""}
        with (
            patch.object(std, "_run_probe", return_value=None),
            patch.object(std, "_detect_cinnamon_accent", return_value="#c0392b"),
            patch.dict("os.environ", env, clear=False),
        ):
            assert std.detect_system_accent_color() == "#c0392b"

    def test_detect_accent_kde_session(self) -> None:
        env = {
            "XDG_CURRENT_DESKTOP": "KDE",
            "KDE_FULL_SESSION": "1",
            "QT_QPA_PLATFORMTHEME": "kde",
        }
        with (
            patch.object(std, "_run_probe", return_value=None),
            patch.object(std, "_detect_kde_accent", return_value="#112233"),
            patch.dict("os.environ", env, clear=False),
        ):
            assert std.detect_system_accent_color() == "#112233"

    def test_detect_accent_default_fallback(self) -> None:
        env = {"XDG_CURRENT_DESKTOP": "", "KDE_FULL_SESSION": ""}
        with (
            patch.object(std, "_run_probe", return_value=None),
            patch.dict("os.environ", env, clear=False),
        ):
            assert std.detect_system_accent_color() == std.DEFAULT_SYSTEM_ACCENT_COLOR


class TestDarkSchemeProbes:
    @pytest.mark.parametrize(
        "value,expected",
        [
            ("'prefer-dark'", True),
            ("'dark'", True),
            ("'default'", False),
            ("'prefer-light'", False),
            ("'light'", False),
            ("'weird'", None),
        ],
    )
    def test_gnome_color_scheme(self, value: str, expected: bool | None) -> None:
        with patch.object(std, "_run_probe", return_value=value):
            assert std._gnome_color_scheme_is_dark() is expected

    def test_gnome_color_scheme_probe_failure(self) -> None:
        with patch.object(std, "_run_probe", return_value=None):
            assert std._gnome_color_scheme_is_dark() is None

    def test_gtk_theme_dark(self) -> None:
        with patch.object(std, "_run_probe", return_value="Adwaita-dark"):
            assert std._gtk_theme_is_dark() is True

    def test_gtk_theme_light_or_missing(self) -> None:
        with patch.object(std, "_run_probe", return_value="Adwaita"):
            assert std._gtk_theme_is_dark() is False
        with patch.object(std, "_run_probe", return_value=None):
            assert std._gtk_theme_is_dark() is False

    def test_xfce_theme_dark(self) -> None:
        with patch.object(std, "_run_probe", return_value="Greybird-dark"):
            assert std._xfce_theme_is_dark() is True

    def test_xfce_theme_light(self) -> None:
        with patch.object(std, "_run_probe", return_value="Greybird"):
            assert std._xfce_theme_is_dark() is False

    @pytest.mark.parametrize(
        "value,expected",
        [
            ("'prefer-dark'", True),
            ("'dark'", True),
            ("'default'", False),
            ("'prefer-light'", False),
            ("'light'", False),
            ("'other'", None),
        ],
    )
    def test_cinnamon_color_scheme(self, value: str, expected: bool | None) -> None:
        with patch.object(std, "_run_probe", return_value=value):
            assert std._cinnamon_color_scheme_is_dark() is expected

    def test_kde_full_session_alone_does_not_decide(self) -> None:
        """KDE_FULL_SESSION marks the session, not the scheme: without
        kdeglobals data the probe stays inconclusive."""
        env = {"KDE_FULL_SESSION": "1", "QT_QPA_PLATFORMTHEME": "kde"}
        with (
            patch.dict("os.environ", env, clear=False),
            patch.object(std, "read_kde_config", return_value=None),
        ):
            assert std._kde_color_scheme_is_dark() is None

    def test_kde_non_kde_platformtheme_returns_none(self) -> None:
        env = {
            "KDE_FULL_SESSION": "",
            "XDG_CURRENT_DESKTOP": "",
            "QT_QPA_PLATFORMTHEME": "gtk3",
        }
        with patch.dict("os.environ", env, clear=False):
            assert std._kde_color_scheme_is_dark() is None

    def test_kde_kreadconfig_dark_and_light(self) -> None:
        env = {"KDE_FULL_SESSION": "", "QT_QPA_PLATFORMTHEME": "kde"}
        with (
            patch.dict("os.environ", env, clear=False),
            patch.object(std, "_run_probe", return_value="BreezeDark"),
        ):
            assert std._kde_color_scheme_is_dark() is True
        with (
            patch.dict("os.environ", env, clear=False),
            patch.object(std, "_run_probe", return_value="Breeze"),
        ):
            assert std._kde_color_scheme_is_dark() is False

    @pytest.mark.parametrize(
        ("rgb", "expected"),
        [("0,0,0", True), ("255,255,255", False), ("27,30,32", True)],
    )
    def test_kde_window_background_luminance(self, rgb: str, expected: bool) -> None:
        """The resolved Window color decides, not the scheme name."""
        env = {"KDE_FULL_SESSION": "", "QT_QPA_PLATFORMTHEME": "kde"}
        with (
            patch.dict("os.environ", env, clear=False),
            patch.object(std, "read_kde_config", return_value=rgb),
        ):
            assert std._kde_color_scheme_is_dark() is expected

    def test_kde_scheme_name_fallback(self) -> None:
        """Without window colors, the ColorScheme name is the fallback."""
        env = {"KDE_FULL_SESSION": "", "QT_QPA_PLATFORMTHEME": "kde"}

        def fake_read(group: str, key: str) -> str | None:
            return (
                {"General": "BreezeTwilight"}.get(group)
                if key == "ColorScheme"
                else None
            )

        with (
            patch.dict("os.environ", env, clear=False),
            patch.object(std, "read_kde_config", side_effect=fake_read),
        ):
            # "BreezeTwilight" has no "dark" substring: name fallback says light
            assert std._kde_color_scheme_is_dark() is False

    def test_kde_unknown_returns_none(self) -> None:
        env = {"KDE_FULL_SESSION": "", "QT_QPA_PLATFORMTHEME": "kde"}
        with (
            patch.dict("os.environ", env, clear=False),
            patch.object(std, "read_kde_config", return_value=None),
        ):
            assert std._kde_color_scheme_is_dark() is None


class TestQtAndPaletteFallbacks:
    def _app_with_scheme(self, scheme: Any) -> MagicMock:
        app = MagicMock()
        hints = MagicMock()
        hints.colorScheme.return_value = scheme
        app.styleHints.return_value = hints
        return app

    def test_qt_dark_and_light(self) -> None:
        assert (
            std.qt_color_scheme_is_dark(self._app_with_scheme(Qt.ColorScheme.Dark))
            is True
        )
        assert (
            std.qt_color_scheme_is_dark(self._app_with_scheme(Qt.ColorScheme.Light))
            is False
        )
        assert std.qt_color_scheme_is_dark(self._app_with_scheme(None)) is None

    def test_qt_no_style_hints(self) -> None:
        app = MagicMock()
        app.styleHints.return_value = None
        assert std.qt_color_scheme_is_dark(app) is None

    def test_qt_color_scheme_exception(self) -> None:
        app = MagicMock()
        hints = MagicMock()
        hints.colorScheme.side_effect = AttributeError("old qt")
        app.styleHints.return_value = hints
        assert std.qt_color_scheme_is_dark(app) is None

    def test_window_palette_dark_and_light(self, qapp: QApplication) -> None:
        dark = QColor(0, 0, 0)
        light = QColor(255, 255, 255)
        pal_dark = QPalette()
        pal_dark.setColor(QPalette.ColorRole.Window, dark)
        pal_light = QPalette()
        pal_light.setColor(QPalette.ColorRole.Window, light)
        app_dark = MagicMock()
        app_dark.palette.return_value = pal_dark
        app_light = MagicMock()
        app_light.palette.return_value = pal_light
        assert std.window_palette_is_dark(app_dark) is True
        assert std.window_palette_is_dark(app_light) is False


class TestDetectSystemDark:
    @pytest.fixture(autouse=True)
    def _clean_session_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        for var in (
            "KDE_FULL_SESSION",
            "XDG_CURRENT_DESKTOP",
            "QT_QPA_PLATFORMTHEME",
        ):
            monkeypatch.delenv(var, raising=False)

    def test_gnome_result_short_circuits(self) -> None:
        app = MagicMock()
        with patch.object(std, "_gnome_color_scheme_is_dark", return_value=True):
            assert std.detect_system_dark(app) is True
        with patch.object(std, "_gnome_color_scheme_is_dark", return_value=False):
            assert std.detect_system_dark(app) is False

    def test_gtk_theme_dark_short_circuits(self) -> None:
        app = MagicMock()
        with (
            patch.object(std, "_gnome_color_scheme_is_dark", return_value=None),
            patch.object(std, "_gtk_theme_is_dark", return_value=True),
        ):
            assert std.detect_system_dark(app) is True

    def test_xfce_desktop_dark(self) -> None:
        app = MagicMock()
        env = {"XDG_CURRENT_DESKTOP": "XFCE"}
        with (
            patch.object(std, "_gnome_color_scheme_is_dark", return_value=None),
            patch.object(std, "_gtk_theme_is_dark", return_value=False),
            patch.object(std, "_xfce_theme_is_dark", return_value=True),
            patch.dict("os.environ", env, clear=False),
        ):
            assert std.detect_system_dark(app) is True

    def test_cinnamon_desktop_scheme(self) -> None:
        app = MagicMock()
        env = {"XDG_CURRENT_DESKTOP": "X-Cinnamon"}
        with (
            patch.object(std, "_gnome_color_scheme_is_dark", return_value=None),
            patch.object(std, "_gtk_theme_is_dark", return_value=False),
            patch.object(std, "_cinnamon_color_scheme_is_dark", return_value=True),
            patch.dict("os.environ", env, clear=False),
        ):
            assert std.detect_system_dark(app) is True

    def test_kde_dark(self) -> None:
        app = MagicMock()
        with (
            patch.object(std, "_gnome_color_scheme_is_dark", return_value=None),
            patch.object(std, "_gtk_theme_is_dark", return_value=False),
            patch.object(std, "_kde_color_scheme_is_dark", return_value=True),
        ):
            assert std.detect_system_dark(app) is True

    def test_qt_scheme_wins_over_palette(self) -> None:
        app = MagicMock()
        with (
            patch.object(std, "_gnome_color_scheme_is_dark", return_value=None),
            patch.object(std, "_gtk_theme_is_dark", return_value=False),
            patch.object(std, "_kde_color_scheme_is_dark", return_value=None),
            patch.object(std, "qt_color_scheme_is_dark", return_value=False),
            patch.object(std, "window_palette_is_dark") as palette,
        ):
            assert std.detect_system_dark(app) is False
        palette.assert_not_called()

    def test_palette_final_fallback(self, qapp: QApplication) -> None:
        with (
            patch.object(std, "_gnome_color_scheme_is_dark", return_value=None),
            patch.object(std, "_gtk_theme_is_dark", return_value=False),
            patch.object(std, "_kde_color_scheme_is_dark", return_value=None),
            patch.object(std, "qt_color_scheme_is_dark", return_value=None),
        ):
            # Real qapp palette decides the result.
            result = std.detect_system_dark(qapp)
        assert isinstance(result, bool)

    def test_kde_session_ignores_stale_gnome_keys(self) -> None:
        """Under Plasma, kdeglobals wins over stale GNOME gsettings keys."""
        app = MagicMock()
        env = {"KDE_FULL_SESSION": "true", "XDG_CURRENT_DESKTOP": "KDE"}
        with (
            patch.dict("os.environ", env, clear=False),
            patch.object(std, "_gnome_color_scheme_is_dark", return_value=True),
            patch.object(std, "_kde_color_scheme_is_dark", return_value=False),
        ):
            assert std.detect_system_dark(app) is False

    def test_kde_accent_empty_value_continues(self) -> None:
        values = iter(["   ", "#a1b2c3"])
        with patch.object(std, "_run_probe", side_effect=lambda cmd: next(values)):
            assert std._detect_kde_accent() == "#a1b2c3"

    def test_cinnamon_color_scheme_probe_failure(self) -> None:
        with patch.object(std, "_run_probe", return_value=None):
            assert std._cinnamon_color_scheme_is_dark() is None
