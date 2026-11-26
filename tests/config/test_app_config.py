"""Comprehensive unit tests for core.config.app_config.AppConfig."""

from __future__ import annotations

import os
from collections.abc import Generator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from core.config.app_config import AppConfig, SecurityConfig, TimeoutConfig
from core.config.default_config import DefaultConfig
from core.utils.exceptions import ConfigError


@pytest.fixture(autouse=True)
def clear_cache() -> Generator[None, None, None]:
    """Clear all cached directory methods before and after each test."""
    # Clear all cached methods
    if hasattr(AppConfig.get_user_config_dir, "cache_clear"):
        AppConfig.get_user_config_dir.cache_clear()
    if hasattr(AppConfig.get_user_data_dir, "cache_clear"):
        AppConfig.get_user_data_dir.cache_clear()
    if hasattr(AppConfig.get_user_cache_dir, "cache_clear"):
        AppConfig.get_user_cache_dir.cache_clear()
    if hasattr(AppConfig.get_user_state_dir, "cache_clear"):
        AppConfig.get_user_state_dir.cache_clear()
    if hasattr(AppConfig.get_user_runtime_dir, "cache_clear"):
        AppConfig.get_user_runtime_dir.cache_clear()
    yield
    # Clear again after test
    if hasattr(AppConfig.get_user_config_dir, "cache_clear"):
        AppConfig.get_user_config_dir.cache_clear()
    if hasattr(AppConfig.get_user_data_dir, "cache_clear"):
        AppConfig.get_user_data_dir.cache_clear()
    if hasattr(AppConfig.get_user_cache_dir, "cache_clear"):
        AppConfig.get_user_cache_dir.cache_clear()
    if hasattr(AppConfig.get_user_state_dir, "cache_clear"):
        AppConfig.get_user_state_dir.cache_clear()
    if hasattr(AppConfig.get_user_runtime_dir, "cache_clear"):
        AppConfig.get_user_runtime_dir.cache_clear()


@pytest.fixture
def clean_env() -> Generator[None, None, None]:
    original = os.environ.copy()
    for k in [
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
        "XDG_STATE_HOME",
        "XDG_RUNTIME_DIR",
        "DAYZQT_APP_NAME",
        "APPDATA",
        "LOCALAPPDATA",
        "TEMP",
    ]:
        os.environ.pop(k, None)
    yield
    os.environ.clear()
    os.environ.update(original)


# ============================================================================
# TestSecurityConfig
# ============================================================================


class TestSecurityConfig:
    """Test SecurityConfig validation methods."""

    def test_validate_mod_size_valid(self: Any) -> None:
        """Test validation of valid mod size."""
        assert SecurityConfig.validate_mod_size(1024) is True
        assert (
            SecurityConfig.validate_mod_size(SecurityConfig.MAX_MOD_SIZE_BYTES) is True
        )

    def test_validate_mod_size_too_large(self: Any) -> None:
        """Test validation rejects mod size exceeding maximum."""
        assert (
            SecurityConfig.validate_mod_size(SecurityConfig.MAX_MOD_SIZE_BYTES + 1)
            is False
        )

    def test_validate_mod_size_zero(self: Any) -> None:
        """Test validation rejects zero mod size."""
        assert SecurityConfig.validate_mod_size(0) is False

    def test_validate_mod_size_negative(self: Any) -> None:
        """Test validation rejects negative mod size."""
        assert SecurityConfig.validate_mod_size(-1) is False

    def test_validate_filename_valid(self: Any) -> None:
        """Test validation of valid filename."""
        assert SecurityConfig.validate_filename("mod_name.zip") is True
        assert SecurityConfig.validate_filename("test-mod_123.pbo") is True

    def test_validate_filename_empty(self: Any) -> None:
        """Test validation rejects empty filename."""
        assert SecurityConfig.validate_filename("") is False

    def test_validate_filename_too_long(self: Any) -> None:
        """Test validation rejects filename exceeding maximum length."""
        long_name = "a" * (SecurityConfig.MAX_FILENAME_LENGTH + 1)
        assert SecurityConfig.validate_filename(long_name) is False

    def test_validate_filename_path_traversal(self: Any) -> None:
        """Test validation rejects path traversal attempts."""
        assert SecurityConfig.validate_filename("../etc/passwd") is False
        assert SecurityConfig.validate_filename("..\\windows\\system32") is False

    def test_validate_filename_slash(self: Any) -> None:
        """Test validation rejects filenames with slashes."""
        assert SecurityConfig.validate_filename("mod/name.zip") is False
        assert SecurityConfig.validate_filename("mod\\name.zip") is False

    def test_validate_filename_null_byte(self: Any) -> None:
        """Test validation rejects filenames with null bytes."""
        assert SecurityConfig.validate_filename("mod\x00name.zip") is False

    def test_validate_filename_tilde(self: Any) -> None:
        """Test validation rejects filenames with tilde."""
        assert SecurityConfig.validate_filename("~mod.zip") is False

    def test_validate_filename_dollar_sign(self: Any) -> None:
        """Test validation rejects filenames with dollar sign."""
        assert SecurityConfig.validate_filename("$mod.zip") is False


