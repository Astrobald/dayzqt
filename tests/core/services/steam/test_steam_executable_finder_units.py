"""Unit tests for SteamExecutableFinder (pure/mock-based, no real Steam runtime)."""

import os
import sys
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.services.steam.steam_executable_finder import (
    SteamExecutableFinder,
    _find_steam_windows_async,
    _is_steam_running_windows_async,
)


@pytest.fixture
def finder() -> SteamExecutableFinder:
    return SteamExecutableFinder()


# --------------------------------------------------------------------------- #
# shutdown
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_shutdown_calls_task_manager_shutdown(
    finder: SteamExecutableFinder,
) -> None:
    """shutdown delegates to the internal AsyncTaskManager."""
    mock_manager = MagicMock()
    mock_manager.shutdown = AsyncMock()
    finder._task_manager = mock_manager

    await finder.shutdown()

    mock_manager.shutdown.assert_awaited_once()


# --------------------------------------------------------------------------- #
# _find_steam_windows_async — line 37-80
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_find_steam_windows_winreg_import_error() -> None:
    """When winreg cannot be imported, the function returns None."""
    with patch.dict(sys.modules, {"winreg": None}):
        result = await _find_steam_windows_async()
    assert result is None


@pytest.mark.asyncio
async def test_find_steam_windows_registry_hklm_found() -> None:
    """Registry HKLM key returns steam.exe path when it exists."""
    mock_winreg = MagicMock()
    mock_key = MagicMock()
    mock_winreg.HKEY_LOCAL_MACHINE = 2147483649
    mock_winreg.OpenKey.return_value.__enter__.return_value = mock_key
    mock_winreg.QueryValueEx.return_value = (r"C:\Steam",)

    with (
        patch.dict(sys.modules, {"winreg": mock_winreg}),
        patch("os.path.exists", return_value=True),
    ):
        result = await _find_steam_windows_async()

    assert result == os.path.join(r"C:\Steam", "steam.exe")
    mock_winreg.OpenKey.assert_called_once_with(
        mock_winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam"
    )
    mock_winreg.QueryValueEx.assert_called_once_with(mock_key, "InstallPath")


@pytest.mark.asyncio
async def test_find_steam_windows_registry_hklm_oserror_falls_to_hkcu() -> None:
    """HKLM registry key raises OSError; falls through to HKCU lookup."""
    mock_winreg = MagicMock()
    mock_winreg.HKEY_LOCAL_MACHINE = 2147483649
    mock_winreg.HKEY_CURRENT_USER = 2147483650
    mock_winreg.OpenKey.side_effect = OSError("access denied")

    with (
        patch.dict(sys.modules, {"winreg": mock_winreg}),
        patch("os.path.exists", return_value=False),
        patch("shutil.which", return_value=None),
    ):
        result = await _find_steam_windows_async()

    assert result is None
    assert mock_winreg.OpenKey.call_count == 2


@pytest.mark.asyncio
async def test_find_steam_windows_registry_hkcu_found() -> None:
    """HKCU registry key returns steam.exe path when HKLM raises OSError."""
    mock_winreg = MagicMock()
    mock_winreg.HKEY_LOCAL_MACHINE = 2147483649
    mock_winreg.HKEY_CURRENT_USER = 2147483650

    call_count = {"n": 0}

    def open_key_side_effect(hkey: Any, subkey: str) -> Any:
        call_count["n"] += 1
        if hkey == mock_winreg.HKEY_LOCAL_MACHINE:
            raise OSError("not found")
        mock_winreg.QueryValueEx.return_value = (r"C:\Users\steam",)
        return mock_winreg.OpenKey.return_value

    mock_winreg.OpenKey.side_effect = open_key_side_effect

    with (
        patch.dict(sys.modules, {"winreg": mock_winreg}),
        patch("os.path.exists", return_value=True),
    ):
        result = await _find_steam_windows_async()

    assert result == os.path.join(r"C:\Users\steam", "steam.exe")


