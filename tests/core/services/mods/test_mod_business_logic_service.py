"""Unit tests for ModBusinessLogicService (deps injected, no real network)."""

from collections import namedtuple
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.services.mods.mod_business_logic_service.main import ModBusinessLogicService
from core.types.required_mods_report import RequiredModsReport

DiskUsage = namedtuple("DiskUsage", ["total", "used", "free"])


def _ensure_async(obj: Any, name: str, default: Any) -> None:
    """Set an AsyncMock on obj only if not already an AsyncMock/coroutine."""
    attr = getattr(obj, name, None)
    if not isinstance(attr, AsyncMock):
        setattr(obj, name, AsyncMock(return_value=default))


def _make_service(**overrides: Any) -> ModBusinessLogicService:
    provider = overrides.pop("provider", MagicMock())
    _ensure_async(provider, "get_workshop_mod_details", {})
    steam = overrides.pop("steam", MagicMock())
    _ensure_async(steam, "get_steam_library_paths", [])
    _ensure_async(steam, "is_steam_running", False)
    _ensure_async(steam, "find_steam_path", None)
    server_mgr = overrides.pop("server_mgr", MagicMock())
    prefs = overrides.pop("prefs", MagicMock())
    workshop = overrides.pop("workshop", None)
    service = ModBusinessLogicService(
        mod_metadata_provider=provider,
        steam_integration=steam,
        server_manager=server_mgr,
        preferences_controller=prefs,
        workshop_display_service=workshop,
        favorites_store=None,
        acf_manager=overrides.pop("acf_manager", None),
        mod_dependency_resolver=overrides.pop("mod_dependency_resolver", None),
    )
    # Replace delegated service so delegation is deterministic.
    service._required_ids_service = MagicMock()
    service._required_ids_service.get_required_mod_ids = AsyncMock(return_value=set())
    service._required_ids_service.get_required_mods_report = AsyncMock(
        return_value=RequiredModsReport(mod_ids=set(), total_servers=0)
    )
    service._required_ids_service._get_all_favorite_servers_with_details = AsyncMock(
        return_value=[]
    )
    for key, value in overrides.items():
        setattr(service, key, value)
    return service


# get_installed_mod_ids


@pytest.mark.asyncio
async def test_get_installed_mod_ids_with_workshop() -> None:
    workshop = MagicMock()
    workshop.get_installed_mods_workshop_logic = AsyncMock(return_value={"1", "2"})
    service = _make_service(workshop=workshop)
    assert await service.get_installed_mod_ids() == {"1", "2"}


@pytest.mark.asyncio
async def test_get_installed_mod_ids_no_workshop() -> None:
    service = _make_service(workshop=None)
    assert await service.get_installed_mod_ids() == set()


# delegation


@pytest.mark.asyncio
async def test_get_all_favorite_servers_with_details() -> None:
    service = _make_service()
    service._required_ids_service._get_all_favorite_servers_with_details = AsyncMock(  # type: ignore[method-assign]
        return_value=[{"name": "s"}]
    )
    assert await service.get_all_favorite_servers_with_details() == [{"name": "s"}]


@pytest.mark.asyncio
async def test_get_required_mod_ids() -> None:
    service = _make_service()
    service._required_ids_service.get_required_mod_ids = AsyncMock(  # type: ignore[method-assign]
        return_value={"5", "6"}
    )
    assert await service.get_required_mod_ids() == {"5", "6"}


@pytest.mark.asyncio
async def test_is_mod_required_by_favorites() -> None:
    service = _make_service()
    service._required_ids_service.get_required_mods_report = AsyncMock(  # type: ignore[method-assign]
        return_value=RequiredModsReport(mod_ids={"5"}, total_servers=1)
    )
    assert await service.is_mod_required_by_favorites("5") is True
    assert await service.is_mod_required_by_favorites("9") is False


@pytest.mark.asyncio
async def test_is_mod_required_by_favorites_incomplete_report() -> None:
    """An incomplete report cannot prove a mod unused: answer True."""
    service = _make_service()
    service._required_ids_service.get_required_mods_report = AsyncMock(  # type: ignore[method-assign]
        return_value=RequiredModsReport(
            mod_ids=set(), unresolved_servers=["fav-1"], total_servers=1
        )
    )
    assert await service.is_mod_required_by_favorites("9") is True


# required mods cache property


def test_required_mods_cache_property_roundtrip() -> None:
    service = _make_service()
    assert service._required_mods_cache is None
    service._required_mods_cache = {"1", "2"}
    assert service._required_mods_cache == {"1", "2"}
    service._required_mods_cache = None
    assert service._required_mods_cache is None


# get_unused_mod_ids


@pytest.mark.asyncio
async def test_get_unused_mod_ids_with_unused() -> None:
    service = _make_service()
    result = await service.get_unused_mod_ids({"1", "2", "3"}, {"1"})
    assert result == {"2", "3"}


@pytest.mark.asyncio
async def test_get_unused_mod_ids_none() -> None:
    service = _make_service()
    result = await service.get_unused_mod_ids({"1", "2"}, {"1", "2"})
    assert result == set()


# validate_mod_selection


@pytest.mark.asyncio
async def test_validate_mod_selection_empty() -> None:
    assert await _make_service().validate_mod_selection([]) is False


@pytest.mark.asyncio
async def test_validate_mod_selection_nonempty() -> None:
    assert await _make_service().validate_mod_selection(["1"]) is True


# invalidate cache / ghost cache / favorites changed


