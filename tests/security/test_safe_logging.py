"""
Tests for safe logging functionality.
"""

import logging
import os
from unittest.mock import Mock, patch

import pytest

from core.utils.safe_logging import (
    SafeLogger,
    SanitizingLogFilter,
    add_sanitizing_filter_to_handlers,
    is_debug_mode,
    log_exception_safely,
    safe_error_log,
    sanitize_error_message,
)


class TestSafeLogging:
    """Test suite for safe logging utilities."""

    def test_is_debug_mode(self) -> None:
        """Test debug mode detection."""
        # Test debug mode enabled
        with patch.dict(os.environ, {"DEBUG": "1"}):
            assert is_debug_mode(), "Should detect debug mode when DEBUG=1"

        with patch.dict(os.environ, {"DEBUG": "true"}):
            assert is_debug_mode(), "Should detect debug mode when DEBUG=true"

        with patch.dict(os.environ, {"DEBUG": "YES"}):
            assert is_debug_mode(), "Should detect debug mode when DEBUG=YES"

        # Test debug mode disabled
        with patch.dict(os.environ, {}, clear=True):
            assert (
                not is_debug_mode()
            ), "Should not detect debug mode when DEBUG not set"

        with patch.dict(os.environ, {"DEBUG": "0"}):
            assert not is_debug_mode(), "Should not detect debug mode when DEBUG=0"

        with patch.dict(os.environ, {"DEBUG": "false"}):
            assert not is_debug_mode(), "Should not detect debug mode when DEBUG=false"

    def test_is_debug_mode_namespaced_var(self) -> None:
        """DAYZQT_DEBUG takes precedence over the generic DEBUG var."""
        with patch.dict(os.environ, {"DAYZQT_DEBUG": "1"}, clear=True):
            assert is_debug_mode(), "Should detect debug mode when DAYZQT_DEBUG=1"

        with patch.dict(os.environ, {"DAYZQT_DEBUG": "0", "DEBUG": "1"}, clear=True):
            assert not is_debug_mode(), "DAYZQT_DEBUG=0 must override DEBUG=1"

    def test_sanitize_error_message(self) -> None:
        """Test error message sanitization."""
        # Test user home path sanitization
        message_with_home_path = (
            "Error in /home/user/file.py and /home/user/app/main.py"
        )
        sanitized = sanitize_error_message(message_with_home_path)
        assert "~" in sanitized, "Should redact user home path"
        assert "/home/user" not in sanitized, "Should remove actual home path"

        # Test deep path sanitization (3+ segments)
        message_with_deep_path = "Error in /usr/bin/python3 and /var/log/app/server.log"
        sanitized = sanitize_error_message(message_with_deep_path)
        assert "[REDACTED_PATH]" in sanitized, "Should redact deep file paths"

        # Test short paths should NOT be redacted (2 segments)
        message_with_short_path = "Error in /home/user/file.py"
        sanitized = sanitize_error_message(message_with_short_path)
        assert "~" in sanitized, "Should redact user home"
        assert "/home/user" not in sanitized, "Should remove actual home path"

        # Test API key sanitization
        message_with_keys = "api_key=abc123def456 and token=xyz789uvw012"
        sanitized = sanitize_error_message(message_with_keys)
        assert "api_key=[REDACTED]" in sanitized, "Should redact API keys"
        assert "token=[REDACTED]" in sanitized, "Should redact tokens"
        assert "abc123def456" not in sanitized, "Should remove actual API key"
        assert "xyz789uvw012" not in sanitized, "Should remove actual token"

        # Test API keys in URLs
        url_with_key = "Request to https://api.example.com?key=secret123"
        sanitized = sanitize_error_message(url_with_key)
        assert "key=[REDACTED]" in sanitized, "Should redact API key in URL"
        assert "secret123" not in sanitized, "Should remove actual API key from URL"

        # Test IP addresses should NOT be redacted (public server info)
        message_with_ips = "Connection from 192.168.1.100 and 10.0.0.1"
        sanitized = sanitize_error_message(message_with_ips)
        assert (
            "192.168.1.100" in sanitized
        ), "Should preserve IP addresses (public info)"
        assert "10.0.0.1" in sanitized, "Should preserve IP addresses (public info)"

        # Test localhost IPs should be preserved
        localhost_message = "Connection from 127.0.0.1 and localhost"
        sanitized = sanitize_error_message(localhost_message)
        assert "127.0.0.1" in sanitized, "Should preserve localhost IPs"

        # Test normal message should be preserved
        normal_message = "Simple error message without sensitive data"
        sanitized = sanitize_error_message(normal_message)
        assert sanitized == normal_message, "Normal message should be preserved"

    def test_sanitize_url_userinfo_credentials(self) -> None:
        """Userinfo in URLs is redacted; @ elsewhere survives untouched."""
        # Credentials embedded in the URL authority must not survive.
        sanitized = sanitize_error_message(
            "Request to https://user:s3cret@api.example.com/v1 failed"
        )
        assert "s3cret" not in sanitized
        assert "https://***@api.example.com/v1" in sanitized

        # An @ in the URL path is not userinfo; a plain email address is
        # redacted by the pre-existing email pattern, not by this rule.
        sanitized = sanitize_error_message(
            "See https://example.com/@team and mail ops@example.com"
        )
        assert "https://example.com/@team" in sanitized
        assert "[EMAIL]" in sanitized

        # Test URLs should NOT be censored (public server info)
        url_message = "HTTP 400 for https://api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v0001/"
        sanitized = sanitize_error_message(url_message)
        assert sanitized == url_message, "Should preserve API URLs"

        # Test other URL protocols
        ftp_url = "FTP error for ftp://example.com/path/to/file"
        sanitized = sanitize_error_message(ftp_url)
        assert sanitized == ftp_url, "Should preserve FTP URLs"

        # Multiple URLs in one message must all survive intact
        two_urls = "First https://a.example.com/x then https://b.example.com/y end"
        sanitized = sanitize_error_message(two_urls)
        assert sanitized == two_urls

        # Test Steam ID sanitization (64-bit numeric IDs)
        steam_id_message = "User Steam ID: 76561198012345678 has mods"
        sanitized = sanitize_error_message(steam_id_message)
        assert "[USER_STEAM_ID]" in sanitized, "Should redact Steam ID"
        assert "76561198012345678" not in sanitized, "Should remove actual Steam ID"

        # Test Windows user path sanitization
        win_message = "Config saved to C:\\Users\\JohnDoe\\AppData\\Local\\DayZQt"
        sanitized = sanitize_error_message(win_message)
        assert "%HOMEDRIVE%%HOMEPATH%" in sanitized, "Should redact Windows user path"
        assert (
            "C:\\Users\\JohnDoe" not in sanitized
        ), "Should remove actual Windows home path"

        # Test macOS user path sanitization
        macos_message = (
            "Config saved to /Users/johndoe/Library/Application Support/DayZQt"
        )
        sanitized = sanitize_error_message(macos_message)
        assert "~" in sanitized, "Should redact macOS user path"
        assert "/Users/johndoe" not in sanitized, "Should remove actual macOS home path"

        # Test Authorization: Bearer header format
        bearer_message = "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
        sanitized = sanitize_error_message(bearer_message)
        assert (
            "Authorization: Bearer [REDACTED]" in sanitized
        ), "Should redact Bearer token in header format"
        assert (
            "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9" not in sanitized
        ), "Should remove actual Bearer token"

        # Test Flatpak path redaction
        flatpak_message = "Flatpak app data in /var/lib/flatpak/app/com.dayzqt"
        sanitized = sanitize_error_message(flatpak_message)
        assert "[FLATPAK_PATH]" in sanitized, "Should redact Flatpak path"
        assert "/var/lib/flatpak" not in sanitized, "Should remove actual Flatpak path"

        # Test Snap path redaction
        snap_message = "Snap app data in /home/user/snap/dayzqt/common"
        sanitized = sanitize_error_message(snap_message)
        assert "~" in sanitized, "Should redact Snap home path"
        assert "/home/user" not in sanitized, "Should remove actual home path from Snap"

    def test_safe_error_log_production_mode(self) -> None:
        """Test safe error logging in production mode."""
        mock_logger = Mock()
        test_message = "Error in /home/user/app.py: api_key=secret123"
        test_exception = ValueError("Test exception")

        with (
            patch("core.utils.safe_logging.is_debug_mode", return_value=False),
            patch(
                "core.utils.safe_logging.get_redact_paths_setting", return_value=True
            ),
        ):
            safe_error_log(mock_logger, test_message, test_exception)

        mock_logger.log.assert_called_once()
        args, _ = mock_logger.log.call_args
        assert args[0] == logging.ERROR, "Should use ERROR level"

        sanitized_message = args[1]
        assert "~" in sanitized_message, "Should redact user home path"
        assert "api_key=[REDACTED]" in sanitized_message, "Should redact API key"
        assert "secret123" not in sanitized_message, "Should not contain actual API key"

    def test_safe_error_log_debug_mode(self) -> None:
        """Test safe error logging in debug mode."""
        mock_logger = Mock()
        test_message = "Error in /home/user/app.py: api_key=secret123"
        test_exception = ValueError("Test exception")

        with (
            patch("core.utils.safe_logging.is_debug_mode", return_value=True),
            patch(
                "core.utils.safe_logging.get_redact_paths_setting", return_value=True
            ),
            patch(
                "core.utils.safe_logging.traceback.format_exception",
                return_value="Traceback (most recent call last):\n  File test.py, line 1\nValueError: Test",
            ),
        ):
            safe_error_log(mock_logger, test_message, test_exception)

        mock_logger.log.assert_called_once()
        args, _ = mock_logger.log.call_args
        assert args[0] == logging.ERROR, "Should use ERROR level"

        log_message = args[1]
        assert "~" in log_message, "Should redact user home path in message"
        assert "api_key=[REDACTED]" in log_message, "Should redact API key in message"
        assert "Traceback:" in log_message, "Should include traceback in debug mode"

    def test_safe_error_log_no_exception(self) -> None:
        """Test safe error logging without exception."""
        mock_logger = Mock()
        test_message = "Simple error message"

        safe_error_log(mock_logger, test_message)

        mock_logger.log.assert_called_once()
        args, _ = mock_logger.log.call_args
        assert args[0] == logging.ERROR, "Should use ERROR level"
        assert args[1] == test_message, "Should pass message unchanged"

    def test_safe_error_log_production_mode_with_traceback(self) -> None:
        """Test safe error logging in production mode with traceback sanitization."""
        mock_logger = Mock()
        test_message = "Error in /home/user/app.py: api_key=secret123"
        test_exception = ValueError("Test exception")

        with (
            patch("core.utils.safe_logging.is_debug_mode", return_value=False),
            patch(
                "core.utils.safe_logging.get_redact_paths_setting", return_value=True
            ),
            patch(
                "core.utils.safe_logging.traceback.format_exception",
                return_value="Traceback (most recent call last):\n  File test.py, line 1\nValueError: Test",
            ),
        ):
            safe_error_log(mock_logger, test_message, test_exception)

        mock_logger.log.assert_called_once()
        args, _ = mock_logger.log.call_args
        assert args[0] == logging.ERROR, "Should use ERROR level"

        log_message = args[1]
        assert "~" in log_message, "Should redact user home path in traceback"
        assert "api_key=[REDACTED]" in log_message, "Should redact API key in traceback"
        assert (
            "Traceback:" in log_message
        ), "Should include traceback in production mode"

    def test_log_exception_safely_basic(self) -> None:
        """Test basic exception logging."""
        mock_logger = Mock()
        test_context = "test_operation"
        test_exception = ValueError("Test error")

        log_exception_safely(mock_logger, test_context, test_exception)

        mock_logger.error.assert_called_once()
        args, _ = mock_logger.error.call_args
        log_message = args[0]

        assert "Exception in test_operation" in log_message, "Should include context"
        assert (
            "ValueError: Test error" in log_message
        ), "Should include exception type and message"

    def test_log_exception_safely_with_extra_data(self) -> None:
        """Test exception logging with extra data."""
        mock_logger = Mock()
        test_context = "test_operation"
        test_exception = ValueError("Test error")
        extra_data = {
            "user_id": "12345",
            "api_key": "secret123",
            "path": "/home/user/app/config/services/api/client.py",
        }

        log_exception_safely(mock_logger, test_context, test_exception, extra_data)

        mock_logger.error.assert_called_once()
        args, _ = mock_logger.error.call_args
        log_message = args[0]

        assert "Context:" in log_message, "Should include extra data context"
        assert "user_id" in log_message, "Should include safe extra data"
        assert "12345" in log_message, "Should include safe values"
        assert '"api_key"' in log_message, "Should include API key in JSON context"
        assert (
            "[REDACTED_PATH]" in log_message
        ), "Should redact deep paths in extra data"

    def test_log_exception_safely_debug_mode(self) -> None:
        """Test exception logging in debug mode."""
        mock_logger = Mock()
        test_context = "test_operation"
        test_exception = ValueError("Test error")

        with (
            patch("core.utils.safe_logging.is_debug_mode", return_value=True),
            patch(
                "core.utils.safe_logging.traceback.format_exception",
                return_value="Test traceback",
            ),
        ):
            log_exception_safely(mock_logger, test_context, test_exception)

        mock_logger.error.assert_called_once()
        args, _ = mock_logger.error.call_args
        log_message = args[0]

        assert "Stack trace:" in log_message, "Should include stack trace in debug mode"
        assert "Test traceback" in log_message, "Should include actual traceback"

    def test_log_exception_safely_extra_data_error_handling(self) -> None:
        """Test exception logging with problematic extra data."""
        mock_logger = Mock()
        test_context = "test_operation"
        test_exception = ValueError("Test error")

        # Test with non-serializable extra data
        problematic_data = {
            "normal": "value",
            "problematic": object(),  # Can't be JSON serialized
        }

        log_exception_safely(
            mock_logger, test_context, test_exception, problematic_data
        )

        # Should still log the main exception without crashing
        mock_logger.error.assert_called_once()
        args, _ = mock_logger.error.call_args
        log_message = args[0]

        assert (
            "Exception in test_operation" in log_message
        ), "Should still log main exception"

    def test_edge_cases(self) -> None:
        """Test edge cases and error conditions."""
        mock_logger = Mock()

        # Test with None message
        with pytest.raises(TypeError):
            safe_error_log(mock_logger, None)  # type: ignore[arg-type]

        # Test with very long message
        very_long_message = "x" * 10000
        safe_error_log(mock_logger, very_long_message)

        mock_logger.log.assert_called_once()
        args, _ = mock_logger.log.call_args
        assert len(args[1]) > 0, "Should handle long messages"

        # Test with complex exception
        try:
            # Create a nested exception
            try:
                raise ValueError("Inner error")
            except ValueError as e:
                raise RuntimeError("Outer error") from e
        except RuntimeError as test_exception:
            log_exception_safely(mock_logger, "nested_test", test_exception)

            mock_logger.error.assert_called()
            args, _ = mock_logger.error.call_args
            log_message = args[0]
            assert (
                "RuntimeError: Outer error" in log_message
            ), "Should handle nested exceptions"

    def test_sanitizing_log_filter(self) -> None:
        """Test SanitizingLogFilter functionality."""
        log_filter = SanitizingLogFilter()
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg="Error in /home/user/file.py",
            args=(),
            exc_info=None,
        )

        result = log_filter.filter(record)
        assert result is True, "Filter should return True"
        assert "~" in record.msg, "Should sanitize paths in LogRecord"
        assert "/home/user" not in record.msg, "Should remove actual paths"

    def test_sanitizing_log_filter_with_args(self) -> None:
        """Test SanitizingLogFilter with formatted arguments."""
        log_filter = SanitizingLogFilter()
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg="User %s has Steam ID %s",
            args=("/home/user123/config", "76561198012345678"),
            exc_info=None,
        )

        log_filter.filter(record)
        formatted_msg = record.getMessage()
        assert "~" in formatted_msg, "Should sanitize first arg in formatted message"
        assert (
            "[USER_STEAM_ID]" in formatted_msg
        ), "Should sanitize Steam ID in formatted message"
        assert "/home/user123" not in formatted_msg, "Should remove actual home path"
        assert "76561198012345678" not in formatted_msg, "Should remove actual Steam ID"

    def test_macos_path_redaction(self) -> None:
        """Test macOS user path redaction."""
        macos_message = "Config at /Users/johndoe/Library/Application Support/DayZQt"
        sanitized = sanitize_error_message(macos_message)
        assert "~" in sanitized, "Should redact macOS user path"
        assert "/Users/johndoe" not in sanitized, "Should remove actual macOS home path"

    def test_steam_id_vs_mod_id(self) -> None:
        """Test that Steam IDs (17-19 digits) are redacted but mod IDs (9-10 digits) are not."""
        # Steam ID (17 digits) - should be redacted
        steam_msg = "User 76561198012345678 has mods"
        sanitized = sanitize_error_message(steam_msg)
        assert "[USER_STEAM_ID]" in sanitized, "Should redact Steam ID (17 digits)"
        assert "76561198012345678" not in sanitized, "Should remove actual Steam ID"

        # Mod ID (10 digits) - should NOT be redacted
        mod_msg = "Mod 2572328470 downloaded"
        sanitized = sanitize_error_message(mod_msg)
        assert "2572328470" in sanitized, "Should NOT redact mod ID (10 digits)"
        assert "[USER_STEAM_ID]" not in sanitized, "Should not redact mod ID"

        # 16-digit number (not a Steam ID) - should NOT be redacted
        sixteen_msg = "Code 1234567890123456 valid"
        sanitized = sanitize_error_message(sixteen_msg)
        assert "1234567890123456" in sanitized, "Should NOT redact 16-digit number"

    def test_add_sanitizing_filter_to_handlers(self) -> None:
        """Test adding sanitizing filter to handlers."""
        import io

        root_logger = logging.getLogger()
        original_handlers = root_logger.handlers[:]

        stream = io.StringIO()
        test_handler = logging.StreamHandler(stream)
        test_handler.setFormatter(logging.Formatter("%(message)s"))
        root_logger.addHandler(test_handler)

        try:
            add_sanitizing_filter_to_handlers()

            record = logging.LogRecord(
                name="test_filter",
                level=logging.INFO,
                pathname="test.py",
                lineno=1,
                msg="Path: /home/user/secret",
                args=(),
                exc_info=None,
            )
            test_handler.handle(record)

            output = stream.getvalue()
            assert "~" in output, "Should sanitize paths in handler output"
        finally:
            root_logger.removeHandler(test_handler)
            root_logger.handlers = original_handlers

    def test_integration_filter_applied_to_all_handlers(self) -> None:
        """Integration test: Verify filter is applied to all handlers after setup."""
        import io

        root_logger = logging.getLogger()
        original_handlers = root_logger.handlers[:]

        # Simulate GUI initialization scenario
        terminal_handler = logging.StreamHandler(io.StringIO())
        gui_handler = logging.StreamHandler(io.StringIO())
        file_handler = logging.StreamHandler(io.StringIO())

        # Add handlers first
        root_logger.addHandler(terminal_handler)
        root_logger.addHandler(gui_handler)
        root_logger.addHandler(file_handler)

        try:
            # Now apply filter (simulating the fix)
            add_sanitizing_filter_to_handlers()

            # Verify all handlers have the filter
            for handler in [terminal_handler, gui_handler, file_handler]:
                has_filter = any(
                    isinstance(f, SanitizingLogFilter) for f in handler.filters
                )
                assert has_filter, f"Handler {handler} should have SanitizingLogFilter"

            # Verify sanitization works through each handler
            test_msg = "Error in /home/user/secret"
            for handler in [terminal_handler, gui_handler, file_handler]:
                record = logging.LogRecord(
                    name="test",
                    level=logging.INFO,
                    pathname="test.py",
                    lineno=1,
                    msg=test_msg,
                    args=(),
                    exc_info=None,
                )
                handler.handle(record)
                output = handler.stream.getvalue()
                assert "~" in output, f"Handler {handler} should sanitize paths"
        finally:
            for h in [terminal_handler, gui_handler, file_handler]:
                root_logger.removeHandler(h)
            root_logger.handlers = original_handlers

    def test_phone_number_sanitization(self) -> None:
        """Test phone number redaction."""
        # International format with spaces
        intl_msg = "Contact +33 6 12 34 56 78 for support"
        sanitized = sanitize_error_message(intl_msg)
        assert (
            "[PHONE_NUMBER]" in sanitized
        ), "Should redact international phone with spaces"

        # International format with dashes
        intl_dash_msg = "Call +33-6-12-34-56-78 now"
        sanitized = sanitize_error_message(intl_dash_msg)
        assert (
            "[PHONE_NUMBER]" in sanitized
        ), "Should redact international phone with dashes"

        # International format with parentheses
        intl_paren_msg = "Number +33(6)12 34 56 78 saved"
        sanitized = sanitize_error_message(intl_paren_msg)
        assert (
            "[PHONE_NUMBER]" in sanitized
        ), "Should redact international phone with parentheses"

        # US format with dashes
        us_msg = "Phone 555-123-4567 on file"
        sanitized = sanitize_error_message(us_msg)
        assert "[PHONE_NUMBER]" in sanitized, "Should redact US phone with dashes"

    def test_jwt_token_sanitization(self) -> None:
        """Test JWT token redaction including padding."""
        # Standard JWT
        jwt_msg = "Token eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4gV08iLCJpYXQiOjE1MTYyMzkwMjJ9.signature"
        sanitized = sanitize_error_message(jwt_msg)
        assert "[JWT_TOKEN]" in sanitized, "Should redact standard JWT token"

        # JWT with == padding
        jwt_padded_msg = "Auth eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4gV08iLCJpYXQiOjE1MTYyMzkwMjJ9.invalid=="
        sanitized = sanitize_error_message(jwt_padded_msg)
        assert "[JWT_TOKEN]" in sanitized, "Should redact JWT with padding"

    def test_email_sanitization(self) -> None:
        """Test email address redaction."""
        email_msg = "User contact@example.com sent request"
        sanitized = sanitize_error_message(email_msg)
        assert "[EMAIL]" in sanitized, "Should redact email address"
        assert "contact@example.com" not in sanitized, "Should remove actual email"

        # Multiple emails
        multi_email_msg = "From alice@test.org to bob@example.com"
        sanitized = sanitize_error_message(multi_email_msg)
        assert sanitized.count("[EMAIL]") >= 2, "Should redact multiple email addresses"

    def test_steam_paths_not_redacted(self) -> None:
        """Test that Steam paths are not redacted as they are not sensitive."""
        # Steam home directory
        steam_home_msg = "Using Steam path: /home/user/.local/share/Steam"
        sanitized = sanitize_error_message(steam_home_msg)
        assert "~" in sanitized, "Should redact username only"
        assert ".local/share/Steam" in sanitized, "Should preserve Steam path"
        assert "[REDACTED_PATH]" not in sanitized, "Should not redact Steam path"

        # External Steam library on /mnt
        steam_mnt_msg = "Found Steam library: /mnt/eos-data/SteamLibrary"
        sanitized = sanitize_error_message(steam_mnt_msg)
        assert (
            "/mnt/eos-data/SteamLibrary" in sanitized
        ), "Should preserve /mnt Steam library"
        assert "[REDACTED_PATH]" not in sanitized, "Should not redact Steam library"

        # External Steam library on /media
        steam_media_msg = "Found Steam library: /media/user/SteamLibrary"
        sanitized = sanitize_error_message(steam_media_msg)
        assert (
            "/media/user/SteamLibrary" in sanitized
        ), "Should preserve /media Steam library"
        assert "[REDACTED_PATH]" not in sanitized, "Should not redact Steam library"

        # Windows Steam path
        steam_windows_msg = "Steam installed at C:\\Program Files (x86)\\Steam"
        sanitized = sanitize_error_message(steam_windows_msg)
        assert (
            "Program Files (x86)\\Steam" in sanitized
        ), "Should preserve Windows Steam path"
        assert "[REDACTED_PATH]" not in sanitized, "Should not redact Steam path"

        # Windows Steam library
        steam_lib_windows_msg = "Steam library at D:\\SteamLibrary"
        sanitized = sanitize_error_message(steam_lib_windows_msg)
        assert "SteamLibrary" in sanitized, "Should preserve Windows Steam library"
        assert "[REDACTED_PATH]" not in sanitized, "Should not redact Steam library"

    def test_dayzqt_config_paths_not_redacted(self) -> None:
        """Test that DayZQt configuration paths are not redacted."""
        # XDG directory
        xdg_msg = "Ensured XDG directory exists: /home/user/.local/share/dayzqt"
        sanitized = sanitize_error_message(xdg_msg)
        assert "~" in sanitized, "Should redact username only"
        assert ".local/share/dayzqt" in sanitized, "Should preserve dayzqt directory"
        assert "[REDACTED_PATH]" not in sanitized, "Should not redact config path"

        # XDG directory (state)
        xdg_state_msg = "Ensured XDG directory exists: /home/user/.local/state/dayzqt"
        sanitized = sanitize_error_message(xdg_state_msg)
        assert "~" in sanitized, "Should redact username only"
        assert ".local/state/dayzqt" in sanitized, "Should preserve state directory"
        assert "[REDACTED_PATH]" not in sanitized, "Should not redact state path"

        # Tags file (state directory)
        tags_msg = "Tags file exists: /home/user/.local/state/dayzqt/tags.json"
        sanitized = sanitize_error_message(tags_msg)
        assert "~" in sanitized, "Should redact username only"
        assert (
            ".local/state/dayzqt/tags.json" in sanitized
        ), "Should preserve tags file path"
        assert "[REDACTED_PATH]" not in sanitized, "Should not redact tags file"

        # Fallback servers file (state directory)
        fallback_msg = "Saved 3 fallback servers to /home/user/.local/state/dayzqt/fallback_favorites.json"
        sanitized = sanitize_error_message(fallback_msg)
        assert "~" in sanitized, "Should redact username only"
        assert (
            ".local/state/dayzqt/fallback_favorites.json" in sanitized
        ), "Should preserve fallback file"
        assert "[REDACTED_PATH]" not in sanitized, "Should not redact fallback file"

        # Steam apps path
        steamapps_msg = (
            "Using configured steamapps path: /home/user/.local/share/Steam/steamapps"
        )
        sanitized = sanitize_error_message(steamapps_msg)
        assert "~" in sanitized, "Should redact username only"
        assert (
            ".local/share/Steam/steamapps" in sanitized
        ), "Should preserve steamapps path"
        assert "[REDACTED_PATH]" not in sanitized, "Should not redact steamapps path"

        # Cache directory
        cache_msg = "GeoCache initialized at /home/user/.cache/dayzqt/geo_cache.db"
        sanitized = sanitize_error_message(cache_msg)
        assert "~" in sanitized, "Should redact username only"
        assert ".cache/dayzqt/geo_cache.db" in sanitized, "Should preserve cache file"
        assert "[REDACTED_PATH]" not in sanitized, "Should not redact cache file"

        # System binary paths
        steam_exec_msg = "Attempting to launch Steam using command: /usr/bin/steam"
        sanitized = sanitize_error_message(steam_exec_msg)
        assert "/usr/bin/steam" in sanitized, "Should preserve system binary path"
        assert "[REDACTED_PATH]" not in sanitized, "Should not redact system binary"

        # Generic steamapps paths (any location)
        generic_steamapps_msg = (
            "Using configured steamapps path: /custom/path/to/steamapps"
        )
        sanitized = sanitize_error_message(generic_steamapps_msg)
        assert "steamapps" in sanitized, "Should preserve steamapps path"
        assert "[REDACTED_PATH]" not in sanitized, "Should not redact steamapps"

        # Steam Flatpak-style paths
        flatpak_steamapps_msg = (
            "Using configured steamapps path: /home/user/.steam/steam/steamapps"
        )
        sanitized = sanitize_error_message(flatpak_steamapps_msg)
        assert "steamapps" in sanitized, "Should preserve Flatpak steamapps path"
        assert "[REDACTED_PATH]" not in sanitized, "Should not redact Flatpak steamapps"