@pytest.mark.asyncio
async def test_find_steam_windows_common_path_found() -> None:
    """Steam found in common installation path when registry fails."""
    mock_winreg = MagicMock()
    mock_winreg.HKEY_LOCAL_MACHINE = 2147483649
    mock_winreg.HKEY_CURRENT_USER = 2147483650
    mock_winreg.OpenKey.side_effect = OSError("not found")

    found_paths = {
        r"C:\Program Files (x86)\Steam\steam.exe",
        r"C:\Program Files\Steam\steam.exe",
        r"C:\Users\test\AppData\Local\Steam\steam.exe",
    }

    env_map = {
        "%ProgramFiles(x86)%": r"C:\Program Files (x86)",
        "%ProgramFiles%": r"C:\Program Files",
        "%LocalAppData%": r"C:\Users\test\AppData\Local",
    }

    def exists_side_effect(path: str) -> bool:
        return path in found_paths

    def expandvars_mock(path: str) -> str:
        for k, v in env_map.items():
            path = path.replace(k, v)
        return path

    with (
        patch.dict(sys.modules, {"winreg": mock_winreg}),
        patch("os.path.exists", side_effect=exists_side_effect),
        patch("os.path.expandvars", side_effect=expandvars_mock),
        patch("shutil.which", return_value=None),
    ):
        result = await _find_steam_windows_async()

    assert result == r"C:\Program Files (x86)\Steam\steam.exe"


@pytest.mark.asyncio
async def test_find_steam_windows_common_path_programfiles_found() -> None:
    """Steam found in %ProgramFiles% common path when HKLM fails."""
    mock_winreg = MagicMock()
    mock_winreg.OpenKey.side_effect = OSError("not found")

    target_path = r"C:\Program Files\Steam\steam.exe"

    env_map = {
        "%ProgramFiles%": r"C:\Program Files",
    }

    def expandvars_mock(path: str) -> str:
        for k, v in env_map.items():
            path = path.replace(k, v)
        return path

    with (
        patch.dict(sys.modules, {"winreg": mock_winreg}),
        patch("os.path.exists", side_effect=lambda p: p == target_path),
        patch("os.path.expandvars", side_effect=expandvars_mock),
        patch("shutil.which", return_value=None),
    ):
        result = await _find_steam_windows_async()

    assert result == target_path


@pytest.mark.asyncio
async def test_find_steam_windows_path_found() -> None:
    """Steam found in PATH when registry and common paths fail."""
    mock_winreg = MagicMock()
    mock_winreg.OpenKey.side_effect = OSError("not found")

    with (
        patch.dict(sys.modules, {"winreg": mock_winreg}),
        patch("os.path.exists", return_value=False),
        patch("shutil.which", return_value="/usr/bin/steam"),
    ):
        result = await _find_steam_windows_async()

    assert result == "/usr/bin/steam"


@pytest.mark.asyncio
async def test_find_steam_windows_not_found_returns_none() -> None:
    """Returns None when Steam is not found anywhere on Windows."""
    mock_winreg = MagicMock()
    mock_winreg.OpenKey.side_effect = OSError("not found")

    with (
        patch.dict(sys.modules, {"winreg": mock_winreg}),
        patch("os.path.exists", return_value=False),
        patch("shutil.which", return_value=None),
    ):
        result = await _find_steam_windows_async()

    assert result is None


# --------------------------------------------------------------------------- #
# _is_steam_running_windows_async — line 85-102
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
@patch("asyncio.create_subprocess_exec")
async def test_is_steam_running_windows_success_running(
    mock_create_subprocess: MagicMock,
) -> None:
    """Steam is running when 'steam.exe' appears in tasklist output."""
    mock_proc = AsyncMock()
    mock_proc.communicate.return_value = (b"steam.exe", b"")
    mock_proc.returncode = 0
    mock_create_subprocess.return_value = mock_proc

    result = await _is_steam_running_windows_async()
    assert result is True


@pytest.mark.asyncio
@patch("asyncio.create_subprocess_exec")
async def test_is_steam_running_windows_success_not_running(
    mock_create_subprocess: MagicMock,
) -> None:
    """Steam is not running when 'steam.exe' is absent from tasklist output."""
    mock_proc = AsyncMock()
    mock_proc.communicate.return_value = (b"notepad.exe", b"")
    mock_proc.returncode = 1
    mock_create_subprocess.return_value = mock_proc

    result = await _is_steam_running_windows_async()
    assert result is False