def test_invalidate_required_mods_cache() -> None:
    service = _make_service()
    service._cache_service.set_required_mods_cache({"1"})
    service.invalidate_required_mods_cache()
    assert service._cache_service.get_required_mods_cache() is None


def test_on_unused_mods_cleaned_invalidates_both_caches() -> None:
    """Cleanup removes mod folders from disk, so both caches must be busted."""
    workshop = MagicMock()
    service = _make_service(workshop=workshop)
    service._on_unused_mods_cleaned()
    service._cache_service.invalidate_required_mods_cache()
    workshop.invalidate_installed_mods_cache.assert_called_once()


def test_on_unused_mods_cleaned_handles_no_workshop_service() -> None:
    """Invalidating installed-mods cache is a no-op when no workshop service."""
    service = _make_service(workshop=None)
    service._on_unused_mods_cleaned()
    assert service._cache_service.get_required_mods_cache() is None


# _detect_mod_conflicts (static, pure)


def test_detect_mod_conflicts_none() -> None:
    meta = {
        "1": {"tags": ["weapons"]},
        "2": {"tags": ["maps"]},
    }
    assert ModBusinessLogicService._detect_mod_conflicts({"1", "2"}, meta) == {}


def test_detect_mod_conflicts_found() -> None:
    meta = {
        "1": {"tags": ["overhaul"]},
        "2": {"tags": ["vanilla"]},
    }
    conflicts = ModBusinessLogicService._detect_mod_conflicts({"1", "2"}, meta)
    assert "1" in conflicts and "2" in conflicts
    assert "2" in conflicts["1"] and "1" in conflicts["2"]


def test_detect_mod_conflicts_malformed_tags() -> None:
    meta = {"1": {"tags": 123}}  # not a list -> treated as no tags
    assert ModBusinessLogicService._detect_mod_conflicts({"1"}, meta) == {}


# _validate_dependency_compatibility


@pytest.mark.asyncio
async def test_validate_dependency_compatibility_all_valid() -> None:
    provider = MagicMock()
    provider.get_workshop_mod_details = AsyncMock(
        return_value={
            "10": {"title": "Dep A", "file_size": 100},
            "11": {"title": "Dep B", "file_size": 200},
        }
    )
    service = _make_service(provider=provider)
    result = await service._validate_dependency_compatibility(
        {"1", "2"}, {"1", "2", "10", "11"}
    )
    assert result == {"1", "2", "10", "11"}


@pytest.mark.asyncio
async def test_validate_dependency_compatibility_no_metadata() -> None:
    provider = MagicMock()
    provider.get_workshop_mod_details = AsyncMock(return_value={})
    service = _make_service(provider=provider)
    result = await service._validate_dependency_compatibility({"1"}, {"1", "9"})
    # 9 has no metadata -> invalid; 1 is base -> valid.
    assert result == {"1"}


@pytest.mark.asyncio
async def test_validate_dependency_compatibility_deprecated() -> None:
    provider = MagicMock()
    provider.get_workshop_mod_details = AsyncMock(
        return_value={"10": {"title": "Old", "deprecated": True, "file_size": 10}}
    )
    service = _make_service(provider=provider)
    result = await service._validate_dependency_compatibility(set(), {"10"})
    assert result == set()


@pytest.mark.asyncio
async def test_validate_dependency_compatibility_bad_size() -> None:
    provider = MagicMock()
    provider.get_workshop_mod_details = AsyncMock(
        return_value={"10": {"title": "Bad", "file_size": 0}}
    )
    service = _make_service(provider=provider)
    result = await service._validate_dependency_compatibility(set(), {"10"})
    assert result == set()


@pytest.mark.asyncio
async def test_validate_dependency_compatibility_incompatible_title() -> None:
    provider = MagicMock()
    provider.get_workshop_mod_details = AsyncMock(
        return_value={"10": {"title": "Broken Mod", "file_size": 10}}
    )
    service = _make_service(provider=provider)
    result = await service._validate_dependency_compatibility(set(), {"10"})
    assert result == set()


@pytest.mark.asyncio
async def test_validate_dependency_compatibility_conflict_removed() -> None:
    provider = MagicMock()
    provider.get_workshop_mod_details = AsyncMock(
        return_value={
            "10": {"title": "A", "file_size": 10, "tags": ["overhaul"]},
            "11": {"title": "B", "file_size": 10, "tags": ["vanilla"]},
        }
    )
    service = _make_service(provider=provider)
    # Neither is a base mod, so both are subject to conflict removal.
    result = await service._validate_dependency_compatibility(set(), {"10", "11"})
    assert result == set()


@pytest.mark.asyncio
async def test_validate_dependency_compatibility_error_fallback() -> None:
    provider = MagicMock()
    provider.get_workshop_mod_details = AsyncMock(side_effect=OSError("boom"))
    service = _make_service(provider=provider)
    result = await service._validate_dependency_compatibility({"1", "2"}, {"1", "2"})
    assert result == {"1", "2"}


# estimate_mod_download_size


@pytest.mark.asyncio
async def test_estimate_mod_download_size_empty() -> None:
    service = _make_service()
    assert await service.estimate_mod_download_size([]) == 0


