"""ACF Unsubscribe Service Module.

This module provides a service for unsubscribing from mods and cleaning
up files. It handles the complete unsubscription process including removing
mod entries from ACF files and deleting mod folders from disk with retry
mechanism.

Classes:
    ACFUnsubscribeService: Service for unsubscribing from mods and cleaning up files.
    IACFFileService: Protocol for file service dependency.
    IACFQueueService: Protocol for queue service dependency.

Note:
    All operations are queued for serialized processing to prevent
    race conditions with other ACF operations. The service includes
    dependency checking and progress callbacks for UI updates.

"""

import asyncio
import copy
import shutil
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol, cast

from core.interfaces.steam_interfaces import ISteamIntegration
from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.mod_id_rules import is_ascii_digit_mod_id
from core.utils.safe_logging import get_safe_logger
from core.utils.vdf_parser import load as vdf_load

logger = get_safe_logger(__name__)


class IACFFileService(Protocol):
    """Protocol for file service dependency."""

    def safe_update_acf(
        self,
        acf_path: Path,
        data: dict[str, Any],
        original_data: dict[str, Any],
        operation: str,
        expected_app_id: str | None = None,
    ) -> bool:
        """Atomically write updated ACF content for the given operation."""
        ...


class IACFQueueService(Protocol):
    """Protocol for queue service dependency."""

    def queue_operation(
        self,
        operation_id: str,
        operation_func: Callable[..., Any],
        *args: Any,
        **kwargs: Any,
    ) -> None:
        """Queue an ACF operation for serialized background processing."""
        ...


