#!/usr/bin/env python3
"""Exchange i18n worklists between .po catalogs and JSON files.

``export`` writes one ``<lang>.json`` per catalog listing the entries that
still need work (untranslated or fuzzy) with their source references, so a
translator — human or AI agent — only has to fill in ``msgstr`` values.
``import`` writes the filled ``msgstr`` values back into the ``.po`` files and
clears the ``fuzzy`` flag on entries that received a complete translation.

JSON format::

    {
      "language": "fr",
      "nplurals": 2,
      "entries": [
        {
          "msgid": "Search servers...",
          "msgid_plural": null,
          "fuzzy": false,
          "refs": ["gui/server_browser/server_filters_widget.py:120"],
          "previous": "",
          "msgstr": ""
        }
      ]
    }

For plural entries ``msgstr`` (and ``previous``) is a list with one string per
plural form (``nplurals``). Singular entries use a plain string.

Usage:
    scripts/i18n/i18n_exchange.py export [--lang fr] [--out i18n-work]
    scripts/i18n/i18n_exchange.py import [--lang fr] [--dir i18n-work]
"""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.i18n.i18n_status import (
    CONT_RE,
    FIELD_RE,
    LOCALES_DIR,
    escape,
    is_fuzzy,
    parse_entry,
)

BLOCK_SEP_RE = re.compile(r"(\n\n+)")
REF_RE = re.compile(r"^#: (.+)$", re.M)
NPLURALS_RE = re.compile(r"nplurals=(\d+)")
FLAGS_RE = re.compile(r"^#,(.*)$")


def po_path(lang: str, locales_dir: Path | None = None) -> Path:
    """Return the .po catalog path for a language."""
    base = locales_dir if locales_dir is not None else LOCALES_DIR
    return base / lang / "LC_MESSAGES" / "dayzqt.po"


def available_languages() -> list[str]:
    """List language codes that have a .po catalog under LOCALES_DIR."""
    if not LOCALES_DIR.is_dir():
        return []
    return sorted(
        d.name
        for d in LOCALES_DIR.iterdir()
        if (d / "LC_MESSAGES" / "dayzqt.po").is_file()
    )


def read_nplurals(po_text: str) -> int:
    """Extract ``nplurals`` from the catalog header (default 2)."""
    m = NPLURALS_RE.search(po_text)
    return int(m.group(1)) if m else 2


def block_refs(block: str) -> list[str]:
    """Extract ``file:line`` references from a block's ``#:`` comments."""
    refs: list[str] = []
    for line in REF_RE.findall(block):
        refs.extend(line.split())
    return refs


def block_msgstrs(fields: dict[str, str]) -> list[str]:
    """Return msgstr values ordered by plural index (singular first)."""
    plural = sorted((k, v) for k, v in fields.items() if k.startswith("msgstr["))
    if plural:
        return [v for _, v in plural]
    return [fields.get("msgstr", "")]


def split_blocks(text: str) -> list[str]:
    """Split catalog text into blocks, keeping separators for reassembly."""
    return BLOCK_SEP_RE.split(text)


def export_catalog(po_path_: Path) -> dict[str, Any]:
    """Build the JSON worklist for one catalog."""
    text = po_path_.read_text(encoding="utf-8")
    nplurals = read_nplurals(text)
    entries: list[dict[str, Any]] = []
    parts = split_blocks(text)
    for part in parts:
        if not part.strip() or part.startswith("\n"):
            continue
        fields = parse_entry(part)
        if fields is None:
            continue
        msgid = fields.get("msgid", "")
        if not msgid:
            continue
        fuzzy = is_fuzzy(part)
        msgstrs = block_msgstrs(fields)
        if not fuzzy and all(v != "" for v in msgstrs):
            continue
        plural = fields.get("msgid_plural")
        previous: str | list[str]
        msgstr_out: str | list[str]
        if plural:
            previous = msgstrs
            msgstr_out = [""] * nplurals
        else:
            previous = msgstrs[0] if msgstrs else ""
            msgstr_out = ""
        entries.append(
            {
                "msgid": msgid,
                "msgid_plural": plural,
                "fuzzy": fuzzy,
                "refs": block_refs(part),
                "previous": previous,
                "msgstr": msgstr_out,
            }
        )
    return {
        "language": po_path_.parent.parent.name,
        "nplurals": nplurals,
        "entries": entries,
    }


def msgstr_lines(values: list[str], plural: bool) -> list[str]:
    """Format msgstr field lines for a (possibly plural) entry."""
    if not plural:
        return [f'msgstr "{escape(values[0])}"']
    return [f'msgstr[{i}] "{escape(v)}"' for i, v in enumerate(values)]


def clear_fuzzy_flag(block: str) -> str:
    """Remove ``fuzzy`` from the ``#,`` flags line of a block."""
    lines = block.split("\n")
    out: list[str] = []
    for line in lines:
        m = FLAGS_RE.match(line)
        if m:
            flags = [
                f.strip()
                for f in m.group(1).split(",")
                if f.strip() and f.strip() != "fuzzy"
            ]
            if flags:
                out.append("#, " + ", ".join(flags))
            continue
        out.append(line)
    return "\n".join(out)


