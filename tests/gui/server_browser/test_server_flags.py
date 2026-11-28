"""Tests for server_flags.is_server_passworded."""

from typing import Any

from gui.server_browser.server_flags import is_server_passworded


class TestIsServerPassworded:
    """Test password flag normalization across payload shapes."""

    def test_bool_true(self) -> None:
        assert is_server_passworded({"password": True}) is True

    def test_bool_false(self) -> None:
        assert is_server_passworded({"password": False}) is False

    def test_missing_key(self) -> None:
        assert is_server_passworded({}) is False

    def test_none_value(self) -> None:
        assert is_server_passworded({"password": None}) is False

    def test_string_true(self) -> None:
        assert is_server_passworded({"password": "true"}) is True

    def test_string_yes(self) -> None:
        assert is_server_passworded({"password": " YES "}) is True

    def test_string_one(self) -> None:
        assert is_server_passworded({"password": "1"}) is True

    def test_string_false_not_truthy(self) -> None:
        """API payloads may send "false" as a string — must not be truthy."""
        assert is_server_passworded({"password": "false"}) is False

    def test_string_zero(self) -> None:
        assert is_server_passworded({"password": "0"}) is False

    def test_arbitrary_string(self) -> None:
        server: dict[str, Any] = {"password": "maybe"}
        assert is_server_passworded(server) is False
