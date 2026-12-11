"""Controller for launching DayZ game with server configurations.

This module provides business logic for game launching, server selection,
Steam integration, and process management. It coordinates between the UI
and various services to provide a seamless game launching experience.

Classes:
    ILauncherController: Interface defining launcher controller contract.
    LauncherController: Implementation handling game launch operations.
"""

import asyncio
import platform
import subprocess
import time
from collections.abc import Callable
from typing import Any

from core.i18n import _
from core.interfaces.infrastructure_interfaces import (
    IPreferencesController,
    IServerManagerService,
)
from core.interfaces.server_interfaces import IServerSource
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.services.infra.game_launch_service import GameLaunchResult, GameLaunchService
from core.types.mod_progress import ModProgress
from core.utils.safe_logging import get_safe_logger

__all__ = [
    "GameLaunchResult",
    "ILauncherController",
    "LauncherController",
]

# Create a module-level logger
logger = get_safe_logger(__name__)

# pgrep/pkill -f match ERE patterns against the full command line: bare
# substrings would also hit unrelated processes that merely mention the
# executable name (editors, log viewers), killing or misdetecting them.
_DAYZ_X64_CMDLINE_PATTERN = r"(^|[^A-Za-z0-9_.-])DayZ_x64\.exe([^A-Za-z0-9_.-]|$)"
_DAYZ_BE_CMDLINE_PATTERN = r"(^|[^A-Za-z0-9_.-])DayZ_BE\.exe([^A-Za-z0-9_.-]|$)"


class ILauncherController:
    """Interface defining the contract for launcher controller implementations.

    This interface follows the Interface Segregation Principle (ISP) by providing
    a focused set of methods for game launching operations. Implementations must
    handle server discovery, game launching, Steam integration, and process management.
    """

    def find_server_by_ip_port(self, ip: str, port: int) -> dict[str, Any] | None:
        """Find a server by its IP address and port.

        Args:
            ip: Server IP address.
            port: Server port number.

        Returns:
            Server data dictionary if found, None otherwise.

        """
        raise NotImplementedError

    def find_server_by_id(self, server_id: str) -> dict[str, Any] | None:
        """Find a server by its unique identifier.

        Args:
            server_id: Unique server identifier.

        Returns:
            Server data dictionary if found, None otherwise.

        """
        raise NotImplementedError

    async def launch_game(
        self,
        server_data: dict[str, Any],
        force_mod_validation: bool = False,
        prepared_launch_params: dict[str, Any] | None = None,
        progress_callback: Callable[[str, int], None] | None = None,
        status_callback: Callable[[str], None] | None = None,
        mod_progress_callback: Callable[[ModProgress], None] | None = None,
        cancellation_token: Any | None = None,
    ) -> GameLaunchResult:
        """Launch the DayZ game with the specified server configuration.

        Verifies DayZ ownership before launching, then delegates to the
        game launcher service. Performs mod validation if requested.
        When ``prepared_launch_params`` is provided, preparation steps are
        skipped and the prepared parameters are executed directly.

        Args:
            server_data: Dictionary containing server information.
            force_mod_validation: Whether to force mod validation before launch.
            prepared_launch_params: Optional parameters from a prior
                ``prepare_launch`` call to execute directly.
            progress_callback: Optional progress callback ``(message, percent)``.
            status_callback: Optional status callback ``(message)``.
            mod_progress_callback: Optional per-mod progress callback.
            cancellation_token: Optional token checked during preparation.

        Returns:
            GameLaunchResult containing success status and message.

        """
        raise NotImplementedError

    async def prepare_launch(
        self,
        server_data: dict[str, Any],
        force_mod_validation: bool = False,
        progress_callback: Callable[[str, int], None] | None = None,
        status_callback: Callable[[str], None] | None = None,
        mod_progress_callback: Callable[[ModProgress], None] | None = None,
        cancellation_token: Any | None = None,
    ) -> GameLaunchResult:
        """Prepare a launch without executing it.

        Runs validation and builds launch parameters; the returned
        ``GameLaunchResult.launch_params`` can be passed to ``launch_game``
        via ``prepared_launch_params`` once the user confirms.

        Args:
            server_data: Dictionary containing server information.
            force_mod_validation: Whether to force mod validation.
            progress_callback: Optional progress callback ``(message, percent)``.
            status_callback: Optional status callback ``(message)``.
            mod_progress_callback: Optional per-mod progress callback.
            cancellation_token: Optional token checked during preparation.

        Returns:
            GameLaunchResult; ``launch_params`` is set on success.

        """
        raise NotImplementedError

    def validate_server_selection(self) -> bool:
        """Validate that a server is currently selected.

        Returns:
            True if a server ID is set in preferences, False otherwise.

        """
        raise NotImplementedError

    def update_selected_server(self, server: dict[str, Any]) -> None:
        """Update preferences with the selected server data.

        Stores the server's ID, name, IP, and port in the preferences
        for persistence across application restarts.

        Args:
            server: Dictionary containing server information.

        """
        raise NotImplementedError

    def get_game_launcher(self) -> GameLaunchService | None:
        """Get the game launcher service instance.

        Returns:
            The GameLaunchService instance used for game launching.

        """
        raise NotImplementedError

    async def stop_dayz_process(self) -> bool:
        """Stop any running DayZ processes.

        Cancels any in-flight launch attempt first so that no pending
        launch can restart the game afterwards, then terminates DayZ
        directly per platform: a graceful pass first (window close on
        Windows, SIGTERM on Linux), then a forced kill
        (SIGKILL/taskkill /F) if processes survive, each step confirmed
        via the platform process check.

        Returns:
            True if processes were stopped successfully, False otherwise.

        """
        raise NotImplementedError

    def is_dayz_running(self) -> bool:
        """Check if DayZ is currently running.

        Checks for DayZ_x64.exe and DayZ_BE.exe processes on the system.
        Supports Windows and Linux platforms.

        Returns:
            True if DayZ processes are found running, False otherwise.

        """
        raise NotImplementedError


