#!/usr/bin/env python3
"""Compile .po catalogs into GNU .mo files.

Usage:
    scripts/i18n/compile_mo.py [pattern]

Without arguments, every ``core/i18n/locales/<lang>/LC_MESSAGES/dayzqt.po``
is compiled. Unlike ``msgfmt``, entries with an empty translation are
kept, so the .mo files cover every msgid declared in the .po files.
"""

from __future__ import annotations

import array
import struct
import sys
from pathlib import Path
from typing import IO, cast

from babel.messages.catalog import Catalog
from babel.messages.pofile import read_po

LOCALES_DIR = Path(__file__).parent.parent.parent / "core" / "i18n" / "locales"
LE_MAGIC = 0x950412DE


def write_mo(fileobj: IO[bytes], catalog: Catalog) -> None:
    """Write a babel catalog to a GNU .mo file.

    Unlike ``babel.messages.mofile.write_mo``, entries with an empty
    translation are kept.
    """
    messages = list(catalog)
    messages.sort()
    ids = bytearray()
    strs = bytearray()
    offsets: list[tuple[int, int, int, int]] = []
    for message in messages:
        if message.pluralizable:
            id_forms = cast("tuple[str, ...]", message.id)
            string_forms = cast("tuple[str, ...]", message.string)
            msgid = b"\x00".join(form.encode(catalog.charset) for form in id_forms)
            if all(not form for form in string_forms):
                msgstr = b"\x00".join([b""] * len(string_forms))
            else:
                msgstrs: list[str] = []
                for index, form in enumerate(string_forms):
                    if not form:
                        msgstrs.append(id_forms[min(index, len(id_forms) - 1)])
                    else:
                        msgstrs.append(form)
                msgstr = b"\x00".join(form.encode(catalog.charset) for form in msgstrs)
        else:
            id_str = cast("str", message.id)
            translation_str = cast("str", message.string)
            msgid = id_str.encode(catalog.charset)
            msgstr = translation_str.encode(catalog.charset)
        if message.context:
            msgid = b"\x04".join([message.context.encode(catalog.charset), msgid])
        offsets.append((len(ids), len(msgid), len(strs), len(msgstr)))
        ids += msgid + b"\x00"
        strs += msgstr + b"\x00"
    keystart = 7 * 4 + 16 * len(messages)
    valuestart = keystart + len(ids)
    koffsets: list[int] = []
    voffsets: list[int] = []
    for offset, length, _, _ in offsets:
        koffsets += [length, offset + keystart]
    for _, _, offset, length in offsets:
        voffsets += [length, offset + valuestart]
    table = koffsets + voffsets
    header = struct.pack(
        "Iiiiiii",
        LE_MAGIC,
        0,
        len(messages),
        7 * 4,
        7 * 4 + len(messages) * 8,
        0,
        0,
    )
    fileobj.write(header)
    fileobj.write(array.array("i", table).tobytes())
    fileobj.write(ids)
    fileobj.write(strs)


def compile_po(po_path: Path) -> Path:
    """Compile a .po file to a .mo file and return the .mo path."""
    with po_path.open(encoding="utf-8") as fileobj:
        catalog = read_po(fileobj)
    mo_path = po_path.with_suffix(".mo")
    with mo_path.open("wb") as fileobj:
        write_mo(fileobj, catalog)
    return mo_path


def main() -> int:
    pattern = sys.argv[1] if len(sys.argv) > 1 else None
    count = 0
    for po_path in sorted(LOCALES_DIR.glob("*/LC_MESSAGES/dayzqt.po")):
        if pattern is not None and pattern not in str(po_path):
            continue
        mo_path = compile_po(po_path)
        print(f"Compiled {mo_path}")
        count += 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
