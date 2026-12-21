"""Mod-related interfaces for DayZQt.

This module provides interfaces for mod management operations including downloading,
filesystem operations, ACF file management, metadata retrieval, and dependency resolution.
These interfaces define contracts for all mod-related services in the application.

Classes:
    IModDownloader: Interface for mod downloading from Steam Workshop.
    IACFManager: Interface for ACF file management and monitoring.
    IModFileSystem: Interface for mod filesystem operations (symlinks, ACF).
    IModMetadataProvider: Interface for mod metadata from Workshop API.
    IModDependencyResolver: Interface for resolving mod dependencies.
"""

from abc import ABC, abstractmethod
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.types.mod_progress import ModProgress
from core.types.required_mods_report import RequiredModsReport
from core.utils.cancellation import CancellationToken

type ModBatchProgressCallback = Callable[[int, int, str], None]
type ModDownloadProgressCallback = Callable[[ModProgress], None]


class IModDownloader(ABC):
    """Interface for mod downloading from Steam Workshop.

    Defines the contract for services that handle mod downloading with progress
    tracking, cancellation support, and status callbacks.
    """

    @abstractmethod
    async def download_mods(
        self,
        mod_ids: list[str],
        status_callback: Callable[[str], None] | None = None,
        mod_progress_callback: ModDownloadProgressCallback | None = None,
        cancellation_token: CancellationToken | None = None,
        outdated_mods: list[str] | None = None,
        timeout: int | None = None,
        max_retries: int = 3,
    ) -> list[str]:
        """Initiate the download of specified mods.

        Args:
            mod_ids (List[str]): A list of mod IDs to download.
            status_callback (Optional[Callable[[str], None]]): A callback to report status updates.
            mod_progress_callback (Optional[Callable[[ModProgress], None]]): A callback for per-mod progress.
            cancellation_token (Optional[CancellationToken]): A token to signal cancellation.
            outdated_mods (Optional[List[str]]): Mod IDs forced to re-download
                even when a copy already exists on disk.
            timeout (Optional[int]): Global timeout in seconds; the
                implementation computes a size-based budget when omitted.
            max_retries (int): Maximum number of download attempts.

        Returns:
            List[str]: A list of successfully downloaded mod IDs.

        """


class IACFManager(ABC):
    """Interface for ACF file management.

    Defines the contract for services that manage Steam ACF (AppCache) files.
    All file operations are async to prevent blocking the UI. Supports cleaning,
    synchronization, and validation against Steam subscriptions.
    """

    @property
    @abstractmethod
    def app_id(self) -> str:
        """Steam App ID whose workshop content is managed (e.g. 221100 for DayZ)."""

    @abstractmethod
    def clean_acf_file(self) -> None:
        """Clean ACF files by removing entries for mods that are no longer present."""

    @abstractmethod
    def unsubscribe_from_mods(
        self,
        mod_ids: list[str],
        progress_callback: ModBatchProgressCallback | None = None,
    ) -> bool:
        """Unsubscribes from mods by updating ACF files and removing folders.

        Args:
            mod_ids (List[str]): A list of mod IDs to unsubscribe from.
            progress_callback (Optional[Callable[[int, int, str], None]]): Progress
                callback invoked with (current_index, total_mods, current_mod_id).

        """

    @abstractmethod
    def sync_acf_with_disk(self) -> None:
        """Synchronize ACF files with mods present on disk.

        Updates invalid timestamps for mods that exist locally but does NOT add new entries.
        This prevents corrupting Steam's ACF file with mods that aren't properly subscribed.
        """

    @abstractmethod
    def remove_mods_from_acf_only(
        self,
        mod_ids: list[str],
        steam_library_paths: list[Path] | None = None,
    ) -> bool:
        """Remove mod entries from ACF files only (without deleting folders).

        Args:
            mod_ids: List of mod IDs to remove from ACF
            steam_library_paths: Optional list of Steam library paths (avoids async call)

        Returns:
            True if all mods were successfully removed, False otherwise

        """

    @abstractmethod
    async def get_mod_download_progress(self, mod_id: str) -> dict[str, Any] | None:
        """Return the download progress status of a mod from the ACF file.

        Args:
            mod_id: ID of the mod to check

        Returns:
            Dict containing:
                - is_downloading: bool - True if the mod is currently downloading
                - downloaded: int - Bytes downloaded
                - total: int - Total bytes
                - progress_percent: int - Progress percentage
            None if the mod is not found

        """


