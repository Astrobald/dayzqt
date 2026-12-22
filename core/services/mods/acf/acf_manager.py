"""ACF Manager Module.

This module provides the ACFManager facade for managing Steam ACF files
using a service-oriented architecture. It delegates operations to
essential specialized services.

Classes:
    ACFManager: Facade for ACF file management using essential services only.

Note:
    The ACFManager uses dependency injection for essential services only,
    enabling easy testing and modularity. Services include backup, validation,
    queue processing, file operations, synchronization, and unsubscription.

"""

from __future__ import annotations

import asyncio
import shutil
import time
from collections.abc import Callable
from concurrent.futures import Future
from pathlib import Path
from typing import Any

from core.async_runtime import async_runtime
from core.constants.acf_constants import (
    ACF_APP_WORKSHOP,
    ACF_DEFAULT_APP_ID,
    ACF_WORKSHOP_ITEMS,
)
from core.interfaces.mod_interfaces import IACFManager
from core.interfaces.steam_interfaces import (
    ISteamIntegrationService,
    IWorkshopAPIClient,
)
from core.types.acf_repair_report import AcfRepairReport
from core.utils.mod_id_rules import is_ascii_digit_mod_id
from core.utils.safe_logging import get_safe_logger

from .services import (
    ACFBackupService,
    ACFFileService,
    ACFQueueService,
    ACFSyncService,
    ACFUnsubscribeService,
    ACFValidationService,
)

logger = get_safe_logger(__name__)

__all__ = ["ACFManager", "IACFManager"]


