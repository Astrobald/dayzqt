import asyncio
from collections.abc import Generator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.services.steam.steam_executable_finder import SteamExecutableFinder
from core.services.steam.steam_utils import reset_connectivity_cache


@pytest.fixture(autouse=True)
def _reset_connectivity_cache() -> Generator[None, None, None]:
    """Isolate the module-level connectivity cache between tests."""
    reset_connectivity_cache()
    yield
    reset_connectivity_cache()


@pytest.fixture
def finder() -> SteamExecutableFinder:
    return SteamExecutableFinder()


@pytest.mark.asyncio
@patch("sys.platform", "linux")
@patch("asyncio.create_subprocess_exec")
async def test_is_steam_running_linux_running(
    mock_create_subprocess: MagicMock, finder: SteamExecutableFinder
) -> None:
    """Test is_steam_running on Linux when Steam is running."""
    mock_proc = AsyncMock()
    mock_proc.communicate.return_value = (b"", b"")
    mock_proc.returncode = 0
    mock_create_subprocess.return_value = mock_proc

    result = await finder.is_steam_running()
    assert result is True
    mock_create_subprocess.assert_called_once_with(
        "pgrep",
        "-f",
        r"(^|[^A-Za-z0-9_.-])steamwebhelper([^A-Za-z0-9_.-]|$)",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )


@pytest.mark.asyncio
@patch("sys.platform", "linux")
@patch("asyncio.create_subprocess_exec")
async def test_is_steam_running_linux_not_running(
    mock_create_subprocess: MagicMock, finder: SteamExecutableFinder
) -> None:
    """Test is_steam_running on Linux when Steam is not running."""
    mock_proc = AsyncMock()
    mock_proc.communicate.return_value = (b"", b"")
    mock_proc.returncode = 1
    mock_create_subprocess.return_value = mock_proc

    result = await finder.is_steam_running()
    assert result is False
    mock_create_subprocess.assert_called_once()


@pytest.mark.asyncio
@patch("sys.platform", "linux")
@patch("asyncio.create_subprocess_exec")
async def test_is_steam_running_linux_timeout(
    mock_create_subprocess: MagicMock, finder: SteamExecutableFinder
) -> None:
    """Test is_steam_running on Linux with timeout."""
    mock_proc = AsyncMock()
    mock_proc.communicate.side_effect = TimeoutError()
    mock_create_subprocess.return_value = mock_proc

    result = await finder.is_steam_running()
    assert result is False


@pytest.mark.asyncio
@patch("sys.platform", "win32")
@patch("core.services.steam.steam_executable_finder._is_steam_running_windows_async")
async def test_is_steam_running_windows_running(
    mock_is_running: AsyncMock, finder: SteamExecutableFinder
) -> None:
    """Test is_steam_running on Windows when Steam is running."""
    mock_is_running.return_value = True

    result = await finder.is_steam_running()
    assert result is True
    mock_is_running.assert_called_once()


@pytest.mark.asyncio
@patch("sys.platform", "win32")
@patch("core.services.steam.steam_executable_finder._is_steam_running_windows_async")
async def test_is_steam_running_windows_not_running(
    mock_is_running: AsyncMock, finder: SteamExecutableFinder
) -> None:
    """Test is_steam_running on Windows when Steam is not running."""
    mock_is_running.return_value = False

    result = await finder.is_steam_running()
    assert result is False
    mock_is_running.assert_called_once()


@pytest.mark.asyncio
@patch("sys.platform", "darwin")
async def test_is_steam_running_macos(finder: SteamExecutableFinder) -> None:
    """Test is_steam_running on macOS (assumes running)."""
    result = await finder.is_steam_running()
    assert result is True


@pytest.mark.asyncio
@patch("sys.platform", "linux")
@patch("shutil.which")
@patch("asyncio.create_subprocess_exec")
async def test_find_steam_executable_linux_flatpak(
    mock_create_subprocess: MagicMock,
    mock_which: MagicMock,
    finder: SteamExecutableFinder,
) -> None:
    """Test find_steam_executable on Linux with Flatpak."""
    mock_which.return_value = None
    mock_proc = AsyncMock()
    mock_proc.communicate.return_value = (b"com.valvesoftware.Steam", b"")
    mock_create_subprocess.return_value = mock_proc

    result = await finder.find_steam_executable()
    assert result == "flatpak"


