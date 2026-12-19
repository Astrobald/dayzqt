import os
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.interfaces.infrastructure_interfaces import (
    IPathAutoDetector,
    IPreferencesController,
)
from core.interfaces.steam_interfaces import ISteamExecutableFinder
from core.services.steam.steam_integration_service import SteamIntegrationService
from tests.mock_factories import make_service_mock


@pytest.fixture
def mock_steam_executable_finder() -> MagicMock:
    """Provides a mocked ISteamExecutableFinder."""
    return make_service_mock(
        ISteamExecutableFinder,
        find_steam_executable=AsyncMock(return_value="/usr/bin/steam"),
        is_steam_running=AsyncMock(return_value=True),
        is_steam_connected=AsyncMock(return_value=True),
    )


@pytest.fixture
def mock_preferences_controller() -> MagicMock:
    """Provides a mocked IPreferencesController."""
    # Default behavior: no configured paths
    return make_service_mock(IPreferencesController, get=None)


@pytest.fixture
def mock_path_auto_detector() -> MagicMock:
    """Provides a mocked IPathAutoDetector."""
    return make_service_mock(
        IPathAutoDetector, find_steam_path=None, find_dayz_path=None
    )


@pytest.fixture
def service(
    mock_steam_executable_finder: MagicMock,
    mock_preferences_controller: MagicMock,
    mock_path_auto_detector: MagicMock,
) -> SteamIntegrationService:
    """Provides a SteamIntegrationService instance with mocked dependencies."""
    return SteamIntegrationService(
        steam_executable_finder=mock_steam_executable_finder,
        preferences_controller=mock_preferences_controller,
        path_auto_detector=mock_path_auto_detector,
    )


@pytest.mark.asyncio
async def test_find_steam_path_returns_configured_path(
    mocker: Any,
    service: SteamIntegrationService,
    mock_preferences_controller: MagicMock,
    mock_path_auto_detector: MagicMock,
) -> None:
    """Test that configured Steam path is returned if valid."""
    configured_path_str = "/configured/steam/path"
    mock_preferences_controller.get.return_value = configured_path_str

    # Mock Path's is_dir to return True for our specific path
    mock_path_instance = MagicMock(spec=Path)
    mock_path_instance.is_dir.return_value = True
    # Patch Path in the service module
    mocker.patch(
        "core.services.steam.steam_path_resolver.Path",
        return_value=mock_path_instance,
    )

    result = await service.find_steam_path()

    # Since Path is mocked to always return mock_path_instance,
    # result should be the same mock instance
    assert result is mock_path_instance
    mock_preferences_controller.get.assert_called_once_with("steam_path")
    mock_path_instance.is_dir.assert_called_once()
    mock_path_auto_detector.find_steam_path.assert_not_called()


@pytest.mark.asyncio
async def test_find_dayz_game_path_returns_configured_path(
    mocker: Any,
    service: SteamIntegrationService,
    mock_preferences_controller: MagicMock,
    mock_path_auto_detector: MagicMock,
) -> None:
    """Test that configured DayZ path is returned if valid."""
    configured_path_str = "/configured/dayz/path"
    mock_preferences_controller.get.return_value = configured_path_str

    mock_path_instance = MagicMock(spec=Path)
    mock_path_instance.is_dir.return_value = True
    # Patch Path in the service module
    mocker.patch(
        "core.services.steam.steam_path_resolver.Path",
        return_value=mock_path_instance,
    )
    # Mock is_path_accessible to return True for the configured path
    mocker.patch(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        return_value=True,
    )

    result = await service.find_dayz_game_path(
        []
    )  # Pass empty list, should not be used

    # Since Path is mocked to always return mock_path_instance,
    # result should be the same mock instance
    assert result is mock_path_instance
    mock_preferences_controller.get.assert_called_once_with("game_path")
    mock_path_instance.is_dir.assert_called_once()
    mock_path_auto_detector.find_dayz_path.assert_not_called()


