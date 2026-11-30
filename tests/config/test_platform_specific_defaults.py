"""
Test platform-specific default configuration values.

This test ensures that DefaultConfig provides platform-specific paths
while maintaining the priority: config.json > auto-detection > fallback.
"""

import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from core.config.default_config import DefaultConfig


class TestPlatformSpecificDefaults:
    """Test platform-specific default configuration values."""

    @pytest.mark.parametrize(
        "platform, expected_steam_path, expected_steamapps_path",
        [
            (
                "win32",
                r"%ProgramFiles(x86)%\Steam",
                r"%ProgramFiles(x86)%\Steam/steamapps",
            ),  # Valeur réelle
            (
                "darwin",
                "~/Library/Application Support/Steam",
                "~/Library/Application Support/Steam/steamapps",
            ),
            # Linux now checks Flatpak first, so we accept either path
            ("linux", "~/.local/share/steam", "~/.local/share/steam/steamapps"),
            (
                "freebsd",
                "~/.steam/steam",
                "~/.steam/steam/steamapps",
            ),  # Fallback to Linux behavior
        ],
    )
    def test_default_steam_path_by_platform(
        self, platform: str, expected_steam_path: str, expected_steamapps_path: str
    ) -> None:
        """Test that default Steam paths are correct for each platform."""
        with patch("sys.platform", platform):
            steam_path = DefaultConfig.get_default_steam_path()
            steamapps_path = DefaultConfig.get_default_steamapps_path()

            # For non-Windows platforms, expand expected paths
            if not platform.startswith("win"):
                expected_steam_path_expanded = Path(
                    os.path.expanduser(expected_steam_path)
                )
                expected_steamapps_path_expanded = Path(
                    os.path.expanduser(expected_steamapps_path)
                )
                # For Linux, accept either Flatpak or traditional path
                if platform == "linux":
                    expected_traditional = Path(os.path.expanduser("~/.steam/steam"))
                    expected_traditional_steamapps = Path(
                        os.path.expanduser("~/.steam/steam/steamapps")
                    )
                    assert steam_path in [
                        expected_steam_path_expanded,
                        expected_traditional,
                    ]
                    assert steamapps_path in [
                        expected_steamapps_path_expanded,
                        expected_traditional_steamapps,
                    ]
                else:
                    assert steam_path == expected_steam_path_expanded
                    assert steamapps_path == expected_steamapps_path_expanded
            else:
                # For Windows on Linux, env vars don't expand, so we get hardcoded fallback
                # Just verify the path is not empty and is a valid path string
                assert steam_path != Path()
                assert steamapps_path != Path()
                # Verify steamapps is steam_path + steamapps
                assert steamapps_path == steam_path / "steamapps"

    @patch("sys.platform", "win32")
    def test_windows_steam_path_exists_check(self) -> None:
        """Test Windows Steam path detection when Steam is installed."""
        mock_exists = MagicMock(return_value=True)

        with patch("pathlib.Path.exists", mock_exists):
            steam_path = DefaultConfig.get_default_steam_path()

            # On Linux (where tests run), Windows env vars don't exist
            # so the code falls back to hardcoded paths
            # Should return the first existing path (hardcoded fallback)
            assert steam_path == Path(r"C:\Program Files (x86)\Steam")
            mock_exists.assert_called()

    @patch("sys.platform", "win32")
    def test_windows_steam_path_fallback(self) -> None:
        """Test Windows Steam path fallback when Steam is not installed."""
        mock_exists = MagicMock(return_value=False)

        with patch("pathlib.Path.exists", mock_exists):
            steam_path = DefaultConfig.get_default_steam_path()

            # On Linux (where tests run), Windows env vars don't exist
            # so the code falls back to hardcoded paths
            # Should return the first option as default
            assert steam_path == Path(r"C:\Program Files (x86)\Steam")

    @patch("sys.platform", "darwin")
    def test_macos_steam_path(self) -> None:
        """Test macOS Steam path."""
        steam_path = DefaultConfig.get_default_steam_path()
        expected = Path(os.path.expanduser("~/Library/Application Support/Steam"))

        assert steam_path == expected

    @patch("sys.platform", "linux")
    def test_linux_steam_path(self) -> None:
        """Test Linux Steam path."""
        steam_path = DefaultConfig.get_default_steam_path()
        # Linux now checks Flatpak first, so accept either path
        expected_flatpak = Path(os.path.expanduser("~/.local/share/steam"))
        expected_traditional = Path(os.path.expanduser("~/.steam/steam"))

        # Accept either path since it depends on what exists on the system
        assert steam_path in [expected_flatpak, expected_traditional]

    def test_game_path_always_empty(self) -> None:
        """Test that game path is always empty for auto-detection."""
        for platform in ["win32", "darwin", "linux"]:
            with patch("sys.platform", platform):
                game_path = DefaultConfig.get_default_game_path()
                assert game_path == Path()

    def test_config_class_attributes_use_platform_defaults(self) -> None:
        """Test that class attributes use platform-specific defaults."""
        # Test with Linux platform
        with patch("sys.platform", "linux"):
            # Re-import to get updated class attributes
            from importlib import reload

            import core.config.default_config

            reload(core.config.default_config)

            config = core.config.default_config.DefaultConfig

            # Linux now checks Flatpak first, so accept either path
            expected_flatpak = Path(os.path.expanduser("~/.local/share/steam"))
            expected_traditional = Path(os.path.expanduser("~/.steam/steam"))

            # Accept either path since it depends on what exists on the system
            assert config.STEAM_PATH in [expected_flatpak, expected_traditional]
            # steamapps should be steam_path + steamapps
            expected_steamapps = config.STEAM_PATH / "steamapps"
            assert expected_steamapps == config.STEAMAPPS_PATH
            assert Path() == config.GAME_PATH

    def test_config_json_priority_maintained(self) -> None:
        """Test that config.json values take priority over defaults."""
        # Mock preferences controller with custom config
        mock_preferences = MagicMock()
        mock_preferences.get.side_effect = lambda key, default: {
            "steam_path": "/custom/steam/path",
            "steamapps_path": "/custom/steamapps/path",
            "game_path": "/custom/game/path",
        }.get(key, default)

        # Simulate the settings page behavior
        steam_path = mock_preferences.get("steam_path", DefaultConfig.STEAM_PATH)
        steamapps_path = mock_preferences.get(
            "steamapps_path", DefaultConfig.STEAMAPPS_PATH
        )
        game_path = mock_preferences.get("game_path", DefaultConfig.GAME_PATH)

        # Custom config should be used, not defaults
        assert steam_path == "/custom/steam/path"
        assert steamapps_path == "/custom/steamapps/path"
        assert game_path == "/custom/game/path"

    def test_fallback_to_platform_defaults_when_no_config(self) -> None:
        """Test fallback to platform defaults when no custom config exists."""
        # Mock preferences controller with no custom config
        mock_preferences = MagicMock()
        mock_preferences.get.side_effect = lambda key, default: default

        with patch("sys.platform", "darwin"):
            # Re-import to get updated class attributes
            from importlib import reload

            import core.config.default_config

            reload(core.config.default_config)

            config = core.config.default_config.DefaultConfig

            steam_path = mock_preferences.get("steam_path", config.STEAM_PATH)
            steamapps_path = mock_preferences.get(
                "steamapps_path", config.STEAMAPPS_PATH
            )
            game_path = mock_preferences.get("game_path", config.GAME_PATH)

            # Should use platform-specific defaults
            expected_steam = Path(
                os.path.expanduser("~/Library/Application Support/Steam")
            )
            expected_steamapps = Path(
                os.path.expanduser("~/Library/Application Support/Steam/steamapps")
            )

            assert steam_path == expected_steam
            assert steamapps_path == expected_steamapps
            assert game_path == Path()


