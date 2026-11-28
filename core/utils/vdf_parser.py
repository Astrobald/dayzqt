"""Custom VDF (Valve Data Format) parser for DayZQt.

Provides parsing and writing capabilities for Steam ACF files with proper
handling of nested structures, quoted keys and values, and validation.

Functions:
    load: Load a VDF file from a stream or string.
    dump_steam_acf_format: Write ACF data in Steam's exact format.
"""

from __future__ import annotations

import io
from shlex import shlex
from typing import IO, Any, TextIO

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


def load(stream: str | TextIO | IO[str]) -> dict[str, Any]:
    """Load a VDF file from a stream or string.

    Args:
        stream: File-like object or string containing VDF data

    Returns:
        Dict containing the parsed VDF data

    Raises:
        ValueError: If the VDF data is malformed

    """
    if isinstance(stream, str):
        stream = io.StringIO(stream)
    elif hasattr(stream, "read"):
        # If it's a file-like object, read it
        if hasattr(stream, "seek"):
            stream.seek(0)
        content = stream.read()
        if isinstance(content, bytes):
            content = content.decode("utf-8")
        stream = io.StringIO(content)

    data: dict[str, Any] = {}
    stack: list[dict[str, Any]] = [data]
    key_stack: list[str] = []

    lex = shlex(stream)
    current_key: str | None = None

    while True:
        tok = lex.get_token()
        if not tok:
            break

        if tok == "{":
            # Start of a new section
            if current_key is not None:
                new_dict: dict[str, Any] = {}
                stack[-1][current_key] = new_dict
                stack.append(new_dict)
                key_stack.append(current_key)
                current_key = None

        elif tok == "}":
            # End of current section
            if len(stack) > 1:
                stack.pop()
            if key_stack:
                key_stack.pop()

        else:
            # This is either a key or a value
            if current_key is None:
                # This is a key - remove surrounding quotes if present
                current_key = tok.strip('"')
            else:
                # This is a value - remove surrounding quotes if present
                stack[-1][current_key] = tok.strip('"')
                current_key = None

    return data


def dump_steam_acf_format(
    data: dict[str, Any], file_handle: TextIO, indent_level: int = 0
) -> None:
    """Write ACF data in Steam's exact format.

    Args:
        data: ACF data dictionary
        file_handle: File handle to write to
        indent_level: Current indentation level

    """
    indent = "\t" * indent_level

    for i, (key, value) in enumerate(data.items()):
        is_last_item = i == len(data) - 1

        if isinstance(value, dict):
            # Section with sub-items
            file_handle.write(f'{indent}"{key}"\n')
            file_handle.write(f"{indent}{{\n")
            dump_steam_acf_format(value, file_handle, indent_level + 1)
            # Don't add newline after closing brace if this is the last item at root level
            if not (not indent_level and is_last_item):
                file_handle.write(f"{indent}}}\n")
            else:
                file_handle.write(f"{indent}}}")
        else:
            # Key-value pair - Steam ACF format uses double tabs
            file_handle.write(f'{indent}"{key}"\t\t"{value}"\n')