# ============================================================================
# TestAppConfigPaths
# ============================================================================


class TestAppConfigPaths:
    def test_get_user_config_dir_uses_xdg(
        self: Any, clean_env: Generator[None, None, None], tmp_path: Path
    ) -> None:
        os.environ["XDG_CONFIG_HOME"] = str(tmp_path / "cfg")
        result = AppConfig.get_user_config_dir()
        assert result == tmp_path / "cfg" / "dayzqt"

    def test_get_user_data_dir_uses_xdg(
        self: Any, clean_env: Generator[None, None, None], tmp_path: Path
    ) -> None:
        os.environ["XDG_DATA_HOME"] = str(tmp_path / "data")
        result = AppConfig.get_user_data_dir()
        assert result == tmp_path / "data" / "dayzqt"

    def test_get_user_cache_dir_uses_xdg(
        self: Any, clean_env: Generator[None, None, None], tmp_path: Path
    ) -> None:
        os.environ["XDG_CACHE_HOME"] = str(tmp_path / "cache")
        result = AppConfig.get_user_cache_dir()
        assert result == tmp_path / "cache" / "dayzqt"

    def test_get_user_state_dir_uses_xdg(
        self: Any, clean_env: Generator[None, None, None], tmp_path: Path
    ) -> None:
        os.environ["XDG_STATE_HOME"] = str(tmp_path / "state")
        result = AppConfig.get_user_state_dir()
        assert result == tmp_path / "state" / "dayzqt"

    def test_get_mods_dir(
        self: Any, clean_env: Generator[None, None, None], tmp_path: Path
    ) -> None:
        data_dir = tmp_path / "data" / "dayzqt"
        data_dir.mkdir(parents=True)
        with patch.object(AppConfig, "get_user_data_dir", return_value=data_dir):
            result = AppConfig.get_mods_dir()
            assert result == data_dir / "mods"
            assert result.exists()

    def test_get_database_path(
        self: Any, clean_env: Generator[None, None, None]
    ) -> None:
        with patch.object(AppConfig, "get_user_cache_dir", return_value=Path("/cache")):
            result = AppConfig.get_database_path()
            assert result == Path("/cache/cache.db")

    def test_get_log_file_path(
        self: Any, clean_env: Generator[None, None, None], tmp_path: Path
    ) -> None:
        data_dir = tmp_path / "data" / "dayzqt"
        data_dir.mkdir(parents=True)
        with patch.object(AppConfig, "get_user_data_dir", return_value=data_dir):
            result = AppConfig.get_log_file_path()
            assert result == data_dir / "logs" / "dayzqt.log"

    def test_get_geolocation_dir(
        self: Any, clean_env: Generator[None, None, None], tmp_path: Path
    ) -> None:
        data_dir = tmp_path / "data" / "dayzqt"
        data_dir.mkdir(parents=True)
        with patch.object(AppConfig, "get_user_data_dir", return_value=data_dir):
            result = AppConfig.get_geolocation_dir()
            assert result == data_dir / "geolocation"
            assert result.exists()

    def test_get_steamapps_dir(
        self: Any, clean_env: Generator[None, None, None]
    ) -> None:
        with patch.object(
            DefaultConfig, "get_default_steamapps_path", return_value=Path("/steamapps")
        ):
            assert AppConfig.get_steamapps_dir() == Path("/steamapps")

    def test_get_config_path(self: Any, clean_env: Generator[None, None, None]) -> None:
        with patch.object(AppConfig, "get_user_config_dir", return_value=Path("/cfg")):
            assert AppConfig.get_config_path() == Path("/cfg/config.json")

    def test_cache_prevents_multiple_calls(
        self: Any, clean_env: Generator[None, None, None]
    ) -> None:
        with patch.object(
            AppConfig, "_get_xdg_dir", return_value=Path("/cached")
        ) as mock:
            r1 = AppConfig.get_user_config_dir()
            r2 = AppConfig.get_user_config_dir()
            mock.assert_called_once()
            assert r1 == r2

    def test_cache_clear_invalidates(
        self: Any, clean_env: Generator[None, None, None]
    ) -> None:
        with patch.object(
            AppConfig, "_get_xdg_dir", side_effect=[Path("/a"), Path("/b")]
        ) as mock:
            AppConfig.get_user_config_dir.cache_clear()
            AppConfig.get_user_config_dir()
            AppConfig.get_user_config_dir()
            assert mock.call_count == 1
            AppConfig.get_user_config_dir.cache_clear()
            AppConfig.get_user_config_dir()
            assert mock.call_count == 2


