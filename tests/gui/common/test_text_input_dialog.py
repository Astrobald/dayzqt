"""Tests for gui.common.text_input_dialog."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtWidgets import QApplication, QDialog

from gui.common.text_input_dialog import TextInputDialog


@pytest.mark.qt_test
class TestTextInputDialogTitleBar:
    """The dialog must carry the custom title bar like other BaseDialogs."""

    def test_title_bar_shown_without_preferences_controller(
        self, qapp: QApplication
    ) -> None:
        """force_custom_title_bar applies even with no preferences injected."""
        dialog = TextInputDialog(
            theme_manager=MagicMock(),
            title="Remove ACF Entry",
            label="Enter the mod ID to remove from ACF file:",
            preferences_controller=None,
        )
        assert dialog._title_bar_controller is not None
        # The title bar is placed in the dialog frame container's layout.
        frame = getattr(dialog, "_frame_container", None)
        layout = frame.layout() if frame is not None else dialog.layout()
        assert layout is not None
        item = layout.itemAt(0)
        assert item is not None
        assert item.widget() is (dialog._title_bar_controller.get_custom_title_bar())
        dialog.deleteLater()

    def test_title_bar_shown_with_preferences_controller(
        self, qapp: QApplication
    ) -> None:
        dialog = TextInputDialog(
            theme_manager=MagicMock(),
            title="Remove ACF Entry",
            label="Enter the mod ID to remove from ACF file:",
            preferences_controller=MagicMock(),
        )
        assert dialog._title_bar_controller is not None
        dialog.deleteLater()


@pytest.mark.qt_test
class TestTextInputDialogContent:
    """Tests for the input field and the returned value."""

    def test_initial_text_and_placeholder(self, qapp: QApplication) -> None:
        dialog = TextInputDialog(
            theme_manager=MagicMock(),
            title="Remove ACF Entry",
            label="Enter the mod ID:",
            text="123",
            placeholder_text="e.g. 1234567890",
        )
        assert dialog.text_input.text() == "123"
        assert dialog.text_input.placeholderText() == "e.g. 1234567890"
        dialog.deleteLater()

    def test_get_text_is_trimmed(self, qapp: QApplication) -> None:
        dialog = TextInputDialog(
            theme_manager=MagicMock(),
            title="Remove ACF Entry",
            label="Enter the mod ID:",
            text="  456  ",
        )
        assert dialog.get_text() == "456"
        dialog.deleteLater()

    def test_window_title_matches_request(self, qapp: QApplication) -> None:
        dialog = TextInputDialog(
            theme_manager=MagicMock(),
            title="Remove ACF Entry",
            label="Enter the mod ID:",
        )
        assert dialog.windowTitle() == "Remove ACF Entry"
        dialog.deleteLater()


@pytest.mark.qt_test
class TestTextInputDialogHelper:
    """Tests for the get_text_value convenience helper."""

    def test_returns_entered_text_when_accepted(self, qapp: QApplication) -> None:
        def fake_exec(self: Any) -> int:
            self.text_input.setText(" 98765 ")
            return int(QDialog.DialogCode.Accepted)

        with patch("gui.common.base_dialog.BaseDialog.exec", fake_exec):
            value, ok = TextInputDialog.get_text_value(
                theme_manager=MagicMock(),
                title="Remove ACF Entry",
                label="Enter the mod ID:",
            )
        assert ok is True
        assert value == "98765"

    def test_returns_not_ok_when_rejected(self, qapp: QApplication) -> None:
        with patch(
            "gui.common.base_dialog.BaseDialog.exec",
            return_value=int(QDialog.DialogCode.Rejected),
        ):
            value, ok = TextInputDialog.get_text_value(
                theme_manager=MagicMock(),
                title="Remove ACF Entry",
                label="Enter the mod ID:",
            )
        assert ok is False
        assert value == ""


@pytest.mark.qt_test
class TestBaseDialogSetTitle:
    """set_title must keep the internal title and window title in sync."""

    def test_set_title_updates_internal_and_window_title(
        self, qapp: QApplication
    ) -> None:
        dialog = TextInputDialog(
            theme_manager=MagicMock(),
            title="Old Title",
            label="Label:",
        )
        assert dialog._dialog_title == "Old Title"
        dialog.set_title("New Title")
        assert dialog._dialog_title == "New Title"
        assert dialog.windowTitle() == "New Title"
        dialog.deleteLater()

    def test_set_title_updates_custom_title_bar(self, qapp: QApplication) -> None:
        dialog = TextInputDialog(
            theme_manager=MagicMock(),
            title="Old Title",
            label="Label:",
        )
        controller = dialog._title_bar_controller
        assert controller is not None
        title_bar = controller.get_custom_title_bar()
        assert title_bar is not None
        dialog.set_title("New Title")
        assert title_bar.title_label.text() == "New Title"
        dialog.deleteLater()
