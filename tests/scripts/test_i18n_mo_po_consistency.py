"""Tests that each tracked .mo matches its .po (plural tuple semantics)."""

import gettext
import re
from pathlib import Path
from typing import Any

from scripts.i18n import i18n_status

LOCALES_DIR = Path(__file__).resolve().parents[2] / "core" / "i18n" / "locales"


def _po_entries(po: Path) -> list[dict[str, str]]:
    """Parse every entry of a .po file into a field dict."""
    text = po.read_text(encoding="utf-8")
    entries: list[dict[str, str]] = []
    for block in re.split(r"\n\n+", text):
        fields = i18n_status.parse_entry(block)
        if fields is not None and fields.get("msgid"):
            entries.append(fields)
    return entries


def _mo_catalog(mo_path: Path) -> dict[Any, Any]:
    """Load a .mo catalog, exposing the internal catalog mapping."""
    with open(mo_path, "rb") as handle:
        translations = gettext.GNUTranslations(handle)
    return translations._catalog  # type: ignore[attr-defined, no-any-return]


def _po_msgid_set(entries: list[dict[str, str]]) -> set[str]:
    return {fields["msgid"] for fields in entries}


def _plural_form_counts(entries: list[dict[str, str]]) -> dict[str, int]:
    """Map each plural msgid to its number of msgstr[N] forms."""
    counts: dict[str, int] = {}
    for fields in entries:
        indices = [
            int(key[len("msgstr[") : -1])
            for key in fields
            if re.fullmatch(r"msgstr\[\d+\]", key)
        ]
        if indices:
            counts[fields["msgid"]] = max(indices) + 1
    return counts


def test_mo_covers_every_po_msgid() -> None:
    """Each .mo contains exactly the .po msgids (singular and plural)."""
    for lang_dir in sorted(LOCALES_DIR.iterdir()):
        po = lang_dir / "LC_MESSAGES" / "dayzqt.po"
        mo_path = lang_dir / "LC_MESSAGES" / "dayzqt.mo"
        catalog = _mo_catalog(mo_path)
        mo_msgids = {key[0] if isinstance(key, tuple) else key for key in catalog}
        mo_msgids.discard("")
        assert mo_msgids == _po_msgid_set(_po_entries(po)), lang_dir.name


def test_mo_plural_forms_match_po() -> None:
    """Each .mo stores exactly the plural form count declared by the .po."""
    for lang_dir in sorted(LOCALES_DIR.iterdir()):
        po = lang_dir / "LC_MESSAGES" / "dayzqt.po"
        mo_path = lang_dir / "LC_MESSAGES" / "dayzqt.mo"
        catalog = _mo_catalog(mo_path)
        expected = _plural_form_counts(_po_entries(po))
        for msgid, count in expected.items():
            actual = sum(
                1 for key in catalog if isinstance(key, tuple) and key[0] == msgid
            )
            assert actual == count, (lang_dir.name, msgid, actual, count)
