"""Tests for scripts/i18n/i18n_exchange.py (JSON <-> .po worklist exchange)."""

import argparse
import json
import sys
from pathlib import Path

import pytest

from scripts.i18n import i18n_exchange
from scripts.i18n.i18n_status import scan_catalog

PO_TEMPLATE = """\
msgid ""
msgstr ""
"Project-Id-Version: test\\n"
"Plural-Forms: nplurals={nplurals}; plural=(n > 1);\\n"

#: gui/foo.py:10
msgid "Hello"
msgstr "{hello}"

#: gui/foo.py:20
#, fuzzy, python-brace-format
msgid "World {{name}}"
msgstr "Monde {{name}}"

#: gui/foo.py:30
msgid "mod"
msgid_plural "mods"
msgstr[0] "{mod0}"
msgstr[1] "{mod1}"
{extra_plural}

#: gui/foo.py:40
msgid "Done"
msgstr "Terminé"
"""


def make_po(tmp_path: Path, nplurals: int = 2, **kw: str) -> Path:
    """Write a synthetic catalog and return its path."""
    values = {
        "nplurals": str(nplurals),
        "hello": "",
        "mod0": "",
        "mod1": "",
        "extra_plural": "",
    }
    values.update(kw)
    locales = tmp_path / "locales" / "xx" / "LC_MESSAGES"
    locales.mkdir(parents=True)
    po = locales / "dayzqt.po"
    po.write_text(PO_TEMPLATE.format(**values), encoding="utf-8")
    return po


def export_and_fill(po: Path, fills: dict[str, object]) -> dict[str, object]:
    """Export the worklist, apply ``fills`` to msgstr, return the data."""
    data = i18n_exchange.export_catalog(po)
    for entry in data["entries"]:
        key = entry["msgid"]
        if key in fills:
            entry["msgstr"] = fills[key]
    return data


class TestExportCatalog:
    def test_lists_only_entries_needing_work(self, tmp_path: Path) -> None:
        po = make_po(tmp_path)
        data = i18n_exchange.export_catalog(po)
        msgids = [e["msgid"] for e in data["entries"]]
        assert msgids == ["Hello", "World {name}", "mod"]
        assert data["nplurals"] == 2
        assert data["language"] == "xx"

    def test_refs_and_fuzzy_metadata(self, tmp_path: Path) -> None:
        po = make_po(tmp_path)
        data = i18n_exchange.export_catalog(po)
        by_id = {e["msgid"]: e for e in data["entries"]}
        assert by_id["Hello"]["refs"] == ["gui/foo.py:10"]
        assert by_id["Hello"]["fuzzy"] is False
        fuzzy = by_id["World {name}"]
        assert fuzzy["fuzzy"] is True
        assert fuzzy["previous"] == "Monde {name}"

    def test_plural_entry_shape(self, tmp_path: Path) -> None:
        po = make_po(tmp_path)
        data = i18n_exchange.export_catalog(po)
        plural = next(e for e in data["entries"] if e["msgid"] == "mod")
        assert plural["msgid_plural"] == "mods"
        assert plural["msgstr"] == ["", ""]
        assert plural["previous"] == ["", ""]

    def test_translated_catalog_exports_nothing(self, tmp_path: Path) -> None:
        po = make_po(tmp_path, hello="Bonjour")
        data = i18n_exchange.export_catalog(po)
        assert [e["msgid"] for e in data["entries"]] == [
            "World {name}",
            "mod",
        ]


class TestImportCatalog:
    def test_fills_msgstr_and_clears_fuzzy(self, tmp_path: Path) -> None:
        po = make_po(tmp_path)
        data = export_and_fill(
            po, {"Hello": "Bonjour", "World {name}": "Monde {name}!"}
        )
        filled, skipped, missing = i18n_exchange.import_catalog(po, data)
        assert (filled, skipped, missing) == (2, 1, 0)
        text = po.read_text(encoding="utf-8")
        assert 'msgid "Hello"\nmsgstr "Bonjour"' in text
        assert 'msgstr "Monde {name}!"' in text
        assert "#, fuzzy" not in text
        assert "#, python-brace-format" in text

    def test_plural_forms_written(self, tmp_path: Path) -> None:
        po = make_po(tmp_path)
        data = export_and_fill(po, {"mod": ["mod-fr", "mods-fr"]})
        filled, skipped, missing = i18n_exchange.import_catalog(po, data)
        assert (filled, skipped, missing) == (1, 2, 0)
        text = po.read_text(encoding="utf-8")
        assert 'msgstr[0] "mod-fr"' in text
        assert 'msgstr[1] "mods-fr"' in text

    def test_plural_forms_padded_to_nplurals(self, tmp_path: Path) -> None:
        po = make_po(tmp_path, nplurals=3, extra_plural='msgstr[2] ""')
        data = export_and_fill(po, {"mod": ["un", "peu"]})
        filled, _, _ = i18n_exchange.import_catalog(po, data)
        assert filled == 1
        out = po.read_text(encoding="utf-8")
        assert 'msgstr[2] "peu"' in out

    def test_plural_extra_forms_truncated(self, tmp_path: Path) -> None:
        po = make_po(tmp_path)
        data = export_and_fill(po, {"mod": ["a", "b", "c"]})
        filled, _, _ = i18n_exchange.import_catalog(po, data)
        assert filled == 1
        out = po.read_text(encoding="utf-8")
        assert "msgstr[2]" not in out

    def test_empty_msgstr_is_skipped(self, tmp_path: Path) -> None:
        po = make_po(tmp_path)
        data = export_and_fill(po, {"Hello": ""})
        filled, skipped, missing = i18n_exchange.import_catalog(po, data)
        assert (filled, skipped, missing) == (0, 3, 0)
        assert 'msgstr ""' in po.read_text(encoding="utf-8")

    def test_unknown_msgid_reported(self, tmp_path: Path) -> None:
        po = make_po(tmp_path)
        data = i18n_exchange.export_catalog(po)
        data["entries"].append(
            {"msgid": "Ghost", "msgid_plural": None, "msgstr": "Fantôme"}
        )
        filled, skipped, missing = i18n_exchange.import_catalog(po, data)
        assert (filled, skipped, missing) == (0, 3, 1)

    def test_roundtrip_leaves_catalog_fully_translated(self, tmp_path: Path) -> None:
        po = make_po(tmp_path)
        data = export_and_fill(
            po,
            {
                "Hello": "Bonjour",
                "World {name}": "Monde {name}!",
                "mod": ["mod-fr", "mods-fr"],
            },
        )
        i18n_exchange.import_catalog(po, data)
        total, untranslated, fuzzy = scan_catalog(po)
        assert total == 4
        assert untranslated == []
        assert fuzzy == 0


