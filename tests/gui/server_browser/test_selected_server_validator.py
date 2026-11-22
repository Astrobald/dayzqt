"""Tests for SelectedServerValidator."""

from gui.server_browser.selected_server_validator import (
    ISelectedServerValidator,
    SelectedServerValidator,
)


class TestSelectedServerValidator:
    """Test suite for SelectedServerValidator."""

    def setup_method(self) -> None:
        """Set up test fixtures."""
        self.validator: ISelectedServerValidator = SelectedServerValidator()

    def test_validate_server_data_valid(self) -> None:
        """Test validation with valid server data."""
        server = {
            "id": "12345",
            "ip": "192.168.1.1",
            "port": 2302,
            "name": "Test Server",
        }
        assert self.validator.validate_server_data(server)

    def test_validate_server_data_missing_id(self) -> None:
        """Test validation with missing ID."""
        server = {"ip": "192.168.1.1", "port": 2302, "name": "Test Server"}
        assert not self.validator.validate_server_data(server)

    def test_validate_server_data_missing_ip(self) -> None:
        """Test validation with missing IP."""
        server = {"id": "12345", "port": 2302, "name": "Test Server"}
        assert not self.validator.validate_server_data(server)

    def test_validate_server_data_missing_port(self) -> None:
        """Test validation with missing port."""
        server = {"id": "12345", "ip": "192.168.1.1", "name": "Test Server"}
        assert not self.validator.validate_server_data(server)

    def test_validate_server_data_empty_id(self) -> None:
        """Test validation with empty ID."""
        server = {"id": "", "ip": "192.168.1.1", "port": 2302, "name": "Test Server"}
        assert not self.validator.validate_server_data(server)

    def test_validate_server_data_empty_ip(self) -> None:
        """Test validation with empty IP."""
        server = {"id": "12345", "ip": "", "port": 2302, "name": "Test Server"}
        assert not self.validator.validate_server_data(server)

    def test_validate_server_data_empty_port(self) -> None:
        """Test validation with empty port."""
        server = {"id": "12345", "ip": "192.168.1.1", "port": "", "name": "Test Server"}
        assert not self.validator.validate_server_data(server)

    def test_validate_server_data_invalid_ip_type(self) -> None:
        """Test validation with invalid IP type."""
        server = {
            "id": "12345",
            "ip": 12345,  # Should be string
            "port": 2302,
            "name": "Test Server",
        }
        assert not self.validator.validate_server_data(server)

    def test_validate_server_data_invalid_port_type(self) -> None:
        """Test validation with invalid port type."""
        server = {
            "id": "12345",
            "ip": "192.168.1.1",
            "port": "invalid",  # Should be int or string convertible to int
            "name": "Test Server",
        }
        assert not self.validator.validate_server_data(server)

    def test_validate_server_data_port_as_string(self) -> None:
        """Test validation with port as string."""
        server = {
            "id": "12345",
            "ip": "192.168.1.1",
            "port": "2302",
            "name": "Test Server",
        }
        assert self.validator.validate_server_data(server)

    def test_validate_server_data_minimal_valid(self) -> None:
        """Test validation with minimal valid data."""
        server = {"id": "12345", "ip": "192.168.1.1", "port": 2302}
        assert self.validator.validate_server_data(server)

    def test_validate_server_data_with_extra_fields(self) -> None:
        """Test validation with extra fields."""
        server = {
            "id": "12345",
            "ip": "192.168.1.1",
            "port": 2302,
            "name": "Test Server",
            "players": 10,
            "maxPlayers": 50,
            "map": "chernarus",
            "modIds": ["mod1", "mod2"],
        }
        assert self.validator.validate_server_data(server)

    def test_sanitize_error_message_short(self) -> None:
        """Test sanitizing short error message."""
        error = ValueError("Short error message")
        result = self.validator.sanitize_error_message(error)
        assert "ValueError" in result
        assert "Short error message" in result

    def test_sanitize_error_message_long(self) -> None:
        """Test sanitizing long error message (truncation)."""
        long_message = "This is a very long error message that exceeds the 100 character limit and should be truncated"
        error = RuntimeError(long_message)
        result = self.validator.sanitize_error_message(error)
        assert "RuntimeError" in result
        assert len(result) <= 100 + len("RuntimeError: ")

    def test_sanitize_error_message_exact_limit(self) -> None:
        """Test sanitizing error message exactly at limit."""
        exact_message = "x" * 90  # 90 chars + "RuntimeError: " = 100 chars
        error = Exception(exact_message)
        result = self.validator.sanitize_error_message(error)
        assert "Exception" in result
        assert exact_message in result
        assert len(result) <= 100 + len("Exception: ")

    def test_sanitize_error_message_empty(self) -> None:
        """Test sanitizing empty error message."""
        error = Exception("")
        result = self.validator.sanitize_error_message(error)
        assert "Exception" in result

    def test_sanitize_error_message_with_special_chars(self) -> None:
        """Test sanitizing error message with special characters."""
        error = ValueError("Error with special chars: !@#$%^&*()")
        result = self.validator.sanitize_error_message(error)
        assert "ValueError" in result
        assert "!@#$%^&*()" in result

    def test_sanitize_error_message_with_newlines(self) -> None:
        """Test sanitizing error message with newlines."""
        error = RuntimeError("Error with\nmultiple\nlines")
        result = self.validator.sanitize_error_message(error)
        assert "RuntimeError" in result
        assert "\n" in result or "multiple" in result  # Newlines preserved or truncated

    def test_interface_compliance(self) -> None:
        """Test that SelectedServerValidator implements ISelectedServerValidator."""
        assert isinstance(self.validator, ISelectedServerValidator)


