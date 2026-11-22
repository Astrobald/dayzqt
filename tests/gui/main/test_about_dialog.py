"""Tests for gui.main.about_dialog."""

from __future__ import annotations

import importlib.metadata
from unittest.mock import MagicMock, patch

from PyQt6.QtWidgets import QApplication

from gui.main.about_dialog import AboutDialog, _get_version


class TestGetVersion:
    """Tests for _get_version."""

    def test_returns_version_string(self) -> None:
        result = _get_version()
        assert isinstance(result, str)
        assert len(result) > 0

    @patch(
        "importlib.metadata.version",
        side_effect=importlib.metadata.PackageNotFoundError("not found"),
    )
    @patch("pathlib.Path.exists", return_value=False)
    def test_falls_back_to_dev(
        self, mock_exists: MagicMock, mock_version: MagicMock
    ) -> None:
        result = _get_version()
        assert result == "dev"

    @patch("importlib.metadata.version", return_value="1.2.3")
    @patch("pathlib.Path.exists", return_value=False)
    def test_returns_installed_version(
        self, mock_exists: MagicMock, mock_version: MagicMock
    ) -> None:
        result = _get_version()
        assert result == "1.2.3"


class TestAboutDialogInit:
    """Tests for AboutDialog.__init__."""

    def test_creates_dialog(self, qapp: QApplication) -> None:
        theme_manager = MagicMock()
        dialog = AboutDialog(theme_manager=theme_manager, preferences_controller=None)
        assert dialog.windowTitle() == "About DayZQt (Beta)"
        assert dialog.minimumWidth() > 0
        assert dialog.maximumWidth() > 0
        dialog.deleteLater()

    def test_content_setup(self, qapp: QApplication) -> None:
        theme_manager = MagicMock()
        dialog = AboutDialog(theme_manager=theme_manager, preferences_controller=None)
        assert hasattr(dialog, "licenses_group")
        assert hasattr(dialog, "license_text")
        dialog.deleteLater()


class TestCreateAboutTab:
    """Tests for _create_about_tab."""

    def test_contains_version(self, qapp: QApplication) -> None:
        theme_manager = MagicMock()
        dialog = AboutDialog(theme_manager=theme_manager, preferences_controller=None)
        about_tab = dialog._create_about_tab()
        from PyQt6.QtWidgets import QLabel

        labels = about_tab.findChildren(QLabel)
        found_version = False
        for label in labels:
            if "Version:" in label.text():
                found_version = True
        assert found_version
        dialog.deleteLater()


class TestCreateLicensesTab:
    """Tests for _create_licenses_tab."""

    def test_contains_license_buttons(self, qapp: QApplication) -> None:
        theme_manager = MagicMock()
        dialog = AboutDialog(theme_manager=theme_manager, preferences_controller=None)
        licenses_tab = dialog._create_licenses_tab()
        from PyQt6.QtWidgets import QPushButton

        buttons = licenses_tab.findChildren(QPushButton)
        button_texts = [b.text() for b in buttons]
        assert any("python-a2s" in text for text in button_texts)
        assert any("dayzquery" in text for text in button_texts)
        assert any("DB-IP" in text for text in button_texts)
        assert any("IP-API" in text for text in button_texts)
        dialog.deleteLater()

    def test_default_license_loaded(self, qapp: QApplication) -> None:
        theme_manager = MagicMock()
        dialog = AboutDialog(theme_manager=theme_manager, preferences_controller=None)
        assert dialog.license_text.toPlainText() != ""
        dialog.deleteLater()


class TestLoadLicenseFile:
    """Tests for _load_license_file."""

    def test_loads_existing_license(self, qapp: QApplication) -> None:
        theme_manager = MagicMock()
        dialog = AboutDialog(theme_manager=theme_manager, preferences_controller=None)
        dialog._load_license_file("licenses/python-a2s_LICENSE", "python-a2s")
        assert "python-a2s" in dialog.licenses_group.title()
        assert dialog.license_text.toPlainText() != ""
        dialog.deleteLater()

    def test_nonexistent_license(self, qapp: QApplication) -> None:
        theme_manager = MagicMock()
        dialog = AboutDialog(theme_manager=theme_manager, preferences_controller=None)
        dialog._load_license_file("licenses/nonexistent_LICENSE", "nonexistent")
        text = dialog.license_text.toPlainText()
        assert "not found" in text
        dialog.deleteLater()

    def test_loads_without_license_name(self, qapp: QApplication) -> None:
        theme_manager = MagicMock()
        dialog = AboutDialog(theme_manager=theme_manager, preferences_controller=None)
        dialog._load_license_file("licenses/dayzquery_LICENSE")
        assert dialog.license_text.toPlainText() != ""
        dialog.deleteLater()


class TestCloseEvent:
    """Tests for closeEvent."""

    def test_close_event_accepts(self, qapp: QApplication) -> None:
        theme_manager = MagicMock()
        dialog = AboutDialog(theme_manager=theme_manager, preferences_controller=None)
        from PyQt6.QtGui import QCloseEvent

        event = QCloseEvent()
        dialog.closeEvent(event)
        dialog.deleteLater()

    def test_close_event_none(self, qapp: QApplication) -> None:
        theme_manager = MagicMock()
        dialog = AboutDialog(theme_manager=theme_manager, preferences_controller=None)
        dialog.closeEvent(None)
        dialog.deleteLater()
