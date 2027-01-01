"""Extended tests for ThemeManager — covering previously untested code paths.

Covers:
- FallbackHTMLColors
- ThemeManager lifecycle (register/unregister themeable widgets, cleanup)
- Palette builders (dark, light, native)
- Color/style methods (tooltip, common stylesheet, shade_hex, etc.)
- _detect_system_dark with various backends (gsettings, KDE, Qt style hints, palette)
- _gsettings_monitor_loop edge cases
- Signal callbacks (_on_qt_color_scheme_changed, _on_system_theme_changed)
- apply_theme for Light and Native modes
- update_theme delegation
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Iterator
from dataclasses import replace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import (
    QApplication,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from gui.theme.colors import build_palette, current_palette, install_palette
from gui.theme.kde_palette_provider import KdePaletteProvider
from gui.theme.palette_engine import PaletteEngine
from gui.theme.stylesheet_builder import ThemeStylesheetBuilder
from gui.theming.theme_manager import (
    FallbackHTMLColors,
    SystemThemeNotifier,
    ThemeManager,
)

FLASH_GREEN = "#7cb342"


def _make_theme_manager(theme_mode: str = "Dark") -> ThemeManager:
    ctrl = MagicMock()
    ctrl.get.return_value = theme_mode
    return ThemeManager(ctrl)


def _relative_luminance(hex_color: str) -> float:
    """Return the WCAG relative luminance of a ``#rrggbb`` color."""
    value = hex_color.lstrip("#")
    channels = [int(value[offset : offset + 2], 16) / 255 for offset in (0, 2, 4)]
    linear = [
        channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


class TestFallbackHTMLColors:
    """Tests for FallbackHTMLColors."""

    def test_get_colors_returns_dict(self) -> None:
        colors = FallbackHTMLColors.get_colors()
        assert isinstance(colors, dict)
        assert "black" in colors
        assert "white" in colors

    def test_get_colors_has_all_ansi_colors(self) -> None:
        colors = FallbackHTMLColors.get_colors()
        expected_keys = {
            "black",
            "red",
            "green",
            "yellow",
            "blue",
            "magenta",
            "cyan",
            "white",
            "bright_black",
            "bright_red",
            "bright_green",
            "bright_yellow",
            "bright_blue",
            "bright_magenta",
            "bright_cyan",
            "bright_white",
        }
        assert expected_keys.issubset(set(colors.keys()))


class TestThemeManagerThemeChanged:
    """Tests for theme_changed signal property."""

    def test_theme_changed_returns_signal(self) -> None:
        tm = _make_theme_manager()
        sig = tm.theme_changed
        assert sig is not None


class TestRegisterUnregisterThemeableWidget:
    """Tests for register_themeable_widget and unregister_themeable_widget."""

    def test_register_valid_widget(self, qapp: QApplication) -> None:
        tm = _make_theme_manager()
        widget = MagicMock()
        widget.update_theme = MagicMock()
        tm.register_themeable_widget(widget)
        # Trigger theme change
        tm._signals.theme_changed.emit()
        widget.update_theme.assert_called_once()

    def test_register_widget_without_update_theme(self, qapp: QApplication) -> None:
        tm = _make_theme_manager()

        class _WidgetWithoutMethod:
            pass

        widget = _WidgetWithoutMethod()
        tm.register_themeable_widget(widget)
        assert not hasattr(widget, "update_theme") or not callable(
            getattr(widget, "update_theme", None)
        )

    def test_unregister_valid_widget(self, qapp: QApplication) -> None:
        tm = _make_theme_manager()
        widget = MagicMock()
        widget.update_theme = MagicMock()
        tm.register_themeable_widget(widget)
        tm.unregister_themeable_widget(widget)
        # Trigger theme change — widget should NOT be called
        tm._signals.theme_changed.emit()
        widget.update_theme.assert_not_called()

    def test_unregister_widget_silently_fails(self, qapp: QApplication) -> None:
        tm = _make_theme_manager()
        widget = MagicMock()
        widget.update_theme = MagicMock()
        tm.unregister_themeable_widget(widget)


class TestCleanup:
    """Tests for ThemeManager.cleanup."""

    def test_cleanup_with_notifier(self, qapp: QApplication) -> None:
        tm = _make_theme_manager()
        tm._system_monitor._system_notifier = SystemThemeNotifier()
        tm._system_monitor._system_notifier.systemThemeChanged.connect(
            tm._on_system_theme_changed
        )
        tm.cleanup()
        assert tm._system_monitor._system_notifier is None

    def test_cleanup_without_notifier(self, qapp: QApplication) -> None:
        tm = _make_theme_manager()
        tm._system_monitor._system_notifier = None
        tm.cleanup()

    def test_cleanup_with_running_monitor(self, qapp: QApplication) -> None:
        from threading import Event

        tm = _make_theme_manager()
        block_event = Event()

        class _BlockingStream:
            def __iter__(self) -> Any:
                block_event.wait(2)
                return iter([])

        fake_proc = MagicMock()
        fake_proc.stdout = _BlockingStream()
        with (
            patch("subprocess.Popen", return_value=fake_proc),
            patch.object(tm, "_detect_system_dark", return_value=False),
            patch.object(tm, "_detect_system_accent_color", return_value=None),
        ):
            tm._start_system_monitor()
        tm.cleanup()


class TestApplyThemeLight:
    """Tests for apply_theme in Light mode."""

    def test_light_theme_applies(self, qapp: QApplication) -> None:
        tm = _make_theme_manager("Light")
        with (
            patch.object(tm, "_apply_light_theme") as mock_light,
            patch.object(tm, "_detect_system_dark", return_value=False),
            patch.object(tm, "_stop_system_monitor") as mock_stop,
        ):
            tm.apply_theme()
            mock_light.assert_called_once()
            mock_stop.assert_called_once()

    def test_light_theme_updates_colors(self, qapp: QApplication) -> None:
        tm = _make_theme_manager("Light")
        with (
            patch.object(tm, "_apply_light_theme"),
            patch.object(tm, "_detect_system_dark", return_value=False),
            patch.object(tm, "_stop_system_monitor"),
        ):
            tm.apply_theme()
        assert current_palette().TEXT_COLOR_GREEN == "#2e7d32"
        assert current_palette().TEXT_COLOR_RED == "#c62828"

    def test_light_theme_repoints_console_formatters(self, qapp: QApplication) -> None:
        """Console formatters follow the light palette after a theme switch."""
        import logging

        from gui.colored_logging import ColoredFormatter

        dark = build_palette(True, None)
        handler = logging.StreamHandler()
        handler.setFormatter(
            ColoredFormatter(output_format="html", show_emoji=False, palette=dark)
        )
        root = logging.getLogger()
        root.addHandler(handler)
        try:
            tm = _make_theme_manager("Light")
            with (
                patch.object(tm, "_apply_light_theme"),
                patch.object(tm, "_stop_system_monitor"),
            ):
                tm.apply_theme()

            formatter = handler.formatter
            assert isinstance(formatter, ColoredFormatter)
            assert formatter.palette == current_palette()
            assert formatter.palette.CONSOLE_INFO != dark.CONSOLE_INFO
        finally:
            root.removeHandler(handler)


class TestApplyThemeNoApp:
    """Test apply_theme when no QApplication exists."""

    def test_no_qapp_returns_early(self) -> None:
        tm = _make_theme_manager("Dark")
        with patch(
            "gui.theming.theme_manager.QApplication.instance", return_value=None
        ):
            tm.apply_theme()


class TestApplyThemeNative:
    """Tests for apply_theme in Native mode.

    Native probing runs on a worker thread; the palette is applied when the
    probe result is delivered back to the GUI thread.
    """

    @staticmethod
    def _native_probe_patches(tm: ThemeManager, is_dark: bool) -> Any:
        return (
            patch(
                "gui.theming.theme_manager.probe_system_dark",
                return_value=is_dark,
            ),
            patch(
                "gui.theming.theme_manager.detect_system_accent_color",
                return_value=None,
            ),
            patch.object(tm, "_detect_system_accent_color", return_value=None),
        )

    def test_native_theme_applies(self, qapp: QApplication, qtbot: Any) -> None:
        tm = _make_theme_manager("Native")
        dark_patch, accent_patch, detect_patch = self._native_probe_patches(tm, True)
        with (
            dark_patch,
            accent_patch,
            detect_patch,
            patch.object(tm, "_apply_native_theme") as mock_native,
            patch.object(tm, "_start_system_monitor") as mock_start,
        ):
            tm.apply_theme()
            qtbot.waitUntil(
                lambda: mock_native.call_count >= 2 and mock_start.called,
                timeout=5000,
            )
            # Provisional Qt-only guess, then the probed result.
            assert mock_native.call_count == 2
            mock_start.assert_called_once()

    def test_native_theme_updates_colors_dark(
        self, qapp: QApplication, qtbot: Any
    ) -> None:
        tm = _make_theme_manager("Native")
        dark_patch, accent_patch, detect_patch = self._native_probe_patches(tm, True)
        with (
            dark_patch,
            accent_patch,
            detect_patch,
            patch.object(tm, "_apply_native_theme") as mock_native,
            patch.object(tm, "_start_system_monitor"),
        ):
            tm.apply_theme()
            qtbot.waitUntil(lambda: mock_native.call_count >= 2, timeout=5000)
        assert current_palette().TEXT_COLOR_GREEN == "#66bb6a"

    def test_native_theme_updates_colors_light(
        self, qapp: QApplication, qtbot: Any
    ) -> None:
        tm = _make_theme_manager("Native")
        dark_patch, accent_patch, detect_patch = self._native_probe_patches(tm, False)
        with (
            dark_patch,
            accent_patch,
            detect_patch,
            patch.object(tm, "_apply_native_theme") as mock_native,
            patch.object(tm, "_start_system_monitor"),
        ):
            tm.apply_theme()
            qtbot.waitUntil(lambda: mock_native.call_count >= 2, timeout=5000)
        assert current_palette().TEXT_COLOR_GREEN == "#2e7d32"


class TestPreferredNativeStyleName:
    """Tests for the Native-mode Qt style resolution chain."""

    @staticmethod
    def _patches(
        monkeypatch: pytest.MonkeyPatch,
        *,
        kde: bool = False,
        kde_style: str | None = None,
        registered: dict[str, str] | None = None,
    ) -> None:
        monkeypatch.delenv("DAYZQT_QT_STYLE", raising=False)
        monkeypatch.delenv("QT_STYLE_OVERRIDE", raising=False)
        monkeypatch.setattr(
            "gui.theme.kde_palette_provider.is_kde_session", lambda: kde
        )
        monkeypatch.setattr(KdePaletteProvider, "_kde_widget_style", lambda: kde_style)
        table = registered or {}
        monkeypatch.setattr(
            KdePaletteProvider,
            "_registered_style_key",
            lambda desired: next(
                (key for name, key in table.items() if name.lower() == desired.lower()),
                None,
            ),
        )

    def test_dayzqt_override_has_top_priority(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._patches(
            monkeypatch,
            kde=True,
            kde_style="Oxygen",
            registered={"kvantum": "Kvantum", "oxygen": "Oxygen"},
        )
        monkeypatch.setenv("DAYZQT_QT_STYLE", "kvantum")
        monkeypatch.setenv("QT_STYLE_OVERRIDE", "oxygen")
        assert ThemeManager._preferred_native_style_name() == "Kvantum"

    def test_qt_style_override_respected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._patches(
            monkeypatch,
            kde=True,
            kde_style="Breeze",
            registered={"oxygen": "Oxygen", "breeze": "Breeze"},
        )
        monkeypatch.setenv("QT_STYLE_OVERRIDE", "oxygen")
        assert ThemeManager._preferred_native_style_name() == "Oxygen"

    def test_kde_widget_style_from_kdeglobals(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._patches(
            monkeypatch,
            kde=True,
            kde_style="Oxygen",
            registered={"oxygen": "Oxygen", "breeze": "Breeze"},
        )
        assert ThemeManager._preferred_native_style_name() == "Oxygen"

    def test_kde_falls_back_to_breeze(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._patches(
            monkeypatch,
            kde=True,
            kde_style=None,
            registered={"breeze": "Breeze"},
        )
        assert ThemeManager._preferred_native_style_name() == "Breeze"

    def test_unregistered_kde_style_falls_back_to_breeze(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._patches(
            monkeypatch,
            kde=True,
            kde_style="Air",
            registered={"breeze": "Breeze"},
        )
        assert ThemeManager._preferred_native_style_name() == "Breeze"

    def test_unknown_forced_style_falls_back(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._patches(monkeypatch, kde=False, registered={})
        monkeypatch.setenv("DAYZQT_QT_STYLE", "nonexistent")
        assert ThemeManager._preferred_native_style_name() == "Fusion"

    def test_non_kde_defaults_to_fusion(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._patches(monkeypatch, kde=False)
        assert ThemeManager._preferred_native_style_name() == "Fusion"


class TestApplyThemeBrume:
    """Tests for apply_theme in Brume mode."""

    def test_brume_theme_installs_the_brume_palette(self, qapp: QApplication) -> None:
        """Brume resolves to its own blue-grey scheme and fixed accent."""
        from gui.theme.colors import current_palette

        tm = _make_theme_manager("Brume")
        with (
            patch.object(tm, "_apply_dark_theme"),
            patch.object(tm, "_stop_system_monitor"),
        ):
            tm.apply_theme()

        palette = current_palette()
        assert palette.is_dark is True
        assert palette.accent_color == FLASH_GREEN
        assert palette.HIGHLIGHT == FLASH_GREEN
        assert palette.BASE == "#171a21"

    def test_brume_theme_paints_the_app_palette(self, qapp: QApplication) -> None:
        """The Qt palette and the stylesheet follow the Brume surfaces."""
        from PyQt6.QtGui import QPalette

        from gui.theme.colors import current_palette

        tm = _make_theme_manager("Brume")
        with patch.object(tm, "_stop_system_monitor"):
            tm.apply_theme()
        qapp.processEvents()

        palette = qapp.palette()
        assert palette.color(QPalette.ColorRole.Window).name() == current_palette().BASE
        assert current_palette().BASE in qapp.styleSheet()

    def test_brume_primary_button_uses_green(self, qapp: QApplication) -> None:
        """Brume PRIMARY is flash green and the button palette reflects it."""
        from PyQt6.QtGui import QPalette

        from gui.theme.colors import current_palette

        tm = _make_theme_manager("Brume")
        with (
            patch.object(tm, "_apply_dark_theme"),
            patch.object(tm, "_stop_system_monitor"),
        ):
            tm.apply_theme()

        assert current_palette().PRIMARY == FLASH_GREEN

        button = QPushButton()
        button.setProperty("class", "primary")
        button.setAutoFillBackground(True)
        button_palette = button.palette()
        button_palette.setColor(
            QPalette.ColorRole.Button, QColor(current_palette().PRIMARY)
        )
        button_palette.setColor(
            QPalette.ColorRole.ButtonText, QColor(current_palette().TEXT)
        )
        button.setPalette(button_palette)
        assert button.palette().color(QPalette.ColorRole.Button).name() == FLASH_GREEN

    def test_brume_selection_uses_primary(self, qapp: QApplication) -> None:
        """Table and console selections use the primary color with contrast text."""
        tm = _make_theme_manager("Brume")
        with (
            patch.object(tm, "_apply_dark_theme"),
            patch.object(tm, "_stop_system_monitor"),
        ):
            tm.apply_theme()

        stylesheet = ThemeStylesheetBuilder.common_stylesheet()
        assert f"selection-background-color: {FLASH_GREEN}" in stylesheet
        assert "selection-color: #000000" in stylesheet

    def test_brume_disabled_button_fill_is_not_the_input_fill(
        self, qapp: QApplication
    ) -> None:
        """The Brume disabled fill is its own color, below the input surface."""
        from gui.theme.colors import current_palette

        tm = _make_theme_manager("Brume")
        with (
            patch.object(tm, "_apply_dark_theme"),
            patch.object(tm, "_stop_system_monitor"),
        ):
            tm.apply_theme()

        palette = current_palette()
        assert palette.DISABLED_FILL != palette.SURFACE0

        replacements = ThemeStylesheetBuilder.placeholder_replacements(
            ThemeStylesheetBuilder.css_color_map()
        )
        assert replacements["{light_disabled_button_fill}"] == palette.DISABLED_FILL
        assert replacements["{input_bg_color}"] == QColor(palette.SURFACE0).name()

    def test_brume_disabled_button_role_follows_the_fill(
        self, qapp: QApplication
    ) -> None:
        """The Qt Button disabled role uses the dedicated disabled fill."""
        from gui.theme.colors import current_palette

        tm = _make_theme_manager("Brume")
        with patch.object(tm, "_stop_system_monitor"):
            tm.apply_theme()

        palette = qapp.palette()
        button = palette.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Button)
        assert button.name() == current_palette().DISABLED_FILL
        window = palette.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Window)
        assert window.name() == current_palette().SURFACE0


class TestContrastText:
    """Tests for the _contrast_text helper."""

    def test_dark_background_returns_white(self) -> None:
        assert PaletteEngine.contrast_text("#000000") == "#ffffff"
        assert PaletteEngine.contrast_text("#1b5e20") == "#ffffff"

    def test_light_background_returns_black(self) -> None:
        assert PaletteEngine.contrast_text("#ffffff") == "#000000"
        assert PaletteEngine.contrast_text("#7cb342") == "#000000"

    def test_midtones_favor_white(self) -> None:
        assert PaletteEngine.contrast_text("#808080") == "#ffffff"

    """Test apply_theme when colored_logging import fails."""

    def test_apply_theme_import_error_fallback(self, qapp: QApplication) -> None:
        tm = _make_theme_manager("Dark")
        import builtins

        original_import = builtins.__import__

        def mock_import(name: str, *args: Any, **kwargs: Any) -> Any:
            if name == "gui.colored_logging":
                raise ImportError("No module")
            return original_import(name, *args, **kwargs)

        with (
            patch.object(tm, "_apply_dark_theme"),
            patch.object(tm, "_detect_system_dark", return_value=True),
            patch("builtins.__import__", side_effect=mock_import),
        ):
            tm.apply_theme()


class TestApplyDarkTheme:
    """Tests for _apply_dark_theme."""

    def test_apply_dark_theme_sets_palette(self, qapp: QApplication) -> None:
        tm = _make_theme_manager("Dark")
        tm._apply_dark_theme(qapp)
        palette = qapp.palette()
        assert palette.color(QPalette.ColorRole.Window).name() == "#222226"
        assert palette.color(QPalette.ColorRole.WindowText).name() == "#f0f0f0"


class TestApplyLightTheme:
    """Tests for _apply_light_theme."""

    def test_apply_light_theme_sets_palette(self, qapp: QApplication) -> None:
        install_palette(build_palette(False, "#92b372"))
        tm = _make_theme_manager("Light")
        tm._apply_light_theme(qapp)
        palette = qapp.palette()
        assert palette.color(QPalette.ColorRole.Window).name() == current_palette().BASE
        assert (
            palette.color(QPalette.ColorRole.WindowText).name()
            == current_palette().TEXT
        )


class TestApplyNativeTheme:
    """Tests for _apply_native_theme."""

    @pytest.fixture(autouse=True)
    def _dark_theme_colors(self) -> Iterator[None]:
        """Pin the palette to Dark for native palette assertions."""
        install_palette(build_palette(True, "#3584e4"))
        yield

    def test_native_dark(self, qapp: QApplication) -> None:
        install_palette(build_palette(True, "#3584e4"))
        palette = ThemeManager._build_native_palette()
        assert palette.color(QPalette.ColorRole.Window).name() == "#222226"

    def test_native_light(self, qapp: QApplication) -> None:
        install_palette(build_palette(False, "#3584e4"))
        palette = ThemeManager._build_native_palette()
        highlight = palette.color(QPalette.ColorRole.Highlight).name()
        assert highlight == "#3584e4"


class TestDetectSystemAccentColor:
    """Tests for _detect_system_accent_color."""

    def test_gnome_accent_color_hex(self, qapp: QApplication) -> None:
        mock_result = MagicMock()
        mock_result.stdout = "'#ff0000'\n"
        mock_result.returncode = 0
        with (
            patch("subprocess.run", return_value=mock_result),
            patch(
                "gui.theme.system_theme_detector.is_kde_session",
                return_value=False,
            ),
        ):
            assert ThemeManager._detect_system_accent_color() == "#ff0000"

    def test_gnome_accent_color_name(self, qapp: QApplication) -> None:
        mock_result = MagicMock()
        mock_result.stdout = "'blue'\n"
        mock_result.returncode = 0
        with (
            patch("subprocess.run", return_value=mock_result),
            patch(
                "gui.theme.system_theme_detector.is_kde_session",
                return_value=False,
            ),
        ):
            assert ThemeManager._detect_system_accent_color() == "#3584e4"

    @pytest.mark.parametrize(
        ("name", "hex_value"),
        [
            ("blue", "#3584e4"),
            ("teal", "#0085a3"),
            ("green", "#28965b"),
            ("yellow", "#f1c40f"),
            ("orange", "#ff7860"),
            ("red", "#c0392b"),
            ("pink", "#e91e63"),
            ("purple", "#9b59b6"),
            ("slate", "#78909c"),
        ],
    )
    def test_gnome_accent_names(
        self, qapp: QApplication, name: str, hex_value: str
    ) -> None:
        mock_result = MagicMock()
        mock_result.stdout = f"'{name}'\n"
        mock_result.returncode = 0
        with (
            patch("subprocess.run", return_value=mock_result),
            patch(
                "gui.theme.system_theme_detector.is_kde_session",
                return_value=False,
            ),
        ):
            assert ThemeManager._detect_system_accent_color() == hex_value

    def test_no_accent_color_available(self, qapp: QApplication) -> None:
        mock_result = MagicMock()
        mock_result.stdout = "''\n"
        mock_result.returncode = 1
        with (
            patch("subprocess.run", return_value=mock_result),
            patch(
                "gui.theme.system_theme_detector.is_kde_session",
                return_value=False,
            ),
        ):
            assert ThemeManager._detect_system_accent_color() == "#3584e4"

    @pytest.mark.parametrize(
        ("env", "hex_value"),
        [
            ({"KDE_FULL_SESSION": "1", "QT_QPA_PLATFORMTHEME": "kde"}, "#28a745"),
            ({"KDE_FULL_SESSION": "1", "QT_QPA_PLATFORMTHEME": "kde"}, "#28a745ff"),
        ],
    )
    def test_kde_accent_color(
        self, qapp: QApplication, env: dict[str, str], hex_value: str
    ) -> None:
        mock_result = MagicMock()
        mock_result.stdout = hex_value
        mock_result.returncode = 0
        with (
            patch.dict("os.environ", env, clear=False),
            patch("subprocess.run", return_value=mock_result),
            patch("shutil.which", return_value="/usr/bin/kreadconfig6"),
        ):
            result = ThemeManager._detect_system_accent_color()
            # 8-digit hex is AARRGGBB: only the RGB part is kept.
            assert result == "#28a745"

    def test_kde_accent_comma_rgb(self, qapp: QApplication) -> None:
        """kdeglobals stores colors as ``r,g,b`` channel triples."""
        mock_result = MagicMock()
        mock_result.stdout = "61,133,232"
        mock_result.returncode = 0
        with (
            patch.dict(
                "os.environ",
                {"KDE_FULL_SESSION": "1", "QT_QPA_PLATFORMTHEME": "kde"},
                clear=False,
            ),
            patch("subprocess.run", return_value=mock_result),
            patch("shutil.which", return_value="/usr/bin/kreadconfig6"),
        ):
            assert ThemeManager._detect_system_accent_color() == "#3d85e8"

    def test_kde_accent_empty_uses_fallback(self, qapp: QApplication) -> None:
        mock_result = MagicMock()
        mock_result.stdout = ""
        mock_result.returncode = 0
        with (
            patch.dict(
                "os.environ",
                {"KDE_FULL_SESSION": "1", "QT_QPA_PLATFORMTHEME": "kde"},
                clear=False,
            ),
            patch("subprocess.run", return_value=mock_result),
        ):
            assert ThemeManager._detect_system_accent_color() == "#3584e4"


class TestBuildPalettes:
    """Tests for palette builder static methods."""

    @pytest.fixture(autouse=True)
    def _dark_theme_colors(self) -> Iterator[None]:
        """Pin the palette to Catppuccin Dark for palette assertions."""
        install_palette(build_palette(True, "#3584e4"))
        yield

    def test_build_dark_palette(self) -> None:
        palette = ThemeManager._build_dark_palette()
        assert palette.color(QPalette.ColorRole.Window).name() == current_palette().BASE
        assert palette.color(QPalette.ColorRole.Text).name() == current_palette().TEXT
        assert (
            palette.color(QPalette.ColorRole.Highlight).name()
            == current_palette().HIGHLIGHT
        )

    def test_build_dark_palette_disabled(self) -> None:
        palette = ThemeManager._build_dark_palette()
        disabled_bg = palette.color(
            QPalette.ColorGroup.Disabled, QPalette.ColorRole.Window
        )
        assert disabled_bg.name() == current_palette().SURFACE0

    def test_build_dark_palette_disabled_button_uses_its_own_fill(self) -> None:
        """The disabled Button role reads DISABLED_FILL, not the window fill."""
        palette = ThemeManager._build_dark_palette()
        button = palette.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Button)
        assert button.name() == current_palette().DISABLED_FILL

    def test_build_light_palette(self) -> None:
        install_palette(build_palette(False, "#92b372"))
        palette = ThemeManager._build_light_palette()
        assert palette.color(QPalette.ColorRole.Window).name() == current_palette().BASE
        assert palette.color(QPalette.ColorRole.Text).name() == current_palette().TEXT

    def test_build_light_palette_disabled(self) -> None:
        install_palette(build_palette(False, "#92b372"))
        palette = ThemeManager._build_light_palette()
        disabled_bg = palette.color(
            QPalette.ColorGroup.Disabled, QPalette.ColorRole.Window
        )
        assert disabled_bg.name() == current_palette().SURFACE0

    def test_build_light_palette_highlight_lighter(self) -> None:
        install_palette(build_palette(False, "#92b372"))
        palette = ThemeManager._build_light_palette()
        highlight = palette.color(
            QPalette.ColorGroup.Disabled, QPalette.ColorRole.Highlight
        )
        assert highlight.name() != "#6cabcd"


class TestListSurfaceColors:
    """Tests for the list surface tokens backing the table stylesheet."""

    def test_dark_list_background_is_not_a_lighter_panel(self) -> None:
        """The item area must not be lighter than the surrounding surfaces.

        Before the list tokens, list items inherited ``Base`` painted from
        ``SURFACE0``, so a list read as a panel lighter than both the window
        and the frames around it. It now follows the window base, while the
        input surface stays lighter for the checkbox/radio indicators.
        """
        install_palette(build_palette(True, None))
        assert _relative_luminance(
            current_palette().LIST_BACKGROUND
        ) <= _relative_luminance(current_palette().BASE)
        assert _relative_luminance(
            current_palette().LIST_BACKGROUND
        ) < _relative_luminance(current_palette().SURFACE0)

    def test_dark_list_background_is_distinct_from_the_input_surface(self) -> None:
        """``Base`` also paints checkbox/radio indicators and must stay apart.

        Fusion paints those indicators with ``Base``, so collapsing it onto
        the list surface would make unchecked indicators vanish.
        """
        install_palette(build_palette(True, None))
        assert current_palette().LIST_BACKGROUND != current_palette().SURFACE0

    def test_dark_alternate_row_is_distinguishable(self) -> None:
        """Zebra striping needs a visible step, not two identical shades."""
        install_palette(build_palette(True, None))
        assert _relative_luminance(
            current_palette().LIST_ALTERNATE_BACKGROUND
        ) > _relative_luminance(current_palette().LIST_BACKGROUND)

    def test_dark_grid_sits_between_background_and_text(self) -> None:
        """Grid lines stay visible without competing with the text."""
        install_palette(build_palette(True, None))
        assert _relative_luminance(
            current_palette().LIST_BACKGROUND
        ) < _relative_luminance(current_palette().LIST_GRID_COLOR)
        assert _relative_luminance(
            current_palette().LIST_GRID_COLOR
        ) < _relative_luminance(current_palette().TEXT)

    def test_light_list_background_stays_light(self) -> None:
        """Light themes keep the list on a white surface."""
        install_palette(build_palette(False, None))
        assert _relative_luminance(current_palette().LIST_BACKGROUND) > 0.9
        assert _relative_luminance(current_palette().LIST_ALTERNATE_BACKGROUND) < 1.0

    def test_list_tokens_reach_the_stylesheet(self) -> None:
        """Every list placeholder of common.qss resolves to its token."""
        install_palette(build_palette(True, None))
        stylesheet = ThemeStylesheetBuilder.common_stylesheet()
        assert not re.findall(r"\{list_[a-z_]+\}", stylesheet)
        assert current_palette().LIST_BACKGROUND in stylesheet
        assert current_palette().LIST_ALTERNATE_BACKGROUND in stylesheet
        assert current_palette().LIST_GRID_COLOR in stylesheet

    def test_tables_are_painted_by_the_list_tokens(self, qapp: QApplication) -> None:
        """A rendered table shows the token colors, not the palette Base."""
        install_palette(build_palette(True, None))
        _make_theme_manager("Dark").apply_theme()

        table = QTableWidget()
        table.setColumnCount(2)
        table.setRowCount(4)
        table.setHorizontalHeaderLabels(["Mod", "Status"])
        for row in range(4):
            table.setItem(row, 0, QTableWidgetItem(f"row {row}"))
            table.setItem(row, 1, QTableWidgetItem("installed"))
        table.setAlternatingRowColors(True)
        table.clearSelection()
        table.setCurrentCell(-1, -1)
        table.resize(300, 200)
        table.show()
        qapp.processEvents()

        image = table.grab().toImage()
        # Sample inside the first column only: the header, the frame, the
        # text and the area past the last column all paint other colors.
        column = table.columnViewportPosition(0) + table.columnWidth(0) // 2
        header = table.horizontalHeader()
        assert header is not None
        top = header.height()
        row_heights = [table.rowHeight(row) for row in range(4)]
        samples = [
            image.pixelColor(column, top + sum(row_heights[: row + 1]) - 2).name()
            for row in range(4)
        ]
        assert samples[0] == current_palette().LIST_BACKGROUND
        assert samples[1] == current_palette().LIST_ALTERNATE_BACKGROUND
        assert samples[2] == current_palette().LIST_BACKGROUND
        assert samples[3] == current_palette().LIST_ALTERNATE_BACKGROUND


class TestLightButtonFlatStylesheet:
    """Tests for flat button overrides now living in common.qss."""

    @pytest.fixture(autouse=True)
    def _light_theme_colors(self) -> Iterator[None]:
        """Pin the palette to Light: the sheet reads its surface tokens."""
        install_palette(build_palette(False, None))
        yield

    def test_contains_flat_class_overrides(self) -> None:
        """Verify that common.qss now contains flat button overrides."""
        qss = ThemeStylesheetBuilder.load_common_qss()
        assert 'QPushButton[class="primary"] {' in qss
        assert "QPushButton.secondary {" in qss
        assert "QPushButton.danger {" in qss

    def test_flat_overrides_remove_border_radius(self) -> None:
        """The secondary/danger flat overrides still drop the border radius."""
        qss = ThemeStylesheetBuilder.load_common_qss()
        assert "border: none;" in qss
        assert "border-radius: 0px;" in qss

    def test_primary_keeps_native_rendering(self) -> None:
        """The primary rule declares neither border nor border-radius.

        Either one hands the widget to QStyleSheetStyle, which paints a flat
        rounded rect and drops the native style gradient/bevel. The fill comes
        from the palette Button role instead.
        """
        qss = ThemeStylesheetBuilder.load_common_qss()
        primary_rule = qss.split('QPushButton[class="primary"] {')[1].split("}")[0]
        assert "border" not in primary_rule
        assert "color:" in primary_rule

    def test_disabled_selectors_present_in_common_qss(self) -> None:
        """Disabled selectors live in common.qss, not in a separate sheet."""
        qss = ThemeStylesheetBuilder.load_common_qss()
        assert 'QPushButton[class="primary"]:disabled' in qss
        assert "QPushButton.secondary:disabled" in qss
        assert "QPushButton.danger:disabled" in qss

    def test_primary_button_paints_a_vertical_gradient(
        self, qapp: QApplication
    ) -> None:
        """The primary button is shaded by the native style, not flat-filled.

        A border or border-radius hands the widget to QStyleSheetStyle, which
        paints one flat color over the whole height. The sample column stays in
        the left padding, clear of the glyphs, so only the fill can vary.
        """
        _make_theme_manager("Light")
        qapp.setStyle("Fusion")
        qapp.setStyleSheet(ThemeStylesheetBuilder.common_stylesheet())
        button = QPushButton("Previous Page")
        button.setProperty("class", "primary")
        palette = button.palette()
        palette.setColor(QPalette.ColorRole.Button, QColor(current_palette().PRIMARY))
        button.setPalette(palette)
        button.resize(200, 40)
        button.show()
        qapp.processEvents()

        image = button.grab().toImage()
        rows = [image.pixelColor(8, y).name() for y in range(6, image.height() - 6)]
        assert len(set(rows)) > 1, "primary button is painted as a flat fill"

    @pytest.mark.parametrize(
        "css_class",
        [
            "",
            "primary",
            "secondary",
            "danger",
            "title-bar-button",
            "title-bar-close-button",
            "password-toggle",
            "settings-category",
        ],
    )
    def test_disabled_button_keeps_enabled_size(
        self, qapp: QApplication, css_class: str
    ) -> None:
        """A disabled button must not change size: the 1px border is
        compensated by the padding of each :disabled rule."""
        _make_theme_manager("Light")
        full_qss = ThemeStylesheetBuilder.compose_stylesheet()
        sizes = []
        for enabled in (True, False):
            button = QPushButton("Previous Page")
            if css_class:
                button.setProperty("class", css_class)
            button.setStyleSheet(full_qss)
            button.setEnabled(enabled)
            qapp.processEvents()
            sizes.append(button.sizeHint())
        assert sizes[0] == sizes[1], (
            f"{css_class or 'default'}: enabled={sizes[0]} " f"disabled={sizes[1]}"
        )

    @pytest.mark.parametrize("css_class", [""])
    def test_disabled_button_keeps_enabled_corner_shape(
        self, qapp: QApplication, css_class: str
    ) -> None:
        """A disabled button keeps the corner rounding of its enabled twin.

        Comparing the painted corner against the parent background makes a
        mismatch in border-radius visible as a different pixel pattern.
        """
        _make_theme_manager("Light")
        full_qss = ThemeStylesheetBuilder.compose_stylesheet()
        parent = QWidget()
        layout = QVBoxLayout(parent)
        button = QPushButton("Previous Page")
        if css_class:
            button.setProperty("class", css_class)
        button.setStyleSheet(full_qss)
        layout.addWidget(button)
        parent.resize(320, 100)
        parent.show()
        qapp.processEvents()

        def corner_mask() -> list[int]:
            image = parent.grab().toImage()
            geo = button.geometry()
            mask = []
            for dy in range(6):
                for dx in range(6):
                    color = image.pixelColor(geo.x() + dx, geo.y() + dy)
                    shows_parent = (
                        abs(color.red() - 255) < 60
                        and abs(color.green()) < 60
                        and abs(color.blue() - 255) < 60
                    )
                    mask.append(1 if shows_parent else 0)
            return mask

        button.setEnabled(True)
        qapp.processEvents()
        enabled_mask = corner_mask()
        button.setEnabled(False)
        qapp.processEvents()
        disabled_mask = corner_mask()
        assert disabled_mask == enabled_mask, (
            f"{css_class or 'default'}: corner shape differs between "
            f"enabled {enabled_mask} and disabled {disabled_mask}"
        )

    def test_stylesheet_is_valid_qss(self, qapp: QApplication) -> None:
        _make_theme_manager("Light")
        button = QPushButton("disabled")
        button.setEnabled(False)
        button.setStyleSheet(ThemeStylesheetBuilder.tooltip_stylesheet())
        assert button.styleSheet() != ""


class TestDetectSystemDark:
    """Tests for _detect_system_dark with various detection methods."""

    def test_detect_via_gsettings_color_scheme_dark(self, qapp: QApplication) -> None:
        tm = _make_theme_manager()
        mock_result = MagicMock()
        mock_result.stdout = "'prefer-dark'\n"
        mock_result.returncode = 0
        with patch("subprocess.run", return_value=mock_result):
            assert tm._detect_system_dark(qapp) is True

    def test_detect_via_gsettings_color_scheme_light(self, qapp: QApplication) -> None:
        tm = _make_theme_manager()
        mock_result = MagicMock()
        mock_result.stdout = "'prefer-light'\n"
        mock_result.returncode = 0
        with patch("subprocess.run", return_value=mock_result):
            assert tm._detect_system_dark(qapp) is False

    def test_detect_via_gsettings_color_scheme_default(
        self, qapp: QApplication
    ) -> None:
        tm = _make_theme_manager()
        mock_result = MagicMock()
        mock_result.stdout = "'default'\n"
        mock_result.returncode = 0
        with patch("subprocess.run", return_value=mock_result):
            assert tm._detect_system_dark(qapp) is False

    def test_detect_via_gsettings_gtk_theme_dark(self, qapp: QApplication) -> None:
        tm = _make_theme_manager()
        result1 = MagicMock()
        result1.stdout = "'unknown'\n"
        result1.returncode = 0
        result2 = MagicMock()
        result2.stdout = "'Yaru-dark'\n"
        result2.returncode = 0
        with patch("subprocess.run", side_effect=[result1, result2]):
            assert tm._detect_system_dark(qapp) is True

    def test_detect_via_kde_theme(self, qapp: QApplication) -> None:
        tm = _make_theme_manager()
        result1 = MagicMock()
        result1.stdout = "27,30,32\n"
        result1.returncode = 0

        env = {"KDE_FULL_SESSION": "true", "QT_QPA_PLATFORMTHEME": "kde"}
        with (
            patch.dict("os.environ", env),
            patch("subprocess.run", side_effect=[result1]),
        ):
            assert tm._detect_system_dark(qapp) is True

    def test_detect_via_qt_style_hints_dark(self, qapp: QApplication) -> None:
        tm = _make_theme_manager()
        with (
            patch("subprocess.run", side_effect=FileNotFoundError),
            patch.dict("os.environ", {}, clear=True),
        ):
            result = tm._detect_system_dark(qapp)
            assert isinstance(result, bool)

    def test_detect_via_palette_luminance(self, qapp: QApplication) -> None:
        tm = _make_theme_manager()
        with (
            patch("subprocess.run", side_effect=FileNotFoundError),
            patch.dict("os.environ", {}, clear=True),
            patch.object(
                type(qapp.styleHints()),
                "colorScheme",
                create=True,
                side_effect=AttributeError,
            ),
        ):
            palette = QPalette()
            palette.setColor(QPalette.ColorRole.Window, QColor("#000000"))
            qapp.setPalette(palette)
            result = tm._detect_system_dark(qapp)
            assert result is True

    def test_detect_subprocess_timeout(self, qapp: QApplication) -> None:
        tm = _make_theme_manager()
        with patch(
            "subprocess.run",
            side_effect=subprocess.TimeoutExpired(cmd="gsettings", timeout=2),
        ):
            result = tm._detect_system_dark(qapp)
            assert isinstance(result, bool)


class TestGsettingsMonitorLoop:
    """Tests for _gsettings_monitor_loop edge cases."""

    def test_popen_failure_returns(self, qapp: QApplication) -> None:
        tm = _make_theme_manager()
        with patch("subprocess.Popen", side_effect=OSError("not found")):
            tm._gsettings_monitor_loop()

    def test_monitor_processes_events(self, qapp: QApplication) -> None:
        tm = _make_theme_manager()

        class _LinesStream:
            def __iter__(self) -> Any:
                yield "line1\n"
                yield "line2\n"

        fake_proc = MagicMock()
        fake_proc.stdout = _LinesStream()
        with (
            patch("subprocess.Popen", return_value=fake_proc),
            patch.object(tm, "_detect_system_dark", return_value=False),
        ):
            tm._system_monitor._last_system_dark = False
            tm._gsettings_monitor_loop()
        assert fake_proc.terminate.called

    def test_monitor_stops_on_flag(self, qapp: QApplication) -> None:
        tm = _make_theme_manager()
        tm._system_monitor._gsettings_stop = False

        class _StopStream:
            def __iter__(self) -> Any:
                yield "line\n"

        fake_proc = MagicMock()
        fake_proc.stdout = _StopStream()
        tm._system_monitor._gsettings_stop = True

        with patch("subprocess.Popen", return_value=fake_proc):
            tm._gsettings_monitor_loop()


class TestOnQtColorSchemeChanged:
    """Tests for _on_qt_color_scheme_changed callback."""

    def test_with_dark_scheme(self, qapp: QApplication) -> None:
        tm = _make_theme_manager("Native")
        tm._current_theme_mode = "Native"
        tm._system_monitor._last_system_dark = None
        tm._system_monitor._last_accent_color = "init"
        with (
            patch.object(tm, "_apply_native_theme") as mock_apply,
            patch.object(tm, "_detect_system_dark", return_value=True),
        ):
            tm._on_qt_color_scheme_changed(Qt.ColorScheme.Dark)
            mock_apply.assert_called_once()

    def test_with_light_scheme(self, qapp: QApplication) -> None:
        tm = _make_theme_manager("Native")
        tm._current_theme_mode = "Native"
        tm._system_monitor._last_system_dark = None
        tm._system_monitor._last_accent_color = "init"
        with (
            patch.object(tm, "_apply_native_theme") as mock_apply,
            patch.object(tm, "_detect_system_dark", return_value=False),
        ):
            tm._on_qt_color_scheme_changed(Qt.ColorScheme.Light)
            mock_apply.assert_called_once()

    def test_with_none_scheme(self, qapp: QApplication) -> None:
        tm = _make_theme_manager("Native")
        tm._current_theme_mode = "Native"
        tm._system_monitor._last_system_dark = None
        tm._system_monitor._last_accent_color = "init"
        with (
            patch.object(tm, "_apply_native_theme") as mock_apply,
            patch.object(tm, "_detect_system_dark", return_value=False),
        ):
            tm._on_qt_color_scheme_changed(None)
            mock_apply.assert_called_once()


class TestOnSystemThemeChanged:
    """Tests for _on_system_theme_changed callback."""

    def test_on_system_theme_changed(self, qapp: QApplication) -> None:
        tm = _make_theme_manager("Native")
        tm._current_theme_mode = "Native"
        tm._system_monitor._last_system_dark = None
        tm._system_monitor._last_accent_color = None
        with (
            patch.object(tm, "_apply_native_theme") as mock_apply,
            patch.object(tm, "_detect_system_dark", return_value=True),
            patch.object(tm, "_detect_system_accent_color", return_value=None),
        ):
            tm._on_system_theme_changed()
            mock_apply.assert_called_once()

    def test_style_change_reapplies_with_same_scheme(self, qapp: QApplication) -> None:
        """A widgetStyle switch (Breeze Dark -> Oxygen Dark) re-applies even
        when dark/light and accent are unchanged."""
        tm = _make_theme_manager("Native")
        tm._current_theme_mode = "Native"
        tm._system_monitor._last_system_dark = True
        tm._system_monitor._last_accent_color = "#112233"
        tm._native_style_name = "Breeze"
        with (
            patch.object(tm, "_native_style_candidate", return_value="Oxygen"),
            patch.object(tm, "_apply_native_theme") as mock_apply,
        ):
            tm._on_system_theme_changed(True, "#112233")
            mock_apply.assert_called_once()

    def test_same_style_scheme_accent_skips(self, qapp: QApplication) -> None:
        """Identical scheme, accent and style stay deduplicated."""
        tm = _make_theme_manager("Native")
        tm._current_theme_mode = "Native"
        tm._system_monitor._last_system_dark = True
        tm._system_monitor._last_accent_color = "#112233"
        tm._native_style_name = "Breeze"
        with (
            patch.object(tm, "_native_style_candidate", return_value="Breeze"),
            patch.object(tm, "_apply_native_theme") as mock_apply,
        ):
            tm._on_system_theme_changed(True, "#112233")
            mock_apply.assert_not_called()


class TestApplySystemThemeIfChanged:
    """Tests for _apply_system_theme_if_changed."""

    def test_import_error_fallback(self, qapp: QApplication) -> None:
        import builtins

        original_import = builtins.__import__

        def mock_import(name: str, *args: Any, **kwargs: Any) -> Any:
            if name == "gui.colored_logging":
                raise ImportError("No module")
            return original_import(name, *args, **kwargs)

        tm = _make_theme_manager("Native")
        tm._current_theme_mode = "Native"
        tm._system_monitor._last_system_dark = False
        tm._system_monitor._last_accent_color = None
        with (
            patch.object(tm, "_apply_native_theme"),
            patch.object(tm, "_detect_system_dark", return_value=True),
            patch.object(tm, "_detect_system_accent_color", return_value=None),
            patch("builtins.__import__", side_effect=mock_import),
        ):
            tm._apply_system_theme_if_changed(True)


class TestColorMethods:
    """Tests for color getter methods."""

    def test_get_primary_color(self) -> None:
        tm = _make_theme_manager()
        color = tm.get_primary_color()
        assert isinstance(color, QColor)

    def test_get_text_color(self) -> None:
        tm = _make_theme_manager()
        color = tm.get_text_color()
        assert isinstance(color, QColor)

    def test_frame_color_adapts_to_theme(self) -> None:
        """The window frame is darker in dark mode, lighter in light mode."""
        install_palette(build_palette(True, "#3584e4"))
        assert current_palette().FRAME_COLOR == "#1a1a1a"
        install_palette(build_palette(False, "#92b372"))
        assert current_palette().FRAME_COLOR == "#a0a0a0"

    def test_disabled_button_frame_flat_in_dark_theme(self) -> None:
        """Dark themes keep the disabled block flat and low-contrast."""

        def luminance(hex_color: str) -> int:
            return (
                int(hex_color[1:3], 16)
                + int(hex_color[3:5], 16)
                + int(hex_color[5:7], 16)
            )

        install_palette(build_palette(True, "#3584e4"))
        _make_theme_manager("Dark")
        replacements = ThemeStylesheetBuilder.placeholder_replacements(
            ThemeStylesheetBuilder.css_color_map()
        )
        frame = replacements["{light_disabled_button_frame}"]
        fill = replacements["{light_disabled_button_fill}"]
        assert replacements["{light_disabled_button_frame_light}"] == frame
        assert replacements["{light_disabled_button_frame_dark}"] == frame
        # The block must stay as unobtrusive as the enabled button,
        # i.e. clearly darker than the light-theme soft fill.
        assert luminance(fill) < 0x4D * 3

    def test_disabled_button_frame_keeps_bevel_in_light_theme(self) -> None:
        """Light themes keep the subtle top/bottom shading on disabled buttons."""
        install_palette(build_palette(False, "#92b372"))
        _make_theme_manager("Light")
        replacements = ThemeStylesheetBuilder.placeholder_replacements(
            ThemeStylesheetBuilder.css_color_map()
        )
        frame = replacements["{light_disabled_button_frame}"]
        assert replacements["{light_disabled_button_frame_light}"] != frame
        assert replacements["{light_disabled_button_frame_dark}"] != frame


class TestStylesheetMethods:
    """Tests for stylesheet-related methods."""

    def test_get_tooltip_stylesheet(self, qapp: QApplication) -> None:
        _make_theme_manager()
        ss = ThemeStylesheetBuilder.tooltip_stylesheet()
        assert isinstance(ss, str)
        assert "QToolTip" in ss

    def test_get_common_stylesheet(self, qapp: QApplication) -> None:
        _make_theme_manager()
        ss = ThemeStylesheetBuilder.common_stylesheet()
        assert isinstance(ss, str)
        assert len(ss) > 0

    def test_get_common_stylesheet_missing_file_fallback(
        self, qapp: QApplication, tmp_path: Any
    ) -> None:
        _make_theme_manager()
        with patch("pathlib.Path.exists", return_value=False):
            ss = ThemeStylesheetBuilder.common_stylesheet()
            assert 'QPushButton[class="primary"]' in ss

    def test_get_common_stylesheet_exception_fallback(self, qapp: QApplication) -> None:
        _make_theme_manager()
        with (
            patch("pathlib.Path.exists", return_value=True),
            patch("builtins.open", side_effect=OSError("read error")),
        ):
            ss = ThemeStylesheetBuilder.common_stylesheet()
            assert 'QPushButton[class="primary"]' in ss

    def test_get_fallback_stylesheet(self) -> None:
        _make_theme_manager()
        ss = ThemeStylesheetBuilder.fallback_stylesheet()
        assert 'QPushButton[class="primary"]' in ss

    def test_build_css_color_map(self) -> None:
        _make_theme_manager()
        colors = ThemeStylesheetBuilder.css_color_map()
        assert "primary" in colors
        assert "text" in colors
        assert "base" in colors
        assert colors["frame_color"] == current_palette().FRAME_COLOR

    def test_shade_hex_normal(self) -> None:
        result = PaletteEngine.shade_hex("#3584e4", 0.85)
        assert result.startswith("#")
        assert len(result) == 7

    def test_shade_hex_short_color(self) -> None:
        result = PaletteEngine.shade_hex("#fff", 0.85)
        assert "fff" in result

    def test_shade_hex_clamped(self) -> None:
        result = PaletteEngine.shade_hex("#ff0000", 5.0)
        assert result == "#ff0000"

    def test_mix_hex_blends_toward_target(self) -> None:
        assert PaletteEngine.mix_hex("#000000", "#ffffff", 0.5) == "#808080"
        assert PaletteEngine.mix_hex("#000000", "#ffffff", 0.0) == "#000000"
        assert PaletteEngine.mix_hex("#000000", "#ffffff", 1.0) == "#ffffff"

    def test_mix_hex_clamps_ratio(self) -> None:
        assert PaletteEngine.mix_hex("#000000", "#ffffff", 5.0) == "#ffffff"
        assert PaletteEngine.mix_hex("#000000", "#ffffff", -1.0) == "#000000"

    def test_mix_hex_invalid_color_unchanged(self) -> None:
        assert PaletteEngine.mix_hex("#fff", "#ffffff", 0.5) == "#fff"

    def test_rgba_builds_css_color(self) -> None:
        assert PaletteEngine.rgba("#3584e4", 0.5) == "rgba(53, 132, 228, 0.5)"

    def test_rgba_invalid_color_unchanged(self) -> None:
        assert PaletteEngine.rgba("#fff", 0.5) == "#fff"

    def test_find_unresolved_placeholders_detects_tokens(self) -> None:
        found = PaletteEngine.find_unresolved_placeholders(
            "QProgressBar { border: 1px solid {border_color}; }"
        )
        assert found == ["{border_color}"]

    def test_find_unresolved_placeholders_empty(self) -> None:
        assert PaletteEngine.find_unresolved_placeholders("QPushButton {}") == []

    def test_common_stylesheet_has_no_unresolved_placeholder(
        self, qapp: QApplication
    ) -> None:
        """Every ``{placeholder}`` of common.qss must be substituted.

        Qt discards the whole stylesheet when one token stays unresolved, which
        silently drops every theme rule and falls back to the default style.
        """
        _make_theme_manager()
        assert (
            PaletteEngine.find_unresolved_placeholders(
                ThemeStylesheetBuilder.common_stylesheet()
            )
            == []
        )

    def test_build_placeholder_replacements_cover_qss_tokens(self) -> None:
        """The replacement table must cover every token used by common.qss."""
        from pathlib import Path

        import gui

        qss = (
            Path(gui.__file__).resolve().parent / "resources" / "styles" / "common.qss"
        ).read_text(encoding="utf-8")
        _make_theme_manager()
        replacements = ThemeStylesheetBuilder.placeholder_replacements(
            ThemeStylesheetBuilder.css_color_map()
        )
        used = set(re.findall(r"\{[a-z0-9_]+\}", qss))
        assert used <= set(replacements), f"missing: {used - set(replacements)}"


class TestInputFieldStylesheet:
    """The QSS input rule mirrors the raw Fusion input colors."""

    def test_no_qss_rule_for_spin_boxes(self) -> None:
        """A spin box rule would flatten the native up/down buttons.

        Any border/background on QAbstractSpinBox hands the whole widget
        to QStyleSheetStyle, which drops the Fusion bevel and separator of
        the up/down buttons. Spin boxes stay palette-driven.
        """
        qss = ThemeStylesheetBuilder.load_common_qss()
        rules_only = re.sub(r"/\*.*?\*/", "", qss, flags=re.DOTALL)
        assert "QAbstractSpinBox" not in rules_only
        assert "QSpinBox" not in rules_only

    @pytest.mark.parametrize(
        ("theme_mode", "is_dark"),
        [("Dark", True), ("Light", False)],
    )
    def test_line_edit_matches_the_native_spin_box(
        self, qapp: QApplication, theme_mode: str, is_dark: bool
    ) -> None:
        """The styled line edit paints the colors Fusion gives a spin box."""
        install_palette(build_palette(is_dark, None))
        _make_theme_manager(theme_mode).apply_theme()

        line_edit = QLineEdit()
        spin_box = QSpinBox()
        # No focus: Fusion rings the focused input in an accent outline
        # that would hide the frame color being compared.
        line_edit.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        spin_box.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # Fixed size so the sampled coordinates are inside both images.
        line_edit.setFixedSize(200, 28)
        spin_box.setFixedSize(200, 28)
        line_edit.show()
        spin_box.show()
        qapp.processEvents()

        line_image = line_edit.grab().toImage()
        spin_image = spin_box.grab().toImage()
        # Middle of the left border: clear of the rounded corners.
        assert (
            line_image.pixelColor(0, 14).name() == spin_image.pixelColor(0, 14).name()
        )
        assert (
            line_image.pixelColor(0, 14).name()
            == QColor(current_palette().BASE).darker(140).name()
        )
        # Empty-field background: centre, clear of glyphs and spin buttons.
        assert (
            line_image.pixelColor(100, 14).name()
            == spin_image.pixelColor(100, 14).name()
        )
        assert (
            line_image.pixelColor(100, 14).name()
            == ThemeManager._input_surface(current_palette()).name()
        )


class TestFavoriteColors:
    """Tests for _update_server_list_favorite_colors."""

    @pytest.fixture(autouse=True)
    def _dark_theme(self) -> Iterator[None]:
        install_palette(build_palette(True, "#3584e4"))
        yield

    def test_update_favorite_colors_dark(self) -> None:
        ThemeManager._update_server_list_favorite_colors()
        bg = current_palette().SERVER_LIST_FAVORITE_BG
        fg = current_palette().SERVER_LIST_FAVORITE_FG
        assert bg is not None
        assert fg is not None
        assert current_palette().HIGHLIGHT == "#3584e4"
        # Unselected favorite text must match the regular row text color.
        assert fg == ThemeManager._hex_to_rgb_tuple(current_palette().TEXT)

    def test_update_favorite_colors_light(self) -> None:
        install_palette(build_palette(False, "#ff0000"))
        ThemeManager._update_server_list_favorite_colors()
        bg = current_palette().SERVER_LIST_FAVORITE_BG
        fg = current_palette().SERVER_LIST_FAVORITE_FG
        assert bg is not None
        assert fg is not None
        assert fg == ThemeManager._hex_to_rgb_tuple(current_palette().TEXT)

    def test_update_favorite_colors_respect_theme_overrides(self) -> None:
        """SERVER_LIST_FAVORITE_BG/FG set by a theme are kept as-is."""
        palette = replace(
            build_palette(True, "#3584e4"),
            SERVER_LIST_FAVORITE_BG=(1, 2, 3, 64),
            SERVER_LIST_FAVORITE_FG=(4, 5, 6),
        )
        install_palette(palette)
        ThemeManager._update_server_list_favorite_colors()
        assert current_palette().SERVER_LIST_FAVORITE_BG == (1, 2, 3, 64)
        assert current_palette().SERVER_LIST_FAVORITE_FG == (4, 5, 6)

    def test_hex_to_rgb_tuple(self) -> None:
        assert ThemeManager._hex_to_rgb_tuple("#3584e4") == (0x35, 0x84, 0xE4)

    def test_hex_to_rgba_tuple(self) -> None:
        result = ThemeManager._hex_to_rgba_tuple("#3584e4", 0.5)
        assert result == (0x35, 0x84, 0xE4, 128)


class TestApplyResolvedThemeOrdering:
    """Regression tests for the _apply_resolved_theme step ordering."""

    def test_favorite_colors_follow_derived_native_palette(
        self, qapp: QApplication
    ) -> None:
        """Native mode may swap the palette during apply; the favorite tints
        must be computed from the palette that is actually installed."""
        tm = _make_theme_manager("Native")
        derived = build_palette(True, "#112233")

        def fake_native(app: QApplication) -> None:
            install_palette(derived)

        with patch.object(tm, "_apply_native_theme", side_effect=fake_native):
            tm._apply_resolved_theme(
                qapp,
                palette=build_palette(True, "#3584e4"),
                theme_mode="Native",
            )

        palette = current_palette()
        assert palette.BASE == derived.BASE
        assert palette.SERVER_LIST_FAVORITE_BG == (0x11, 0x22, 0x33, 64)
        # Favorite text follows TEXT, not BASE: BASE is the window
        # background color and made unselected favorites unreadable.
        assert palette.SERVER_LIST_FAVORITE_FG == (0xF0, 0xF0, 0xF0)

    def test_fusion_style_forgets_cached_native_style(self, qapp: QApplication) -> None:
        """Switching to a non-Native theme enforces Fusion; the cached native
        style name must be dropped so returning to Native re-applies the
        environment style instead of keeping Fusion."""
        tm = _make_theme_manager("Dark")
        tm._native_style_name = "Breeze"

        tm._apply_dark_theme(qapp)
        assert tm._native_style_name is None

        with (
            patch.object(
                ThemeManager,
                "_preferred_native_style_name",
                return_value="Breeze",
            ),
            patch.object(qapp, "setStyle") as mock_set_style,
        ):
            tm._ensure_native_style(qapp)
            mock_set_style.assert_called_once_with("Breeze")
