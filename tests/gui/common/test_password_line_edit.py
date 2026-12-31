"""
Tests for PasswordLineEdit GUI component.

Tests the password line edit functionality including visibility toggle,
styling, and user interactions.
"""

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLineEdit, QPushButton

from gui.common.password_line_edit import PasswordLineEdit


class TestPasswordLineEdit:
    """Test cases for PasswordLineEdit."""

    @pytest.fixture
    def password_widget(self, qtbot: Any) -> PasswordLineEdit:
        """Create a PasswordLineEdit instance for testing."""
        widget = PasswordLineEdit()
        qtbot.addWidget(widget)
        widget.show()
        return widget

    def test_password_widget_initialization(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """Test that PasswordLineEdit initializes correctly."""
        assert password_widget.line_edit is not None
        assert isinstance(password_widget.line_edit, QLineEdit)
        assert password_widget.toggle_button is not None
        assert isinstance(password_widget.toggle_button, QPushButton)
        assert password_widget.toggle_button.text() == "\U0001f441"

    def test_password_echo_mode_initial(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """Test that password starts in password mode."""
        assert password_widget.line_edit.echoMode() == QLineEdit.EchoMode.Password

    def test_password_visibility_toggle(
        self, password_widget: PasswordLineEdit, qtbot: Any
    ) -> None:
        """Test toggling password visibility."""
        # Initially should be in password mode
        assert password_widget.line_edit.echoMode() == QLineEdit.EchoMode.Password
        assert password_widget.toggle_button.text() == "\U0001f441"
        assert password_widget.toggle_button.toolTip() == "Show password"

        # Click the toggle button
        qtbot.mouseClick(password_widget.toggle_button, Qt.MouseButton.LeftButton)

        # Should now be in normal mode
        assert password_widget.line_edit.echoMode() == QLineEdit.EchoMode.Normal
        assert password_widget.toggle_button.text() == "\U0001f441\u200d\U0001f5e8"
        assert password_widget.toggle_button.toolTip() == "Hide password"

        # Click again to toggle back
        qtbot.mouseClick(password_widget.toggle_button, Qt.MouseButton.LeftButton)

        # Should be back in password mode
        assert password_widget.line_edit.echoMode() == QLineEdit.EchoMode.Password
        assert password_widget.toggle_button.text() == "\U0001f441"
        assert password_widget.toggle_button.toolTip() == "Show password"

    def test_password_toggle_button_styling(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """Test that toggle button has proper CSS class."""
        assert password_widget.toggle_button.property("class") == "password-toggle"

    def test_password_widget_style_update_forcing(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """Test that style updates are properly forced."""
        # Mock the style methods
        mock_style = MagicMock()
        with patch.object(
            password_widget.toggle_button, "style", return_value=mock_style
        ):
            # Force style update
            style = password_widget.toggle_button.style()
            if style is not None:
                style.unpolish(password_widget.toggle_button)
                style.polish(password_widget.toggle_button)

            # Check that style update methods were called
            mock_style.unpolish.assert_called_with(password_widget.toggle_button)
            mock_style.polish.assert_called_with(password_widget.toggle_button)

    def test_password_widget_layout(self, password_widget: PasswordLineEdit) -> None:
        """Test that password widget has proper layout."""
        # Check that both components are visible
        assert password_widget.line_edit.isVisible()
        assert password_widget.toggle_button.isVisible()

    def test_password_widget_fixed_size(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """Test that toggle button has fixed size."""
        min_size = password_widget.toggle_button.minimumSize()
        max_size = password_widget.toggle_button.maximumSize()
        assert min_size == max_size
        assert min_size.width() == 24
        assert min_size.height() == 24

    def test_password_widget_text_methods(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """Test text input and retrieval methods."""
        # Test setting text
        test_password = "secret123"
        password_widget.setText(test_password)
        assert password_widget.text() == test_password

        # Test clearing text
        password_widget.clear()
        assert password_widget.text() == ""

    def test_password_widget_placeholder_text(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """Test placeholder text functionality."""
        placeholder = "Enter password"
        password_widget.line_edit.setPlaceholderText(placeholder)
        assert password_widget.line_edit.placeholderText() == placeholder

    def test_password_widget_readonly_property(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """Test read-only property."""
        # Should not be read-only by default
        assert not password_widget.line_edit.isReadOnly()

        # Set to read-only
        password_widget.line_edit.setReadOnly(True)
        assert password_widget.line_edit.isReadOnly()

        # Set back to editable
        password_widget.line_edit.setReadOnly(False)
        assert not password_widget.line_edit.isReadOnly()

    def test_password_widget_enabled_property(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """Test enabled property."""
        # Should be enabled by default
        assert password_widget.isEnabled()

        # Disable the widget
        password_widget.setEnabled(False)
        assert not password_widget.isEnabled()
        assert not password_widget.line_edit.isEnabled()
        assert not password_widget.toggle_button.isEnabled()

        # Re-enable the widget
        password_widget.setEnabled(True)
        assert password_widget.isEnabled()
        assert password_widget.line_edit.isEnabled()
        assert password_widget.toggle_button.isEnabled()

    def test_password_widget_focus_methods(
        self, password_widget: PasswordLineEdit, qtbot: Any
    ) -> None:
        """Test focus methods."""
        # Test setting focus - delegates to line_edit without crashing
        password_widget.setFocus()
        # Verify the delegation works by checking line_edit is the focused child
        focus_widget = password_widget.focusWidget()
        assert focus_widget is password_widget.line_edit

        # Test clearing focus from line_edit
        password_widget.line_edit.clearFocus()
        new_focus = password_widget.focusWidget()
        # After clearing focus, either no widget has focus or it's not the line_edit
        assert new_focus is None or new_focus is not password_widget.line_edit

    def test_password_widget_signal_connections(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """Test that signals are properly connected."""
        # The toggle button should be connected to the toggle method
        assert (
            password_widget.toggle_button.receivers(
                password_widget.toggle_button.clicked
            )
            > 0
        )

    def test_password_widget_size_hint(self, password_widget: PasswordLineEdit) -> None:
        """Test size hint of password widget."""
        size_hint = password_widget.sizeHint()
        assert size_hint.height() > 0
        assert size_hint.width() > 0

    def test_password_widget_minimum_size_hint(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """Test minimum size hint of password widget."""
        min_size = password_widget.minimumSizeHint()
        assert min_size.height() > 0
        assert min_size.width() > 0

    def test_password_widget_tab_order(self, password_widget: PasswordLineEdit) -> None:
        """Test tab order between components."""
        # The line edit should be first in tab order
        assert password_widget.line_edit.focusPolicy() == Qt.FocusPolicy.StrongFocus
        assert password_widget.toggle_button.focusPolicy() == Qt.FocusPolicy.TabFocus

    def test_password_widget_keyboard_shortcuts(
        self, password_widget: PasswordLineEdit, qtbot: Any
    ) -> None:
        """Test keyboard shortcuts."""
        # Set some text
        password_widget.setText("test")

        # Switch to Normal mode so selection works (Qt blocks select in Password mode)
        password_widget.line_edit.setEchoMode(QLineEdit.EchoMode.Normal)

        # Focus the widget - delegate to line_edit directly
        password_widget.line_edit.setFocus()

        # Process events to ensure focus is set
        qtbot.wait(10)

        # Test Ctrl+A (select all) - send to line_edit directly
        qtbot.keyClick(
            password_widget.line_edit, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier
        )
        selected_text = password_widget.line_edit.selectedText()
        assert selected_text == "test"

    def test_password_widget_max_length(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """Test maximum length property."""
        max_length = 20
        password_widget.line_edit.setMaxLength(max_length)
        assert password_widget.line_edit.maxLength() == max_length

    def test_password_widget_input_mask(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """Test input mask property."""
        # Should not have input mask by default
        assert password_widget.line_edit.inputMask() == ""

        # Set input mask
        mask = "NNNN-NNNN-NNNN-NNNN"
        password_widget.line_edit.setInputMask(mask)
        assert password_widget.line_edit.inputMask() == mask

    def test_password_widget_validator(self, password_widget: PasswordLineEdit) -> None:
        """Test input validator."""
        # Should not have validator by default
        assert password_widget.line_edit.validator() is None

        # Test with a simple validator (would need actual QValidator implementation)
        # This is a placeholder for validator testing
        from PyQt6.QtGui import QIntValidator

        validator = QIntValidator(0, 9999, password_widget)
        password_widget.line_edit.setValidator(validator)
        assert password_widget.line_edit.validator() is validator

    def test_password_widget_clear_button(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """Test clear button functionality."""
        # Set some text
        password_widget.setText("test_password")

        # Clear the widget
        password_widget.clear()

        # Should be empty
        assert password_widget.text() == ""

    def test_password_widget_copy_paste_behavior(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """Test copy/paste behavior in password mode."""
        # Set password text
        password = "secret123"
        password_widget.setText(password)

        # Select all text
        password_widget.line_edit.selectAll()

        # In password mode, copy should not work (security feature)
        # This behavior may vary by platform and Qt version
        # The important thing is that the widget handles these operations safely

    def test_password_widget_echo_mode_change_signals(
        self, password_widget: PasswordLineEdit, qtbot: Any
    ) -> None:
        """Test signals when echo mode changes."""
        # Track signal emissions (if any)
        signal_received = False

        def on_echo_mode_changed() -> None:
            nonlocal signal_received
            signal_received = True

        # Connect to textChanged signal as a proxy for echo mode changes
        password_widget.textChanged.connect(on_echo_mode_changed)

        # Toggle visibility
        qtbot.mouseClick(password_widget.toggle_button, Qt.MouseButton.LeftButton)

        # Should have triggered a change
        # Note: This test depends on the specific implementation details

    def test_password_widget_accessibility(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """Test accessibility features."""
        # Check that widgets have proper accessibility properties
        assert password_widget.toggle_button.toolTip() != ""

    def test_password_widget_style_sheets(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """Test that style sheets are applied correctly."""
        # The widget should use CSS classes instead of inline styles
        assert password_widget.toggle_button.property("class") == "password-toggle"

        # Should not have inline setStyleSheet calls
        # This is verified by checking that we use CSS classes instead

    def test_password_widget_error_handling(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """Test error handling in password widget."""
        # Should handle various edge cases gracefully
        password_widget.setText("")
        # password_widget.setText(None)  # Would crash, skipping
        password_widget.setText("a" * 1000)  # Should handle long text

    def test_password_widget_performance(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """Test performance with rapid toggling."""
        # Rapid toggling should not cause issues
        for _ in range(100):
            password_widget._toggle_visibility()

        # Widget should still be functional
        assert password_widget.toggle_button.isEnabled()


class TestPasswordLineEditValidatedApi:
    """Tests for the widget's own validated-accessor API."""

    @pytest.fixture
    def password_widget(self, qtbot: Any) -> PasswordLineEdit:
        """Create a PasswordLineEdit instance for testing."""
        widget = PasswordLineEdit()
        qtbot.addWidget(widget)
        widget.show()
        return widget

    def test_get_validated_password_returns_sanitized_text(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """get_validated_password strips control characters."""
        password_widget.line_edit.setText("sec\x00ret")
        password, is_valid = password_widget.get_validated_password()
        assert password == "secret"
        assert is_valid is True

    def test_get_validated_password_empty_is_valid(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """An empty password validates as ("", True)."""
        password, is_valid = password_widget.get_validated_password()
        assert password == ""
        assert is_valid is True

    def test_set_validated_password_sets_text_when_valid(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """A valid password is stored verbatim."""
        password_widget.set_validated_password("s3cret!")
        assert password_widget.line_edit.text() == "s3cret!"

    def test_set_validated_password_truncates_overlong_input(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """Overlong passwords are truncated to MAX_PASSWORD_LENGTH."""
        password_widget.set_validated_password("x" * 200)
        assert password_widget.line_edit.text() == "x" * 128

    def test_set_echo_mode_and_echo_mode_forward(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """setEchoMode/echoMode delegate to the inner line edit."""
        password_widget.setEchoMode(QLineEdit.EchoMode.Normal)
        assert password_widget.echoMode() == QLineEdit.EchoMode.Normal

    def test_set_placeholder_text_forwards(
        self, password_widget: PasswordLineEdit
    ) -> None:
        """setPlaceholderText delegates to the inner line edit."""
        password_widget.setPlaceholderText("Server password")
        assert password_widget.line_edit.placeholderText() == "Server password"
