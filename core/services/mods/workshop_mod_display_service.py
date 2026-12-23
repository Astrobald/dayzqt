"""Workshop Mod Display Service Module.

This module provides services for displaying mod information using
Steam Workshop logic. It handles mod listing, checking installation
status, and managing local timestamps for update detection.

Classes:
    WorkshopModDisplayService: Service for displaying mod information using
                                Steam Workshop logic.

Note:
    This service uses a short-lived cache to prevent excessive disk I/O
    when scanning for installed mods.

"""

import threading
import time
from pathlib import Path
from typing import Any

from core.config.default_config import DefaultConfig
from core.interfaces.infrastructure_interfaces import IPreferencesController
from core.interfaces.mod_interfaces import IWorkshopModDisplayService
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.utils.game_app_id import get_game_app_id
from core.utils.safe_logging import get_safe_logger


class WorkshopModDisplayService(IWorkshopModDisplayService):
    """Service for displaying mod information using Steam Workshop logic.

    Replicates the mod listing and checking logic for installed mods,
    handles update detection by comparing local and remote timestamps,
    and manages the workshop_versions.txt cache file.

    Attributes:
        preferences_controller: Optional IPreferencesController for user preferences.
        steam_integration_service: Optional ISteamIntegrationService for Steam operations.
        user_data_dir: Optional Path to user data directory for cache files.
        _installed_mods_cache: Optional cached set of installed mod IDs.
        _installed_mods_cache_time: Timestamp for cache invalidation.
        _cache_ttl: Cache TTL in seconds (60 seconds).

    """

    def __init__(
        self,
        preferences_controller: IPreferencesController | None = None,
        steam_integration_service: ISteamIntegrationService | None = None,
        user_data_dir: Path | None = None,
    ):
        """Initialize the Steam Workshop mod display service.

        Args:
            preferences_controller: Controller for user preferences.
            steam_integration_service: Service for Steam integration.
            user_data_dir: Path to the user data directory for storing cache files.

        """
        self.preferences_controller = preferences_controller
        self._game_app_id = (
            get_game_app_id(preferences_controller)
            if preferences_controller is not None
            else DefaultConfig.GAME_APP_ID
        )
        self.steam_integration_service = steam_integration_service
        self.user_data_dir = user_data_dir
        self.logger = get_safe_logger(__name__)

        # Simple cache for installed mods to prevent disk thrashing.
        # Protected by a lock: the cache/timestamp pair is written from
        # both the sync path (which may run on Qt worker threads) and the
        # async path, so reads must never observe one without the other.
        self._installed_mods_cache_lock = threading.Lock()
        self._installed_mods_cache: set[str] | None = None
        self._installed_mods_cache_time: float = 0
        self._cache_ttl = 60.0  # 60 seconds TTL

        # Initialize workshop_versions.txt on first startup if it doesn't exist
        self._initialize_versions_file()

    def _initialize_versions_file(self) -> None:
        """Initialize workshop_versions.txt file on first startup if it doesn't exist.

        This ensures the file is available for update detection from the start.
        """
        try:
            from core.config.app_config import AppConfig

            versions_file = AppConfig.get_workshop_versions_path()

            if not versions_file.exists():
                versions_file.parent.mkdir(parents=True, exist_ok=True)
                versions_file.touch()
                self.logger.info(
                    f"Initialized empty workshop_versions.txt at {versions_file}"
                )
        except OSError as e:
            self.logger.warning(f"Failed to initialize workshop_versions.txt: {e}")
        except (AttributeError, RuntimeError, ValueError, TypeError) as e:
            self.logger.warning(
                f"Unexpected error initializing workshop_versions.txt: {e}"
            )

    def _cache_get_fresh(self) -> set[str] | None:
        """Atomically return a fresh cached copy, or None.

        Freshness check and read happen under one lock acquisition so
        a concurrent ``invalidate`` can never slip between them.
        """
        with self._installed_mods_cache_lock:
            if (
                self._installed_mods_cache is not None
                and time.time() - self._installed_mods_cache_time < self._cache_ttl
            ):
                return set(self._installed_mods_cache)
            return None

    def _cache_store(self, installed_mods: set[str]) -> None:
        """Atomically store a defensive copy of the cache value + timestamp."""
        with self._installed_mods_cache_lock:
            self._installed_mods_cache = set(installed_mods)
            self._installed_mods_cache_time = time.time()

    async def get_installed_mods_workshop_logic(self) -> set[str]:
        """Get installed and valid mod IDs using Steam Workshop logic.

        A mod is considered installed only if its directory exists and is not empty/invalid.
        This method correctly scans all configured Steam libraries.
        Uses a short-lived cache to prevent excessive disk I/O.
        """
        cached = self._cache_get_fresh()
        if cached is not None:
            return cached

        if not self.steam_integration_service:
            self.logger.warning(
                "Steam integration service not available, cannot scan for installed mods"
            )
            return set()

        # Use the SteamIntegrationService for scanning
        all_installed_mod_ids = (
            await self.steam_integration_service.get_installed_mods()
        )

        # Update cache (atomic cache+timestamp write)
        self._cache_store(all_installed_mod_ids)

        return all_installed_mod_ids

    def invalidate_installed_mods_cache(self) -> None:
        """Force the next installed-mods lookup to rescan the disk.

        Must be called after any operation that adds or removes mod folders
        (delete, repair, download), otherwise the short-lived cache keeps
        returning a stale mod list until its TTL expires.
        """
        with self._installed_mods_cache_lock:
            self._installed_mods_cache = None
            self._installed_mods_cache_time = 0
        # Cascade: the Steam integration service also caches the workshop
        # disk scan (shared by the async path), so it must be invalidated too.
        if self.steam_integration_service is not None:
            self.steam_integration_service.invalidate_installed_mods_cache()

    async def get_mods_needing_update(
        self,
        installed_mods: set[str],
        server_mod_details: dict[str, Any],
    ) -> list[str]:
        """Compare local mod timestamps with remote ones to find outdated mods.

        This method should only be called for mods that are confirmed to be installed.
        """
        if not installed_mods or not server_mod_details:
            return []

        from core.config.app_config import AppConfig

        versions_file = AppConfig.get_workshop_versions_path()
        local_timestamps = self.load_local_timestamps(versions_file)

        needs_update = []

        # This function now correctly operates only on mods that are required by the server
        # AND are also physically installed on disk.
        required_and_installed = installed_mods.intersection(server_mod_details.keys())

        for mod_id in required_and_installed:
            server_detail = server_mod_details[mod_id]
            if not isinstance(server_detail, dict):
                continue
            try:
                remote_timestamp = int(server_detail.get("time_updated") or 0)
                local_timestamp = int(local_timestamps.get(mod_id) or 0)
            except (TypeError, ValueError):
                continue

            if remote_timestamp > local_timestamp:
                if local_timestamp:
                    self.logger.info(
                        f"Mod {mod_id} needs update. Remote: {remote_timestamp}, "
                        f"Local: {local_timestamp}"
                    )
                    needs_update.append(mod_id)
                else:
                    self.logger.info(
                        f"Mod {mod_id} requires timestamp verification. "
                        f"Remote: {remote_timestamp}, Local: Not recorded"
                    )
                    needs_update.append(mod_id)

        return needs_update

    def update_local_timestamps(
        self,
        successfully_updated_mods: list[str],
        all_mod_details: dict[str, Any],
    ) -> None:
        """Update the local timestamp cache ONLY for mods that were successfully updated.

        Args:
            successfully_updated_mods: List of mod IDs that were downloaded/updated.
            all_mod_details: Dictionary with details for all mods, containing fresh remote timestamps.

        """
        if not successfully_updated_mods:
            return

        from core.config.app_config import AppConfig

        versions_file = AppConfig.get_workshop_versions_path()

        try:
            versions_file.parent.mkdir(parents=True, exist_ok=True)

            from core.services.mods.acf.services.file_lock_service import (
                ACFFileLockService,
            )

            file_lock = ACFFileLockService.get_file_lock(versions_file)
            # The whole read-modify-write cycle runs under a single lock
            # hold: loading the timestamps outside the lock would let a
            # concurrent writer's updates be overwritten by this stale copy.
            with file_lock:
                local_timestamps = self._load_local_timestamps_unlocked(versions_file)
                for mod_id in successfully_updated_mods:
                    mod_detail = all_mod_details.get(mod_id)
                    if not isinstance(mod_detail, dict):
                        continue
                    try:
                        remote_timestamp = int(mod_detail.get("time_updated") or 0)
                    except (TypeError, ValueError):
                        continue
                    if remote_timestamp > 0:
                        try:
                            old_local = int(local_timestamps.get(mod_id) or 0)
                        except (TypeError, ValueError):
                            old_local = 0
                        if old_local > 0 and old_local >= remote_timestamp:
                            self.logger.warning(
                                f"Stale timestamp detected for mod {mod_id}: "
                                f"local={old_local}, remote={remote_timestamp} — "
                                f"the mod was downloaded but the local version "
                                f"was already up-to-date or newer"
                            )
                        else:
                            self.logger.info(
                                f"Updating local timestamp for successfully updated mod {mod_id} to {remote_timestamp}"
                            )
                            local_timestamps[mod_id] = remote_timestamp

                with open(versions_file, "w", encoding="utf-8") as f:
                    for mod_id, timestamp in sorted(
                        local_timestamps.items(), key=lambda x: str(x[0])
                    ):
                        f.write(f"{mod_id},{timestamp}\n")

            # Verify that the file was created successfully
            if not versions_file.exists():
                self.logger.error(
                    f"Failed to create versions file {versions_file}, file does not exist after write attempt"
                )
            else:
                self.logger.debug(
                    f"Successfully created/updated versions file {versions_file}"
                )

            # Invalidate installed mods cache to ensure fresh detection after update
            self.invalidate_installed_mods_cache()

        except OSError as e:
            self.logger.warning(f"Error updating versions file {versions_file}: {e}")

    def load_local_timestamps(self, versions_file: Path) -> dict[str, int]:
        """Load local timestamps from workshop_versions.txt cache file."""
        if not versions_file.exists():
            self.logger.info(
                f"Versions file {versions_file} does not exist, will create it on first update"
            )
            return {}

        try:
            from core.services.mods.acf.services.file_lock_service import (
                ACFFileLockService,
            )

            file_lock = ACFFileLockService.get_file_lock(versions_file)
            with file_lock:
                return self._load_local_timestamps_unlocked(versions_file)
        except OSError as e:
            self.logger.warning(f"Error reading versions file {versions_file}: {e}")
            return {}

    def _load_local_timestamps_unlocked(self, versions_file: Path) -> dict[str, int]:
        """Parse the timestamps file; the caller must hold the file lock."""
        timestamps: dict[str, int] = {}
        if not versions_file.exists():
            return timestamps
        try:
            with open(versions_file, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    parts = line.split(",")
                    if len(parts) >= 2:
                        try:
                            mod_id = parts[0]
                            timestamp = int(parts[1])
                            timestamps[mod_id] = timestamp
                        except (ValueError, IndexError):
                            continue
        except OSError as e:
            self.logger.warning(f"Error reading versions file {versions_file}: {e}")
        return timestamps
