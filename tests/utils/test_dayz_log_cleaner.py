"""Unit tests for the DayZ log cleanup utility."""

from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from core.utils import dayz_log_cleaner
from core.utils.dayz_log_cleaner import (
    delete_dayz_log_files,
    find_dayz_logs_directories,
)


class FakePreferences:
    """Minimal preferences stub returning a fixed value."""

    def __init__(self, value: bool = True, extra: dict[str, Any] | None = None) -> None:
        self._value = value
        self._extra = extra or {}

    def get(self, key: str, default: Any = None) -> Any:
        if key == "CLEAN_DAYZ_LOGS_ON_LAUNCH":
            return self._value
        return self._extra.get(key, default)


class FakeSteamService:
    """Minimal Steam service stub returning configured library paths."""

    def __init__(self, paths: list[Path]) -> None:
        self._paths = paths
        self.get_steam_library_paths = AsyncMock(return_value=paths)


def _make_logs_dir(base: Path) -> Path:
    logs = (
        base
        / "steamapps"
        / "compatdata"
        / "221100"
        / "pfx"
        / "drive_c"
        / "users"
        / "steamuser"
        / "AppData"
        / "Local"
        / "DayZ"
    )
    logs.mkdir(parents=True)
    return logs


def test_find_dayz_logs_directories_returns_existing(tmp_path: Path) -> None:
    logs = _make_logs_dir(tmp_path)
    result = find_dayz_logs_directories([tmp_path])
    assert result == [logs]


def test_find_dayz_logs_directories_custom_app_id(tmp_path: Path) -> None:
    """A custom AppID targets compatdata/<app_id>, not the DayZ default."""
    logs = (
        tmp_path
        / "steamapps"
        / "compatdata"
        / "999999"
        / "pfx"
        / "drive_c"
        / "users"
        / "steamuser"
        / "AppData"
        / "Local"
        / "DayZ"
    )
    logs.mkdir(parents=True)
    result = find_dayz_logs_directories([tmp_path], app_id="999999")
    assert result == [logs]


def test_find_dayz_logs_directories_skips_missing(tmp_path: Path) -> None:
    other = tmp_path / "empty"
    result = find_dayz_logs_directories([tmp_path, other])
    assert result == []


def test_delete_dayz_log_files_removes_targets(tmp_path: Path) -> None:
    logs = _make_logs_dir(tmp_path)
    (logs / "crash_01.rpt").write_text("rpt")
    (logs / "dump_01.mdmp").write_text("mdmp")
    (logs / "session.log").write_text("log")
    (logs / "keep.txt").write_text("keep")

    deleted = delete_dayz_log_files(logs)

    assert deleted == 3
    assert not (logs / "crash_01.rpt").exists()
    assert not (logs / "dump_01.mdmp").exists()
    assert not (logs / "session.log").exists()
    assert (logs / "keep.txt").exists()


def test_delete_dayz_log_files_case_insensitive(tmp_path: Path) -> None:
    logs = _make_logs_dir(tmp_path)
    (logs / "crash.RPT").write_text("rpt")

    deleted = delete_dayz_log_files(logs)

    assert deleted == 1
    assert not (logs / "crash.RPT").exists()


def test_delete_dayz_log_files_ignores_tagged_suffix(tmp_path: Path) -> None:
    logs = _make_logs_dir(tmp_path)
    (logs / "DayZ_x64_2026-08-16_20-10-45.RPT:enf_25").write_text("rpt")
    (logs / "DayZ_x64_2026-08-16_20-10-45.mdmp:enf_25").write_text("mdmp")

    deleted = delete_dayz_log_files(logs)

    assert deleted == 2
    assert not (logs / "DayZ_x64_2026-08-16_20-10-45.RPT:enf_25").exists()
    assert not (logs / "DayZ_x64_2026-08-16_20-10-45.mdmp:enf_25").exists()


@pytest.mark.asyncio
async def test_clean_dayz_logs_on_launch_disabled(tmp_path: Path) -> None:
    logs = _make_logs_dir(tmp_path)
    (logs / "a.rpt").write_text("rpt")
    steam = FakeSteamService([tmp_path])
    prefs = FakePreferences(value=False)

    deleted = await dayz_log_cleaner.clean_dayz_logs_on_launch(steam, prefs)

    assert deleted == 0
    assert (logs / "a.rpt").exists()
    steam.get_steam_library_paths.assert_not_called()


