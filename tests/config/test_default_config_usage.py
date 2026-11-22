"""Test to verify DefaultConfig is properly used throughout the codebase.

This test performs a comprehensive scan to ensure that DefaultConfig
is the single source of truth for all default values.
"""

import os
import re
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from core.config.default_config import DefaultConfig

project_root = Path(__file__).parent.parent


class TestDefaultConfigUsage:
    """Test that DefaultConfig is properly used throughout the codebase."""

    def test_default_config_constants_usage(self) -> None:
        """Test that DefaultConfig constants are used in files."""
        # Files that should use DefaultConfig
        files_to_check = [
            "gui/main/settings/general_settings_page.py",
            "gui/main/settings/mod_settings_page.py",
            "gui/main/settings/steam_settings_page.py",
            "gui/main/settings/api_settings_page.py",
            "core/services/steam/dayzqt.py",
            "core/services/servers/steam_api_server_source.py",
            "core/services/servers/battlemetrics_server_source.py",
            "core/services/servers/dayz_sa_launcher_server_source.py",
            "core/services/infra/game_launcher_service.py",
            "core/utils/ip_geolocation.py",
            "gui/__init__.py",
            "gui/server_browser/server_browser_controller.py",
            "gui/server_browser/server_manager.py",
            "gui/main/main_window.py",
            "gui/main/main_window_components.py",
        ]

        # DefaultConfig constants that should be used
        expected_constants = {
            "PLAYER_NAME",
            "LOG_LEVEL",
            "EXTRA_LAUNCH_PARAMS",
            "UI_OPTION_NOLAUNCHER",
            "UI_OPTION_NOSPLASH",
            "UI_OPTION_SKIPINTRO",
            "PERF_OPTION_CPU_COUNT",
            "PERF_OPTION_EXTHREADS",
            "PERF_OPTION_MALLOC_SYSTEM",
            "PERF_OPTION_WINXP",
            "PERF_OPTION_NOLOGS",
            "USER_STEAM_ID",
            "STEAM_PATH",
            "STEAMAPPS_PATH",
            "GAME_PATH",
            "USE_DIRECT_LAUNCH",
            "BATTLEMETRICS_API_KEY",
            "STEAM_API_KEY",
            "MOD_CACHE_ENABLED",
            "MOD_CACHE_TTL",
            "STATUS_UPDATE_INTERVAL",
            "SERVER_PAGE_SIZE",
            "SERVER_CACHE_TTL",
            "SERVER_CACHE_ENABLED",
            "USE_GEOIP_API",
            "STEAM_EXCLUDE_EMPTY",
            "STEAM_SECURE_ONLY",
            "BATTLEMETRICS_MAX_SERVERS",
            "BATTLEMETRICS_EXCLUDE_OFFLINE",
            "BATTLEMETRICS_SORT_BY",
            "BATTLEMETRICS_REGION",
            "MAIN_WINDOW_WIDTH",
            "MAIN_WINDOW_HEIGHT",
            "MAIN_WINDOW_MAXIMIZED",
        }

        for file_path in files_to_check:
            full_path = project_root / file_path
            if full_path.exists():
                content = full_path.read_text(encoding="utf-8")

                # Check that DefaultConfig is imported
                assert (
                    "from core.config.default_config import DefaultConfig" in content
                ), f"Missing DefaultConfig import in {file_path}"

                # Check that at least some DefaultConfig constants are used
                found_constants = []
                for constant in expected_constants:
                    if f"DefaultConfig.{constant}" in content:
                        found_constants.append(constant)

                # Each file should use at least some constants
                assert (
                    len(found_constants) > 0
                ), f"No DefaultConfig constants found in use in {file_path}"

    def test_no_hardcoded_get_calls_with_defaults(self) -> None:
        """Test that get() calls don't use hardcoded defaults."""
        files_to_check = [
            "gui/main/settings/general_settings_page.py",
            "gui/main/settings/mod_settings_page.py",
            "gui/main/settings/steam_settings_page.py",
            "gui/main/settings/api_settings_page.py",
            "core/services/steam/dayzqt.py",
            "core/services/servers/steam_api_server_source.py",
            "core/services/servers/battlemetrics_server_source.py",
            "core/services/servers/dayz_sa_launcher_server_source.py",
            "core/services/infra/game_launcher_service.py",
            "core/utils/ip_geolocation.py",
        ]

        # Patterns that should NOT exist (hardcoded defaults in get() calls)
        forbidden_patterns = [
            r'get\("player_name",\s*"DZLauncher"\)',
            r'get\("log_level",\s*"INFO"\)',
            r'get\("server_page_size",\s*100\)',
            r'get\("server_cache_ttl",\s*180\)',
            r'get\("battlemetrics_max_servers",\s*1000\)',
            r'get\("use_direct_launch",\s*True\)',
            r'get\("steam_path",\s*"/home/\.steam/steam"\)',
            r'get\("ui_option_nolauncher",\s*True\)',
            r'get\("perf_option_exthreads",\s*7\)',
            r'get\("server_cache_enabled",\s*True\)',
            r'get\("use_geoip_api",\s*False\)',
        ]

        for file_path in files_to_check:
            full_path = project_root / file_path
            if full_path.exists():
                content = full_path.read_text(encoding="utf-8")

                for pattern in forbidden_patterns:
                    matches = re.findall(pattern, content)
                    assert (
                        len(matches) == 0
                    ), f"Found hardcoded default in get() call in {file_path}: {matches[0] if matches else 'unknown'}"

    def test_default_config_completeness(self) -> None:
        """Test that DefaultConfig contains all expected constants."""
        from core.config.default_config import DefaultConfig

        # All constants that should exist
        required_constants = {
            # Network and Server Settings
            "SERVER_SOURCE",
            "SERVER_PAGE_SIZE",
            "SERVER_MAX_PAGES",
            "SERVER_CACHE_ENABLED",
            "SERVER_CACHE_TTL",
            "SERVER_INFO_CACHE_TTL",
            "AUTO_REFRESH_ENABLED",
            "AUTO_REFRESH_INTERVAL",
            "USER_LATITUDE",
            "USER_LONGITUDE",
            "USE_GEOIP_API",
            # Steam API Settings
            "STEAM_EXCLUDE_EMPTY",
            "STEAM_SECURE_ONLY",
            # BattleMetrics Settings
            "BATTLEMETRICS_MAX_SERVERS",
            "BATTLEMETRICS_EXCLUDE_OFFLINE",
            "BATTLEMETRICS_SORT_BY",
            "BATTLEMETRICS_REGION",
            # General Settings
            "PLAYER_NAME",
            "LOG_LEVEL",
            "EXTRA_LAUNCH_PARAMS",
            # UI Options
            "UI_OPTION_NOLAUNCHER",
            "UI_OPTION_NOSPLASH",
            "UI_OPTION_SKIPINTRO",
            # Performance Options
            "PERF_OPTION_CPU_COUNT",
            "PERF_OPTION_EXTHREADS",
            "PERF_OPTION_MALLOC_SYSTEM",
            "PERF_OPTION_WINXP",
            "PERF_OPTION_NOLOGS",
            "CLEAN_DAYZ_LOGS_ON_LAUNCH",
            # Steam Settings
            "USER_STEAM_ID",
            "STEAM_PATH",
            "STEAMAPPS_PATH",
            "GAME_PATH",
            "USE_DIRECT_LAUNCH",
            # API Keys
            "BATTLEMETRICS_API_KEY",
            "STEAM_API_KEY",
            # Mod Settings
            "MOD_CACHE_ENABLED",
            "MOD_CACHE_TTL",
            # Window Settings
            "MAIN_WINDOW_WIDTH",
            "MAIN_WINDOW_HEIGHT",
            "MAIN_WINDOW_MAXIMIZED",
        }

        for constant in required_constants:
            assert hasattr(
                DefaultConfig, constant
            ), f"Missing constant DefaultConfig.{constant}"


