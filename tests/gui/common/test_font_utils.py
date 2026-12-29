"""Tests for FontManager and font utility functions."""

from __future__ import annotations

from collections.abc import Generator
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QApplication

from core.config.default_config import DefaultConfig
from gui.theming.font_utils import (
    FontManager,
    get_console_font_css,
    get_console_font_size,
    get_font_css,
    get_font_manager,
    get_header_font_css,
    get_monospace_font_css,
    get_system_font_css,
    get_system_font_size,
    get_title_font_css,
    initialize_font_manager,
)

FAVORITE_MONOSPACE = [
    "Consolas",
    "Monaco",
    "DejaVu Sans Mono",
    "Liberation Mono",
    "Ubuntu Mono",
    "Source Code Pro",
    "Fira Code",
    "IBM Plex Mono",
    "JetBrains Mono",
    "Courier New",
    "Courier",
    "monospace",
]


@pytest.fixture
def reset_font_manager() -> Generator[None, None, None]:
    """Reset FontManager singleton for each test."""
    FontManager._instance = None
    FontManager._initialized = False
    yield
    FontManager._instance = None
    FontManager._initialized = False


@pytest.fixture
def font_manager(reset_font_manager: None) -> FontManager:
    """Create a fresh FontManager instance."""
    return FontManager()


def _make_mock_qfont(family: str = "TestFont", point_size: int = 10) -> MagicMock:
    font = MagicMock(spec=QFont)
    font.family.return_value = family
    font.pointSize.return_value = point_size
    return font


class TestFontManagerInit:
    """FontManager singleton and initialization."""

    def test_singleton_returns_same_instance(self, reset_font_manager: None) -> None:
        fm1 = FontManager()
        fm2 = FontManager()
        assert fm1 is fm2

    def test_init_sets_defaults(self, font_manager: FontManager) -> None:
        assert font_manager._fallback_size == DefaultConfig.WIDGET_FONT_FALLBACK_SIZE
        assert font_manager._fallback_family == "Arial"
        assert font_manager._system_font is None
        assert font_manager._system_font_info is None
        assert isinstance(font_manager._monospace_fonts, list)

    def test_init_idempotent(self, font_manager: FontManager) -> None:
        original_size = font_manager._fallback_size
        FontManager()
        assert font_manager._fallback_size == original_size

    def test_detect_monospace_fonts_returns_list(
        self, font_manager: FontManager
    ) -> None:
        fonts = font_manager._monospace_fonts
        assert isinstance(fonts, list)
        assert len(fonts) > 0


