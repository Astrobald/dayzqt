"""Output helpers for the CLI."""

from __future__ import annotations

import csv
import json
import os
import re
import sys
from collections.abc import Iterable, Sequence
from typing import Any, TextIO

from core.i18n import _

_JSON = False
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

YELLOW = "\x1b[33m"
RESET = "\x1b[0m"


def set_json(enabled: bool) -> None:
    """Enable or disable JSON output globally."""
    global _JSON
    _JSON = enabled


def json_enabled() -> bool:
    """Return whether JSON output is enabled."""
    return _JSON


def colors_enabled(file: TextIO | None = None) -> bool:
    """Return whether ANSI colors should be emitted.

    Colors are enabled only for interactive terminals, disabled by the
    ``NO_COLOR`` environment variable, and never used in JSON mode.
    """
    out = file or sys.stdout
    isatty = getattr(out, "isatty", None)
    if not callable(isatty):
        return False
    return bool(isatty()) and "NO_COLOR" not in os.environ and not _JSON


def paint(text: str, code: str, *, file: TextIO | None = None) -> str:
    """Wrap ``text`` in ANSI ``code`` when colors are enabled."""
    if not colors_enabled(file):
        return text
    return f"{code}{text}{RESET}"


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
        # Same column selection as the table: JSON consumers get exactly
        # the requested fields, not whatever extra keys the rows carry.
        columns = list(columns)
        print_json([{col: row.get(col) for col in columns} for row in rows], file=file)
        return

    columns = list(columns)
    if not rows:
        print(_("(no results)"), file=file or sys.stdout)
        return

    widths = {col: len(col) for col in columns}
    for row in rows:
        for col in columns:
            cell = _ANSI_RE.sub("", str(row.get(col, "")))
            widths[col] = max(widths[col], len(cell))

    out = file or sys.stdout
    if not no_header:
        header = "  ".join(col.ljust(widths[col]) for col in columns)
        print(header, file=out)
        print("  ".join("-" * widths[col] for col in columns), file=out)
    for row in rows:
        cells = []
        for col in columns:
            cell = str(row.get(col, ""))
            padding = widths[col] - len(_ANSI_RE.sub("", cell))
            cells.append(cell + " " * max(padding, 0))
        print("  ".join(cells).rstrip(), file=out)