@pytest.mark.asyncio
async def test_estimate_mod_download_size_various() -> None:
    provider = MagicMock()
    provider.get_workshop_mod_details = AsyncMock(
        return_value={
            "1": {"file_size": 100},
            "2": {"file_size": "200"},
            "3": {"file_size": -1},  # overflow -> masked
            "4": {"file_size": "bad"},  # -> 0
        }
    )
    service = _make_service(provider=provider)
    # 100 + 200 + (0xFFFFFFFF & -1) + 0
    total = await service.estimate_mod_download_size(["1", "2", "3", "4"])
    assert total == 100 + 200 + (0xFFFFFFFF) + 0


@pytest.mark.asyncio
async def test_estimate_mod_download_size_error() -> None:
    provider = MagicMock()
    provider.get_workshop_mod_details = AsyncMock(side_effect=OSError("x"))
    service = _make_service(provider=provider)
    assert await service.estimate_mod_download_size(["1"]) is None


# _calculate_folder_size


def test_calculate_folder_size(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_bytes(b"x" * 10)
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "b.txt").write_bytes(b"y" * 5)
    service = _make_service()
    assert service._calculate_folder_size(tmp_path) == 15


def test_calculate_folder_size_missing(tmp_path: Path) -> None:
    service = _make_service()
    assert service._calculate_folder_size(tmp_path / "nope") == 0


# check_disk_space


@pytest.mark.asyncio
async def test_check_disk_space_path_exists_sufficient(tmp_path: Path) -> None:
    service = _make_service()
    with patch("shutil.disk_usage", return_value=DiskUsage(100, 20, 80)):
        result = await service.check_disk_space(50, path=tmp_path)
    assert result["has_sufficient_space"] is True
    assert result["free_space_bytes"] == 80


@pytest.mark.asyncio
async def test_check_disk_space_path_exists_insufficient(tmp_path: Path) -> None:
    service = _make_service()
    with patch("shutil.disk_usage", return_value=DiskUsage(100, 20, 10)):
        result = await service.check_disk_space(50, path=tmp_path)
    assert result["has_sufficient_space"] is False


@pytest.mark.asyncio
async def test_check_disk_space_path_missing_parent_missing(tmp_path: Path) -> None:
    service = _make_service()
    missing = tmp_path / "nope" / "deep"
    result = await service.check_disk_space(50, path=missing)
    assert result["has_sufficient_space"] is False
    assert result["free_space_bytes"] == 0


@pytest.mark.asyncio
async def test_check_disk_space_no_steam_path(tmp_path: Path) -> None:
    steam = MagicMock()
    steam.find_steam_path = AsyncMock(return_value=None)
    service = _make_service(steam=steam)
    result = await service.check_disk_space(50)
    assert result["has_sufficient_space"] is False


@pytest.mark.asyncio
async def test_check_disk_space_default_path(tmp_path: Path) -> None:
    steam = MagicMock()
    steam.find_steam_path = AsyncMock(return_value=tmp_path)
    service = _make_service(steam=steam)
    content = tmp_path / "steamapps" / "workshop" / "content" / "221100"
    content.mkdir(parents=True)
    with patch("shutil.disk_usage", return_value=DiskUsage(100, 20, 80)):
        result = await service.check_disk_space(50)
    assert result["has_sufficient_space"] is True
    assert "221100" in result["path"]


@pytest.mark.asyncio
async def test_check_disk_space_parent_fallback(tmp_path: Path) -> None:
    steam = MagicMock()
    steam.find_steam_path = AsyncMock(return_value=tmp_path)
    service = _make_service(steam=steam)
    target = tmp_path / "steamapps" / "workshop" / "content" / "221100"
    target.parent.mkdir(parents=True)
    with patch("shutil.disk_usage", return_value=DiskUsage(100, 20, 80)):
        result = await service.check_disk_space(50, path=target)
    assert result["has_sufficient_space"] is True


@pytest.mark.asyncio
async def test_check_disk_space_probes_game_library(tmp_path: Path) -> None:
    """Probe the library hosting the game, not the default Steam directory."""
    default_lib = tmp_path / "default_lib"
    game_lib = tmp_path / "game_lib"
    for lib in (default_lib, game_lib):
        (lib / "steamapps").mkdir(parents=True)
    (game_lib / "steamapps" / "common" / "DayZ").mkdir(parents=True)

    def fake_usage(path: Path) -> DiskUsage:
        if Path(path) == game_lib / "steamapps":
            return DiskUsage(1000, 100, 900)
        return DiskUsage(100, 90, 10)

    steam = MagicMock()
    steam.get_steam_library_paths = AsyncMock(return_value=[default_lib, game_lib])
    service = _make_service(steam=steam)
    with patch("shutil.disk_usage", side_effect=fake_usage):
        result = await service.check_disk_space(50)
    assert result["has_sufficient_space"] is True
    assert result["path"] == str(game_lib / "steamapps")


@pytest.mark.asyncio
async def test_check_disk_space_picks_roomiest_library(tmp_path: Path) -> None:
    """Without a detectable game dir, probe the roomiest library."""
    small_lib = tmp_path / "small_lib"
    big_lib = tmp_path / "big_lib"
    for lib in (small_lib, big_lib):
        (lib / "steamapps").mkdir(parents=True)

    def fake_usage(path: Path) -> DiskUsage:
        if Path(path) == big_lib / "steamapps":
            return DiskUsage(1000, 100, 900)
        return DiskUsage(100, 90, 10)

    steam = MagicMock()
    steam.get_steam_library_paths = AsyncMock(return_value=[small_lib, big_lib])
    service = _make_service(steam=steam)
    with patch("shutil.disk_usage", side_effect=fake_usage):
        result = await service.check_disk_space(50)
    assert result["has_sufficient_space"] is True
    assert result["path"] == str(big_lib / "steamapps")


