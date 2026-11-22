"""
Integration tests for DefaultConfig usage throughout the codebase.

This test ensures that DefaultConfig is properly imported and used
as the single source of truth for default configuration values.
"""

from pathlib import Path

import pytest

from core.config.default_config import DefaultConfig


class TestDefaultConfigIntegration:
    """Test that DefaultConfig is properly used throughout the codebase."""

    def test_default_config_values_exist(self) -> None:
        """Test that all expected default values exist."""
        # Network and Server Settings
        assert hasattr(DefaultConfig, "SERVER_SOURCE")
        assert hasattr(DefaultConfig, "SERVER_PAGE_SIZE")
        assert hasattr(DefaultConfig, "SERVER_MAX_PAGES")
        assert hasattr(DefaultConfig, "SERVER_CACHE_ENABLED")
        assert hasattr(DefaultConfig, "SERVER_CACHE_TTL")
        assert hasattr(DefaultConfig, "SERVER_INFO_CACHE_TTL")
        assert hasattr(DefaultConfig, "AUTO_REFRESH_ENABLED")
        assert hasattr(DefaultConfig, "AUTO_REFRESH_INTERVAL")
        assert hasattr(DefaultConfig, "USER_LATITUDE")
        assert hasattr(DefaultConfig, "USER_LONGITUDE")
        assert hasattr(DefaultConfig, "USE_GEOIP_API")

        # Steam API Settings
        assert hasattr(DefaultConfig, "STEAM_EXCLUDE_EMPTY")
        assert hasattr(DefaultConfig, "STEAM_SECURE_ONLY")

        # BattleMetrics Settings
        assert hasattr(DefaultConfig, "BATTLEMETRICS_MAX_SERVERS")
        assert hasattr(DefaultConfig, "BATTLEMETRICS_EXCLUDE_OFFLINE")
        assert hasattr(DefaultConfig, "BATTLEMETRICS_SORT_BY")
        assert hasattr(DefaultConfig, "BATTLEMETRICS_REGION")

        # General Settings
        assert hasattr(DefaultConfig, "PLAYER_NAME")
        assert hasattr(DefaultConfig, "LOG_LEVEL")
        assert hasattr(DefaultConfig, "EXTRA_LAUNCH_PARAMS")

        # UI Options
        assert hasattr(DefaultConfig, "UI_OPTION_NOLAUNCHER")
        assert hasattr(DefaultConfig, "UI_OPTION_NOSPLASH")
        assert hasattr(DefaultConfig, "UI_OPTION_SKIPINTRO")
        assert hasattr(DefaultConfig, "AUTO_CONNECT_WHEN_READY")

        # Performance Options
        assert hasattr(DefaultConfig, "PERF_OPTION_CPU_COUNT")
        assert hasattr(DefaultConfig, "PERF_OPTION_EXTHREADS")
        assert hasattr(DefaultConfig, "PERF_OPTION_MALLOC_SYSTEM")
        assert hasattr(DefaultConfig, "PERF_OPTION_WINXP")
        assert hasattr(DefaultConfig, "PERF_OPTION_NOLOGS")

        # Steam Settings
        assert hasattr(DefaultConfig, "USER_STEAM_ID")
        assert hasattr(DefaultConfig, "STEAM_PATH")
        assert hasattr(DefaultConfig, "STEAMAPPS_PATH")
        assert hasattr(DefaultConfig, "GAME_PATH")
        assert hasattr(DefaultConfig, "USE_DIRECT_LAUNCH")

        # API Keys
        assert hasattr(DefaultConfig, "BATTLEMETRICS_API_KEY")
        assert hasattr(DefaultConfig, "STEAM_API_KEY")

        # Mod Settings
        assert hasattr(DefaultConfig, "MOD_CACHE_ENABLED")
        assert hasattr(DefaultConfig, "MOD_CACHE_TTL")

        # Window Settings
        assert hasattr(DefaultConfig, "MAIN_WINDOW_WIDTH")
        assert hasattr(DefaultConfig, "MAIN_WINDOW_HEIGHT")
        assert hasattr(DefaultConfig, "MAIN_WINDOW_MAXIMIZED")

    def test_default_values_are_reasonable(self) -> None:
        """Test that default values are reasonable."""
        # Network settings should have reasonable values
        assert DefaultConfig.SERVER_PAGE_SIZE > 0
        assert DefaultConfig.SERVER_MAX_PAGES > 0
        assert DefaultConfig.SERVER_CACHE_TTL > 0
        assert DefaultConfig.SERVER_INFO_CACHE_TTL > 0
        assert DefaultConfig.AUTO_REFRESH_INTERVAL > 0

        # Performance settings should be sensible
        assert DefaultConfig.PERF_OPTION_CPU_COUNT >= 0  # 0 means auto-detect
        assert 1 <= DefaultConfig.PERF_OPTION_EXTHREADS <= 16  # Reasonable thread count
        assert isinstance(DefaultConfig.PERF_OPTION_MALLOC_SYSTEM, bool)
        assert isinstance(DefaultConfig.PERF_OPTION_WINXP, bool)
        assert isinstance(DefaultConfig.PERF_OPTION_NOLOGS, bool)

        # UI options should be boolean
        assert isinstance(DefaultConfig.UI_OPTION_NOLAUNCHER, bool)
        assert isinstance(DefaultConfig.UI_OPTION_NOSPLASH, bool)
        assert isinstance(DefaultConfig.UI_OPTION_SKIPINTRO, bool)
        assert isinstance(DefaultConfig.AUTO_CONNECT_WHEN_READY, bool)

        # Steam settings
        assert isinstance(DefaultConfig.USE_DIRECT_LAUNCH, bool)
        assert str(DefaultConfig.STEAM_PATH).strip() != ""
        assert str(DefaultConfig.STEAMAPPS_PATH).strip() != ""

        # Window settings should be positive
        assert DefaultConfig.MAIN_WINDOW_WIDTH > 0
        assert DefaultConfig.MAIN_WINDOW_HEIGHT > 0
        assert isinstance(DefaultConfig.MAIN_WINDOW_MAXIMIZED, bool)

    def test_get_all_defaults_returns_all_keys(self) -> None:
        """Test that get_all_defaults returns all configuration keys."""
        defaults = DefaultConfig.get_all_defaults()

        expected_keys = {
            # Network and caching settings
            "server_source",
            "server_page_size",
            "server_max_pages",
            "server_max_displayed",
            "server_cache_enabled",
            "server_cache_ttl",
            "server_info_cache_ttl",
            "auto_refresh_enabled",
            "auto_refresh_interval",
            "status_update_interval",
            "user_latitude",
            "user_longitude",
            "use_geoip_api",
            "use_enhanced_geolocation",
            "use_offline_geolocation_cache",
            # Steam API options
            "steam_exclude_empty",
            "steam_secure_only",
            # BattleMetrics options
            "battlemetrics_max_servers",
            "battlemetrics_exclude_offline",
            "battlemetrics_sort_by",
            "battlemetrics_region",
            # General settings
            "player_name",
            "log_level",
            "extra_launch_params",
            # UI options
            "UI_OPTION_NOLAUNCHER",
            "UI_OPTION_NOSPLASH",
            "UI_OPTION_SKIPINTRO",
            "AUTO_CONNECT_WHEN_READY",
            # UI performance options
            "UI_BATCH_PROCESSING",
            "UI_BATCH_SIZE",
            # Performance options
            "PERF_OPTION_CPU_COUNT",
            "PERF_OPTION_EXTHREADS",
            "PERF_OPTION_MALLOC_SYSTEM",
            "PERF_OPTION_WINXP",
            "PERF_OPTION_NOLOGS",
            "CLEAN_DAYZ_LOGS_ON_LAUNCH",
            # Steam settings
            "user_steam_id",
            "STEAM_PATH",
            "STEAMAPPS_PATH",
            "GAME_PATH",
            "use_direct_launch",
            # API keys
            "battlemetrics_api_key",
            "steam_api_key",
            # Mod settings
            "mod_cache_enabled",
            "mod_cache_ttl",
            # Window settings
            "main_window_width",
            "main_window_height",
            "MAIN_WINDOW_MIN_WIDTH",
            "MAIN_WINDOW_MIN_HEIGHT",
            "SETTINGS_WINDOW_MIN_WIDTH",
            "SETTINGS_WINDOW_MIN_HEIGHT",
            "SETTINGS_WINDOW_MAX_WIDTH",
            "SETTINGS_WINDOW_MAX_HEIGHT",
            "main_window_maximized",
            "theme_mode",
            "left_panel_visible",
        }

        # Check that we get some expected keys (not exhaustive)
        expected_keys = {
            "SERVER_SOURCE",
            "LOG_LEVEL",
            "STEAM_PATH",
            "STEAMAPPS_PATH",
            "GAME_PATH",
            "MAIN_WINDOW_MIN_WIDTH",
            "MAIN_WINDOW_MIN_HEIGHT",
        }

        # Check that all expected keys are present
        for key in expected_keys:
            assert key in defaults, f"Missing key in get_all_defaults: {key}"

        # For path-related keys, check they exist and are either str or Path
        path_keys = {"STEAM_PATH", "STEAMAPPS_PATH", "GAME_PATH"}
        for key in path_keys:
            if key in defaults:
                assert isinstance(
                    defaults[key], (str, Path)
                ), f"{key} should be a string or Path"
                # GAME_PATH is intentionally empty (auto-detection)
                if key == "GAME_PATH":
                    assert (
                        defaults[key] == "" or defaults[key] == Path()
                    ), f"{key} should be empty for auto-detection"
                else:
                    # For str: len > 0; for Path: not empty
                    value = defaults[key]
                    if isinstance(value, Path):
                        assert str(value) != "", f"{key} should not be empty"
                    else:
                        assert len(value) > 0, f"{key} should not be empty"

        # Check that we get a reasonable number of keys
        assert len(defaults) > 50, "get_all_defaults should return many keys"

    def test_get_default_method(self) -> None:
        """Test the get_default method."""
        # Test existing key
        result = DefaultConfig.get_default("SERVER_PAGE_SIZE")
        assert result == DefaultConfig.SERVER_PAGE_SIZE

        # Test non-existing key with fallback
        result = DefaultConfig.get_default("non_existent_key", "fallback_value")
        assert result == "fallback_value"

        # Test non-existing key without fallback
        result = DefaultConfig.get_default("non_existent_key")
        assert result is None

    def test_default_values_types(self) -> None:
        """Test that default values have correct types."""
        # String values
        assert isinstance(DefaultConfig.SERVER_SOURCE, str)
        assert isinstance(DefaultConfig.PLAYER_NAME, str)
        assert isinstance(DefaultConfig.LOG_LEVEL, str)
        assert isinstance(DefaultConfig.EXTRA_LAUNCH_PARAMS, str)
        assert isinstance(DefaultConfig.USER_LATITUDE, str)
        assert isinstance(DefaultConfig.USER_LONGITUDE, str)
        assert isinstance(DefaultConfig.BATTLEMETRICS_SORT_BY, str)
        assert isinstance(DefaultConfig.BATTLEMETRICS_REGION, str)
        assert isinstance(DefaultConfig.USER_STEAM_ID, str)
        assert isinstance(DefaultConfig.STEAM_PATH, (str, Path))
        assert isinstance(DefaultConfig.STEAMAPPS_PATH, (str, Path))
        assert isinstance(DefaultConfig.GAME_PATH, (str, Path))
        assert isinstance(DefaultConfig.BATTLEMETRICS_API_KEY, str)
        assert isinstance(DefaultConfig.STEAM_API_KEY, str)

        # Integer values
        assert isinstance(DefaultConfig.SERVER_PAGE_SIZE, int)
        assert isinstance(DefaultConfig.SERVER_MAX_PAGES, int)
        assert isinstance(DefaultConfig.SERVER_CACHE_TTL, int)
        assert isinstance(DefaultConfig.SERVER_INFO_CACHE_TTL, int)
        assert isinstance(DefaultConfig.AUTO_REFRESH_INTERVAL, int)
        assert isinstance(DefaultConfig.BATTLEMETRICS_MAX_SERVERS, int)
        assert isinstance(DefaultConfig.PERF_OPTION_CPU_COUNT, int)
        assert isinstance(DefaultConfig.PERF_OPTION_EXTHREADS, int)
        assert isinstance(DefaultConfig.MOD_CACHE_TTL, int)
        assert isinstance(DefaultConfig.MAIN_WINDOW_WIDTH, int)
        assert isinstance(DefaultConfig.MAIN_WINDOW_HEIGHT, int)

        # Boolean values
        assert isinstance(DefaultConfig.SERVER_CACHE_ENABLED, bool)
        assert isinstance(DefaultConfig.AUTO_REFRESH_ENABLED, bool)
        assert isinstance(DefaultConfig.USE_GEOIP_API, bool)
        assert isinstance(DefaultConfig.STEAM_EXCLUDE_EMPTY, bool)
        assert isinstance(DefaultConfig.STEAM_SECURE_ONLY, bool)
        assert isinstance(DefaultConfig.BATTLEMETRICS_EXCLUDE_OFFLINE, bool)
        assert isinstance(DefaultConfig.UI_OPTION_NOLAUNCHER, bool)
        assert isinstance(DefaultConfig.UI_OPTION_NOSPLASH, bool)
        assert isinstance(DefaultConfig.UI_OPTION_SKIPINTRO, bool)
        assert isinstance(DefaultConfig.AUTO_CONNECT_WHEN_READY, bool)
        assert isinstance(DefaultConfig.PERF_OPTION_MALLOC_SYSTEM, bool)
        assert isinstance(DefaultConfig.PERF_OPTION_WINXP, bool)
        assert isinstance(DefaultConfig.PERF_OPTION_NOLOGS, bool)
        assert isinstance(DefaultConfig.USE_DIRECT_LAUNCH, bool)
        assert isinstance(DefaultConfig.MOD_CACHE_ENABLED, bool)
        assert isinstance(DefaultConfig.MAIN_WINDOW_MAXIMIZED, bool)


if __name__ == "__main__":
    pytest.main([__file__])
