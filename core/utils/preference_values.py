"""Typed coercion helpers for preference values.

Preference values come from a user-editable JSON config file, so a
hand-edited or corrupted entry must not crash callers that expect a
specific type. These helpers centralize the ``int()`` coercion with a
safe fallback instead of repeating ``try/except`` at every call site.

They are duck-typed: any object exposing ``get(key, default)`` works —
the preferences controller, a plain dict, or a test double.
"""

from __future__ import annotations

from typing import Any, Protocol

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class _SupportsGet(Protocol):
    """Minimal protocol for a preferences/config source."""

    def get(self, key: str, default: Any = None) -> Any: ...


def pref_int(source: _SupportsGet, key: str, default: int) -> int:
    """Read an integer preference, falling back on malformed values.

    Args:
        source: Object exposing ``get(key, default)`` (preferences
            controller, dict, or compatible test double).
        key: The preference key to read.
        default: Value returned when the key is missing or cannot be
            coerced to ``int``.

    Returns:
        The preference value as ``int``, or ``default`` on failure.
    """
    try:
        return int(source.get(key, default))
    except (TypeError, ValueError):
        logger.warning("Invalid integer preference %r, using default %s", key, default)
        return default


_TRUE_STRINGS = frozenset({"true", "1", "yes"})
_FALSE_STRINGS = frozenset({"false", "0", "no", ""})


def pref_bool(source: _SupportsGet, key: str, default: bool) -> bool:
    """Read a boolean preference, falling back on malformed values.

    Preference values come from a user-editable JSON file: a hand-edited
    ``"false"`` string is truthy in Python and must not enable a feature
    the user disabled. Booleans pass through, common string/int spellings
    are parsed, anything else falls back to ``default``.

    Args:
        source: Object exposing ``get(key, default)`` (preferences
            controller, dict, or compatible test double).
        key: The preference key to read.
        default: Value returned when the key is missing or unparseable.

    Returns:
        The preference value as ``bool``, or ``default`` on failure.
    """
    raw = source.get(key, default)
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        lowered = raw.strip().lower()
        if lowered in _TRUE_STRINGS:
            return True
        if lowered in _FALSE_STRINGS:
            return False
    elif isinstance(raw, int) and raw in (0, 1):
        return bool(raw)
    logger.warning("Invalid boolean preference %r, using default %s", key, default)
    return default