class IModFileSystem(ABC):
    """Interface for mod filesystem operations.

    Defines the contract for services that manage mod filesystem operations including
    symbolic link creation, mod string construction for launch parameters, and ACF file management.
    """

    @abstractmethod
    def create_mod_symlinks(
        self,
        dayz_game_path: Path,
        workshop_base_path: Path,
        mod_ids_to_link: list[str],
        protected_mod_ids: set[str] | None = None,
    ) -> dict[str, Any]:
        """Create symbolic links for specified mods.

        Args:
            dayz_game_path (Path): The path to the DayZ game directory.
            workshop_base_path (Path): The base path to the workshop directory.
            mod_ids_to_link (List[str]): A list of mod IDs to link.
            protected_mod_ids (Optional[Set[str]]): A set of mod IDs that are protected.

        Returns:
            dict: Status information with keys:
                - 'success': bool - True if all symlinks created successfully
                - 'created': List[str] - List of successfully created symlinks
                - 'failed': List[str] - List of symlinks that failed to create
                - 'verified': List[str] - List of symlinks that were verified valid

        """

    @abstractmethod
    def build_mod_string(
        self, mod_ids: list[str], dayz_game_path: Path, workshop_base_path: Path
    ) -> str:
        """Construct the DayZ launch parameter mod string.

        Args:
            mod_ids (List[str]): A list of mod IDs.
            dayz_game_path (Path): The path to the DayZ game directory.
            workshop_base_path (Path): The base path to the workshop directory.

        Returns:
            str: The mod string for DayZ launch parameters.

        """

    @abstractmethod
    def clean_acf_file(self) -> None:
        """Clean ACF files by removing entries for mods that are no longer present."""

    @abstractmethod
    def unsubscribe_from_mods(
        self,
        mod_ids: list[str],
        progress_callback: ModBatchProgressCallback | None = None,
    ) -> None:
        """Unsubscribes from mods by updating ACF files and removing folders.

        Args:
            mod_ids (List[str]): A list of mod IDs to unsubscribe from.
            progress_callback: Optional callback for progress updates
                Signature: (current_index, total_mods, current_mod_id)

        """

    @abstractmethod
    def sync_acf_with_disk(self) -> None:
        """Synchronize ACF files with mods present on disk.

        Updates invalid timestamps for mods that exist locally but does NOT add new entries.
        This prevents corrupting Steam's ACF file with mods that aren't properly subscribed.
        """


