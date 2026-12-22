"""Tests for scripts/i18n/prune_obsolete.py."""

import sys
from pathlib import Path
from typing import Any

from scripts.i18n import prune_obsolete


def test_prune_text_removes_obsolete_blocks() -> None:
    """Blocks starting with ``#~`` are removed; others are kept."""
    text = (
        'msgid "Hello"\nmsgstr "Bonjour"\n\n'
        '#~ msgid "Old"\n#~ msgstr ""\n\n'
        'msgid "Bye"\nmsgstr "Au revoir"\n'
    )
    new_text, removed = prune_obsolete.prune_text(text)

    assert removed == 1
    assert "Old" not in new_text
    assert 'msgid "Hello"' in new_text
    assert 'msgid "Bye"' in new_text


def test_prune_text_keeps_active_blocks() -> None:
    """No block is removed when none is obsolete."""
    text = 'msgid "Hello"\nmsgstr "Bonjour"\n'
    new_text, removed = prune_obsolete.prune_text(text)

    assert removed == 0
    assert "Bonjour" in new_text


def test_prune_main_processes_locale_files(tmp_path: Path, monkeypatch: Any) -> None:
    """main() rewrites every po under the locales directory."""
    from scripts.i18n import prune_obsolete as mod

    po = tmp_path / "fr" / "LC_MESSAGES" / "dayzqt.po"
    po.parent.mkdir(parents=True)
    po.write_text(
        'msgid "Hello"\nmsgstr "Bonjour"\n\n' '#~ msgid "Old"\n#~ msgstr ""\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(mod, "LOCALES_DIR", tmp_path)
    # main() reads an optional file pattern from sys.argv; pin it so the
    # pytest invocation arguments cannot be mistaken for a pattern.
    monkeypatch.setattr(sys, "argv", ["prune_obsolete.py"])
    mod.main()
    text = po.read_text(encoding="utf-8")
    assert "Old" not in text
    assert "Bonjour" in text