if __name__ == "__main__":
    pytest.main([__file__])


# ============================================================================
# TestDefaultConfigPathDetection
# ============================================================================


class TestDefaultConfigPathDetection:
    """Test platform-specific path detection methods."""

    @patch("sys.platform", "win32")
    @patch.dict(os.environ, {"ProgramFiles(x86)": "C:\\Program Files (x86)"})
    def test_get_default_steam_path_windows_env_var(self: Any) -> None:
        """Test Steam path detection on Windows with environment variable."""
        with patch("pathlib.Path.exists", return_value=True):
            result = DefaultConfig.get_default_steam_path()
            assert "Steam" in str(result)

    @patch("sys.platform", "win32")
    @patch.dict(os.environ, {}, clear=False)
    def test_get_default_steam_path_windows_fallback(self: Any) -> None:
        """Test Steam path detection on Windows with fallback."""
        # Remove environment variables that might interfere
        os.environ.pop("ProgramFiles(x86)", None)
        os.environ.pop("ProgramFiles", None)

        with patch("pathlib.Path.exists", return_value=False):
            result = DefaultConfig.get_default_steam_path()
            assert "Steam" in str(result)

    @patch("sys.platform", "darwin")
    def test_get_default_steam_path_macos(self: Any) -> None:
        """Test Steam path detection on macOS."""
        with patch("pathlib.Path.exists", return_value=True):
            result = DefaultConfig.get_default_steam_path()
            assert "Library" in str(result)
            assert "Steam" in str(result)

    @patch("sys.platform", "linux")
    def test_get_default_steam_path_linux_flatpak(self: Any) -> None:
        """Test Steam path detection on Linux with Flatpak."""
        with patch("pathlib.Path.exists", return_value=True):
            result = DefaultConfig.get_default_steam_path()
            assert "steam" in str(result)

    @patch("sys.platform", "linux")
    def test_get_default_steam_path_linux_traditional(self: Any) -> None:
        """Test Steam path detection on Linux with traditional path."""
        # Mock Path.exists to return True for traditional path
        original_exists = Path.exists

        def mock_exists(self: Path) -> bool:
            if ".steam" in str(self):
                return True
            return original_exists(self)

        with patch.object(Path, "exists", mock_exists):
            result = DefaultConfig.get_default_steam_path()
            assert ".steam" in str(result)

    def test_get_default_steamapps_path_normal(self: Any) -> None:
        """Test getting default SteamApps path with normal Steam path."""
        with patch.object(
            DefaultConfig, "get_default_steam_path", return_value=Path("/steam")
        ):
            result = DefaultConfig.get_default_steamapps_path()
            assert result == Path("/steam/steamapps")

    def test_get_default_steamapps_path_empty_steam_path(self: Any) -> None:
        """Test getting default SteamApps path with empty Steam path."""
        with patch.object(DefaultConfig, "get_default_steam_path", return_value=Path()):
            result = DefaultConfig.get_default_steamapps_path()
            assert result == Path()

    def test_get_default_game_path(self: Any) -> None:
        """Test getting default game path returns empty for auto-detection."""
        result = DefaultConfig.get_default_game_path()
        assert result == Path()