class TestInitializeWithQApplication:
    """initialize_with_qapplication: system font detection."""

    def test_uses_system_font_from_qapp(
        self, font_manager: FontManager, qapp: QApplication
    ) -> None:
        """When QApplication.instance() returns a valid QApplication, uses its font."""
        mock_font = _make_mock_qfont(family="Ubuntu", point_size=12)

        with (
            patch("gui.theming.font_utils.QFontInfo"),
            patch("PyQt6.QtGui.QGuiApplication"),
            patch.object(type(qapp), "font", return_value=mock_font),
        ):
            font_manager.initialize_with_qapplication()

        assert font_manager._fallback_size == 12
        assert font_manager._fallback_family == "Ubuntu"
        assert font_manager._system_font is mock_font

    def test_qapp_not_qapplication_uses_qgui(self, font_manager: FontManager) -> None:
        """When app is not QApplication instance, uses QGuiApplication fallback."""
        mock_font = _make_mock_qfont(family="Sans", point_size=11)
        mock_gui = MagicMock()
        mock_gui.font.return_value = mock_font
        fake_app = MagicMock(spec=[])

        with (
            patch.object(QApplication, "instance", return_value=fake_app),
            patch("PyQt6.QtGui.QGuiApplication", mock_gui),
            patch("gui.theming.font_utils.QFontInfo"),
        ):
            font_manager.initialize_with_qapplication()

        assert font_manager._fallback_size == 11
        assert font_manager._fallback_family == "Sans"

    def test_instance_none_no_font_set(self, font_manager: FontManager) -> None:
        """When QApplication.instance() returns None, no system font set."""
        with (
            patch.object(QApplication, "instance", return_value=None),
            patch("PyQt6.QtGui.QFontInfo"),
            patch("PyQt6.QtGui.QGuiApplication"),
        ):
            font_manager.initialize_with_qapplication()

        assert font_manager._system_font is None

    def test_handles_import_error(self, font_manager: FontManager) -> None:
        """When QApplication.instance() raises ImportError, logs warning and continues."""
        with (
            patch.object(QApplication, "instance", side_effect=ImportError("no qt")),
            patch("PyQt6.QtGui.QGuiApplication"),
            patch("gui.theming.font_utils.QFontInfo"),
        ):
            font_manager.initialize_with_qapplication()

    def test_system_size_zero_keeps_default(
        self, font_manager: FontManager, qapp: QApplication
    ) -> None:
        """When system font pointSize is 0, fallback size is not updated."""
        mock_font = _make_mock_qfont(family="TestFont", point_size=0)

        with (
            patch("gui.theming.font_utils.QFontInfo"),
            patch("PyQt6.QtGui.QGuiApplication"),
            patch.object(type(qapp), "font", return_value=mock_font),
        ):
            font_manager.initialize_with_qapplication()

        assert font_manager._fallback_size == DefaultConfig.WIDGET_FONT_FALLBACK_SIZE
        assert font_manager._fallback_family == "TestFont"

    def test_system_family_empty_keeps_default(
        self, font_manager: FontManager, qapp: QApplication
    ) -> None:
        """When system font family is empty, fallback family is not updated."""
        mock_font = _make_mock_qfont(family="", point_size=5)

        with (
            patch("gui.theming.font_utils.QFontInfo"),
            patch("PyQt6.QtGui.QGuiApplication"),
            patch.object(type(qapp), "font", return_value=mock_font),
        ):
            font_manager.initialize_with_qapplication()

        assert font_manager._fallback_size == 5
        assert font_manager._fallback_family == "Arial"

    def test_qfontinfo_runtime_error(
        self, font_manager: FontManager, qapp: QApplication
    ) -> None:
        """When QFontInfo raises RuntimeError, logs warning."""
        mock_font = _make_mock_qfont(family="TestFont", point_size=10)

        with (
            patch("gui.theming.font_utils.QFontInfo", side_effect=RuntimeError("bad")),
            patch("PyQt6.QtGui.QGuiApplication"),
            patch.object(type(qapp), "font", return_value=mock_font),
        ):
            font_manager.initialize_with_qapplication()


class TestFontSizeGetters:
    """Font size getter methods."""

    def test_get_system_font_size(self, font_manager: FontManager) -> None:
        assert (
            font_manager.get_system_font_size()
            == DefaultConfig.WIDGET_FONT_FALLBACK_SIZE
        )

    def test_get_system_font_family(self, font_manager: FontManager) -> None:
        assert font_manager.get_system_font_family() == "Arial"

    def test_get_monospace_font_size(self, font_manager: FontManager) -> None:
        base = font_manager.get_system_font_size()
        assert font_manager.get_monospace_font_size() == max(base - 1, 8)

    def test_get_monospace_font_size_minimum_8(self, reset_font_manager: None) -> None:
        fm = FontManager()
        with patch.object(fm, "get_system_font_size", return_value=5):
            assert fm.get_monospace_font_size() == 8

    def test_get_console_font_size(self, font_manager: FontManager) -> None:
        base = font_manager.get_system_font_size()
        assert font_manager.get_console_font_size() == max(base - 2, 8)

    def test_get_console_font_size_minimum_8(self, reset_font_manager: None) -> None:
        fm = FontManager()
        with patch.object(fm, "get_system_font_size", return_value=5):
            assert fm.get_console_font_size() == 8

    def test_get_header_font_size(self, font_manager: FontManager) -> None:
        base = font_manager.get_system_font_size()
        assert font_manager.get_header_font_size() == int(base * 1.2)

    def test_get_header_font_size_custom_multiplier(
        self, font_manager: FontManager
    ) -> None:
        base = font_manager.get_system_font_size()
        assert font_manager.get_header_font_size(2.0) == int(base * 2.0)

    def test_get_title_font_size(self, font_manager: FontManager) -> None:
        base = font_manager.get_system_font_size()
        assert font_manager.get_title_font_size() == int(base * 1.1)

    def test_get_title_font_size_custom_multiplier(
        self, font_manager: FontManager
    ) -> None:
        base = font_manager.get_system_font_size()
        assert font_manager.get_title_font_size(1.5) == int(base * 1.5)


