"""Output helpers for the CLI."""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from typing import Any

_JSON = False


def set_json(enabled: bool) -> None:
    """Enable or disable JSON output globally."""
    global _JSON
    _JSON = enabled


def json_enabled() -> bool:
    """Return whether JSON output is enabled."""
    return _JSON


def print_json(data: Any) -> None:
    """Pretty-print ``data`` as JSON."""
    print(json.dumps(data, indent=2, ensure_ascii=False, default=str))


def print_table(rows: Sequence[dict[str, Any]], columns: Iterable[str]) -> None:
    """Print ``rows`` as a table, or as JSON when ``--json`` is active.

    Args:
        rows: Sequence of mappings to render.
        columns: Column keys, in display order.

    """
    if _JSON:
        print_json(list(rows))
        return

    columns = list(columns)
    if not rows:
        print("(no results)")
        return

    widths = {col: len(col) for col in columns}
    for row in rows:
        for col in columns:
            widths[col] = max(widths[col], len(str(row.get(col, ""))))

    header = "  ".join(col.ljust(widths[col]) for col in columns)
    print(header)
    print("  ".join("-" * widths[col] for col in columns))
    for row in rows:
        print("  ".join(str(row.get(col, "")).ljust(widths[col]) for col in columns))
