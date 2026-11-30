"""Tests for scripts/i18n/i18n_status.py (catalog scanning and CLI)."""

import sys
from pathlib import Path

import pytest

from scripts.i18n import i18n_status


def _write_po(directory: Path, body: str) -> Path:
    """Write a synthetic catalog under <lang>/LC_MESSAGES/dayzqt.po."""
    loc = directory / "LC_MESSAGES"
    loc.mkdir(parents=True, exist_ok=True)
    po = loc / "dayzqt.po"
    po.write_text(body, encoding="utf-8")
    return po


HEADER = 'msgid ""\nmsgstr ""\n"Content-Type: text/plain\\n"\n'


class TestScanCatalog:
    """scan_catalog entry counting, untranslated and fuzzy detection."""

    def test_counts_translated_entries(self, tmp_path: Path) -> None:
        """Fully translated catalogs report zero untranslated."""
        po = _write_po(
            tmp_path / "fr",
            HEADER
            + 'msgid "Hello"\nmsgstr "Bonjour"\n\n'
            + 'msgid "Bye"\nmsgstr "Au revoir"\n',
        )
        total, untranslated, fuzzy = i18n_status.scan_catalog(po)
        assert total == 2
        assert untranslated == []
        assert fuzzy == 0

    def test_collects_untranslated_msgids(self, tmp_path: Path) -> None:
        """Empty msgstr entries are collected, escaped for the worklist."""
        po = _write_po(
            tmp_path / "de",
            HEADER
            + 'msgid "Hello"\nmsgstr ""\n\n'
            + 'msgid "Quote \\"x\\""\nmsgstr ""\n',
        )
        total, untranslated, _ = i18n_status.scan_catalog(po)
        assert total == 2
        assert untranslated == ["Hello", 'Quote \\"x\\"']

    def test_plural_untranslated_uses_plural_marker(self, tmp_path: Path) -> None:
        """A plural entry with an empty form is dumped with its plural."""
        po = _write_po(
            tmp_path / "es",
            HEADER + 'msgid "mod"\nmsgid_plural "mods"\nmsgstr[0] ""\nmsgstr[1] ""\n',
        )
        _, untranslated, _ = i18n_status.scan_catalog(po)
        assert untranslated == ["mod ||| PLURAL: mods"]

    def test_fuzzy_entries_are_counted(self, tmp_path: Path) -> None:
        """#, fuzzy flags increment the fuzzy counter."""
        po = _write_po(
            tmp_path / "ja",
            HEADER
            + '#, fuzzy\nmsgid "Hello"\nmsgstr ""\n\n'
            + 'msgid "Bye"\nmsgstr ""\n',
        )
        _, _, fuzzy = i18n_status.scan_catalog(po)
        assert fuzzy == 1

    def test_obsolete_entries_are_skipped(self, tmp_path: Path) -> None:
        """#~ obsolete entries are ignored entirely."""
        po = _write_po(
            tmp_path / "pt",
            HEADER
            + '#~ msgid "Old"\n#~ msgstr "Antigo"\n\n'
            + 'msgid "New"\nmsgstr "Novo"\n',
        )
        total, untranslated, _ = i18n_status.scan_catalog(po)
        assert total == 1
        assert untranslated == []


class TestListLanguages:
    """list_languages directory scanning."""

    def test_returns_sorted_languages_with_catalogs(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Only directories containing dayzqt.po are listed, sorted."""
        locales = tmp_path / "locales"
        for lang in ("fr", "de", "en"):
            _write_po(locales / lang, HEADER + 'msgid "A"\nmsgstr "B"\n')
        # A directory without a catalog must be skipped.
        (locales / "xx").mkdir(parents=True)
        monkeypatch.setattr(i18n_status, "LOCALES_DIR", locales)

        assert i18n_status.list_languages() == ["de", "en", "fr"]

    def test_missing_locales_dir_returns_empty(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A nonexistent locales dir yields an empty list."""
        monkeypatch.setattr(i18n_status, "LOCALES_DIR", tmp_path / "absent")
        assert i18n_status.list_languages() == []


class TestMain:
    """main() CLI behaviour."""

    def _catalogs(self, tmp_path: Path) -> Path:
        """Create a locales dir with one translated and one empty catalog."""
        locales = tmp_path / "locales"
        _write_po(
            locales / "en",
            HEADER + 'msgid "Hello"\nmsgstr "Hello"\n',
        )
        _write_po(
            locales / "fr",
            HEADER + 'msgid "Hello"\nmsgstr ""\n',
        )
        return locales

    def test_main_reports_table(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Default run prints a per-language summary table."""
        locales = self._catalogs(tmp_path)
        monkeypatch.setattr(i18n_status, "LOCALES_DIR", locales)
        monkeypatch.setattr(sys, "argv", ["i18n_status.py"])

        assert i18n_status.main() == 0
        out = capsys.readouterr().out
        assert "en" in out and "fr" in out

    def test_main_strict_exits_nonzero_on_untranslated(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """--strict returns 1 when a catalog still has empty msgstr."""
        locales = self._catalogs(tmp_path)
        monkeypatch.setattr(i18n_status, "LOCALES_DIR", locales)
        monkeypatch.setattr(sys, "argv", ["i18n_status.py", "--strict"])

        assert i18n_status.main() == 1

    def test_main_dump_writes_worklist(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """--dump writes per-language untranslated msgid files."""
        locales = self._catalogs(tmp_path)
        monkeypatch.setattr(i18n_status, "LOCALES_DIR", locales)
        dump = tmp_path / "dump"
        monkeypatch.setattr(
            sys, "argv", ["i18n_status.py", "--lang", "fr", "--dump", str(dump)]
        )

        assert i18n_status.main() == 0
        worklist = dump / "fr_untranslated.txt"
        assert worklist.read_text(encoding="utf-8") == "Hello\n"

    def test_main_unknown_lang_reports_and_continues(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A missing catalog prints an error but does not crash."""
        locales = self._catalogs(tmp_path)
        monkeypatch.setattr(i18n_status, "LOCALES_DIR", locales)
        monkeypatch.setattr(sys, "argv", ["i18n_status.py", "--lang", "zz"])

        assert i18n_status.main() == 0
        assert "catalog not found" in capsys.readouterr().err

    def test_main_no_catalogs_returns_two(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """No catalogs at all exits with code 2."""
        monkeypatch.setattr(i18n_status, "LOCALES_DIR", tmp_path / "absent")
        monkeypatch.setattr(sys, "argv", ["i18n_status.py"])

        assert i18n_status.main() == 2
        assert "No catalogs found" in capsys.readouterr().err
