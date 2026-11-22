"""Steam Executable Finder Module.

This module provides an async service for finding the Steam executable command
on different platforms. All I/O operations are async to prevent blocking the UI.

Classes:
    SteamExecutableFinder: Async service for finding Steam executable.

Note:
    Platform-specific detection: Linux checks for Flatpak and PATH, Windows checks
    registry and common paths, macOS checks Applications folder and PATH.

"""

import asyncio
import os
import shutil
import sys
from typing import TYPE_CHECKING

from core.interfaces.steam_interfaces import ISteamExecutableFinder
from core.services.steam.async_task_manager import AsyncTaskManager
from core.services.steam.steam_utils import check_steam_connectivity
from core.utils.safe_logging import get_safe_logger

# Create a module-level logger
logger = get_safe_logger(__name__)

if TYPE_CHECKING:
    pass


async def _find_steam_windows_async() -> str | None:
    """Find Steam executable on Windows (async version)."""
    try:
        import winreg
    except ImportError:
        logger.warning("winreg not available, cannot check Windows registry")
        return None

    # Check registry first (registry operations are fast, keep sync)
    registry_paths = [
        ("HKEY_LOCAL_MACHINE", r"SOFTWARE\Valve\Steam"),
        ("HKEY_CURRENT_USER", r"SOFTWARE\Valve\Steam"),
    ]

    for key_name, path in registry_paths:
        try:
            hkey = getattr(winreg, key_name)
            with winreg.OpenKey(hkey, path) as key:  # type: ignore[attr-defined]
                install_path = winreg.QueryValueEx(key, "InstallPath")[0]  # type: ignore[attr-defined]
                steam_exe = str(os.path.join(install_path, "steam.exe"))
                if os.path.exists(steam_exe):
                    logger.info(f"Found Steam via registry: {steam_exe}")
                    return steam_exe
        except (OSError, FileNotFoundError):
            continue

    # Check common installation paths
    common_paths = [
        str(os.path.expandvars(r"%ProgramFiles(x86)%\Steam\steam.exe")),
        str(os.path.expandvars(r"%ProgramFiles%\Steam\steam.exe")),
        str(os.path.expandvars(r"%LocalAppData%\Steam\steam.exe")),
    ]

    for path in common_paths:
        if os.path.exists(path):
            logger.info(f"Found Steam in common path: {path}")
            return path

    # Check PATH
    steam_path = shutil.which("steam")
    if steam_path:
        logger.info("Found 'steam' executable in PATH")
        return str(steam_path)

    return None


async def _is_steam_running_windows_async() -> bool:
    """Check if Steam is running on Windows (async version)."""
    try:
        # Use async subprocess to check for Steam processes
        proc = await asyncio.create_subprocess_exec(
            "tasklist",
            "/FI",
            "IMAGENAME eq steam.exe",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=5.0)
            return "steam.exe" in stdout.decode("utf-8", errors="ignore")
        except TimeoutError:
            proc.kill()
            logger.warning("Timeout checking Steam process status on Windows")
            return False
    except (OSError, FileNotFoundError):
        logger.warning("Could not check Steam process status on Windows")
        return False


