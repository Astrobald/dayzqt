"""Tests for mod_id_rules module."""

from core.utils.mod_id_rules import (
    MAX_MOD_ID_DIGITS,
    MIN_MOD_ID_DIGITS,
    MIN_REASONABLE_MOD_ID,
    is_ascii_digit_mod_id,
    is_valid_mod_id,
    is_valid_mod_id_format,
)


class TestModIdFormat:
    """Tests for mod ID format validation."""

    def test_valid_mod_id_8_digits(self) -> None:
        assert is_valid_mod_id_format("12345678")

    def test_valid_mod_id_12_digits(self) -> None:
        assert is_valid_mod_id_format("123456789012")

    def test_valid_mod_id_10_digits(self) -> None:
        assert is_valid_mod_id_format("1234567890")

    def test_invalid_mod_id_too_short(self) -> None:
        assert not is_valid_mod_id_format("1234567")

    def test_invalid_mod_id_too_long(self) -> None:
        assert not is_valid_mod_id_format("1234567890123")

    def test_invalid_mod_id_with_letters(self) -> None:
        assert not is_valid_mod_id_format("1234567a")

    def test_invalid_mod_id_with_special_chars(self) -> None:
        assert not is_valid_mod_id_format("12345678-")

    def test_invalid_mod_id_empty(self) -> None:
        assert not is_valid_mod_id_format("")

    def test_invalid_mod_id_none(self) -> None:
        assert not is_valid_mod_id_format(None)

    def test_pattern_bounds(self) -> None:
        assert MIN_MOD_ID_DIGITS == 8
        assert MAX_MOD_ID_DIGITS == 12


class TestModIdEnhancedValidation:
    """Tests for enhanced mod ID validation."""

    def test_valid_mod_id_passes(self) -> None:
        assert is_valid_mod_id("12345678")

    def test_valid_mod_id_passes_with_logging(self) -> None:
        assert is_valid_mod_id("12345678", log_invalid=True)

    def test_invalid_format_rejected(self) -> None:
        assert not is_valid_mod_id("1234567")

    def test_invalid_format_rejected_with_logging(self) -> None:
        assert not is_valid_mod_id("1234567", log_invalid=True)

    def test_mod_id_below_threshold_rejected(self) -> None:
        assert not is_valid_mod_id("00000001")

    def test_mod_id_below_threshold_rejected_with_logging(self) -> None:
        assert not is_valid_mod_id("00000001", log_invalid=True)

    def test_mod_id_at_threshold_accepted(self) -> None:
        assert is_valid_mod_id(str(MIN_REASONABLE_MOD_ID))

    def test_mod_id_above_threshold_accepted(self) -> None:
        assert is_valid_mod_id(str(MIN_REASONABLE_MOD_ID + 1))

    def test_mod_id_with_leading_zeros_above_threshold(self) -> None:
        assert is_valid_mod_id("12345678")

    def test_mod_id_with_leading_zeros_below_threshold(self) -> None:
        assert not is_valid_mod_id("01234567")

    def test_mod_id_max_value_accepted(self) -> None:
        assert is_valid_mod_id("999999999999")

    def test_mod_id_non_string_rejected(self) -> None:
        assert not is_valid_mod_id(12345678)  # type: ignore[arg-type]

    def test_mod_id_none_rejected(self) -> None:
        assert not is_valid_mod_id(None)  # type: ignore[arg-type]

    def test_mod_id_empty_rejected(self) -> None:
        assert not is_valid_mod_id("")

    def test_mod_id_whitespace_rejected(self) -> None:
        assert not is_valid_mod_id(" 12345678 ")

    def test_reasonable_threshold_value(self) -> None:
        assert MIN_REASONABLE_MOD_ID == 10000000


class TestAsciiDigitModId:
    """Tests for the permissive ASCII-digit mod ID check."""

    def test_ascii_digits_any_length_accepted(self) -> None:
        assert is_ascii_digit_mod_id("100")
        assert is_ascii_digit_mod_id("12345678901234567890")

    def test_empty_and_non_digit_rejected(self) -> None:
        assert not is_ascii_digit_mod_id("")
        assert not is_ascii_digit_mod_id("abc")
        assert not is_ascii_digit_mod_id("123abc")
        assert not is_ascii_digit_mod_id(" 123")

    def test_non_ascii_digits_rejected(self) -> None:
        # Arabic-Indic digits pass str.isdigit() but are not Workshop IDs.
        assert not is_ascii_digit_mod_id("\u0661\u0662\u0663")
        assert not is_ascii_digit_mod_id("\u00b2")

    def test_non_string_rejected(self) -> None:
        assert not is_ascii_digit_mod_id(12345678)
        assert not is_ascii_digit_mod_id(None)
