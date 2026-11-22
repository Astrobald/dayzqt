"""
Tests for GUI input validation functionality.
"""

from typing import Any

import pytest
from PyQt6.QtWidgets import QLineEdit

from gui.common.input_validator import InputValidator, ValidationMixin


class TestInputValidator:
    """Test suite for InputValidator class."""

    def test_search_validation_valid_inputs(
        self, sample_search_inputs: dict[str, Any]
    ) -> None:
        """Test search validation with valid inputs."""
        for valid_input in sample_search_inputs["valid"]:
            sanitized, is_valid = InputValidator.validate_search_input(valid_input)
            assert is_valid, f"Input '{valid_input}' should be valid"
            assert len(sanitized) <= 100, "Sanitized input should not exceed 100 chars"
            assert (
                sanitized.strip() == sanitized
            ), "Sanitized input should not have leading/trailing spaces"

    def test_search_validation_sanitized_inputs(
        self, sample_search_inputs: dict[str, Any]
    ) -> None:
        """Test search validation with inputs that need sanitization."""
        for input_text, expected_sanitized in sample_search_inputs["sanitized"]:
            sanitized, is_valid = InputValidator.validate_search_input(input_text)
            assert is_valid, f"Sanitized input '{input_text}' should still be valid"
            assert (
                sanitized == expected_sanitized
            ), f"Expected '{expected_sanitized}', got '{sanitized}'"

    def test_search_validation_length_limits(
        self, sample_search_inputs: dict[str, Any]
    ) -> None:
        """Test search validation length limits."""
        for input_text, expected_sanitized, expected_valid in sample_search_inputs[
            "length_limited"
        ]:
            sanitized, is_valid = InputValidator.validate_search_input(input_text)
            assert (
                is_valid == expected_valid
            ), f"Validity mismatch for input length {len(input_text)}"
            assert len(sanitized) <= 100, "Sanitized input should not exceed 100 chars"
            if not expected_valid:
                assert (
                    sanitized == expected_sanitized
                ), f"Expected truncated '{expected_sanitized[:20]}...'"

    def test_search_validation_edge_cases(
        self, sample_search_inputs: dict[str, Any]
    ) -> None:
        """Test search validation edge cases."""
        for input_text, _, expected_valid in sample_search_inputs["edge_cases"]:
            sanitized, is_valid = InputValidator.validate_search_input(input_text)
            assert (
                is_valid == expected_valid
            ), f"Edge case '{input_text}' validity mismatch"
            if expected_valid:
                assert (
                    len(sanitized) > 0 or input_text == ""
                ), "Valid input should not be empty unless original was empty"

    def test_password_validation_valid_inputs(
        self, sample_password_inputs: dict[str, Any]
    ) -> None:
        """Test password validation with valid inputs."""
        for valid_input in sample_password_inputs["valid"]:
            sanitized, is_valid = InputValidator.validate_password_input(valid_input)
            assert is_valid, f"Password '{valid_input}' should be valid"
            assert len(sanitized) <= 128, "Password should not exceed 128 chars"

    def test_password_validation_sanitized_inputs(
        self, sample_password_inputs: dict[str, Any]
    ) -> None:
        """Test password validation with inputs that need sanitization."""
        for input_text, expected_sanitized in sample_password_inputs["sanitized"]:
            sanitized, is_valid = InputValidator.validate_password_input(input_text)
            assert is_valid, "Sanitized password should still be valid"
            assert (
                sanitized == expected_sanitized
            ), f"Expected '{expected_sanitized}', got '{sanitized}'"

    def test_password_validation_length_limits(
        self, sample_password_inputs: dict[str, Any]
    ) -> None:
        """Test password validation length limits."""
        for input_text, _, expected_valid in sample_password_inputs["length_limited"]:
            sanitized, is_valid = InputValidator.validate_password_input(input_text)
            assert (
                is_valid == expected_valid
            ), f"Password validity mismatch for length {len(input_text)}"
            assert len(sanitized) <= 128, "Password should not exceed 128 chars"

    def test_password_validation_control_characters(
        self, sample_password_inputs: dict[str, Any]
    ) -> None:
        """Test password validation removes control characters."""
        for input_text, expected_sanitized in sample_password_inputs["control_chars"]:
            sanitized, is_valid = InputValidator.validate_password_input(input_text)
            assert (
                is_valid
            ), "Password with control chars should still be valid after sanitization"
            assert sanitized == expected_sanitized, "Control chars not properly removed"

    def test_mod_id_validation(self) -> None:
        """Test mod ID validation against the shared 8-12 digit rule."""
        valid_mod_ids = ["12345678", "123456789", "123456789012"]
        for mod_id in valid_mod_ids:
            sanitized, is_valid = InputValidator.validate_mod_id_input(mod_id)
            assert is_valid, f"Mod ID '{mod_id}' should be valid"
            assert sanitized == mod_id

        # Out of range: 7 and 13 digits are rejected as everywhere else
        for mod_id in ["1234567", "1234567890123"]:
            sanitized, is_valid = InputValidator.validate_mod_id_input(mod_id)
            assert not is_valid, f"Mod ID '{mod_id}' should be invalid"
            assert sanitized == mod_id

        # Non-numeric characters are stripped first
        sanitized, is_valid = InputValidator.validate_mod_id_input("abc12345678")
        assert sanitized == "12345678"
        assert is_valid
        sanitized, is_valid = InputValidator.validate_mod_id_input("test")
        assert sanitized == ""
        assert not is_valid

        # Empty input is valid
        sanitized, is_valid = InputValidator.validate_mod_id_input("")
        assert sanitized == "", "Empty mod ID should return empty string"
        assert is_valid, "Empty mod ID should be valid"

    def test_server_name_validation(self) -> None:
        """Test server name validation."""
        # Valid server names
        valid_names = [
            "My DayZ Server",
            "Test Server [PVE]",
            "Community-Server_123",
            "PvP @ Night",
        ]
        for name in valid_names:
            sanitized, is_valid = InputValidator.validate_server_name_input(name)
            assert is_valid, f"Server name '{name}' should be valid"
            assert len(sanitized) <= 64, "Server name should not exceed 64 chars"

        # Invalid inputs (too long)
        long_name = "a" * 100
        sanitized, is_valid = InputValidator.validate_server_name_input(long_name)
        assert not is_valid, "Long server name should be invalid"
        assert len(sanitized) <= 64, "Should be truncated to 64 chars"

    def test_safe_length_check(self) -> None:
        """Test safe length checking."""
        assert InputValidator.is_safe_length("short", 100), "Short text should be safe"
        assert InputValidator.is_safe_length(
            "a" * 100, 100
        ), "Exact limit should be safe"
        assert not InputValidator.is_safe_length(
            "a" * 101, 100
        ), "Over limit should not be safe"
        assert InputValidator.is_safe_length("", 100), "Empty text should be safe"

    def test_display_sanitization(self) -> None:
        """Test display sanitization."""
        # HTML tags should be removed
        assert "<script>" not in InputValidator.sanitize_for_display(
            "<script>alert('xss')</script>"
        )
        assert "alert('xss')" in InputValidator.sanitize_for_display(
            "<script>alert('xss')</script>"
        )

        # Zero-width characters should be removed
        original = "test\u200b\u200c\u200d\ufeffchars"
        sanitized = InputValidator.sanitize_for_display(original)
        assert "\u200b" not in sanitized
        assert "\u200c" not in sanitized
        assert "\u200d" not in sanitized
        assert "\ufeff" not in sanitized
        assert "testchars" in sanitized

        # Long text should be truncated with ellipsis
        long_text = "a" * 250
        result = InputValidator.sanitize_for_display(long_text)
        assert len(result) <= 203  # 200 + "..."
        assert result.endswith("...")

        # Empty text should remain empty
        assert InputValidator.sanitize_for_display("") == ""

    def test_dos_protection_search(self, dos_attack_inputs: dict[str, str]) -> None:
        """Test DoS protection for search inputs."""
        # Very long input
        very_long = dos_attack_inputs["very_long"]
        sanitized, is_valid = InputValidator.validate_search_input(very_long)
        assert len(sanitized) <= 100, "Very long input should be truncated"
        assert not is_valid, "Very long input should be marked as invalid"

        # Many special characters - some are allowed by our regex
        many_special = dos_attack_inputs["many_special"]
        sanitized, is_valid = InputValidator.validate_search_input(many_special)
        assert len(sanitized) <= 100, "Many special chars should be truncated"
        # Our regex allows: letters, numbers, spaces, -_@#.[](){}:
        # So characters like : ; are preserved
        assert (
            len(sanitized.strip()) <= 100
        ), "Should be truncated but not completely empty"

        # Mixed attack
        mixed = dos_attack_inputs["mixed_attack"]
        sanitized, is_valid = InputValidator.validate_search_input(mixed)
        assert len(sanitized) <= 100, "Mixed attack should be truncated"
        assert not is_valid, "Mixed attack should be marked as invalid"

    def test_dos_protection_password(self, dos_attack_inputs: dict[str, str]) -> None:
        """Test DoS protection for password inputs."""
        # Very long input
        very_long = dos_attack_inputs["very_long"]
        sanitized, is_valid = InputValidator.validate_password_input(very_long)
        assert len(sanitized) <= 128, "Very long password should be truncated"
        assert not is_valid, "Very long password should be marked as invalid"

        # Unicode heavy input
        unicode_heavy = dos_attack_inputs["unicode_heavy"]
        sanitized, is_valid = InputValidator.validate_password_input(unicode_heavy)
        # Should preserve most characters (passwords are more permissive)
        assert len(sanitized) <= 128, "Unicode heavy password should be truncated"

    def test_unicode_handling(self) -> None:
        """Test proper Unicode handling."""
        # Valid Unicode characters should be preserved
        unicode_valid = "café résumé naïve"
        sanitized, is_valid = InputValidator.validate_search_input(unicode_valid)
        assert is_valid, "Valid Unicode should be preserved"
        assert "café" in sanitized, "Unicode accents should be preserved"

        # Control characters in Unicode should be removed
        unicode_control = "test\u0000control\u0001chars"
        sanitized, is_valid = InputValidator.validate_search_input(unicode_control)
        assert is_valid, "Unicode with control chars should be valid after sanitization"
        assert "\u0000" not in sanitized, "Control chars should be removed"
        assert "\u0001" not in sanitized, "Control chars should be removed"

    def test_regex_patterns(self) -> None:
        """Test that regex patterns work correctly."""
        # Test search pattern allows valid characters (excluding [](){} for security)
        valid_chars = "abc123-_.@#"
        sanitized, is_valid = InputValidator.validate_search_input(valid_chars)
        assert is_valid, f"Valid characters should be allowed: '{valid_chars}'"
        assert (
            sanitized == valid_chars
        ), f"Valid characters should be preserved: '{valid_chars}'"

        # Brackets are now allowed; parentheses/braces/colon remain blocked.
        unsafe_chars = "test(){}:"
        sanitized, is_valid = InputValidator.validate_search_input(unsafe_chars)
        assert "test" in sanitized, "Safe characters should be preserved"
        assert not any(
            char in sanitized for char in "(){}:"
        ), "Unsafe characters should be removed for security"

        # Test search pattern blocks invalid characters
        invalid_chars = "abc<>?`~"
        sanitized, is_valid = InputValidator.validate_search_input(invalid_chars)
        assert "abc" in sanitized, "Valid characters should be preserved"
        assert not any(
            char in sanitized for char in "<>?`~"
        ), "Invalid characters should be removed"

    def test_empty_and_whitespace_handling(self) -> None:
        """Test handling of empty and whitespace-only inputs."""
        # Empty input
        sanitized, is_valid = InputValidator.validate_search_input("")
        assert sanitized == "", "Empty input should return empty string"
        assert is_valid, "Empty input should be considered valid"

        # Whitespace only
        sanitized, is_valid = InputValidator.validate_search_input("   ")
        assert sanitized == "", "Whitespace-only should return empty string"
        assert not is_valid, "Whitespace-only should be considered invalid"

        # Mixed whitespace
        sanitized, is_valid = InputValidator.validate_search_input("\t\n\r   ")
        assert sanitized == "", "Mixed whitespace should return empty string"
        assert not is_valid, "Mixed whitespace should be considered invalid"

        # Leading/trailing whitespace
        sanitized, is_valid = InputValidator.validate_search_input("  test  ")
        assert sanitized == "test", "Leading/trailing whitespace should be stripped"
        assert is_valid, "Text with whitespace should be valid"