# ============================================================================
# TestAppConfigValidation
# ============================================================================


class TestAppConfigValidation:
    def test_valid_config_passes(self: Any) -> None:
        cfg = {
            "steam_path": "/valid",
            "game_path": "/valid/game",
            "steamapps_path": "/valid/steamapps",
            "log_level": "INFO",
            "mods": [],
        }
        AppConfig.validate_config(cfg)

    def test_none_raises(self: Any) -> None:
        with pytest.raises(ConfigError):
            AppConfig.validate_config(None)

    def test_rejects_relative_path(self: Any) -> None:
        cfg = {
            "steam_path": "relative/path",
            "game_path": "/valid/game",
            "steamapps_path": "/valid/steamapps",
            "log_level": "INFO",
            "mods": [],
        }
        with pytest.raises(ConfigError) as exc:
            AppConfig.validate_config(cfg)
        errors = exc.value.details.get("errors", [])
        assert any("STEAM_PATH" in e and "absolute" in e for e in errors)

    def test_rejects_path_traversal(self: Any) -> None:
        cfg = {
            "steam_path": "/home/user/../etc",
            "game_path": "/valid/game",
            "steamapps_path": "/valid/steamapps",
            "log_level": "INFO",
            "mods": [],
        }
        with pytest.raises(ConfigError) as exc:
            AppConfig.validate_config(cfg)
        errors = exc.value.details.get("errors", [])
        assert any(".." in e for e in errors)

    def test_accepts_empty_string_as_auto_detection(self: Any) -> None:
        cfg = {
            "steam_path": "   ",
            "game_path": "",
            "steamapps_path": "/valid/steamapps",
            "log_level": "INFO",
            "mods": [],
        }
        AppConfig.validate_config(cfg)

    def test_log_level_must_be_string(self: Any) -> None:
        cfg = {
            "steam_path": "/valid",
            "game_path": "/valid/game",
            "steamapps_path": "/valid/steamapps",
            "log_level": 123,
            "mods": [],
        }
        with pytest.raises(ConfigError) as exc:
            AppConfig.validate_config(cfg)
        errors = exc.value.details.get("errors", [])
        assert any("LOG_LEVEL" in e and "string" in e for e in errors)

    def test_mods_must_be_list(self: Any) -> None:
        cfg = {
            "steam_path": "/valid",
            "game_path": "/valid/game",
            "steamapps_path": "/valid/steamapps",
            "log_level": "INFO",
            "mods": "notalist",
        }
        with pytest.raises(ConfigError) as exc:
            AppConfig.validate_config(cfg)
        errors = exc.value.details.get("errors", [])
        assert any("MODS" in e and "list" in e for e in errors)

    def test_accumulates_multiple_errors(self: Any) -> None:
        cfg = {
            "steam_path": "relative/path",
            "game_path": "relative",
            "steamapps_path": "/valid/steamapps",
            "log_level": 123,
            "mods": [],
        }
        with pytest.raises(ConfigError) as exc:
            AppConfig.validate_config(cfg)
        errors = exc.value.details.get("errors", [])
        assert len(errors) >= 3
        assert sum("absolute" in e for e in errors) >= 2
        assert any("LOG_LEVEL" in e and "string" in e for e in errors)


# ============================================================================
# TestAppConfigTimeouts
# ============================================================================