class TestCli:
    def test_export_and_import_commands(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        locales = tmp_path / "locales"
        po = make_po(tmp_path)
        monkeypatch.setattr(i18n_exchange, "LOCALES_DIR", locales)
        work = tmp_path / "work"
        ns = argparse.Namespace(lang=None, out=str(work))
        assert i18n_exchange.cmd_export(ns) == 0
        exported = json.loads((work / "xx.json").read_text(encoding="utf-8"))
        assert len(exported["entries"]) == 3

        for entry in exported["entries"]:
            if entry["msgid"] == "mod":
                entry["msgstr"] = ["a", "b"]
            else:
                entry["msgstr"] = "tr-" + entry["msgid"]
        (work / "xx.json").write_text(json.dumps(exported), encoding="utf-8")

        ns_import = argparse.Namespace(lang=None, dir=str(work))
        assert i18n_exchange.cmd_import(ns_import) == 0
        text = po.read_text(encoding="utf-8")
        assert 'msgstr "tr-Hello"' in text
        out = capsys.readouterr().out
        assert "3 filled" in out


class TestImportCatalogCliEdges:
    """cmd_import error paths and main() dispatch."""

    def test_import_missing_worklist_file_returns_one(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """--lang pointing at an absent JSON exits with status 1."""
        work = tmp_path / "work"
        work.mkdir()
        monkeypatch.setattr(i18n_exchange, "LOCALES_DIR", tmp_path / "locales")
        ns = argparse.Namespace(lang="fr", dir=str(work))
        assert i18n_exchange.cmd_import(ns) == 1

    def test_import_empty_work_dir_returns_two(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """No JSON files in the work dir exits with status 2."""
        work = tmp_path / "work"
        work.mkdir()
        monkeypatch.setattr(i18n_exchange, "LOCALES_DIR", tmp_path / "locales")
        ns = argparse.Namespace(lang=None, dir=str(work))
        assert i18n_exchange.cmd_import(ns) == 2

    def test_import_language_mismatch_warns_but_continues(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A 'language' field disagreeing with the filename is reported."""
        po = make_po(tmp_path)
        locales = tmp_path / "locales"
        work = tmp_path / "work"
        work.mkdir()
        data = i18n_exchange.export_catalog(po)
        data["language"] = "de"  # filename says xx, payload says de
        (work / "xx.json").write_text(json.dumps(data), encoding="utf-8")
        monkeypatch.setattr(i18n_exchange, "LOCALES_DIR", locales)

        ns = argparse.Namespace(lang=None, dir=str(work))
        assert i18n_exchange.cmd_import(ns) == 0

    def test_import_missing_msgid_marks_status_one(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Entries absent from the catalog make the run fail."""
        po = make_po(tmp_path)
        locales = tmp_path / "locales"
        work = tmp_path / "work"
        work.mkdir()
        data = i18n_exchange.export_catalog(po)
        data["entries"].append(
            {"msgid": "Ghost", "msgid_plural": None, "msgstr": "Fantôme"}
        )
        (work / "xx.json").write_text(json.dumps(data), encoding="utf-8")
        monkeypatch.setattr(i18n_exchange, "LOCALES_DIR", locales)

        ns = argparse.Namespace(lang=None, dir=str(work))
        assert i18n_exchange.cmd_import(ns) == 1

    def test_main_dispatches_export_subcommand(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """main() parses argv and runs the export subcommand."""
        locales = tmp_path / "locales"
        make_po(tmp_path)
        monkeypatch.setattr(i18n_exchange, "LOCALES_DIR", locales)
        out = tmp_path / "out"
        monkeypatch.setattr(
            sys,
            "argv",
            ["i18n_exchange.py", "export", "--out", str(out)],
        )

        assert i18n_exchange.main() == 0
        assert (out / "xx.json").is_file()
