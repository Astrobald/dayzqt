"""Tests for core mod-state helpers."""

from __future__ import annotations

from typing import Any

from core.services.mods.mod_state_service import (
    compute_overall_mod_status,
    filter_mods_by_text,
    get_mod_timestamp,
    get_mods_needing,
    has_version_warnings,
)


class TestGetModTimestamp:
    def test_valid_timestamp(self) -> None:
        assert get_mod_timestamp({"time_updated": 1600000000}) == 1600000000

    def test_string_timestamp(self) -> None:
        assert get_mod_timestamp({"time_updated": "1600000000"}) == 1600000000

    def test_zero_value(self) -> None:
        assert get_mod_timestamp({"time_updated": 0}) == 0

    def test_missing_key(self) -> None:
        assert get_mod_timestamp({}) == 0

    def test_none_value(self) -> None:
        assert get_mod_timestamp({"time_updated": None}) == 0

    def test_empty_string(self) -> None:
        assert get_mod_timestamp({"time_updated": ""}) == 0

    def test_invalid_string(self) -> None:
        assert get_mod_timestamp({"time_updated": "abc"}) == 0

    def test_float_value_is_truncated(self) -> None:
        assert get_mod_timestamp({"time_updated": 1.9}) == 1


class TestGetModsNeeding:
    @staticmethod
    def _mods() -> list[dict[str, Any]]:
        return [
            {"mod_id": "1", "status": "not_installed"},
            {"mod_id": 2, "status": "needs_update"},
            {"mod_id": "3", "status": "installed"},
            {"mod_id": None, "status": "not_installed"},
            {"status": "not_installed"},
        ]

    def test_not_installed(self) -> None:
        assert get_mods_needing(self._mods(), "not_installed") == ["1"]

    def test_needs_update(self) -> None:
        assert get_mods_needing(self._mods(), "needs_update") == ["2"]

    def test_no_match(self) -> None:
        assert get_mods_needing(self._mods(), "installed") == ["3"]

    def test_missing_status(self) -> None:
        assert get_mods_needing(self._mods(), "version_warning") == []

    def test_empty_mods(self) -> None:
        assert get_mods_needing([], "not_installed") == []


class TestFilterModsByText:
    @staticmethod
    def _mods() -> list[dict[str, Any]]:
        return [
            {"mod_id": "1", "mod_name": "Alpha"},
            {"mod_id": "2", "mod_name": "Beta Mod"},
            {"mod_id": "12345", "mod_name": "gamma"},
        ]

    def test_empty_query_returns_all(self) -> None:
        assert filter_mods_by_text(self._mods(), "") == self._mods()

    def test_whitespace_query_returns_all(self) -> None:
        assert filter_mods_by_text(self._mods(), "   ") == self._mods()

    def test_match_by_name(self) -> None:
        result = filter_mods_by_text(self._mods(), "beta")
        assert len(result) == 1
        assert result[0]["mod_name"] == "Beta Mod"

    def test_match_by_id(self) -> None:
        result = filter_mods_by_text(self._mods(), "123")
        assert len(result) == 1
        assert result[0]["mod_id"] == "12345"

    def test_case_insensitive(self) -> None:
        assert filter_mods_by_text(self._mods(), "ALPHA")[0]["mod_id"] == "1"

    def test_no_match(self) -> None:
        assert filter_mods_by_text(self._mods(), "delta") == []

    def test_empty_mods(self) -> None:
        assert filter_mods_by_text([], "alpha") == []


class TestComputeOverallModStatus:
    @staticmethod
    def _mods(statuses: list[str]) -> list[dict[str, Any]]:
        return [{"mod_id": str(i), "status": s} for i, s in enumerate(statuses)]

    def test_all_ready(self) -> None:
        assert compute_overall_mod_status(self._mods(["installed", "ready"])) == "ready"

    def test_one_not_installed(self) -> None:
        assert (
            compute_overall_mod_status(self._mods(["installed", "not_installed"]))
            == "install"
        )

    def test_one_needs_update(self) -> None:
        assert (
            compute_overall_mod_status(self._mods(["installed", "needs_update"]))
            == "update"
        )

    def test_install_and_update(self) -> None:
        assert (
            compute_overall_mod_status(self._mods(["not_installed", "needs_update"]))
            == "install_and_update"
        )

    def test_unknown_status_is_ready(self) -> None:
        assert compute_overall_mod_status(self._mods(["weird_status"])) == "ready"

    def test_version_warning_is_ready(self) -> None:
        assert compute_overall_mod_status(self._mods(["version_warning"])) == "ready"

    def test_empty(self) -> None:
        assert compute_overall_mod_status([]) == "ready"

    def test_missing_status_key(self) -> None:
        assert compute_overall_mod_status([{"mod_id": "1"}]) == "ready"


class TestHasVersionWarnings:
    @staticmethod
    def _mods(statuses: list[str]) -> list[dict[str, Any]]:
        return [{"mod_id": str(i), "status": s} for i, s in enumerate(statuses)]

    def test_has_warning(self) -> None:
        assert (
            has_version_warnings(self._mods(["installed", "version_warning"])) is True
        )

    def test_no_warning(self) -> None:
        assert has_version_warnings(self._mods(["installed", "needs_update"])) is False

    def test_empty(self) -> None:
        assert has_version_warnings([]) is False

    def test_missing_status_key(self) -> None:
        assert has_version_warnings([{"mod_id": "1"}]) is False