# ============================================================================
# TestDefaultConfigGetMethods
# ============================================================================


class TestDefaultConfigGetMethods:
    """Test get_all_defaults and get_default methods."""

    def test_get_all_defaults_returns_dict(self: Any) -> None:
        """Test that get_all_defaults returns a dictionary."""
        result = DefaultConfig.get_all_defaults()
        assert isinstance(result, dict)
        assert len(result) > 0

    def test_get_all_defaults_excludes_private(self: Any) -> None:
        """Test that get_all_defaults excludes private attributes."""
        result = DefaultConfig.get_all_defaults()
        for key in result:
            assert not key.startswith("_")

    def test_get_all_defaults_excludes_callables(self: Any) -> None:
        """Test that get_all_defaults excludes callable methods."""
        result = DefaultConfig.get_all_defaults()
        for _key, value in result.items():
            assert not callable(value)

    def test_get_all_defaults_excludes_cache_config(self: Any) -> None:
        """Test that get_all_defaults excludes CACHE_CONFIG."""
        result = DefaultConfig.get_all_defaults()
        assert "CACHE_CONFIG" not in result

    def test_get_all_defaults_excludes_types(self: Any) -> None:
        """Test that get_all_defaults excludes class types."""
        result = DefaultConfig.get_all_defaults()
        for _key, value in result.items():
            assert not isinstance(value, type)

    def test_get_all_defaults_returns_deep_copy(self: Any) -> None:
        """Test that get_all_defaults returns a deep copy."""
        result1 = DefaultConfig.get_all_defaults()
        result2 = DefaultConfig.get_all_defaults()
        # Modify result1
        if "SERVER_PAGE_SIZE" in result1:
            result1["SERVER_PAGE_SIZE"] = 999
        # result2 should not be affected
        assert result2.get("SERVER_PAGE_SIZE") != 999

    def test_get_default_existing_key(self: Any) -> None:
        """Test get_default with existing key."""
        result = DefaultConfig.get_default("LOG_LEVEL")
        assert result is not None

    def test_get_default_nonexistent_key(self: Any) -> None:
        """Test get_default with nonexistent key."""
        result = DefaultConfig.get_default("NONEXISTENT_KEY", "default_value")
        assert result == "default_value"

    def test_get_default_private_key(self: Any) -> None:
        """Test get_default with private key."""
        result = DefaultConfig.get_default("_PRIVATE_KEY", "default")
        assert result == "default"

    def test_get_default_callable_key(self: Any) -> None:
        """Test get_default with callable key."""
        result = DefaultConfig.get_default("get_default_steam_path", "default")
        assert result == "default"

    def test_get_default_with_custom_default(self: Any) -> None:
        """Test get_default with custom default value."""
        result = DefaultConfig.get_default("NONEXISTENT_KEY", 42)
        assert result == 42

    def test_get_default_none_default(self: Any) -> None:
        """Test get_default with None as default."""
        result = DefaultConfig.get_default("NONEXISTENT_KEY")
        assert result is None


