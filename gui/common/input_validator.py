"""Input Validation Utilities - GUI Input Protection.

This module provides utilities for validating and sanitizing user input
in GUI components to prevent abuse while preserving user experience.
"""

import re
from typing import Any

from PyQt6.QtWidgets import QLineEdit

from core.utils.mod_id_rules import (
    MAX_MOD_ID_DIGITS,
    MOD_ID_PATTERN,
    is_valid_mod_id,
)


class InputValidator:
    """Utility class for validating and sanitizing GUI input."""

    # Patterns for different input types
    # Brackets, slashes and pipes are allowed for server-name searches;
    # the sanitized text is never used as a regex.
    SEARCH_PATTERN = re.compile(r"^[a-zA-Z0-9\s\-_@#./\[\]|]+$")
    MOD_ID_PATTERN = MOD_ID_PATTERN  # re-exported for callers/tests
    SERVER_NAME_PATTERN = re.compile(r"^[a-zA-Z0-9\s\-_.@#]+$")

    # Limits for different input types
    MAX_SEARCH_LENGTH = 100
    MAX_MOD_ID_LENGTH = MAX_MOD_ID_DIGITS
    MAX_SERVER_NAME_LENGTH = 64
    MAX_PASSWORD_LENGTH = 128

    @staticmethod
    def validate_search_input(text: str) -> tuple[str, bool]:
        """Validate and sanitize search input.

        Args:
            text: The search input text

        Returns:
            tuple: (sanitized_text, is_valid)

        """
        if not text:
            return "", True

        # Length limit
        if len(text) > InputValidator.MAX_SEARCH_LENGTH:
            return text[: InputValidator.MAX_SEARCH_LENGTH], False

        # Remove problematic characters but keep most valid ones
        # Allow letters, numbers, spaces, and common search symbols
        sanitized = re.sub(r"[^\w\s\-_@#./\[\]|]", "", text)

        # Remove zero-width characters
        sanitized = re.sub(r"[\u200B\u200C\u200D\uFEFF]", "", sanitized)

        # Check if sanitized text is reasonable
        if len(sanitized.strip()) < 1:
            return "", False

        return sanitized.strip(), True

    @staticmethod
    def validate_mod_id_input(text: str) -> tuple[str, bool]:
        """Validate mod ID input against the shared Workshop ID rule.

        Args:
            text: The mod ID input text

        Returns:
            tuple: (sanitized_text, is_valid)

        """
        if not text:
            return "", True

        # Only allow digits
        sanitized = re.sub(r"[^\d]", "", text)

        return sanitized, is_valid_mod_id(sanitized, log_invalid=False)

    @staticmethod
    def validate_server_name_input(text: str) -> tuple[str, bool]:
        """Validate server name input.

        Args:
            text: The server name input text

        Returns:
            tuple: (sanitized_text, is_valid)

        """
        if not text:
            return "", True

        # Length limit
        if len(text) > InputValidator.MAX_SERVER_NAME_LENGTH:
            return text[: InputValidator.MAX_SERVER_NAME_LENGTH], False

        # Remove problematic characters
        sanitized = re.sub(r"[^\w\s\-_.@#]", "", text)

        return sanitized.strip(), True

    @staticmethod
    def validate_password_input(text: str) -> tuple[str, bool]:
        """Validate password input.

        Args:
            text: The password input text

        Returns:
            tuple: (sanitized_text, is_valid)

        """
        if not text:
            return "", True

        # Length limits
        if len(text) > InputValidator.MAX_PASSWORD_LENGTH:
            return text[: InputValidator.MAX_PASSWORD_LENGTH], False

        # Remove control characters (except common ones)
        # Allow most characters in passwords but remove dangerous ones
        sanitized = re.sub(r"[\x00\x08\x0B\x0C\x0E\x0F\x1B\x7F\r\n\t]", "", text)

        return sanitized, True

    @staticmethod
    def is_safe_length(text: str, max_length: int = 100) -> bool:
        """Check if text length is safe for processing.

        Args:
            text: The text to check
            max_length: Maximum allowed length

        Returns:
            bool: True if length is safe

        """
        return len(text) <= max_length

    @staticmethod
    def sanitize_for_display(text: str) -> str:
        """Sanitize text for safe display in GUI.

        Args:
            text: The text to sanitize

        Returns:
            str: Sanitized text safe for display

        """
        if not text:
            return ""

        # Remove potential HTML/XML tags
        sanitized = re.sub(r"<[^>]+>", "", text)

        # Remove zero-width characters
        sanitized = re.sub(r"[\u200B\u200C\u200D\uFEFF]", "", sanitized)

        # Limit length for display
        if len(sanitized) > 200:
            sanitized = sanitized[:200] + "..."

        return sanitized.strip()


class ValidationMixin:
    """Mixin class that provides validation methods for GUI components.

    Usage:
        class MyLineEdit(QLineEdit, ValidationMixin):
            def __init__(self):
                super().__init__()
                self.set_validator_type('search')
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Initialize the ValidationMixin."""
        super().__init__(*args, **kwargs)
        self._validator_type: str | None = None
        self._last_valid_text = ""

    def set_validator_type(self, validator_type: str) -> None:
        """Set the type of validator to use."""
        self._validator_type = validator_type

    def validate_input(self, text: str) -> tuple[str, bool]:
        """Validate input based on validator type."""
        if self._validator_type == "search":
            return InputValidator.validate_search_input(text)
        elif self._validator_type == "mod_id":
            return InputValidator.validate_mod_id_input(text)
        elif self._validator_type == "server_name":
            return InputValidator.validate_server_name_input(text)
        elif self._validator_type == "password":
            return InputValidator.validate_password_input(text)
        else:
            return text, True

    def get_safe_text(self) -> str:
        """Get the current text safely validated."""
        # text is a method from QLineEdit (when mixed in), call it
        # pylint: disable=no-name-in-module
        current_text = self.text() if isinstance(self, QLineEdit) else ""

        sanitized, is_valid = self.validate_input(current_text)

        if is_valid:
            self._last_valid_text = sanitized
            return sanitized
        else:
            # Return last valid text if current is invalid
            return self._last_valid_text
