"""ACF File Service Module.

This module provides a service for safe atomic ACF file operations.
It handles reading and writing ACF files with atomic writes, automatic
backups, content validation, corruption detection, and proper fsync
for durability.

Classes:
    ACFFileService: Service for safe atomic ACF file operations.
    IACFValidationService: Protocol for validation service dependency.

Note:
    This service uses a temp file + replace pattern for atomic writes
    and includes verification steps before and after file replacement.

"""

import contextlib
import copy
import inspect
import os
from pathlib import Path
from typing import Any, Protocol

from core.constants.acf_constants import ACF_DEFAULT_APP_ID
from core.utils.mod_id_rules import is_ascii_digit_mod_id
from core.utils.safe_logging import get_safe_logger
from core.utils.vdf_parser import dump_steam_acf_format
from core.utils.vdf_parser import load as vdf_load

from .backup_service import ACFBackupService
from .file_lock_service import ACFFileLockService

logger = get_safe_logger(__name__)


class IACFValidationService(Protocol):
    """Protocol for validation service dependency."""

    def validate_acf_content(
        self,
        data: dict[str, Any],
        acf_path: Path,
        strict: bool = True,
        expected_app_id: str | None = None,
        phase: str = "in-memory",
    ) -> bool:
        """Validate parsed ACF content, optionally checking the AppID.

        Args:
            data: Parsed ACF content to validate.
            acf_path: Path logged alongside the result.
            strict: Whether all fields are required.
            expected_app_id: AppID the content must declare.
            phase: Origin of the data, used in the log message.
        """
        ...


