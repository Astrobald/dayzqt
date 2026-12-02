"""Tests for core.utils.preference_values helpers."""

from typing import Any

from core.utils.preference_values import pref_int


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