class TestDetectMonospaceFonts:
    """_detect_monospace_fonts: QFontDatabase interaction."""

    def test_no_qapp_returns_preferred(self, reset_font_manager: None) -> None:
        """When QApplication.instance() returns None, fallback list is used."""
        mock_qapp = MagicMock()
        mock_qapp.instance.return_value = None
        with patch("PyQt6.QtWidgets.QApplication", mock_qapp):
            fm = FontManager()
            assert fm._monospace_fonts == FAVORITE_MONOSPACE

    def test_qfont_database_error_returns_fallback(
        self, reset_font_manager: None
    ) -> None:
        """When QFontDatabase raises, returns preferred list."""
        mock_qapp = MagicMock()
        mock_qapp.instance.return_value = MagicMock(spec=QFont)
        mock_qapp.font.return_value = _make_mock_qfont()

        with (
            patch("gui.theming.font_utils.QFontDatabase") as mock_db,
            patch("gui.theming.font_utils.QFontInfo"),
            patch("PyQt6.QtWidgets.QApplication", mock_qapp),
        ):
            mock_db.families.side_effect = RuntimeError("No display")
            fm = FontManager()
            assert isinstance(fm._monospace_fonts, list)
            assert len(fm._monospace_fonts) > 0

    def test_qfont_database_returns_matching_fonts(
        self, reset_font_manager: None
    ) -> None:
        """When QFontDatabase has matching fonts, returns them."""
        mock_qapp = MagicMock()
        mock_qapp.instance.return_value = MagicMock(spec=QFont)
        mock_qapp.font.return_value = _make_mock_qfont()

        with (
            patch("gui.theming.font_utils.QFontDatabase") as mock_db,
            patch("gui.theming.font_utils.QFontInfo"),
            patch("PyQt6.QtWidgets.QApplication", mock_qapp),
        ):
            mock_db.families.return_value = [
                "Consolas",
                "Arial",
                "Courier New",
                "Times",
            ]
            fm = FontManager()

            assert "Consolas" in fm._monospace_fonts
            assert "Courier New" in fm._monospace_fonts

    def test_no_matching_fonts_returns_monospace(
        self, reset_font_manager: None
    ) -> None:
        """When no preferred fonts found, returns ['monospace']."""
        mock_qapp = MagicMock()
        mock_qapp.instance.return_value = MagicMock(spec=QFont)
        mock_qapp.font.return_value = _make_mock_qfont()

        with (
            patch("gui.theming.font_utils.QFontDatabase") as mock_db,
            patch("gui.theming.font_utils.QFontInfo"),
            patch("PyQt6.QtWidgets.QApplication", mock_qapp),
        ):
            mock_db.families.return_value = ["Arial", "Times", "Helvetica"]
            fm = FontManager()
            assert fm._monospace_fonts == ["monospace"]

    def test_qfont_database_type_error_returns_fallback(
        self, reset_font_manager: None
    ) -> None:
        """When QFontDatabase raises TypeError, returns preferred list."""
        mock_qapp = MagicMock()
        mock_qapp.instance.return_value = MagicMock(spec=QFont)
        mock_qapp.font.return_value = _make_mock_qfont()

        with (
            patch("gui.theming.font_utils.QFontDatabase") as mock_db,
            patch("gui.theming.font_utils.QFontInfo"),
            patch("PyQt6.QtWidgets.QApplication", mock_qapp),
        ):
            mock_db.families.side_effect = TypeError("bad type")
            fm = FontManager()
            assert len(fm._monospace_fonts) > 0

    def test_import_error_in_detect_monospace(self, reset_font_manager: None) -> None:
        """When importing QApplication raises ImportError, returns preferred list."""
        with patch.dict("sys.modules", {"PyQt6.QtWidgets": None}):
            fm = FontManager()
            assert fm._monospace_fonts == FAVORITE_MONOSPACE

    def test_initialize_with_qapp_refilters_monospace_fonts(
        self, reset_font_manager: None, qapp: QApplication
    ) -> None:
        """Fonts detected before QApplication are re-filtered afterwards."""
        with patch.object(QApplication, "instance", return_value=None):
            fm = FontManager()
        assert fm._monospace_fonts == FAVORITE_MONOSPACE

        with patch("gui.theming.font_utils.QFontDatabase") as mock_db:
            mock_db.families.return_value = ["DejaVu Sans Mono", "Arial"]
            fm.initialize_with_qapplication()

        assert fm._monospace_fonts == ["DejaVu Sans Mono"]


