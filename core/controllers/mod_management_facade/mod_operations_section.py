"""Mod operations section for ModManagementFacade.

This module owns mod lifecycle operations: subscribe, unsubscribe,
delete, update, and repair.
"""

from __future__ import annotations

import asyncio
import shutil
from typing import TYPE_CHECKING

from core.i18n import _
from core.interfaces.mod_interfaces import (
    ModBatchProgressCallback,
    ModDownloadProgressCallback,
)
from core.types.mod_operation_result import ModOperationResult
from core.types.mod_progress import ModDownloadPhase, ModProgress
from core.utils.cancellation import CancellationToken
from core.utils.safe_logging import get_safe_logger

if TYPE_CHECKING:
    from core.controllers.mod_management_facade.main import ModManagementFacade

logger = get_safe_logger(__name__)


class ModOperationsSection:
    """Mod lifecycle operations: subscribe, unsubscribe, delete, update, repair."""

    def __init__(self, parent: ModManagementFacade) -> None:
        """Initialize the mod operations section.

        Args:
            parent: The owning ModManagementFacade.

        """
        self.parent = parent

    async def subscribe_to_mod(
        self,
        mod_id: str,
        progress_callback: ModDownloadProgressCallback | None = None,
    ) -> bool:
        """Subscribe to and download a mod.

        Args:
            mod_id: Workshop mod ID
            progress_callback: Optional callback for per-mod download progress.

        Returns:
            True if subscription succeeded, False otherwise

        """
        parent = self.parent
        try:
            if not await parent._validation._validate_mod_id_async(mod_id):
                return False

            if parent._steam_integration is None:
                logger.error("Steam integration not available")
                return False

            steam_library_paths = (
                await parent._steam_integration.get_steam_library_paths()
            )
            workshop_base_path = (
                await parent._steam_integration.find_workshop_base_path(
                    steam_library_paths
                )
            )
            if not workshop_base_path:
                logger.error("Could not find workshop base path")
                return False

            # An installed but outdated mod must be forced through
            # re-download: without outdated_mods the coordinator treats it
            # as already present and never updates it nor its timestamp.
            outdated_mods: list[str] | None = None
            installed_mod_ids = await parent._mod_business_logic.get_installed_mod_ids()
            if mod_id in installed_mod_ids:
                mod_details = (
                    await parent._mod_metadata_provider.get_workshop_mod_details(
                        [mod_id], force_refresh=True
                    )
                )
                await parent._ensure_workshop_display_service()
                assert parent.workshop_display_service is not None
                mods_needing_update = (
                    await parent.workshop_display_service.get_mods_needing_update(
                        installed_mod_ids, mod_details
                    )
                )
                if mod_id in mods_needing_update:
                    outdated_mods = [mod_id]
                    logger.info(
                        "Mod %s is installed but outdated; forcing re-download",
                        mod_id,
                    )

            downloaded = await parent._mod_downloader.download_mods(
                mod_ids=[mod_id],
                outdated_mods=outdated_mods,
                mod_progress_callback=progress_callback,
            )

            downloaded = downloaded or []

            if downloaded:
                parent._cache_section.invalidate_mod_caches(mod_ids=downloaded)

            return len(downloaded) > 0

        except (OSError, RuntimeError, ConnectionError, AttributeError, TypeError):
            return False

    def unsubscribe_from_mods(
        self,
        mod_ids: list[str],
        progress_callback: ModBatchProgressCallback | None = None,
    ) -> bool:
        """Request unsubscription from multiple mods.

        Args:
            mod_ids: List of mod IDs to unsubscribe from
            progress_callback: Optional callback invoked with
                (current_index, total_mods, current_mod_id)

        Returns:
            True if all unsubscriptions succeeded, False otherwise

        """
        parent = self.parent
        try:
            for mod_id in mod_ids:
                if not parent._validation._validate_mod_id_sync(mod_id):
                    return False

            parent._mod_file_system.unsubscribe_from_mods(mod_ids, progress_callback)
            parent._cache_section.invalidate_mod_caches(mod_ids=mod_ids)
            return True

        except OSError as e:
            logger.error(f"Failed to unsubscribe from mods: {e}")
            return False

    async def delete_mod_folder(self, mod_id: str) -> tuple[bool, bool]:
        """Permanently delete a mod's folder from disk and ACF entry.

        Args:
            mod_id: Workshop mod ID

        Returns:
            Tuple of (remove_ok, folder_deleted):
            - remove_ok: True if ACF entry was removed, False otherwise
            - folder_deleted: True if mod folder was deleted, False otherwise

        """
        parent = self.parent
        from core.utils.game_app_id import get_game_app_id

        try:
            logger.info(f"Attempting to delete mod folder for mod_id: {mod_id}")

            if not await parent._validation._validate_mod_id_async(mod_id):
                logger.warning(f"Mod ID validation failed for {mod_id}")
                return False, False

            if parent._steam_integration is None:
                logger.warning("Steam integration not available")
                return False, False

            library_paths = await parent._steam_integration.get_steam_library_paths()
            if not library_paths:
                logger.warning("No Steam library paths found")
                return False, False

            app_id = get_game_app_id(parent._preferences_controller)
            found = False
            failed = False
            for library_path in library_paths:
                workshop_base = (
                    library_path / "steamapps" / "workshop" / "content" / app_id
                )
                workshop_content_path = (workshop_base / mod_id).resolve()

                base_resolved = workshop_base.resolve()
                if (
                    not workshop_content_path.is_relative_to(base_resolved)
                    or workshop_content_path == base_resolved
                ):
                    logger.warning(
                        f"Blocked attempt to delete path outside workshop: {workshop_content_path}"
                    )
                    continue

                if not (
                    workshop_content_path.exists() and workshop_content_path.is_dir()
                ):
                    continue
                found = True

                deleted = False
                for attempt in range(3):
                    try:
                        shutil.rmtree(workshop_content_path)
                        logger.info(
                            f"Successfully deleted mod folder: {mod_id} "
                            f"in {library_path}"
                        )
                        deleted = True
                        break
                    except (
                        AttributeError,
                        RuntimeError,
                        OSError,
                        ValueError,
                        TypeError,
                    ) as e:
                        logger.warning(
                            f"Deletion attempt {attempt + 1} failed for {mod_id}: {e}"
                        )
                        if attempt < 2:
                            await asyncio.sleep(1)
                if not deleted:
                    failed = True
                    logger.error(
                        f"Failed to delete mod folder after 3 attempts: {mod_id} "
                        f"in {library_path}"
                    )

            if failed:
                return False, False
            if not found:
                # The folder may already be gone; the ACF entry is
                # still removed so disk and ACF converge.
                logger.warning(
                    f"Mod folder not found in any library for mod_id: {mod_id}"
                )

            remove_ok = False
            if parent._acf_manager:
                # remove_mods_from_acf_only is synchronous and
                # waits on the AsyncRuntime: calling it inline
                # would block this very event loop and time out.
                remove_ok = await asyncio.to_thread(
                    parent._acf_manager.remove_mods_from_acf_only,
                    [mod_id],
                )
                logger.info(f"Removed mod {mod_id} from ACF file: {remove_ok}")

            parent._cache_section.invalidate_mod_caches(mod_ids=[mod_id])
            return remove_ok, found

        except (OSError, RuntimeError, AttributeError):
            return False, False

    async def update_all_required_mods(
        self,
        progress_callback: ModDownloadProgressCallback | None = None,
    ) -> tuple[int, int]:
        """Update all mods required by favorite servers.

        Args:
            progress_callback: Optional callback for per-mod download progress.

        Returns:
            Tuple of (success_count, fail_count). Returns (-1, 0) if disk space insufficient.

        """
        parent = self.parent
        try:
            required_mod_ids = await parent._mod_business_logic.get_required_mod_ids()
            if not required_mod_ids:
                return 0, 0

            # The required IDs come as a set: sort them so the sequential
            # download follows a deterministic order.
            ordered_required_mod_ids = sorted(required_mod_ids)

            installed_mod_ids = await parent._mod_business_logic.get_installed_mod_ids()

            mod_details = await parent._mod_metadata_provider.get_workshop_mod_details(
                ordered_required_mod_ids, force_refresh=True
            )

            await parent._ensure_workshop_display_service()
            assert parent.workshop_display_service is not None

            mods_needing_update = (
                await parent.workshop_display_service.get_mods_needing_update(
                    installed_mod_ids, mod_details
                )
            )

            outdated_mod_ids = set(mods_needing_update)
            mods_to_download = [
                mod_id
                for mod_id in ordered_required_mod_ids
                if mod_id not in installed_mod_ids or mod_id in outdated_mod_ids
            ]
            if not mods_to_download:
                logger.info("All required mods are installed and up-to-date.")
                return 0, 0

            estimated_size = (
                await parent._mod_business_logic.estimate_mod_download_size(
                    mods_to_download
                )
            )
            if estimated_size is None:
                logger.warning("Could not estimate download size; aborting batch")
                return -1, 0
            disk_check = await parent._mod_business_logic.check_disk_space(
                estimated_size
            )
            if not disk_check.get("has_sufficient_space", False):
                logger.warning(
                    f"Insufficient disk space: {disk_check.get('free_space_gb', 0.0):.2f} GB free, "
                    f"{disk_check.get('required_space_gb', 0.0):.2f} GB required"
                )
                return -1, 0

            if parent._steam_integration is None:
                raise RuntimeError("Steam integration not available")

            steam_library_paths = (
                await parent._steam_integration.get_steam_library_paths()
            )
            workshop_base_path = (
                await parent._steam_integration.find_workshop_base_path(
                    steam_library_paths
                )
            )
            if not workshop_base_path:
                raise RuntimeError("Workshop path not found.")

            successfully_downloaded = await parent._mod_downloader.download_mods(
                mod_ids=mods_to_download,
                outdated_mods=sorted(outdated_mod_ids),
                mod_progress_callback=progress_callback,
            )

            parent._cache_section.invalidate_mod_caches(mod_ids=successfully_downloaded)
            return len(successfully_downloaded), len(mods_to_download) - len(
                successfully_downloaded
            )

        except (OSError, RuntimeError, ValueError) as e:
            logger.error(f"Failed to update required mods: {e}")
            # Same indeterminate-failure sentinel as insufficient disk:
            # (0, 0) would be indistinguishable from "nothing to update".
            return -1, 0

    async def update_server_mods(
        self,
        mod_ids: list[str],
        progress_callback: ModDownloadProgressCallback | None = None,
        cancellation_token: CancellationToken | None = None,
        outdated_mod_ids: set[str] | None = None,
    ) -> ModOperationResult:
        """Update mods for a specific server.

        Args:
            mod_ids: List of mod IDs required by the server
            progress_callback: Optional callback for progress updates.
                Receives a ``ModProgress`` event per update.
            cancellation_token: Optional token to cancel the download operation.
            outdated_mod_ids: Optional set of mod IDs forced to be treated as
                outdated and re-downloaded even when present on disk.

        Returns:
            ModOperationResult. ``error_code=-1`` indicates insufficient disk
            space and that the batch did not run.

        """
        parent = self.parent
        if not mod_ids:
            return ModOperationResult()

        installed_mod_ids = await parent._mod_business_logic.get_installed_mod_ids()

        mod_details = await parent._mod_metadata_provider.get_workshop_mod_details(
            mod_ids, force_refresh=True
        )

        await parent._ensure_workshop_display_service()
        assert parent.workshop_display_service is not None

        mods_needing_update = (
            await parent.workshop_display_service.get_mods_needing_update(
                installed_mod_ids, mod_details
            )
        )

        if outdated_mod_ids is None:
            outdated_mod_ids = set(mods_needing_update)
        else:
            outdated_mod_ids = set(outdated_mod_ids)
        # Keep the order of the requested mods: the download is sequential and
        # the user expects the mods to be installed in their displayed order.
        mods_to_download = list(
            dict.fromkeys(
                mod_id
                for mod_id in mod_ids
                if mod_id not in installed_mod_ids or mod_id in outdated_mod_ids
            )
        )
        if not mods_to_download:
            logger.info("All server mods are installed and up-to-date.")
            return ModOperationResult()

        estimated_size = await parent._mod_business_logic.estimate_mod_download_size(
            mods_to_download
        )
        if estimated_size is None:
            logger.warning("Could not estimate download size; aborting batch")
            return ModOperationResult(error_code=-1)
        disk_check = await parent._mod_business_logic.check_disk_space(estimated_size)
        if not disk_check.get("has_sufficient_space", False):
            logger.warning(
                f"Insufficient disk space: {disk_check.get('free_space_gb', 0.0):.2f} GB free, "
                f"{disk_check.get('required_space_gb', 0.0):.2f} GB required"
            )
            return ModOperationResult(error_code=-1)

        if parent._steam_integration is None:
            raise RuntimeError("Steam integration not available")

        steam_library_paths = await parent._steam_integration.get_steam_library_paths()
        workshop_base_path = await parent._steam_integration.find_workshop_base_path(
            steam_library_paths
        )
        if not workshop_base_path:
            raise RuntimeError("Workshop path not found.")

        successfully_downloaded = await parent._mod_downloader.download_mods(
            mod_ids=mods_to_download,
            mod_progress_callback=progress_callback,
            cancellation_token=cancellation_token,
            outdated_mods=sorted(outdated_mod_ids),
        )

        parent._cache_section.invalidate_mod_caches(mod_ids=successfully_downloaded)
        succeeded_set = set(successfully_downloaded)
        attempted_set = set(mods_to_download)
        return ModOperationResult(
            success_count=len(succeeded_set),
            fail_count=len(attempted_set - succeeded_set),
            succeeded_ids=frozenset(succeeded_set),
        )

    async def repair_server_mods(
        self,
        mod_ids: list[str],
        progress_callback: ModDownloadProgressCallback | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> ModOperationResult:
        """Repair mods by deleting local files and ACF entries, then re-downloading.

        Args:
            mod_ids: List of workshop mod IDs to repair
            progress_callback: Optional callback for download progress updates.
            cancellation_token: Optional token to cancel the download operation.

        Returns:
            ModOperationResult. ``error_code=-1`` indicates insufficient disk
            space and that the batch did not run.

        """
        parent = self.parent
        if not mod_ids:
            return ModOperationResult()

        logger.info(f"Repairing {len(mod_ids)} mod(s): {mod_ids}")

        # Check disk space before deleting anything: the download phase
        # would refuse the batch on insufficient space, but the local files
        # and ACF entries would already be gone.
        estimated_size = await parent._mod_business_logic.estimate_mod_download_size(
            mod_ids
        )
        if estimated_size is None:
            logger.warning("Could not estimate download size; aborting batch")
            return ModOperationResult(error_code=-1)
        disk_check = await parent._mod_business_logic.check_disk_space(estimated_size)
        if not disk_check.get("has_sufficient_space", False):
            logger.warning(
                f"Insufficient disk space for repair: "
                f"{disk_check.get('free_space_gb', 0.0):.2f} GB free, "
                f"{disk_check.get('required_space_gb', 0.0):.2f} GB required"
            )
            return ModOperationResult(error_code=-1)

        for mod_id in mod_ids:
            if progress_callback is not None:
                try:
                    progress_callback(
                        ModProgress(
                            mod_id=mod_id,
                            phase=ModDownloadPhase.PREPARING,
                            percent=0,
                            message=_("Deleting local files"),
                        )
                    )
                except (RuntimeError, TypeError, ValueError) as e:
                    logger.debug(f"progress_callback failed for {mod_id}: {e}")
            _remove_ok, deleted = await parent.delete_mod_folder(mod_id)
            if not deleted:
                logger.warning(
                    f"Could not delete mod {mod_id} during repair; "
                    "re-download is only attempted for outdated mods"
                )
                if progress_callback is not None:
                    try:
                        progress_callback(
                            ModProgress(
                                mod_id=mod_id,
                                phase=ModDownloadPhase.PREPARING,
                                percent=0,
                                message=_("Delete failed"),
                            )
                        )
                    except (RuntimeError, TypeError, ValueError) as e:
                        logger.debug(f"progress_callback failed for {mod_id}: {e}")

        parent._cache_section.invalidate_mod_caches(mod_ids=mod_ids)
        # Force re-download of every repaired mod even when its on-disk
        # copy survived deletion (partial failure) or still looks current.
        return await parent._update_server_mods_internal(
            mod_ids, progress_callback, cancellation_token, set(mod_ids)
        )
