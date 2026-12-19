"""Unit tests for SteamIntegrationService (pure/static logic, no Steam runtime)."""

import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, PropertyMock

import pytest

from core.constants.env_vars import GDK_BACKEND, QT_QPA_PLATFORM, SDL_VIDEODRIVER
from core.interfaces.infrastructure_interfaces import (
    IPathAutoDetector,
    IPreferencesController,
)
from core.interfaces.steam_interfaces import ISteamExecutableFinder
from core.services.steam.steam_integration_service import SteamIntegrationService


class FakePrefs(IPreferencesController):
    """In-memory IPreferencesController stub."""

    def __init__(self, data: dict[str, Any] | None = None) -> None:
        self._d: dict[str, Any] = data or {}

    @property
    def config_saved(self) -> Any:
        return None

    def get(self, key: str, default: Any = None) -> Any:
        return self._d.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._d[key] = value

    def save_config(self) -> bool:
        pass

        return True

    def get_config(self) -> dict[str, Any]:
        return self._d

    def is_first_run(self) -> bool:
        return False

    def mark_first_run_shown(self) -> None:
        pass


class FakeSteamFinder(ISteamExecutableFinder):
    """In-memory ISteamExecutableFinder stub."""

    async def find_steam_executable(self) -> str | None:
        return None

    async def is_steam_running(self) -> bool:
        return False

    async def is_steam_connected(self) -> bool:
        return False

    async def shutdown(self) -> None:
        pass


class FakePathDetector(IPathAutoDetector):
    """In-memory IPathAutoDetector stub."""

    @property
    def case_sensitive(self) -> bool:
        return False

    def find_steam_path(self) -> Path | None:
        return None

    def find_dayz_path(self, steam_path: Path | None = None) -> Path | None:
        return None

    def invalidate_cache(self) -> None:
        pass


class ConfigurableSteamFinder(ISteamExecutableFinder):
    """Configurable ISteamExecutableFinder stub for testing."""

    def __init__(
        self,
        executable: str | None = None,
        running: bool = False,
        connected: bool = False,
    ) -> None:
        self._executable = executable
        self._running = running
        self._connected = connected
        self.shutdown_called: bool = False

    async def find_steam_executable(self) -> str | None:
        return self._executable

    async def is_steam_running(self) -> bool:
        return self._running

    async def is_steam_connected(self) -> bool:
        return self._connected

    async def shutdown(self) -> None:
        self.shutdown_called = True


class ConfigurablePathDetector(IPathAutoDetector):
    """Configurable IPathAutoDetector stub for testing."""

    def __init__(
        self,
        steam_path: Path | None = None,
        dayz_path: Path | None = None,
    ) -> None:
        self._steam_path = steam_path
        self._dayz_path = dayz_path
        self.find_steam_path_called: bool = False
        self.find_dayz_path_called: bool = False

    @property
    def case_sensitive(self) -> bool:
        return False

    def find_steam_path(self) -> Path | None:
        self.find_steam_path_called = True
        return self._steam_path

    def find_dayz_path(self, steam_path: Path | None = None) -> Path | None:
        self.find_dayz_path_called = True
        return self._dayz_path

    def invalidate_cache(self) -> None:
        pass


def _service(
    prefs_data: dict[str, Any] | None = None,
    steam_exe: str | None = None,
    steam_path: Path | None = None,
    dayz_path: Path | None = None,
) -> SteamIntegrationService:
    return SteamIntegrationService(
        ConfigurableSteamFinder(steam_exe),
        FakePrefs(prefs_data),
        ConfigurablePathDetector(steam_path, dayz_path),
    )


def _write_vdf(vdf_path: Path, library_dirs: list[str]) -> None:
    """Write a libraryfolders.vdf file pointing to the given directories."""
    content = '"libraryfolders"\n{\n'
    for i, lib in enumerate(library_dirs):
        content += f'\t"{i}"\n\t{{\n\t\t"path"\t\t"{lib}"\n\t}}\n'
    content += "}\n"
    vdf_path.write_text(content, encoding="utf-8")


def _make_library_dir(path: Path) -> None:
    """Create a Steam library directory with a steamapps subfolder."""
    (path / "steamapps").mkdir(parents=True, exist_ok=True)


# _parse_client_wrapper (staticmethod)


def test_parse_client_wrapper_empty() -> None:
    assert SteamIntegrationService._parse_client_wrapper("") == ({}, [])


def test_parse_client_wrapper_env_only() -> None:
    result = SteamIntegrationService._parse_client_wrapper(
        "SDL_AUDIODRIVER=alsa QT_QPA_PLATFORM=xcb"
    )
    assert result == (
        {"SDL_AUDIODRIVER": "alsa", "QT_QPA_PLATFORM": "xcb"},
        [],
    )


def test_parse_client_wrapper_with_command() -> None:
    result = SteamIntegrationService._parse_client_wrapper("LANG=C gamescope -e --")
    assert result == ({"LANG": "C"}, ["gamescope", "-e", "--"])


def test_parse_client_wrapper_partial() -> None:
    result = SteamIntegrationService._parse_client_wrapper("FOO=bar notanidentifier")
    assert result == ({"FOO": "bar"}, ["notanidentifier"])


def test_parse_client_wrapper_bad_key() -> None:
    result = SteamIntegrationService._parse_client_wrapper("1bad=x")
    assert result == ({}, ["1bad=x"])


def test_parse_client_wrapper_malformed_quotes() -> None:
    result = SteamIntegrationService._parse_client_wrapper("FOO='bar")
    assert result == ({}, [])


# _build_base_steam_environment