class TestGetBestMonospaceFont:
    """get_best_monospace_font: best available monospace font."""

    def test_returns_first_font(self, font_manager: FontManager) -> None:
        result = font_manager.get_best_monospace_font()
        assert result == font_manager._monospace_fonts[0]

    def test_empty_fonts_returns_system_family(self, reset_font_manager: None) -> None:
        fm = FontManager()
        fm._monospace_fonts = []
        result = fm.get_best_monospace_font()
        assert result == fm.get_system_font_family()


class TestGetMonospaceFontFamily:
    """get_monospace_font_family returns best monospace font."""

    def test_returns_best_font(self, font_manager: FontManager) -> None:
        assert (
            font_manager.get_monospace_font_family()
            == font_manager.get_best_monospace_font()
        )


class TestGetMonospaceCssFamily:
    """get_monospace_css_family: CSS string generation."""

    def test_consolas_font(self, font_manager: FontManager) -> None:
        font_manager._monospace_fonts = ["Consolas"]
        css = font_manager.get_monospace_css_family()
        assert "Consolas" in css
        assert "'Courier New'" in css
        assert "monospace" in css

    def test_monaco_font(self, font_manager: FontManager) -> None:
        font_manager._monospace_fonts = ["Monaco"]
        css = font_manager.get_monospace_css_family()
        assert "Monaco" in css

    def test_dejavu_liberation_fonts(self, font_manager: FontManager) -> None:
        font_manager._monospace_fonts = ["DejaVu Sans Mono"]
        css = font_manager.get_monospace_css_family()
        assert "'DejaVu Sans Mono'" in css

        font_manager._monospace_fonts = ["Liberation Mono"]
        css = font_manager.get_monospace_css_family()
        assert "'Liberation Mono'" in css

    def test_ubuntu_source_code_fonts(self, font_manager: FontManager) -> None:
        font_manager._monospace_fonts = ["Ubuntu Mono"]
        css = font_manager.get_monospace_css_family()
        assert "'Ubuntu Mono'" in css
        assert "'DejaVu Sans Mono'" in css

        font_manager._monospace_fonts = ["Source Code Pro"]
        css = font_manager.get_monospace_css_family()
        assert "'Source Code Pro'" in css

    def test_fira_ibm_jetbrains_fonts(self, font_manager: FontManager) -> None:
        for font in ["Fira Code", "IBM Plex Mono", "JetBrains Mono"]:
            font_manager._monospace_fonts = [font]
            css = font_manager.get_monospace_css_family()
            assert f"'{font}'" in css

    def test_generic_fallback_font(self, font_manager: FontManager) -> None:
        font_manager._monospace_fonts = ["Courier"]
        css = font_manager.get_monospace_css_family()
        assert "Courier" in css
        assert "'Courier New'" in css
        assert "monospace" in css

    def test_font_with_spaces_quoted(self, font_manager: FontManager) -> None:
        font_manager._monospace_fonts = ["DejaVu Sans Mono"]
        css = font_manager.get_monospace_css_family()
        assert "'DejaVu Sans Mono'" in css

    def test_font_without_spaces_not_quoted(self, font_manager: FontManager) -> None:
        font_manager._monospace_fonts = ["Consolas"]
        css = font_manager.get_monospace_css_family()
        assert "Consolas" in css


class TestCreateScaledFont:
    """create_scaled_font: QFont creation."""

    def test_create_font_with_defaults(self, font_manager: FontManager) -> None:
        font = font_manager.create_scaled_font()
        assert isinstance(font, QFont)

    def test_create_font_with_custom_size(self, font_manager: FontManager) -> None:
        font = font_manager.create_scaled_font(base_size=14)
        assert font.pointSize() == 14

    def test_create_font_bold_italic(self, font_manager: FontManager) -> None:
        font = font_manager.create_scaled_font(bold=True, italic=True)
        assert font.bold() is True
        assert font.italic() is True

    def test_create_font_with_custom_family(self, font_manager: FontManager) -> None:
        font = font_manager.create_scaled_font(family="Consolas")
        assert font.family() == "Consolas"