class SteamExecutableFinder(ISteamExecutableFinder):
    """Async service for finding the Steam executable command.

    Detects the appropriate command or path to launch Steam on different
    platforms. Supports Flatpak on Linux, registry lookup on Windows, and
    Applications folder on macOS.

    Attributes:
        _task_manager: AsyncTaskManager for graceful shutdown.

    Platform-specific behavior:
        Linux: Checks Flatpak installations, then PATH.
        Windows: Checks registry, common paths, then PATH.
        macOS: Checks Applications folder, then PATH.

    """

    def __init__(self) -> None:
        """Initialize the finder with task manager for graceful shutdown."""
        self._task_manager = AsyncTaskManager()

    async def shutdown(self) -> None:
        """Gracefully shutdown the finder, cancelling any pending tasks.

        This should be called when the application is closing to ensure
        clean cleanup of async resources.
        """
        logger.debug("Shutting down SteamExecutableFinder...")
        await self._task_manager.shutdown()
        logger.debug("SteamExecutableFinder shutdown complete")

    async def find_steam_executable(self) -> str | None:
        """Attempt to find the Steam executable command (async).

        On Linux: checks Flatpak, then PATH.
        On Windows: checks registry, common paths, then PATH.
        On other platforms: assumes 'steam' command.

        Returns:
            Optional[str]: The command to launch Steam or None if not found.

        """
        if sys.platform.startswith("linux"):
            return await SteamExecutableFinder._find_steam_linux_async()
        elif sys.platform.startswith("win"):
            return await _find_steam_windows_async()
        else:
            # macOS and others
            steam_path = shutil.which("steam")
            if steam_path:
                logger.info("Found 'steam' executable in PATH")
                return str(steam_path)
            logger.warning("Steam not found in PATH")
            return None

    @staticmethod
    async def _find_steam_linux_async() -> str | None:
        """Find Steam executable on Linux (async version)."""
        # Check if Steam is available via flatpak
        try:
            proc = await asyncio.create_subprocess_exec(
                "flatpak",
                "list",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=5.0)
                if "com.valvesoftware.Steam" in stdout.decode("utf-8", errors="ignore"):
                    logger.info("Found Steam Flatpak installation")
                    # Sentinel value: callers compare against "flatpak" and
                    # build the flatpak argv themselves.
                    return "flatpak"
            except TimeoutError:
                proc.kill()
                logger.warning("Timeout checking flatpak list")
        except (OSError, FileNotFoundError):
            pass

        # Check for regular Steam installation
        steam_path = shutil.which("steam")
        if steam_path:
            logger.info("Found 'steam' executable in PATH")
            return str(steam_path)

        logger.warning("Could not find a usable Steam executable (standard or Flatpak)")
        return None

    async def is_steam_running(self) -> bool:
        """Check if Steam client process is currently running (async).

        On Linux: checks for 'steamwebhelper' process.
        On Windows: checks for 'steam.exe' process.
        On other platforms: assumes running for simplicity.

        Returns:
            bool: True if a Steam process is found, False otherwise.

        """
        if sys.platform.startswith("linux"):
            return await SteamExecutableFinder._is_steam_running_linux_async()
        elif sys.platform.startswith("win"):
            return await _is_steam_running_windows_async()
        else:
            logger.debug(
                "Steam running check not implemented for this platform, assuming running"
            )
            return True

    @staticmethod
    async def _is_steam_running_linux_async() -> bool:
        """Check if Steam is running on Linux (async version)."""
        try:
            # Use async subprocess to check for steamwebhelper
            # Bounded ERE: a bare substring would also match unrelated
            # processes merely mentioning "steamwebhelper" in their cmdline.
            proc = await asyncio.create_subprocess_exec(
                "pgrep",
                "-f",
                r"(^|[^A-Za-z0-9_.-])steamwebhelper([^A-Za-z0-9_.-]|$)",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                await asyncio.wait_for(proc.communicate(), timeout=5.0)
                if not proc.returncode:
                    logger.info("Steam client process (steamwebhelper) is running.")
                    return True
                else:
                    logger.warning(
                        "Steam client process (steamwebhelper) is not running."
                    )
                    return False
            except TimeoutError:
                proc.kill()
                logger.warning("Timeout checking if Steam is running")
                return False
        except FileNotFoundError:
            logger.error("'pgrep' command not found. Cannot check if Steam is running.")
            # If we can't check, assume it's not running to be safe
            return False
        except (OSError, RuntimeError, ValueError) as e:
            logger.error(f"An error occurred while checking for Steam process: {e}")
            return False

    async def is_steam_connected(self) -> bool:
        """Check basic internet connectivity by testing access to Steam's store website.

        Note: This only verifies internet connectivity, not Steam client connection status.
        Delegates to shared utility function to avoid code duplication.

        Returns:
            bool: True if Steam is connected, False otherwise.

        """
        return await check_steam_connectivity(task_manager=self._task_manager)
