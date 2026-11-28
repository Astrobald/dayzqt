"""Tests for ServerModsListWidget helper functions."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from PyQt6.QtCore import QLocale

from gui.server_browser.server_mods_list_widget.helpers import (
    clean_mod_description,
    format_file_size,
    format_time_updated,
)


@pytest.fixture(autouse=True)
def _fr_locale() -> Iterator[None]:
    """Pin QLocale to fr_FR so date formatting is deterministic."""
    previous = QLocale()
    QLocale.setDefault(QLocale("fr_FR"))
    yield
    QLocale.setDefault(previous)


class TestFormatFileSize:
    def test_zero_bytes(self) -> None:
        assert format_file_size(0) == "0 B"

    def test_negative_bytes(self) -> None:
        assert format_file_size(-1) == "0 B"

    def test_bytes(self) -> None:
        assert format_file_size(512) == "512.0 B"
        assert format_file_size(1) == "1.0 B"
        assert format_file_size(1023) == "1023.0 B"

    def test_kilobytes(self) -> None:
        assert format_file_size(1024) == "1.0 KB"
        assert format_file_size(1536) == "1.5 KB"
        assert format_file_size(10485) == "10.2 KB"

    def test_megabytes(self) -> None:
        assert format_file_size(1048576) == "1.0 MB"
        assert format_file_size(5242880) == "5.0 MB"

    def test_gigabytes(self) -> None:
        assert format_file_size(1073741824) == "1.0 GB"
        assert format_file_size(3221225472) == "3.0 GB"

    def test_terabytes(self) -> None:
        assert format_file_size(1099511627776) == "1.0 TB"
        assert format_file_size(5497558138880) == "5.0 TB"

    def test_invalid_string_input(self) -> None:
        assert format_file_size("not_a_number") == "0 B"

    def test_none_input(self) -> None:
        assert format_file_size(None) == "0 B"

    def test_float_input(self) -> None:
        assert format_file_size(1024.0) == "1.0 KB"
        assert format_file_size(512.7) == "512.0 B"


class TestFormatTimeUpdated:
    """format_time_updated: timestamp parsing, edge cases, invalid inputs."""

    def test_valid_timestamp(self) -> None:
        result = format_time_updated(1704067200)
        assert result == "01/01/2024"

    def test_zero_timestamp(self) -> None:
        assert format_time_updated(0) == "Unknown"

    def test_negative_timestamp(self) -> None:
        assert format_time_updated(-1) == "Unknown"

    def test_string_numeric_timestamp(self) -> None:
        result = format_time_updated("1704067200")
        assert result == "01/01/2024"

    def test_invalid_string_timestamp(self) -> None:
        assert format_time_updated("not_a_timestamp") == "Unknown"

    def test_none_timestamp(self) -> None:
        assert format_time_updated(None) == "Unknown"

    def test_float_timestamp(self) -> None:
        result = format_time_updated(1704067200.0)
        assert result == "01/01/2024"

    def test_out_of_range_timestamp(self) -> None:
        assert format_time_updated(10**20) == "Unknown"

    def test_follows_default_locale(self) -> None:
        previous = QLocale()
        QLocale.setDefault(QLocale("en_US"))
        try:
            assert format_time_updated(1704067200) == "1/1/24"
        finally:
            QLocale.setDefault(previous)


class TestCleanModDescription:
    """clean_mod_description: BBCode, HTML, control chars, whitespace, separators."""

    def test_plain_text_unchanged(self) -> None:
        text = "This is a plain mod description."
        assert clean_mod_description(text) == text

    def test_strips_bbcode_tags(self) -> None:
        raw = "[b]Bold text[/b] [url=https://example.com]Link[/url]"
        result = clean_mod_description(raw)
        assert "[b]" not in result
        assert "[/b]" not in result
        assert "[url" not in result
        assert "[/url]" not in result
        assert "Bold text" in result
        assert "Link" in result

    def test_strips_bbcode_with_attributes(self) -> None:
        raw = "[color=red]Red text[/color]"
        result = clean_mod_description(raw)
        assert "[color" not in result
        assert "[/color]" not in result
        assert "Red text" in result

    def test_decodes_html_entities(self) -> None:
        raw = "Text with &amp; and &lt; and &gt; and &quot; quotes"
        result = clean_mod_description(raw)
        assert "&amp;" not in result
        assert "&lt;" not in result
        assert "&gt;" not in result
        assert "&quot;" not in result
        assert "&" in result
        assert "<" in result
        assert ">" in result
        assert '"' in result

    def test_removes_control_characters(self) -> None:
        raw = "Text\x00with\x01control\x02chars\x03here"
        result = clean_mod_description(raw)
        assert "\x00" not in result
        assert "\x01" not in result
        assert "\x02" not in result
        assert "\x03" not in result
        assert "Textwithcontrolcharshere" in result

    def test_collapses_horizontal_whitespace(self) -> None:
        raw = "Multiple  spaces\t\there  \t tabs"
        result = clean_mod_description(raw)
        assert result == "Multiple spaces here tabs"

    def test_separator_line_replaced_with_em_dash(self) -> None:
        raw = "Before\n---\nAfter"
        result = clean_mod_description(raw)
        assert "—" in result
        assert "---" not in result

    def test_alternative_separators(self) -> None:
        raw = "Before\n===\nAfter"
        result = clean_mod_description(raw)
        assert "—" in result

        raw2 = "Before\n===\nAfter"
        result2 = clean_mod_description(raw2)
        assert "—" in result2

    def test_collapses_blank_lines(self) -> None:
        raw = "Line 1\n\n\n\n\nLine 2"
        result = clean_mod_description(raw)
        blank_line_count = result.count("\n\n")
        assert blank_line_count == 1

    def test_strips_and_trims(self) -> None:
        raw = "  \n  Padded text  \n  "
        result = clean_mod_description(raw)
        assert result == "Padded text"

    def test_empty_string(self) -> None:
        assert clean_mod_description("") == ""

    def test_complex_description(self) -> None:
        raw = (
            "[b]Mod Title[/b]\n"
            "===\n"
            "This is a &amp; description with [url=https://steamcommunity.com]link[/url].\n"
            "\n"
            "\n"
            "\n"
            "End."
        )
        result = clean_mod_description(raw)
        assert "[b]" not in result
        assert "[/b]" not in result
        assert "===" not in result
        assert "&amp;" not in result
        assert "—" in result
        assert "\n\n\n" not in result
        assert "&" in result