class ACFManager(IACFManager):
    """Facade for ACF file management using service-oriented architecture.

    Delegates essential operations to specialized services. Provides
    atomic file writes, content validation, automatic backups, queue-based
    serialized operations, and file synchronization.

    The sub-services (``ACFBackupService``, ``ACFValidationService``,
    ``ACFQueueService``, ``ACFFileService``, ``ACFUnsubscribeService``,
    ``ACFSyncService``) are internal collaborators wired together in
    ``__init__``; callers interact with the facade only.

    Attributes:
        steam_integration: Service for Steam library paths.
        workshop_api_client: Optional Steam Workshop API client.
        _game_app_id: Game App ID (default from DefaultConfig.GAME_APP_ID).
        _backup_service: ACFBackupService for backup operations.
        _validation_service: ACFValidationService for content validation.
        _queue_service: ACFQueueService for operation queuing.
        _file_service: ACFFileService for file operations.
        _unsubscribe_service: ACFUnsubscribeService for mod unsubscription.
        _sync_service: ACFSyncService for ACF synchronization.

    Class Attributes:
        MAX_BACKUPS: Minimum number of backups always kept, even when they
            are older than the retention period (5).
        BACKUP_RETENTION_DAYS: Backup retention period in days (30). Every
            backup newer than this is kept, so the directory can hold more
            than MAX_BACKUPS files.

    """

    # Default configuration
    MAX_BACKUPS = 5
    BACKUP_RETENTION_DAYS = 30

    def __init__(
        self,
        steam_integration: ISteamIntegrationService,
        workshop_api_client: IWorkshopAPIClient | None = None,
        game_app_id: str | None = None,
    ):
        """Initialize ACFManager with injected services.

        Args:
            steam_integration: Service providing Steam library paths
            workshop_api_client: Optional Steam Workshop API client
            game_app_id: Optional custom Game AppID

        """
        self.steam_integration = steam_integration
        self.workshop_api_client = workshop_api_client
        self._game_app_id = game_app_id or ACF_DEFAULT_APP_ID

        # Initialize essential services with dependency injection
        self._backup_service = ACFBackupService(
            max_backups=self.MAX_BACKUPS,
            backup_retention_days=self.BACKUP_RETENTION_DAYS,
        )
        self._validation_service = ACFValidationService(
            default_app_id=self._game_app_id
        )
        self._queue_service = ACFQueueService()

        # Services with dependencies
        self._file_service = ACFFileService(
            backup_service=self._backup_service,
            validation_service=self._validation_service,
            steam_integration=steam_integration,
            app_id=self._game_app_id,
        )
        self._unsubscribe_service = ACFUnsubscribeService(
            steam_integration=steam_integration,
            file_service=self._file_service,
            queue_service=self._queue_service,
            game_app_id=self._game_app_id,
        )
        self._sync_service = ACFSyncService(
            steam_integration=steam_integration,
            file_service=self._file_service,
            queue_service=self._queue_service,
            game_app_id=self._game_app_id,
        )

        logger.info(
            "ACFManager initialized with %s (app_id: %s)",
            "Steam API client" if workshop_api_client else "no API client",
            self._game_app_id,
        )

    @property
    def app_id(self) -> str:
        """Resolved Steam AppID used to locate workshop content / ACF files."""
        return self._game_app_id

    def _validate_acf_after_modification(
        self, steam_library_paths: list[Path] | None = None
    ) -> bool:
        """Validate ACF file integrity after modifications.

        Every existing ACF file is checked when library paths are
        provided; without paths, only the first located ACF is checked.

        Args:
            steam_library_paths: Optional list of Steam library paths to use.
                If not provided, will fetch from steam_integration.

        Returns:
            True if every located ACF file is valid or none was found,
            False if any of them is corrupted.

        """
        try:
            acf_paths: list[Path] = []
            if steam_library_paths is None:
                acf_path = self._get_acf_path()
                if acf_path is not None:
                    acf_paths.append(acf_path)
            else:
                acf_paths = [
                    library_path
                    / "steamapps"
                    / "workshop"
                    / f"appworkshop_{self._game_app_id}.acf"
                    for library_path in steam_library_paths
                ]

            found = False
            for acf_path in acf_paths:
                if not acf_path.exists():
                    continue
                found = True
                if not self._is_acf_file_valid(acf_path):
                    return False

            if not found:
                logger.debug(
                    "Could not locate ACF file for validation (Steam paths unavailable)"
                )
            else:
                logger.debug("ACF files validated successfully after modification")
            return True

        except (OSError, ValueError, TypeError) as e:
            logger.error(f"ACF validation failed: {e}")
            return False

    def _is_acf_file_valid(self, acf_path: Path) -> bool:
        """Check that an ACF file has the expected structure.

        Args:
            acf_path: Path to the ACF file to validate.

        Returns:
            True if the file parses and contains ``AppWorkshop`` with
            ``WorkshopItemsInstalled``, False otherwise.

        """
        data = self._file_service.read_acf_file(acf_path)
        if data is None:
            logger.error("ACF file corrupted after modification: %s", acf_path)
            return False

        # Validate that the ACF has the expected structure:
        # AppWorkshop -> WorkshopItemsInstalled
        app_workshop = data.get(ACF_APP_WORKSHOP, {})
        if not isinstance(app_workshop, dict):
            logger.error(
                "ACF file missing or invalid AppWorkshop section: %s", acf_path
            )
            return False

        if ACF_WORKSHOP_ITEMS not in app_workshop:
            logger.error(
                "ACF file missing WorkshopItemsInstalled section: %s", acf_path
            )
            return False
        return True

    def _get_acf_path(self) -> Path | None:
        """Get the ACF file path for the current app ID.

        Returns:
            Path to the ACF file if found, None if paths unavailable.

        """
        try:
            from core.async_runtime import async_runtime

            future: Future[list[Path]] = async_runtime.submit_coroutine(
                self.steam_integration.get_steam_library_paths()
            )
            library_paths = future.result(timeout=5.0)
            if not library_paths:
                logger.debug("No Steam library paths available for ACF lookup")
                return None
            # Convert to Path objects if needed
            path_list = [Path(p) for p in library_paths] if library_paths else []
            return self._find_acf_path_from_libraries(path_list)
        except (OSError, ValueError, TypeError, TimeoutError) as e:
            logger.debug(f"Could not get Steam library paths for ACF: {e}")
            return None

    def _find_acf_path_from_libraries(
        self, library_paths: list[Path] | None = None
    ) -> Path | None:
        """Find ACF file path from a list of library paths.

        Args:
            library_paths: List of Steam library paths to search.

        Returns:
            Path to the ACF file if found, None otherwise.

        """
        if not library_paths:
            return None
        for library_path in library_paths:
            acf_path = (
                library_path
                / "steamapps"
                / "workshop"
                / f"appworkshop_{self._game_app_id}.acf"
            )
            if acf_path.exists():
                return acf_path
        logger.debug("Steam library paths provided but ACF file not found locally")
        return None

    def clean_acf_file(self) -> None:
        """Clean ACF file by removing orphaned mod entries.

        Uses file service for direct cleaning operations.
        """
        self._file_service.clean_acf_file()
        logger.debug("Cleaned orphaned ACF entries")

    def unsubscribe_from_mods(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int, str], None] | None = None,
    ) -> bool:
        """Unsubscribe from specified mods.

        Args:
            mod_ids: List of mod IDs to unsubscribe
            progress_callback: Optional callback for progress updates

        """
        self._unsubscribe_service.unsubscribe_from_mods(mod_ids, progress_callback)
        logger.debug("Queued unsubscription for %d mods", len(mod_ids))
        return True

    def sync_acf_with_disk(self) -> None:
        """Synchronize ACF timestamps with disk state."""
        self._sync_service.sync_acf_with_disk()
        logger.debug("Queued ACF sync with disk")

    @property
    def backup_service(self) -> ACFBackupService:
        """Access backup service for advanced operations."""
        return self._backup_service

    @property
    def file_service(self) -> ACFFileService:
        """Access file service for advanced operations."""
        return self._file_service

    @property
    def validation_service(self) -> ACFValidationService:
        """Access validation service for advanced operations."""
        return self._validation_service

    @property
    def queue_service(self) -> ACFQueueService:
        """Access queue service for advanced operations."""
        return self._queue_service

    @property
    def sync_service(self) -> ACFSyncService:
        """Access sync service for advanced operations."""
        return self._sync_service

    @property
    def unsubscribe_service(self) -> ACFUnsubscribeService:
        """Access unsubscribe service."""
        return self._unsubscribe_service

    def shutdown(self) -> None:
        """Gracefully shutdown all services."""
        logger.info("Shutting down ACFManager...")

        self._queue_service.stop_worker(timeout=2.0)

        logger.info("ACFManager shutdown complete")

    def remove_mods_from_acf_only(
        self, mod_ids: list[str], steam_library_paths: list[Path] | None = None
    ) -> bool:
        """Remove mod entries from ACF files without deleting folders.

        Args:
            mod_ids: List of mod IDs to remove from ACF
            steam_library_paths: Optional list of Steam library paths (avoids async call)

        Returns:
            True if all mods were successfully removed, False otherwise

        """
        if not mod_ids:
            logger.debug("No mods to remove from ACF")
            return True

        logger.info(f"Removing {len(mod_ids)} mods from ACF files only...")

        if steam_library_paths is None:
            try:
                # Use async_runtime to avoid creating new event loops
                future = async_runtime.submit_coroutine(
                    self.steam_integration.get_steam_library_paths()
                )
                result_list = future.result(timeout=10.0)
                steam_library_paths = (
                    [Path(p) for p in result_list] if result_list else []
                )
            except (OSError, ValueError, TypeError, TimeoutError) as e:
                logger.warning(f"Failed to get Steam library paths: {e}")
                steam_library_paths = []

        if not steam_library_paths:
            logger.warning("Steam library paths is empty, cannot remove mods from ACF")
            return False

        # Use unsubscribe_from_mods which handles both Steam unsubscription
        # AND ACF file modification. Using _update_acf_files directly would
        # only modify the local ACF file without unsubscribing via Steam,
        # causing Steam to restore the ACF with the removed mods.
        self._unsubscribe_service.unsubscribe_from_mods(mod_ids, delete_folders=False)

        # Wait for the queued operation to complete before validating
        # the ACF file. Without this wait, validation runs on the
        # unmodified ACF (before the queue processes the unsubscription).
        queue_start = time.monotonic()
        queue_ok = self._queue_service.wait_for_completion(timeout=30.0)
        queue_duration = time.monotonic() - queue_start

        if queue_duration > 1.0:
            logger.warning(
                "ACF queue waited %.2fs for unsubscription to complete", queue_duration
            )

        if not queue_ok:
            logger.error("Queue did not complete within timeout for mod removal")
            return False

        logger.info(f"Removed {len(mod_ids)} mods from ACF files")

        # Validate ACF integrity after modification (queue has completed)
        validation_ok = self._validate_acf_after_modification(steam_library_paths)

        if not validation_ok:
            logger.error("ACF validation failed after mod removal")
            return False

        return True

    def get_installed_mod_ids(self) -> set[str]:
        """Return every mod ID listed in the ACF files.

        Returns:
            Set of mod IDs found in ``WorkshopItemsInstalled`` across all
            Steam libraries.

        """
        return self._file_service.get_installed_mod_ids(
            self.steam_integration, self._game_app_id
        )

    def repair_acf_file(
        self, mod_ids: list[str], steam_library_paths: list[Path] | None = None
    ) -> AcfRepairReport:
        """Remove the given mod IDs from the ACF files.

        Only the ACF entries are removed (from ``WorkshopItemsInstalled``
        and ``WorkshopItemDetails``); mod folders on disk are untouched.

        Args:
            mod_ids: Mod IDs to remove from the ACF.
            steam_library_paths: Optional Steam library paths (avoids an
                async call).

        Returns:
            An :class:`AcfRepairReport` describing what was removed.

        """
        requested = list(dict.fromkeys(str(mod_id) for mod_id in mod_ids))
        if not requested:
            return AcfRepairReport()

        if steam_library_paths is None:
            try:
                future = async_runtime.submit_coroutine(
                    self.steam_integration.get_steam_library_paths()
                )
                result_list = future.result(timeout=10.0)
                steam_library_paths = (
                    [Path(p) for p in result_list] if result_list else []
                )
            except (OSError, ValueError, TypeError, TimeoutError) as e:
                logger.warning("Failed to get Steam library paths: %s", e)
                steam_library_paths = []

        if not steam_library_paths:
            return AcfRepairReport(
                requested_mod_ids=requested,
                ok=False,
                error="Steam library paths unavailable",
            )

        removed: list[str] = []
        touched_acf_files: list[Path] = []
        for library_path in steam_library_paths:
            acf_file = (
                library_path
                / "steamapps"
                / "workshop"
                / f"appworkshop_{self._game_app_id}.acf"
            )
            file_removed, attempted = self._file_service.remove_entries_from_acf(
                acf_file, requested, self._game_app_id
            )
            removed.extend(file_removed)
            if attempted:
                touched_acf_files.append(acf_file)

        if not self._validate_acf_after_modification(steam_library_paths):
            # Restore backups only for ACF files where a write was attempted:
            # each of them just received a fresh backup, while restoring an
            # untouched ACF would copy an old backup over its current content.
            for acf_file in touched_acf_files:
                if acf_file.exists():
                    restored = self._backup_service.restore_latest_backup(acf_file)
                    if restored:
                        logger.info(
                            "ACF restored from backup after validation failure: %s",
                            acf_file,
                        )
                    else:
                        logger.error(
                            "ACF validation failed and backup restore failed for %s",
                            acf_file,
                        )
            return AcfRepairReport(
                requested_mod_ids=requested,
                removed_mod_ids=removed,
                ok=False,
                error="ACF validation failed after repair",
            )

        return AcfRepairReport(
            requested_mod_ids=requested, removed_mod_ids=removed, ok=True
        )

    def get_mods_on_disk(
        self, mod_ids: list[str], steam_library_paths: list[Path]
    ) -> set[str]:
        """Return the subset of mod IDs whose workshop folder exists on disk.

        A mod counts as on disk when its ``workshop/content/<app_id>/<mod>``
        folder exists in at least one Steam library.

        Args:
            mod_ids: Mod IDs to look up.
            steam_library_paths: Steam library roots to scan.

        Returns:
            Set of mod IDs found on disk.

        """
        present: set[str] = set()
        valid_ids = [m for m in mod_ids if is_ascii_digit_mod_id(m)]
        for library_path in steam_library_paths:
            if len(present) == len(valid_ids):
                break
            content_dir = (
                library_path / "steamapps" / "workshop" / "content" / self._game_app_id
            )
            for mod_id in valid_ids:
                if mod_id not in present and (content_dir / mod_id).is_dir():
                    present.add(mod_id)
        return present

    async def get_mod_download_progress(self, mod_id: str) -> dict[str, Any] | None:
        """Get download progress status of a mod from ACF file.

        Args:
            mod_id: Mod ID to check

        Returns:
            Dict with:
                - mod_id: str
                - downloaded: int (bytes downloaded, 0 if not started)
                - total: int (total bytes expected, 0 if unknown)
                - progress_percent: int (0-100, -1 if error, 0 if not started)
                - is_downloading: bool (True if Steam is actively downloading)
                - timeupdated: str (timestamp from ACF)

        """
        paths = await self.steam_integration.get_steam_library_paths()
        # The ACF file is parsed synchronously (VDF load); offload the whole
        # scan so the event loop is not blocked once per monitoring cycle.
        return await asyncio.to_thread(self._read_mod_progress_sync, paths, mod_id)

    def _read_mod_progress_sync(
        self, paths: list[Path], mod_id: str
    ) -> dict[str, Any] | None:
        """Scan the ACF files for ``mod_id`` (synchronous, thread-safe)."""
        for library_path in paths:
            acf_path = (
                library_path
                / "steamapps"
                / "workshop"
                / f"appworkshop_{self._game_app_id}.acf"
            )

            if not acf_path.exists():
                continue

            data = self._file_service.read_acf_file(acf_path)
            if not data:
                continue

            app_workshop = data.get(ACF_APP_WORKSHOP, {})
            if not isinstance(app_workshop, dict):
                continue
            items = app_workshop.get(ACF_WORKSHOP_ITEMS, {})
            if not isinstance(items, dict) or mod_id not in items:
                continue
            item = items[mod_id]
            if not isinstance(item, dict):
                continue
            size_bytes = int(item.get("size", 0))
            timeupdated = item.get("timeupdated", "0")

            # ACF stores installed mods. When a mod is in the ACF, it's
            # considered fully downloaded. Mark as 100% complete.
            # This is the authoritative source for installed state.
            # is_downloading=False means download is complete.
            return {
                "mod_id": mod_id,
                "downloaded": size_bytes,
                "total": size_bytes,
                "progress_percent": 100,
                "is_downloading": False,
                "timeupdated": (
                    timeupdated if isinstance(timeupdated, str) else str(timeupdated)
                ),
            }

        # Mod not found in ACF: not yet installed (download may be in progress)
        # Return None to signal that the monitor should use file system or temp folder fallback
        return None

    def delete_mod_folder_with_retry(
        self,
        mod_path: Path,
        mod_id: str,
        max_retries: int = 3,
        global_timeout: float = 30.0,
    ) -> bool:
        """Delete a mod folder with retry logic.

        Args:
            mod_path: Path to mod folder
            mod_id: Mod ID for logging
            max_retries: Maximum number of retry attempts
            global_timeout: Maximum total time in seconds for all retries

        Returns:
            True if deletion successful, False otherwise

        """
        start_time = time.monotonic()
        for attempt in range(max_retries):
            elapsed = time.monotonic() - start_time
            if elapsed >= global_timeout:
                logger.warning(
                    "Global timeout reached for mod %s after %.1fs",
                    mod_id,
                    elapsed,
                )
                return False

            try:
                if not mod_path.exists():
                    logger.debug("Mod folder for %s not found", mod_id)
                    return False
                shutil.rmtree(mod_path)
                logger.debug("Deleted mod folder for %s", mod_id)
                return True
            except OSError as e:
                logger.warning(
                    "Failed to delete mod %s (attempt %d/%d): %s",
                    mod_id,
                    attempt + 1,
                    max_retries,
                    e,
                )
                if attempt < max_retries - 1:
                    remaining = global_timeout - (time.monotonic() - start_time)
                    sleep_time = min(0.5 * (attempt + 1), max(remaining, 0.0))
                    if sleep_time > 0:
                        time.sleep(sleep_time)

        return False