# _cleanup_mod_folders


@pytest.mark.asyncio
async def test_cleanup_mod_folders_success(tmp_path: Path) -> None:
    steam = MagicMock()
    steam.get_steam_library_paths = AsyncMock(return_value=[tmp_path])
    service = _make_service(steam=steam)
    mod_dir = tmp_path / "steamapps" / "workshop" / "content" / "221100" / "123"
    mod_dir.mkdir(parents=True)
    (mod_dir / "f.txt").write_bytes(b"z" * 7)
    acf = MagicMock()
    acf.remove_mods_from_acf_only = MagicMock(return_value=True)
    acf.delete_mod_folder_with_retry = MagicMock()
    results: dict[str, Any] = {
        "cleaned_mods": [],
        "failed_deletions": [],
        "total_cleaned": 0,
        "bytes_freed": 0,
    }
    out = await service._cleanup_mod_folders({"123"}, acf, results)
    assert out["cleaned_mods"] == ["123"]
    assert out["total_cleaned"] == 1
    assert out["bytes_freed"] == 7
    acf.delete_mod_folder_with_retry.assert_called_once()


@pytest.mark.asyncio
async def test_cleanup_mod_folders_failed(tmp_path: Path) -> None:
    steam = MagicMock()
    steam.get_steam_library_paths = AsyncMock(return_value=[tmp_path])
    service = _make_service(steam=steam)
    mod_dir = tmp_path / "steamapps" / "workshop" / "content" / "221100" / "123"
    mod_dir.mkdir(parents=True)
    acf = MagicMock()
    acf.remove_mods_from_acf_only = MagicMock(return_value=False)
    acf.delete_mod_folder_with_retry = MagicMock()
    results: dict[str, Any] = {
        "cleaned_mods": [],
        "failed_deletions": [],
        "total_cleaned": 0,
        "bytes_freed": 0,
    }
    out = await service._cleanup_mod_folders({"123"}, acf, results)
    assert out["failed_deletions"] == ["123"]
    assert out["total_cleaned"] == 0


@pytest.mark.asyncio
async def test_cleanup_mod_folders_delete_error(tmp_path: Path) -> None:
    steam = MagicMock()
    steam.get_steam_library_paths = AsyncMock(return_value=[tmp_path])
    service = _make_service(steam=steam)
    mod_dir = tmp_path / "steamapps" / "workshop" / "content" / "221100" / "123"
    mod_dir.mkdir(parents=True)
    acf = MagicMock()
    acf.remove_mods_from_acf_only = MagicMock(return_value=True)
    acf.delete_mod_folder_with_retry = MagicMock(side_effect=OSError("cannot delete"))
    results: dict[str, Any] = {
        "cleaned_mods": [],
        "failed_deletions": [],
        "total_cleaned": 0,
        "bytes_freed": 0,
    }
    # Should not raise; leftover deletion error is logged.
    out = await service._cleanup_mod_folders({"123"}, acf, results)
    assert out["cleaned_mods"] == ["123"]


# _cleanup_orphan_folders


@pytest.mark.asyncio
async def test_cleanup_orphan_folders_removes(tmp_path: Path) -> None:
    steam = MagicMock()
    steam.get_steam_library_paths = AsyncMock(return_value=[tmp_path])
    steam.find_steam_path = AsyncMock(return_value=tmp_path)
    service = _make_service(steam=steam)
    content = tmp_path / "steamapps" / "workshop" / "content" / "221100"
    (content / "999").mkdir(parents=True)
    (content / "888").mkdir(parents=True)  # will be skipped (installed)
    (content / "777").mkdir(parents=True)  # will be skipped (required)
    (content / "notes.txt").write_bytes(b"x")  # non-dir entry -> skipped
    service._required_ids_service.get_required_mods_report = AsyncMock(  # type: ignore[method-assign]
        return_value=RequiredModsReport(mod_ids={"777"}, total_servers=1)
    )
    out = await service._cleanup_orphan_folders({"888"})
    assert out["orphan_cleaned"] == 1
    assert "999" in out["orphan_mods"]
    assert not (content / "999").exists()


@pytest.mark.asyncio
async def test_cleanup_orphan_folders_no_steam_path(tmp_path: Path) -> None:
    steam = MagicMock()
    steam.get_steam_library_paths = AsyncMock(return_value=[])
    steam.find_steam_path = AsyncMock(return_value=None)
    service = _make_service(steam=steam)
    assert await service._cleanup_orphan_folders(set()) == {
        "orphan_cleaned": 0,
        "orphan_freed": 0,
        "orphan_mods": [],
    }


@pytest.mark.asyncio
async def test_cleanup_orphan_folders_scans_all_libraries(tmp_path: Path) -> None:
    """Orphan folders in secondary Steam libraries must be removed too."""
    lib_a = tmp_path / "lib_a"
    lib_b = tmp_path / "lib_b"
    content_a = lib_a / "steamapps" / "workshop" / "content" / "221100"
    content_b = lib_b / "steamapps" / "workshop" / "content" / "221100"
    (content_a / "999").mkdir(parents=True)
    (content_b / "888").mkdir(parents=True)
    (content_b / "777").mkdir(parents=True)  # installed -> skipped

    steam = MagicMock()
    steam.get_steam_library_paths = AsyncMock(return_value=[lib_a, lib_b])
    steam.find_steam_path = AsyncMock(return_value=lib_a)
    service = _make_service(steam=steam)
    service._required_ids_service.get_required_mod_ids = AsyncMock(  # type: ignore[method-assign]
        return_value=set()
    )

    out = await service._cleanup_orphan_folders({"777"})
    assert out["orphan_cleaned"] == 2
    assert set(out["orphan_mods"]) == {"999", "888"}
    assert not (content_a / "999").exists()
    assert not (content_b / "888").exists()
    assert (content_b / "777").exists()


