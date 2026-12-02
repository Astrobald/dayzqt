"""Tests for core.utils.server_details helpers."""

from typing import Any

from core.utils.server_details import details_of, ensure_details


class TestDetailsOf:
    """Tests for details_of read helper."""

    def test_returns_details_dict(self) -> None:
        details = {"modIds": ["1"]}
        assert details_of({"details": details}) is details

    def test_missing_key_returns_empty_dict(self) -> None:
        assert details_of({}) == {}

    def test_none_returns_empty_dict(self) -> None:
        assert details_of({"details": None}) == {}

    def test_non_dict_returns_empty_dict(self) -> None:
        for value in ("junk", 42, ["a"], True):
            assert details_of({"details": value}) == {}


class TestEnsureDetails:
    """Tests for ensure_details write helper."""

    def test_returns_existing_dict(self) -> None:
        details = {"modIds": ["1"]}
        record = {"details": details}
        assert ensure_details(record) is details

    def test_creates_when_missing(self) -> None:
        record: dict[str, Any] = {}
        result = ensure_details(record)
        assert result == {}
        assert record["details"] is result

    def test_replaces_non_dict(self) -> None:
        for value in (None, "junk", 42, ["a"]):
            record: dict[str, Any] = {"details": value}
            result = ensure_details(record)
            assert result == {}
            assert record["details"] is result

    def test_result_is_writable(self) -> None:
        record: dict[str, Any] = {"details": None}
        ensure_details(record)["modIds"] = ["42"]
        assert record["details"]["modIds"] == ["42"]
