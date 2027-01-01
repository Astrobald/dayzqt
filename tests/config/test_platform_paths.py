"""Unit tests for core.config.platform_paths.PlatformPaths."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.config.platform_paths import PlatformPaths, resolve_app_name
from core.utils.exceptions import ConfigError

XDG_VARS = (
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_CACHE_HOME",
    "XDG_STATE_HOME",
    "XDG_RUNTIME_DIR",
    "APPDATA",
    "LOCALAPPDATA",
    "TEMP",
)


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in XDG_VARS:
        monkeypatch.delenv(name, raising=False)


class TestXdgValidation:
    def test_rejects_relative_path(
        self, monkeypatch: pytest.MonkeyPatch, clean_env: None
    ) -> None:
        monkeypatch.setenv("XDG_CONFIG_HOME", "relative/path")
        with pytest.raises(ConfigError, match="must be an absolute path"):
            PlatformPaths.get_user_config_dir()

    def test_rejects_traversal(
        self, monkeypatch: pytest.MonkeyPatch, clean_env: None
    ) -> None:
        monkeypatch.setenv("XDG_CONFIG_HOME", "/home/user/../etc")
        with pytest.raises(ConfigError, match=r"\.\."):
            PlatformPaths.get_user_config_dir()

    def test_creates_directory(
        self,
        monkeypatch: pytest.MonkeyPatch,
        clean_env: None,
        tmp_path: Path,
    ) -> None:
        base = tmp_path / "cfg"
        monkeypatch.setenv("XDG_CONFIG_HOME", str(base))
        result = PlatformPaths.get_user_config_dir()
        assert result == base / PlatformPaths.APP_NAME
        assert base.exists()

    def test_permission_error(
        self, monkeypatch: pytest.MonkeyPatch, clean_env: None
    ) -> None:
        monkeypatch.setenv("XDG_CONFIG_HOME", str(Path("/root/denied")))
        monkeypatch.setattr(
            Path, "mkdir", lambda *a, **kw: (_ for _ in ()).throw(PermissionError())
        )
        with pytest.raises(ConfigError, match="Permission denied"):
            PlatformPaths.get_user_config_dir()

    def test_os_error(self, monkeypatch: pytest.MonkeyPatch, clean_env: None) -> None:
        monkeypatch.setenv("XDG_CONFIG_HOME", str(Path("/root/denied")))
        monkeypatch.setattr(
            Path, "mkdir", lambda *a, **kw: (_ for _ in ()).throw(OSError("Disk"))
        )
        with pytest.raises(ConfigError, match="Failed to create directory"):
            PlatformPaths.get_user_config_dir()

    def test_runtime_rejects_relative(
        self, monkeypatch: pytest.MonkeyPatch, clean_env: None
    ) -> None:
        monkeypatch.setenv("XDG_RUNTIME_DIR", "relative/run")
        with pytest.raises(ConfigError):
            PlatformPaths.get_user_runtime_dir()

    def test_runtime_rejects_traversal(
        self, monkeypatch: pytest.MonkeyPatch, clean_env: None
    ) -> None:
        monkeypatch.setenv("XDG_RUNTIME_DIR", "/tmp/../etc")
        with pytest.raises(ConfigError):
            PlatformPaths.get_user_runtime_dir()


class TestPlatformDefaults:
    def test_windows_defaults(
        self,
        monkeypatch: pytest.MonkeyPatch,
        clean_env: None,
        tmp_path: Path,
    ) -> None:
        home = tmp_path / "home"
        home.mkdir()
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.setattr("sys.platform", "win32")
        assert PlatformPaths._get_windows_default("XDG_DATA_HOME") == (
            home / "AppData" / "Roaming"
        )
        assert PlatformPaths._get_windows_default("XDG_CACHE_HOME") == (
            home / "AppData" / "Local"
        )
        assert PlatformPaths._get_windows_default("XDG_STATE_HOME") == (
            home / "AppData" / "Local"
        )
        assert PlatformPaths._get_windows_default("XDG_OTHER") == home

    def test_windows_defaults_with_env(
        self, monkeypatch: pytest.MonkeyPatch, clean_env: None, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
        monkeypatch.setenv("TEMP", str(tmp_path / "temp"))
        assert PlatformPaths._get_windows_default("XDG_DATA_HOME") == (
            tmp_path / "roaming"
        )
        assert PlatformPaths._get_windows_default("XDG_CACHE_HOME") == (
            tmp_path / "local"
        )
        assert PlatformPaths._get_windows_default("XDG_RUNTIME_DIR") == (
            tmp_path / "temp"
        )

    def test_windows_defaults_platform_getters(
        self,
        monkeypatch: pytest.MonkeyPatch,
        clean_env: None,
        tmp_path: Path,
    ) -> None:
        home = tmp_path / "home"
        home.mkdir()
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.setenv("TEMP", str(tmp_path / "temp"))
        monkeypatch.setattr("sys.platform", "win32")
        assert PlatformPaths.get_user_data_dir() == (
            home / "AppData" / "Roaming" / PlatformPaths.APP_NAME
        )
        assert PlatformPaths.get_user_state_dir() == (
            home / "AppData" / "Local" / PlatformPaths.APP_NAME
        )
        assert PlatformPaths.get_user_runtime_dir() == (
            tmp_path / "temp" / PlatformPaths.APP_NAME
        )

    def test_macos_defaults(
        self,
        monkeypatch: pytest.MonkeyPatch,
        clean_env: None,
        tmp_path: Path,
    ) -> None:
        home = tmp_path / "home"
        home.mkdir()
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.setattr("sys.platform", "darwin")
        assert PlatformPaths._get_macos_default("XDG_DATA_HOME") == (
            home / "Library" / "Application Support"
        )
        assert PlatformPaths._get_macos_default("XDG_CONFIG_HOME") == (
            home / "Library" / "Application Support"
        )
        assert PlatformPaths._get_macos_default("XDG_CACHE_HOME") == (
            home / "Library" / "Caches"
        )
        assert PlatformPaths._get_macos_default("XDG_STATE_HOME") == (
            home / "Library" / "Application Support"
        )
        assert PlatformPaths._get_macos_default("XDG_RUNTIME_DIR") == Path("/tmp")
        assert PlatformPaths._get_macos_default("XDG_OTHER") == home

    def test_macos_defaults_platform_getters(
        self,
        monkeypatch: pytest.MonkeyPatch,
        clean_env: None,
        tmp_path: Path,
    ) -> None:
        home = tmp_path / "home"
        home.mkdir()
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.setattr("sys.platform", "darwin")
        assert PlatformPaths.get_user_data_dir() == (
            home / "Library" / "Application Support" / PlatformPaths.APP_NAME
        )
        assert PlatformPaths.get_user_cache_dir() == (
            home / "Library" / "Caches" / PlatformPaths.APP_NAME
        )
        assert PlatformPaths.get_user_runtime_dir() == (
            Path("/tmp") / PlatformPaths.APP_NAME
        )

    def test_linux_default_data_dir(
        self,
        monkeypatch: pytest.MonkeyPatch,
        clean_env: None,
        tmp_path: Path,
    ) -> None:
        home = tmp_path / "home"
        home.mkdir()
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.setattr("sys.platform", "linux")
        assert PlatformPaths.get_user_data_dir() == (
            home / ".local" / "share" / PlatformPaths.APP_NAME
        )

    def test_linux_runtime_tmp_fallback(
        self, monkeypatch: pytest.MonkeyPatch, clean_env: None
    ) -> None:
        monkeypatch.setattr("sys.platform", "linux")
        monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
        monkeypatch.setattr("os.getuid", lambda: 99999)
        assert PlatformPaths.get_user_runtime_dir() == (
            Path("/tmp") / PlatformPaths.APP_NAME
        )

    def test_resolve_app_name_rejects_unsafe(self) -> None:
        assert resolve_app_name("../evil") == "dayzqt"
        assert resolve_app_name("valid-name_1") == "valid-name_1"


class TestGettersLayout:
    def test_linux_layout(
        self,
        monkeypatch: pytest.MonkeyPatch,
        clean_env: None,
        tmp_path: Path,
    ) -> None:
        monkeypatch.setattr("sys.platform", "linux")
        monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
        monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
        monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
        name = PlatformPaths.APP_NAME
        data = tmp_path / "data" / name
        cfg = tmp_path / "cfg" / name
        cache = tmp_path / "cache" / name
        state = tmp_path / "state" / name
        run = tmp_path / "run" / name

        assert PlatformPaths.get_user_data_dir() == data
        assert PlatformPaths.get_user_config_dir() == cfg
        assert PlatformPaths.get_user_cache_dir() == cache
        assert PlatformPaths.get_user_state_dir() == state
        assert PlatformPaths.get_user_runtime_dir() == run
        assert PlatformPaths.get_user_log_dir() == data / "logs"
        assert PlatformPaths.get_user_log_dir().exists()
        assert PlatformPaths.get_geolocation_dir() == data / "geolocation"
        assert PlatformPaths.get_geolocation_dir().exists()
        assert PlatformPaths.get_mods_dir() == data / "mods"
        assert PlatformPaths.get_mods_dir().exists()
        assert PlatformPaths.get_config_path() == cfg / "config.json"
        assert PlatformPaths.get_favorites_path() == data / "favorites.json"
        assert PlatformPaths.get_tags_path() == state / "tags.json"
        assert PlatformPaths.get_fallback_favorites_path() == (
            state / "fallback_favorites.json"
        )
        assert PlatformPaths.get_recent_visits_path() == state / "recent_visits.json"
        assert PlatformPaths.get_workshop_versions_path() == (
            state / "workshop_versions.txt"
        )
        assert PlatformPaths.get_database_path() == cache / "cache.db"
        assert PlatformPaths.get_log_file_path() == data / "logs" / "dayzqt.log"

    def test_ensure_dir_creates_tree(self, tmp_path: Path) -> None:
        target = tmp_path / "a" / "b"
        assert PlatformPaths.ensure_dir(target) == target
        assert target.is_dir()

    def test_steamapps_dir_delegates(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from core.config.default_config import DefaultConfig

        monkeypatch.setattr(
            DefaultConfig,
            "get_default_steamapps_path",
            classmethod(lambda cls: str(Path("/steam/steamapps"))),
        )
        assert PlatformPaths.get_steamapps_dir() == Path("/steam/steamapps")