class TestEmptyServerNameAndPassword:
    """Empty-input early returns for server name and password validators."""

    def test_empty_server_name(self) -> None:
        sanitized, is_valid = InputValidator.validate_server_name_input("")
        assert sanitized == ""
        assert is_valid is True

    def test_empty_password(self) -> None:
        sanitized, is_valid = InputValidator.validate_password_input("")
        assert sanitized == ""
        assert is_valid is True


class _TestValidatingLineEdit(QLineEdit, ValidationMixin):
    """Concrete QLineEdit + ValidationMixin for testing."""

    def __init__(self) -> None:
        QLineEdit.__init__(self)
        ValidationMixin.__init__(self)


@pytest.mark.qt_test
class TestValidationMixin:
    """Tests for ValidationMixin dispatch and safe-text tracking."""

    def test_init_defaults(self, qapp: Any) -> None:
        edit = _TestValidatingLineEdit()
        assert edit._validator_type is None
        assert edit._last_valid_text == ""

    def test_set_validator_type(self, qapp: Any) -> None:
        edit = _TestValidatingLineEdit()
        edit.set_validator_type("search")
        assert edit._validator_type == "search"

    @pytest.mark.parametrize(
        "validator_type,text",
        [
            ("search", "hello world"),
            ("mod_id", "12345678"),
            ("server_name", "My Server"),
            ("password", "s3cret!"),
            ("unknown_type", "anything goes"),
        ],
    )
    def test_validate_input_dispatch(
        self, qapp: Any, validator_type: str, text: str
    ) -> None:
        edit = _TestValidatingLineEdit()
        edit.set_validator_type(validator_type)
        sanitized, is_valid = edit.validate_input(text)
        assert isinstance(sanitized, str)
        assert isinstance(is_valid, bool)

    def test_validate_input_matches_static_search(self, qapp: Any) -> None:
        edit = _TestValidatingLineEdit()
        edit.set_validator_type("search")
        assert edit.validate_input("foo bar") == InputValidator.validate_search_input(
            "foo bar"
        )

    def test_get_safe_text_valid(self, qapp: Any) -> None:
        edit = _TestValidatingLineEdit()
        edit.set_validator_type("search")
        edit.setText("hello")
        assert edit.get_safe_text() == "hello"
        assert edit._last_valid_text == "hello"

    def test_get_safe_text_invalid_returns_last_valid(self, qapp: Any) -> None:
        edit = _TestValidatingLineEdit()
        edit.set_validator_type("search")
        edit.setText("hello")
        edit.get_safe_text()
        edit.setText("   ")  # whitespace-only -> invalid
        assert edit.get_safe_text() == "hello"

    def test_get_safe_text_no_validator_type(self, qapp: Any) -> None:
        edit = _TestValidatingLineEdit()
        edit.setText("raw text")
        # _validator_type is None -> else branch returns (text, True)
        assert edit.get_safe_text() == "raw text"
