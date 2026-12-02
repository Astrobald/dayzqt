"""Helpers for the ``details`` sub-dict of server records.

Server records come from several sources (BattleMetrics/Steam APIs, the
DayZ-SA launcher, A2S, and the user-editable favorites JSON). The ``details``
field is not guaranteed to be a dict: it may be missing, ``None``, or any
JSON scalar. These helpers give callers a single, safe access point instead
of repeating ``isinstance`` guards everywhere.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def details_of(record: Mapping[str, Any]) -> dict[str, Any]:
    """Return the ``details`` sub-dict of a record, or an empty dict.

    The returned dict is the live object stored in the record when it is a
    dict — do not mutate it unless that is intended. For a guaranteed
    writable sub-dict use :func:`ensure_details`.

    Args:
        record: Server record mapping (may be any mapping or ``None``-free
            dict-like object).

    Returns:
        The ``details`` value when it is a ``dict``, otherwise ``{}``.
    """
    details = record.get("details")
    return details if isinstance(details, dict) else {}


def ensure_details(record: dict[str, Any]) -> dict[str, Any]:
    """Return the ``details`` sub-dict, creating or repairing it.

    When ``record["details"]`` is missing or not a dict, it is replaced with
    a fresh dict stored back into the record, so subsequent item assignment
    is always safe.

    Args:
        record: Mutable server record.

    Returns:
        A writable ``dict`` stored at ``record["details"]``.
    """
    details = record.get("details")
    if not isinstance(details, dict):
        details = {}
        record["details"] = details
    return details
