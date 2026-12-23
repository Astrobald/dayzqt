"""Controller for managing DayZ workshop mods (download, install, validate).

This module provides business logic for mod management operations including
downloading, installing, validating, and cleaning workshop mods. It coordinates
between the UI and the mod management facade.

Classes:
    ModManagementController: Implementation of IModManagementController.
"""

from collections.abc import Callable
from typing import Any

from core.controllers.mod_management_facade.main import IModManagementFacade
from core.i18n import _
from core.interfaces.mod_interfaces import (
    ModBatchProgressCallback,
    ModDownloadProgressCallback,
)
from core.interfaces.mod_management_interface import IModManagementController
from core.types.mod_operation_result import ModOperationResult
from core.utils.callback_signal import CallbackSignal, Marshal
from core.utils.cancellation import CancellationToken
from core.utils.error_handler import handle_mod_errors
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class ModManagementControllerSignals:
    """Callback signals for ModManagementController.

    Attributes:
        error_occurred: Emitted when a mod operation fails.
    """

    def __init__(self, marshal: Marshal | None = None) -> None:
        """Initialize the controller signals."""
        self.error_occurred = CallbackSignal("error_occurred", marshal)


class ModManagementController(IModManagementController):
    """Controller handling business logic for mod management UI.

    Refactored to use the ModManagementFacade, significantly reducing complexity
    and coupling. The controller now delegates all mod operations to the facade,
    focusing solely on UI coordination and error handling.

    Attributes:
        facade: The mod management facade that coordinates all services.
        signals: Qt signals for UI coordination.

    """

    def __init__(
        self,
        facade: IModManagementFacade,
        signal_marshal: Marshal | None = None,
    ):
        """Initialize controller with mod management facade.

        Args:
            facade: ModManagementFacade instance that coordinates all mod services.
            signal_marshal: Optional callable marshaling event delivery
                onto another thread (the GUI composition root passes the
                Qt main-thread hop); ``None`` delivers synchronously.

        """
        self.facade = facade
        self._signals = ModManagementControllerSignals(signal_marshal)

    @property
    def signals(self) -> ModManagementControllerSignals:
        """Return the controller's signal object."""
        return self._signals

    async def get_installed_mods_fast(self) -> set[str]:
        """Quickly get a set of installed mod IDs without heavy processing.

        This method is optimized for speed and should not perform network requests.

        Returns:
            Set of installed mod IDs.

        """
        return await self.facade.get_installed_mods()

    def invalidate_cache(self, domain: str | None = None) -> None:
        """Invalidate mod-related caches.

        Args:
            domain: Optional cache domain to invalidate. ``None``
                invalidates all mod-related caches.

        """
        self.facade.invalidate_cache(domain)

    @handle_mod_errors(default_return=(set(), set(), set(), {}))
    async def populate_mod_list(
        self, force_refresh: bool = False
    ) -> tuple[set[str], set[str], set[str], dict[str, str]]:
        """Get installed, required, and unused mod IDs, plus status metadata.

        Args:
            force_refresh: Whether to force refresh the cache.

        Returns:
            Tuple of (installed_mod_ids, required_mod_ids, unused_mod_ids, status_map).

        """
        if force_refresh:
            self.facade.invalidate_cache()

        installed_mod_ids = await self.facade.get_installed_mods()

        required_mod_ids = await self.facade.get_required_mods()

        if not required_mod_ids and installed_mod_ids and not force_refresh:
            logger.info(
                "Required mods cache appears empty but installed mods exist. "
                "Forcing refresh to populate cache."
            )
            self.facade.invalidate_cache()
            required_mod_ids = await self.facade.get_required_mods()

        unused_mod_ids = await self.facade.get_unused_mods()

        status_map: dict[str, str] = {}
        for mod_id in installed_mod_ids:
            if mod_id in required_mod_ids:
                status_map[mod_id] = "required"
            else:
                status_map[mod_id] = "unused"

        mod_details = await self.facade.get_mod_details(
            list(installed_mod_ids), force_refresh=force_refresh
        )

        for mod_id in installed_mod_ids:
            is_found = False
            if mod_id in mod_details:
                details = mod_details[mod_id]
                if details and details.get("title"):
                    is_found = True

            if not is_found:
                if mod_id in required_mod_ids:
                    status_map[mod_id] = "relic"
                else:
                    status_map[mod_id] = "ghost"

        return installed_mod_ids, required_mod_ids, unused_mod_ids, status_map

    @handle_mod_errors(default_return=False)
    async def clean_unused_mods(self, unused_mod_ids: set[str]) -> bool:
        """Clean unused mods and return success status.

        Args:
            unused_mod_ids: Set of mod IDs to clean.

        Returns:
            True if cleaning succeeded, False otherwise.

        """
        if not unused_mod_ids:
            return True

        return await self.facade.clean_unused_mods(unused_mod_ids)

    async def cleanup_unused_mods(
        self,
        acf_manager: Any = None,
        unused_mod_ids: set[str] | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        """Clean unused mods (not required by favorites).

        Args:
            acf_manager: Optional ACFManager instance for cleanup operations.
            unused_mod_ids: Optional pre-computed set of unused mod IDs. When
                provided, the cleanup skips the redundant installed/required
                re-fetch.
            progress_callback: Optional callback invoked as (done, total)
                while mods are unsubscribed from Steam.

        Returns:
            Dictionary with results of the operation.

        """
        try:
            return await self.facade.cleanup_unused_mods(
                acf_manager, unused_mod_ids, progress_callback
            )
        except (OSError, RuntimeError, ValueError) as e:
            logger.error("Failed to clean unused mods: %s", e)
            return {
                "total_cleaned": 0,
                "cleaned_mods": [],
                "failed_deletions": [],
                "error": str(e),
            }

    def unsubscribe_from_mods(
        self,
        mod_ids: list[str],
        progress_callback: ModBatchProgressCallback | None = None,
    ) -> bool:
        """Request unsubscription from specified mods.

        Args:
            mod_ids: List of mod IDs to unsubscribe from.
            progress_callback: Optional callback for progress updates.

        Returns:
            True if unsubscription was requested successfully, False otherwise.

        """
        if not self.validate_mod_operation(mod_ids):
            return False

        try:
            return self.facade.unsubscribe_from_mods(mod_ids, progress_callback)
        except ValueError as e:
            logger.error("Invalid data during unsubscription: %s", e)
            self._signals.error_occurred.emit(
                _("Error"),
                _("Failed to request unsubscription (invalid data): {}").format(e),
            )
            return False

    def validate_mod_operation(self, mod_ids: list[str]) -> bool:
        """Validate that steam is running and mod IDs are valid.

        Args:
            mod_ids: List of mod IDs to validate.

        Returns:
            True if validation passed, False otherwise.

        """
        return self.facade.validate_mod_operation(mod_ids)

    async def get_mod_name(
        self, mod_id: str, api_details: dict[str, Any] | None = None
    ) -> str:
        """Get mod name from API details or local files.

        Args:
            mod_id: Mod ID to get name for.
            api_details: Optional API details dictionary.

        Returns:
            Mod name as string.

        """
        if api_details and "title" in api_details:
            title = api_details["title"]
            if isinstance(title, str):
                return title
        return await self.facade.get_mod_name(mod_id)

    def open_workshop_page(self, mod_id: str) -> bool:
        """Open workshop page for mod in Steam client.

        Args:
            mod_id: Mod ID to open.

        Returns:
            True if successful, False otherwise.

        """
        return self.facade.open_workshop_page(mod_id)

    async def load_mod_details(self, mod_id: str) -> dict[str, Any] | None:
        """Load mod details from API.

        Args:
            mod_id: Mod ID to load details for.

        Returns:
            Mod details dictionary if found, None otherwise.

        """
        try:
            mod_details = await self.facade.get_mod_details(
                [mod_id], force_refresh=False
            )
            if mod_details and mod_id in mod_details:
                mod_detail = mod_details[mod_id]
                return mod_detail
        except (OSError, RuntimeError, ConnectionError) as e:
            logger.error("Failed to load mod details for %s: %s", mod_id, e)
        return None

    async def load_mod_details_batch(
        self, mod_ids: list[str], force_refresh: bool = False
    ) -> dict[str, dict[str, Any]]:
        """Load mod details for multiple mods from API.

        Args:
            mod_ids: List of mod IDs to load.
            force_refresh: Whether to force refresh from API.

        Returns:
            Dictionary mapping mod IDs to their details.

        """
        try:
            mod_details = await self.facade.get_mod_details(
                mod_ids, force_refresh=force_refresh
            )
            if mod_details:
                return mod_details
        except (OSError, RuntimeError, ConnectionError) as e:
            logger.error("Failed to load mod details for batch %s: %s", mod_ids, e)
        return {}

    def load_mod_details_batch_sync(
        self, mod_ids: list[str], force_refresh: bool = False
    ) -> dict[str, dict[str, Any]]:
        """Wrap load_mod_details_batch for synchronous callers.

        Args:
            mod_ids: List of mod IDs to load.
            force_refresh: Whether to force refresh from API.

        Returns:
            Dictionary mapping mod IDs to their details.

        """
        import asyncio

        try:
            return asyncio.run(self.load_mod_details_batch(mod_ids, force_refresh))
        except (Exception, asyncio.CancelledError) as e:
            logger.error(f"load_mod_details_batch_sync failed: {e}")
            return {}

    async def subscribe_to_mod(self, mod_id: str) -> bool:
        """Subscribe to a mod.

        Args:
            mod_id: Mod ID to subscribe to.

        Returns:
            True if subscription succeeded, False otherwise.

        """
        return await self.facade.subscribe_to_mod(mod_id)

    def unsubscribe_from_mod(self, mod_id: str) -> None:
        """Request unsubscription from a mod with validation.

        Args:
            mod_id: Mod ID to unsubscribe from.

        """
        if not self.facade.validate_mod_operation([mod_id]):
            return

        try:
            self.facade.unsubscribe_from_mods([mod_id])
        except (OSError, RuntimeError, ValueError) as e:
            logger.error("Failed to request unsubscription from mod %s: %s", mod_id, e)
            self._signals.error_occurred.emit(
                _("Error"),
                _("Failed to request unsubscription: {}").format(e),
            )

    async def delete_mod_folder(self, mod_id: str) -> tuple[bool, bool]:
        """Delete a mod folder with security validation.

        Args:
            mod_id: Mod ID to delete.

        Returns:
            Tuple of (remove_ok, folder_deleted).

        """
        return await self.facade.delete_mod_folder(mod_id)

    @handle_mod_errors(default_return=(0, 0))
    async def update_required_mods(self) -> tuple[int, int]:
        """Find and update all mods required by favorite servers.

        Returns:
            Tuple of (success_count, fail_count). ``success_count`` is
            the facade's indeterminate-failure sentinel (-1) when the
            update could not run (insufficient disk space, or an
            aborted update after an error).

        """
        return await self.facade.update_all_required_mods()

    @handle_mod_errors(default_return=ModOperationResult())
    async def update_server_mods(
        self,
        mod_ids: list[str],
        progress_callback: ModDownloadProgressCallback | None = None,
        cancellation_token: CancellationToken | None = None,
        outdated_mod_ids: set[str] | None = None,
    ) -> ModOperationResult:
        """Update mods for a specific server.

        Args:
            mod_ids: List of mod IDs to update.
            progress_callback: Optional callback receiving a
                :class:`~core.types.mod_progress.ModProgress` event per
                mod and cycle.
            cancellation_token: Optional token to cancel the download operation.
            outdated_mod_ids: Optional set of mod IDs forced to be treated as
                outdated and re-downloaded even when present on disk.

        Returns:
            ModOperationResult. ``error_code=-1`` indicates insufficient disk
            space and that the batch did not run.

        """
        return await self.facade.update_server_mods(
            mod_ids, progress_callback, cancellation_token, outdated_mod_ids
        )

    @handle_mod_errors(default_return=ModOperationResult())
    async def repair_server_mods(
        self,
        mod_ids: list[str],
        progress_callback: ModDownloadProgressCallback | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> ModOperationResult:
        """Repair mods by deleting local files and ACF entries, then re-downloading.

        Args:
            mod_ids: List of mod IDs to repair.
            progress_callback: Optional callback receiving a
                :class:`~core.types.mod_progress.ModProgress` event per
                mod and cycle.
            cancellation_token: Optional token to cancel the download operation.

        Returns:
            ModOperationResult. ``error_code=-1`` indicates insufficient disk
            space and that the batch did not run.

        """
        return await self.facade.repair_server_mods(
            mod_ids, progress_callback, cancellation_token
        )