def test_build_env_wayland(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    env = _service({"steam_display_backend": "wayland"})._build_base_steam_environment()
    assert env[SDL_VIDEODRIVER] == "wayland,x11"
    assert env[QT_QPA_PLATFORM] == "wayland"
    assert env[GDK_BACKEND] == "wayland"


def test_build_env_x11(monkeypatch: pytest.MonkeyPatch) -> None:
    env = _service({"steam_display_backend": "x11"})._build_base_steam_environment()
    assert env[SDL_VIDEODRIVER] == "x11"
    assert env[QT_QPA_PLATFORM] == "xcb"
    assert env[GDK_BACKEND] == "x11"


def test_build_env_auto_wayland(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    env = _service({"steam_display_backend": "auto"})._build_base_steam_environment()
    assert env[SDL_VIDEODRIVER] == "wayland,x11"


def test_build_env_auto_no_wayland(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("XDG_SESSION_TYPE", raising=False)
    env = _service({"steam_display_backend": "auto"})._build_base_steam_environment()
    assert env.get(SDL_VIDEODRIVER) != "wayland,x11"
    assert env.get(QT_QPA_PLATFORM) != "wayland"


def test_build_env_auto_xdg_session_wayland(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    env = _service({"steam_display_backend": "auto"})._build_base_steam_environment()
    assert env[SDL_VIDEODRIVER] == "wayland,x11"


def test_build_env_non_linux(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    env = _service()._build_base_steam_environment()
    assert env.get(SDL_VIDEODRIVER) != "wayland,x11"


def test_build_env_strips_inherited_loader_vars(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Inherited loader vars are stripped; LD_LIBRARY_PATH is preserved."""
    monkeypatch.setenv("LD_PRELOAD", "/tmp/evil.so")
    monkeypatch.setenv("DYLD_INSERT_LIBRARIES", "/tmp/evil.dylib")
    monkeypatch.setenv("NODE_OPTIONS", "--require=/tmp/evil.js")
    monkeypatch.setenv("LD_LIBRARY_PATH", "/opt/gpu/lib")
    env = _service()._build_base_steam_environment()
    assert "LD_PRELOAD" not in env
    assert "DYLD_INSERT_LIBRARIES" not in env
    assert "NODE_OPTIONS" not in env
    # Deliberately kept: legitimate GPU/driver setups rely on it.
    assert env["LD_LIBRARY_PATH"] == "/opt/gpu/lib"


def test_build_env_filters_appimage_internal_ld(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AppImage-internal LD_LIBRARY_PATH entries are dropped; GPU paths kept."""
    monkeypatch.setenv("APPDIR", "/tmp/.mount_DayZQtXYZ")
    monkeypatch.setenv(
        "LD_LIBRARY_PATH",
        "/tmp/.mount_DayZQtXYZ/usr/share/dayzqt/_internal:/opt/gpu/lib",
    )
    env = _service({"steam_display_backend": "auto"})._build_base_steam_environment()
    assert env["LD_LIBRARY_PATH"] == "/opt/gpu/lib"


def test_build_env_filters_squashfs_mount_ld(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Squashfs runtime mounts are dropped even without APPDIR."""
    monkeypatch.delenv("APPDIR", raising=False)
    monkeypatch.setenv(
        "LD_LIBRARY_PATH", "/tmp/.mount_DayZQtAbC/_internal:/opt/gpu/lib"
    )
    env = _service({"steam_display_backend": "auto"})._build_base_steam_environment()
    assert env["LD_LIBRARY_PATH"] == "/opt/gpu/lib"


def test_build_env_removes_all_appimage_ld(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An all-AppImage LD_LIBRARY_PATH is removed entirely."""
    monkeypatch.setenv("APPDIR", "/tmp/.mount_DayZQtXYZ")
    monkeypatch.setenv(
        "LD_LIBRARY_PATH", "/tmp/.mount_DayZQtXYZ/usr/share/dayzqt/_internal"
    )
    env = _service({"steam_display_backend": "auto"})._build_base_steam_environment()
    assert "LD_LIBRARY_PATH" not in env


def test_build_steam_subprocess_env_clean(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Helper env strips loader vars and AppImage paths; GPU paths preserved."""
    monkeypatch.setenv("LD_PRELOAD", "/tmp/evil.so")
    monkeypatch.setenv("NODE_OPTIONS", "--require=/tmp/evil.js")
    monkeypatch.setenv("APPDIR", "/tmp/.mount_DayZQtXYZ")
    monkeypatch.setenv(
        "LD_LIBRARY_PATH",
        "/tmp/.mount_DayZQtXYZ/usr/share/dayzqt/_internal:/opt/gpu/lib",
    )
    env = _service().build_steam_subprocess_env()
    assert "LD_PRELOAD" not in env
    assert "NODE_OPTIONS" not in env
    assert env["LD_LIBRARY_PATH"] == "/opt/gpu/lib"


# _build_flatpak_command


def test_build_flatpak_command_default_keys() -> None:
    env = {
        SDL_VIDEODRIVER: "wayland,x11",
        QT_QPA_PLATFORM: "wayland",
        GDK_BACKEND: "wayland",
        "CUSTOM": "1",
    }
    cmd = _service()._build_flatpak_command(env)
    assert cmd[:2] == ["flatpak", "run"]
    assert "com.valvesoftware.Steam" in cmd
    assert f"--env={SDL_VIDEODRIVER}=wayland,x11" in cmd
    assert f"--env={QT_QPA_PLATFORM}=wayland" in cmd
    assert f"--env={GDK_BACKEND}=wayland" in cmd
    assert "--env=CUSTOM=1" not in cmd


def test_build_flatpak_command_extra_keys() -> None:
    env = {
        SDL_VIDEODRIVER: "x11",
        QT_QPA_PLATFORM: "xcb",
        GDK_BACKEND: "x11",
        "CUSTOM": "1",
    }
    cmd = _service()._build_flatpak_command(env, extra_env_keys=["CUSTOM"])
    assert "--env=CUSTOM=1" in cmd


# _is_mod_content_valid (staticmethod)


def test_is_mod_content_valid_meta(tmp_path: Path) -> None:
    mod = tmp_path / "mod"
    mod.mkdir()
    (mod / "meta.cpp").write_text("publishedid=1", encoding="utf-8")
    assert SteamIntegrationService._is_mod_content_valid(mod) is True


def test_is_mod_content_valid_addons(tmp_path: Path) -> None:
    mod = tmp_path / "mod"
    mod.mkdir()
    addons = mod / "addons"
    addons.mkdir()
    (addons / "file.pbo").write_text("x", encoding="utf-8")
    assert SteamIntegrationService._is_mod_content_valid(mod) is True


def test_is_mod_content_valid_root_file(tmp_path: Path) -> None:
    mod = tmp_path / "mod"
    mod.mkdir()
    (mod / "readme.txt").write_text("x", encoding="utf-8")
    assert SteamIntegrationService._is_mod_content_valid(mod) is True


def test_is_mod_content_valid_empty(tmp_path: Path) -> None:
    mod = tmp_path / "mod"
    mod.mkdir()
    assert SteamIntegrationService._is_mod_content_valid(mod) is False


def test_is_mod_content_valid_not_dir(tmp_path: Path) -> None:
    f = tmp_path / "file"
    f.write_text("x", encoding="utf-8")
    assert SteamIntegrationService._is_mod_content_valid(f) is False


# validate_dayz_prerequisites (async)


@pytest.mark.asyncio
async def test_validate_dayz_prerequisites_valid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dayz = tmp_path / "dayz"
    dayz.mkdir()
    (dayz / "content").mkdir()
    service = _service()
    monkeypatch.setattr(
        service,
        "find_workshop_base_path",
        AsyncMock(return_value=tmp_path / "workshop"),
    )
    monkeypatch.setattr(
        service, "find_steam_executable", AsyncMock(return_value="/usr/bin/steam")
    )
    result = await service.validate_dayz_prerequisites(dayz)
    assert result["valid"] is True


@pytest.mark.asyncio
async def test_validate_dayz_prerequisites_invalid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dayz = tmp_path / "dayz"
    dayz.mkdir()
    service = _service()
    monkeypatch.setattr(
        service, "find_workshop_base_path", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(service, "find_steam_executable", AsyncMock(return_value=None))
    result = await service.validate_dayz_prerequisites(dayz)
    assert result["valid"] is False
    assert any("empty" in e for e in result["errors"])


@pytest.mark.asyncio
async def test_validate_dayz_prerequisites_path_not_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dayz = tmp_path / "nonexistent"
    service = _service()
    monkeypatch.setattr(
        service, "find_workshop_base_path", AsyncMock(return_value=tmp_path)
    )
    monkeypatch.setattr(
        service, "find_steam_executable", AsyncMock(return_value="/usr/bin/steam")
    )
    result = await service.validate_dayz_prerequisites(dayz)
    assert result["valid"] is False
    assert result["checks"]["path_exists"] is False
    assert any("does not exist" in e for e in result["errors"])


@pytest.mark.asyncio
async def test_validate_dayz_prerequisites_path_not_accessible(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dayz = tmp_path / "dayz"
    dayz.mkdir()
    (dayz / "content").mkdir()
    service = _service()
    monkeypatch.setattr(
        "core.services.steam.steam_integration_service.is_path_accessible",
        lambda p: False,
    )
    monkeypatch.setattr(
        service, "find_workshop_base_path", AsyncMock(return_value=tmp_path)
    )
    monkeypatch.setattr(
        service, "find_steam_executable", AsyncMock(return_value="/usr/bin/steam")
    )
    result = await service.validate_dayz_prerequisites(dayz)
    assert result["valid"] is False
    assert result["checks"]["path_accessible"] is False
    assert any("not accessible" in e for e in result["errors"])


@pytest.mark.asyncio
async def test_validate_dayz_prerequisites_empty_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dayz = tmp_path / "dayz"
    dayz.mkdir()
    service = _service()
    monkeypatch.setattr(
        "core.services.steam.steam_integration_service.is_path_accessible",
        lambda p: True,
    )
    monkeypatch.setattr(
        service, "find_workshop_base_path", AsyncMock(return_value=tmp_path)
    )
    monkeypatch.setattr(
        service, "find_steam_executable", AsyncMock(return_value="/usr/bin/steam")
    )
    result = await service.validate_dayz_prerequisites(dayz)
    assert result["valid"] is False
    assert result["checks"]["has_content"] is False
    assert any("empty" in e for e in result["errors"])


@pytest.mark.asyncio
async def test_validate_dayz_prerequisites_steam_not_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dayz = tmp_path / "dayz"
    dayz.mkdir()
    (dayz / "content").mkdir()
    service = _service()
    monkeypatch.setattr(
        "core.services.steam.steam_integration_service.is_path_accessible",
        lambda p: True,
    )
    monkeypatch.setattr(
        service, "find_workshop_base_path", AsyncMock(return_value=tmp_path)
    )
    monkeypatch.setattr(service, "find_steam_executable", AsyncMock(return_value=None))
    result = await service.validate_dayz_prerequisites(dayz)
    assert result["valid"] is False
    assert result["checks"]["steam_available"] is False
    assert any("Steam executable not found" in e for e in result["errors"])


# shutdown / find_steam_executable / find_steam_path


@pytest.mark.asyncio
async def test_shutdown_delegates_to_finder() -> None:
    finder = ConfigurableSteamFinder()
    service = SteamIntegrationService(finder, FakePrefs(), FakePathDetector())
    await service.shutdown()
    assert finder.shutdown_called is True


@pytest.mark.asyncio
async def test_find_steam_executable_delegates() -> None:
    service = _service(steam_exe="/usr/bin/steam")
    result = await service.find_steam_executable()
    assert result == "/usr/bin/steam"


@pytest.mark.asyncio
async def test_find_steam_executable_returns_none() -> None:
    service = _service(steam_exe=None)
    result = await service.find_steam_executable()
    assert result is None


@pytest.mark.asyncio
async def test_find_steam_path_configured_valid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steam_dir = tmp_path / "steam"
    steam_dir.mkdir()
    service = _service(prefs_data={"steam_path": str(steam_dir)})
    result = await service.find_steam_path()
    assert result == steam_dir
    assert service._path_resolver._logged_configured_steam_path is True


@pytest.mark.asyncio
async def test_find_steam_path_configured_invalid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(prefs_data={"steam_path": "/nonexistent/path/12345"})
    result = await service.find_steam_path()
    assert result is None
    assert service._path_auto_detector.find_steam_path_called is True  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_find_steam_path_no_config_falls_back(tmp_path: Path) -> None:
    service = _service(steam_path=tmp_path / "detected_steam")
    result = await service.find_steam_path()
    assert result == tmp_path / "detected_steam"


@pytest.mark.asyncio
async def test_find_steam_path_configured_logs_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steam_dir = tmp_path / "steam"
    steam_dir.mkdir()
    service = _service(prefs_data={"steam_path": str(steam_dir)})
    await service.find_steam_path()
    assert service._path_resolver._logged_configured_steam_path is True
    await service.find_steam_path()


# get_steam_library_paths


@pytest.mark.asyncio
async def test_get_steam_library_paths_configured_steamapps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steamapps = tmp_path / "steam" / "steamapps"
    steamapps.mkdir(parents=True)
    lib1 = tmp_path / "lib1"
    lib2 = tmp_path / "lib2"
    _make_library_dir(lib1)
    _make_library_dir(lib2)
    _write_vdf(steamapps / "libraryfolders.vdf", [str(lib1), str(lib2)])
    service = _service(prefs_data={"steamapps_path": str(steamapps)})
    paths = await service.get_steam_library_paths()
    steam_lib = steamapps.parent
    assert steam_lib in paths
    assert lib1.resolve() in paths
    assert lib2.resolve() in paths


@pytest.mark.asyncio
async def test_get_steam_library_paths_configured_not_accessible(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steamapps = tmp_path / "steam" / "steamapps"
    steamapps.mkdir(parents=True)
    service = _service(prefs_data={"steamapps_path": str(steamapps)})
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        lambda p: False,
    )
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.validate_parsed_path",
        lambda p: Path(p) if p else None,
    )
    paths = await service.get_steam_library_paths()
    assert paths == []


@pytest.mark.asyncio
async def test_get_steam_library_paths_no_steam_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _service()
    paths = await service.get_steam_library_paths()
    assert paths == []


@pytest.mark.asyncio
async def test_get_steam_library_paths_steam_path_not_accessible(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steam_dir = tmp_path / "steam"
    steam_dir.mkdir()
    service = _service(steam_path=steam_dir)
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        lambda p: False,
    )
    paths = await service.get_steam_library_paths()
    assert paths == []


@pytest.mark.asyncio
async def test_get_steam_library_paths_vdf_not_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steamapps = tmp_path / "steam" / "steamapps"
    steamapps.mkdir(parents=True)
    service = _service(prefs_data={"steamapps_path": str(steamapps)})
    vdf_path = steamapps / "libraryfolders.vdf"
    assert not vdf_path.exists()
    paths = await service.get_steam_library_paths()
    assert steamapps.parent.resolve() in paths


@pytest.mark.asyncio
async def test_get_steam_library_paths_vdf_not_accessible(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steamapps = tmp_path / "steam" / "steamapps"
    steamapps.mkdir(parents=True)
    lib1 = tmp_path / "lib1"
    _make_library_dir(lib1)
    _write_vdf(steamapps / "libraryfolders.vdf", [str(lib1)])
    service = _service(prefs_data={"steamapps_path": str(steamapps)})
    call_count = [0]

    def _mock_accessible(p: Path) -> bool:
        call_count[0] += 1
        return "libraryfolders.vdf" not in str(p)

    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        _mock_accessible,
    )
    paths = await service.get_steam_library_paths()
    assert steamapps.parent.resolve() in paths


@pytest.mark.asyncio
async def test_get_steam_library_paths_vdf_permission_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steamapps = tmp_path / "steam" / "steamapps"
    steamapps.mkdir(parents=True)
    vdf_path = steamapps / "libraryfolders.vdf"
    vdf_path.write_text('"libraryfolders"\n{\n}\n', encoding="utf-8")
    service = _service(prefs_data={"steamapps_path": str(steamapps)})

    def _raise(*args: Any, **kwargs: Any) -> Any:
        raise PermissionError("denied")

    monkeypatch.setattr("aiofiles.open", _raise)
    with pytest.raises(PermissionError):
        await service.get_steam_library_paths()


@pytest.mark.asyncio
async def test_get_steam_library_paths_vdf_oserror(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steamapps = tmp_path / "steam" / "steamapps"
    steamapps.mkdir(parents=True)
    vdf_path = steamapps / "libraryfolders.vdf"
    vdf_path.write_text('"libraryfolders"\n{\n}\n', encoding="utf-8")
    service = _service(prefs_data={"steamapps_path": str(steamapps)})

    def _raise(*args: Any, **kwargs: Any) -> Any:
        raise OSError("read error")

    monkeypatch.setattr("aiofiles.open", _raise)
    paths = await service.get_steam_library_paths()
    assert steamapps.parent.resolve() in paths


@pytest.mark.asyncio
async def test_get_steam_library_paths_vdf_value_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steamapps = tmp_path / "steam" / "steamapps"
    steamapps.mkdir(parents=True)
    vdf_path = steamapps / "libraryfolders.vdf"
    vdf_path.write_text('"libraryfolders"\n{\n}\n', encoding="utf-8")
    service = _service(prefs_data={"steamapps_path": str(steamapps)})

    def _raise(*args: Any, **kwargs: Any) -> Any:
        raise ValueError("malformed")

    monkeypatch.setattr("aiofiles.open", _raise)
    paths = await service.get_steam_library_paths()
    assert steamapps.parent.resolve() in paths


@pytest.mark.asyncio
async def test_get_steam_library_paths_vdf_type_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steamapps = tmp_path / "steam" / "steamapps"
    steamapps.mkdir(parents=True)
    vdf_path = steamapps / "libraryfolders.vdf"
    vdf_path.write_text('"libraryfolders"\n{\n}\n', encoding="utf-8")
    service = _service(prefs_data={"steamapps_path": str(steamapps)})

    def _raise(*args: Any, **kwargs: Any) -> Any:
        raise TypeError("bad structure")

    monkeypatch.setattr("core.utils.vdf_parser.load", _raise)
    with pytest.raises(TypeError):
        await service.get_steam_library_paths()


@pytest.mark.asyncio
async def test_get_steam_library_paths_deduplicates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steamapps = tmp_path / "steam" / "steamapps"
    steamapps.mkdir(parents=True)
    lib1 = tmp_path / "lib1"
    _make_library_dir(lib1)
    vdf_content = (
        '"libraryfolders"\n'
        "{\n"
        f'\t"0"\n\t{{\n\t\t"path"\t\t"{lib1}"\n\t}}\n'
        f'\t"1"\n\t{{\n\t\t"path"\t\t"{lib1}"\n\t}}\n'
        "}\n"
    )
    (steamapps / "libraryfolders.vdf").write_text(vdf_content, encoding="utf-8")
    service = _service(prefs_data={"steamapps_path": str(steamapps)})
    paths = await service.get_steam_library_paths()
    lib1_entries = [p for p in paths if p == lib1.resolve()]
    assert len(lib1_entries) == 1


@pytest.mark.asyncio
async def test_get_steam_library_paths_no_vdf_via_fallback(
    tmp_path: Path,
) -> None:
    steam_dir = tmp_path / "steam"
    steam_dir.mkdir()
    (steam_dir / "steamapps").mkdir()
    service = _service(steam_path=steam_dir)
    paths = await service.get_steam_library_paths()
    assert steam_dir.resolve() in paths


# find_workshop_base_path


@pytest.mark.asyncio
async def test_find_workshop_base_path_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steam_lib = tmp_path / "steam"
    _make_library_dir(steam_lib)
    workshop = steam_lib / "steamapps" / "workshop"
    dayz_content = workshop / "content" / "221100"
    dayz_content.mkdir(parents=True)
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        lambda p: True,
    )
    service = _service()
    result = await service.find_workshop_base_path([steam_lib])
    assert result == workshop
    assert service._path_resolver._logged_workshop_path == str(workshop)


@pytest.mark.asyncio
async def test_find_workshop_base_path_inaccessible_library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steam_lib = tmp_path / "steam"
    _make_library_dir(steam_lib)
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        lambda p: False,
    )
    service = _service()
    result = await service.find_workshop_base_path([steam_lib])
    assert result is None


@pytest.mark.asyncio
async def test_find_workshop_base_path_no_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steam_lib = tmp_path / "steam"
    _make_library_dir(steam_lib)
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        lambda p: True,
    )
    service = _service()
    result = await service.find_workshop_base_path([steam_lib])
    assert result is None


@pytest.mark.asyncio
async def test_find_workshop_base_path_logs_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steam_lib = tmp_path / "steam"
    _make_library_dir(steam_lib)
    workshop = steam_lib / "steamapps" / "workshop"
    dayz_content = workshop / "content" / "221100"
    dayz_content.mkdir(parents=True)
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        lambda p: True,
    )
    service = _service()
    await service.find_workshop_base_path([steam_lib])
    assert service._path_resolver._logged_workshop_path == str(workshop)
    await service.find_workshop_base_path([steam_lib])


# find_dayz_game_path


@pytest.mark.asyncio
async def test_find_dayz_game_path_configured_valid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dayz_dir = tmp_path / "dayz"
    dayz_dir.mkdir()
    service = _service(prefs_data={"game_path": str(dayz_dir)})
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        lambda p: True,
    )
    result = await service.find_dayz_game_path([])
    assert result == dayz_dir


@pytest.mark.asyncio
async def test_find_dayz_game_path_configured_not_accessible(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dayz_dir = tmp_path / "dayz"
    dayz_dir.mkdir()
    service = _service(prefs_data={"game_path": str(dayz_dir)})
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        lambda p: False,
    )
    result = await service.find_dayz_game_path([])
    assert result is None


@pytest.mark.asyncio
async def test_find_dayz_game_path_configured_invalid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(prefs_data={"game_path": "/nonexistent/12345"})
    result = await service.find_dayz_game_path([])
    assert result is None


@pytest.mark.asyncio
async def test_find_dayz_game_path_exact_match(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steam_lib = tmp_path / "steam"
    common = steam_lib / "steamapps" / "common"
    common.mkdir(parents=True)
    dayz_exact = common / "DayZ"
    dayz_exact.mkdir()
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        lambda p: True,
    )
    service = _service()
    result = await service.find_dayz_game_path([steam_lib])
    assert result == dayz_exact


@pytest.mark.asyncio
async def test_find_dayz_game_path_case_insensitive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steam_lib = tmp_path / "steam"
    common = steam_lib / "steamapps" / "common"
    common.mkdir(parents=True)
    dayz_lower = common / "dayz"
    dayz_lower.mkdir()
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        lambda p: True,
    )
    service = _service()
    result = await service.find_dayz_game_path([steam_lib])
    assert result == dayz_lower


@pytest.mark.asyncio
async def test_find_dayz_game_path_no_common_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steam_lib = tmp_path / "steam"
    steam_lib.mkdir()
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        lambda p: True,
    )
    monkeypatch.setattr("pathlib.Path.iterdir", lambda self: iter([]))
    service = _service()
    result = await service.find_dayz_game_path([steam_lib])
    assert result is None


@pytest.mark.asyncio
async def test_find_dayz_game_path_fallback_to_auto_detector(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steam_lib = tmp_path / "steam"
    steam_lib.mkdir()
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        lambda p: True,
    )
    service = _service(dayz_path=tmp_path / "auto_dayz")
    result = await service.find_dayz_game_path([steam_lib])
    assert result == tmp_path / "auto_dayz"


@pytest.mark.asyncio
async def test_find_dayz_game_path_empty_library_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(dayz_path=Path("/fallback/dayz"))
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        lambda p: False,
    )
    result = await service.find_dayz_game_path([])
    assert result == Path("/fallback/dayz")


@pytest.mark.asyncio
async def test_find_dayz_game_path_library_not_accessible(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steam_lib = tmp_path / "steam"
    steam_lib.mkdir()
    service = _service(dayz_path=Path("/fallback/dayz"))
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        lambda p: False,
    )
    result = await service.find_dayz_game_path([steam_lib])
    assert result == Path("/fallback/dayz")


# is_steam_running


@pytest.mark.asyncio
async def test_is_steam_running_found(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_proc = MagicMock()
    mock_proc.info = {"name": "steamwebhelper"}
    monkeypatch.setattr("psutil.process_iter", lambda *a, **kw: [mock_proc])
    service = _service()
    assert await service.is_steam_running() is True
    assert service._is_steam_running_cached is True


@pytest.mark.asyncio
async def test_is_steam_running_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("psutil.process_iter", lambda *a, **kw: [])
    service = _service()
    assert await service.is_steam_running() is False
    assert service._is_steam_running_cached is False


@pytest.mark.asyncio
async def test_is_steam_running_process_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_proc = MagicMock()
    type(mock_proc).info = PropertyMock(
        side_effect=__import__("psutil").NoSuchProcess(999)
    )
    monkeypatch.setattr("psutil.process_iter", lambda *a, **kw: [mock_proc])
    service = _service()
    assert await service.is_steam_running() is False


@pytest.mark.asyncio
async def test_is_steam_running_attribute_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_proc = MagicMock()
    mock_proc.info = {"name": None}
    monkeypatch.setattr("psutil.process_iter", lambda *a, **kw: [mock_proc])
    service = _service()
    assert await service.is_steam_running() is False


@pytest.mark.asyncio
async def test_is_steam_running_caching(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_proc = MagicMock()
    mock_proc.info = {"name": "steam"}
    monkeypatch.setattr("psutil.process_iter", lambda *a, **kw: [mock_proc])
    service = _service()
    result1 = await service.is_steam_running()
    assert result1 is True
    assert service._is_steam_running_cached is True
    result2 = await service.is_steam_running()
    assert result2 is True


# launch_steam


@pytest.mark.asyncio
async def test_launch_steam_success(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _service(steam_exe="/usr/bin/steam")
    monkeypatch.setattr(service, "_build_base_steam_environment", lambda: {"TEST": "1"})
    mock_popen = MagicMock()
    monkeypatch.setattr("subprocess.Popen", mock_popen)
    await service.launch_steam()
    mock_popen.assert_called_once()
    args, kwargs = mock_popen.call_args
    assert args[0] == ["/usr/bin/steam"]
    assert kwargs["env"] == {"TEST": "1"}
    assert kwargs["stdout"] == subprocess.DEVNULL
    assert kwargs["stderr"] == subprocess.DEVNULL


@pytest.mark.asyncio
async def test_launch_steam_with_extra_commands(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(steam_exe="/usr/bin/steam")
    monkeypatch.setattr(service, "_build_base_steam_environment", lambda: {"TEST": "1"})
    mock_popen = MagicMock()
    monkeypatch.setattr("subprocess.Popen", mock_popen)
    await service.launch_steam(
        extra_commands=["+workshop_download_item", "221100", "123"]
    )
    args, _ = mock_popen.call_args
    assert args[0] == [
        "/usr/bin/steam",
        "+workshop_download_item",
        "221100",
        "123",
    ]


@pytest.mark.asyncio
async def test_launch_steam_show_steam_output(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _service(
        steam_exe="/usr/bin/steam",
        prefs_data={"show_steam_output": True},
    )
    monkeypatch.setattr(service, "_build_base_steam_environment", lambda: {"TEST": "1"})
    mock_popen = MagicMock()
    monkeypatch.setattr("subprocess.Popen", mock_popen)
    await service.launch_steam()
    args, kwargs = mock_popen.call_args
    assert args[0] == ["/usr/bin/steam"]
    assert kwargs["env"] == {"TEST": "1"}
    assert "stdout" not in kwargs or kwargs.get("stdout") is not subprocess.DEVNULL


@pytest.mark.asyncio
async def test_launch_steam_flatpak(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _service(steam_exe="flatpak")
    monkeypatch.setattr(service, "_build_base_steam_environment", lambda: {"TEST": "1"})
    mock_popen = MagicMock()
    monkeypatch.setattr("subprocess.Popen", mock_popen)
    await service.launch_steam()
    args, _ = mock_popen.call_args
    assert args[0][0] == "flatpak"
    assert "com.valvesoftware.Steam" in args[0]


@pytest.mark.asyncio
async def test_launch_steam_not_found() -> None:
    service = _service(steam_exe=None)
    with pytest.raises(RuntimeError, match="Could not find Steam executable"):
        await service.launch_steam()


@pytest.mark.asyncio
async def test_launch_steam_non_absolute_path(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _service(steam_exe="steam", prefs_data={})
    monkeypatch.setattr(service, "_build_base_steam_environment", lambda: {"TEST": "1"})
    with pytest.raises(ValueError, match="must be an absolute path"):
        await service.launch_steam()


@pytest.mark.asyncio
async def test_launch_steam_outside_allowed_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(steam_exe="/tmp/steam", prefs_data={})
    monkeypatch.setattr(service, "_build_base_steam_environment", lambda: {"TEST": "1"})
    mock_popen = MagicMock()
    monkeypatch.setattr("subprocess.Popen", mock_popen)
    await service.launch_steam()
    mock_popen.assert_called_once()


@pytest.mark.asyncio
async def test_launch_steam_windows_platform_allowed_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sys.platform", "win32")
    service = _service(steam_exe="/usr/bin/steam")
    monkeypatch.setattr(service, "_build_base_steam_environment", lambda: {"TEST": "1"})
    mock_popen = MagicMock()
    monkeypatch.setattr("subprocess.Popen", mock_popen)
    await service.launch_steam()
    mock_popen.assert_called_once()
    args, _ = mock_popen.call_args
    assert args[0] == ["/usr/bin/steam"]


@pytest.mark.asyncio
async def test_launch_steam_oserror(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _service(steam_exe="/usr/bin/steam")
    monkeypatch.setattr(service, "_build_base_steam_environment", lambda: {"TEST": "1"})
    monkeypatch.setattr(
        "subprocess.Popen", MagicMock(side_effect=OSError("exec failed"))
    )
    with pytest.raises(RuntimeError, match="Failed to launch Steam"):
        await service.launch_steam()


@pytest.mark.asyncio
async def test_launch_steam_with_wrapper_env(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _service(
        steam_exe="/usr/bin/steam",
        prefs_data={"steam_client_wrapper": "SDL_AUDIODRIVER=alsa"},
    )
    monkeypatch.setattr(service, "_build_base_steam_environment", lambda: {"TEST": "1"})
    mock_popen = MagicMock()
    monkeypatch.setattr("subprocess.Popen", mock_popen)
    await service.launch_steam()
    _, kwargs = mock_popen.call_args
    assert kwargs["env"]["SDL_AUDIODRIVER"] == "alsa"
    assert kwargs["env"]["TEST"] == "1"


@pytest.mark.asyncio
async def test_launch_steam_with_wrapper_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(
        steam_exe="/usr/bin/steam",
        prefs_data={"steam_client_wrapper": "gamescope -e --"},
    )
    monkeypatch.setattr(service, "_build_base_steam_environment", lambda: {"TEST": "1"})
    mock_popen = MagicMock()
    monkeypatch.setattr("subprocess.Popen", mock_popen)
    await service.launch_steam()
    args, _ = mock_popen.call_args
    assert args[0] == ["gamescope", "-e", "--", "/usr/bin/steam"]


# is_steam_connected


@pytest.mark.asyncio
async def test_is_steam_connected_delegates() -> None:
    finder = ConfigurableSteamFinder(connected=True)
    service = SteamIntegrationService(finder, FakePrefs(), FakePathDetector())
    assert await service.is_steam_connected() is True


@pytest.mark.asyncio
async def test_is_steam_connected_false() -> None:
    service = _service()
    assert await service.is_steam_connected() is False


# shutdown_steam_client


@pytest.mark.asyncio
async def test_shutdown_steam_client_not_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service()
    monkeypatch.setattr(service, "is_steam_running", AsyncMock(return_value=False))
    mock_run = MagicMock()
    monkeypatch.setattr("subprocess.run", mock_run)
    assert await service.shutdown_steam_client(timeout=5) is True
    mock_run.assert_not_called()


@pytest.mark.asyncio
async def test_shutdown_steam_client_exe_not_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service()
    monkeypatch.setattr(service, "is_steam_running", AsyncMock(return_value=True))
    monkeypatch.setattr(service, "find_steam_executable", AsyncMock(return_value=None))
    mock_run = MagicMock()
    monkeypatch.setattr("subprocess.run", mock_run)
    assert await service.shutdown_steam_client(timeout=5) is False
    mock_run.assert_not_called()


@pytest.mark.asyncio
async def test_shutdown_steam_client_stops_native(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(steam_exe="/usr/bin/steam")
    monkeypatch.setattr(
        service, "is_steam_running", AsyncMock(side_effect=[True, True, False])
    )
    mock_run = MagicMock()
    monkeypatch.setattr("subprocess.run", mock_run)
    monkeypatch.setattr("asyncio.sleep", AsyncMock())
    assert await service.shutdown_steam_client(timeout=5) is True
    args, _ = mock_run.call_args
    assert args[0] == ["/usr/bin/steam", "-shutdown"]


@pytest.mark.asyncio
async def test_shutdown_steam_client_stops_flatpak(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(steam_exe="flatpak")
    monkeypatch.setattr(
        service, "is_steam_running", AsyncMock(side_effect=[True, True, False])
    )
    mock_run = MagicMock()
    monkeypatch.setattr("subprocess.run", mock_run)
    monkeypatch.setattr("asyncio.sleep", AsyncMock())
    assert await service.shutdown_steam_client(timeout=5) is True
    args, _ = mock_run.call_args
    assert args[0] == ["flatpak", "run", "com.valvesoftware.Steam", "-shutdown"]


@pytest.mark.asyncio
async def test_shutdown_steam_client_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _service(steam_exe="/usr/bin/steam")
    monkeypatch.setattr(service, "is_steam_running", AsyncMock(return_value=True))
    mock_run = MagicMock()
    monkeypatch.setattr("subprocess.run", mock_run)
    monkeypatch.setattr("asyncio.sleep", AsyncMock())
    assert await service.shutdown_steam_client(timeout=0) is False


@pytest.mark.asyncio
async def test_shutdown_steam_client_subprocess_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(steam_exe="/usr/bin/steam")
    monkeypatch.setattr(service, "is_steam_running", AsyncMock(return_value=True))
    monkeypatch.setattr(
        "subprocess.run",
        MagicMock(side_effect=OSError("command failed")),
    )
    assert await service.shutdown_steam_client(timeout=5) is False


@pytest.mark.asyncio
async def test_shutdown_steam_client_default_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service()
    monkeypatch.setattr(service, "is_steam_running", AsyncMock(return_value=False))
    mock_run = MagicMock()
    monkeypatch.setattr("subprocess.run", mock_run)
    assert await service.shutdown_steam_client() is True
    mock_run.assert_not_called()


@pytest.mark.asyncio
async def test_shutdown_steam_client_stops_native_with_sleep(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(steam_exe="/usr/bin/steam")
    monkeypatch.setattr(
        service, "is_steam_running", AsyncMock(side_effect=[True, True, False])
    )
    mock_run = MagicMock()
    monkeypatch.setattr("subprocess.run", mock_run)
    sleep_mock = AsyncMock()
    monkeypatch.setattr("asyncio.sleep", sleep_mock)
    assert await service.shutdown_steam_client(timeout=5) is True
    sleep_mock.assert_awaited()


# ensure_steam_running


@pytest.mark.asyncio
async def test_ensure_steam_running_already_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service()
    monkeypatch.setattr(service, "is_steam_running", AsyncMock(return_value=True))
    assert await service.ensure_steam_running(timeout=5) is True


@pytest.mark.asyncio
async def test_ensure_steam_running_launches_and_starts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(steam_exe="/usr/bin/steam")
    monkeypatch.setattr(
        service, "is_steam_running", AsyncMock(side_effect=[False, False, True])
    )
    monkeypatch.setattr(service, "launch_steam", AsyncMock())
    monkeypatch.setattr("asyncio.sleep", AsyncMock())
    assert await service.ensure_steam_running(timeout=5) is True


@pytest.mark.asyncio
async def test_ensure_steam_running_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _service(steam_exe="/usr/bin/steam")
    monkeypatch.setattr(service, "is_steam_running", AsyncMock(return_value=False))
    monkeypatch.setattr(service, "launch_steam", AsyncMock())
    monkeypatch.setattr("asyncio.sleep", AsyncMock())
    assert await service.ensure_steam_running(timeout=0) is False


@pytest.mark.asyncio
async def test_ensure_steam_running_launch_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(steam_exe="/usr/bin/steam")
    monkeypatch.setattr(service, "is_steam_running", AsyncMock(return_value=False))
    monkeypatch.setattr(
        service, "launch_steam", AsyncMock(side_effect=RuntimeError("failed"))
    )
    monkeypatch.setattr("asyncio.sleep", AsyncMock())
    assert await service.ensure_steam_running(timeout=5) is False


@pytest.mark.asyncio
async def test_ensure_steam_running_default_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service()
    monkeypatch.setattr(service, "is_steam_running", AsyncMock(return_value=True))
    assert await service.ensure_steam_running() is True


@pytest.mark.asyncio
async def test_ensure_steam_running_passes_launch_commands(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(steam_exe="/usr/bin/steam")
    monkeypatch.setattr(
        service, "is_steam_running", AsyncMock(side_effect=[False, True])
    )
    launch = AsyncMock()
    monkeypatch.setattr(service, "launch_steam", launch)
    monkeypatch.setattr("asyncio.sleep", AsyncMock())
    commands = ["+workshop_download_item", "221100", "123"]
    assert (
        await service.ensure_steam_running(timeout=5, launch_commands=commands) is True
    )
    launch.assert_awaited_once_with(extra_commands=commands)


# stop_game_via_steam removed: the steam://stopgameid command does not
# exist in the Steam browser protocol; game termination is handled by
# LauncherController (graceful SIGTERM, then SIGKILL).


# get_installed_mods


@pytest.mark.asyncio
async def test_get_installed_mods_os_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steamapps = tmp_path / "steam" / "steamapps"
    steamapps.mkdir(parents=True)
    workshop_dir = steamapps / "workshop" / "content" / "221100"
    workshop_dir.mkdir(parents=True)
    service = _service(prefs_data={"steamapps_path": str(steamapps)})

    real_iterdir = Path.iterdir
    call_count = [0]

    def _mock_iterdir(self: Path) -> Any:
        call_count[0] += 1
        if "221100" in str(self):
            raise OSError("permission denied")
        return real_iterdir(self)

    monkeypatch.setattr("pathlib.Path.iterdir", _mock_iterdir)
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        lambda p: True,
    )
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.validate_parsed_path",
        lambda p: Path(p) if p else None,
    )
    mods = await service.get_installed_mods()
    assert mods == set()


@pytest.mark.asyncio
async def test_get_installed_mods_empty_workshop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steamapps = tmp_path / "steam" / "steamapps"
    steamapps.mkdir(parents=True)
    workshop_dir = steamapps / "workshop" / "content" / "221100"
    workshop_dir.mkdir(parents=True)
    service = _service(prefs_data={"steamapps_path": str(steamapps)})
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        lambda p: True,
    )
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.validate_parsed_path",
        lambda p: Path(p) if p else None,
    )
    mods = await service.get_installed_mods()
    assert mods == set()


@pytest.mark.asyncio
async def test_get_installed_mods_mixed_validity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steamapps = tmp_path / "steam" / "steamapps"
    steamapps.mkdir(parents=True)
    workshop_dir = steamapps / "workshop" / "content" / "221100"
    workshop_dir.mkdir(parents=True)

    valid_mod = workshop_dir / "123456"
    valid_mod.mkdir()
    (valid_mod / "meta.cpp").write_text("publishedid=1", encoding="utf-8")

    invalid_mod = workshop_dir / "not_a_number"
    invalid_mod.mkdir()

    service = _service(prefs_data={"steamapps_path": str(steamapps)})
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        lambda p: True,
    )
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.validate_parsed_path",
        lambda p: Path(p) if p else None,
    )
    mods = await service.get_installed_mods()
    assert mods == {"123456"}


@pytest.mark.asyncio
async def test_get_installed_mods_skips_invalid_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steamapps = tmp_path / "steam" / "steamapps"
    steamapps.mkdir(parents=True)
    workshop_dir = steamapps / "workshop" / "content" / "221100"
    workshop_dir.mkdir(parents=True)

    mod = workshop_dir / "123456"
    mod.mkdir()

    service = _service(prefs_data={"steamapps_path": str(steamapps)})
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        lambda p: True,
    )
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.validate_parsed_path",
        lambda p: Path(p) if p else None,
    )
    monkeypatch.setattr(
        service,
        "_is_mod_content_valid",
        lambda p: False,
    )
    mods = await service.get_installed_mods()
    assert mods == set()


# _is_mod_content_valid OSError handlers


def test_is_mod_content_valid_iterdir_os_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """All three OSError handlers in _is_mod_content_valid are triggered
    when iterdir raises OSError at every call site."""
    mod = tmp_path / "mod"
    mod.mkdir()
    (mod / "addons").mkdir()
    (mod / "addons" / "file.pbo").write_text("x", encoding="utf-8")

    def _raise_iterdir(self: Path) -> Any:
        raise OSError("permission denied")

    monkeypatch.setattr("pathlib.Path.iterdir", _raise_iterdir)
    result = SteamIntegrationService._is_mod_content_valid(mod)
    assert result is False


# Installed-mods scan cache (TTL + invalidation)


@pytest.mark.asyncio
async def test_get_installed_mods_cache_hit_skips_scan(
    tmp_path: Path,
) -> None:
    """Second call within TTL returns cached scan without rescanning."""
    steamapps = tmp_path / "steam" / "steamapps"
    steamapps.mkdir(parents=True)
    workshop_dir = steamapps / "workshop" / "content" / "221100"
    workshop_dir.mkdir(parents=True)
    service = _service(prefs_data={"steamapps_path": str(steamapps)})

    first = await service.get_installed_mods()
    assert first == set()

    # Corrupt the workshop dir: a cache hit must not rescan the disk.
    workshop_dir.rmdir()
    second = await service.get_installed_mods()
    assert second == set()


@pytest.mark.asyncio
async def test_get_installed_mods_invalidate_forces_rescan(
    tmp_path: Path,
) -> None:
    """invalidate_installed_mods_cache clears the TTL cache."""
    steamapps = tmp_path / "steam" / "steamapps"
    steamapps.mkdir(parents=True)
    workshop_dir = steamapps / "workshop" / "content" / "221100"
    workshop_dir.mkdir(parents=True)
    service = _service(prefs_data={"steamapps_path": str(steamapps)})

    await service.get_installed_mods()

    # Add a valid mod after the first scan.
    mod = workshop_dir / "777"
    mod.mkdir()
    (mod / "meta.cpp").write_text("publishedid=1", encoding="utf-8")

    # Still cached -> not seen.
    assert await service.get_installed_mods() == set()

    service.invalidate_installed_mods_cache()
    assert await service.get_installed_mods() == {"777"}


def test_get_fresh_installed_mods_scan_returns_copy() -> None:
    """Fresh cache returns a defensive copy; stale/absent returns None."""
    service = _service()
    service._installed_mods_scan_cache = {"1", "2"}
    service._installed_mods_scan_time = time.monotonic()

    result = service._get_fresh_installed_mods_scan()
    assert result == {"1", "2"}
    assert result is not service._installed_mods_scan_cache

    service._installed_mods_scan_cache = None
    assert service._get_fresh_installed_mods_scan() is None


def test_invalidate_installed_mods_cache_resets_state() -> None:
    """Invalidation clears cache and timestamp."""
    service = _service()
    service._installed_mods_scan_cache = {"1"}
    service._installed_mods_scan_time = 123.0

    service.invalidate_installed_mods_cache()

    assert service._installed_mods_scan_cache is None
    assert service._installed_mods_scan_time == 0.0


# Installed-mods scan metrics


@pytest.mark.asyncio
async def test_get_installed_mods_exposes_scan_metrics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """last_scan_metrics reports duration, libraries scanned and mods found."""
    steamapps = tmp_path / "steam" / "steamapps"
    steamapps.mkdir(parents=True)
    workshop_dir = steamapps / "workshop" / "content" / "221100"
    workshop_dir.mkdir(parents=True)

    valid_mod = workshop_dir / "123456"
    valid_mod.mkdir()
    (valid_mod / "meta.cpp").write_text("publishedid=1", encoding="utf-8")

    service = _service(prefs_data={"steamapps_path": str(steamapps)})
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        lambda p: True,
    )
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.validate_parsed_path",
        lambda p: Path(p) if p else None,
    )

    mods = await service.get_installed_mods()
    assert mods == {"123456"}

    metrics = service.last_scan_metrics
    assert metrics.mods_found == 1
    assert metrics.libraries_scanned == 1
    assert metrics.duration_seconds >= 0.0
    assert metrics.errors == {}


@pytest.mark.asyncio
async def test_get_installed_mods_cancellation_stops_early(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cancelled token stops the scan between libraries."""
    steamapps = tmp_path / "steam" / "steamapps"
    steamapps.mkdir(parents=True)
    workshop_dir = steamapps / "workshop" / "content" / "221100"
    workshop_dir.mkdir(parents=True)

    valid_mod = workshop_dir / "123456"
    valid_mod.mkdir()
    (valid_mod / "meta.cpp").write_text("publishedid=1", encoding="utf-8")

    service = _service(prefs_data={"steamapps_path": str(steamapps)})
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        lambda p: True,
    )
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.validate_parsed_path",
        lambda p: Path(p) if p else None,
    )

    # Token already cancelled: scan must not read the disk.
    cancelled_token = MagicMock()
    cancelled_token.is_cancelled = True

    mods = await service.get_installed_mods(cancellation_token=cancelled_token)
    assert mods == set()

    # Metrics must still be recorded (libraries_scanned stays 0 due to early abort).
    metrics = service.last_scan_metrics
    assert metrics.mods_found == 0
    assert metrics.libraries_scanned == 0


@pytest.mark.asyncio
async def test_get_installed_mods_cancelled_scan_does_not_poison_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cancelled scan must not store partial results in the TTL cache."""
    steamapps = tmp_path / "steam" / "steamapps"
    steamapps.mkdir(parents=True)
    workshop_dir = steamapps / "workshop" / "content" / "221100"
    workshop_dir.mkdir(parents=True)

    valid_mod = workshop_dir / "123456"
    valid_mod.mkdir()
    (valid_mod / "meta.cpp").write_text("publishedid=1", encoding="utf-8")

    service = _service(prefs_data={"steamapps_path": str(steamapps)})
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        lambda p: True,
    )
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.validate_parsed_path",
        lambda p: Path(p) if p else None,
    )

    # Cancelled scan: returns empty but must not cache it.
    cancelled_token = MagicMock()
    cancelled_token.is_cancelled = True
    mods = await service.get_installed_mods(cancellation_token=cancelled_token)
    assert mods == set()

    # Cache must NOT contain an empty set: a fresh call must rescan the disk.
    assert service._installed_mods_scan_cache is None
    assert service._installed_mods_scan_time == 0.0

    # Follow-up call without token must find the real mod.
    mods = await service.get_installed_mods()
    assert mods == {"123456"}
    assert service.last_scan_metrics.mods_found == 1


@pytest.mark.asyncio
async def test_get_installed_mods_path_guard_rejects_traversal_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Non-numeric directory names (potential traversal) are rejected."""
    steamapps = tmp_path / "steam" / "steamapps"
    steamapps.mkdir(parents=True)
    workshop_dir = steamapps / "workshop" / "content" / "221100"
    workshop_dir.mkdir(parents=True)

    traversal_mod = workshop_dir / "not_a_mod_id"
    traversal_mod.mkdir()
    (traversal_mod / "meta.cpp").write_text("publishedid=1", encoding="utf-8")

    valid_mod = workshop_dir / "123456"
    valid_mod.mkdir()
    (valid_mod / "meta.cpp").write_text("publishedid=1", encoding="utf-8")

    service = _service(prefs_data={"steamapps_path": str(steamapps)})
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        lambda p: True,
    )
    monkeypatch.setattr(
        "core.services.steam.steam_path_resolver.validate_parsed_path",
        lambda p: Path(p) if p else None,
    )

    mods = await service.get_installed_mods()
    assert mods == {"123456"}
    assert "not_a_mod_id" not in mods
