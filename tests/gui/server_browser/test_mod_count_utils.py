"""Tests for mod_count_utils module."""

from __future__ import annotations

from typing import Any

from gui.server_browser.mod_count_utils import (
    extract_mod_count,
    format_mod_count_label,
    format_mod_count_text,
)


class TestExtractModCount:
    """Tests for extract_mod_count."""

    def test_mods_list_takes_priority(self) -> None:
        """mods list takes priority over modIds and details."""
        server: dict[str, Any] = {
            "mods": ["mod1", "mod2", "mod3"],
            "modIds": ["456"],
            "details": {"modIds": ["789"]},
        }
        assert extract_mod_count(server) == 3

    def test_mod_ids_takes_priority_over_details(self) -> None:
        """modIds takes priority over details.modIds."""
        server: dict[str, Any] = {
            "modIds": ["123"],
            "details": {"modIds": ["456", "789"]},
        }
        assert extract_mod_count(server) == 1

    def test_details_mod_ids_used_when_others_missing(self) -> None:
        """details.modIds is used when mods and modIds are absent."""
        server: dict[str, Any] = {
            "details": {"modIds": ["123", "456"]},
        }
        assert extract_mod_count(server) == 2

    def test_vanilla_server_returns_zero(self) -> None:
        """Empty mods list returns 0 (vanilla)."""
        server: dict[str, Any] = {"mods": []}
        assert extract_mod_count(server) == 0

    def test_no_mod_info_returns_none(self) -> None:
        """No mod keys present returns None."""
        server: dict[str, Any] = {"name": "test"}
        assert extract_mod_count(server) is None

    def test_mods_not_list_returns_none_from_that_source(self) -> None:
        """Non-list mods value falls through to other sources."""
        server: dict[str, Any] = {
            "mods": "not a list",
            "modIds": ["123"],
        }
        assert extract_mod_count(server) == 1

    def test_mod_ids_not_list_falls_through(self) -> None:
        """Non-list modIds value falls through to details."""
        server: dict[str, Any] = {
            "modIds": "not a list",
            "details": {"modIds": ["123"]},
        }
        assert extract_mod_count(server) == 1

    def test_details_mod_ids_not_list_returns_none(self) -> None:
        """Non-list details.modIds returns None."""
        server: dict[str, Any] = {
            "details": {"modIds": "not a list"},
        }
        assert extract_mod_count(server) is None

    def test_empty_dict_returns_none(self) -> None:
        """Empty server dict returns None."""
        assert extract_mod_count({}) is None


class TestFormatModCountLabel:
    """Tests for format_mod_count_label."""

    def test_none_count_returns_dash(self) -> None:
        """None count returns '-'."""
        assert format_mod_count_label(None) == "-"

    def test_zero_count_returns_vanilla(self) -> None:
        """Count of 0 returns 'Vanilla'."""
        assert format_mod_count_label(0) == "Vanilla"

    def test_positive_count(self) -> None:
        """Positive count returns 'N mods (source)'."""
        assert format_mod_count_label(5) == "5 mods (A2S)"

    def test_custom_source(self) -> None:
        """Custom source label is used."""
        assert format_mod_count_label(3, source="DZSA") == "3 mods (DZSA)"

    def test_one_mod(self) -> None:
        """Single mod count."""
        assert format_mod_count_label(1) == "1 mod (A2S)"


class TestFormatModCountText:
    """Tests for format_mod_count_text."""

    def test_none_count_returns_na(self) -> None:
        """None count returns 'N/A'."""
        assert format_mod_count_text(None) == "N/A"

    def test_zero_count_returns_zero(self) -> None:
        """Zero count returns '0'."""
        assert format_mod_count_text(0) == "0"

    def test_positive_count(self) -> None:
        """Positive count returns the number as string."""
        assert format_mod_count_text(5) == "5"

    def test_large_count(self) -> None:
        """Large count returns the number as string."""
        assert format_mod_count_text(1000) == "1000"