class TestGetFontCss:
    """get_font_css: CSS string generation for various size types."""

    def test_default_size_type(self, font_manager: FontManager) -> None:
        css = font_manager.get_font_css()
        assert "font-family:" in css
        assert "font-size:" in css

    def test_console_size_type(self, font_manager: FontManager) -> None:
        css = font_manager.get_font_css(size_type="console")
        assert "font-family:" in css
        assert "font-size:" in css

    def test_monospace_size_type(self, font_manager: FontManager) -> None:
        css = font_manager.get_font_css(size_type="monospace")
        assert "font-family:" in css
        assert "font-size:" in css

    def test_header_size_type(self, font_manager: FontManager) -> None:
        css = font_manager.get_font_css(size_type="header")
        assert "font-family:" in css
        assert "font-size:" in css

    def test_title_size_type(self, font_manager: FontManager) -> None:
        css = font_manager.get_font_css(size_type="title")
        assert "font-family:" in css
        assert "font-size:" in css

    def test_bold_italic(self, font_manager: FontManager) -> None:
        css = font_manager.get_font_css(bold=True, italic=True)
        assert "font-weight: bold" in css
        assert "font-style: italic" in css

    def test_custom_family(self, font_manager: FontManager) -> None:
        css = font_manager.get_font_css(family="Consolas")
        assert "Consolas" in css

    def test_unknown_size_type_uses_default(self, font_manager: FontManager) -> None:
        css = font_manager.get_font_css(size_type="unknown")
        assert "font-family:" in css
        assert "font-size:" in css

    def test_family_with_spaces_is_quoted(self, font_manager: FontManager) -> None:
        css = font_manager.get_font_css(family="DejaVu Sans")
        assert "font-family: 'DejaVu Sans'" in css

    def test_family_with_fallback_list_is_not_quoted(
        self, font_manager: FontManager
    ) -> None:
        css = font_manager.get_font_css(family="'DejaVu Sans Mono', monospace")
        assert "font-family: 'DejaVu Sans Mono', monospace" in css

    def test_single_word_family_is_not_quoted(self, font_manager: FontManager) -> None:
        css = font_manager.get_font_css(family="Consolas")
        assert "font-family: Consolas" in css


class TestModuleFunctions:
    """Test module-level convenience functions."""

    def test_get_font_manager(self) -> None:
        fm = get_font_manager()
        assert isinstance(fm, FontManager)

    def test_get_system_font_size(self) -> None:
        result = get_system_font_size()
        assert isinstance(result, int)
        assert result > 0

    def test_get_console_font_size(self) -> None:
        result = get_console_font_size()
        assert isinstance(result, int)
        assert result > 0

    def test_get_font_css(self) -> None:
        css = get_font_css()
        assert "font-family:" in css
        assert "font-size:" in css

    def test_get_console_font_css(self) -> None:
        css = get_console_font_css()
        assert "font-family:" in css
        assert "font-size:" in css

    def test_get_monospace_font_css(self) -> None:
        css = get_monospace_font_css()
        assert "font-family:" in css
        assert "font-size:" in css

    def test_get_header_font_css(self) -> None:
        css = get_header_font_css()
        assert "font-family:" in css
        assert "font-size:" in css
        assert "font-weight: bold" in css

    def test_get_title_font_css(self) -> None:
        css = get_title_font_css()
        assert "font-family:" in css
        assert "font-size:" in css
        assert "font-weight: bold" in css

    def test_get_system_font_css(self) -> None:
        css = get_system_font_css()
        assert "font-family:" in css
        assert "font-size:" in css

    def test_get_console_font_css_bold(self) -> None:
        css = get_console_font_css(bold=True)
        assert "font-weight: bold" in css

    def test_get_monospace_font_css_italic(self) -> None:
        css = get_monospace_font_css(italic=True)
        assert "font-style: italic" in css

    def test_initialize_font_manager(self) -> None:
        """initialize_font_manager calls initialize_with_qapplication."""
        fm = get_font_manager()
        with patch.object(fm, "initialize_with_qapplication") as mock_init:
            initialize_font_manager()
            mock_init.assert_called_once()