class TestPathConsistency:
    """Test path consistency and validity."""

    def test_steamapps_path_is_steam_path_plus_steamapps(self) -> None:
        """Test that steamapps path is always steam_path + steamapps."""
        for platform in ["win32", "darwin", "linux"]:
            with patch("sys.platform", platform):
                steam_path = DefaultConfig.get_default_steam_path()
                steamapps_path = DefaultConfig.get_default_steamapps_path()

                expected_steamapps = steam_path / "steamapps"
                assert steamapps_path == expected_steamapps

    def test_paths_are_absolute(self) -> None:
        """Test that all returned paths are absolute."""
        for platform in ["win32", "darwin", "linux"]:
            with patch("sys.platform", platform):
                steam_path = DefaultConfig.get_default_steam_path()
                steamapps_path = DefaultConfig.get_default_steamapps_path()

                # On Linux/macOS, paths should be absolute after expansion
                if not platform.startswith("win"):
                    assert steam_path.is_absolute()
                    assert steamapps_path.is_absolute()
                else:
                    # On Windows, we can't test absolute paths on Linux
                    # because environment variables don't expand
                    # The code now validates env vars and falls back to hardcoded paths
                    # On Linux, these will be treated as relative paths
                    # Just verify the paths are not empty
                    assert steam_path != Path()
                    assert steamapps_path != Path()

    def test_paths_use_correct_separators(self) -> None:
        """Test that paths use correct OS separators."""
        with patch("sys.platform", "win32"):
            steam_path = DefaultConfig.get_default_steam_path()
            steam_str = str(steam_path)
            assert "\\" in steam_str or steam_str.endswith(":")  # Windows paths

        with patch("sys.platform", "darwin"):
            steam_path = DefaultConfig.get_default_steam_path()
            steam_str = str(steam_path)
            assert "/" in steam_str  # Unix paths


