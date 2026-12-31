"""Dialog factory for DayZQt.

Provides a unified interface for showing dialogs that can optionally use
custom title bar dialogs instead of system QMessageBox/QProgressDialog.
"""

from __future__ import annotations

import time
from typing import Any, ClassVar

from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QMessageBox,
    QStyle,
)

from ..theming.theme_manager import IThemeManager
from .base_dialog import BaseDialog


class CustomMessageDialog(BaseDialog):
    """Custom message dialog with optional custom title bar."""

    def __init__(
        self,
        theme_manager: IThemeManager | None,
        icon: QMessageBox.Icon,
        title: str,
        text: str,
        buttons: QMessageBox.StandardButton | None = None,
        parent: Any | None = None,
        preferences_controller: Any | None = None,
        force_custom_title_bar: bool = True,
        checkbox_text: str | None = None,
        checkbox_tooltip: str | None = None,
        checkbox_checked: bool = True,
    ) -> None:
        """Initialize the custom message dialog.

        Args:
            theme_manager: Theme manager for styling.
            icon: QMessageBox icon type.
            title: Dialog title.
            text: Dialog text.
            buttons: Optional standard buttons.
            parent: Optional parent widget.
            preferences_controller: Optional preferences controller.
            force_custom_title_bar: Force custom title bar for this dialog.
            checkbox_text: Optional checkbox label shown above the buttons.
            checkbox_tooltip: Optional tooltip for the checkbox.
            checkbox_checked: Initial checked state of the checkbox.

        """
        self._icon = icon
        self._text = text
        self._buttons = buttons
        self._checkbox_text = checkbox_text
        self._checkbox_tooltip = checkbox_tooltip
        self._checkbox_checked = checkbox_checked
        self._checkbox: QCheckBox | None = None
        self._result: QMessageBox.StandardButton | None = None
        self._button_box: Any = None
        super().__init__(
            theme_manager,
            preferences_controller=preferences_controller,
            title=title,
            parent=parent,
            force_custom_title_bar=force_custom_title_bar,
        )

    def _setup_content(self, main_layout: Any) -> None:
        """Set up dialog content with icon, text, and buttons.

        Args:
            main_layout: Main layout for dialog content.
        """
        from PyQt6.QtWidgets import QLabel

        # Create icon label
        icon_label = QLabel()
        pixmap = None
        style = QApplication.style()
        if style is not None:
            icon_map = {
                QMessageBox.Icon.Information: QStyle.StandardPixmap.SP_MessageBoxInformation,
                QMessageBox.Icon.Warning: QStyle.StandardPixmap.SP_MessageBoxWarning,
                QMessageBox.Icon.Critical: QStyle.StandardPixmap.SP_MessageBoxCritical,
                QMessageBox.Icon.Question: QStyle.StandardPixmap.SP_MessageBoxQuestion,
            }
            standard_pixmap = icon_map.get(self._icon)
            if standard_pixmap is not None:
                pixmap = style.standardIcon(standard_pixmap).pixmap(32, 32)

        if pixmap:
            icon_label.setPixmap(pixmap)

        # Create text label
        text_label = QLabel(self._text)
        text_label.setWordWrap(True)

        # Create buttons
        button_box = None
        if self._buttons:
            from PyQt6.QtWidgets import QDialogButtonBox

            button_box = QDialogButtonBox()
            if self._buttons & QMessageBox.StandardButton.Ok:
                button_box.addButton(QDialogButtonBox.StandardButton.Ok)
            if self._buttons & QMessageBox.StandardButton.Cancel:
                button_box.addButton(QDialogButtonBox.StandardButton.Cancel)
            if self._buttons & QMessageBox.StandardButton.Yes:
                button_box.addButton(QDialogButtonBox.StandardButton.Yes)
            if self._buttons & QMessageBox.StandardButton.No:
                button_box.addButton(QDialogButtonBox.StandardButton.No)
            if self._buttons & QMessageBox.StandardButton.Close:
                button_box.addButton(QDialogButtonBox.StandardButton.Close)
            if self._buttons & QMessageBox.StandardButton.No:
                no_button = button_box.button(QDialogButtonBox.StandardButton.No)
                if no_button is not None:
                    no_button.setDefault(True)
                    no_button.setAutoDefault(True)

        if self._checkbox_text:
            from PyQt6.QtWidgets import QCheckBox

            self._checkbox = QCheckBox(self._checkbox_text)
            if self._checkbox_tooltip:
                self._checkbox.setToolTip(self._checkbox_tooltip)
            self._checkbox.setChecked(self._checkbox_checked)

        # Layout
        from PyQt6.QtWidgets import QHBoxLayout

        self._button_box = button_box
        content_layout = main_layout
        if self._buttons and button_box is not None:
            hbox = QHBoxLayout()
            hbox.addWidget(icon_label, 0)
            hbox.addWidget(text_label, 1)
            content_layout.addLayout(hbox)
            if self._checkbox is not None:
                content_layout.addWidget(self._checkbox)
            content_layout.addWidget(button_box)
            button_box.clicked.connect(self._on_button_clicked)
        else:
            hbox = QHBoxLayout()
            hbox.addWidget(icon_label, 0)
            hbox.addWidget(text_label, 1)
            content_layout.addLayout(hbox)
            if self._checkbox is not None:
                content_layout.addWidget(self._checkbox)

    def _on_button_clicked(self, button: Any) -> None:
        """Resolve the clicked button to its matching QMessageBox result.

        Args:
            button: The clicked button.
        """
        from PyQt6.QtWidgets import QDialogButtonBox

        mapping = {
            QDialogButtonBox.StandardButton.Ok: QMessageBox.StandardButton.Ok,
            QDialogButtonBox.StandardButton.Cancel: QMessageBox.StandardButton.Cancel,
            QDialogButtonBox.StandardButton.Yes: QMessageBox.StandardButton.Yes,
            QDialogButtonBox.StandardButton.No: QMessageBox.StandardButton.No,
            QDialogButtonBox.StandardButton.Close: QMessageBox.StandardButton.Close,
        }
        if self._button_box is not None:
            standard = self._button_box.standardButton(button)
            self._result = mapping.get(standard, QMessageBox.StandardButton.Cancel)
        else:
            self._result = QMessageBox.StandardButton.Cancel
        self.accept()

    @property
    def is_checkbox_checked(self) -> bool:
        """Return the current checked state of the optional checkbox."""
        return self._checkbox is not None and self._checkbox.isChecked()

    def exec(self) -> int:
        """Execute the dialog and return the result.

        Returns:
            Dialog result as a QMessageBox.StandardButton value.
        """
        super().exec()
        if self._result is None:
            return int(QMessageBox.StandardButton.Cancel)
        return int(self._result)