def rewrite_block(block: str, new_lines: list[str], clear_fuzzy: bool) -> str:
    """Replace msgstr fields in a block, keeping everything else intact."""
    lines = block.split("\n")
    out: list[str] = []
    inserted = False
    i = 0
    while i < len(lines):
        line = lines[i]
        m = FIELD_RE.match(line)
        if m and (m.group(1) == "msgstr" or m.group(1).startswith("msgstr[")):
            i += 1
            while i < len(lines) and CONT_RE.match(lines[i].strip()):
                i += 1
            if not inserted:
                out.extend(new_lines)
                inserted = True
            continue
        out.append(line)
        i += 1
    result = "\n".join(out)
    if not inserted:
        result = result + "\n" + "\n".join(new_lines)
    return clear_fuzzy_flag(result) if clear_fuzzy else result


def import_catalog(po_path_: Path, data: dict[str, Any]) -> tuple[int, int, int]:
    """Apply JSON translations to a .po catalog.

    Returns (filled, skipped_empty, not_found).
    """
    text = po_path_.read_text(encoding="utf-8")
    nplurals = read_nplurals(text)

    pending: dict[tuple[str, str], dict[str, Any]] = {}
    for entry in data.get("entries", []):
        msgid = entry.get("msgid")
        if not isinstance(msgid, str) or not msgid:
            print("  warning: JSON entry without msgid skipped", file=sys.stderr)
            continue
        key = (msgid, entry.get("msgid_plural") or "")
        if key in pending:
            print(f"  warning: duplicate JSON entry for {key[0]!r}", file=sys.stderr)
        pending[key] = entry

    filled = skipped = 0
    parts = split_blocks(text)
    for idx, part in enumerate(parts):
        if not part.strip() or part.startswith("\n"):
            continue
        fields = parse_entry(part)
        if fields is None:
            continue
        msgid = fields.get("msgid", "")
        if not msgid:
            continue
        key = (msgid, fields.get("msgid_plural") or "")
        entry = pending.pop(key, None)
        if entry is None:
            continue
        msgstr = entry.get("msgstr", "")
        is_plural = bool(fields.get("msgid_plural"))
        if is_plural:
            forms = msgstr if isinstance(msgstr, list) else [msgstr]
            forms = [str(v) for v in forms]
            if len(forms) > nplurals:
                print(
                    f"  warning: {msgid!r} has {len(forms)} forms, "
                    f"truncating to {nplurals}",
                    file=sys.stderr,
                )
            while len(forms) < nplurals:
                forms.append(forms[-1] if forms else "")
            forms = forms[:nplurals]
            if any(v == "" for v in forms):
                skipped += 1
                continue
            new_lines = msgstr_lines(forms, plural=True)
        else:
            value = msgstr if isinstance(msgstr, str) else str(msgstr)
            if value == "":
                skipped += 1
                continue
            new_lines = msgstr_lines([value], plural=False)
        parts[idx] = rewrite_block(part, new_lines, is_fuzzy(part))
        filled += 1

    not_found = len(pending)
    for key, _ in pending.items():
        print(f"  warning: no catalog entry for msgid {key[0]!r}", file=sys.stderr)

    new_text = "".join(parts)
    if new_text != text:
        po_path_.write_text(new_text, encoding="utf-8")
    return filled, skipped, not_found


def cmd_export(args: argparse.Namespace) -> int:
    """Export worklist JSON files for the selected languages."""
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    langs = args.lang or available_languages()
    for lang in langs:
        path = po_path(lang)
        if not path.is_file():
            print(f"{lang}: catalog not found: {path}", file=sys.stderr)
            continue
        data = export_catalog(path)
        out = out_dir / f"{lang}.json"
        out.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        count = len(data["entries"])
        print(f"{lang}: {count} entr{'y' if count == 1 else 'ies'} -> {out}")
    return 0


def cmd_import(args: argparse.Namespace) -> int:
    """Import filled JSON worklists into the .po catalogs."""
    work_dir = Path(args.dir)
    if args.lang:
        files = [work_dir / f"{args.lang}.json"]
    else:
        files = sorted(work_dir.glob("*.json"))
    if not files:
        print(f"No JSON worklists found in {work_dir}", file=sys.stderr)
        return 2
    status = 0
    for path in files:
        if not path.is_file():
            print(f"{path.name}: file not found", file=sys.stderr)
            status = 1
            continue
        lang = path.stem
        data = json.loads(path.read_text(encoding="utf-8"))
        declared = data.get("language")
        if declared and declared != lang:
            print(
                f"{path.name}: language mismatch ({declared!r} != {lang!r})",
                file=sys.stderr,
            )
        po = po_path(lang)
        if not po.is_file():
            print(f"{lang}: catalog not found: {po}", file=sys.stderr)
            status = 1
            continue
        filled, skipped, missing = import_catalog(po, data)
        print(
            f"{lang}: {filled} filled, {skipped} left empty, "
            f"{missing} not found in catalog"
        )
        if missing:
            status = 1
    return status


def main() -> int:
    """CLI entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_export = sub.add_parser("export", help="write JSON worklists")
    p_export.add_argument("--lang", action="append", help="language code")
    p_export.add_argument("--out", default="i18n-work", help="output dir")
    p_export.set_defaults(func=cmd_export)

    p_import = sub.add_parser("import", help="apply JSON translations")
    p_import.add_argument("--lang", help="language code")
    p_import.add_argument("--dir", default="i18n-work", help="worklist dir")
    p_import.set_defaults(func=cmd_import)

    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