class TestSanitizingLogFilterBranches:
    """Edge branches of SanitizingLogFilter.filter."""

    def test_getmessage_failure_falls_back_to_raw_msg(self) -> None:
        """A record whose getMessage() raises keeps its raw message."""
        log_filter = SanitizingLogFilter()
        record = logging.LogRecord(
            "test", logging.INFO, __file__, 1, "%z unsupported", (), None
        )

        assert log_filter.filter(record) is True
        assert record.args == ()
        assert record.msg == "%z unsupported"

    def test_exc_info_format_failure_is_ignored(self) -> None:
        """A traceback that cannot be formatted does not break filtering."""
        log_filter = SanitizingLogFilter()
        record = logging.LogRecord(
            "test",
            logging.ERROR,
            __file__,
            1,
            "boom",
            (),
            (ValueError, ValueError("x"), None),
        )

        with patch(
            "core.utils.safe_logging.traceback.format_exception",
            side_effect=ValueError("cannot format"),
        ):
            assert log_filter.filter(record) is True
        assert record.exc_text is None

    def test_stack_info_is_sanitized(self) -> None:
        """record.stack_info is sanitized like the message."""
        log_filter = SanitizingLogFilter()
        stack = "Traceback at /home/secretuser/proj/app.py line 1"
        record = logging.LogRecord("test", logging.INFO, __file__, 1, "msg", (), None)
        record.stack_info = stack

        assert log_filter.filter(record) is True
        assert record.stack_info == sanitize_error_message(stack)
        assert "secretuser" not in record.stack_info


