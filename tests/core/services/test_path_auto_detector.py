from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from core.services.path_auto_detector import PathAutoDetector


@pytest.fixture
def detector() -> PathAutoDetector:
    """Provides a PathAutoDetector instance for testing."""
    return PathAutoDetector()


def test_find_steam_path_first_common_path_exists(
    mocker: Any, detector: PathAutoDetector
) -> None:
    """Test finding Steam when the first common path exists."""
    # Clear the global cache first
    from core.services.path_auto_detector import path_cache

    path_cache.invalidate()

    # Mock Path.home() to return a predictable base path
    mocker.patch("pathlib.Path.home", return_value=Path("/home/testuser"))

    # Mock is_path_accessible to return True for our test path
    mocker.patch(
        "core.services.path_auto_detector.is_path_accessible", return_value=True
    )
    # Mock Path.exists() to simulate that the first path is found
    mocker.patch(
        "pathlib.Path.exists",
        new_callable=lambda: (
            lambda self: (
                str(self)
                in [
                    "/home/testuser/.local/share/Steam",
                    "/home/testuser/.local/share/Steam/steamapps",
                ]
            )
        ),
    )

    expected_path = Path("/home/testuser/.local/share/Steam")
    found_path = detector.find_steam_path()

    assert found_path == expected_path


def test_find_steam_path_no_common_path_exists(
    mocker: Any, detector: PathAutoDetector
) -> None:
    """Test that None is returned when no common Steam path exists."""
    # Clear the global cache first
    from core.services.path_auto_detector import path_cache

    path_cache.invalidate()

    mocker.patch("pathlib.Path.home", return_value=Path("/home/testuser"))
    # Mock is_path_accessible to return False for all paths
    mocker.patch(
        "core.services.path_auto_detector.is_path_accessible", return_value=False
    )
    # Simulate that no path exists
    mocker.patch("pathlib.Path.exists", new_callable=lambda: lambda self: False)

    assert detector.find_steam_path() is None


def test_find_dayz_path_vdf_not_found(mocker: Any, detector: PathAutoDetector) -> None:
    """Test finding DayZ path when libraryfolders.vdf does not exist."""
    steam_path = Path("/mock/steam")
    # Simulate that the VDF file does not exist
    mocker.patch("pathlib.Path.exists", new_callable=lambda: lambda self: False)

    assert detector.find_dayz_path(steam_path) is None


def test_find_dayz_path_vdf_parsing_error(
    mocker: Any, detector: PathAutoDetector
) -> None:
    """Test finding DayZ path when libraryfolders.vdf is unparsable."""
    steam_path = Path("/mock/steam")
    mocker.patch(
        "pathlib.Path.exists", new_callable=lambda: lambda self: True
    )  # VDF file exists
    # Mock vdf.load to raise an exception
    mocker.patch("vdf.load", side_effect=ValueError("VDF parsing failed"))

    # We need to mock open since vdf.load is mocked after open is called
    mocker.patch("builtins.open", MagicMock())

    assert detector.find_dayz_path(steam_path) is None


def test_find_dayz_path_successful(mocker: Any, detector: PathAutoDetector) -> None:
    """Test successfully finding the DayZ path from a valid VDF file."""
    steam_path = Path("/mock/steam")
    dayz_install_path = "/mnt/games/steam"

    # Mock VDF data structure
    mock_vdf_data = {
        "libraryfolders": {
            "0": {"path": "/mock/steam", "apps": {"12345": "Some Game"}},
            "1": {"path": dayz_install_path, "apps": {"221100": "DayZ"}},  # DayZ App ID
        }
    }

    # Mock is_path_accessible to return True for test paths
    mocker.patch(
        "core.services.path_auto_detector.is_path_accessible", return_value=True
    )

    # Mock validate_parsed_path to return validated paths (avoiding existence check)
    mocker.patch(
        "core.services.path_auto_detector.validate_parsed_path",
        side_effect=lambda p: Path(p) if p else None,
    )

    # Mock Path.exists for both the VDF file and the final DayZ game path
    mocker.patch(
        "pathlib.Path.exists",
        new_callable=lambda: (
            lambda self: (
                str(self)
                in [
                    str(steam_path / "steamapps/libraryfolders.vdf"),
                    str(Path(dayz_install_path) / "steamapps/common/DayZ"),
                ]
            )
        ),
    )
    mocker.patch("builtins.open", MagicMock())
    mocker.patch("vdf.load", return_value=mock_vdf_data)

    expected_path = Path(dayz_install_path) / "steamapps/common/DayZ"
    found_path = detector.find_dayz_path(steam_path)

    assert found_path == expected_path


def test_find_dayz_path_not_in_vdf(mocker: Any, detector: PathAutoDetector) -> None:
    """Test when DayZ App ID is not present in the VDF file."""
    steam_path = Path("/mock/steam")
    mock_vdf_data = {
        "libraryfolders": {"0": {"path": "/mock/steam", "apps": {"12345": "Some Game"}}}
    }

    mocker.patch("pathlib.Path.exists", new_callable=lambda: lambda self: True)
    mocker.patch("builtins.open", MagicMock())
    mocker.patch("vdf.load", return_value=mock_vdf_data)

    assert detector.find_dayz_path(steam_path) is None


class TestResolveSteamPath:
    """Cover IPathAutoDetector.resolve_steam_path."""

    def test_configured_existing_dir_returned(
        self, detector: PathAutoDetector, tmp_path: Path
    ) -> None:
        result = detector.resolve_steam_path(str(tmp_path))
        assert result == tmp_path

    def test_configured_invalid_falls_back_to_detection(
        self, detector: PathAutoDetector, mocker: Any
    ) -> None:
        spy = mocker.patch.object(
            detector, "find_steam_path", return_value=Path("/detected")
        )
        result = detector.resolve_steam_path("/nonexistent/path")
        assert result == Path("/detected")
        spy.assert_called_once()

    def test_empty_configured_uses_detection(
        self, detector: PathAutoDetector, mocker: Any
    ) -> None:
        spy = mocker.patch.object(detector, "find_steam_path", return_value=None)
        assert detector.resolve_steam_path(None) is None
        spy.assert_called_once()
        assert detector.resolve_steam_path("") is None
        assert spy.call_count == 2