class DialogFactory:
    """Factory for creating dialogs based on preferences."""

    # Throttle: prevent showing the same error dialog more than once
    # every _DIALOG_THROTTLE_SECONDS seconds.
    _DIALOG_THROTTLE_SECONDS = 5.0
    _last_dialog_times: ClassVar[dict[str, float]] = {}

    @classmethod
    def _should_show_dialog(cls, key: str) -> bool:
        """Return True if the dialog should be shown (throttle check)."""
        now = time.monotonic()
        last = cls._last_dialog_times.get(key, 0.0)
        if now - last < cls._DIALOG_THROTTLE_SECONDS:
            return False
        cls._last_dialog_times[key] = now
        return True

    @classmethod
    def reset_throttle(cls) -> None:
        """Reset the throttle state (useful for tests)."""
        cls._last_dialog_times.clear()

    @staticmethod
    def should_use_custom_dialogs(preferences_controller: Any | None) -> bool:
        """Check if custom dialogs should be used.

        Dialogs follow the custom title bar setting: when
        `USE_CUSTOM_TITLE_BAR` is enabled, every dialog (message boxes,
        confirmations, input prompts) is rendered with the custom title bar
        so the application keeps a single consistent look.

        Args:
            preferences_controller: Preferences controller instance.

        Returns:
            True if custom dialogs should be used, False otherwise.
        """
        if preferences_controller is None:
            return False
        use_custom = preferences_controller.get("USE_CUSTOM_TITLE_BAR", False)
        if not isinstance(use_custom, bool):
            return False
        return use_custom

    @staticmethod
    def question(
        parent: Any,
        theme_manager: IThemeManager | None,
        preferences_controller: Any | None,
        title: str,
        text: str,
        buttons: QMessageBox.StandardButton = QMessageBox.StandardButton.Yes
        | QMessageBox.StandardButton.No,
    ) -> int:
        """Show a question dialog.

        Args:
            parent: Parent widget.
            theme_manager: Theme manager for styling.
            preferences_controller: Preferences controller for settings.
            title: Dialog title.
            text: Dialog text.
            buttons: Standard buttons to show.

        Returns:
            Dialog result.
        """
        if DialogFactory.should_use_custom_dialogs(preferences_controller):
            dialog = CustomMessageDialog(
                theme_manager=theme_manager,
                icon=QMessageBox.Icon.Question,
                title=title,
                text=text,
                buttons=buttons,
                parent=parent,
                preferences_controller=preferences_controller,
            )
            return dialog.exec()
        try:
            msg_box = QMessageBox(parent)
        except TypeError:
            msg_box = QMessageBox(None)
        msg_box.setIcon(QMessageBox.Icon.Question)
        msg_box.setWindowTitle(title)
        msg_box.setText(text)
        msg_box.setStandardButtons(buttons)
        return msg_box.exec()

    @staticmethod
    def warning(
        parent: Any,
        theme_manager: IThemeManager | None,
        preferences_controller: Any | None,
        title: str,
        text: str,
        buttons: QMessageBox.StandardButton = QMessageBox.StandardButton.Ok,
    ) -> int:
        """Show a warning dialog.

        Args:
            parent: Parent widget.
            theme_manager: Theme manager for styling.
            preferences_controller: Preferences controller for settings.
            title: Dialog title.
            text: Dialog text.
            buttons: Standard buttons to show.

        Returns:
            Dialog result; Ok is returned when the dialog is suppressed
            by the throttle.
        """
        if not DialogFactory._should_show_dialog(f"warning:{title}:{text}"):
            return int(QMessageBox.StandardButton.Ok)
        if DialogFactory.should_use_custom_dialogs(preferences_controller):
            dialog = CustomMessageDialog(
                theme_manager=theme_manager,
                icon=QMessageBox.Icon.Warning,
                title=title,
                text=text,
                buttons=buttons,
                parent=parent,
                preferences_controller=preferences_controller,
            )
            return dialog.exec()
        try:
            msg_box = QMessageBox(parent)
        except TypeError:
            msg_box = QMessageBox(None)
        msg_box.setIcon(QMessageBox.Icon.Warning)
        msg_box.setWindowTitle(title)
        msg_box.setText(text)
        msg_box.setStandardButtons(buttons)
        return msg_box.exec()

    @staticmethod
    def information(
        parent: Any,
        theme_manager: IThemeManager | None,
        preferences_controller: Any | None,
        title: str,
        text: str,
        buttons: QMessageBox.StandardButton = QMessageBox.StandardButton.Ok,
    ) -> int:
        """Show an information dialog.

        Args:
            parent: Parent widget.
            theme_manager: Theme manager for styling.
            preferences_controller: Preferences controller for settings.
            title: Dialog title.
            text: Dialog text.
            buttons: Standard buttons to show.

        Returns:
            Dialog result.
        """
        if DialogFactory.should_use_custom_dialogs(preferences_controller):
            dialog = CustomMessageDialog(
                theme_manager=theme_manager,
                icon=QMessageBox.Icon.Information,
                title=title,
                text=text,
                buttons=buttons,
                parent=parent,
                preferences_controller=preferences_controller,
            )
            return dialog.exec()
        try:
            msg_box = QMessageBox(parent)
        except TypeError:
            msg_box = QMessageBox(None)
        msg_box.setIcon(QMessageBox.Icon.Information)
        msg_box.setWindowTitle(title)
        msg_box.setText(text)
        msg_box.setStandardButtons(buttons)
        return msg_box.exec()

    @staticmethod
    def _message_with_checkbox(
        icon: QMessageBox.Icon,
        parent: Any,
        theme_manager: IThemeManager | None,
        preferences_controller: Any | None,
        title: str,
        text: str,
        checkbox_text: str,
        checkbox_tooltip: str | None,
        checkbox_checked: bool,
        buttons: QMessageBox.StandardButton,
    ) -> tuple[int, bool]:
        """Show a message dialog with an optional-action checkbox.

        Args:
            icon: QMessageBox icon type.
            parent: Parent widget.
            theme_manager: Theme manager for styling.
            preferences_controller: Preferences controller for settings.
            title: Dialog title.
            text: Dialog text.
            checkbox_text: Checkbox label.
            checkbox_tooltip: Optional tooltip explaining the checkbox.
            checkbox_checked: Initial checked state of the checkbox.
            buttons: Standard buttons to show.

        Returns:
            Tuple of (dialog result, checkbox checked state). The checkbox
            state is only meaningful when the dialog was accepted.
        """
        if DialogFactory.should_use_custom_dialogs(preferences_controller):
            dialog = CustomMessageDialog(
                theme_manager=theme_manager,
                icon=icon,
                title=title,
                text=text,
                buttons=buttons,
                parent=parent,
                preferences_controller=preferences_controller,
                checkbox_text=checkbox_text,
                checkbox_tooltip=checkbox_tooltip,
                checkbox_checked=checkbox_checked,
            )
            result = dialog.exec()
            return result, dialog.is_checkbox_checked

        try:
            msg_box = QMessageBox(parent)
        except TypeError:
            msg_box = QMessageBox(None)
        msg_box.setIcon(icon)
        msg_box.setWindowTitle(title)
        msg_box.setText(text)
        msg_box.setStandardButtons(buttons)

        from PyQt6.QtWidgets import QCheckBox

        checkbox = QCheckBox(checkbox_text)
        if checkbox_tooltip:
            checkbox.setToolTip(checkbox_tooltip)
        checkbox.setChecked(checkbox_checked)
        layout = msg_box.layout()
        if layout is not None:
            layout.addWidget(checkbox)

        result = msg_box.exec()
        return result, checkbox.isChecked()

    @staticmethod
    def information_with_checkbox(
        parent: Any,
        theme_manager: IThemeManager | None,
        preferences_controller: Any | None,
        title: str,
        text: str,
        checkbox_text: str,
        checkbox_tooltip: str | None = None,
        checkbox_checked: bool = True,
        buttons: QMessageBox.StandardButton = QMessageBox.StandardButton.Ok,
    ) -> tuple[int, bool]:
        """Show an information dialog with an optional-action checkbox.

        Args:
            parent: Parent widget.
            theme_manager: Theme manager for styling.
            preferences_controller: Preferences controller for settings.
            title: Dialog title.
            text: Dialog text.
            checkbox_text: Checkbox label.
            checkbox_tooltip: Optional tooltip explaining the checkbox.
            checkbox_checked: Initial checked state of the checkbox.
            buttons: Standard buttons to show.

        Returns:
            Tuple of (dialog result, checkbox checked state). The checkbox
            state is only meaningful when the dialog was accepted.
        """
        return DialogFactory._message_with_checkbox(
            QMessageBox.Icon.Information,
            parent,
            theme_manager,
            preferences_controller,
            title,
            text,
            checkbox_text,
            checkbox_tooltip,
            checkbox_checked,
            buttons,
        )

    @staticmethod
    def question_with_checkbox(
        parent: Any,
        theme_manager: IThemeManager | None,
        preferences_controller: Any | None,
        title: str,
        text: str,
        checkbox_text: str,
        checkbox_tooltip: str | None = None,
        checkbox_checked: bool = False,
        buttons: QMessageBox.StandardButton = QMessageBox.StandardButton.Yes
        | QMessageBox.StandardButton.No,
    ) -> tuple[int, bool]:
        """Show a question dialog with an optional-action checkbox.

        Args:
            parent: Parent widget.
            theme_manager: Theme manager for styling.
            preferences_controller: Preferences controller for settings.
            title: Dialog title.
            text: Dialog text.
            checkbox_text: Checkbox label.
            checkbox_tooltip: Optional tooltip explaining the checkbox.
            checkbox_checked: Initial checked state of the checkbox.
            buttons: Standard buttons to show.

        Returns:
            Tuple of (dialog result, checkbox checked state). The checkbox
            state is only meaningful when the dialog was accepted.
        """
        return DialogFactory._message_with_checkbox(
            QMessageBox.Icon.Question,
            parent,
            theme_manager,
            preferences_controller,
            title,
            text,
            checkbox_text,
            checkbox_tooltip,
            checkbox_checked,
            buttons,
        )

    @staticmethod
    def critical(
        parent: Any,
        theme_manager: IThemeManager | None,
        preferences_controller: Any | None,
        title: str,
        text: str,
        buttons: QMessageBox.StandardButton = QMessageBox.StandardButton.Ok,
    ) -> int:
        """Show a critical error dialog.

        Critical errors are always shown to the user (no throttling) so that
        serious failures are never silently swallowed.

        Args:
            parent: Parent widget.
            theme_manager: Theme manager for styling.
            preferences_controller: Preferences controller for settings.
            title: Dialog title.
            text: Dialog text.
            buttons: Standard buttons to show.

        Returns:
            Dialog result.
        """
        if DialogFactory.should_use_custom_dialogs(preferences_controller):
            dialog = CustomMessageDialog(
                theme_manager=theme_manager,
                icon=QMessageBox.Icon.Critical,
                title=title,
                text=text,
                buttons=buttons,
                parent=parent,
                preferences_controller=preferences_controller,
            )
            return dialog.exec()
        try:
            msg_box = QMessageBox(parent)
        except TypeError:
            msg_box = QMessageBox(None)
        msg_box.setIcon(QMessageBox.Icon.Critical)
        msg_box.setWindowTitle(title)
        msg_box.setText(text)
        msg_box.setStandardButtons(buttons)
        return msg_box.exec()

    @staticmethod
    def create_custom_dialog(
        theme_manager: IThemeManager,
        preferences_controller: Any | None,
        icon: QMessageBox.Icon,
        title: str,
        text: str,
        buttons: QMessageBox.StandardButton,
        parent: Any,
    ) -> CustomMessageDialog:
        """Create a custom message dialog.

        Args:
            theme_manager: Theme manager for styling.
            preferences_controller: Preferences controller for settings.
            icon: QMessageBox icon type.
            title: Dialog title.
            text: Dialog text.
            buttons: Standard buttons to show.
            parent: Parent widget.

        Returns:
            CustomMessageDialog instance.
        """
        return CustomMessageDialog(
            theme_manager=theme_manager,
            icon=icon,
            title=title,
            text=text,
            buttons=buttons,
            parent=parent,
            preferences_controller=preferences_controller,
            force_custom_title_bar=True,
        )
