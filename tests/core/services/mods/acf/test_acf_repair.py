"""Tests for automatic ACF repair (ghost mod removal)."""

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from core.services.mods.acf import ACFManager
from core.utils.vdf_parser import dump_steam_acf_format
from tests.mock_factories import make_service_mock

APP_ID = "221100"


def _write_acf(library: Path, mod_ids: list[str]) -> Path:
    """Write a minimal valid ACF file listing *mod_ids* under *library*."""
    workshop = library / "steamapps" / "workshop"
    (workshop / "content" / APP_ID).mkdir(parents=True, exist_ok=True)
    acf_file = workshop / f"appworkshop_{APP_ID}.acf"
    items = {
        mod_id: {"timeupdated": "0", "size": "0", "manifest": "0"} for mod_id in mod_ids
    }
    details = {
        mod_id: {"children": [], "timeupdated": "0", "manifest": "0"}
        for mod_id in mod_ids
    }
    data: dict[str, Any] = {
        "AppWorkshop": {
            "WorkshopItemsInstalled": items,
            "WorkshopItemDetails": details,
        }
    }
    with open(acf_file, "w", encoding="utf-8") as handle:
        dump_steam_acf_format(data, handle)
    return acf_file


def _make_manager(library: Path) -> ACFManager:
    steam = make_service_mock(get_steam_library_paths=MagicMock(return_value=[library]))
    return ACFManager(steam_integration=steam, game_app_id=APP_ID)


def test_get_installed_mod_ids(tmp_path: Path) -> None:
    acf_file = _write_acf(tmp_path, ["111", "222"])
    manager = _make_manager(tmp_path)

    assert manager.get_installed_mod_ids() == {"111", "222"}
    assert acf_file.exists()


def test_repair_removes_only_requested_entries(tmp_path: Path) -> None:
    acf_file = _write_acf(tmp_path, ["111", "222", "333"])
    manager = _make_manager(tmp_path)

    report = manager.repair_acf_file(["111", "333"], steam_library_paths=[tmp_path])

    assert report.ok is True
    assert sorted(report.removed_mod_ids) == ["111", "333"]
    assert manager.get_installed_mod_ids() == {"222"}
    assert acf_file.exists()


def test_repair_with_empty_list_is_noop(tmp_path: Path) -> None:
    _write_acf(tmp_path, ["111"])
    manager = _make_manager(tmp_path)

    report = manager.repair_acf_file([])

    assert report.ok is True
    assert report.removed_mod_ids == []
    assert manager.get_installed_mod_ids() == {"111"}


def test_repair_without_library_paths_fails() -> None:
    manager = ACFManager(
        steam_integration=make_service_mock(
            get_steam_library_paths=MagicMock(return_value=[])
        ),
        game_app_id=APP_ID,
    )

    report = manager.repair_acf_file(["111"], steam_library_paths=[])

    assert report.ok is False
    assert report.error is not None


def test_repair_write_failure_reports_nothing_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed ACF write must not be reported as removed entries."""
    _write_acf(tmp_path, ["111", "222"])
    manager = _make_manager(tmp_path)
    monkeypatch.setattr(
        manager._file_service, "safe_update_acf", lambda *args, **kwargs: False
    )

    report = manager.repair_acf_file(["111"], steam_library_paths=[tmp_path])

    assert report.ok is True
    assert report.removed_mod_ids == []
    assert manager.get_installed_mod_ids() == {"111", "222"}


def test_repair_restore_only_touches_modified_acf(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Validation failure must not restore backups of untouched ACF files."""
    lib1 = tmp_path / "lib1"
    lib2 = tmp_path / "lib2"
    acf1 = _write_acf(lib1, ["111", "222"])
    _write_acf(lib2, ["333"])
    manager = _make_manager(lib1)

    monkeypatch.setattr(
        manager,
        "_validate_acf_after_modification",
        lambda steam_library_paths=None: False,
    )
    restore = MagicMock(return_value=True)
    monkeypatch.setattr(manager._backup_service, "restore_latest_backup", restore)

    report = manager.repair_acf_file(["111"], steam_library_paths=[lib1, lib2])

    assert report.ok is False
    restore.assert_called_once_with(acf1)


def _make_mod_folder(library: Path, mod_id: str) -> Path:
    folder = library / "steamapps" / "workshop" / "content" / APP_ID / mod_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "mod.cpp").write_text("// mod", encoding="utf-8")
    return folder


def test_get_mods_on_disk_finds_folders_across_libraries(tmp_path: Path) -> None:
    lib1 = tmp_path / "lib1"
    lib2 = tmp_path / "lib2"
    _make_mod_folder(lib1, "12345678")
    _make_mod_folder(lib2, "87654321")
    manager = _make_manager(lib1)

    present = manager.get_mods_on_disk(
        ["12345678", "87654321", "55555555"],
        steam_library_paths=[lib1, lib2],
    )

    assert present == {"12345678", "87654321"}


def test_get_mods_on_disk_without_folders_returns_empty(tmp_path: Path) -> None:
    manager = _make_manager(tmp_path)

    present = manager.get_mods_on_disk(["12345678"], steam_library_paths=[tmp_path])

    assert present == set()


def test_get_mods_on_disk_ignores_unsafe_mod_ids(tmp_path: Path) -> None:
    """Non-numeric IDs must never reach the filesystem."""
    manager = _make_manager(tmp_path)

    present = manager.get_mods_on_disk(
        ["../etc", "abc", ""], steam_library_paths=[tmp_path]
    )

    assert present == set()


def test_get_mods_on_disk_accepts_short_digit_ids(tmp_path: Path) -> None:
    """All-digit IDs are accepted regardless of length."""
    _make_mod_folder(tmp_path, "123456")
    manager = _make_manager(tmp_path)

    present = manager.get_mods_on_disk(
        ["123456", "12345678"], steam_library_paths=[tmp_path]
    )

    assert present == {"123456"}
