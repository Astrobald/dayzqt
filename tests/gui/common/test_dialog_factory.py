"""Tests for gui.common.dialog_factory."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtWidgets import QApplication, QMessageBox, QWidget

from core.interfaces.infrastructure_interfaces import IConfigStore
from gui.common.dialog_factory import CustomMessageDialog, DialogFactory


@pytest.fixture
def qapp_fixture(qapp: QApplication) -> QApplication:
    return qapp


class _FakeConfigStore(IConfigStore):
    """In-memory config store implementing the IConfigStore contract."""

    def __init__(self, config: dict[str, Any]) -> None:
        self._config = dict(config)

    @property
    def config(self) -> dict[str, Any]:
        return dict(self._config)

    def load_config(self) -> dict[str, Any]:
        return dict(self._config)

    def save_config(self, config: dict[str, Any]) -> bool:
        self._config = dict(config)
        return True

    def save_steam_username(self, username: str) -> None:
        self._config["STEAM_USERNAME"] = username


def _make_preferences(config: dict[str, Any]) -> Any:
    """Build a real PreferencesController backed by a fake config store."""
    from core.controllers.preferences_controller import PreferencesController

    return PreferencesController(_FakeConfigStore(config))


class TestShouldUseCustomDialogs:
    """Tests for DialogFactory.should_use_custom_dialogs."""

    def test_returns_false_when_preferences_controller_is_none(
        self, qapp_fixture: QApplication
    ) -> None:
        assert DialogFactory.should_use_custom_dialogs(None) is False

    def test_follows_custom_title_bar_enabled(self, qapp_fixture: QApplication) -> None:
        """The custom title bar setting alone drives custom dialogs."""
        preferences_controller = _make_preferences({"USE_CUSTOM_TITLE_BAR": True})
        assert DialogFactory.should_use_custom_dialogs(preferences_controller) is True

    def test_follows_custom_title_bar_disabled(
        self, qapp_fixture: QApplication
    ) -> None:
        preferences_controller = _make_preferences({"USE_CUSTOM_TITLE_BAR": False})
        assert DialogFactory.should_use_custom_dialogs(preferences_controller) is False

    def test_defaults_to_false_when_key_absent(
        self, qapp_fixture: QApplication
    ) -> None:
        preferences_controller = _make_preferences({"THEME_MODE": "Dark"})
        assert DialogFactory.should_use_custom_dialogs(preferences_controller) is False

    def test_ignores_non_boolean_values(self, qapp_fixture: QApplication) -> None:
        preferences_controller = _make_preferences({"USE_CUSTOM_TITLE_BAR": "yes"})
        assert DialogFactory.should_use_custom_dialogs(preferences_controller) is False


class TestDialogFactoryQuestion:
    """Tests for DialogFactory.question."""

    def test_creates_qmessagebox_when_custom_dialogs_disabled(
        self, qapp_fixture: QApplication
    ) -> None:
        preferences_controller = MagicMock()
        preferences_controller.get.return_value = False
        parent = QWidget()
        with patch.object(
            QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes
        ):
            result = DialogFactory.question(
                parent,
                MagicMock(),
                preferences_controller,
                "Title",
                "Text",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            assert result == QMessageBox.StandardButton.Yes
        parent.deleteLater()

    def test_creates_custom_dialog_when_enabled(
        self, qapp_fixture: QApplication
    ) -> None:
        preferences_controller = MagicMock()
        preferences_controller.get.return_value = True
        parent = QWidget()
        theme_manager = MagicMock()
        with patch("gui.common.dialog_factory.CustomMessageDialog") as mock_dialog:
            mock_instance = MagicMock()
            mock_instance.exec.return_value = QMessageBox.StandardButton.No
            mock_dialog.return_value = mock_instance
            result = DialogFactory.question(
                parent,
                theme_manager,
                preferences_controller,
                "Title",
                "Text",
            )
            assert result == QMessageBox.StandardButton.No
            mock_dialog.assert_called_once()
        parent.deleteLater()


class TestDialogFactoryWarning:
    """Tests for DialogFactory.warning."""

    def test_creates_qmessagebox_when_custom_dialogs_disabled(
        self, qapp_fixture: QApplication
    ) -> None:
        preferences_controller = MagicMock()
        preferences_controller.get.return_value = False
        parent = QWidget()
        with patch.object(
            QMessageBox, "exec", return_value=QMessageBox.StandardButton.Ok
        ):
            result = DialogFactory.warning(
                parent,
                MagicMock(),
                preferences_controller,
                "Title",
                "Text",
            )
            assert result == QMessageBox.StandardButton.Ok
        parent.deleteLater()

    def test_creates_custom_dialog_when_enabled(
        self, qapp_fixture: QApplication
    ) -> None:
        preferences_controller = MagicMock()
        preferences_controller.get.return_value = True
        parent = QWidget()
        theme_manager = MagicMock()
        with patch("gui.common.dialog_factory.CustomMessageDialog") as mock_dialog:
            mock_instance = MagicMock()
            mock_instance.exec.return_value = QMessageBox.StandardButton.Ok
            mock_dialog.return_value = mock_instance
            result = DialogFactory.warning(
                parent,
                theme_manager,
                preferences_controller,
                "Title",
                "Text",
            )
            assert result == QMessageBox.StandardButton.Ok
            mock_dialog.assert_called_once()
        parent.deleteLater()


class TestDialogFactoryInformation:
    """Tests for DialogFactory.information."""

    def test_creates_qmessagebox_when_custom_dialogs_disabled(
        self, qapp_fixture: QApplication
    ) -> None:
        preferences_controller = MagicMock()
        preferences_controller.get.return_value = False
        parent = QWidget()
        with patch.object(
            QMessageBox, "exec", return_value=QMessageBox.StandardButton.Ok
        ):
            result = DialogFactory.information(
                parent,
                MagicMock(),
                preferences_controller,
                "Title",
                "Text",
            )
            assert result == QMessageBox.StandardButton.Ok
        parent.deleteLater()

    def test_creates_custom_dialog_when_enabled(
        self, qapp_fixture: QApplication
    ) -> None:
        preferences_controller = MagicMock()
        preferences_controller.get.return_value = True
        parent = QWidget()
        theme_manager = MagicMock()
        with patch("gui.common.dialog_factory.CustomMessageDialog") as mock_dialog:
            mock_instance = MagicMock()
            mock_instance.exec.return_value = QMessageBox.StandardButton.Ok
            mock_dialog.return_value = mock_instance
            result = DialogFactory.information(
                parent,
                theme_manager,
                preferences_controller,
                "Title",
                "Text",
            )
            assert result == QMessageBox.StandardButton.Ok
            mock_dialog.assert_called_once()
        parent.deleteLater()


class TestDialogFactoryCritical:
    """Tests for DialogFactory.critical."""

    def test_creates_qmessagebox_when_custom_dialogs_disabled(
        self, qapp_fixture: QApplication
    ) -> None:
        preferences_controller = MagicMock()
        preferences_controller.get.return_value = False
        parent = QWidget()
        with patch.object(
            QMessageBox, "exec", return_value=QMessageBox.StandardButton.Ok
        ):
            result = DialogFactory.critical(
                parent,
                MagicMock(),
                preferences_controller,
                "Title",
                "Text",
            )
            assert result == QMessageBox.StandardButton.Ok
        parent.deleteLater()

    def test_creates_custom_dialog_when_enabled(
        self, qapp_fixture: QApplication
    ) -> None:
        preferences_controller = MagicMock()
        preferences_controller.get.return_value = True
        parent = QWidget()
        theme_manager = MagicMock()
        with patch("gui.common.dialog_factory.CustomMessageDialog") as mock_dialog:
            mock_instance = MagicMock()
            mock_instance.exec.return_value = QMessageBox.StandardButton.Ok
            mock_dialog.return_value = mock_instance
            result = DialogFactory.critical(
                parent,
                theme_manager,
                preferences_controller,
                "Title",
                "Text",
            )
            assert result == QMessageBox.StandardButton.Ok
            mock_dialog.assert_called_once()
        parent.deleteLater()


@pytest.mark.qt_test
class TestCustomMessageDialogTitleBar:
    """Regression tests for the custom title bar on CustomMessageDialog."""

    @staticmethod
    def _make_dialog(buttons: QMessageBox.StandardButton) -> CustomMessageDialog:
        return CustomMessageDialog(
            theme_manager=MagicMock(),
            icon=QMessageBox.Icon.Question,
            title="Confirm Removal",
            text="Remove this mod?",
            buttons=buttons,
        )

    def test_title_bar_shown_without_preferences_controller(
        self, qapp_fixture: QApplication
    ) -> None:
        """force_custom_title_bar applies even with no preferences injected."""
        dialog = self._make_dialog(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        assert dialog._title_bar_controller is not None
        assert dialog._title_bar_controller.get_custom_title_bar() is not None
        dialog.deleteLater()

    def test_no_button_maps_to_no(self, qapp_fixture: QApplication) -> None:
        """Declining must return No, not a blanket Ok."""
        from PyQt6.QtWidgets import QDialogButtonBox

        dialog = self._make_dialog(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        button = dialog._button_box.button(QDialogButtonBox.StandardButton.No)
        assert button is not None

        dialog._on_button_clicked(button)
        assert dialog._result == QMessageBox.StandardButton.No
        dialog.deleteLater()

    def test_yes_button_maps_to_yes(self, qapp_fixture: QApplication) -> None:
        """Clicking Yes returns Yes, so destructive flows are not blocked."""
        from PyQt6.QtWidgets import QDialogButtonBox

        dialog = self._make_dialog(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        button = dialog._button_box.button(QDialogButtonBox.StandardButton.Yes)
        assert button is not None

        dialog._on_button_clicked(button)
        assert dialog._result == QMessageBox.StandardButton.Yes
        dialog.deleteLater()

    def test_exec_returns_cancel_when_closed_without_click(
        self, qapp_fixture: QApplication
    ) -> None:
        """Closing the dialog without a click must not be read as acceptance."""
        dialog = self._make_dialog(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        with patch("gui.common.base_dialog.BaseDialog.exec", return_value=0):
            assert dialog.exec() == int(QMessageBox.StandardButton.Cancel)
        dialog.deleteLater()

    def test_exec_forwards_mapped_result(self, qapp_fixture: QApplication) -> None:
        """exec() returns the mapped standard button to the caller."""
        dialog = self._make_dialog(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        dialog._result = QMessageBox.StandardButton.Yes
        with patch("gui.common.base_dialog.BaseDialog.exec", return_value=1):
            assert dialog.exec() == int(QMessageBox.StandardButton.Yes)
        dialog.deleteLater()