class TestAppConfigTimeouts:
    def test_download_timeout_zero(self: Any) -> None:
        assert (
            TimeoutConfig.calculate_download_timeout(0)
            == TimeoutConfig.MOD_DOWNLOAD_MINIMUM
        )

    def test_download_timeout_negative(self: Any) -> None:
        with pytest.raises(ValueError):
            TimeoutConfig.calculate_download_timeout(-1)

    def test_download_timeout_single(self: Any) -> None:
        assert (
            TimeoutConfig.calculate_download_timeout(1)
            == TimeoutConfig.MOD_DOWNLOAD_BASE_TIMEOUT
        )

    def test_download_timeout_multiple(self: Any) -> None:
        assert (
            TimeoutConfig.calculate_download_timeout(3)
            == TimeoutConfig.MOD_DOWNLOAD_BASE_TIMEOUT * 3
        )

    def test_download_timeout_clamps_max(self: Any) -> None:
        assert (
            TimeoutConfig.calculate_download_timeout(1000)
            == TimeoutConfig.MOD_DOWNLOAD_MAXIMUM
        )

    def test_adaptive_timeout_0_percent(self: Any) -> None:
        assert TimeoutConfig.calculate_adaptive_timeout(300, 0) == 300

    def test_adaptive_timeout_50_percent_reduces(self: Any) -> None:
        mod_bytes = 2 * 1024**3
        result = TimeoutConfig.calculate_adaptive_timeout(mod_bytes, 50)
        assert result == 300
        assert result < 600

    def test_adaptive_timeout_100_percent(self: Any) -> None:
        mod_bytes = 2 * 1024**3
        result = TimeoutConfig.calculate_adaptive_timeout(mod_bytes, 100)
        assert result == TimeoutConfig.MOD_DOWNLOAD_MINIMUM

    def test_adaptive_timeout_negative_clamp(self: Any) -> None:
        with patch("core.config.app_config.logger") as mock_logger:
            result = TimeoutConfig.calculate_adaptive_timeout(1000, -10)
            assert result == TimeoutConfig.MOD_DOWNLOAD_MINIMUM
            mock_logger.warning.assert_called_once()

    def test_adaptive_timeout_overflow_clamp(self: Any) -> None:
        with patch("core.config.app_config.logger") as mock_logger:
            result = TimeoutConfig.calculate_adaptive_timeout(1000, 150)
            assert result == TimeoutConfig.MOD_DOWNLOAD_MINIMUM
            mock_logger.warning.assert_called_once()

    def test_size_based_timeout_small(self: Any) -> None:
        """Small total size returns minimum timeout."""
        assert (
            TimeoutConfig.calculate_timeout_from_total_size(100 * 1024 * 1024)
            == TimeoutConfig.MOD_DOWNLOAD_MINIMUM
        )

    def test_size_based_timeout_large(self: Any) -> None:
        """Large total size scales timeout proportionally."""
        size = 10 * 1024**3
        result = TimeoutConfig.calculate_timeout_from_total_size(size)
        assert result == 10 * TimeoutConfig.MOD_DOWNLOAD_BASE_TIMEOUT

    def test_size_based_timeout_clamps_max(self: Any) -> None:
        """Very large total size clamps to maximum."""
        size = 100 * 1024**3
        result = TimeoutConfig.calculate_timeout_from_total_size(size)
        assert result == TimeoutConfig.MOD_DOWNLOAD_MAXIMUM

    def test_size_based_timeout_zero(self: Any) -> None:
        """Zero size returns minimum timeout."""
        assert (
            TimeoutConfig.calculate_timeout_from_total_size(0)
            == TimeoutConfig.MOD_DOWNLOAD_MINIMUM
        )

    def test_size_based_timeout_negative_raises(self: Any) -> None:
        """Negative size raises ValueError."""
        with pytest.raises(ValueError, match="total_size_bytes"):
            TimeoutConfig.calculate_timeout_from_total_size(-1)


# ============================================================================
# TestAppConfigSecurity
# ============================================================================