@pytest.mark.asyncio
async def test_is_steam_running_windows_timeout() -> None:
    """Timeout waiting for tasklist returns False."""
    mock_proc = AsyncMock()
    mock_proc.communicate.side_effect = TimeoutError()

    with patch("asyncio.create_subprocess_exec", return_value=mock_proc):
        result = await _is_steam_running_windows_async()

    assert result is False


@pytest.mark.asyncio
async def test_is_steam_running_windows_oserror() -> None:
    """OSError from subprocess creation returns False."""
    with patch("asyncio.create_subprocess_exec", side_effect=OSError("cmd not found")):
        result = await _is_steam_running_windows_async()

    assert result is False


@pytest.mark.asyncio
async def test_is_steam_running_windows_file_not_found() -> None:
    """FileNotFoundError from subprocess creation returns False."""
    with patch("asyncio.create_subprocess_exec", side_effect=FileNotFoundError()):
        result = await _is_steam_running_windows_async()

    assert result is False


# --------------------------------------------------------------------------- #
# _find_steam_linux_async — flatpak timeout/error paths (line 177-180)
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
@patch("shutil.which")
@patch("asyncio.create_subprocess_exec")
async def test_find_steam_linux_flatpak_timeout_falls_through(
    mock_create_subprocess: MagicMock, mock_which: MagicMock
) -> None:
    """Flatpak timeout causes fallback to shutil.which."""
    mock_proc = AsyncMock()
    mock_proc.communicate.side_effect = TimeoutError()
    mock_create_subprocess.return_value = mock_proc
    mock_which.return_value = "steam"

    result = await SteamExecutableFinder._find_steam_linux_async()

    assert result == "steam"


@pytest.mark.asyncio
@patch("shutil.which")
@patch("asyncio.create_subprocess_exec")
async def test_find_steam_linux_flatpak_oserror_falls_through(
    mock_create_subprocess: MagicMock, mock_which: MagicMock
) -> None:
    """OSError from flatpak subprocess causes fallback to shutil.which."""
    mock_create_subprocess.side_effect = OSError("flatpak not found")
    mock_which.return_value = "/usr/bin/steam"

    result = await SteamExecutableFinder._find_steam_linux_async()

    assert result == "/usr/bin/steam"


@pytest.mark.asyncio
@patch("shutil.which")
@patch("asyncio.create_subprocess_exec")
async def test_find_steam_linux_flatpak_filenotfound_falls_through(
    mock_create_subprocess: MagicMock, mock_which: MagicMock
) -> None:
    """FileNotFoundError from flatpak subprocess causes fallback to shutil.which."""
    mock_create_subprocess.side_effect = FileNotFoundError()
    mock_which.return_value = None

    result = await SteamExecutableFinder._find_steam_linux_async()

    assert result is None


# --------------------------------------------------------------------------- #
# _is_steam_running_linux_async — error paths (line 237-243)
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
@patch("asyncio.create_subprocess_exec")
async def test_is_steam_running_linux_filenot_found(
    mock_create_subprocess: MagicMock,
) -> None:
    """FileNotFoundError from pgrep returns False."""
    mock_create_subprocess.side_effect = FileNotFoundError()

    result = await SteamExecutableFinder._is_steam_running_linux_async()

    assert result is False


@pytest.mark.asyncio
@patch("asyncio.create_subprocess_exec")
async def test_is_steam_running_linux_oserror(
    mock_create_subprocess: MagicMock,
) -> None:
    """OSError from pgrep returns False."""
    mock_create_subprocess.side_effect = OSError("permission denied")

    result = await SteamExecutableFinder._is_steam_running_linux_async()

    assert result is False


@pytest.mark.asyncio
@patch("asyncio.create_subprocess_exec")
async def test_is_steam_running_linux_runtime_error(
    mock_create_subprocess: MagicMock,
) -> None:
    """RuntimeError from pgrep returns False."""
    mock_create_subprocess.side_effect = RuntimeError("bad state")

    result = await SteamExecutableFinder._is_steam_running_linux_async()

    assert result is False


@pytest.mark.asyncio
@patch("asyncio.create_subprocess_exec")
async def test_is_steam_running_linux_value_error(
    mock_create_subprocess: MagicMock,
) -> None:
    """ValueError from pgrep returns False."""
    mock_create_subprocess.side_effect = ValueError("bad value")

    result = await SteamExecutableFinder._is_steam_running_linux_async()

    assert result is False