class TestPortTypeValidation:
    """Edge cases for port type validation (lines 47-51)."""

    def setup_method(self) -> None:
        self.validator = SelectedServerValidator()

    def test_invalid_port_type_float(self) -> None:
        """Port as float is not int/str → returns False (lines 48-51)."""
        server = {
            "id": "12345",
            "ip": "192.168.1.1",
            "port": 3.14,
            "name": "Test Server",
        }
        assert not self.validator.validate_server_data(server)

    def test_invalid_port_type_list(self) -> None:
        """Port as list is not int/str → returns False (lines 48-51)."""
        server = {
            "id": "12345",
            "ip": "192.168.1.1",
            "port": [1, 2],
            "name": "Test Server",
        }
        assert not self.validator.validate_server_data(server)

    def test_invalid_port_type_dict(self) -> None:
        """Port as dict is not int/str → returns False (lines 48-51)."""
        server = {
            "id": "12345",
            "ip": "192.168.1.1",
            "port": {"num": 2302},
            "name": "Test Server",
        }
        assert not self.validator.validate_server_data(server)


class TestIpFormatValidation:
    """Tests for IP format debug logging (line 69)."""

    def setup_method(self) -> None:
        self.validator = SelectedServerValidator()

    def test_non_numeric_ip_logs_debug(self) -> None:
        """IP with non-digit chars triggers debug log (line 69)."""
        server = {
            "id": "12345",
            "ip": "abc-server",
            "port": 2302,
            "name": "Test Server",
        }
        # Should still return True (IP format is just logged, not rejected)
        assert self.validator.validate_server_data(server) is True

    def test_ip_with_letters_valid(self) -> None:
        """IP containing letters still passes (only debug logged)."""
        server = {
            "id": "12345",
            "ip": "192.168.1.abc",
            "port": 2302,
        }
        assert self.validator.validate_server_data(server) is True


def test_sanitize_error_message_truncates_long_errors() -> None:
    """Error messages longer than 100 chars are truncated."""
    from gui.server_browser.selected_server_validator import (
        SelectedServerValidator,
    )

    validator = SelectedServerValidator()
    result = validator.sanitize_error_message(ValueError("x" * 500))
    assert result.endswith("...")
    assert len(result) < 130
