"""Tests for named-placeholder consistency in locale catalogs."""

from __future__ import annotations

import re
from pathlib import Path

from scripts.i18n import i18n_status

LOCALES_DIR = Path(__file__).resolve().parents[2] / "core" / "i18n" / "locales"


def _catalog_entries(po: Path) -> list[dict[str, str]]:
    """Parse every entry of a .po file into a field dict."""
    text = po.read_text(encoding="utf-8")
    entries: list[dict[str, str]] = []
    for block in re.split(r"\n\n+", text):
        fields = i18n_status.parse_entry(block)
        if fields is not None and fields.get("msgid"):
            entries.append(fields)
    return entries


def test_named_placeholders_preserved_in_all_locales() -> None:
    """Every named placeholder of a msgid exists in each msgstr form."""
    assert LOCALES_DIR.is_dir()
    for lang_dir in sorted(LOCALES_DIR.iterdir()):
        po = lang_dir / "LC_MESSAGES" / "dayzqt.po"
        assert po.is_file(), po
        for fields in _catalog_entries(po):
            msgid = fields["msgid"]
            named = set(re.findall(r"\{(\w+)\}", msgid))
            for key, value in fields.items():
                if key.startswith("msgstr"):
                    for name in named:
                        assert "{" + name + "}" in value, (
                            f"{lang_dir.name}: {msgid!r} form {key}: "
                            f"missing {{{name}}}: {value!r}"
                        )
