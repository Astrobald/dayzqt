"""Text input dialog with custom title bar integration.

A drop-in replacement for `QInputDialog.getText()` that inherits from
`BaseDialog`, so it honours the application's custom title bar instead of
falling back to the system-decorated Qt dialog.
"""

from __future__ import annotations

from typing import Any

from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from .base_dialog import BaseDialog


class TextInputDialog(BaseDialog):
    """Single-line text input dialog based on `BaseDialog`."""

    def __init__(
        self,
        theme_manager: Any | None,
        title: str,
        label: str,
        parent: QWidget | None = None,
        preferences_controller: Any | None = None,
        text: str = "",
        placeholder_text: str = "",
        force_custom_title_bar: bool = True,
    ) -> None:
        """Initialize the TextInputDialog.

        Args:
            theme_manager: Theme manager for styling.
            title: Dialog title.
            label: Prompt displayed above the input field.
            parent: Parent widget.
            preferences_controller: Preferences controller for settings.
            text: Initial content of the input field.
            placeholder_text: Placeholder shown when the field is empty.
            force_custom_title_bar: Always show the custom title bar.

        """
        self._prompt = label
        self._text = text
        self._placeholder_text = placeholder_text
        super().__init__(
            theme_manager=theme_manager,
            preferences_controller=preferences_controller,
            title=title,
            parent=parent,
            force_custom_title_bar=force_custom_title_bar,
        )

    def _setup_content(self, main_layout: QVBoxLayout) -> None:
        """Build the prompt label and the input field.

        Args:
            main_layout: Layout receiving the dialog widgets.

        """
        label = QLabel(self._prompt)
        label.setWordWrap(True)
        main_layout.addWidget(label)

        self.text_input = QLineEdit(self._text)
        if self._placeholder_text:
            self.text_input.setPlaceholderText(self._placeholder_text)
        main_layout.addWidget(self.text_input)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        main_layout.addWidget(self.button_box)

    def get_text(self) -> str:
        """Return the trimmed content of the input field."""
        return self.text_input.text().strip()

    @staticmethod
    def get_text_value(
        theme_manager: Any | None,
        title: str,
        label: str,
        parent: QWidget | None = None,
        preferences_controller: Any | None = None,
        text: str = "",
        placeholder_text: str = "",
    ) -> tuple[str, bool]:
        """Run the dialog and return the entered text with the user outcome.

        Args:
            theme_manager: Theme manager for styling.
            title: Dialog title.
            label: Prompt displayed above the input field.
            parent: Parent widget.
            preferences_controller: Preferences controller for settings.
            text: Initial content of the input field.
            placeholder_text: Placeholder shown when the field is empty.

        Returns:
            Tuple of (entered text, True when accepted, False otherwise).

        """
        dialog = TextInputDialog(
            theme_manager=theme_manager,
            title=title,
            label=label,
            parent=parent,
            preferences_controller=preferences_controller,
            text=text,
            placeholder_text=placeholder_text,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return "", False
        return dialog.get_text(), True
