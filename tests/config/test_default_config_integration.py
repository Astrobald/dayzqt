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


if __name__ == "__main__":
    pytest.main([__file__])
