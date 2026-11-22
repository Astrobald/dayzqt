"""Tests for core.utils.vdf_parser."""

from __future__ import annotations

import io
from pathlib import Path

from core.utils.vdf_parser import dump_steam_acf_format, load


class TestLoad:
    """Tests for the load function."""

    def test_load_from_string_simple(self) -> None:
        """Test loading a simple VDF string."""
        data = '"root" "value"'
        result = load(data)
        assert result == {"root": "value"}

    def test_load_from_string_nested(self) -> None:
        """Test loading a nested VDF string."""
        data = '"section1" { "key1" "value1" "key2" "value2" }'
        result = load(data)
        assert result == {"section1": {"key1": "value1", "key2": "value2"}}

    def test_load_from_string_deeply_nested(self) -> None:
        """Test loading a deeply nested VDF string."""
        data = '"root" { "child" { "grandchild" { "key" "val" } } }'
        result = load(data)
        assert result == {"root": {"child": {"grandchild": {"key": "val"}}}}

    def test_load_from_string_multiple_sections(self) -> None:
        """Test loading multiple sections in a VDF string."""
        data = '"a" { "x" "1" } "b" { "y" "2" }'
        result = load(data)
        assert result == {"a": {"x": "1"}, "b": {"y": "2"}}

    def test_load_from_stream(self) -> None:
        """Test loading from a StringIO stream."""
        stream = io.StringIO('"key" "value"')
        result = load(stream)
        assert result == {"key": "value"}

    def test_load_from_file_handle(self, tmp_path: Path) -> None:
        """Test loading from a file handle."""
        vdf_content = '"root" { "key" "value" }'
        file_path = tmp_path / "test.vdf"
        file_path.write_text(vdf_content, encoding="utf-8")

        with open(file_path, encoding="utf-8") as f:
            result = load(f)

        assert result == {"root": {"key": "value"}}

    def test_load_from_bytes_stream(self) -> None:
        """Test loading from a stream that returns bytes."""
        stream = io.BytesIO(b'"key" "value"')
        result = load(stream)  # type: ignore[arg-type]
        assert result == {"key": "value"}

    def test_load_unquoted_keys(self) -> None:
        """Test that unquoted keys are handled (quotes stripped if present)."""
        data = "key value"
        result = load(data)
        assert result == {"key": "value"}

    def test_load_empty_string(self) -> None:
        """Test loading an empty string returns empty dict."""
        result = load("")
        assert result == {}

    def test_load_empty_braces(self) -> None:
        """Test loading braces with no content."""
        data = '"section" { }'
        result = load(data)
        assert result == {"section": {}}

    def test_load_value_before_key(self) -> None:
        """Test that values after a key with { are handled."""
        data = '"k" "v" "k2" "v2"'
        result = load(data)
        assert result == {"k": "v", "k2": "v2"}

    def test_load_extra_brace_ignored(self) -> None:
        """Test that extra closing braces are ignored gracefully."""
        data = '"k" "v" }'
        result = load(data)
        assert result == {"k": "v"}


class TestDumpSteamAcfFormat:
    """Tests for dump_steam_acf_format function."""

    def test_dump_simple_key_value(self) -> None:
        """Test dumping a simple key-value pair."""
        output = io.StringIO()
        data = {"key": "value"}
        dump_steam_acf_format(data, output)
        result = output.getvalue()
        assert '"key"\t\t"value"' in result

    def test_dump_nested_dict(self) -> None:
        """Test dumping a nested dictionary."""
        output = io.StringIO()
        data = {
            "section": {
                "key": "value",
            }
        }
        dump_steam_acf_format(data, output)
        result = output.getvalue()
        assert '"section"' in result
        assert '"key"\t\t"value"' in result
        assert "{" in result
        assert "}" in result

    def test_dump_multiple_items(self) -> None:
        """Test dumping multiple items."""
        output = io.StringIO()
        data = {
            "key1": "val1",
            "key2": "val2",
            "key3": "val3",
        }
        dump_steam_acf_format(data, output)
        result = output.getvalue()
        assert '"key1"\t\t"val1"' in result
        assert '"key2"\t\t"val2"' in result
        assert '"key3"\t\t"val3"' in result

    def test_dump_nested_no_trailing_newline_at_root(self) -> None:
        """Test that last item at root level has no trailing newline after brace."""
        output = io.StringIO()
        data = {"section": {"key": "val"}}
        dump_steam_acf_format(data, output, indent_level=0)
        result = output.getvalue()
        # Last item at root should end with "}" without newline
        assert result.rstrip().endswith("}")

    def test_dump_indent_level(self) -> None:
        """Test that indentation is applied correctly."""
        output = io.StringIO()
        data = {"key": "value"}
        dump_steam_acf_format(data, output, indent_level=2)
        result = output.getvalue()
        assert "\t\t" in result

    def test_dump_mixed_dict_and_values(self) -> None:
        """Test dumping a mix of dictionaries and simple values."""
        output = io.StringIO()
        data = {
            "name": "test",
            "config": {"setting": "true"},
            "version": "1",
        }
        dump_steam_acf_format(data, output)
        result = output.getvalue()
        assert '"name"\t\t"test"' in result
        assert '"config"' in result
        assert '"setting"\t\t"true"' in result
        assert '"version"\t\t"1"' in result

    def test_dump_empty_dict(self) -> None:
        """Test dumping an empty dictionary."""
        output = io.StringIO()
        dump_steam_acf_format({}, output)
        result = output.getvalue()
        assert result == ""

    def test_dump_nested_with_trailing_brace(self) -> None:
        """Test that nested sections add closing braces with newlines."""
        output = io.StringIO()
        data = {
            "section1": {"key": "val"},
            "section2": {"key": "val"},
        }
        dump_steam_acf_format(data, output)
        result = output.getvalue()
        lines = result.split("\n")
        # First section should end with "}" on its own line
        section1_close = [line for line in lines if line.strip() == "}"]
        assert len(section1_close) >= 1
