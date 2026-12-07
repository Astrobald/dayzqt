"""Output helpers for the CLI."""

from __future__ import annotations

import csv
import json
import sys
from collections.abc import Iterable, Sequence
from typing import Any, TextIO

from core.i18n import _

_JSON = False


def set_json(enabled: bool) -> None:
    """Enable or disable JSON output globally."""
    global _JSON
    _JSON = enabled


def json_enabled() -> bool:
    """Return whether JSON output is enabled."""
    return _JSON


def print_json(data: Any, *, file: TextIO | None = None) -> None:
    """Pretty-print ``data`` as JSON.

    Args:
        data: Data to serialize.
        file: Writable text stream (defaults to ``sys.stdout``).
    """
    print(
        json.dumps(data, indent=2, ensure_ascii=False, default=str),
        file=file or sys.stdout,
    )


def print_csv(
    rows: Sequence[dict[str, Any]],
    columns: Iterable[str],
    *,
    header: bool = True,
    file: TextIO | None = None,
) -> None:
    """Print ``rows`` as CSV.

    Args:
        rows: Sequence of mappings to render.
        columns: Column keys, in display order.
        header: When False, omit the column header row.
        file: Writable text stream (defaults to ``sys.stdout``).
    """
    columns = list(columns)
    out = file or sys.stdout
    writer = csv.DictWriter(
        out, fieldnames=columns, extrasaction="ignore", lineterminator="\n"
    )
    if header:
        writer.writeheader()
    for row in rows:
        writer.writerow({col: row.get(col, "") for col in columns})


def print_table(
    rows: Sequence[dict[str, Any]],
    columns: Iterable[str],
    *,
    no_header: bool = False,
    file: TextIO | None = None,
) -> None:
    """Print ``rows`` as a table, or as JSON when ``--json`` is active.

    Args:
        rows: Sequence of mappings to render.
        columns: Column keys, in display order.
        no_header: When True, omit the pagination info line and column
            headers (useful for scriptable output).
        file: Writable text stream (defaults to ``sys.stdout``).
    """
    if _JSON:
        print_json(list(rows), file=file)
        return

    columns = list(columns)
    if not rows:
        print(_("(no results)"), file=file or sys.stdout)
        return

    widths = {col: len(col) for col in columns}
    for row in rows:
        for col in columns:
            widths[col] = max(widths[col], len(str(row.get(col, ""))))

    out = file or sys.stdout
    if not no_header:
        header = "  ".join(col.ljust(widths[col]) for col in columns)
        print(header, file=out)
        print("  ".join("-" * widths[col] for col in columns), file=out)
    for row in rows:
        print(
            "  ".join(str(row.get(col, "")).ljust(widths[col]) for col in columns),
            file=out,
        )
