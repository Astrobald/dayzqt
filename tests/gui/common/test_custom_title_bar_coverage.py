"""Coverage tests: the custom title bar must apply to every application dialog.

When `USE_CUSTOM_TITLE_BAR` is enabled, the main window and all dialogs must
share the same appearance. These tests instantiate each dialog of the
application with the preference enabled and assert the title bar is built.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest
from PyQt6.QtWidgets import QApplication, QMessageBox

from core.interfaces.infrastructure_interfaces import IConfigStore
from gui.common.base_dialog import BaseDialog
from gui.common.dialog_factory import CustomMessageDialog
from gui.common.text_input_dialog import TextInputDialog
from gui.main.about_dialog import AboutDialog
from gui.main.cleanup_unused_mods_dialog import CleanupUnusedModsDialog
from gui.main.first_run_dialog import FirstRunDialog
from gui.main.settings_window import SettingsWindow
from gui.server_browser.direct_connect_dialog import DirectConnectDialog


class _ConfigStore(IConfigStore):
    """In-memory config store returning a fixed configuration."""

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


def _preferences(custom_title_bar: bool) -> Any:
    """Build a preferences controller with the given title bar setting."""
    from core.controllers.preferences_controller import PreferencesController

    return PreferencesController(
        _ConfigStore({"USE_CUSTOM_TITLE_BAR": custom_title_bar})
    )


def _enabled_preferences() -> Any:
    """Return a preferences controller with the custom title bar enabled."""
    return _preferences(True)


@pytest.mark.qt_test
class TestEveryDialogShowsCustomTitleBar:
    """Each dialog of the application must render the custom title bar."""

    @staticmethod
    def _assert_title_bar(dialog: BaseDialog) -> None:
        assert (
            dialog._title_bar_controller is not None
        ), f"{type(dialog).__name__} did not create a custom title bar"
        title_bar = dialog._title_bar_controller.get_custom_title_bar()
        assert title_bar is not None
        # The title bar lives in the dialog frame container's layout when the
        # frame is present, otherwise in the dialog's own layout.
        frame = getattr(dialog, "_frame_container", None)
        layout = frame.layout() if frame is not None else dialog.layout()
        assert layout is not None
        item = layout.itemAt(0)
        assert item is not None
        assert item.widget() is title_bar
        dialog.deleteLater()

    def test_about_dialog(self, qapp: QApplication) -> None:
        dialog = AboutDialog(
            MagicMock(),
            preferences_controller=_enabled_preferences(),
            parent=None,
        )
        self._assert_title_bar(dialog)

    def test_cleanup_unused_mods_dialog(self, qapp: QApplication) -> None:
        dialog = CleanupUnusedModsDialog(
            MagicMock(), preferences_controller=_enabled_preferences(), parent=None
        )
        self._assert_title_bar(dialog)

    def test_direct_connect_dialog(self, qapp: QApplication) -> None:
        dialog = DirectConnectDialog(
            theme_manager=MagicMock(),
            preferences_controller=_enabled_preferences(),
            parent=None,
        )
        self._assert_title_bar(dialog)

    def test_first_run_dialog(self, qapp: QApplication) -> None:
        dialog = FirstRunDialog(
            theme_manager=MagicMock(),
            steam_path=None,
            game_path=None,
            preferences_controller=_enabled_preferences(),
            parent=None,
        )
        self._assert_title_bar(dialog)

    def test_settings_window(self, qapp: QApplication) -> None:
        ctx = MagicMock()
        ctx.get.return_value = MagicMock()
        dialog = SettingsWindow(
            preferences_controller=_enabled_preferences(),
            ctx=ctx,
            parent=None,
        )
        self._assert_title_bar(dialog)

    def test_custom_message_dialog(self, qapp: QApplication) -> None:
        dialog = CustomMessageDialog(
            theme_manager=MagicMock(),
            icon=QMessageBox.Icon.Information,
            title="Server Status",
            text="Server appears to be offline",
            buttons=QMessageBox.StandardButton.Ok,
            preferences_controller=_enabled_preferences(),
        )
        self._assert_title_bar(dialog)

    def test_text_input_dialog(self, qapp: QApplication) -> None:
        dialog = TextInputDialog(
            theme_manager=MagicMock(),
            title="Remove ACF Entry",
            label="Enter the mod ID to remove from ACF file:",
            preferences_controller=_enabled_preferences(),
        )
        self._assert_title_bar(dialog)


@pytest.mark.qt_test
class TestDialogsWithoutCustomTitleBar:
    """With the preference disabled, no dialog builds a custom title bar."""

    def test_about_dialog_without_title_bar(self, qapp: QApplication) -> None:
        dialog = AboutDialog(
            MagicMock(),
            preferences_controller=_preferences(False),
            parent=None,
        )
        assert dialog._title_bar_controller is None
        dialog.deleteLater()

    def test_cleanup_unused_mods_still_forces_title_bar(
        self, qapp: QApplication
    ) -> None:
        """Cleanup forces the title bar regardless of the preference."""
        dialog = CleanupUnusedModsDialog(MagicMock(), preferences_controller=None)
        assert dialog._title_bar_controller is not None
        dialog.deleteLater()