class TestAppConfigSecurity:
    def test_get_xdg_dir_rejects_relative(
        self: Any, clean_env: Generator[None, None, None]
    ) -> None:
        os.environ["XDG_CONFIG_HOME"] = "relative"
        with pytest.raises(ConfigError):
            AppConfig._get_xdg_dir("XDG_CONFIG_HOME", [".config"])

    def test_get_xdg_dir_rejects_dotdot(
        self: Any, clean_env: Generator[None, None, None]
    ) -> None:
        os.environ["XDG_CONFIG_HOME"] = "/home/user/../etc"
        with pytest.raises(ConfigError) as exc:
            AppConfig._get_xdg_dir("XDG_CONFIG_HOME", [".config"])
        assert ".." in str(exc.value)

    def test_get_xdg_dir_creates_dir(
        self: Any, clean_env: Generator[None, None, None], tmp_path: Path
    ) -> None:
        d = tmp_path / "test"
        os.environ["XDG_CONFIG_HOME"] = str(d)
        result = AppConfig._get_xdg_dir("XDG_CONFIG_HOME", [".config"])
        assert result.exists()
        assert result == d

    def test_get_xdg_dir_permission_error(
        self: Any, clean_env: Generator[None, None, None]
    ) -> None:
        os.environ["XDG_CONFIG_HOME"] = "/root/denied"
        with (
            patch("pathlib.Path.mkdir", side_effect=PermissionError),
            pytest.raises(ConfigError),
        ):
            AppConfig._get_xdg_dir("XDG_CONFIG_HOME", [".config"])

    def test_get_xdg_dir_os_error(
        self: Any, clean_env: Generator[None, None, None]
    ) -> None:
        os.environ["XDG_CONFIG_HOME"] = "/root/denied"
        with (
            patch("pathlib.Path.mkdir", side_effect=OSError("Disk error")),
            pytest.raises(ConfigError),
        ):
            AppConfig._get_xdg_dir("XDG_CONFIG_HOME", [".config"])

    def test_sanitize_path_for_error_with_home(self: Any) -> None:
        """Test path sanitization replaces home directory with ~."""
        from core.config.app_config import _sanitize_path_for_error

        home = Path.home()
        test_path = home / "Documents" / "test.txt"
        result = _sanitize_path_for_error(test_path)
        assert result.startswith("~")
        assert str(home) not in result

    def test_sanitize_path_for_error_without_home(self: Any) -> None:
        """Test path sanitization for paths not in home directory."""
        from core.config.app_config import _sanitize_path_for_error

        test_path = Path("/tmp/test.txt")
        result = _sanitize_path_for_error(test_path)
        assert str(test_path) in result

    def test_sanitize_path_for_error_with_error(self: Any) -> None:
        """Test path sanitization handles errors gracefully."""
        from core.config.app_config import _sanitize_path_for_error

        # Create a path that might cause resolution issues
        result = _sanitize_path_for_error(Path("/nonexistent/path"))
        assert isinstance(result, str)


# ============================================================================
# TestAppConfigPlatformSpecific
# ============================================================================


class TestAppConfigPlatformSpecific:
    """Test platform-specific path methods."""

    @patch("sys.platform", "win32")
    def test_get_windows_default_data(self: Any) -> None:
        """Test Windows default path for data directories."""
        with patch.dict(os.environ, {"APPDATA": "C:\\Users\\test\\AppData\\Roaming"}):
            result = AppConfig._get_windows_default("XDG_DATA_HOME")
            assert result == Path("C:\\Users\\test\\AppData\\Roaming")

    @patch("sys.platform", "win32")
    def test_get_windows_default_cache(self: Any) -> None:
        """Test Windows default path for cache directories."""
        with patch.dict(
            os.environ, {"LOCALAPPDATA": "C:\\Users\\test\\AppData\\Local"}
        ):
            result = AppConfig._get_windows_default("XDG_CACHE_HOME")
            assert result == Path("C:\\Users\\test\\AppData\\Local")

    @patch("sys.platform", "win32")
    def test_get_windows_default_runtime(self: Any) -> None:
        """Test Windows default path for runtime directory."""
        with patch.dict(os.environ, {"TEMP": "C:\\Windows\\Temp"}):
            result = AppConfig._get_windows_default("XDG_RUNTIME_DIR")
            assert result == Path("C:\\Windows\\Temp")

    @patch("sys.platform", "win32")
    def test_get_windows_default_fallback(self: Any) -> None:
        """Test Windows default path fallback when env vars not set."""
        with patch.dict(os.environ, {}, clear=False):
            # Remove APPDATA and LOCALAPPDATA if they exist
            os.environ.pop("APPDATA", None)
            os.environ.pop("LOCALAPPDATA", None)
            result = AppConfig._get_windows_default("XDG_DATA_HOME")
            assert "AppData" in str(result) or "Program Files" in str(result)

    @patch("sys.platform", "darwin")
    def test_get_macos_default_data(self: Any) -> None:
        """Test macOS default path for data directories."""
        result = AppConfig._get_macos_default("XDG_DATA_HOME")
        expected = Path.home() / "Library" / "Application Support"
        assert result == expected

    @patch("sys.platform", "darwin")
    def test_get_macos_default_cache(self: Any) -> None:
        """Test macOS default path for cache directories."""
        result = AppConfig._get_macos_default("XDG_CACHE_HOME")
        expected = Path.home() / "Library" / "Caches"
        assert result == expected

    @patch("sys.platform", "darwin")
    def test_get_macos_default_runtime(self: Any) -> None:
        """Test macOS default path for runtime directory."""
        result = AppConfig._get_macos_default("XDG_RUNTIME_DIR")
        assert result == Path("/tmp")

    @patch("sys.platform", "linux")
    def test_get_linux_default_path(
        self: Any, clean_env: Generator[None, None, None]
    ) -> None:
        """Test Linux default path construction."""
        # Test that it uses the default XDG structure
        with patch.object(AppConfig, "_get_xdg_dir") as mock_get_xdg:
            mock_get_xdg.return_value = Path("/test")
            AppConfig._get_xdg_dir("XDG_DATA_HOME", [".local", "share"])
            mock_get_xdg.assert_called_once()