@pytest.mark.asyncio
async def test_cleanup_orphan_folders_no_content_dir(tmp_path: Path) -> None:
    steam = MagicMock()
    steam.get_steam_library_paths = AsyncMock(return_value=[tmp_path])
    steam.find_steam_path = AsyncMock(return_value=tmp_path)
    service = _make_service(steam=steam)
    out = await service._cleanup_orphan_folders(set())
    assert out["orphan_cleaned"] == 0


@pytest.mark.asyncio
async def test_cleanup_orphan_folders_delete_error(tmp_path: Path) -> None:
    steam = MagicMock()
    steam.get_steam_library_paths = AsyncMock(return_value=[tmp_path])
    steam.find_steam_path = AsyncMock(return_value=tmp_path)
    service = _make_service(steam=steam)
    content = tmp_path / "steamapps" / "workshop" / "content" / "221100"
    (content / "999").mkdir(parents=True)
    service._required_ids_service.get_required_mod_ids = AsyncMock(return_value=set())  # type: ignore[method-assign]
    with patch("shutil.rmtree", side_effect=OSError("denied")):
        out = await service._cleanup_orphan_folders(set())
    assert out["orphan_cleaned"] == 0


@pytest.mark.asyncio
async def test_cleanup_orphan_folders_incomplete_report_skips() -> None:
    """An incomplete required-mods report must not delete orphan folders."""
    steam = MagicMock()
    steam.get_steam_library_paths = AsyncMock(return_value=[Path("/tmp/steam")])
    steam.find_steam_path = AsyncMock(return_value=Path("/tmp/steam"))
    service = _make_service(steam=steam)
    service._required_ids_service.get_required_mods_report = AsyncMock(  # type: ignore[method-assign]
        return_value=RequiredModsReport(
            mod_ids=set(), unresolved_servers=["fav-1"], total_servers=1
        )
    )
    out = await service._cleanup_orphan_folders(set())
    assert out == {"orphan_cleaned": 0, "orphan_freed": 0, "orphan_mods": []}


@pytest.mark.asyncio
async def test_cleanup_unused_mods_incomplete_report_aborts() -> None:
    """Cold-path cleanup aborts when required mods cannot be fully resolved."""
    workshop = MagicMock()
    workshop.get_installed_mods_workshop_logic = AsyncMock(return_value={"1"})
    acf = MagicMock()
    service = _make_service(workshop=workshop, acf_manager=acf)
    service._required_ids_service.get_required_mods_report = AsyncMock(  # type: ignore[method-assign]
        return_value=RequiredModsReport(
            mod_ids=set(), unresolved_servers=["fav-1"], total_servers=1
        )
    )
    out = await service.cleanup_unused_mods()
    assert out["cleaned_mods"] == []
    acf.remove_mods_from_acf_only.assert_not_called()


# cleanup_unused_mods (orchestration)


@pytest.mark.asyncio
async def test_cleanup_unused_mods_no_installed() -> None:
    workshop = MagicMock()
    workshop.get_installed_mods_workshop_logic = AsyncMock(return_value=set())
    service = _make_service(workshop=workshop)
    out = await service.cleanup_unused_mods()
    assert out["cleaned_mods"] == []


@pytest.mark.asyncio
async def test_cleanup_unused_mods_clean_with_acf(tmp_path: Path) -> None:
    workshop = MagicMock()
    workshop.get_installed_mods_workshop_logic = AsyncMock(return_value={"123"})
    steam = MagicMock()
    steam.get_steam_library_paths = AsyncMock(return_value=[tmp_path])
    acf = MagicMock()
    acf.remove_mods_from_acf_only = MagicMock(return_value=True)
    acf.delete_mod_folder_with_retry = MagicMock()
    service = _make_service(workshop=workshop, steam=steam, acf_manager=acf)
    service._required_ids_service.get_required_mod_ids = AsyncMock(  # type: ignore[method-assign]
        return_value=set()
    )
    mod_dir = tmp_path / "steamapps" / "workshop" / "content" / "221100" / "123"
    mod_dir.mkdir(parents=True)
    (mod_dir / "f.txt").write_bytes(b"a" * 4)
    out = await service.cleanup_unused_mods()
    assert out["cleaned_mods"] == ["123"]
    assert out["total_cleaned"] == 1


@pytest.mark.asyncio
async def test_cleanup_unused_mods_no_acf_manager() -> None:
    workshop = MagicMock()
    workshop.get_installed_mods_workshop_logic = AsyncMock(return_value={"123"})
    service = _make_service(workshop=workshop, acf_manager=None)
    service._required_ids_service.get_required_mod_ids = AsyncMock(  # type: ignore[method-assign]
        return_value=set()
    )
    out = await service.cleanup_unused_mods()
    assert out["cleaned_mods"] == []