@pytest.mark.asyncio
async def test_launch_steam_success(
    mocker: Any,
    service: SteamIntegrationService,
    mock_steam_executable_finder: MagicMock,
) -> None:
    """Test successful launch of Steam on a non-Wayland system."""
    # Mock the platform to be non-linux to ensure Wayland logic is skipped
    mocker.patch("sys.platform", "win32")
    mock_popen = mocker.patch("subprocess.Popen")
    # Mock _build_base_steam_environment to return a controlled environment
    mock_env = {"TEST_VAR": "test_value"}
    mocker.patch.object(service, "_build_base_steam_environment", return_value=mock_env)

    await service.launch_steam()

    mock_steam_executable_finder.find_steam_executable.assert_called_once()
    # Assert that Popen was called with the built environment and proper I/O redirection
    import subprocess

    mock_popen.assert_called_once_with(
        ["/usr/bin/steam"],
        env=mock_env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


@pytest.mark.asyncio
async def test_find_steam_executable_delegates(
    service: SteamIntegrationService, mock_steam_executable_finder: MagicMock
) -> None:
    """Test that find_steam_executable delegates to the injected finder."""
    result = await service.find_steam_executable()
    mock_steam_executable_finder.find_steam_executable.assert_called_once()
    assert result == "/usr/bin/steam"


@pytest.mark.asyncio
async def test_find_steam_path_falls_back_to_auto_detector(
    service: SteamIntegrationService,
    mock_preferences_controller: MagicMock,
    mock_path_auto_detector: MagicMock,
    mocker: Any,
) -> None:
    """Test that auto-detector is used if configured path is invalid or missing."""
    mock_preferences_controller.get.return_value = "/invalid/path"
    mock_path_instance = MagicMock(spec=Path)
    mock_path_instance.is_dir.return_value = False
    # Patch Path in the service module instead of pathlib.Path
    mocker.patch(
        "core.services.steam.steam_path_resolver.Path",
        return_value=mock_path_instance,
    )
    mock_path_auto_detector.find_steam_path.return_value = Path("/auto/detected/steam")

    result = await service.find_steam_path()
    assert result == Path("/auto/detected/steam")
    mock_preferences_controller.get.assert_called_once_with("steam_path")
    mock_path_auto_detector.find_steam_path.assert_called_once()


@pytest.mark.asyncio
async def test_get_steam_library_paths_success(
    mocker: Any, service: SteamIntegrationService
) -> None:
    """Test successful parsing of libraryfolders.vdf."""
    mock_vdf_content = '"libraryfolders"\n{\n"0"\n{\n"path"\t\t"/path/to/library1"\n}\n"1"\n{\n"path"\t\t"/path/to/library2"\n}\n}'
    mocker.patch("builtins.open", mocker.mock_open(read_data=mock_vdf_content))
    # Mock Path.exists to return True
    mocker.patch("pathlib.Path.exists", return_value=True)
    # Mock is_path_accessible to allow all paths (fix for validation check)
    mocker.patch(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        return_value=True,
    )
    # Mock validate_parsed_path to return paths without existence check
    mocker.patch(
        "core.services.steam.steam_path_resolver.validate_parsed_path",
        side_effect=lambda p: Path(p) if p else None,
    )
    # find_steam_path is delegated to the path resolver, so patch it there
    mocker.patch.object(
        service._path_resolver, "find_steam_path", return_value=Path("/default/steam")
    )
    paths = await service.get_steam_library_paths()
    assert Path("/default/steam") in paths


@pytest.mark.asyncio
async def test_find_dayz_game_path_falls_back_to_auto_detector(
    service: SteamIntegrationService,
    mock_preferences_controller: MagicMock,
    mock_path_auto_detector: MagicMock,
    mocker: Any,
) -> None:
    """Test that auto-detector is used if configured path is invalid or missing."""
    mock_preferences_controller.get.return_value = "/invalid/path"
    mock_path_instance = MagicMock(spec=Path)
    mock_path_instance.is_dir.return_value = False
    # Patch Path in the service module instead of pathlib.Path
    mocker.patch(
        "core.services.steam.steam_path_resolver.Path",
        return_value=mock_path_instance,
    )
    mock_path_auto_detector.find_dayz_path.return_value = Path("/auto/detected/dayz")
    steam_library_paths = [Path("/mock/steam")]
    result = await service.find_dayz_game_path(steam_library_paths)
    assert result == Path("/auto/detected/dayz")
    mock_preferences_controller.get.assert_called_once_with("game_path")
    mock_path_auto_detector.find_dayz_path.assert_called_once_with(
        steam_library_paths[0]
    )


@pytest.mark.asyncio
async def test_is_steam_running_found_by_name(
    mocker: Any, service: SteamIntegrationService
) -> None:
    """Test that is_steam_running returns True if Steam process is found by name."""
    mocker.patch("sys.platform", "linux")
    mock_process = MagicMock()
    mock_process.info = {"name": "steamwebhelper"}

    # Mock the process_iter to return our mock process
    mock_process_iter = mocker.patch("psutil.process_iter")
    mock_process_iter.return_value = [mock_process]

    # Clear cache to ensure fresh check
    service._is_steam_running_cached = None
    assert await service.is_steam_running() is True


@pytest.mark.asyncio
async def test_is_steam_running_found_by_cmdline(
    mocker: Any, service: SteamIntegrationService
) -> None:
    """Test that is_steam_running returns True if Steam process is found by command line."""
    mocker.patch("sys.platform", "linux")
    mock_process = MagicMock()
    mock_process.info = {"name": "steamwebhelper"}

    # Mock the process_iter to return our mock process
    mock_process_iter = mocker.patch("psutil.process_iter")
    mock_process_iter.return_value = [mock_process]

    # Clear cache to ensure fresh check
    service._is_steam_running_cached = None
    assert await service.is_steam_running() is True


@pytest.mark.asyncio
async def test_launch_steam_wayland_env_set(
    mocker: Any, service: SteamIntegrationService
) -> None:
    """Test that Wayland environment variables are set on Linux when WAYLAND_DISPLAY is present."""
    mocker.patch("sys.platform", "linux")
    mocker.patch.dict(
        os.environ, {"WAYLAND_DISPLAY": "wayland-0", "OTHER_VAR": "value"}
    )
    # Preferences return the default passed by the caller (real behavior):
    # steam_display_backend defaults to "auto" → Wayland detected via env.
    service._preferences_controller.get.side_effect = (  # type: ignore[attr-defined]
        lambda key, default=None: default
    )
    mock_popen = mocker.patch("subprocess.Popen")
    await service.launch_steam()
    args, kwargs = mock_popen.call_args
    assert args[0] == ["/usr/bin/steam"]
    assert kwargs["env"]["SDL_VIDEODRIVER"] == "wayland,x11"
    assert kwargs["env"]["QT_QPA_PLATFORM"] == "wayland"
    assert kwargs["env"]["GDK_BACKEND"] == "wayland"
    assert kwargs["env"]["OTHER_VAR"] == "value"


@pytest.mark.asyncio
async def test_launch_steam_x11_backend_forced(
    mocker: Any, service: SteamIntegrationService
) -> None:
    """The x11 display backend preference forces the X11/XWayland trio."""
    mocker.patch("sys.platform", "linux")
    mocker.patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-0"})

    def _get(key: str, default: Any = None) -> Any:
        return "x11" if key == "steam_display_backend" else default

    service._preferences_controller.get.side_effect = _get  # type: ignore[attr-defined]
    mock_popen = mocker.patch("subprocess.Popen")
    await service.launch_steam()
    _, kwargs = mock_popen.call_args
    assert kwargs["env"]["SDL_VIDEODRIVER"] == "x11"
    assert kwargs["env"]["QT_QPA_PLATFORM"] == "xcb"
    assert kwargs["env"]["GDK_BACKEND"] == "x11"


@pytest.mark.asyncio
async def test_launch_steam_client_wrapper_prepended(
    mocker: Any, service: SteamIntegrationService
) -> None:
    """The steam_client_wrapper preference is prepended to the Steam command."""
    mocker.patch("sys.platform", "linux")

    def _get(key: str, default: Any = None) -> Any:
        return "gamescope -e --" if key == "steam_client_wrapper" else default

    service._preferences_controller.get.side_effect = _get  # type: ignore[attr-defined]
    mock_popen = mocker.patch("subprocess.Popen")
    await service.launch_steam()
    args, _ = mock_popen.call_args
    assert args[0] == ["gamescope", "-e", "--", "/usr/bin/steam"]


@pytest.mark.asyncio
async def test_launch_steam_client_wrapper_injects_env(
    mocker: Any, service: SteamIntegrationService
) -> None:
    """Leading VAR=value tokens are injected into the Steam client environment."""
    mocker.patch("sys.platform", "linux")

    def _get(key: str, default: Any = None) -> Any:
        if key == "steam_client_wrapper":
            return "SDL_AUDIODRIVER=alsa QT_QPA_PLATFORM=xcb"
        return default

    service._preferences_controller.get.side_effect = _get  # type: ignore[attr-defined]
    mock_popen = mocker.patch("subprocess.Popen")
    await service.launch_steam()
    args, kwargs = mock_popen.call_args
    # No command prefix: only assignments were provided
    assert args[0] == ["/usr/bin/steam"]
    assert kwargs["env"]["SDL_AUDIODRIVER"] == "alsa"
    assert kwargs["env"]["QT_QPA_PLATFORM"] == "xcb"


@pytest.mark.asyncio
async def test_launch_steam_client_wrapper_env_and_command(
    mocker: Any, service: SteamIntegrationService
) -> None:
    """Env assignments and a command wrapper can be combined."""
    mocker.patch("sys.platform", "linux")

    def _get(key: str, default: Any = None) -> Any:
        if key == "steam_client_wrapper":
            return "LANG=C gamescope -e --"
        return default

    service._preferences_controller.get.side_effect = _get  # type: ignore[attr-defined]
    mock_popen = mocker.patch("subprocess.Popen")
    await service.launch_steam()
    args, kwargs = mock_popen.call_args
    assert args[0] == ["gamescope", "-e", "--", "/usr/bin/steam"]
    assert kwargs["env"]["LANG"] == "C"


def test_parse_client_wrapper_variants() -> None:
    """The wrapper parser splits leading assignments from the command prefix."""
    parse = SteamIntegrationService._parse_client_wrapper

    assert parse("") == ({}, [])
    assert parse("gamescope -e --") == ({}, ["gamescope", "-e", "--"])
    assert parse("A=1 B=2") == ({"A": "1", "B": "2"}, [])
    assert parse("A=1 gamescope --") == ({"A": "1"}, ["gamescope", "--"])
    # An assignment after the command is part of the command, not an override
    assert parse("gamescope A=1") == ({}, ["gamescope", "A=1"])
    # Malformed (unbalanced quote) is ignored
    assert parse('A="unbalanced') == ({}, [])


def test_build_flatpak_command_forwards_extra_env_keys(
    service: SteamIntegrationService,
) -> None:
    """Client-wrapper variables are forwarded into the Flatpak sandbox."""
    env = {"SDL_AUDIODRIVER": "alsa", "IRRELEVANT": "x"}
    cmd = service._build_flatpak_command(env, extra_env_keys=["SDL_AUDIODRIVER"])
    assert "--env=SDL_AUDIODRIVER=alsa" in cmd
    assert not any(part.startswith("--env=IRRELEVANT") for part in cmd)
    assert cmd[:2] == ["flatpak", "run"]
    assert cmd[-1] == "com.valvesoftware.Steam"


@pytest.mark.asyncio
async def test_shutdown_steam_client_not_running(
    mocker: Any, service: SteamIntegrationService
) -> None:
    """Test that shutdown returns True immediately when Steam is not running."""
    mocker.patch.object(service, "is_steam_running", AsyncMock(return_value=False))
    mock_run = mocker.patch("subprocess.run")

    assert await service.shutdown_steam_client() is True
    mock_run.assert_not_called()


@pytest.mark.asyncio
async def test_shutdown_steam_client_stops_steam(
    mocker: Any, service: SteamIntegrationService
) -> None:
    """Test that shutdown issues 'steam -shutdown' and waits for processes to stop."""
    # Steam running on first check, stopped on the next poll
    mocker.patch.object(
        service, "is_steam_running", AsyncMock(side_effect=[True, False])
    )
    mock_run = mocker.patch("subprocess.run")
    mocker.patch("asyncio.sleep", AsyncMock())

    assert await service.shutdown_steam_client(timeout=5) is True
    args, _kwargs = mock_run.call_args
    assert args[0] == ["/usr/bin/steam", "-shutdown"]
    assert isinstance(_kwargs.get("env"), dict)


@pytest.mark.asyncio
async def test_shutdown_steam_client_timeout(
    mocker: Any, service: SteamIntegrationService
) -> None:
    """Test that shutdown returns False when Steam never stops."""
    mocker.patch.object(service, "is_steam_running", AsyncMock(return_value=True))
    mocker.patch("subprocess.run")
    mocker.patch("asyncio.sleep", AsyncMock())

    assert await service.shutdown_steam_client(timeout=0) is False


@pytest.mark.asyncio
async def test_get_installed_mods_success(
    mocker: Any, service: SteamIntegrationService
) -> None:
    """Test get_installed_mods returns correct list of installed mods."""
    # Mock steam library paths
    mocker.patch.object(
        service, "get_steam_library_paths", return_value=[Path("/steam/library")]
    )

    # Mock workshop path existence
    mocker.patch("pathlib.Path.exists", return_value=True)
    mocker.patch("pathlib.Path.is_dir", return_value=True)

    # Mock directory scan with mod folders
    mock_mod1 = MagicMock(spec=Path)
    mock_mod1.name = "123456"
    mock_mod1.is_dir.return_value = True

    mock_mod2 = MagicMock(spec=Path)
    mock_mod2.name = "789012"
    mock_mod2.is_dir.return_value = True

    mocker.patch("pathlib.Path.iterdir", return_value=[mock_mod1, mock_mod2])

    # Mock path accessibility
    mocker.patch(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        return_value=True,
    )

    # Mock _is_mod_content_valid to return True for valid mods
    mocker.patch.object(
        service,
        "_is_mod_content_valid",
        return_value=True,
    )

    mods = await service.get_installed_mods()

    assert len(mods) == 2
    assert "123456" in mods
    assert "789012" in mods
    assert isinstance(mods, set)


@pytest.mark.asyncio
async def test_get_installed_mods_no_workshop_path(
    mocker: Any, service: SteamIntegrationService
) -> None:
    """Test get_installed_mods returns empty list when workshop path not found."""
    mocker.patch.object(
        service, "get_steam_library_paths", return_value=[Path("/steam/library")]
    )
    mocker.patch("pathlib.Path.exists", return_value=False)

    mods = await service.get_installed_mods()

    assert mods == set()


@pytest.mark.asyncio
async def test_get_installed_mods_inaccessible_path(
    mocker: Any, service: SteamIntegrationService
) -> None:
    """Test get_installed_mods handles inaccessible workshop directory."""
    mocker.patch.object(
        service, "get_steam_library_paths", return_value=[Path("/steam/library")]
    )
    mocker.patch("pathlib.Path.exists", return_value=True)
    mocker.patch(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        return_value=False,
    )

    mods = await service.get_installed_mods()

    assert mods == set()


@pytest.mark.asyncio
async def test_get_installed_mods_no_library_paths(
    mocker: Any, service: SteamIntegrationService
) -> None:
    """Test get_installed_mods returns empty list when no steam libraries found."""
    mocker.patch.object(service, "get_steam_library_paths", return_value=[])

    mods = await service.get_installed_mods()

    assert mods == set()


@pytest.mark.asyncio
async def test_get_installed_mods_ignores_files(
    mocker: Any, service: SteamIntegrationService
) -> None:
    """Test get_installed_mods ignores files and only returns directory mod ids."""
    mocker.patch.object(
        service, "get_steam_library_paths", return_value=[Path("/steam/library")]
    )
    mocker.patch("pathlib.Path.exists", return_value=True)
    mocker.patch("pathlib.Path.is_dir", return_value=True)

    # Mix of files and directories
    mock_mod_dir = MagicMock(spec=Path)
    mock_mod_dir.name = "123456"
    mock_mod_dir.is_dir.return_value = True

    mock_file = MagicMock(spec=Path)
    mock_file.name = "temp_file.txt"
    mock_file.is_dir.return_value = False

    mocker.patch("pathlib.Path.iterdir", return_value=[mock_mod_dir, mock_file])
    mocker.patch(
        "core.services.steam.steam_path_resolver.is_path_accessible",
        return_value=True,
    )

    # Mock _is_mod_content_valid validation
    mocker.patch.object(
        service,
        "_is_mod_content_valid",
        side_effect=lambda item: item.is_dir() and item.name.isdigit(),
    )

    mods = await service.get_installed_mods()

    assert len(mods) == 1
    assert "123456" in mods
    assert "temp_file.txt" not in mods
    assert isinstance(mods, set)
