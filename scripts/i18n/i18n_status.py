#!/usr/bin/env python3
"""Report untranslated i18n catalog entries and dump them as a worklist.

Parses the .po files properly (multiline strings, plural forms, obsolete
entries) — unlike a naive ``grep 'msgstr ""'`` which counts the opening line
of every long translation as empty.

Usage:
    scripts/i18n/i18n_status.py                 # summary table for all languages
    scripts/i18n/i18n_status.py --lang fr       # one language only
    scripts/i18n/i18n_status.py --dump DIR      # write <lang>.txt worklists
    scripts/i18n/i18n_status.py --strict        # exit 1 if anything is untranslated
"""

import argparse
import ast
import re
import sys
from pathlib import Path
from typing import cast

LOCALES_DIR = Path(__file__).parent.parent.parent / "core" / "i18n" / "locales"

FIELD_RE = re.compile(r"^(msgid_plural|msgid|msgstr(?:\[\d+\])?)\s+\"(.*)\"\s*$")
CONT_RE = re.compile(r'^"(.*)"\s*$')


def unescape(body: str) -> str:
    """Decode a .po string body (C-style escapes) to raw text."""
    try:
        return cast(str, ast.literal_eval('"' + body + '"'))
    except (SyntaxError, ValueError):
        return body


def escape(text: str) -> str:
    """Encode raw text as a single-line .po string body."""
    out = []
    for ch in text:
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\r":
            out.append("\\r")
        else:
            out.append(ch)
    return "".join(out)


def parse_entry(block: str) -> dict[str, str] | None:
    """Extract keyword -> unescaped value from one .po entry block.

    Returns None for obsolete entries (``#~`` prefixed).
    """
    if re.search(r"^#~\s*msgid", block, re.M):
        return None
    fields: dict[str, str] = {}
    lines = block.split("\n")
    i = 0
    while i < len(lines):
        m = FIELD_RE.match(lines[i])
        if not m:
            i += 1
            continue
        key, parts = m.group(1), [m.group(2)]
        i += 1
        while i < len(lines):
            cm = CONT_RE.match(lines[i].strip())
            if not cm:
                break
            parts.append(cm.group(1))
            i += 1
        fields[key] = "".join(parts)
    return {k: unescape(v) for k, v in fields.items()}


def is_fuzzy(block: str) -> bool:
    return bool(re.search(r"^#,.*\bfuzzy\b", block, re.M))


def scan_catalog(path: Path) -> tuple[int, list[str], int]:
    """Return (total_entries, untranslated_msgids, fuzzy_count)."""
    text = path.read_text(encoding="utf-8")
    total = 0
    untranslated: list[str] = []
    fuzzy = 0
    for block in re.split(r"\n\n+", text):
        if not block.strip():
            continue
        fields = parse_entry(block)
        if fields is None:
            continue
        msgid = fields.get("msgid", "")
        if msgid == "":
            continue
        total += 1
        if is_fuzzy(block):
            fuzzy += 1
        msgstrs = [
            v for k, v in fields.items() if k == "msgstr" or k.startswith("msgstr[")
        ]
        if msgstrs and any(v == "" for v in msgstrs):
            msgid_plural = fields.get("msgid_plural")
            if msgid_plural:
                untranslated.append(
                    f"{escape(msgid)} ||| PLURAL: {escape(msgid_plural)}"
                )
            else:
                untranslated.append(escape(msgid))
    return total, untranslated, fuzzy


def list_languages() -> list[str]:
    if not LOCALES_DIR.is_dir():
        return []
    return sorted(
        d.name
        for d in LOCALES_DIR.iterdir()
        if (d / "LC_MESSAGES" / "dayzqt.po").is_file()
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lang", help="only check this language code")
    parser.add_argument(
        "--dump", metavar="DIR", help="write per-language .txt worklists"
    )
    parser.add_argument(
        "--strict", action="store_true", help="exit 1 if untranslated remain"
    )
    args = parser.parse_args()

    langs = [args.lang] if args.lang else list_languages()
    if not langs:
        print("No catalogs found under", LOCALES_DIR, file=sys.stderr)
        return 2

    any_missing = False
    print(
        f"{'Lang':<6} {'Total':>6} {'Translated':>11} {'Untranslated':>13} {'Fuzzy':>6}"
    )
    for lang in langs:
        po = LOCALES_DIR / lang / "LC_MESSAGES" / "dayzqt.po"
        if not po.is_file():
            print(f"{lang:<6} catalog not found: {po}", file=sys.stderr)
            continue
        total, untranslated, fuzzy = scan_catalog(po)
        missing = len(untranslated)
        any_missing = any_missing or missing > 0
        print(f"{lang:<6} {total:>6} {total - missing:>11} {missing:>13} {fuzzy:>6}")
        if args.dump and untranslated:
            dump_dir = Path(args.dump)
            dump_dir.mkdir(parents=True, exist_ok=True)
            out = dump_dir / f"{lang}_untranslated.txt"
            out.write_text("\n".join(untranslated) + "\n", encoding="utf-8")
            print(f"       -> {out} ({missing} msgids)")

    return 1 if (args.strict and any_missing) else 0


if __name__ == "__main__":
    sys.exit(main())
