"""Standardized message boxes for ServerModsListWidget.

Extracted from ``main.py`` as a mixin: dialogs honour the user's
custom-dialog preference and fall back to QMessageBox otherwise.
"""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QMessageBox, QWidget


class MessageBoxesMixin(QWidget):
    """Message box creation honoring the custom-dialog preference."""

    # Type-only attribute contracts provided by ServerModsListWidget.
    preferences_controller: Any
    theme_manager: Any

    def _create_message_box(
        self,
        icon: QMessageBox.Icon,
        title: str,
        text: str,
        buttons: QMessageBox.StandardButton = QMessageBox.StandardButton.Ok,
    ) -> Any:
        """Create a standardized message box.

        Uses custom dialogs if enabled in preferences, otherwise uses QMessageBox.

        Args:
            icon: Message box icon.
            title: Dialog title.
            text: Dialog text.
            buttons: Standard buttons.

        Returns:
            Dialog instance (custom or QMessageBox).
        """
        from gui.common.dialog_factory import DialogFactory

        if DialogFactory.should_use_custom_dialogs(self.preferences_controller):
            return DialogFactory._create_custom_dialog(
                theme_manager=self.theme_manager,
                preferences_controller=self.preferences_controller,
                icon=icon,
                title=title,
                text=text,
                buttons=buttons,
                parent=self,
            )
        msg_box = QMessageBox(self)
        msg_box.setIcon(icon)
        msg_box.setWindowTitle(title)
        msg_box.setText(text)
        msg_box.setStandardButtons(buttons)
        msg_box.setModal(True)
        return msg_box

    def _show_message_box(
        self,
        icon: QMessageBox.Icon,
        title: str,
        text: str,
    ) -> None:
        """Show a non-blocking message box."""
        from gui.common.dialog_factory import DialogFactory

        if DialogFactory.should_use_custom_dialogs(self.preferences_controller):
            dialog = DialogFactory._create_custom_dialog(
                theme_manager=self.theme_manager,
                preferences_controller=self.preferences_controller,
                icon=icon,
                title=title,
                text=text,
                buttons=QMessageBox.StandardButton.Ok,
                parent=self,
            )
            dialog.setModal(False)
            dialog.show()
            return
        msg_box = self._create_message_box(icon, title, text)
        msg_box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        msg_box.open()
