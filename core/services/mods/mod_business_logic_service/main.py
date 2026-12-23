"""Mod business logic service main module.

This module provides business logic services for mod operations, including
identifying required mods, validating dependencies, detecting unused mods,
and managing mod cleanup operations.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.interfaces.infrastructure_interfaces import (
    IPreferencesController,
    IServerManagerService,
)
from core.interfaces.mod_interfaces import (
    IACFManager,
    IModBusinessLogicService,
    IModMetadataProvider,
)
from core.interfaces.steam_interfaces import ISteamIntegrationService

if TYPE_CHECKING:
    from core.interfaces.server_interfaces import IFavoritesStore
from core.services.mods.mod_business_logic_service.cache_invalidator import (
    CacheInvalidator,
)
from core.services.mods.mod_business_logic_service.cleanup_section import (
    CleanupSection,
)
from core.services.mods.mod_business_logic_service.validation_section import (
    ValidationSection,
)
from core.types.required_mods_report import RequiredModsReport
from core.utils.cache_events import CacheEvents
from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.game_app_id import get_game_app_id
from core.utils.safe_logging import get_safe_logger

if TYPE_CHECKING:
    from core.services.mods.cache_service import ModCacheService
    from core.services.mods.required_ids_service import ModRequiredIdsService
    from core.services.mods.workshop_mod_display_service import (
        WorkshopModDisplayService,
    )

logger = get_safe_logger(__name__)


class ModBusinessLogicService(IModBusinessLogicService):
    """Service handling business logic for mod operations."""

    _cache_service: ModCacheService

    def __init__(
        self,
        mod_metadata_provider: IModMetadataProvider,
        steam_integration: ISteamIntegrationService,
        server_manager: IServerManagerService,
        preferences_controller: IPreferencesController | None = None,
        workshop_display_service: WorkshopModDisplayService | None = None,
        favorites_store: IFavoritesStore | None = None,
        acf_manager: Any | None = None,
        mod_dependency_resolver: Any | None = None,
        workshop_api_client: Any | None = None,
        mod_list_api_service: Any | None = None,
        server_source_service: Any | None = None,
        a2s_query_service: Any | None = None,
        cache_service: ModCacheService | None = None,
        required_ids_service: ModRequiredIdsService | None = None,
    ) -> None:
        """Initialize the mod business logic service with its dependencies."""
        self.mod_metadata_provider = mod_metadata_provider
        self.steam_integration = steam_integration
        self.server_manager = server_manager
        self.preferences_controller = preferences_controller
        self.workshop_display_service = workshop_display_service
        self._favorites_store = favorites_store
        self._acf_manager = acf_manager
        self._mod_dependency_resolver = mod_dependency_resolver
        self._workshop_api_client = workshop_api_client
        self._game_app_id = get_game_app_id(preferences_controller)

        from core.services.mods.cache_service import ModCacheService
        from core.services.mods.required_ids_service import ModRequiredIdsService

        self._cache_service = (
            cache_service if cache_service is not None else ModCacheService()
        )
        self._required_ids_service = (
            required_ids_service
            if required_ids_service is not None
            else ModRequiredIdsService(
                mod_metadata_provider=mod_metadata_provider,
                steam_integration=steam_integration,
                server_manager=server_manager,
                preferences_controller=preferences_controller,
                cache_service=self._cache_service,
                mod_list_api_service=mod_list_api_service,
                server_source_service=server_source_service,
                a2s_query_service=a2s_query_service,
            )
        )

        CacheEvents.unused_mods_cleaned.connect(self._on_unused_mods_cleaned)
        self._connect_favorite_signals()

        self._validation = ValidationSection(self)
        self._cleanup = CleanupSection(self)
        self._cache_invalidator = CacheInvalidator(self)

    # Favorite signal connection for cache invalidation.
    #
    # ModBusinessLogicService connects to the favorites store signals
    # to invalidate the required-mods cache when favorites change.
    # The connection uses the IFavoritesStore interface (duck-typed via
    # getattr) so that no concrete implementation is imported.
    def _connect_favorite_signals(self) -> None:
        """Connect to favorite change signals for cache invalidation."""
        try:
            favorites_manager = self._favorites_store
            if favorites_manager is None:
                logger.debug(
                    "favorites_store not injected, skipping favorite signal connection"
                )
                return
            signals = getattr(favorites_manager, "signals", None)
            if signals is not None:
                favorite_added = getattr(signals, "favorite_added", None)
                favorite_removed = getattr(signals, "favorite_removed", None)
                if favorite_added is not None:
                    favorite_added.connect(self.invalidate_required_mods_cache)
                if favorite_removed is not None:
                    favorite_removed.connect(self.invalidate_required_mods_cache)
                logger.debug(
                    "Connected to favorite change signals for cache invalidation"
                )
        except EXPECTED_ERRORS as e:
            logger.warning(f"Could not connect to favorite signals: {e}")

    def _on_unused_mods_cleaned(self) -> None:
        """Handle unused mods cleaned event by invalidating cache."""
        logger.info("\U0001f504 Unused mods cleaned - invalidating cache")
        self.invalidate_required_mods_cache()
        # Cleanup physically removes mod folders from disk; the installed-mods
        # cache (60s TTL) must be busted too, otherwise the next "Clean Unused
        # Mods" dialog still lists the just-deleted mods as installed.
        if self.workshop_display_service is not None:
            self.workshop_display_service.invalidate_installed_mods_cache()

    async def get_installed_mod_ids(self) -> set[str]:
        """Find all installed mod IDs from the Steam workshop directory."""
        if self.workshop_display_service is not None:
            logger.info("Using Steam Workshop logic for mod listing")
            result = (
                await self.workshop_display_service.get_installed_mods_workshop_logic()
            )
            logger.debug(f"Installed mods found: {len(result)} mods")
            return result
        else:
            logger.warning("WorkshopModDisplayService not available for mod listing.")
            return set()

    async def get_all_favorite_servers_with_details(self) -> list[dict[str, Any]]:
        """Get all favorite servers with their details."""
        return await self._required_ids_service._get_all_favorite_servers_with_details()

    async def get_required_mod_ids(self) -> set[str]:
        """Get mod IDs required by saved servers."""
        return await self._required_ids_service.get_required_mod_ids()

    async def get_required_mods_report(self) -> RequiredModsReport:
        """Get required mod IDs and the unresolved favorite servers.

        Returns:
            RequiredModsReport with the aggregated IDs and the servers whose
            mod list could not be determined.
        """
        return await self._required_ids_service.get_required_mods_report()

    @property
    def _required_mods_cache(self) -> set[str] | None:
        """Return the cache-backed set of required mod IDs."""
        return self._cache_service.get_required_mods_cache()

    @_required_mods_cache.setter
    def _required_mods_cache(self, value: set[str] | None) -> None:
        """Update the cache-backed required mods set, or clear it when None."""
        if value is None:
            self._cache_service.invalidate_required_mods_cache()
        else:
            self._cache_service.set_required_mods_cache(value)

    async def is_mod_required_by_favorites(self, mod_id: str) -> bool:
        """Check if a specific mod is required by any favorite servers.

        When the required-mods report is incomplete (a favorite server's
        mod list could not be resolved), the mod cannot be proven unused:
        answer True so callers show the stronger "required" warning
        instead of silently treating it as removable.
        """
        report = await self.get_required_mods_report()
        if not report.is_complete:
            logger.warning(
                "Required mods report incomplete; treating mod %s as required",
                mod_id,
            )
            return True
        return mod_id in report.mod_ids

    async def get_unused_mod_ids(
        self, installed_mod_ids: set[str], required_mod_ids: set[str]
    ) -> set[str]:
        """Calculate unused mod IDs."""
        logger.debug(
            f"Calculating unused mods: installed={len(installed_mod_ids)}, required={len(required_mod_ids)}"
        )

        unused_mod_ids = installed_mod_ids - required_mod_ids

        logger.info(
            f"Unused mods calculation: {len(installed_mod_ids)} installed - "
            f"{len(required_mod_ids)} required = {len(unused_mod_ids)} unused"
        )

        if unused_mod_ids:
            logger.info(f"Unused mod IDs: {sorted(list(unused_mod_ids))}")
        else:
            logger.info(
                "No unused mods found - all installed mods are required by favorite servers"
            )
            if installed_mod_ids and required_mod_ids:
                common_mods = installed_mod_ids.intersection(required_mod_ids)
                logger.info(
                    f"Common mods between installed and required: {len(common_mods)}"
                )
                if len(common_mods) == len(installed_mod_ids):
                    logger.info(
                        "All installed mods are required - no unused mods possible"
                    )

        return unused_mod_ids

    async def validate_mod_selection(self, mod_ids: list[str]) -> bool:
        """Validate that mods can be operated on."""
        return bool(mod_ids)

    def invalidate_required_mods_cache(self) -> None:
        """Invalidate the required mods cache when favorites change."""
        self._cache_invalidator.invalidate_required_mods_cache()

    def set_required_ids_context(self, ctx: Any) -> None:
        """No-op: services are now injected at construction time."""
        logger.debug("Required IDs service context set.")

    async def _cleanup_mod_folders(
        self,
        mod_ids: set[str],
        acf_manager: Any,
        results: dict[str, Any],
    ) -> dict[str, Any]:
        """Clean up mod folders from disk."""
        return await self._cleanup.cleanup_mod_folders(mod_ids, acf_manager, results)

    async def _cleanup_orphan_folders(
        self, installed_mod_ids: set[str]
    ) -> dict[str, Any]:
        """Clean up orphan mod folders not tracked in ACF or dependencies."""
        return await self._cleanup.cleanup_orphan_folders(installed_mod_ids)

    def _calculate_folder_size(self, folder_path: Path) -> int:
        """Calculate the total size of a folder in bytes."""
        return self._cleanup.calculate_folder_size(folder_path)

    async def cleanup_unused_mods(
        self,
        acf_manager: IACFManager | None = None,
        unused_mod_ids: set[str] | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        """Automatically clean up unused mods.

        Args:
            acf_manager: Optional ACFManager instance.
            unused_mod_ids: Optional pre-computed set of unused mod IDs.
                When provided, the cleanup skips the redundant
                installed/required re-fetch.
            progress_callback: Optional callback invoked as (done, total)
                while mods are unsubscribed from Steam.

        Returns:
            Cleanup results dictionary.

        """
        return await self._cleanup.cleanup_unused_mods(
            acf_manager, unused_mod_ids, progress_callback
        )

    async def check_disk_space(
        self, required_space_bytes: int, path: Path | None = None
    ) -> dict[str, Any]:
        """Check if there's enough disk space available for mod operations."""
        results: dict[str, Any] = {
            "has_sufficient_space": False,
            "free_space_bytes": 0,
            "required_space_bytes": required_space_bytes,
            "free_space_gb": 0.0,
            "required_space_gb": 0.0,
            "path": str(path) if path else "Unknown",
        }

        try:
            if path is None:
                path = await self._resolve_disk_space_probe()
                if path is None:
                    logger.warning("Could not find Steam path for disk space check")
                    return results

            results["path"] = str(path)

            if path.exists():
                usage = shutil.disk_usage(path)
                free_space = usage.free
            else:
                parent_path = path.parent
                if parent_path.exists():
                    usage = shutil.disk_usage(parent_path)
                    free_space = usage.free
                else:
                    logger.warning(f"Path does not exist: {path}")
                    return results

            results["free_space_bytes"] = free_space
            results["free_space_gb"] = free_space / (1024**3)
            results["required_space_gb"] = required_space_bytes / (1024**3)
            results["has_sufficient_space"] = free_space >= required_space_bytes

            if results["has_sufficient_space"]:
                logger.info(
                    f"\u2705 Sufficient disk space available: "
                    f"{results['free_space_gb']:.2f} GB free, "
                    f"{results['required_space_gb']:.2f} GB required"
                )
            else:
                logger.warning(
                    f"\u26a0\ufe0f Insufficient disk space: "
                    f"{results['free_space_gb']:.2f} GB free, "
                    f"{results['required_space_gb']:.2f} GB required"
                )

        except (OSError, RuntimeError) as e:
            logger.error(f"Error checking disk space: {e}")

        return results

    async def _resolve_disk_space_probe(self) -> Path | None:
        """Return an existing path on the filesystem receiving downloads.

        Steam stores workshop content in the library hosting the game, which
        may live on a different filesystem than the default Steam directory;
        probing the wrong one reports a false lack of space. Mirrors the
        probe selection of ``DownloadPreparationMixin``.
        """
        library_paths = await self.steam_integration.get_steam_library_paths()
        probes = [
            lib / "steamapps" for lib in library_paths if (lib / "steamapps").exists()
        ]
        if probes:
            game_probe = next(
                (
                    lib / "steamapps"
                    for lib in library_paths
                    if (lib / "steamapps" / "common" / "DayZ").exists()
                ),
                None,
            )
            if game_probe is not None:
                return game_probe
            try:
                return max(probes, key=lambda p: shutil.disk_usage(p).free)
            except OSError:
                return probes[0]

        steam_path = await self.steam_integration.find_steam_path()
        if steam_path is None:
            return None
        return steam_path / "steamapps" / "workshop" / "content" / self._game_app_id

    async def estimate_mod_download_size(self, mod_ids: list[str]) -> int | None:
        """Estimate the total download size for a list of mods.

        Returns None when the estimate cannot be computed, for
        example when the mod metadata lookup fails.
        """
        total_size = 0

        try:
            if not mod_ids:
                return 0

            mod_details = await self.mod_metadata_provider.get_workshop_mod_details(
                mod_ids, force_refresh=False
            )

            for mod_id in mod_ids:
                detail = mod_details.get(mod_id)
                if not isinstance(detail, dict):
                    continue
                file_size = detail.get("file_size", 0)

                try:
                    file_size = int(file_size)
                except (ValueError, TypeError):
                    file_size = 0

                if file_size < 0:
                    file_size = file_size & 0xFFFFFFFF

                total_size += file_size

            logger.info(
                f"Estimated download size for {len(mod_ids)} mods: "
                f"{total_size / (1024**2):.2f} MB"
            )

        except (OSError, RuntimeError, ConnectionError) as e:
            logger.error(f"Error estimating download size: {e}")
            return None

        return total_size

    async def _validate_dependency_compatibility(
        self, base_mods: set[str], all_dependencies: set[str]
    ) -> set[str]:
        """Validate dependency compatibility."""
        return await self._validation.validate_dependency_compatibility(
            base_mods, all_dependencies
        )

    @staticmethod
    def _detect_mod_conflicts(
        mod_ids: set[str], mod_metadata: dict[str, dict[str, Any]]
    ) -> dict[str, list[str]]:
        """Detect conflicts between mods."""
        return ValidationSection.detect_mod_conflicts(mod_ids, mod_metadata)