class IModMetadataProvider(ABC):
    """Interface for mod metadata from Workshop API.

    Defines the contract for services that provide mod metadata including workshop details,
    dependencies, and caching. Supports batch operations and dependency resolution.
    """

    @abstractmethod
    async def get_workshop_mod_details(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        """Fetch detailed information for a list of mod IDs from the Steam Workshop API.

        Args:
            mod_ids (List[str]): A list of Steam Workshop item IDs.
            progress_callback (Optional[Callable[[int, int], None]]): Callback for progress updates (current, total).
            force_refresh (bool): If True, bypasses the cache and fetches fresh data.

        """

    @abstractmethod
    async def get_mod_dependencies(self, mod_ids: list[str]) -> set[str]:
        """Recursively fetches all dependencies for a given list of mod IDs.

        Args:
            mod_ids (List[str]): A list of base mod IDs.

        Returns:
            Set[str]: A set containing the original mod IDs and all their dependencies.

        """

    @abstractmethod
    async def get_valid_mod_dependencies_async(
        self, mod_ids: list[str]
    ) -> dict[str, Any]:
        """Async version of get_valid_mod_dependencies with validation and error handling.

        Returns both valid dependencies and validation errors.

        Args:
            mod_ids (List[str]): A list of base mod IDs.

        Returns:
            Dict with keys:
            - 'valid_mods': Set of valid mod IDs (including dependencies)
            - 'invalid_mods': Dict of invalid mods with error details
            - 'warnings': List of warning messages

        """

    @abstractmethod
    def get_valid_mod_dependencies(self, mod_ids: list[str]) -> dict[str, Any]:
        """Enhanced version of get_mod_dependencies with validation and error handling.

        Returns both valid dependencies and validation errors.

        Args:
            mod_ids (List[str]): A list of base mod IDs.

        Returns:
            Dict with keys:
            - 'valid_mods': Set of valid mod IDs (including dependencies)
            - 'invalid_mods': Dict of invalid mods with error details
            - 'warnings': List of warning messages

        """

    @abstractmethod
    async def get_mod_name(self, mod_id: str) -> str:
        """Get display name for a mod.

        Args:
            mod_id: The Steam Workshop mod ID.

        Returns:
            The display name of the mod, or the mod ID if not found.

        """

    @abstractmethod
    def clear_mod_cache(self, mod_ids: list[str]) -> None:
        """Clear cache entries for the specified mod IDs.

        Args:
            mod_ids (List[str]): A list of mod IDs to clear from cache.

        """


class IModDependencyResolver(ABC):
    """Interface for resolving mod dependencies.

    Defines the contract for services that recursively resolve mod dependencies,
    providing async implementation with validation support.
    """

    @abstractmethod
    async def get_mod_dependencies(self, mod_ids: list[str]) -> set[str]:
        """Recursively fetches all dependencies for a given list of mod IDs.

        Args:
            mod_ids (List[str]): A list of base mod IDs.

        Returns:
            Set[str]: A set containing the original mod IDs and all their dependencies.

        """

    @abstractmethod
    async def get_mod_dependencies_async(self, mod_ids: list[str]) -> set[str]:
        """Async version of get_mod_dependencies.

        Recursively fetches all dependencies for a given list of mod IDs.

        Args:
            mod_ids (List[str]): A list of base mod IDs.

        Returns:
            Set[str]: A set containing the original mod IDs and all their dependencies.

        """

    @abstractmethod
    def get_valid_mod_dependencies(self, mod_ids: list[str]) -> dict[str, Any]:
        """Return both valid dependencies and validation errors.

        Args:
            mod_ids (List[str]): A list of base mod IDs.

        Returns:
            Dict with keys: 'valid_mods', 'invalid_mods', 'warnings'

        """

    @abstractmethod
    async def get_valid_mod_dependencies_async(
        self, mod_ids: list[str]
    ) -> dict[str, Any]:
        """Async version of get_valid_mod_dependencies.

        Returns both valid dependencies and validation errors.

        Args:
            mod_ids (List[str]): A list of base mod IDs.

        Returns:
            Dict with keys: 'valid_mods', 'invalid_mods', 'warnings'

        """


class IWorkshopModDisplayService(ABC):
    """Interface for Workshop mod display state queries.

    Defines the contract for the service tracking installed mods, local
    timestamps and mods needing updates.
    """

    @abstractmethod
    async def get_installed_mods_workshop_logic(self) -> set[str]:
        """Return the set of installed Workshop mod IDs."""

    @abstractmethod
    def invalidate_installed_mods_cache(self) -> None:
        """Invalidate the cached installed-mods set."""

    @abstractmethod
    def load_local_timestamps(self, versions_file: Path) -> dict[str, int]:
        """Load local mod update timestamps from the versions file."""

    @abstractmethod
    async def get_mods_needing_update(
        self,
        installed_mods: set[str],
        server_mod_details: dict[str, Any],
    ) -> list[str]:
        """Return installed mods whose local timestamp is outdated."""


class IModLockService(ABC):
    """Interface for serializing mod operations.

    Defines the contract for the service preventing concurrent mod
    operations (install, update, cleanup) from interfering with each other.
    """

    @abstractmethod
    def acquire_operation_lock(self, operation_type: str) -> bool:
        """Try to acquire the lock for a mod operation.

        Args:
            operation_type: Identifier of the operation to lock.

        Returns:
            True when the lock was acquired, False when another operation
            is already in progress.
        """

    @abstractmethod
    def release_operation_lock(self, operation_type: str) -> None:
        """Release the lock held for a mod operation."""

    @abstractmethod
    def is_operation_in_progress(self, operation_type: str | None = None) -> bool:
        """Check whether a mod operation is currently in progress.

        Args:
            operation_type: When given, only check that specific operation.

        Returns:
            True when an operation holds the lock.
        """


class ICacheManagerService(ABC):
    """Interface for mod cache management."""

    @abstractmethod
    def clear_timestamp_cache(self) -> bool:
        """Clear the cached mod update timestamps."""


class IForceUpdateService(ABC):
    """Interface for force-updating all installed mods."""

    @abstractmethod
    async def execute_force_update(self) -> tuple[int, int]:
        """Re-download every installed mod regardless of timestamps.

        Returns:
            Tuple of ``(success_count, fail_count)``.
        """


class IModBusinessLogicService:
    """Interface for mod business logic operations."""

    _cache_service: Any

    async def get_installed_mod_ids(self) -> set[str]:
        """Get the set of installed mod IDs."""
        raise NotImplementedError

    async def get_required_mod_ids(self) -> set[str]:
        """Get the set of required mod IDs from saved servers."""
        raise NotImplementedError

    async def get_required_mods_report(self) -> RequiredModsReport:
        """Get required mod IDs plus the servers that could not be resolved.

        Callers proposing to delete installed mods must use this instead of
        :meth:`get_required_mod_ids` and abort when
        :attr:`RequiredModsReport.is_complete` is False.
        """
        raise NotImplementedError

    async def get_all_favorite_servers_with_details(self) -> list[dict[str, Any]]:
        """Get all favorite servers with their details."""
        raise NotImplementedError

    async def get_unused_mod_ids(
        self, installed_mod_ids: set[str], required_mod_ids: set[str]
    ) -> set[str]:
        """Compute mod IDs that are installed but not required."""
        raise NotImplementedError

    async def validate_mod_selection(self, mod_ids: list[str]) -> bool:
        """Validate that the given mod IDs form a valid selection."""
        raise NotImplementedError

    def invalidate_required_mods_cache(self) -> None:
        """Invalidate the required mods cache."""
        self._cache_service.invalidate_required_mods_cache()

    async def estimate_mod_download_size(self, mod_ids: list[str]) -> int | None:
        """Estimate the total download size for the given mod IDs.

        Returns None when the estimate cannot be computed.
        """
        raise NotImplementedError

    async def check_disk_space(
        self, required_space_bytes: int, path: Path | None = None
    ) -> dict[str, Any]:
        """Check that sufficient disk space is available for the download."""
        raise NotImplementedError

    async def cleanup_unused_mods(
        self,
        acf_manager: IACFManager | None = None,
        unused_mod_ids: set[str] | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        """Remove mods that are no longer required by any server."""
        raise NotImplementedError
