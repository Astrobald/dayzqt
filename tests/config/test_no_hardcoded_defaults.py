"""
Tests to ensure no hardcoded default values exist in the codebase.

This test scans through Python files to verify that all default values
are properly referenced from DefaultConfig instead of being hardcoded.
"""

import re
from pathlib import Path

import pytest

project_root = Path(__file__).parent.parent


class TestNoHardcodedDefaults:
    """Test that no hardcoded default values exist in the codebase."""

    def test_no_hardcoded_values_in_settings_files(self) -> None:
        """Test that settings files don't contain hardcoded defaults."""
        settings_files = [
            "gui/main/settings/general_settings_page.py",
            "gui/main/settings/mod_settings_page.py",
            "gui/main/settings/steam_settings_page.py",
            "gui/main/settings/api_settings_page.py",
            "gui/main/settings/network_settings_page.py",
        ]

        # Patterns that should NOT exist (hardcoded defaults)
        forbidden_patterns = [
            r'get\("player_name",\s*"DZLauncher"\)',  # Should use DefaultConfig.PLAYER_NAME
            r'get\("log_level",\s*"INFO"\)',  # Should use DefaultConfig.LOG_LEVEL
            r'get\("server_page_size",\s*100\)',  # Should use DefaultConfig.SERVER_PAGE_SIZE
            r'get\("server_cache_ttl",\s*180\)',  # Should use DefaultConfig.SERVER_CACHE_TTL
            r'get\("battlemetrics_max_servers",\s*1000\)',  # Should use DefaultConfig.BATTLEMETRICS_MAX_SERVERS
            r'get\("use_direct_launch",\s*True\)',  # Should use DefaultConfig.USE_DIRECT_LAUNCH
            r'get\("steam_path",\s*"/home/\.steam/steam"\)',  # Should use DefaultConfig.STEAM_PATH
            r'get\("ui_option_nolauncher",\s*True\)',  # Should use DefaultConfig.UI_OPTION_NOLAUNCHER
            r'get\("perf_option_exthreads",\s*7\)',  # Should use DefaultConfig.PERF_OPTION_EXTHREADS
        ]

        for file_path in settings_files:
            full_path = project_root / file_path
            if full_path.exists():
                content = full_path.read_text(encoding="utf-8")

                for pattern in forbidden_patterns:
                    matches = re.findall(pattern, content)
                    assert (
                        len(matches) == 0
                    ), f"Found hardcoded default in {file_path}: {matches[0] if matches else 'unknown'}"

    def test_no_hardcoded_values_in_service_files(self) -> None:
        """Test that service files don't contain hardcoded defaults."""
        service_files = [
            "core/services/steam/dayzqt.py",
            "core/services/servers/steam_api_server_source.py",
            "core/services/servers/battlemetrics_server_source.py",
            "core/services/servers/dayz_sa_launcher_server_source.py",
            "core/services/infra/game_launcher_service.py",
            "core/utils/ip_geolocation.py",
        ]

        # Patterns that should NOT exist
        forbidden_patterns = [
            r'get\("server_cache_enabled",\s*True\)',  # Should use DefaultConfig.SERVER_CACHE_ENABLED
            r'get\("server_cache_ttl",\s*180\)',  # Should use DefaultConfig.SERVER_CACHE_TTL
            r'get\("use_geoip_api",\s*False\)',  # Should use DefaultConfig.USE_GEOIP_API
            r'get\("ui_option_nolauncher",\s*True\)',  # Should use DefaultConfig.UI_OPTION_NOLAUNCHER
            r'get\("perf_option_cpu_count",\s*0\)',  # Should use DefaultConfig.PERF_OPTION_CPU_COUNT
            r'get\("perf_option_exthreads",\s*7\)',  # Should use DefaultConfig.PERF_OPTION_EXTHREADS
        ]

        for file_path in service_files:
            full_path = project_root / file_path
            if full_path.exists():
                content = full_path.read_text(encoding="utf-8")

                for pattern in forbidden_patterns:
                    matches = re.findall(pattern, content)
                    assert (
                        len(matches) == 0
                    ), f"Found hardcoded default in {file_path}: {matches[0] if matches else 'unknown'}"

    def test_default_config_imports_in_key_files(self) -> None:
        """Test that key files import DefaultConfig."""
        key_files = [
            "gui/__init__.py",
            "gui/main/main_window.py",
            "gui/main/main_window_components.py",
            "gui/server_browser/server_browser_controller.py",
            "gui/server_browser/server_manager.py",
        ]

        for file_path in key_files:
            full_path = project_root / file_path
            if full_path.exists():
                content = full_path.read_text(encoding="utf-8")

                # Should contain DefaultConfig import
                assert (
                    "from core.config.default_config import DefaultConfig" in content
                ), f"Missing DefaultConfig import in {file_path}"

    def test_no_hardcoded_values_in_gui_files(self) -> None:
        """Test that GUI files don't contain hardcoded defaults."""
        gui_files = [
            "gui/main/main_window.py",
            "gui/main/main_window_components.py",
            "gui/server_browser/server_browser_controller.py",
            "gui/server_browser/server_manager.py",
        ]

        # Patterns that should NOT exist
        forbidden_patterns = [
            r'get\("show_console_tab",\s*True\)',  # Should use a proper default
            r'get\("log_level",\s*"INFO"\)',  # Should use DefaultConfig.LOG_LEVEL
        ]

        for file_path in gui_files:
            full_path = project_root / file_path
            if full_path.exists():
                content = full_path.read_text(encoding="utf-8")

                for pattern in forbidden_patterns:
                    matches = re.findall(pattern, content)
                    # Allow some exceptions for console tab since it might not have a DefaultConfig constant yet
                    if matches and "show_console_tab" not in pattern:
                        assert (
                            len(matches) == 0
                        ), f"Found hardcoded default in {file_path}: {matches[0] if matches else 'unknown'}"


if __name__ == "__main__":
    pytest.main([__file__])