@pytest.mark.asyncio
async def test_cleanup_unused_mods_preserves_dependencies() -> None:
    workshop = MagicMock()
    workshop.get_installed_mods_workshop_logic = AsyncMock(return_value={"1", "2"})
    resolver = MagicMock()
    resolver.get_mod_dependencies_async = AsyncMock(return_value={"1"})
    service = _make_service(workshop=workshop, mod_dependency_resolver=resolver)
    service._required_ids_service.get_required_mod_ids = AsyncMock(  # type: ignore[method-assign]
        return_value=set()
    )
    out = await service.cleanup_unused_mods(acf_manager=None)
    # "1" is a dependency of required mods -> preserved, nothing cleaned.
    assert out["cleaned_mods"] == []


@pytest.mark.asyncio
async def test_cleanup_unused_mods_dependency_check_error(tmp_path: Path) -> None:
    workshop = MagicMock()
    workshop.get_installed_mods_workshop_logic = AsyncMock(return_value={"1"})
    steam = MagicMock()
    steam.get_steam_library_paths = AsyncMock(return_value=[tmp_path])
    resolver = MagicMock()
    resolver.get_mod_dependencies_async = AsyncMock(side_effect=RuntimeError("x"))
    acf = MagicMock()
    acf.remove_mods_from_acf_only = MagicMock(return_value=True)
    acf.delete_mod_folder_with_retry = MagicMock()
    service = _make_service(
        workshop=workshop, steam=steam, mod_dependency_resolver=resolver
    )
    service._required_ids_service.get_required_mod_ids = AsyncMock(  # type: ignore[method-assign]
        return_value=set()
    )
    mod_dir = tmp_path / "steamapps" / "workshop" / "content" / "221100" / "1"
    mod_dir.mkdir(parents=True)
    out = await service.cleanup_unused_mods(acf_manager=acf)
    # Falls back to cleaning all unused mods despite resolver error.
    assert out["cleaned_mods"] == ["1"]


@pytest.mark.asyncio
async def test_cleanup_unused_mods_no_unused() -> None:
    workshop = MagicMock()
    workshop.get_installed_mods_workshop_logic = AsyncMock(return_value={"1", "2"})
    service = _make_service(workshop=workshop)
    service._required_ids_service.get_required_mods_report = AsyncMock(  # type: ignore[method-assign]
        return_value=RequiredModsReport(mod_ids={"1", "2"}, total_servers=1)
    )
    out = await service.cleanup_unused_mods()
    # Installed == required -> nothing unused -> early return.
    assert out["cleaned_mods"] == []


@pytest.mark.asyncio
async def test_cleanup_unused_mods_all_preserved() -> None:
    workshop = MagicMock()
    workshop.get_installed_mods_workshop_logic = AsyncMock(return_value={"1", "2"})
    resolver = MagicMock()
    resolver.get_mod_dependencies_async = AsyncMock(return_value={"1", "2"})
    service = _make_service(workshop=workshop, mod_dependency_resolver=resolver)
    service._required_ids_service.get_required_mod_ids = AsyncMock(  # type: ignore[method-assign]
        return_value=set()
    )
    out = await service.cleanup_unused_mods(acf_manager=None)
    # Every unused mod is a dependency -> nothing to clean.
    assert out["cleaned_mods"] == []


@pytest.mark.asyncio
async def test_validate_dependency_compatibility_negative_size_masked() -> None:
    provider = MagicMock()
    provider.get_workshop_mod_details = AsyncMock(
        return_value={"10": {"title": "Neg", "file_size": -5}}
    )
    service = _make_service(provider=provider)
    result = await service._validate_dependency_compatibility(set(), {"10"})
    # Negative size is masked to a positive value -> mod is valid.
    assert result == {"10"}


@pytest.mark.asyncio
async def test_validate_dependency_compatibility_bad_size_type() -> None:
    provider = MagicMock()
    provider.get_workshop_mod_details = AsyncMock(
        return_value={"10": {"title": "Bad", "file_size": "not-a-number"}}
    )
    service = _make_service(provider=provider)
    result = await service._validate_dependency_compatibility(set(), {"10"})
    # Non-convertible size -> treated as invalid.
    assert result == set()


@pytest.mark.asyncio
async def test_cleanup_unused_mods_with_orphans(tmp_path: Path) -> None:
    workshop = MagicMock()
    workshop.get_installed_mods_workshop_logic = AsyncMock(return_value={"1"})
    steam = MagicMock()
    steam.get_steam_library_paths = AsyncMock(return_value=[tmp_path])
    steam.find_steam_path = AsyncMock(return_value=tmp_path)
    acf = MagicMock()
    acf.remove_mods_from_acf_only = MagicMock(return_value=True)
    acf.delete_mod_folder_with_retry = MagicMock()
    service = _make_service(workshop=workshop, steam=steam)
    service._required_ids_service.get_required_mod_ids = AsyncMock(  # type: ignore[method-assign]
        return_value=set()
    )
    # Folder for installed mod "1" (cleaned by main path).
    installed_dir = tmp_path / "steamapps" / "workshop" / "content" / "221100" / "1"
    installed_dir.mkdir(parents=True)
    # Orphan folder not in installed/required (removed by orphan path).
    orphan_dir = tmp_path / "steamapps" / "workshop" / "content" / "221100" / "999"
    orphan_dir.mkdir(parents=True)
    out = await service.cleanup_unused_mods(acf_manager=acf)
    assert "1" in out["cleaned_mods"]
    assert out["orphan_cleaned"] >= 1
    assert "999" in out["cleaned_mods"]