@pytest.mark.asyncio
@patch("sys.platform", "linux")
@patch("shutil.which")
@patch("asyncio.create_subprocess_exec")
async def test_find_steam_executable_linux_standard(
    mock_create_subprocess: MagicMock,
    mock_which: MagicMock,
    finder: SteamExecutableFinder,
) -> None:
    """Test find_steam_executable on Linux with standard installation."""
    mock_which.return_value = "steam"
    mock_proc = AsyncMock()
    mock_proc.communicate.return_value = (b"", b"")
    mock_create_subprocess.return_value = mock_proc

    result = await finder.find_steam_executable()
    assert result == "steam"


@pytest.mark.asyncio
@patch("sys.platform", "linux")
@patch("shutil.which")
@patch("asyncio.create_subprocess_exec")
async def test_find_steam_executable_linux_not_found(
    mock_create_subprocess: MagicMock,
    mock_which: MagicMock,
    finder: SteamExecutableFinder,
) -> None:
    """Test find_steam_executable on Linux when not found."""
    mock_which.return_value = None
    mock_proc = AsyncMock()
    mock_proc.communicate.return_value = (b"", b"")
    mock_create_subprocess.return_value = mock_proc

    result = await finder.find_steam_executable()
    assert result is None


@pytest.mark.asyncio
@patch("sys.platform", "win32")
@patch("core.services.steam.steam_executable_finder._find_steam_windows_async")
async def test_find_steam_executable_windows(
    mock_find_windows: AsyncMock, finder: SteamExecutableFinder
) -> None:
    """Test find_steam_executable on Windows."""
    mock_find_windows.return_value = "C:\\Program Files\\Steam\\steam.exe"

    result = await finder.find_steam_executable()
    assert result == "C:\\Program Files\\Steam\\steam.exe"


@pytest.mark.asyncio
@patch("sys.platform", "darwin")
@patch("shutil.which")
async def test_find_steam_executable_macos_found(
    mock_which: MagicMock, finder: SteamExecutableFinder
) -> None:
    """Test find_steam_executable on macOS when found."""
    mock_which.return_value = "steam"

    result = await finder.find_steam_executable()
    assert result == "steam"


@pytest.mark.asyncio
@patch("sys.platform", "darwin")
@patch("shutil.which")
async def test_find_steam_executable_macos_not_found(
    mock_which: MagicMock, finder: SteamExecutableFinder
) -> None:
    """Test find_steam_executable on macOS when not found."""
    mock_which.return_value = None

    result = await finder.find_steam_executable()
    assert result is None


@pytest.mark.asyncio
@patch("core.services.steam.steam_utils.aiohttp.ClientSession")
async def test_is_steam_connected_success(
    mock_session_class: MagicMock, finder: SteamExecutableFinder
) -> None:
    """Test is_steam_connected with successful connection."""
    mock_session = MagicMock()
    mock_response = AsyncMock()
    mock_response.status = 200
    mock_session.get.return_value.__aenter__.return_value = mock_response
    mock_session_class.return_value.__aenter__.return_value = mock_session

    result = await finder.is_steam_connected()
    assert result is True


@pytest.mark.asyncio
@patch("core.services.steam.steam_utils.aiohttp.ClientSession")
async def test_is_steam_connected_bad_status(
    mock_session_class: MagicMock, finder: SteamExecutableFinder
) -> None:
    """Test is_steam_connected with bad HTTP status."""
    mock_session = MagicMock()
    mock_response = AsyncMock()
    mock_response.status = 503
    mock_session.get.return_value.__aenter__.return_value = mock_response
    mock_session_class.return_value.__aenter__.return_value = mock_session

    result = await finder.is_steam_connected()
    assert result is False


@pytest.mark.asyncio
@patch("core.services.steam.steam_utils.aiohttp.ClientSession")
async def test_is_steam_connected_client_error(
    mock_session_class: MagicMock, finder: SteamExecutableFinder
) -> None:
    """Test is_steam_connected with client error."""
    import aiohttp

    mock_session_class.side_effect = aiohttp.ClientError("Connection failed")

    result = await finder.is_steam_connected()
    assert result is False


@pytest.mark.asyncio
@patch("core.services.steam.steam_utils.aiohttp.ClientSession")
async def test_is_steam_connected_timeout_error(
    mock_session_class: MagicMock, finder: SteamExecutableFinder
) -> None:
    """Test is_steam_connected with timeout error."""
    mock_session_class.side_effect = TimeoutError()

    result = await finder.is_steam_connected()
    assert result is False
