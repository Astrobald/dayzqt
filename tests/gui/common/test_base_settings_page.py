"""Tests for BaseSettingsPage common UI and abstract-method contracts."""

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QSizePolicy,
    QSpinBox,
)

from gui.common.base_settings_page import BaseSettingsPage


class _ConcretePage(BaseSettingsPage):
    """Minimal concrete subclass for testing the base class."""

    def _get_description(self) -> str:
        return "Test description"

    def _setup_specific_settings(self, form_layout: QFormLayout) -> None:
        pass


@pytest.fixture
def page(qtbot: Any) -> _ConcretePage:
    p = _ConcretePage()
    qtbot.addWidget(p)
    return p


class TestBaseSettingsPage:
    def test_setup_ui_builds_layout(self, page: _ConcretePage) -> None:
        assert page.desc_label.text() == "Test description"
        assert page.form_layout is not None
        assert page.main_layout is not None

    def test_abstract_methods_raise(self, page: _ConcretePage) -> None:
        prefs = MagicMock()
        with pytest.raises(NotImplementedError):
            BaseSettingsPage._get_description(page)
        with pytest.raises(NotImplementedError):
            BaseSettingsPage._setup_specific_settings(page, page.form_layout)
        with pytest.raises(NotImplementedError):
            BaseSettingsPage.load_config(page, prefs)
        with pytest.raises(NotImplementedError):
            BaseSettingsPage.save_config(page, prefs)
        with pytest.raises(NotImplementedError):
            BaseSettingsPage.reset_to_defaults(page, prefs)

    def test_validate_inputs_default_empty(self, page: _ConcretePage) -> None:
        assert page.validate_inputs() == []

    def test_create_spinbox_expands_horizontally(self, page: _ConcretePage) -> None:
        spinbox = page.create_spinbox()
        assert isinstance(spinbox, QSpinBox)
        policy = spinbox.sizePolicy()
        assert policy.horizontalPolicy() == QSizePolicy.Policy.Expanding
        assert policy.verticalPolicy() == QSizePolicy.Policy.Fixed

    def test_create_combobox_expands_horizontally(self, page: _ConcretePage) -> None:
        combo = page.create_combobox()
        assert isinstance(combo, QComboBox)
        policy = combo.sizePolicy()
        assert policy.horizontalPolicy() == QSizePolicy.Policy.Expanding
        assert policy.verticalPolicy() == QSizePolicy.Policy.Fixed


class TestShowValidationDialog:
    def test_custom_dialog_path(self, qapp: Any) -> None:
        with (
            patch(
                "gui.common.dialog_factory.DialogFactory" ".should_use_custom_dialogs",
                return_value=True,
            ),
            patch("gui.common.dialog_factory.DialogFactory.warning") as mock_warn,
        ):
            BaseSettingsPage.show_validation_dialog(
                "Title", "Message", theme_manager=MagicMock()
            )
        mock_warn.assert_called_once()

    def test_native_message_box_path(self, qapp: Any) -> None:
        with (
            patch(
                "gui.common.dialog_factory.DialogFactory" ".should_use_custom_dialogs",
                return_value=False,
            ),
            patch("gui.common.base_settings_page.QMessageBox") as mock_box,
        ):
            BaseSettingsPage.show_validation_dialog("T", "M")
        instance = mock_box.return_value
        instance.setIcon.assert_called_once()
        instance.setWindowTitle.assert_called_once_with("T")
        instance.setText.assert_called_once_with("M")
        instance.exec.assert_called_once()
