"""Mod Management Controller Interface for DayZQt.

This module defines the interface for mod management operations including
downloading, installing, validating, and cleaning workshop mods. Following
the Dependency Inversion Principle, this interface allows UI components to
depend on abstractions rather than concrete implementations.

Classes:
    IModManagementController: Interface defining mod management contract.
"""

from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any

from core.interfaces.mod_interfaces import (
    ModBatchProgressCallback,
    ModDownloadProgressCallback,
)
from core.types.mod_operation_result import ModOperationResult
from core.utils.cancellation import CancellationToken
from core.utils.error_handler import handle_mod_errors


class IModManagementController(ABC):
    """Unified interface for mod management operations.

    Follows Interface Segregation Principle (ISP) with a single, focused interface.
    """

    @abstractmethod
    async def get_installed_mods_fast(self) -> set[str]:
        """Quickly get a set of installed mod IDs without heavy processing.

        This method is optimized for speed and should not perform network requests.
        Used for fast checks where full mod details are not needed.

        Returns:
            Set of installed mod IDs.

        """
        raise NotImplementedError

    @abstractmethod
    def invalidate_cache(self, domain: str | None = None) -> None:
        """Invalidate mod-related caches.

        Args:
            domain: Optional cache domain to invalidate. ``None``
                invalidates all mod-related caches.

        """
        raise NotImplementedError

    @handle_mod_errors(default_return=(set(), set(), set(), {}))
    @abstractmethod
    async def populate_mod_list(
        self, force_refresh: bool = False
    ) -> tuple[set[str], set[str], set[str], dict[str, str]]:
        """Populate and return mod lists with status information.

        Retrieves installed, required, and unused mod IDs along with a status
        map indicating each mod's state (required, unused, ghost, relic).

        Args:
            force_refresh: Whether to force cache refresh and re-fetch data.

        Returns:
            Tuple of (installed_ids, required_ids, unused_ids, status_map).
            Status map contains 'required', 'unused', 'ghost', or 'relic' for each mod.

        """
        raise NotImplementedError

    @abstractmethod
    async def cleanup_unused_mods(
        self,
        acf_manager: Any = None,
        unused_mod_ids: set[str] | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        """Clean up unused mods (not required by favorites).

        Args:
            acf_manager: Optional ACFManager instance for cleanup operations.
            unused_mod_ids: Optional pre-computed set of unused mod IDs.
            progress_callback: Optional callback invoked as (done, total)
                while mods are unsubscribed from Steam.

        Identifies and removes ALL mods that are not required by any favorite servers,
        regardless of their availability on Steam Workshop.

        Args:
            acf_manager: Optional ACFManager instance for cleanup operations.
                If not provided, the implementation's configured manager is used.
            unused_mod_ids: Optional set of mod IDs to clean. If not provided,
                the method will determine unused mods internally.

        Returns:
            Dict with cleanup results:
            - 'cleaned_mods': List of mod IDs that were successfully removed
            - 'failed_deletions': List of mod IDs that couldn't be deleted
            - 'total_cleaned': Total number of mods cleaned

        """
        raise NotImplementedError

    @abstractmethod
    async def clean_unused_mods(self, unused_mod_ids: set[str]) -> bool:
        """Clean unused mods from the workshop.

        Unsubscribes from and removes mods that are not required by any
        favorite servers. Validates mod IDs before proceeding.

        Args:
            unused_mod_ids: Set of mod IDs to clean.

        Returns:
            True if cleaning succeeded, False otherwise.

        """
        raise NotImplementedError

    @abstractmethod
    async def get_mod_name(
        self, mod_id: str, api_details: dict[str, Any] | None = None
    ) -> str:
        """Get the display name for a mod.

        Attempts to retrieve the mod name from API details first, then falls
        back to local file parsing if API details are unavailable.

        Args:
            mod_id: Workshop mod ID.
            api_details: Optional API response details containing mod information.

        Returns:
            Mod display name.

        """
        raise NotImplementedError

    @abstractmethod
    def open_workshop_page(self, mod_id: str) -> bool:
        """Open the Steam Workshop page for a mod in the Steam client.

        Uses the Steam protocol to open the page directly in the Steam client.
        Falls back to the web URL if Steam protocol fails.

        Args:
            mod_id: Workshop mod ID.

        Returns:
            True if the page was opened successfully, False otherwise.

        """
        raise NotImplementedError

    @abstractmethod
    def unsubscribe_from_mods(
        self,
        mod_ids: list[str],
        progress_callback: ModBatchProgressCallback | None = None,
    ) -> bool:
        """Request unsubscription from specified mods.

        Opens Steam unsubscribe URLs for each mod to request unsubscription.
        Validates mod IDs before proceeding and provides progress updates.

        Args:
            mod_ids: List of mod IDs to unsubscribe from.
            progress_callback: Optional callback for progress updates (current, total, message).

        """
        raise NotImplementedError

    @abstractmethod
    def validate_mod_operation(self, mod_ids: list[str]) -> bool:
        """Validate that Steam is running for mod operations.

        Some operations like opening workshop pages require Steam to be running.
        This method checks Steam status before allowing operations to proceed.

        Args:
            mod_ids: List of mod IDs to validate (for future use).

        Returns:
            True if Steam is running and operations can proceed, False otherwise.

        """
        raise NotImplementedError

    @abstractmethod
    async def load_mod_details(self, mod_id: str) -> dict[str, Any] | None:
        """Load detailed information for a single mod from the API.

        Clears the cache for the mod before fetching fresh data from the
        Steam Workshop API.

        Args:
            mod_id: Workshop mod ID.

        Returns:
            Mod details dictionary if successful, None otherwise.

        """
        raise NotImplementedError

    @abstractmethod
    async def load_mod_details_batch(
        self, mod_ids: list[str], force_refresh: bool = False
    ) -> dict[str, dict[str, Any]]:
        """Load mod details for multiple mods from the API.

        Efficiently fetches details for multiple mods in a single batch operation
        to minimize API calls. Caches results for subsequent queries.

        Args:
            mod_ids: List of workshop mod IDs.
            force_refresh: Whether to bypass cache and fetch fresh data.

        Returns:
            Dictionary mapping mod IDs to their detail dictionaries.

        """
        raise NotImplementedError

    @abstractmethod
    def load_mod_details_batch_sync(
        self, mod_ids: list[str], force_refresh: bool = False
    ) -> dict[str, dict[str, Any]]:
        """Wrap load_mod_details_batch for synchronous callers.

        Provides a synchronous interface for use in QThread workers where
        async/await cannot be used directly. Handles event loop management.

        Args:
            mod_ids: List of workshop mod IDs.
            force_refresh: Whether to bypass cache and fetch fresh data.

        Returns:
            Dictionary mapping mod IDs to their detail dictionaries.

        """
        raise NotImplementedError

    @abstractmethod
    async def subscribe_to_mod(self, mod_id: str) -> bool:
        """Subscribe to a workshop mod.

        Validates the mod ID format, then downloads the mod via Steam.
        Invalidates cache after successful download to ensure fresh data.

        Args:
            mod_id: Workshop mod ID to subscribe to.

        Returns:
            True if subscription and download succeeded, False otherwise.

        """
        raise NotImplementedError

    @abstractmethod
    def unsubscribe_from_mod(self, mod_id: str) -> None:
        """Request unsubscription from a single mod.

        Opens the Steam unsubscribe URL for the mod to request unsubscription
        through the Steam client.

        Args:
            mod_id: Workshop mod ID to unsubscribe from.

        """
        raise NotImplementedError

    @abstractmethod
    async def delete_mod_folder(self, mod_id: str) -> tuple[bool, bool]:
        """Delete a mod's folder from the workshop content directory.

        Args:
            mod_id: Workshop mod ID.

        Returns:
            Tuple of (remove_ok, folder_deleted):
            - remove_ok: True if ACF entry was removed, False otherwise
            - folder_deleted: True if mod folder was deleted, False otherwise

        """
        raise NotImplementedError

    @abstractmethod
    async def update_required_mods(self) -> tuple[int, int]:
        """Find and update all mods required by favorite servers.

        Identifies mods that need to be installed or updated based on favorite
        server requirements. Checks disk space before downloading.

        Returns:
            Tuple of (success_count, fail_count). Returns (-1, 0) for disk space error.

        """
        raise NotImplementedError

    @abstractmethod
    async def update_server_mods(
        self,
        mod_ids: list[str],
        progress_callback: ModDownloadProgressCallback | None = None,
        cancellation_token: CancellationToken | None = None,
        outdated_mod_ids: set[str] | None = None,
    ) -> ModOperationResult:
        """Update mods for a specific server.

        Downloads and updates the specified mods for a server. Checks disk space
        before downloading and updates local timestamps after successful downloads.

        Args:
            mod_ids: List of workshop mod IDs required by the server.
            progress_callback: Optional callback for per-mod download progress.
            cancellation_token: Optional token to cancel the download operation.
            outdated_mod_ids: Optional set of mod IDs forced to be treated as
                outdated and re-downloaded even when present on disk.

        Returns:
            ModOperationResult. ``error_code=-1`` indicates insufficient disk
            space and that the batch did not run.

        """
        raise NotImplementedError

    @abstractmethod
    async def repair_server_mods(
        self,
        mod_ids: list[str],
        progress_callback: ModDownloadProgressCallback | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> ModOperationResult:
        """Repair mods by deleting their local files and ACF entries, then re-downloading.

        Used to recover from stale installations that Steam reports as up-to-date
        (e.g. a server rejects the client for a mod version mismatch while the
        launcher shows the mod as current).

        Args:
            mod_ids: List of workshop mod IDs to repair.
            progress_callback: Optional callback for progress updates.
            cancellation_token: Optional token to cancel the download operation.

        Returns:
            ModOperationResult. ``error_code=-1`` indicates insufficient disk
            space and that the batch did not run.

        """
        raise NotImplementedError