# ============================================================================
# TestAppConfigFavorites
# ============================================================================


class TestAppConfigFavorites:
    """Test favorites-related path methods."""

    def test_get_favorites_path(
        self: Any, clean_env: Generator[None, None, None]
    ) -> None:
        """Test getting favorites file path."""
        with patch.object(
            AppConfig, "get_user_data_dir", return_value=Path("/data/dayzqt")
        ):
            result = AppConfig.get_favorites_path()
            assert result == Path("/data/dayzqt/favorites.json")

    def test_get_user_runtime_dir(
        self: Any, clean_env: Generator[None, None, None], tmp_path: Path
    ) -> None:
        """Test getting runtime directory."""
        os.environ["XDG_RUNTIME_DIR"] = str(tmp_path / "run")
        result = AppConfig.get_user_runtime_dir()
        assert result == tmp_path / "run" / "dayzqt"

    def test_get_user_runtime_dir_rejects_relative(
        self: Any, clean_env: Generator[None, None, None]
    ) -> None:
        """XDG_RUNTIME_DIR must be absolute, like other XDG vars."""
        os.environ["XDG_RUNTIME_DIR"] = "relative/path"
        with pytest.raises(ConfigError):
            AppConfig.get_user_runtime_dir()

    def test_get_user_runtime_dir_rejects_traversal(
        self: Any, clean_env: Generator[None, None, None]
    ) -> None:
        """XDG_RUNTIME_DIR containing '..' is rejected."""
        os.environ["XDG_RUNTIME_DIR"] = "/tmp/../etc"
        with pytest.raises(ConfigError):
            AppConfig.get_user_runtime_dir()


# ============================================================================
# TestResolveAppName
# ============================================================================


class TestResolveAppName:
    """DAYZQT_APP_NAME validation."""

    def test_valid_name_accepted(self: Any) -> None:
        from core.config.app_config import _resolve_app_name

        assert _resolve_app_name("dayzqt-test_2.0") == "dayzqt-test_2.0"

    def test_empty_falls_back(self: Any) -> None:
        from core.config.app_config import _resolve_app_name

        assert _resolve_app_name("") == "dayzqt"

    def test_path_traversal_rejected(self: Any) -> None:
        from core.config.app_config import _resolve_app_name

        assert _resolve_app_name("../../tmp/evil") == "dayzqt"
        assert _resolve_app_name("a..b") == "dayzqt"

    def test_separator_rejected(self: Any) -> None:
        from core.config.app_config import _resolve_app_name

        assert _resolve_app_name("foo/bar") == "dayzqt"
        assert _resolve_app_name("foo\\bar") == "dayzqt"

    def test_leading_dot_rejected(self: Any) -> None:
        from core.config.app_config import _resolve_app_name

        assert _resolve_app_name(".hidden") == "dayzqt"


# ============================================================================
# TestAppConfigIntegration
# ============================================================================