class LauncherController(ILauncherController):
    """Controller handling business logic for the launcher window.

    Orchestrates game launching, server selection, Steam integration,
    and process management. Delegates to various services for specific
    operations while maintaining a clean interface for the UI layer.

    Attributes:
        server_source: Service for server discovery and queries.
        preferences_controller: Controller for managing user preferences.
        server_manager: Service for managing favorite servers.
        steam_integration: Service for Steam API integration.
        game_launcher: Service for actual game launching.

    """

    def __init__(
        self,
        server_source: IServerSource,
        preferences_controller: IPreferencesController,
        server_manager: IServerManagerService,
        steam_integration: ISteamIntegrationService,
        game_launcher: GameLaunchService,
        **kwargs: Any,
    ):
        """Initialize the LauncherController."""
        self.server_source = server_source
        self.preferences_controller = preferences_controller
        self.server_manager = server_manager
        self.steam_integration = steam_integration
        self.game_launcher = game_launcher
        self._steam_ownership_verifier = kwargs.get("steam_ownership_verifier")

    def find_server_by_ip_port(self, ip: str, port: int) -> dict[str, Any] | None:
        """Find server by IP and port.

        Args:
            ip: Server IP address.
            port: Server port number.

        Returns:
            Server data dictionary if found, None otherwise.

        """
        try:
            return self.server_source.get_server_by_ip_port(ip, port)
        except (OSError, ValueError, ConnectionError, RuntimeError, TimeoutError) as e:
            logger.error("Error finding server by IP/port %s:%s: %s", ip, port, e)
            return None

    def find_server_by_id(self, server_id: str) -> dict[str, Any] | None:
        """Find server by ID.

        Args:
            server_id: Unique server identifier.

        Returns:
            Server data dictionary if found, None otherwise.

        """
        try:
            return self.server_source.get_server_by_id(server_id)
        except (OSError, ValueError, ConnectionError, RuntimeError, TimeoutError) as e:
            logger.error("Error finding server by ID %s: %s", server_id, e)
            return None

    def _ownership_verification_error(self) -> GameLaunchResult | None:
        """Return an error result when ownership verification cannot run.

        Ownership is verified once per launch, inside GameLaunchService.
        The controller only checks that the feature is wired up so the
        failure is reported here instead of deeper in the launch.
        """
        from core.config.default_config import DefaultConfig

        verify_ownership = self.preferences_controller.get(
            "verify_ownership_enabled", DefaultConfig.VERIFY_OWNERSHIP_ENABLED
        )
        if verify_ownership and self._steam_ownership_verifier is None:
            logger.warning("Cannot verify ownership: ownership_verifier not injected")
            return GameLaunchResult(
                success=False,
                message=_(
                    "DayZ ownership verification failed: "
                    "ownership_verifier not available."
                ),
            )
        return None

    async def prepare_launch(
        self,
        server_data: dict[str, Any],
        force_mod_validation: bool = False,
        progress_callback: Callable[[str, int], None] | None = None,
        status_callback: Callable[[str], None] | None = None,
        mod_progress_callback: Callable[[ModProgress], None] | None = None,
        cancellation_token: Any | None = None,
    ) -> GameLaunchResult:
        """Prepare a launch without executing it."""
        try:
            ownership_error = self._ownership_verification_error()
            if ownership_error is not None:
                return ownership_error

            return await self.game_launcher.prepare_launch(
                server_data=server_data,
                force_validation=force_mod_validation,
                progress_callback=progress_callback,
                status_callback=status_callback,
                mod_progress_callback=mod_progress_callback,
                cancellation_token=cancellation_token,
            )
        except (OSError, RuntimeError, ConnectionError) as e:
            logger.error("Failed to prepare launch: %s", e)
            return GameLaunchResult(success=False, message=str(e))

    async def launch_game(
        self,
        server_data: dict[str, Any],
        force_mod_validation: bool = False,
        prepared_launch_params: dict[str, Any] | None = None,
        progress_callback: Callable[[str, int], None] | None = None,
        status_callback: Callable[[str], None] | None = None,
        mod_progress_callback: Callable[[ModProgress], None] | None = None,
        cancellation_token: Any | None = None,
    ) -> GameLaunchResult:
        """Launch the game with server data.

        Args:
            server_data: Dictionary containing server information.
            force_mod_validation: Whether to force mod validation before launch.
            prepared_launch_params: Optional parameters from a prior
                ``prepare_launch`` call to execute directly.
            progress_callback: Optional progress callback ``(message, percent)``.
            status_callback: Optional status callback ``(message)``.
            mod_progress_callback: Optional per-mod progress callback.
            cancellation_token: Optional token checked during preparation.

        Returns:
            GameLaunchResult containing success status and message.

        """
        try:
            ownership_error = self._ownership_verification_error()
            if ownership_error is not None:
                return ownership_error

            return await self.game_launcher.launch_game(
                server_data,
                force_mod_validation,
                progress_callback=progress_callback,
                status_callback=status_callback,
                mod_progress_callback=mod_progress_callback,
                prepared_launch_params=prepared_launch_params,
                cancellation_token=cancellation_token,
            )
        except (OSError, RuntimeError, ConnectionError) as e:
            logger.error("Failed to launch game: %s", e)
            return GameLaunchResult(success=False, message=str(e))

    def update_selected_server(self, server: dict[str, Any]) -> None:
        """Update preferences with selected server data.

        Args:
            server: Dictionary containing server information.

        """
        server_name = server.get("name", "Unknown")
        server_id = server.get("id")
        server_ip = server.get("ip")
        server_port = server.get("port")

        self.preferences_controller.set("server_id", server_id)
        self.preferences_controller.set("server_name", server_name)
        self.preferences_controller.set("server_ip", server_ip)
        self.preferences_controller.set("server_port", server_port)

    def get_game_launcher(self) -> GameLaunchService | None:
        """Get the game launcher.

        Returns:
            The GameLaunchService instance used for game launching.

        """
        return self.game_launcher

    def validate_server_selection(self) -> bool:
        """Validate that a server is selected.

        Returns:
            True if a server ID is set in preferences, False otherwise.

        """
        return bool(self.preferences_controller.get("server_id"))

    async def stop_dayz_process(self) -> bool:
        """Stop any running DayZ processes.

        Tries a graceful termination first (SIGTERM), then a forced kill
        (SIGKILL) with confirmation at each step. The previous attempt to
        stop the game via a ``steam://stopgameid`` URL was removed: that
        command does not exist in the Steam browser protocol (see
        developer.valvesoftware.com/wiki/Steam_browser_protocol) and the
        client silently ignores it, so it only added latency and misleading
        success logs.

        Also cancels any in-flight launch attempt first, so its pending
        process wait aborts definitively instead of polling on (or
        relaunching after) the termination below.

        Returns:
            True if processes were stopped successfully, False otherwise.

        """
        try:
            # Cancel any in-flight launch first: the executor's process wait
            # must abort instead of issuing further launch attempts.
            self.game_launcher.cancel_launch()
            # Process termination polls with sleeps; keep it off the event loop.
            return await asyncio.to_thread(self._terminate_processes_directly)
        except (OSError, RuntimeError, subprocess.SubprocessError) as e:
            logger.error("Failed to stop DayZ processes: %s", e)
            return False

    def _terminate_processes_directly(self) -> bool:
        """Terminate DayZ processes directly based on platform.

        A graceful termination is attempted first; if processes survive it,
        a forced kill follows. Both steps are confirmed via the platform
        process check.

        Returns:
            True if processes are confirmed stopped, False otherwise.

        """
        system = platform.system()
        if system == "Windows":
            return self._terminate_windows()
        if system == "Linux":
            return self._terminate_linux()
        logger.warning("Unsupported system for process termination: %s", system)
        return False

    _TERMINATE_CONFIRM_ATTEMPTS = 5
    _TERMINATE_CONFIRM_DELAY_SECONDS = 0.5

    @classmethod
    def _wait_until_stopped(cls, check: Callable[[], bool]) -> bool:
        """Poll a process check until the processes are gone or retries expire.

        Args:
            check: Callable returning True while processes are still running.

        Returns:
            True if the processes are confirmed stopped, False otherwise.

        """
        for _attempt in range(cls._TERMINATE_CONFIRM_ATTEMPTS):
            if not check():
                return True
            time.sleep(cls._TERMINATE_CONFIRM_DELAY_SECONDS)
        return not check()

    @staticmethod
    def _terminate_windows() -> bool:
        """Terminate DayZ processes on Windows, gracefully first, then forced.

        Both steps are confirmed via the tasklist check.

        Returns:
            True if processes are confirmed stopped, False if they are
            still running after the forced kill.

        """
        # Graceful pass: request window-close without /F
        subprocess.run(
            ["taskkill", "/IM", "DayZ_x64.exe"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.run(
            ["taskkill", "/IM", "DayZ_BE.exe"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if LauncherController._wait_until_stopped(
            LauncherController.check_process_windows
        ):
            logger.info("DayZ processes terminated gracefully on Windows")
            return True
        logger.info("DayZ still running after graceful stop; forcing kill on Windows")
        subprocess.run(
            ["taskkill", "/F", "/IM", "DayZ_x64.exe"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.run(
            ["taskkill", "/F", "/IM", "DayZ_BE.exe"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if LauncherController._wait_until_stopped(
            LauncherController.check_process_windows
        ):
            logger.info("DayZ processes terminated (forced) on Windows")
            return True
        logger.error("DayZ processes still running after forced termination on Windows")
        return False

    @staticmethod
    def _terminate_linux() -> bool:
        """Terminate DayZ processes on Linux, gracefully first, then forced.

        Sends SIGTERM first (lets the game and BattlEye shut down cleanly),
        then SIGKILL only if processes survive. Both steps are confirmed
        via the pgrep check.

        Returns:
            True if processes are confirmed stopped, False if they are
            still running after the forced kill.

        """
        # Graceful pass: SIGTERM
        subprocess.run(
            ["pkill", "-f", _DAYZ_X64_CMDLINE_PATTERN],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.run(
            ["pkill", "-f", _DAYZ_BE_CMDLINE_PATTERN],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if LauncherController._wait_until_stopped(
            LauncherController.check_process_linux
        ):
            logger.info("DayZ processes terminated gracefully on Linux")
            return True
        logger.info("DayZ still running after SIGTERM; sending SIGKILL")
        subprocess.run(
            ["pkill", "-9", "-f", _DAYZ_X64_CMDLINE_PATTERN],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.run(
            ["pkill", "-9", "-f", _DAYZ_BE_CMDLINE_PATTERN],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if LauncherController._wait_until_stopped(
            LauncherController.check_process_linux
        ):
            logger.info("DayZ processes terminated (SIGKILL) on Linux")
            return True
        logger.error("DayZ processes still running after SIGKILL on Linux")
        return False

    def is_dayz_running(self) -> bool:
        """Check if DayZ is currently running.

        Returns:
            True if DayZ processes are found running, False otherwise.

        """
        system = platform.system()
        try:
            if system == "Windows":
                return self.check_process_windows()
            if system == "Linux":
                return self.check_process_linux()
            return False
        except (OSError, RuntimeError, subprocess.SubprocessError) as e:
            logger.error("Failed to check if DayZ is running: %s", e)
            return False

    @staticmethod
    def check_process_windows() -> bool:
        """Check if DayZ is running on Windows.

        Returns:
            True if DayZ processes are found, False otherwise.

        """
        output = subprocess.check_output(
            ["tasklist", "/FI", "IMAGENAME eq DayZ_x64.exe"], stderr=subprocess.DEVNULL
        ).decode()
        if "DayZ_x64.exe" in output:
            return True
        output = subprocess.check_output(
            ["tasklist", "/FI", "IMAGENAME eq DayZ_BE.exe"], stderr=subprocess.DEVNULL
        ).decode()
        return "DayZ_BE.exe" in output

    @staticmethod
    def check_process_linux() -> bool:
        """Check if DayZ is running on Linux.

        Returns:
            True if DayZ processes are found, False otherwise.

        """
        try:
            subprocess.check_call(
                ["pgrep", "-f", _DAYZ_X64_CMDLINE_PATTERN],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except subprocess.CalledProcessError:
            pass
        try:
            subprocess.check_call(
                ["pgrep", "-f", _DAYZ_BE_CMDLINE_PATTERN],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except subprocess.CalledProcessError:
            return False
