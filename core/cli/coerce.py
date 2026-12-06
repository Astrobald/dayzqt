"""Value coercion helpers for CLI arguments."""

from __future__ import annotations

import json
from typing import Any, Literal

CoerceKind = Literal["auto", "str", "int", "float", "bool", "json"]

_TRUE = {"true", "1", "yes", "on"}
_FALSE = {"false", "0", "no", "off"}


def coerce_value(value: str, kind: CoerceKind = "auto") -> Any:
    """Coerce a raw CLI string to a typed value.

    Args:
        value: Raw argument string.
        kind: Target type. ``"auto"`` parses JSON literals (numbers,
            booleans, objects) and falls back to ``str``.

    Returns:
        The coerced value.

    Raises:
        ValueError: If the value cannot be converted to the requested kind.

    """
    if kind == "str":
        return value
    if kind == "int":
        return int(value)
    if kind == "float":
        return float(value)
    if kind == "bool":
        lowered = value.lower()
        if lowered in _TRUE:
            return True
        if lowered in _FALSE:
            return False
        raise ValueError(f"invalid boolean: {value!r}")
    if kind == "json":
        return json.loads(value)
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return value
