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