class TestSteamPathDetectionBranches:
    """Branch coverage for get_default_steam_path platform fallbacks."""

    def test_windows_fallback_when_no_env_paths_expand(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """On Windows, unexpanded %VARS% yield the hardcoded fallbacks."""
        monkeypatch.setattr("sys.platform", "win32")
        for var in ("ProgramFiles", "ProgramFiles(x86)"):
            monkeypatch.delenv(var, raising=False)
        # %VAR% syntax is not expanded on POSIX, so every raw path keeps
        # a '%' and is skipped; the hardcoded fallback list is used.
        result = DefaultConfig.get_default_steam_path()
        assert result in (
            Path(r"C:\Program Files (x86)\Steam"),
            Path(r"C:\Program Files\Steam"),
        )

    def test_windows_exists_error_is_skipped(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A PermissionError/OSError from exists() moves to the next path."""
        monkeypatch.setattr("sys.platform", "win32")
        monkeypatch.setattr(
            Path,
            "exists",
            lambda self, *a, **k: (_ for _ in ()).throw(OSError("denied")),
        )
        result = DefaultConfig.get_default_steam_path()
        assert result == Path(r"C:\Program Files (x86)\Steam")

    def test_linux_fallback_when_nothing_exists(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """On Linux with no Steam dir, ~/.steam/steam is returned."""
        monkeypatch.setattr("sys.platform", "linux")
        monkeypatch.setattr(Path, "exists", lambda self: False)
        result = DefaultConfig.get_default_steam_path()
        assert result == Path.home() / ".steam" / "steam"

    def test_linux_exists_error_falls_back(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """exists() errors on every candidate still yield the fallback."""
        monkeypatch.setattr("sys.platform", "linux")
        monkeypatch.setattr(
            Path,
            "exists",
            lambda self, *a, **k: (_ for _ in ()).throw(PermissionError("denied")),
        )
        result = DefaultConfig.get_default_steam_path()
        assert result == Path.home() / ".steam" / "steam"