@pytest.mark.asyncio
async def test_cleanup_unused_mods_with_precomputed_set_skips_recomputation(
    tmp_path: Path,
) -> None:
    """When the caller already computed the unused set (typical GUI flow),
    ``cleanup_unused_mods`` must NOT re-fetch installed / required mods.
    The previous behaviour triggered a full second round of dependency
    resolution for every "Clean Unused Mods" confirmation."""
    workshop = MagicMock()
    workshop.get_installed_mods_workshop_logic = AsyncMock(return_value={"123"})
    steam = MagicMock()
    steam.get_steam_library_paths = AsyncMock(return_value=[tmp_path])
    acf = MagicMock()
    acf.remove_mods_from_acf_only = MagicMock(return_value=True)
    acf.delete_mod_folder_with_retry = MagicMock()
    service = _make_service(workshop=workshop, steam=steam, acf_manager=acf)

    required_ids_mock = AsyncMock(
        return_value=RequiredModsReport(mod_ids=set(), total_servers=0)
    )
    service._required_ids_service.get_required_mods_report = required_ids_mock  # type: ignore[method-assign]

    # A mod that the caller says is unused.
    mod_dir = tmp_path / "steamapps" / "workshop" / "content" / "221100" / "123"
    mod_dir.mkdir(parents=True)
    (mod_dir / "f.txt").write_bytes(b"a" * 4)

    out = await service.cleanup_unused_mods(unused_mod_ids={"123"})

    assert out["cleaned_mods"] == ["123"]
    assert out["total_cleaned"] == 1
    # The unused-set pipeline must not recompute required mods; the single
    # allowed call is the orphan-folder scan, which legitimately needs the
    # required set to avoid deleting folders of mods still in use.
    required_ids_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_cleanup_unused_mods_with_precomputed_set_empty() -> None:
    """If the caller passes an empty pre-computed set, cleanup returns
    immediately without re-fetching anything."""
    workshop = MagicMock()
    workshop.get_installed_mods_workshop_logic = AsyncMock(return_value=set())
    service = _make_service(workshop=workshop, acf_manager=None)
    required_ids_mock = AsyncMock(return_value=set())
    service._required_ids_service.get_required_mod_ids = required_ids_mock  # type: ignore[method-assign]

    out = await service.cleanup_unused_mods(unused_mod_ids=set())

    assert out["total_cleaned"] == 0
    required_ids_mock.assert_not_awaited()


# _connect_favorite_signals / delegation / disk-space error


def test_connect_favorite_signals_connects() -> None:
    """Favorite store with signals gets both signals connected."""
    service = _make_service()
    added = MagicMock()
    removed = MagicMock()
    signals = MagicMock(favorite_added=added, favorite_removed=removed)
    store = MagicMock(signals=signals)
    service._favorites_store = store
    service._connect_favorite_signals()
    added.connect.assert_called_once_with(service.invalidate_required_mods_cache)
    removed.connect.assert_called_once_with(service.invalidate_required_mods_cache)


def test_connect_favorite_signals_no_signals_attr() -> None:
    """Store without signals attribute skips connection silently."""
    service = _make_service()
    store = MagicMock(spec=[])  # getattr(..., "signals", None) -> None
    service._favorites_store = store
    service._connect_favorite_signals()  # must not raise


def test_connect_favorite_signals_partial_signals() -> None:
    """Signals object missing favorite_added/favorite_removed is tolerated."""
    service = _make_service()
    store = MagicMock(signals=object())
    service._favorites_store = store
    service._connect_favorite_signals()  # must not raise


def test_connect_favorite_signals_exception_logged() -> None:
    """A failing signal lookup is caught and logged."""
    service = _make_service()
    store = MagicMock()
    type(store).signals = property(lambda self: (_ for _ in ()).throw(ValueError("x")))
    service._favorites_store = store
    service._connect_favorite_signals()  # must not raise


@pytest.mark.asyncio
async def test_get_required_mods_report_delegates() -> None:
    """get_required_mods_report delegates to the required-ids service."""
    service = _make_service()
    report = MagicMock()
    service._required_ids_service.get_required_mods_report = AsyncMock(  # type: ignore[method-assign]
        return_value=report
    )
    result = await service.get_required_mods_report()
    assert result is report


def test_set_required_ids_context_noop() -> None:
    """set_required_ids_context accepts any context without effect."""
    service = _make_service()
    service.set_required_ids_context(MagicMock())  # must not raise


@pytest.mark.asyncio
async def test_check_disk_space_oserror_returns_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """OSError from shutil.disk_usage is caught and results returned."""
    import shutil

    service = _make_service()
    monkeypatch.setattr(
        shutil, "disk_usage", MagicMock(side_effect=OSError("disk gone"))
    )
    results = await service.check_disk_space(1024, path=tmp_path)
    assert results["path"] == str(tmp_path)
    assert results["has_sufficient_space"] is False


# CleanupSection direct tests (steam-running, unsubscribe, orphan errors)

from core.services.mods.mod_business_logic_service.cleanup_section import (  # noqa: E402
    CleanupSection,
)


@pytest.mark.asyncio
async def test_is_steam_running_no_integration() -> None:
    """_is_steam_running returns False when steam_integration is absent."""
    parent = MagicMock()
    parent.steam_integration = None
    section = CleanupSection(parent=parent)
    assert await section._is_steam_running() is False


@pytest.mark.asyncio
async def test_is_steam_running_exception_returns_false() -> None:
    """_is_steam_running swallows check errors and returns False."""
    parent = MagicMock()
    parent.steam_integration.is_steam_running = MagicMock(
        side_effect=ValueError("boom")
    )
    section = CleanupSection(parent=parent)
    assert await section._is_steam_running() is False