class TestSafeLogger:
    """Tests for the SafeLogger sanitizing wrapper."""

    def test_log_method_sanitizes_message(self) -> None:
        """logger.log() routes through _prepare_log and sanitizes."""
        wrapped = Mock()
        safe = SafeLogger(wrapped)

        safe.log(logging.ERROR, "failed for /home/secretuser/x")

        wrapped.log.assert_called_once()
        emitted = wrapped.log.call_args.args[1]
        assert "secretuser" not in emitted

    def test_named_method_sanitizes_message(self) -> None:
        """logger.info() routes through the _LOG_METHODS wrapper."""
        wrapped = Mock()
        safe = SafeLogger(wrapped)

        safe.info("token abcdef at /home/secretuser/y")

        wrapped.info.assert_called_once()
        emitted = wrapped.info.call_args.args[0]
        assert "secretuser" not in emitted

    def test_args_are_preformatted_then_sanitized(self) -> None:
        """Format args are folded into the message before sanitizing."""
        wrapped = Mock()
        safe = SafeLogger(wrapped)

        safe.info("user %s home %s", "alice", "/home/secretuser")

        emitted = wrapped.info.call_args.args[0]
        assert "alice" in emitted
        assert "secretuser" not in emitted

    def test_format_failure_drops_args_and_keeps_message(self) -> None:
        """When msg % args raises, the raw msg is sanitized alone."""
        wrapped = Mock()
        safe = SafeLogger(wrapped)

        safe.info("plain message", "extra", "args")

        wrapped.info.assert_called_once_with("plain message")

    def test_trace_logs_at_level_five_sanitized(self) -> None:
        """trace() emits a level-5 record with a sanitized message."""
        logger = logging.getLogger("test_safe_logger_trace")
        logger.setLevel(5)
        logger.propagate = False
        records: list[logging.LogRecord] = []

        class _Collector(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                records.append(record)

        collector = _Collector()
        logger.addHandler(collector)
        try:
            safe = SafeLogger(logger)
            safe.trace("deep trace /home/secretuser/z")
        finally:
            logger.removeHandler(collector)

        assert len(records) == 1
        assert records[0].levelno == 5
        assert "secretuser" not in records[0].getMessage()
