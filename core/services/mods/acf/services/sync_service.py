"""ACF Sync Service Module.

This module provides a service for synchronizing ACF files with actual
disk state. It updates ACF timestamps to match the actual modification
times of mod files on disk, ensuring the ACF file accurately reflects
the state of installed mods.

Classes:
    ACFSyncService: Service for synchronizing ACF files with actual disk state.
    IACFFileService: Protocol for file service dependency.
    IACFQueueService: Protocol for queue service dependency.

Note:
    This service uses queue-based serialized processing and thread-safe
    timestamp caching to avoid repeated file reads. It only updates existing
    entries and does not add new mods to the ACF file.

"""

import asyncio
import copy
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, ClassVar, Protocol, cast

from core.interfaces.steam_interfaces import ISteamIntegration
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


class ACFSyncService:
    """Service for synchronizing ACF files with actual disk state.

    Updates ACF timestamps to match the actual modification times of mod
    files on disk, ensuring the ACF file accurately reflects the state of
    installed mods. Uses queue-based serialized processing and thread-safe
    timestamp caching. Only updates existing entries without adding new mods.

    Attributes:
        _steam_integration: Service providing Steam library paths.
        _file_service: Service for safe ACF file operations.
        _queue_service: Service for serialized operation processing.
        _game_app_id: Game AppID.

    Class Attributes:
        _timestamp_cache: Cache for mod timestamps to avoid repeated file reads.
        _timestamp_cache_lock: Thread lock for timestamp cache access.

    """

    # Cache for mod timestamps to avoid repeated file reads
    _timestamp_cache: ClassVar[dict[str, int]] = {}
    _timestamp_cache_lock = threading.Lock()

    def __init__(
        self,
        steam_integration: ISteamIntegration,
        file_service: IACFFileService,
        queue_service: IACFQueueService,
        game_app_id: str,
    ) -> None:
        """Initialize sync service.

        Args:
            steam_integration: Service providing Steam library paths
            file_service: Service for safe ACF file operations
            queue_service: Service for serialized operation processing
            game_app_id: Game AppID

        """
        self._steam_integration = steam_integration
        self._file_service = file_service
        self._queue_service = queue_service
        self._game_app_id = game_app_id

    def sync_acf_with_disk(self) -> None:
        """Queue ACF synchronization operation.

        This method queues the sync operation for serialized processing
        to prevent race conditions with other ACF operations.

        The sync updates timestamps for mods that exist in the ACF file
        and on disk, ensuring the ACF reflects actual file states.
        """
        self._queue_service.queue_operation(
            "sync_acf_with_disk", self._sync_acf_with_disk_impl
        )

    def _sync_acf_with_disk_impl(self) -> None:
        """Synchronize ACF files with disk state (executed in worker thread)."""
        logger.info("Synchronizing ACF files with disk...")

        # The queue worker has no event loop: run the coroutine here.
        result = self._steam_integration.get_steam_library_paths()
        if hasattr(result, "__await__"):
            try:
                steam_library_paths = asyncio.run(result)
            except RuntimeError:
                # Close the never-awaited coroutine so it does not linger
                # until garbage collection ("coroutine was never awaited").
                close = getattr(result, "close", None)
                if callable(close):
                    close()
                logger.warning("Cannot get Steam library paths: event loop busy")
                return
        else:
            steam_library_paths = cast("list[Path]", result)

        for library_path in steam_library_paths:
            self._sync_single_library(library_path)

        logger.info("ACF synchronization completed")

    def _sync_single_library(self, library_path: Path) -> None:
        """Synchronize ACF file in a single library.

        Args:
            library_path: Path to Steam library

        """
        acf_path = (
            library_path
            / "steamapps"
            / "workshop"
            / f"appworkshop_{self._game_app_id}.acf"
        )
        workshop_content_path = (
            library_path / "steamapps" / "workshop" / "content" / self._game_app_id
        )

        if not workshop_content_path.exists():
            logger.debug(
                "Workshop content directory does not exist: %s", workshop_content_path
            )
            return

        if not acf_path.exists():
            logger.debug("ACF file does not exist: %s", acf_path)
            return

        try:
            with open(acf_path, encoding="utf-8") as f:
                data = vdf_load(f)
        except (OSError, ValueError) as e:
            logger.warning("Could not read ACF file %s: %s", acf_path, e)
            return

        app_workshop = data.get("AppWorkshop", {})
        workshop_items = app_workshop.get("WorkshopItemsInstalled", {})
        workshop_details = app_workshop.get("WorkshopItemDetails", {})

        if not isinstance(workshop_items, dict) or not workshop_items:
            logger.debug("No WorkshopItemsInstalled section found in ACF file.")
            return
        if not isinstance(workshop_details, dict):
            workshop_details = {}

        acf_changed = False
        original_data = copy.deepcopy(data)

        # Only update timestamps for mods that are ALREADY in the ACF file
        for mod_id in workshop_items:
            if not is_ascii_digit_mod_id(mod_id):
                logger.debug("Skipping ACF mod entry with unsafe ID: %r", mod_id)
                continue
            mod_path = workshop_content_path / mod_id
            if not mod_path.exists():
                continue

            changed = self._update_mod_timestamp(
                mod_id, mod_path, workshop_items, workshop_details
            )
            if changed:
                acf_changed = True

        if acf_changed:
            self._file_service.safe_update_acf(
                acf_path, data, original_data, "sync_acf_with_disk", self._game_app_id
            )
            logger.info("Updated ACF file with synchronized timestamps: %s", acf_path)
        else:
            logger.debug("ACF file already synchronized with disk: %s", acf_path)

    def _update_mod_timestamp(
        self,
        mod_id: str,
        mod_path: Path,
        workshop_items: dict[str, Any],
        workshop_details: dict[str, Any],
    ) -> bool:
        """Update timestamp for a single mod if needed.

        Args:
            mod_id: Mod ID to update
            mod_path: Path to mod directory
            workshop_items: Workshop items installed data
            workshop_details: Workshop item details data

        Returns:
            True if timestamp was updated, False otherwise

        """
        changed = False
        real_timestamp: int | None = None

        item = workshop_items.get(mod_id)
        if not isinstance(item, dict):
            return False

        # Update WorkshopItemsInstalled timestamp if invalid
        current_timestamp = item.get("timeupdated", "0")
        needs_update = False
        try:
            if not int(current_timestamp):
                needs_update = True
                logger.debug("Mod %s has invalid timestamp 0, updating.", mod_id)
        except (ValueError, TypeError):
            needs_update = True
            logger.debug(
                "Mod %s has invalid timestamp format '%s', updating.",
                mod_id,
                current_timestamp,
            )

        if needs_update:
            real_timestamp = self._get_mod_timestamp_from_manifest(mod_path)
            item["timeupdated"] = str(real_timestamp)
            changed = True

        # Update WorkshopItemDetails timestamp if invalid
        details = workshop_details.get(mod_id)
        if isinstance(details, dict):
            current_details_ts = details.get("timeupdated", "0")
            needs_details_update = False
            try:
                if not int(current_details_ts):
                    needs_details_update = True
            except (ValueError, TypeError):
                needs_details_update = True

            if needs_details_update:
                if real_timestamp is None:
                    real_timestamp = self._get_mod_timestamp_from_manifest(mod_path)
                workshop_details[mod_id]["timeupdated"] = str(real_timestamp)
                changed = True

        return changed

    @classmethod
    def _get_mod_timestamp_from_manifest(cls, mod_path: Path) -> int:
        """Get the real timestamp from the mod's manifest file.

        Attempts to read timestamp from multiple sources in order:
        1. Cached value (if available)
        2. manifest.vdf file
        3. Any .acf file in mod directory
        4. Newest file modification time in mod directory
        5. Mod directory modification time
        6. Current time as last resort

        Args:
            mod_path: Path to mod directory

        Returns:
            Timestamp as integer

        """
        mod_id = mod_path.name

        # Check cache first
        with cls._timestamp_cache_lock:
            if mod_id in cls._timestamp_cache:
                return cls._timestamp_cache[mod_id]

        # Try manifest.vdf
        timestamp = cls._get_timestamp_from_manifest_vdf(mod_path, mod_id)
        if timestamp is not None:
            return timestamp

        # Fallback 1: try any .acf file in the mod directory
        timestamp = cls._get_timestamp_from_acf_file(mod_path, mod_id)
        if timestamp is not None:
            return timestamp

        # Fallback 2: newest file modification time
        timestamp = cls._get_timestamp_from_file_mtime(mod_path)
        if timestamp is not None:
            return timestamp

        # Fallback 3: directory modification time
        timestamp = cls._get_timestamp_from_dir_mtime(mod_path, mod_id)
        if timestamp is not None:
            return timestamp

        # Last resort: current time minus offset
        return cls._get_fallback_timestamp(mod_id)

    @classmethod
    def _get_timestamp_from_manifest_vdf(
        cls, mod_path: Path, mod_id: str
    ) -> int | None:
        """Try to get timestamp from manifest.vdf file.

        Args:
            mod_path: Path to mod directory
            mod_id: Mod ID

        Returns:
            Timestamp or None if not found

        """
        manifest_path = mod_path / "manifest.vdf"
        if not manifest_path.exists():
            return None

        try:
            with open(manifest_path, encoding="utf-8") as f:
                manifest_data = vdf_load(f)

            # Try different possible locations for timestamp
            timestamp = None

            # Check manifest.timeupdated
            if "manifest" in manifest_data:
                timestamp = manifest_data["manifest"].get("timeupdated")

            # Check root level timeupdated
            if not timestamp:
                timestamp = manifest_data.get("timeupdated")

            # Check AppWorkshop structure
            if not timestamp and "AppWorkshop" in manifest_data:
                workshop_data = manifest_data["AppWorkshop"]
                if (
                    "WorkshopItemDetails" in workshop_data
                    and mod_id in workshop_data["WorkshopItemDetails"]
                ):
                    item_details = workshop_data["WorkshopItemDetails"][mod_id]
                    timestamp = item_details.get("timeupdated")

            if timestamp:
                try:
                    result = int(str(timestamp))
                    # Cache the result
                    with cls._timestamp_cache_lock:
                        cls._timestamp_cache[mod_id] = result
                    return result
                except (ValueError, TypeError) as e:
                    logger.debug(
                        "Could not convert timestamp '%s' for mod %s: %s",
                        timestamp,
                        mod_id,
                        e,
                    )

        except (OSError, ValueError) as e:
            logger.debug("Could not read manifest file for mod %s: %s", mod_id, e)

        return None

    @classmethod
    def _get_timestamp_from_acf_file(cls, mod_path: Path, mod_id: str) -> int | None:
        """Try to get timestamp from .acf file in mod directory.

        Args:
            mod_path: Path to mod directory
            mod_id: Mod ID

        Returns:
            Timestamp or None if not found

        """
        try:
            acf_files = list(mod_path.glob("*.acf"))
            if acf_files:
                with open(acf_files[0], encoding="utf-8") as f:
                    acf_data = vdf_load(f)

                if "AppWorkshop" in acf_data:
                    workshop_data = acf_data["AppWorkshop"]
                    if (
                        "WorkshopItemDetails" in workshop_data
                        and mod_id in workshop_data["WorkshopItemDetails"]
                    ):
                        timestamp = workshop_data["WorkshopItemDetails"][mod_id].get(
                            "timeupdated"
                        )
                        if timestamp:
                            try:
                                return int(timestamp)
                            except (ValueError, TypeError):
                                ...
        except (OSError, ValueError) as e:
            logger.debug(
                "Could not read ACF file in mod directory %s: %s", mod_path.name, e
            )

        return None

    @classmethod
    def _get_timestamp_from_file_mtime(cls, mod_path: Path) -> int | None:
        """Get timestamp from newest file modification time.

        Args:
            mod_path: Path to mod directory

        Returns:
            Timestamp or None if not found

        """
        try:
            newest_mtime = 0
            for file_path in mod_path.rglob("*"):
                if file_path.is_file():
                    try:
                        file_mtime = int(file_path.stat().st_mtime)
                        if file_mtime > newest_mtime:
                            newest_mtime = file_mtime
                    except (OSError, AttributeError):
                        continue

            if newest_mtime > 0:
                return newest_mtime
        except OSError as e:
            logger.debug("Could not get file mtimes for mod %s: %s", mod_path.name, e)

        return None

    @classmethod
    def _get_timestamp_from_dir_mtime(cls, mod_path: Path, mod_id: str) -> int | None:
        """Get timestamp from directory modification time.

        Args:
            mod_path: Path to mod directory
            mod_id: Mod ID

        Returns:
            Timestamp or None if not found

        """
        try:
            mod_mtime = int(mod_path.stat().st_mtime)
            return mod_mtime
        except OSError as e:
            logger.debug("Could not get directory mtime for mod %s: %s", mod_id, e)

        return None

    @classmethod
    def _get_fallback_timestamp(cls, mod_id: str) -> int:
        """Get fallback timestamp (current time minus offset).

        Args:
            mod_id: Mod ID for logging

        Returns:
            Fallback timestamp

        """
        import time

        # Return current time minus 1 hour to avoid being marked as outdated
        fallback = int(time.time()) - 3600
        logger.debug("Using fallback timestamp for mod %s", mod_id)
        return fallback

    @classmethod
    def invalidate_timestamp_cache(cls, mod_id: str | None = None) -> None:
        """Invalidate the timestamp cache.

        Args:
            mod_id: Specific mod ID to invalidate, or None to clear entire cache

        """
        with cls._timestamp_cache_lock:
            if mod_id:
                if mod_id in cls._timestamp_cache:
                    del cls._timestamp_cache[mod_id]
                    logger.debug("Invalidated timestamp cache for mod %s", mod_id)
            else:
                cls._timestamp_cache.clear()
                logger.debug("Cleared entire timestamp cache")

    def get_sync_status(self) -> dict[str, Any]:
        """Get current sync service status.

        Returns:
            Dictionary with sync status information

        """
        with self._timestamp_cache_lock:
            cache_size = len(self._timestamp_cache)

        return {
            "cache_size": cache_size,
            "game_app_id": self._game_app_id,
        }

    def clear_cache(self) -> None:
        """Clear the timestamp cache."""
        self.invalidate_timestamp_cache()