# ============================================================================
# TestDefaultConfigCacheConfig
# ============================================================================


class TestDefaultConfigCacheConfig:
    """Test CACHE_CONFIG structure and immutability."""

    def test_cache_config_exists(self: Any) -> None:
        """Test that CACHE_CONFIG exists."""
        assert hasattr(DefaultConfig, "CACHE_CONFIG")

    def test_cache_config_is_dict(self: Any) -> None:
        """Test that CACHE_CONFIG is a dictionary-like object."""
        # CACHE_CONFIG is a MappingProxyType, which is dict-like
        from types import MappingProxyType

        assert isinstance(DefaultConfig.CACHE_CONFIG, (dict, MappingProxyType))

    def test_cache_config_has_expected_keys(self: Any) -> None:
        """Test that CACHE_CONFIG has expected keys."""
        expected_keys = {
            "installed_mods_ttl",
            "server_info_ttl",
            "mod_metadata_ttl",
            "geo_cache_ttl",
            "server_list_ttl",
        }
        assert set(DefaultConfig.CACHE_CONFIG.keys()) == expected_keys

    def test_cache_config_values_are_positive(self: Any) -> None:
        """Test that CACHE_CONFIG values are positive integers."""
        for _key, value in DefaultConfig.CACHE_CONFIG.items():
            assert isinstance(value, int)
            assert value > 0

    def test_cache_config_is_immutable(self: Any) -> None:
        """Test that CACHE_CONFIG is immutable (MappingProxyType)."""
        # MappingProxyType is immutable by design, so we can't test assignment
        # We verify it's a MappingProxyType which guarantees immutability
        from types import MappingProxyType

        assert isinstance(DefaultConfig.CACHE_CONFIG, MappingProxyType)


# ============================================================================
# TestDefaultConfigConstants
# ============================================================================


