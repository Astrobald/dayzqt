"""Steam-related interfaces for DayZQt.

This module provides interfaces for Steam integration including executable finding,
library path detection, Workshop API interaction, user API access, and game ownership
verification. These interfaces define contracts for all Steam-related services.

Classes:
    ISteamIntegration: Protocol for Steam integration dependency.
    ISteamExecutableFinder: Interface for finding Steam executable.
    ISteamIntegrationService: Interface for Steam integration service.
    IWorkshopAPIClient: Interface for Steam Workshop API client.
    ISteamUserAPIClient: Interface for Steam User API client.
    ISteamOwnershipVerifier: Interface for game ownership verification.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from core.types.ownership_status import OwnershipStatus

from core.utils.cancellation import CancellationToken


class ISteamIntegration(Protocol):
    """Protocol for Steam integration dependency.

    Used by ACF services and other components needing Steam library paths
    and the Steam process state.
    All methods are async to prevent blocking. Provides a minimal contract
    for Steam library path retrieval.
    """

    async def get_steam_library_paths(self) -> list[Path]:
        """Return the detected Steam library paths."""
        ...

    async def is_steam_running(self) -> bool:
        """Report whether the Steam client is currently running."""
        ...


class ISteamExecutableFinder(ABC):
    """Interface for finding Steam executable.

    Defines the contract for services that find the Steam executable command
    and check Steam status. All methods are async to prevent blocking the UI.
    """

    @abstractmethod
    async def find_steam_executable(self) -> str | None:
        """Attempt to find the command or path to launch Steam.

        Returns:
            Optional[str]: The command string (e.g., 'steam', 'flatpak') or path, or None if not found.

        """

    @abstractmethod
    async def is_steam_running(self) -> bool:
        """Check if the Steam process is currently running.

        Returns:
            bool: True if a Steam process is found, False otherwise.

        """

    @abstractmethod
    async def is_steam_connected(self) -> bool:
        """Check if Steam is connected to the internet and can access Steam services.

        Returns:
            bool: True if Steam is connected, False otherwise.

        """

    async def shutdown(self) -> None:
        """Gracefully shutdown the finder, cancelling any pending async tasks.

        This method should be called when the application is closing to ensure
        clean cleanup of async resources and prevent "pending task" warnings.

        Default implementation does nothing - subclasses may override.
        """
        return


class ISteamIntegrationService(ABC):
    """Interface for Steam integration service.

    Defines the contract for services that handle Steam-related integrations
    including path detection, library management, game launching, and Steam process control.
    """

    @abstractmethod
    async def find_steam_executable(self) -> str | None:
        """Attempt to find the Steam executable or command on the system."""

    @abstractmethod
    async def find_steam_path(self) -> Path | None:
        """Attempt to find the Steam installation directory."""

    @abstractmethod
    async def get_steam_library_paths(self) -> list[Path]:
        """Parse the `libraryfolders.vdf` file to find all Steam library paths."""

    @abstractmethod
    async def find_workshop_base_path(
        self, steam_library_paths: list[Path]
    ) -> Path | None:
        """Find the correct workshop base path containing the DayZ mods."""

    @abstractmethod
    async def find_dayz_game_path(self, steam_library_paths: list[Path]) -> Path | None:
        """Search for the DayZ game installation directory."""

    @abstractmethod
    async def validate_dayz_prerequisites(self, dayz_game_path: Path) -> dict[str, Any]:
        """Validate that DayZ installation meets prerequisites for launching.

        Args:
            dayz_game_path: Path to the DayZ game installation.

        Returns:
            dict: Validation result with keys:
                - 'valid': bool - True if all checks pass
                - 'checks': dict - Individual check results
                - 'errors': List[str] - List of error messages if validation fails

        """

    @abstractmethod
    async def is_steam_running(self) -> bool:
        """Check if the Steam process is currently running."""

    @property
    @abstractmethod
    def app_id(self) -> str:
        """Effective Steam Game AppID used to locate workshop content."""

    @abstractmethod
    async def launch_steam(self, extra_commands: list[str] | None = None) -> None:
        """Launch the Steam client with the base environment.

        Game-specific environment variables are applied through the per-app
        Launch Options in localconfig.vdf, not through the Steam process
        environment.

        Args:
            extra_commands: Optional Steam CLI tokens appended to the launch
                command (e.g. ``+workshop_download_item <app> <mod>``).
        """

    @abstractmethod
    async def shutdown_steam_client(self, timeout: int | None = None) -> bool:
        """Asks the Steam client to exit and waits until all Steam processes stop.

        Args:
            timeout: Maximum seconds to wait for Steam to stop. If None, a
                default timeout is used.

        Returns:
            bool: True if Steam is stopped (or was not running), False on timeout.

        """

    @abstractmethod
    def build_steam_subprocess_env(self) -> dict[str, str]:
        """Return a Steam subprocess environment without AppImage-internal paths."""

    @abstractmethod
    async def ensure_steam_running(
        self,
        timeout: int = 60,
        launch_commands: list[str] | None = None,
    ) -> bool:
        """Ensure Steam is running, launching it if necessary and waiting for it to start.

        Args:
            timeout (int): Maximum time to wait for Steam to start in seconds.
            launch_commands: Optional Steam CLI tokens appended to the launch
                command when Steam is not already running (e.g.
                ``+workshop_download_item <app> <mod>``).

        Returns:
            bool: True if Steam is running, False otherwise.

        """

    @abstractmethod
    async def is_steam_connected(self) -> bool:
        """Check if Steam is connected to the internet and can access Steam services.

        Returns:
            bool: True if Steam is connected, False otherwise.

        """

    async def shutdown(self) -> None:
        """Gracefully shutdown the service, cancelling any pending async tasks.

        This method should be called when the application is closing to ensure
        clean cleanup of async resources and prevent "pending task" warnings.

        Default implementation does nothing - subclasses may override.
        """
        return

    @abstractmethod
    async def get_installed_mods(
        self, cancellation_token: CancellationToken | None = None
    ) -> set[str]:
        """Get set of installed mod IDs from Steam Workshop.

        Scans all Steam library paths for valid mod directories in the workshop content folder.

        Args:
            cancellation_token: Optional token polled between library scans;
                when cancellation is requested the scan stops early and returns
                the mods collected so far.

        Returns:
            set[str]: Set of installed mod IDs.

        """

    def invalidate_installed_mods_cache(self) -> None:
        """Force the next installed-mods lookup to rescan the disk.

        Default implementation is a no-op for lightweight/fake
        implementations; concrete services override this when they cache
        the workshop disk scan.
        """
        return


class IWorkshopAPIClient(ABC):
    """Interface for Steam Workshop API client.

    Defines the contract for services that interact with the Steam Workshop API
    to retrieve mod details, validate mods, clear cache, and get author information.
    """

    @abstractmethod
    def get_mod_details(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        """Fetch detailed information for a list of mod IDs from the Steam Workshop API.

        Args:
            mod_ids (List[str]): A list of Steam Workshop item IDs.
            progress_callback (Optional[Callable[[int, int], None]]): Callback for progress updates.
            force_refresh (bool): If True, bypasses the cache and fetches fresh data.

        """

    @abstractmethod
    def validate_mods(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Validate a list of workshop mod IDs.

        Args:
            mod_ids: List of mod IDs to validate
            progress_callback: Optional callback for progress updates

        Returns:
            Dict mapping mod_id to validation result

        """

    @abstractmethod
    def clear_cache(self, mod_ids: list[str]) -> None:
        """Clear cache entries for the specified mod IDs.

        Args:
            mod_ids: List of mod IDs to clear from cache

        """

    @abstractmethod
    async def subscribe_mods(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        """Subscribe the user to Steam Workshop items.

        Args:
            mod_ids (List[str]): Workshop item IDs to subscribe to.
            progress_callback: Optional callback invoked as (done, total).

        Returns:
            Dict[str, Any]: Report with "subscribed", "failed" and
                "skipped" keys.

        """

    @abstractmethod
    async def unsubscribe_mods(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        """Unsubscribe the user from Steam Workshop items.

        Args:
            mod_ids (List[str]): Workshop item IDs to unsubscribe from.
            progress_callback: Optional callback invoked as (done, total).

        Returns:
            Dict[str, Any]: Report with "unsubscribed", "failed" and
                "skipped" keys.

        """


class ISteamUserAPIClient(ABC):
    """Interface for Steam User API client.

    Defines the contract for services that interact with the Steam User API to
    retrieve owned games. All methods are async.
    """

    @abstractmethod
    async def get_owned_games(self, steam_id: str) -> list[dict[str, Any]]:
        """Retrieve the list of games owned by a Steam user.

        Args:
            steam_id (str): The Steam ID of the user.

        Returns:
            List[Dict[str, Any]]: List of owned games with their details.

        """


class ISteamOwnershipVerifier(ABC):
    """Interface for game ownership verification via Steam API.

    Defines the contract for services that verify if a user owns specific games
    (e.g., DayZ) through the Steam API.
    """

    @abstractmethod
    async def verify_dayz_ownership(self, steam_id: str) -> OwnershipStatus:
        """Verify if a user owns DayZ.

        Args:
            steam_id (str): The Steam ID of the user.

        Returns:
            OwnershipStatus: OWNED, NOT_OWNED, or UNVERIFIABLE when the API
            cannot answer.

        """


class ISteamLaunchOptionsService(ABC):
    """Interface for reading/writing Steam per-app Launch Options.

    Launch Options live in Steam's ``localconfig.vdf`` and are the only
    reliable channel to inject environment variables or wrapper commands
    into the game process.
    """

    @abstractmethod
    def read_launch_options(self, steam_path: Path) -> str | None:
        """Read the Launch Options string for the configured app.

        Args:
            steam_path: Root of the Steam installation.

        Returns:
            The raw Launch Options string, or None when unavailable.

        """
