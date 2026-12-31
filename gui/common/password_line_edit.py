"""Password Line Edit - Secure Password Input Widget.

Specialized widget with built-in password visibility toggle.
Enhances user experience by allowing password verification while maintaining
security best practices.

Used in API settings for secure entry of BattleMetrics and Steam API keys.

Features:
- Built-in password visibility toggle with eye symbol
- Secure default state (passwords masked)
- Tooltip guidance for user interaction
- Consistent styling with Qt theme system

Usage:
    password_edit = PasswordLineEdit()
    password_edit.textChanged.connect(validate_password)
    layout.addWidget(password_edit)
"""

from PyQt6.QtCore import Qt
from PyQt6.QtCore import pyqtSignal as Signal
from PyQt6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton, QWidget

from core.config.default_config import DefaultConfig
from core.i18n import _

from .input_validator import InputValidator


class PasswordLineEdit(QWidget):
    """A custom widget combining QLineEdit with a toggle button for password visibility.

    This widget encapsulates the logic for toggling password visibility
    using a button overlay, providing a reusable component.
    """

    textChanged = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        """Initialize the PasswordLineEdit."""
        super().__init__(parent)

        # Create layout
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Create line edit
        self.line_edit = QLineEdit()
        self.line_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.line_edit.textChanged.connect(self.textChanged)
        layout.addWidget(self.line_edit)

        # Create toggle button
        self.toggle_button = QPushButton("\U0001f441")
        self.toggle_button.setToolTip(_("Show password"))
        self.toggle_button.setAccessibleName(_("Show password"))
        self.toggle_button.setFixedSize(
            DefaultConfig.WIDGET_BUTTON_SMALL_SIZE,
            DefaultConfig.WIDGET_BUTTON_SMALL_SIZE,
        )
        self.toggle_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.toggle_button.clicked.connect(self._toggle_visibility)

        # Style the button
        self.toggle_button.setProperty("class", "password-toggle")
        # Force style update
        style = self.toggle_button.style()
        if style is not None:
            style.unpolish(self.toggle_button)
            style.polish(self.toggle_button)

        layout.addWidget(self.toggle_button)

    def _toggle_visibility(self) -> None:
        """Toggle the password visibility and update the button."""
        if self.line_edit.echoMode() == QLineEdit.EchoMode.Password:
            self.line_edit.setEchoMode(QLineEdit.EchoMode.Normal)
            self.toggle_button.setText("\U0001f441\u200d\U0001f5e8")
            self.toggle_button.setToolTip(_("Hide password"))
            self.toggle_button.setAccessibleName(_("Hide password"))
        else:
            self.line_edit.setEchoMode(QLineEdit.EchoMode.Password)
            self.toggle_button.setText("\U0001f441")
            self.toggle_button.setToolTip(_("Show password"))
            self.toggle_button.setAccessibleName(_("Show password"))

    # Proxy methods to QLineEdit interface
    def text(self) -> str:
        """Return the current password field content."""
        return self.line_edit.text()

    def setText(self, text: str) -> None:
        """Set the password field content."""
        self.line_edit.setText(text)

    def get_validated_password(self) -> tuple[str, bool]:
        """Get the password with validation and sanitization.

        Returns:
            tuple: (sanitized_password, is_valid)

        """
        password = self.line_edit.text()
        return InputValidator.validate_password_input(password)

    def set_validated_password(self, password: str) -> None:
        """Set password after validation.

        Args:
            password: The password to validate and set

        """
        sanitized, is_valid = InputValidator.validate_password_input(password)
        if is_valid:
            self.line_edit.setText(sanitized)
        else:
            # For passwords, we still set the sanitized version but it's truncated
            self.line_edit.setText(sanitized)

    def setEchoMode(self, mode: QLineEdit.EchoMode) -> None:
        """Forward the echo mode to the underlying line edit."""
        self.line_edit.setEchoMode(mode)

    def echoMode(self) -> QLineEdit.EchoMode:
        """Return the echo mode of the underlying line edit."""
        return self.line_edit.echoMode()

    def setPlaceholderText(self, text: str) -> None:
        """Forward the placeholder text to the underlying line edit."""
        self.line_edit.setPlaceholderText(text)

    def setToolTip(self, a0: str | None) -> None:
        """Forward the tooltip to the underlying line edit."""
        self.line_edit.setToolTip(a0)

    def setFocus(self) -> None:  # type: ignore[override]  # pyright: ignore[reportIncompatibleMethodOverride]
        """Override setFocus to delegate to the underlying line edit."""
        self.line_edit.setFocus()

    def clear(self) -> None:
        """Clear the password field content."""
        self.line_edit.clear()