class TestDefaultConfigConstants:
    """Test that DefaultConfig has all expected constants."""

    def test_has_network_settings(self: Any) -> None:
        """Test that network settings constants exist."""
        assert hasattr(DefaultConfig, "SERVER_SOURCE")
        assert hasattr(DefaultConfig, "SERVER_PAGE_SIZE")
        assert hasattr(DefaultConfig, "SERVER_MAX_PAGES")

    def test_has_cache_settings(self: Any) -> None:
        """Test that cache settings constants exist."""
        assert hasattr(DefaultConfig, "SERVER_CACHE_ENABLED")
        assert hasattr(DefaultConfig, "SERVER_CACHE_TTL")
        assert hasattr(DefaultConfig, "MOD_CACHE_ENABLED")

    def test_has_steam_settings(self: Any) -> None:
        """Test that Steam settings constants exist."""
        assert hasattr(DefaultConfig, "STEAM_EXCLUDE_EMPTY")
        assert hasattr(DefaultConfig, "STEAM_SECURE_ONLY")
        assert hasattr(DefaultConfig, "USER_STEAM_ID")

    def test_has_battlemetrics_settings(self: Any) -> None:
        """Test that BattleMetrics settings constants exist."""
        assert hasattr(DefaultConfig, "BATTLEMETRICS_MAX_SERVERS")
        assert hasattr(DefaultConfig, "BATTLEMETRICS_EXCLUDE_OFFLINE")
        assert hasattr(DefaultConfig, "BATTLEMETRICS_SORT_BY")

    def test_has_ui_settings(self: Any) -> None:
        """Test that UI settings constants exist."""
        assert hasattr(DefaultConfig, "UI_OPTION_NOLAUNCHER")
        assert hasattr(DefaultConfig, "UI_OPTION_NOSPLASH")
        assert hasattr(DefaultConfig, "MAIN_WINDOW_WIDTH")

    def test_has_performance_settings(self: Any) -> None:
        """Test that performance settings constants exist."""
        assert hasattr(DefaultConfig, "PERF_OPTION_CPU_COUNT")
        assert hasattr(DefaultConfig, "PERF_OPTION_EXTHREADS")
        assert hasattr(DefaultConfig, "CLEAN_DAYZ_LOGS_ON_LAUNCH")

    def test_constants_have_correct_types(self: Any) -> None:
        """Test that constants have expected types."""
        assert isinstance(DefaultConfig.SERVER_SOURCE, str)
        assert isinstance(DefaultConfig.SERVER_PAGE_SIZE, int)
        assert isinstance(DefaultConfig.SERVER_CACHE_ENABLED, bool)
        assert isinstance(DefaultConfig.UI_OPTION_NOLAUNCHER, bool)

    def test_has_additional_settings(self: Any) -> None:
        """Test that additional settings constants exist."""
        assert hasattr(DefaultConfig, "INITIAL_SERVER_LOAD_LIMIT")
        assert hasattr(DefaultConfig, "LAZY_LOADING_ENABLED")
        assert hasattr(DefaultConfig, "DZSA_API_ENABLED")
        assert hasattr(DefaultConfig, "USE_ONLINE_GEOLOCATION")
        assert hasattr(DefaultConfig, "USE_ENHANCED_GEOLOCATION")
        assert hasattr(DefaultConfig, "USE_OFFLINE_GEOLOCATION_CACHE")

    def test_has_api_timeout_settings(self: Any) -> None:
        """Test that API timeout settings constants exist."""
        assert hasattr(DefaultConfig, "BATTLEMETRICS_API_TIMEOUT")
        assert hasattr(DefaultConfig, "DAYZSALAUNCHER_API_TIMEOUT")
        assert hasattr(DefaultConfig, "STEAM_API_TIMEOUT")

    def test_has_cache_memory_limits(self: Any) -> None:
        """Test that cache memory limit constants exist."""
        assert hasattr(DefaultConfig, "SERVER_CACHE_MAX_MEMORY_ITEMS")
        assert hasattr(DefaultConfig, "A2S_CACHE_MAX_MEMORY_ITEMS")
        assert hasattr(DefaultConfig, "MOD_CACHE_MAX_MEMORY_ITEMS")
        assert hasattr(DefaultConfig, "DZSA_CACHE_MAX_MEMORY_ITEMS")

    def test_has_window_settings(self: Any) -> None:
        """Test that window settings constants exist."""
        assert hasattr(DefaultConfig, "MAIN_WINDOW_WIDTH")
        assert hasattr(DefaultConfig, "MAIN_WINDOW_HEIGHT")
        assert hasattr(DefaultConfig, "MAIN_WINDOW_CENTERED")
        assert hasattr(DefaultConfig, "MAIN_WINDOW_MAXIMIZED")

    def test_has_theme_settings(self: Any) -> None:
        """Test that theme settings constants exist."""
        assert hasattr(DefaultConfig, "THEME_NAME")
        assert hasattr(DefaultConfig, "USE_CUSTOM_TITLE_BAR")
        assert hasattr(DefaultConfig, "SAVE_WINDOW_GEOMETRY")

    def test_has_backup_settings(self: Any) -> None:
        """Test that backup settings constants exist."""
        assert hasattr(DefaultConfig, "CONFIG_BACKUP_ENABLED")
        assert hasattr(DefaultConfig, "CONFIG_BACKUP_COUNT")

    def test_has_audio_settings(self: Any) -> None:
        """Test that audio settings constants exist."""
        assert hasattr(DefaultConfig, "AUDIO_LATENCY_MS")
        assert hasattr(DefaultConfig, "AUDIO_PRESET")
        assert hasattr(DefaultConfig, "PIPEWIRE_LOW_LATENCY")

    def test_path_fields_list_exists(self: Any) -> None:
        """Test that PATH_FIELDS list exists and contains expected values."""
        assert hasattr(DefaultConfig, "PATH_FIELDS")
        assert isinstance(DefaultConfig.PATH_FIELDS, list)
        assert "STEAM_PATH" in DefaultConfig.PATH_FIELDS
        assert "GAME_PATH" in DefaultConfig.PATH_FIELDS
        assert "STEAMAPPS_PATH" in DefaultConfig.PATH_FIELDS
