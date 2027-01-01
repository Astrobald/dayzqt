"""Tests for core.utils.preference_values helpers."""

from typing import Any

from core.utils.preference_values import pref_bool, pref_int


class _DictSource:
    """Minimal get()-only preference source."""

    def __init__(self, data: dict[str, Any]) -> None:
        self._data = data

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)


class TestPrefInt:
    """Tests for pref_int coercion."""

    def test_returns_int_value(self) -> None:
        assert pref_int(_DictSource({"k": 42}), "k", 0) == 42

    def test_coerces_numeric_string(self) -> None:
        assert pref_int(_DictSource({"k": "512"}), "k", 0) == 512

    def test_missing_key_returns_default(self) -> None:
        assert pref_int(_DictSource({}), "k", 7) == 7

    def test_malformed_string_returns_default(self) -> None:
        assert pref_int(_DictSource({"k": "abc"}), "k", 7) == 7

    def test_none_returns_default(self) -> None:
        assert pref_int(_DictSource({"k": None}), "k", 7) == 7

    def test_uncoercible_type_returns_default(self) -> None:
        assert pref_int(_DictSource({"k": ["x"]}), "k", 7) == 7
        assert pref_int(_DictSource({"k": {"a": 1}}), "k", 7) == 7

    def test_accepts_plain_dict(self) -> None:
        """Duck-typed: a plain dict works as a source."""
        assert pref_int({"k": "9"}, "k", 0) == 9


class TestPrefBool:
    """Tests for pref_bool coercion (hand-edited JSON must not lie)."""

    def test_bool_passes_through(self) -> None:
        assert pref_bool(_DictSource({"k": True}), "k", False) is True
        assert pref_bool(_DictSource({"k": False}), "k", True) is False

    def test_string_false_is_false(self) -> None:
        """The string "false" is truthy in Python but means disabled."""
        assert pref_bool(_DictSource({"k": "false"}), "k", True) is False
        assert pref_bool(_DictSource({"k": "True"}), "k", False) is True

    def test_int_spellings(self) -> None:
        assert pref_bool(_DictSource({"k": 1}), "k", False) is True
        assert pref_bool(_DictSource({"k": 0}), "k", True) is False

    def test_missing_key_returns_default(self) -> None:
        assert pref_bool(_DictSource({}), "k", True) is True

    def test_malformed_returns_default(self) -> None:
        assert pref_bool(_DictSource({"k": "maybe"}), "k", True) is True
        assert pref_bool(_DictSource({"k": ["x"]}), "k", False) is False
        assert pref_bool(_DictSource({"k": None}), "k", True) is True