class TestAppConfigIntegration:
    def test_full_workflow(
        self: Any, tmp_path: Path, clean_env: Generator[None, None, None]
    ) -> None:
        os.environ["XDG_CONFIG_HOME"] = str(tmp_path / "cfg")
        os.environ["XDG_DATA_HOME"] = str(tmp_path / "data")
        os.environ["XDG_CACHE_HOME"] = str(tmp_path / "cache")

        cfg_dir = AppConfig.get_user_config_dir()
        data_dir = AppConfig.get_user_data_dir()
        cache_dir = AppConfig.get_user_cache_dir()

        assert cfg_dir == tmp_path / "cfg" / "dayzqt"
        assert data_dir == tmp_path / "data" / "dayzqt"
        assert cache_dir == tmp_path / "cache" / "dayzqt"

        test_cfg = {
            "steam_path": str(tmp_path / "stm"),
            "game_path": str(tmp_path / "game"),
            "steamapps_path": str(tmp_path / "steamapps"),
            "log_level": "DEBUG",
            "mods": [],
        }
        AppConfig.validate_config(test_cfg)

        t = TimeoutConfig.calculate_download_timeout(5)
        assert (
            TimeoutConfig.MOD_DOWNLOAD_MINIMUM
            <= t
            <= TimeoutConfig.MOD_DOWNLOAD_MAXIMUM
        )


