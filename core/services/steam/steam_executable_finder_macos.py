"""macOS Steam Executable Finder Module.

This module provides macOS-specific Steam detection and process checking
functionality for DayZQt. All I/O operations are async to prevent
blocking the UI.

Classes:
    SteamExecutableFinderMacOS: macOS-specific Steam executable finder.

Note:
    Checks the Applications folder for Steam.app bundles and falls back to
    PATH detection if not found.

"""

import asyncio
import os
import shutil

from core.interfaces.steam_interfaces import ISteamExecutableFinder
from core.services.steam.async_task_manager import AsyncTaskManager
from core.services.steam.steam_utils import check_steam_connectivity
from core.utils.safe_logging import get_safe_logger

# Create a module-level logger
logger = get_safe_logger(__name__)


class SteamExecutableFinderMacOS(ISteamExecutableFinder):
    """macOS-specific Steam executable finder.

    Detects Steam executable on macOS by checking the Applications folder
    for Steam.app bundles and falling back to PATH detection. Includes
    process checking and connectivity verification.

    Attributes:
        _task_manager: AsyncTaskManager for graceful shutdown.

    """

    def __init__(self) -> None:
        """Initialize the finder with task manager for graceful shutdown."""
        self._task_manager = AsyncTaskManager()

    async def shutdown(self) -> None:
        """Gracefully shutdown the finder, cancelling any pending tasks.

        This should be called when the application is closing to ensure
        clean cleanup of async resources.
        """
        logger.debug("Shutting down SteamExecutableFinderMacOS...")
        await self._task_manager.shutdown()
        logger.debug("SteamExecutableFinderMacOS shutdown complete")

    async def find_steam_executable(self) -> str | None:
        """Attempt to find Steam executable command on macOS.

        Checks Applications folder first, then PATH.

        Returns:
            Optional[str]: The command to launch Steam or None if not found.

        """
        # Check Applications folders first (user-level then system-wide)
        applications_paths = [
            os.path.expanduser("~/Applications"),
            "/Applications",
        ]
        steam_apps = [
            os.path.join(app_dir, app_name)
            for app_dir in applications_paths
            for app_name in ("Steam.app", "steam.app")
        ]

        for steam_app in steam_apps:
            if os.path.exists(steam_app):
                # Use the binary inside the app bundle
                steam_binary = str(
                    os.path.join(steam_app, "Contents", "MacOS", "steam")
                )
                if os.path.exists(steam_binary):
                    logger.info(f"Found Steam in Applications: {steam_binary}")
                    return steam_binary
                logger.warning(
                    f"Steam.app found at {steam_app} but binary missing: {steam_binary}"
                )

        # Check PATH as fallback
        steam_path = shutil.which("steam")
        if steam_path:
            logger.info("Found 'steam' executable in PATH")
            return str(steam_path)

        logger.warning("Steam not found on macOS")
        return None

    async def is_steam_running(self) -> bool:
        """Check if Steam is running on macOS."""
        try:
            # Use pgrep to check for the Steam helper process on macOS
            proc = await asyncio.create_subprocess_exec(
                "pgrep",
                "-f",
                r"(^|[^A-Za-z0-9_.-])steamwebhelper([^A-Za-z0-9_.-]|$)",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                await asyncio.wait_for(proc.communicate(), timeout=5.0)
            except TimeoutError:
                proc.kill()
                logger.warning("Timeout checking if Steam is running")
                return False
            if not proc.returncode:
                logger.info("Steam client process (steamwebhelper) is running.")
                return True
            logger.warning("Steam client process (steamwebhelper) is not running.")
            return False
        except FileNotFoundError:
            logger.error("'pgrep' command not found. Cannot check if Steam is running.")
            # If we can't check, assume it's not running to be safe
            return False
        except (OSError, RuntimeError, ValueError) as e:
            logger.error(f"Error checking Steam process on macOS: {e}")
            return False

    async def is_steam_connected(self) -> bool:
        """Check basic internet connectivity by testing access to Steam's store website.

        Note: This only verifies internet connectivity, not Steam client connection status.
        Delegates to shared utility function to avoid code duplication.

        Returns:
            bool: True if Steam is connected, False otherwise.

        """
        return await check_steam_connectivity(task_manager=self._task_manager)