class ACFUnsubscribeService:
    """Service for unsubscribing from mods and cleaning up files.

    Handles the complete unsubscription process including removing mod
    entries from ACF files (WorkshopItemsInstalled, WorkshopItemDetails),
    deleting mod folders from disk with retry mechanism, checking for
    mod dependencies before removal, and providing progress callbacks.
    All operations are queued for serialized processing.

    Attributes:
        _steam_integration: Service providing Steam library paths.
        _file_service: Service for safe ACF file operations.
        _queue_service: Service for serialized operation processing.
        _game_app_id: Game AppID.
        _max_delete_retries: Maximum retry attempts for folder deletion.

    Class Attributes:
        DEFAULT_MAX_RETRIES: Default maximum retry attempts (3).

    """

    DEFAULT_MAX_RETRIES = 3

    def __init__(
        self,
        steam_integration: ISteamIntegration,
        file_service: IACFFileService,
        queue_service: IACFQueueService,
        game_app_id: str,
        max_delete_retries: int = DEFAULT_MAX_RETRIES,
    ) -> None:
        """Initialize unsubscribe service.

        Args:
            steam_integration: Service providing Steam library paths.
            file_service: Service for safe ACF file operations.
            queue_service: Service for serialized operation processing.
            game_app_id: Game AppID.
            max_delete_retries: Maximum retry attempts for folder deletion.

        """
        self._steam_integration = steam_integration
        self._file_service = file_service
        self._queue_service = queue_service
        self._game_app_id = game_app_id
        self._max_delete_retries = max_delete_retries

    def unsubscribe_from_mods(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int, str], None] | None = None,
        delete_folders: bool = True,
    ) -> None:
        """Queue unsubscription operation for specified mods.

        This method queues the unsubscription operation for serialized
        processing. The actual work is performed by
        _unsubscribe_from_mods_impl in the worker thread.

        The Steam client must be closed: it keeps the ACF files in memory and
        overwrites any local edit on its next shutdown, which makes the
        unsubscription ineffective. The check runs in the worker thread so
        the call is never blocked.

        Args:
            mod_ids: List of mod IDs to unsubscribe
            progress_callback: Optional callback for progress updates.
                Signature: (current_index, total_mods, current_mod_id)
            delete_folders: If True, delete mod folders from disk.
                If False, only update ACF files.

        """
        self._queue_service.queue_operation(
            "unsubscribe_from_mods",
            self._unsubscribe_from_mods_guard_and_impl,
            mod_ids,
            progress_callback,
            delete_folders,
        )

    def _unsubscribe_from_mods_guard_and_impl(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int, str], None] | None = None,
        delete_folders: bool = True,
    ) -> None:
        """Skip the local ACF edit while the Steam client is running.

        Args:
            mod_ids: List of mod IDs to unsubscribe
            progress_callback: Optional callback for progress updates.
            delete_folders: If True, delete mod folders from disk.

        """
        try:
            result = self._steam_integration.is_steam_running()
            if hasattr(result, "__await__"):
                # Coroutine returned from an async interface: run it here
                # because this guard executes in a worker thread.
                try:
                    steam_running = asyncio.run(result)
                except RuntimeError:
                    close = getattr(result, "close", None)
                    if callable(close):
                        close()
                    logger.warning(
                        "Cannot check whether Steam is running: event loop busy"
                    )
                    steam_running = False
            else:
                steam_running = cast(bool, result)
        except (OSError, RuntimeError, AttributeError, ValueError) as e:
            logger.warning("Could not check whether Steam is running: %s", e)
            steam_running = False

        if steam_running:
            logger.warning(
                "Steam client is running: it keeps the workshop subscription files "
                "in memory and would overwrite local edits, so the unsubscribe was "
                "skipped for %d mod(s). Close Steam and retry for a complete removal.",
                len(mod_ids),
            )
            return

        self._unsubscribe_from_mods_impl(mod_ids, progress_callback, delete_folders)

    def _unsubscribe_from_mods_impl(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int, str], None] | None = None,
        delete_folders: bool = True,
    ) -> None:
        """Unsubscribe from mods (executed in worker thread).

        Process:
        1. Update ACF files in all libraries (remove mod entries)
        2. Delete mod folders from disk with retry mechanism (if delete_folders=True)
        3. Report progress via callback

        Args:
            mod_ids: List of mod IDs to unsubscribe
            progress_callback: Optional callback for progress updates
            delete_folders: If True, delete mod folders from disk.
                If False, only update ACF files.

        """
        if not mod_ids:
            logger.debug("No mods to unsubscribe")
            return

        logger.info("Processing unsubscription for %d mods...", len(mod_ids))

        # Synchronous call - handle both sync and async
        steam_library_paths: list[Path] = []
        try:
            result = self._steam_integration.get_steam_library_paths()
            if hasattr(result, "__await__"):
                # It's a coroutine, we need to handle it differently
                try:
                    steam_library_paths = asyncio.run(result)
                except RuntimeError:
                    close = getattr(result, "close", None)
                    if callable(close):
                        close()
                    # Event loop already running, fallback to empty list
                    logger.warning("Cannot get Steam library paths")
                    steam_library_paths = []
            else:
                # It's already a list
                steam_library_paths = cast(list[Path], result)
        except EXPECTED_ERRORS as e:
            logger.warning(f"Failed to get Steam library paths: {e}")
            steam_library_paths = []

        # Ensure type correctness
        if not steam_library_paths:
            logger.warning("Steam library paths is empty, using empty list")
            steam_library_paths = []

        self._update_acf_files(steam_library_paths, mod_ids)

        if delete_folders:
            self._delete_mod_folders(steam_library_paths, mod_ids, progress_callback)

        logger.info("Completed unsubscription for %d mods", len(mod_ids))

    def _update_acf_files(self, library_paths: list[Path], mod_ids: list[str]) -> None:
        """Remove mod entries from ACF files in all libraries.

        Args:
            library_paths: List of Steam library paths
            mod_ids: List of mod IDs to remove

        """
        for library_path in library_paths:
            acf_path = (
                library_path
                / "steamapps"
                / "workshop"
                / f"appworkshop_{self._game_app_id}.acf"
            )

            if not acf_path.exists():
                continue

            self._update_single_acf_file(acf_path, mod_ids)

    def _update_single_acf_file(self, acf_path: Path, mod_ids: list[str]) -> None:
        """Update a single ACF file to remove mod entries.

        Args:
            acf_path: Path to ACF file
            mod_ids: List of mod IDs to remove

        """
        try:
            with open(acf_path, encoding="utf-8") as f:
                data = vdf_load(f)

            # Check for mod dependencies before unsubscribing
            dependent_mods = self._check_mod_dependencies(mod_ids, data)
            if dependent_mods:
                logger.warning(
                    "%d mod(s) depend on mods being unsubscribed: %s%s. "
                    "Proceeding with unsubscription (dependencies may be broken).",
                    len(dependent_mods),
                    ", ".join(dependent_mods[:5]),
                    "..." if len(dependent_mods) > 5 else "",
                )

            app_workshop = data.get("AppWorkshop", {})
            workshop_items = app_workshop.get("WorkshopItemsInstalled", {})
            workshop_details = app_workshop.get("WorkshopItemDetails", {})

            original_data = copy.deepcopy(data)
            mods_removed = False

            # Remove from WorkshopItemsInstalled
            for mod_id in mod_ids:
                if mod_id in workshop_items:
                    del workshop_items[mod_id]
                    mods_removed = True
                    logger.info("Removed mod %s from WorkshopItemsInstalled", mod_id)

            # Remove from WorkshopItemDetails
            for mod_id in mod_ids:
                if mod_id in workshop_details:
                    del workshop_details[mod_id]
                    mods_removed = True
                    logger.info("Removed mod %s from WorkshopItemDetails", mod_id)

            # Save changes if any mods were removed
            if mods_removed:
                self._file_service.safe_update_acf(
                    acf_path,
                    data,
                    original_data,
                    "unsubscribe_from_mods",
                    self._game_app_id,
                )

        except (OSError, ValueError) as e:
            logger.error("Error updating ACF file %s: %s", acf_path, e)

    @staticmethod
    def _check_mod_dependencies(
        mod_ids: list[str], acf_data: dict[str, Any]
    ) -> list[str]:
        """Check if any mods depend on the mods being unsubscribed.

        Note: Steam Workshop ACF files don't always explicitly store dependencies.
        This is a best-effort check based on available data structure.

        Args:
            mod_ids: List of mod IDs to check
            acf_data: ACF file data

        Returns:
            List of mod IDs that have dependencies on the mods being removed

        """
        dependent_mods: list[str] = []
        app_workshop = acf_data.get("AppWorkshop")
        if not isinstance(app_workshop, dict):
            app_workshop = {}
        workshop_details = app_workshop.get("WorkshopItemDetails", {})
        if not isinstance(workshop_details, dict):
            workshop_details = {}

        # Check each mod in the ACF file
        for other_mod_id, mod_data in workshop_details.items():
            if other_mod_id in mod_ids:
                continue  # Skip the mods we're checking

            # Check if this mod has dependencies listed
            if isinstance(mod_data, dict):
                # Some ACF files may have a "dependencies" or "required_items" field
                dependencies = mod_data.get("dependencies", [])
                if isinstance(dependencies, list):
                    for dep in dependencies:
                        if dep in mod_ids:
                            dependent_mods.append(other_mod_id)
                            break

        return dependent_mods

    def _delete_mod_folders(
        self,
        library_paths: list[Path],
        mod_ids: list[str],
        progress_callback: Callable[[int, int, str], None] | None = None,
    ) -> None:
        """Delete mod folders from disk.

        Args:
            library_paths: List of Steam library paths
            mod_ids: List of mod IDs to delete
            progress_callback: Optional callback for progress updates

        """
        total_mods = len(mod_ids)

        for index, mod_id in enumerate(mod_ids):
            # Emit progress update if callback is provided
            self._report_progress(progress_callback, index, total_mods, mod_id)

            logger.debug("Deleting mod %d/%d: %s", index + 1, total_mods, mod_id)

            # Try to find and delete mod folder in any library
            deleted = self._find_and_delete_mod(library_paths, mod_id)

            if not deleted:
                logger.warning("Mod folder not found for %s in any library", mod_id)

        # Final progress signal (100% complete)
        self._report_progress(progress_callback, total_mods, total_mods, "")

    def _is_safe_mod_id(self, mod_id: str) -> bool:
        """Check that a mod ID cannot escape the workshop content directory.

        Args:
            mod_id: Mod ID to check.

        Returns:
            True when the ID is a plain numeric value that stays inside the
            workshop content directory once appended to it.

        """
        return is_ascii_digit_mod_id(mod_id)

    def _find_and_delete_mod(self, library_paths: list[Path], mod_id: str) -> bool:
        """Find mod folder in any library and delete it.

        The mod ID is rejected when it would escape the workshop content
        directory (absolute path, ``..``, or non-numeric value), so a
        malformed ID can never delete data outside the game's workshop.

        Args:
            library_paths: List of Steam library paths
            mod_id: Mod ID to find and delete

        Returns:
            True if mod was found and deleted, False otherwise

        """
        if not self._is_safe_mod_id(mod_id):
            logger.error("Refusing to delete mod with unsafe ID: %r", mod_id)
            return False

        deleted_any = False
        for library_path in library_paths:
            mod_path = (
                library_path
                / "steamapps"
                / "workshop"
                / "content"
                / self._game_app_id
                / mod_id
            )

            if not mod_path.exists():
                continue

            if mod_path.is_dir():
                if self.delete_mod_folder_with_retry(
                    mod_path, mod_id, self._max_delete_retries
                ):
                    deleted_any = True
                else:
                    logger.error(
                        "Failed to delete mod folder %s in library %s",
                        mod_path,
                        library_path,
                    )

        return deleted_any

    @staticmethod
    def _report_progress(
        callback: Callable[[int, int, str], None] | None,
        current: int,
        total: int,
        mod_id: str,
    ) -> None:
        """Safely report progress via callback.

        Args:
            callback: Progress callback function
            current: Current index
            total: Total items
            mod_id: Current mod ID

        """
        if callback is not None:
            try:
                callback(current, total, mod_id)
            except (TypeError, ValueError, RuntimeError) as e:
                logger.warning("Progress callback failed: %s", e)

    @staticmethod
    def delete_mod_folder_with_retry(
        mod_path: Path, mod_id: str, max_retries: int = 3
    ) -> bool:
        """Delete a mod folder with retry mechanism for transient errors.

        Args:
            mod_path: Path to the mod folder
            mod_id: Mod ID for logging
            max_retries: Maximum number of retry attempts

        Returns:
            True if deletion succeeded, False otherwise

        """
        for attempt in range(max_retries):
            try:
                shutil.rmtree(mod_path)
                logger.info("Deleted mod folder: %s", mod_path)
                return True
            except OSError as e:
                if attempt < max_retries - 1:
                    # Wait before retry with exponential backoff
                    wait_time = 2**attempt
                    logger.warning(
                        "Failed to delete mod folder %s (attempt %d/%d): %s. "
                        "Retrying in %ds...",
                        mod_path,
                        attempt + 1,
                        max_retries,
                        e,
                        wait_time,
                    )
                    time.sleep(wait_time)
                else:
                    # Final attempt failed
                    logger.error(
                        "Failed to delete mod folder %s after %d attempts: %s",
                        mod_path,
                        max_retries,
                        e,
                    )
                    return False
        return False

    async def get_mod_paths(self, mod_id: str) -> list[Path]:
        """Get all possible paths for a mod across all libraries.

        Args:
            mod_id: Mod ID to locate

        Returns:
            List of paths where the mod might be installed, empty when the
            mod ID is unsafe (absolute path, traversal, non-numeric).

        """
        if not self._is_safe_mod_id(mod_id):
            logger.error("Refusing to resolve paths for unsafe mod ID: %r", mod_id)
            return []

        library_paths = await self._steam_integration.get_steam_library_paths()
        paths = []

        for library_path in library_paths:
            mod_path = (
                library_path
                / "steamapps"
                / "workshop"
                / "content"
                / self._game_app_id
                / mod_id
            )
            paths.append(mod_path)

        return paths

    async def is_mod_installed(self, mod_id: str) -> bool:
        """Check if a mod is currently installed on disk.

        Args:
            mod_id: Mod ID to check

        Returns:
            True if mod exists in any library, False otherwise

        """
        paths = await self.get_mod_paths(mod_id)
        return any(path.exists() and path.is_dir() for path in paths)

    async def get_installed_mods(self, mod_ids: list[str]) -> set[str]:
        """Filter list of mod IDs to only those currently installed.

        Args:
            mod_ids: List of mod IDs to check

        Returns:
            Set of mod IDs that are currently installed

        """
        return {mod_id for mod_id in mod_ids if await self.is_mod_installed(mod_id)}