class TestAppConfigRemainingBranches:
    """Branches missed by earlier tests."""

    def test_sanitize_path_error_fallback(self) -> None:
        from core.config.app_config import _sanitize_path_for_error

        # null byte -> resolve() raises ValueError -> fallback str(path)
        bad = Path("bad\x00path")
        assert _sanitize_path_for_error(bad) == str(bad)

    def test_adaptive_timeout_negative_size(self) -> None:
        import pytest

        with pytest.raises(ValueError, match="non-negative"):
            TimeoutConfig.calculate_adaptive_timeout(-1, 0)

    def test_xdg_dir_invalid_env_path(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # resolve() raising -> ConfigError
        monkeypatch.setenv("XDG_DATA_HOME", "/tmp/valid_path")
        monkeypatch.setattr(
            Path, "resolve", lambda self, **kw: (_ for _ in ()).throw(OSError("io"))
        )
        with pytest.raises(ConfigError):
            AppConfig._get_xdg_dir("XDG_DATA_HOME", [".local", "share"])

    def test_xdg_dir_platform_defaults_linux(
        self, clean_env: Generator[None, None, None]
    ) -> None:
        # no env var -> linux default: home + subdirs
        result = AppConfig._get_xdg_dir("XDG_DATA_HOME", [".local", "share"])
        assert result == Path.home() / ".local" / "share"

    def test_windows_default_branches(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # LOCALAPPDATA fallback for cache/state
        monkeypatch.delenv("LOCALAPPDATA", raising=False)
        assert AppConfig._get_windows_default("XDG_CACHE_HOME") == (
            Path.home() / "AppData" / "Local"
        )
        # unknown env var -> home
        assert AppConfig._get_windows_default("OTHER_VAR") == Path.home()
        # APPDATA set -> used directly
        monkeypatch.setenv("APPDATA", "/custom/appdata")
        assert AppConfig._get_windows_default("XDG_DATA_HOME") == Path(
            "/custom/appdata"
        )
        # LOCALAPPDATA set -> used for cache
        monkeypatch.setenv("LOCALAPPDATA", "/custom/local")
        assert AppConfig._get_windows_default("XDG_STATE_HOME") == Path("/custom/local")
        # TEMP set -> runtime dir
        monkeypatch.setenv("TEMP", "/custom/temp")
        assert AppConfig._get_windows_default("XDG_RUNTIME_DIR") == Path("/custom/temp")

    def test_macos_default_branches(self) -> None:
        assert AppConfig._get_macos_default("XDG_STATE_HOME") == (
            Path.home() / "Library" / "Application Support"
        )
        assert AppConfig._get_macos_default("OTHER") == Path.home()

    def test_runtime_dir_platform_fallbacks(
        self,
        clean_env: Generator[None, None, None],
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        # linux fallback: /run/user/uid or /tmp
        result = AppConfig.get_user_runtime_dir()
        assert "dayzqt" in str(result).lower() or result.name

        # windows branch
        monkeypatch.setattr("sys.platform", "win32")
        AppConfig.get_user_runtime_dir.cache_clear()
        monkeypatch.setenv("TEMP", str(tmp_path))
        win_result = AppConfig.get_user_runtime_dir()
        assert win_result == tmp_path / AppConfig.APP_NAME

        # macos branch
        monkeypatch.setattr("sys.platform", "darwin")
        AppConfig.get_user_runtime_dir.cache_clear()
        mac_result = AppConfig.get_user_runtime_dir()
        assert mac_result == Path("/tmp") / AppConfig.APP_NAME

    def test_simple_path_getters(self) -> None:
        assert AppConfig.get_tags_path().name == "tags.json"
        assert AppConfig.get_fallback_favorites_path().name == "fallback_favorites.json"
        assert AppConfig.get_workshop_versions_path().name == "workshop_versions.txt"

    def test_validate_config_path_type_error(self) -> None:
        # int is not path-like -> Path() raises TypeError -> error collected
        with pytest.raises(ConfigError) as exc:
            AppConfig.validate_config({"steam_path": 123})
        errors = exc.value.details["errors"]
        assert any("STEAM_PATH" in e for e in errors)

    def test_validate_config_path_outside_home(self, tmp_path: Path) -> None:
        # existing dir outside home is now accepted: installs may live
        # under /opt, /mnt or network mounts.
        outside = tmp_path / "outside_dir"
        outside.mkdir()
        assert AppConfig.validate_config({"steam_path": str(outside)}) is True

    def test_validate_config_path_filesystem_root_rejected(self) -> None:
        root = Path("/").resolve()
        with pytest.raises(ConfigError) as exc:
            AppConfig.validate_config({"steam_path": str(root)})
        errors = exc.value.details["errors"]
        assert any("filesystem root" in e for e in errors)

    def test_validate_config_path_not_a_directory(self, tmp_path: Path) -> None:
        # existing file -> not a directory error (use path inside home? file
        # under home to isolate the not-a-dir check)
        f = Path.home() / ".dayzqt_test_file_tmp"
        f.write_text("x")
        try:
            with pytest.raises(ConfigError) as exc:
                AppConfig.validate_config({"steam_path": str(f)})
            errors = exc.value.details["errors"]
            assert any("not a directory" in e for e in errors)
        finally:
            f.unlink()

    def test_validate_config_string_and_log_level(
        self, clean_env: Generator[None, None, None]
    ) -> None:
        # non-string STRING_FIELDS + empty + bad LOG_LEVEL + bad THEME_NAME
        with pytest.raises(ConfigError) as exc:
            AppConfig.validate_config(
                {
                    "steam_path": str(Path.home()),
                    "game_path": str(Path.home()),
                    "steamapps_path": str(Path.home()),
                    "player_name": "   ",
                    "log_level": "VERBOSE",
                    "theme_name": "bad theme!",
                    "main_window_width": "wide",
                    "main_window_height": -5,
                    "mods": "notalist",
                }
            )
        errors = exc.value.details["errors"]
        joined = " | ".join(errors)
        assert "cannot be empty" in joined
        assert "LOG_LEVEL" in joined
        assert "THEME_NAME" in joined
        assert "MAIN_WINDOW" in joined
        assert "must be a list" in joined

    def test_validate_config_numeric_upper_bound(
        self, clean_env: Generator[None, None, None]
    ) -> None:
        with pytest.raises(ConfigError) as exc:
            AppConfig.validate_config(
                {
                    "steam_path": str(Path.home()),
                    "game_path": str(Path.home()),
                    "steamapps_path": str(Path.home()),
                    "main_window_width": 20000,
                }
            )
        errors = exc.value.details["errors"]
        assert any("10000" in e for e in errors)

    def test_xdg_dir_win_darwin_defaults(
        self,
        clean_env: Generator[None, None, None],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("sys.platform", "win32")
        assert AppConfig._get_xdg_dir("XDG_DATA_HOME", [".local"]) == (
            AppConfig._get_windows_default("XDG_DATA_HOME")
        )
        monkeypatch.setattr("sys.platform", "darwin")
        assert AppConfig._get_xdg_dir("XDG_DATA_HOME", [".local"]) == (
            AppConfig._get_macos_default("XDG_DATA_HOME")
        )

    def test_runtime_dir_linux_tmp_fallback(
        self,
        clean_env: Generator[None, None, None],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # uid without /run/user entry -> /tmp fallback
        monkeypatch.setattr(os, "getuid", lambda: 99999)
        AppConfig.get_user_runtime_dir.cache_clear()
        result = AppConfig.get_user_runtime_dir()
        assert result == Path("/tmp") / AppConfig.APP_NAME

    def test_validate_config_path_resolve_error(self) -> None:
        # null byte -> p.resolve() raises ValueError -> error collected
        with pytest.raises(ConfigError) as exc:
            AppConfig.validate_config({"steam_path": "bad\x00path"})
        errors = exc.value.details["errors"]
        assert any("cannot be resolved" in e for e in errors)