@pytest.mark.asyncio
async def test_clean_dayz_logs_on_launch_enabled(tmp_path: Path) -> None:
    logs = _make_logs_dir(tmp_path)
    (logs / "a.rpt").write_text("rpt")
    (logs / "b.mdmp").write_text("mdmp")
    steam = FakeSteamService([tmp_path])
    prefs = FakePreferences(value=True)

    deleted = await dayz_log_cleaner.clean_dayz_logs_on_launch(steam, prefs)

    assert deleted == 2
    assert not (logs / "a.rpt").exists()
    assert not (logs / "b.mdmp").exists()


@pytest.mark.asyncio
async def test_clean_dayz_logs_on_launch_handles_library_error(
    tmp_path: Path,
) -> None:
    steam = FakeSteamService([])
    steam.get_steam_library_paths.side_effect = RuntimeError("boom")
    prefs = FakePreferences(value=True)

    deleted = await dayz_log_cleaner.clean_dayz_logs_on_launch(steam, prefs)

    assert deleted == 0


def test_find_dayz_logs_directories_windows_localappdata(
    tmp_path: Path,
) -> None:
    """On Windows, %LOCALAPPDATA%\\DayZ is also a candidate."""
    from types import SimpleNamespace
    from unittest.mock import patch

    fake_os = SimpleNamespace(name="nt", environ={"LOCALAPPDATA": str(tmp_path)})
    # Patch the module-level ``os`` reference only; create the expected dir.
    (tmp_path / "DayZ").mkdir()
    with patch.object(dayz_log_cleaner, "os", fake_os):
        result = find_dayz_logs_directories([])
    assert result == [tmp_path / "DayZ"]


def test_delete_dayz_log_files_non_directory_returns_zero(
    tmp_path: Path,
) -> None:
    """Passing a regular file yields 0 via the iterdir OSError path."""
    f = tmp_path / "not_a_dir.txt"
    f.write_text("x")
    assert delete_dayz_log_files(f) == 0


def test_delete_dayz_log_files_skips_subdirectories(tmp_path: Path) -> None:
    logs = _make_logs_dir(tmp_path)
    (logs / "subdir.rpt").mkdir()
    (logs / "real.rpt").write_text("rpt")
    assert delete_dayz_log_files(logs) == 1
    assert (logs / "subdir.rpt").is_dir()


def test_delete_dayz_log_files_unlink_error_logged(
    tmp_path: Path,
) -> None:
    """OSError during unlink is logged and counted as not deleted."""
    from unittest.mock import patch

    logs = _make_logs_dir(tmp_path)
    (logs / "crash.rpt").write_text("rpt")
    with patch.object(Path, "unlink", side_effect=OSError("denied")):
        assert delete_dayz_log_files(logs) == 0
    assert (logs / "crash.rpt").exists()


@pytest.mark.asyncio
async def test_clean_dayz_logs_on_launch_no_logs_dir(
    tmp_path: Path,
) -> None:
    """Enabled but no DayZ directory found -> returns 0."""
    steam = FakeSteamService([tmp_path / "nowhere"])
    total = await dayz_log_cleaner.clean_dayz_logs_on_launch(
        steam, FakePreferences(True)
    )
    assert total == 0


@pytest.mark.asyncio
async def test_clean_dayz_logs_on_launch_custom_app_id(tmp_path: Path) -> None:
    """With the experimental AppID enabled, cleanup targets the custom
    compatdata folder instead of the DayZ default."""
    custom_logs = (
        tmp_path
        / "steamapps"
        / "compatdata"
        / "999999"
        / "pfx"
        / "drive_c"
        / "users"
        / "steamuser"
        / "AppData"
        / "Local"
        / "DayZ"
    )
    custom_logs.mkdir(parents=True)
    (custom_logs / "a.rpt").write_text("rpt")
    dayz_logs = _make_logs_dir(tmp_path)
    (dayz_logs / "b.rpt").write_text("rpt")

    steam = FakeSteamService([tmp_path])
    prefs = FakePreferences(
        value=True,
        extra={
            "game_app_id_editable": True,
            # Custom AppID is stored under the default AppID key itself
            # (see mod_settings_page / get_game_app_id convention).
            "221100": "999999",
        },
    )

    deleted = await dayz_log_cleaner.clean_dayz_logs_on_launch(steam, prefs)

    assert deleted == 1
    assert not (custom_logs / "a.rpt").exists()
    assert (dayz_logs / "b.rpt").exists()


@pytest.mark.asyncio
async def test_clean_dayz_logs_on_launch_counts_deleted(
    tmp_path: Path,
) -> None:
    """Files deleted across directories are summed."""
    logs = _make_logs_dir(tmp_path)
    (logs / "a.rpt").write_text("rpt")
    (logs / "b.mdmp").write_text("mdmp")
    steam = FakeSteamService([tmp_path])
    total = await dayz_log_cleaner.clean_dayz_logs_on_launch(
        steam, FakePreferences(True)
    )
    assert total == 2
