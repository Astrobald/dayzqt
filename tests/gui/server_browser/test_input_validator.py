"""
Tests for gui.server_browser.input_validator.InputValidator
(focused on display_rank validation for L-11).
"""

import pytest

from gui.server_browser.input_validator import InputValidator


class TestNormalizeDisplayRank:
    """Regression tests for L-11: display_rank: Optional[int] validation.

    ``display_rank`` originates from ``server.get("api_rank", server.get("rank"))``
    which may return any JSON-deserialized type.  ``normalize_display_rank``
    enforces the ``Optional[int]`` contract so downstream code (f-strings,
    comparisons…) never sees an unexpected type.
    """

    def test_none_returns_none(self) -> None:
        assert InputValidator.normalize_display_rank(None) is None

    def test_positive_int_passthrough(self) -> None:
        assert InputValidator.normalize_display_rank(1) == 1

    def test_zero_int_passthrough(self) -> None:
        assert InputValidator.normalize_display_rank(0) == 0

    def test_negative_int_passthrough(self) -> None:
        assert InputValidator.normalize_display_rank(-1) == -1

    def test_float_integer_value_coerced(self) -> None:
        """Float that equals its int value (e.g. 5.0 from JSON) → int."""
        assert InputValidator.normalize_display_rank(5.0) == 5

    def test_float_fractional_value_becomes_none(self) -> None:
        """Float with a fractional part → None (rank must be an integer)."""
        assert InputValidator.normalize_display_rank(5.7) is None

    def test_numeric_string_coerced(self) -> None:
        assert InputValidator.normalize_display_rank("42") == 42

    def test_negative_numeric_string_coerced(self) -> None:
        assert InputValidator.normalize_display_rank("-3") == -3

    def test_empty_string_becomes_none(self) -> None:
        assert InputValidator.normalize_display_rank("") is None

    def test_alphabetic_string_becomes_none(self) -> None:
        assert InputValidator.normalize_display_rank("abc") is None

    def test_float_string_becomes_none(self) -> None:
        assert InputValidator.normalize_display_rank("3.14") is None

    @pytest.mark.parametrize("bad_value", [["rank", 1], {"rank": 1}, object()])
    def test_unsupported_type_returns_none(self, bad_value: object) -> None:
        assert InputValidator.normalize_display_rank(bad_value) is None

    def test_bool_returns_none(self) -> None:
        """bool is a subclass of int in Python — must be excluded explicitly."""
        assert InputValidator.normalize_display_rank(True) is None
        assert InputValidator.normalize_display_rank(False) is None


class TestSafeIntConversion:
    """Tests for InputValidator.safe_int_conversion."""

    def test_none_returns_default(self) -> None:
        assert InputValidator.safe_int_conversion(None, default=42) == 42

    def test_none_returns_zero_default(self) -> None:
        assert InputValidator.safe_int_conversion(None) == 0

    def test_int_passthrough(self) -> None:
        assert InputValidator.safe_int_conversion(5, default=0) == 5

    @pytest.mark.parametrize("value_name", ["123", "0", "-7"])
    def test_numeric_string_converted(self, value_name: str) -> None:
        assert InputValidator.safe_int_conversion(value_name, default=0) == int(
            value_name
        )

    def test_invalid_string_returns_default(self) -> None:
        assert InputValidator.safe_int_conversion("abc", default=99) == 99

    def test_invalid_string_log_name(self) -> None:
        assert (
            InputValidator.safe_int_conversion("not_a_number", field_name="my_field")
            == 0
        )

    @pytest.mark.parametrize("bad_value", [3.14, [1], {"k": 1}, object()])
    def test_unsupported_type_returns_default(
        self, bad_value: object, default: int = 0
    ) -> None:
        assert InputValidator.safe_int_conversion(bad_value, default=default) == default


class TestValidateServerUrl:
    """Tests for InputValidator.validate_server_url."""

    @pytest.mark.parametrize(
        "url",
        [
            "https://www.battlemetrics.com/servers/dayz/server123",
            "steam://connect/192.168.1.1:2302",
            "steam://192.168.1.1:2302",
        ],
    )
    def test_valid_urls(self, url: str) -> None:
        assert InputValidator.validate_server_url(url) is True

    @pytest.mark.parametrize(
        "url",
        [
            "not-a-url",
            "https://example.com",
            "",
            "ftp://somehost",
            "http://www.battlemetrics.com/servers/dayz/server",
        ],
    )
    def test_invalid_urls(self, url: str) -> None:
        assert InputValidator.validate_server_url(url) is False

    def test_none_returns_false(self) -> None:
        assert InputValidator.validate_server_url(None) is False  # type: ignore[arg-type]

    def test_non_string_returns_false(self) -> None:
        assert InputValidator.validate_server_url(12345) is False  # type: ignore[arg-type]


class TestSanitizeHtml:
    """Tests for InputValidator.sanitize_html."""

    def test_plain_text_unchanged(self) -> None:
        assert InputValidator.sanitize_html("Hello World") == "Hello World"

    def test_empty_string(self) -> None:
        assert InputValidator.sanitize_html("") == ""

    def test_none_returns_empty(self) -> None:
        assert InputValidator.sanitize_html(None) == ""  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("<script>", "&lt;script&gt;"),
            ("a & b", "a &amp; b"),
            ('"quoted"', "&quot;quoted&quot;"),
            ("it's", "it&#x27;s"),
            ("><\"'", "&gt;&lt;&quot;&#x27;"),
        ],
    )
    def test_special_chars_escaped(self, raw: str, expected: str) -> None:
        assert InputValidator.sanitize_html(raw) == expected

    def test_non_string_returns_empty(self) -> None:
        assert InputValidator.sanitize_html(12345) == ""  # type: ignore[arg-type]