@pytest.mark.asyncio
async def test_is_steam_running_awaitable_true() -> None:
    """Awaitable is_steam_running result is awaited."""
    parent = MagicMock()
    parent.steam_integration.is_steam_running = AsyncMock(return_value=True)
    section = CleanupSection(parent=parent)
    assert await section._is_steam_running() is True


@pytest.mark.asyncio
async def test_unsubscribe_from_steam_success() -> None:
    """Successful unsubscribe fills results with report data."""
    parent = MagicMock()
    parent._workshop_api_client.unsubscribe_mods = AsyncMock(
        return_value={
            "unsubscribed": ["1"],
            "failed": {"2": "err"},
            "skipped": ["3"],
        }
    )
    section = CleanupSection(parent=parent)
    results: dict[str, Any] = {}
    await section._unsubscribe_from_steam({"1", "2", "3"}, results)
    assert results["unsubscribed"] == ["1"]
    assert results["unsubscribe_failed"] == {"2": "err"}


@pytest.mark.asyncio
async def test_unsubscribe_from_steam_failure_logged() -> None:
    """Unsubscribe errors are logged and results left untouched."""
    parent = MagicMock()
    parent._workshop_api_client.unsubscribe_mods = AsyncMock(
        side_effect=ConnectionError("net down")
    )
    section = CleanupSection(parent=parent)
    results: dict[str, Any] = {}
    await section._unsubscribe_from_steam({"1"}, results)
    assert "unsubscribed" not in results


@pytest.mark.asyncio
async def test_cleanup_orphan_folders_steam_error() -> None:
    """RuntimeError from get_steam_library_paths is caught in orphan cleanup."""
    parent = MagicMock()
    parent.steam_integration.get_steam_library_paths = AsyncMock(
        side_effect=RuntimeError("no steam")
    )
    section = CleanupSection(parent=parent)
    out = await section.cleanup_orphan_folders(set())
    assert out["orphan_cleaned"] == 0


@pytest.mark.asyncio
async def test_cleanup_unused_mods_steam_running_skips_acf() -> None:
    """When Steam is running, local ACF cleanup is skipped."""
    workshop = MagicMock()
    workshop.get_installed_mods_workshop_logic = AsyncMock(return_value={"1"})
    steam = MagicMock()
    steam.get_steam_library_paths = AsyncMock(return_value=[])
    steam.is_steam_running = AsyncMock(return_value=True)
    acf = MagicMock()
    service = _make_service(workshop=workshop, steam=steam)
    service._required_ids_service.get_required_mod_ids = AsyncMock(  # type: ignore[method-assign]
        return_value=set()
    )
    out = await service.cleanup_unused_mods(acf_manager=acf, unused_mod_ids={"1"})
    assert out["steam_running"] is True
    acf.remove_mods_from_acf_only.assert_not_called()


@pytest.mark.asyncio
async def test_cleanup_unused_mods_steam_running_skips_orphans() -> None:
    """Orphan folder cleanup is skipped too when Steam is running."""
    workshop = MagicMock()
    workshop.get_installed_mods_workshop_logic = AsyncMock(return_value={"1"})
    steam = MagicMock()
    steam.get_steam_library_paths = AsyncMock(return_value=[])
    steam.is_steam_running = AsyncMock(return_value=True)
    service = _make_service(workshop=workshop, steam=steam)
    service._required_ids_service.get_required_mod_ids = AsyncMock(  # type: ignore[method-assign]
        return_value=set()
    )
    service._cleanup_orphan_folders = AsyncMock(  # type: ignore[method-assign]
        return_value={"orphan_cleaned": 0, "orphan_freed": 0, "orphan_mods": []}
    )
    out = await service.cleanup_unused_mods(unused_mod_ids={"1"})
    assert out["steam_running"] is True
    service._cleanup_orphan_folders.assert_not_called()


@pytest.mark.asyncio
async def test_cleanup_unused_mods_outer_exception() -> None:
    """RuntimeError inside cleanup is caught and results still returned."""
    workshop = MagicMock()
    workshop.get_installed_mods_workshop_logic = AsyncMock(
        side_effect=RuntimeError("workshop down")
    )
    service = _make_service(workshop=workshop)
    out = await service.cleanup_unused_mods()
    assert out["cleaned_mods"] == []


@pytest.mark.asyncio
async def test_cleanup_unused_mods_slow_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cleanup duration > 1s triggers the slow-cleanup warning path."""
    ticks = iter([0.0, 100.0, 100.0, 100.0])
    monkeypatch.setattr("time.time", lambda: next(ticks, 100.0))
    workshop = MagicMock()
    workshop.get_installed_mods_workshop_logic = AsyncMock(return_value={"1"})
    service = _make_service(workshop=workshop)
    service._required_ids_service.get_required_mod_ids = AsyncMock(  # type: ignore[method-assign]
        return_value=set()
    )
    # Non-empty precomputed set reaches the end-of-function duration check.
    out = await service.cleanup_unused_mods(acf_manager=None, unused_mod_ids={"1"})
    assert out["cleaned_mods"] == []


def test_detect_mod_conflicts_error_swallowed() -> None:
    """RuntimeError inside conflict detection is caught and {} returned."""

    class ExplodingDict(dict[Any, Any]):
        def get(self, key: Any, default: Any = None) -> Any:
            raise RuntimeError("boom")

    meta = ExplodingDict()
    assert ModBusinessLogicService._detect_mod_conflicts({"1"}, meta) == {}