class ACFFileService:
    """Service for safe atomic ACF file operations.

    Handles reading and writing ACF files with atomic writes, automatic
    backups, content validation, corruption detection, and proper fsync
    for durability. Uses temp file + replace pattern for atomicity.

    Attributes:
        _backup_service: Service for creating file backups.
        _validation_service: Optional service for validating content.

    """

    def __init__(
        self,
        backup_service: ACFBackupService,
        validation_service: IACFValidationService | None = None,
        steam_integration: Any = None,
        app_id: str = ACF_DEFAULT_APP_ID,
    ) -> None:
        """Initialize file service.

        Args:
            backup_service: Service for creating file backups
            validation_service: Optional service for validating content
            steam_integration: Optional Steam integration service for ACF operations
            app_id: Steam App ID whose workshop content is inspected
                (default: ACF_DEFAULT_APP_ID / DayZ 221100).

        """
        self._backup_service = backup_service
        self._validation_service = validation_service
        self._steam_integration = steam_integration
        self._app_id = app_id

    def safe_update_acf(
        self,
        acf_path: Path,
        data: dict[str, Any],
        original_data: dict[str, Any],
        operation: str,
        expected_app_id: str | None = None,
    ) -> bool:
        """Execute a safe atomic update of the ACF file.

        Process:
        1. Create backup before modification
        2. Validate new content before writing (strict validation)
        3. Write to temporary file
        4. Verify temp file integrity
        5. Atomic replacement of original file
        6. Final verification of written file
        7. Log changes

        Args:
            acf_path: Path to ACF file to update
            data: New ACF data to write
            original_data: Original data for comparison/logging
            operation: Name of operation for logging (e.g., "clean", "sync")
            expected_app_id: Optional expected AppID for validation

        Returns:
            True if update succeeded, False otherwise

        """
        backup_result = self._backup_service.create_backup(acf_path)
        if backup_result is None and acf_path.exists():
            logger.warning(
                "Could not create backup for %s before %s, proceeding anyway",
                acf_path,
                operation,
            )

        # Validate content before writing (strict validation)
        if (
            self._validation_service
            and not self._validation_service.validate_acf_content(
                data,
                acf_path,
                strict=True,
                expected_app_id=expected_app_id,
                phase="in-memory data",
            )
        ):
            logger.error(
                "ACF validation failed during %s for %s, attempting restoration from backup",
                operation,
                acf_path,
            )
            if self._backup_service.restore_latest_backup(acf_path):
                logger.info("ACF file restored from backup after validation failure")
            else:
                logger.error(
                    "Failed to restore ACF from backup - data may be corrupted!"
                )
            return False

        file_lock = ACFFileLockService.get_file_lock(acf_path)
        with file_lock:
            temp_file = acf_path.with_suffix(".tmp")
            try:
                # Write to a temporary file first, then atomically replace
                with open(temp_file, "w", encoding="utf-8") as f:
                    dump_steam_acf_format(data, f)
                    # Flush while file is still open
                    f.flush()
                    os.fsync(f.fileno())  # Force write to disk

                # Verify temp file is readable and valid before replacing
                if not self._verify_temp_file(temp_file, acf_path, expected_app_id):
                    return False

                # Atomic replacement
                temp_file.replace(acf_path)

                # Final verification: ensure the final file is readable
                if not self._verify_final_file(acf_path, expected_app_id):
                    return False

                logger.info("Successfully completed %s on %s", operation, acf_path)
                return True

            except OSError as e:
                logger.error("Failed to write updated ACF file %s: %s", acf_path, e)
                # Clean up temp file if it exists
                self._cleanup_temp_file(temp_file)
                return False

    def _verify_temp_file(
        self, temp_file: Path, acf_path: Path, expected_app_id: str | None
    ) -> bool:
        """Verify temporary file integrity before atomic replace.

        Args:
            temp_file: Path to temporary file
            acf_path: Original ACF path (for logging)
            expected_app_id: Optional expected AppID for validation

        Returns:
            True if valid, False otherwise

        """
        try:
            with open(temp_file, encoding="utf-8") as verify_f:
                verify_data = vdf_load(verify_f)

            if (
                self._validation_service
                and not self._validation_service.validate_acf_content(
                    verify_data,
                    temp_file,
                    strict=True,
                    expected_app_id=expected_app_id,
                    phase="temp file on disk",
                )
            ):
                logger.error(
                    "Temp file verification failed for %s (derived from %s)",
                    temp_file,
                    acf_path,
                )
                self._cleanup_temp_file(temp_file)
                return False

            return True

        except (OSError, ValueError) as verify_error:
            logger.error("Temp file verification failed: %s", verify_error)
            self._cleanup_temp_file(temp_file)
            return False

    def _verify_final_file(self, acf_path: Path, expected_app_id: str | None) -> bool:
        """Verify final file integrity after atomic replace.

        Args:
            acf_path: Path to final ACF file
            expected_app_id: Optional expected AppID for validation

        Returns:
            True if valid, False otherwise

        """
        try:
            with open(acf_path, encoding="utf-8") as final_f:
                final_data = vdf_load(final_f)

            if (
                self._validation_service
                and not self._validation_service.validate_acf_content(
                    final_data,
                    acf_path,
                    strict=True,
                    expected_app_id=expected_app_id,
                    phase="final file on disk",
                )
            ):
                logger.error(
                    "Final ACF file validation failed for %s, attempting restoration",
                    acf_path,
                )
                if not self._backup_service.restore_latest_backup(acf_path):
                    logger.critical(
                        "CRITICAL: ACF file corrupted and no backup available!"
                    )
                return False

            return True

        except (OSError, ValueError) as final_error:
            logger.error("Final ACF file read failed: %s", final_error)
            if not self._backup_service.restore_latest_backup(acf_path):
                logger.critical("CRITICAL: ACF file corrupted and no backup available!")
            return False

    def _cleanup_temp_file(self, temp_file: Path) -> None:
        """Clean up temporary file if it exists.

        Args:
            temp_file: Path to temporary file to remove

        """
        if temp_file.exists():
            with contextlib.suppress(OSError):
                temp_file.unlink()

    def read_acf_file(self, acf_path: Path) -> dict[str, Any] | None:
        """Safely read and parse an ACF file.

        Args:
            acf_path: Path to ACF file to read

        Returns:
            Parsed ACF data, or None if read/parse failed

        """
        try:
            with open(acf_path, encoding="utf-8") as f:
                data = vdf_load(f)
            return data
        except (OSError, ValueError) as e:
            logger.error("Failed to read ACF file %s: %s", acf_path, e)
            return None

    def atomic_write(self, file_path: Path, content: str) -> bool:
        """Perform atomic write of content to file.

        Uses temp file + replace pattern for atomicity.

        Args:
            file_path: Target file path
            content: Content to write

        Returns:
            True if successful, False otherwise

        """
        temp_file = file_path.with_suffix(".tmp")
        try:
            with open(temp_file, "w", encoding="utf-8") as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())

            temp_file.replace(file_path)
            return True

        except OSError as e:
            logger.error("Failed to atomically write %s: %s", file_path, e)
            self._cleanup_temp_file(temp_file)
            return False

    def clean_acf_file(
        self, steam_integration: Any = None, app_id: str | None = None
    ) -> None:
        """Clean ACF file by removing orphaned mod entries.

        Removes entries from WorkshopItemsInstalled and WorkshopItemDetails
        that don't have corresponding mod folders on disk.

        Args:
            steam_integration: Optional injected SteamIntegrationService
            app_id: Steam application ID (default: the service's configured
                app ID, DayZ 221100 unless overridden at construction)

        """
        # Prefer injected parameter, fallback to instance attribute
        steam_integration = steam_integration or self._steam_integration
        app_id = app_id or self._app_id

        # Get Steam library paths - prefer injected dependency
        library_paths: list[Path] = []
        if steam_integration is not None:
            try:
                paths = steam_integration.get_steam_library_paths()
                if inspect.isawaitable(paths):
                    from core.async_runtime import async_runtime

                    try:
                        future = async_runtime.submit_coroutine(paths)
                    except (OSError, RuntimeError, ValueError, TypeError):
                        # Submission refused before scheduling: the
                        # coroutine was never started, close it instead
                        # of leaking it until garbage collection.
                        close = getattr(paths, "close", None)
                        if callable(close):
                            close()
                        raise
                    paths = future.result(timeout=10.0)
                if paths:
                    library_paths = [Path(p) for p in paths]
            except (OSError, RuntimeError, ValueError, TypeError, TimeoutError) as e:
                logger.warning(
                    "Could not get Steam library paths for ACF cleaning: %s", e
                )
                return
        else:
            # Last resort fallback
            logger.warning("No steam_integration available for ACF cleaning")
            return

        for library_path in library_paths:
            acf_path = library_path / "steamapps" / "workshop" / "content" / app_id
            if not acf_path.exists():
                continue

            self._clean_single_acf(library_path, acf_path, app_id)

    def _clean_single_acf(
        self, library_path: Path, workshop_path: Path, app_id: str | None = None
    ) -> None:
        """Clean a single ACF file by removing orphaned entries."""
        import copy

        app_id = app_id or self._app_id
        acf_file = library_path / "steamapps" / "workshop" / f"appworkshop_{app_id}.acf"
        if not acf_file.exists():
            return

        try:
            data = self.read_acf_file(acf_file)
            if not data:
                return

            app_workshop = data.get("AppWorkshop", {})
            workshop_items = app_workshop.get("WorkshopItemsInstalled", {})
            workshop_details = app_workshop.get("WorkshopItemDetails", {})

            if not workshop_items:
                return

            original_data = copy.deepcopy(data)
            removed_count = 0

            for mod_id in list(workshop_items.keys()):
                if not is_ascii_digit_mod_id(mod_id):
                    logger.debug("Skipping ACF mod entry with unsafe ID: %r", mod_id)
                    continue
                mod_path = workshop_path / mod_id
                if not mod_path.exists():
                    del workshop_items[mod_id]
                    if mod_id in workshop_details:
                        del workshop_details[mod_id]
                    removed_count += 1
                    logger.info("Removed orphaned entry for mod %s from ACF", mod_id)

            if removed_count > 0:
                self.safe_update_acf(
                    acf_file, data, original_data, "clean_acf_file", app_id
                )
                logger.info("Cleaned %d orphaned entries from ACF file", removed_count)

        except (OSError, ValueError, TypeError) as e:
            logger.warning("Failed to clean ACF file %s: %s", acf_file, e)

    def get_installed_mod_ids(
        self, steam_integration: Any = None, app_id: str | None = None
    ) -> set[str]:
        """Return every mod ID listed in the ACF files.

        Args:
            steam_integration: Optional injected SteamIntegrationService.
            app_id: Steam application ID (default: the service's configured
                app ID).

        Returns:
            Set of mod IDs found in ``WorkshopItemsInstalled`` across all
            Steam libraries.

        """
        steam_integration = steam_integration or self._steam_integration
        app_id = app_id or self._app_id

        library_paths: list[Path] = []
        if steam_integration is not None:
            try:
                paths = steam_integration.get_steam_library_paths()
                if inspect.isawaitable(paths):
                    from core.async_runtime import async_runtime

                    try:
                        future = async_runtime.submit_coroutine(paths)
                    except (OSError, RuntimeError, ValueError, TypeError):
                        # Submission refused before scheduling: the
                        # coroutine was never started, close it instead
                        # of leaking it until garbage collection.
                        close = getattr(paths, "close", None)
                        if callable(close):
                            close()
                        raise
                    paths = future.result(timeout=10.0)
                if paths:
                    library_paths = [Path(p) for p in paths]
            except (OSError, RuntimeError, ValueError, TypeError, TimeoutError) as e:
                logger.warning(
                    "Could not get Steam library paths for installed mods: %s", e
                )
                return set()
        else:
            logger.warning("No steam_integration available for installed mods")
            return set()

        installed: set[str] = set()
        for library_path in library_paths:
            acf_file = (
                library_path / "steamapps" / "workshop" / f"appworkshop_{app_id}.acf"
            )
            if not acf_file.exists():
                continue
            data = self.read_acf_file(acf_file)
            if not data:
                continue
            app_workshop = data.get("AppWorkshop", {})
            if not isinstance(app_workshop, dict):
                continue
            items = app_workshop.get("WorkshopItemsInstalled", {})
            if isinstance(items, dict):
                installed.update(str(mod_id) for mod_id in items)
        return installed

    def remove_entries_from_acf(
        self, acf_file: Path, mod_ids: list[str], app_id: str | None = None
    ) -> tuple[list[str], bool]:
        """Remove the given mod IDs from a single ACF file.

        Removes the entries from both ``WorkshopItemsInstalled`` and
        ``WorkshopItemDetails`` and writes the file atomically when it
        changed.

        Args:
            acf_file: Path to the ACF file to edit.
            mod_ids: Mod IDs to remove.
            app_id: Steam application ID (default: the service's configured
                app ID).

        Returns:
            A ``(removed, attempted)`` tuple: ``removed`` holds the mod IDs
            actually persisted to disk (empty when the write failed), and
            ``attempted`` is True when a write was attempted, meaning a
            fresh backup of the file exists and it is safe to restore.

        """
        app_id = app_id or self._app_id
        if not acf_file.exists():
            return [], False

        data = self.read_acf_file(acf_file)
        if not data:
            return [], False

        app_workshop = data.get("AppWorkshop", {})
        if not isinstance(app_workshop, dict):
            return [], False
        items = app_workshop.get("WorkshopItemsInstalled", {})
        details = app_workshop.get("WorkshopItemDetails", {})
        if not isinstance(items, dict):
            return [], False

        original_data = copy.deepcopy(data)
        removed: list[str] = []
        for mod_id in mod_ids:
            if mod_id not in items:
                continue
            del items[mod_id]
            removed.append(mod_id)
            if isinstance(details, dict) and mod_id in details:
                del details[mod_id]

        if not removed:
            return [], False

        written = self.safe_update_acf(
            acf_file, data, original_data, "remove_entries_from_acf", app_id
        )
        if written:
            logger.info("Removed %d entries from ACF file %s", len(removed), acf_file)
            return removed, True
        logger.warning("Failed to write ACF entry removals to %s", acf_file)
        return [], True
