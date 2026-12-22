#!/usr/bin/env python3
"""Remove obsolete (``#~``) blocks from the .po catalogs.

Usage:
    scripts/i18n/prune_obsolete.py [pattern]

Without arguments, every ``core/i18n/locales/<lang>/LC_MESSAGES/dayzqt.po``
is processed. With a pattern, only matching files are processed.
"""

import re
import sys
from pathlib import Path

LOCALES_DIR = Path(__file__).parent.parent.parent / "core" / "i18n" / "locales"


def prune_text(text: str) -> tuple[str, int]:
    """Drop blocks whose first line starts with ``#~``.

    Returns the new text and the number of removed blocks.
    """
    blocks = [b for b in re.split(r"\n\n+", text) if b.strip()]
    kept = [b for b in blocks if not b.lstrip().startswith("#~")]
    return "\n\n".join(kept) + "\n", len(blocks) - len(kept)


def main() -> int:
    pattern = sys.argv[1] if len(sys.argv) > 1 else None
    count = 0
    for po in sorted(LOCALES_DIR.glob("*/LC_MESSAGES/dayzqt.po")):
        if pattern and pattern not in str(po):
            continue
        text = po.read_text(encoding="utf-8")
        new_text, removed = prune_text(text)
        if removed:
            po.write_text(new_text, encoding="utf-8")
            count += removed
    print(f"Removed {count} obsolete block(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
