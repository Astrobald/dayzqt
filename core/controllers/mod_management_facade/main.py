"""Mod management facade main module.

This module provides the facade interface and implementation for mod
management operations, centralizing orchestration logic.
"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Callable
from concurrent.futures import Future
from typing import Any, cast

from core.async_runtime import async_runtime
from core.controllers.mod_management_facade.cache_section import CacheSection
from core.controllers.mod_management_facade.cleanup_section import CleanupSection
from core.controllers.mod_management_facade.mod_operations_section import (
    ModOperationsSection,
)
from core.controllers.mod_management_facade.validation_section import ValidationSection
from core.controllers.mod_services_context import ModServicesContext
from core.interfaces.mod_interfaces import (
    IModBusinessLogicService,
    IModFileSystem,
    IModMetadataProvider,
    ModBatchProgressCallback,
    ModDownloadProgressCallback,
)
from core.services.mods.local_mod_services import ILocalModParserService
from core.types.mod_operation_result import ModOperationResult
from core.types.required_mods_report import RequiredModsReport
from core.utils.cancellation import CancellationToken
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class IModManagementFacade(ABC):
    """Unified interface for all mod management operations."""

    @abstractmethod
    def get_workshop_api_client(self) -> Any:
        """Return the Workshop API client, or None when unavailable.

        Exposed for callers that need direct access to Workshop queries
        (e.g. the ACF entry removal flow); business operations should go
        through the facade methods instead.
        """
        raise NotImplementedError

    @abstractmethod
    async def get_installed_mods(self) -> set[str]:
        """Get all installed mod IDs."""
        raise NotImplementedError

    @abstractmethod
    async def get_required_mods(self) -> set[str]:
        """Get all mod IDs required by saved servers."""
        raise NotImplementedError

    @abstractmethod
    async def get_required_mods_report(self) -> RequiredModsReport:
        """Get required mod IDs plus the servers that could not be resolved."""
        raise NotImplementedError

    @abstractmethod
    async def get_unused_mods(self) -> set[str]:
        """Get mod IDs that are installed but not required."""
        raise NotImplementedError

    @abstractmethod
    async def get_mod_details(
        self, mod_ids: list[str], force_refresh: bool = False
    ) -> dict[str, dict[str, Any]]:
        """Get details for multiple mods."""
        raise NotImplementedError

    @abstractmethod
    async def get_mod_name(self, mod_id: str) -> str:
        """Get display name for a mod."""
        raise NotImplementedError

    @abstractmethod
    async def subscribe_to_mod(
        self,
        mod_id: str,
        progress_callback: ModDownloadProgressCallback | None = None,
    ) -> bool:
        """Subscribe to and download a mod."""
        raise NotImplementedError

    @abstractmethod
    def unsubscribe_from_mods(
        self,
        mod_ids: list[str],
        progress_callback: ModBatchProgressCallback | None = None,
    ) -> bool:
        """Request unsubscription from multiple mods."""
        raise NotImplementedError

    @abstractmethod
    async def delete_mod_folder(self, mod_id: str) -> tuple[bool, bool]:
        """Permanently delete a mod's folder from the workshop content directory.

        Args:
            mod_id: Workshop mod ID.

        Returns:
            Tuple of (remove_ok, folder_deleted):
            - remove_ok: True if ACF entry was removed, False otherwise
            - folder_deleted: True if mod folder was deleted, False otherwise

        """
        raise NotImplementedError

    @abstractmethod
    async def update_all_required_mods(
        self,
        progress_callback: ModDownloadProgressCallback | None = None,
    ) -> tuple[int, int]:
        """Update all mods required by favorite servers."""
        raise NotImplementedError

    @abstractmethod
    async def update_server_mods(
        self,
        mod_ids: list[str],
        progress_callback: ModDownloadProgressCallback | None = None,
        cancellation_token: CancellationToken | None = None,
        outdated_mod_ids: set[str] | None = None,
    ) -> ModOperationResult:
        """Update mods for a specific server."""
        raise NotImplementedError

    @abstractmethod
    async def repair_server_mods(
        self,
        mod_ids: list[str],
        progress_callback: ModDownloadProgressCallback | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> ModOperationResult:
        """Repair mods by deleting local files and ACF entries, then re-downloading."""
        raise NotImplementedError

    @abstractmethod
    async def clean_unused_mods(self, mod_ids: set[str] | None = None) -> bool:
        """Clean unused mods."""
        raise NotImplementedError

    @abstractmethod
    async def cleanup_unused_mods(
        self,
        acf_manager: Any = None,
        unused_mod_ids: set[str] | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        """Clean up unused mods (not required by favorites)."""
        raise NotImplementedError

    @abstractmethod
    def validate_mod_operation(self, mod_ids: list[str]) -> bool:
        """Validate that mod operations can proceed."""
        raise NotImplementedError

    @abstractmethod
    def open_workshop_page(self, mod_id: str) -> bool:
        """Open the Steam Workshop page for a mod."""
        raise NotImplementedError

    @abstractmethod
    def invalidate_cache(self, domain: str | None = None) -> None:
        """Invalidate mod-related caches."""
        raise NotImplementedError


class ModManagementFacade(IModManagementFacade):
    """Concrete facade implementation that coordinates all mod management services."""

    def __init__(
        self,
        services_context: ModServicesContext | None = None,
        mod_business_logic: IModBusinessLogicService | None = None,
        local_mod_parser: ILocalModParserService | None = None,
        mod_file_system: IModFileSystem | None = None,
        mod_metadata_provider: IModMetadataProvider | None = None,
        **kwargs: Any,
    ):
        """Initialize facade with all required services."""
        self._mod_business_logic: Any
        self._local_mod_parser: Any
        self._mod_file_system: Any
        self._mod_metadata_provider: Any
        self._mod_downloader: Any
        self._steam_integration: Any
        self._external_links: Any
        self._acf_manager: Any
        self.workshop_display_service: Any
        self._servers_cache_service: Any
        self._mods_cache_service: Any
        self._preferences_controller: Any
        self._workshop_api_client: Any

        if services_context is not None:
            self._mod_business_logic = services_context.mod_business_logic
            self._local_mod_parser = services_context.local_mod_parser
            self._mod_file_system = services_context.mod_file_system
            self._mod_metadata_provider = services_context.mod_metadata_provider
            self._mod_downloader = services_context.mod_downloader
            self._steam_integration = services_context.steam_integration
            self._external_links = services_context.external_links
            self._acf_manager = services_context.acf_manager
            self.workshop_display_service = services_context.workshop_display_service
            self._servers_cache_service = services_context.servers_cache_service
            self._mods_cache_service = services_context.mods_cache_service
            self._preferences_controller = services_context.preferences_controller
            self._workshop_api_client = services_context.workshop_api_client
        else:
            self._mod_business_logic = mod_business_logic
            self._local_mod_parser = local_mod_parser
            self._mod_file_system = mod_file_system
            self._mod_metadata_provider = mod_metadata_provider
            self._mod_downloader = kwargs.get("mod_downloader")
            self._steam_integration = kwargs.get("steam_integration")
            self._external_links = kwargs.get("external_links")
            self._acf_manager = kwargs.get("acf_manager")
            self.workshop_display_service = kwargs.get("workshop_display_service")
            self._servers_cache_service = kwargs.get("servers_cache_service")
            self._mods_cache_service = kwargs.get("mods_cache_service")
            self._preferences_controller = kwargs.get("preferences_controller")
            self._workshop_api_client = kwargs.get("workshop_api_client")

        self._operations = ModOperationsSection(self)
        self._cleanup = CleanupSection(self)
        self._validation = ValidationSection(self)
        self._cache_section = CacheSection(self)
        self._ops_lock = asyncio.Lock()

    @property
    def mod_business_logic(self) -> Any:
        """Get the mod business logic service."""
        return self._mod_business_logic

    @property
    def local_mod_parser(self) -> Any:
        """Get the local mod parser service."""
        return self._local_mod_parser

    @property
    def mod_file_system(self) -> Any:
        """Get the mod file system service."""
        return self._mod_file_system

    @property
    def mod_metadata_provider(self) -> Any:
        """Get the mod metadata provider service."""
        return self._mod_metadata_provider

    @property
    def mod_downloader(self) -> Any:
        """Get the mod downloader service."""
        return self._mod_downloader

    @property
    def steam_integration(self) -> Any:
        """Get the Steam integration service."""
        return self._steam_integration

    @property
    def external_links(self) -> Any:
        """Get the external links service."""
        return self._external_links

    @property
    def acf_manager(self) -> Any:
        """Get the ACF manager service."""
        return self._acf_manager

    def get_workshop_api_client(self) -> Any:
        """Return the Workshop API client, or None when unavailable."""
        return self._workshop_api_client

    async def get_installed_mods(self) -> set[str]:
        """Get all installed mod IDs."""
        return cast(set[str], await self._mod_business_logic.get_installed_mod_ids())

    async def get_required_mods(self) -> set[str]:
        """Get all mod IDs required by saved servers."""
        return cast(set[str], await self._mod_business_logic.get_required_mod_ids())

    async def get_required_mods_report(self) -> RequiredModsReport:
        """Get required mod IDs and the servers that could not be resolved.

        Returns:
            RequiredModsReport with the aggregated IDs and the unresolved
            favorite servers. Callers proposing deletions must check
            :attr:`RequiredModsReport.is_complete` first.
        """
        return cast(
            RequiredModsReport,
            await self._mod_business_logic.get_required_mods_report(),
        )

    async def get_unused_mods(self) -> set[str]:
        """Get mod IDs that are installed but not required."""
        installed = await self.get_installed_mods()
        required = await self.get_required_mods()
        return installed - required

    async def get_mod_details(
        self, mod_ids: list[str], force_refresh: bool = False
    ) -> dict[str, dict[str, Any]]:
        """Get details for multiple mods."""
        return cast(
            dict[str, dict[str, Any]],
            await self._mod_metadata_provider.get_workshop_mod_details(
                mod_ids, force_refresh=force_refresh
            ),
        )

    async def get_mod_name(self, mod_id: str) -> str:
        """Get display name for a mod."""
        details = await self.get_mod_details([mod_id])
        if mod_id in details and details[mod_id].get("title"):
            title = details[mod_id]["title"]
            if isinstance(title, str):
                return title
        return cast(str, await self._local_mod_parser.get_local_mod_name(mod_id))

    async def subscribe_to_mod(
        self,
        mod_id: str,
        progress_callback: ModDownloadProgressCallback | None = None,
    ) -> bool:
        """Subscribe to and download a mod."""
        return await self._operations.subscribe_to_mod(mod_id, progress_callback)

    def unsubscribe_from_mods(
        self,
        mod_ids: list[str],
        progress_callback: ModBatchProgressCallback | None = None,
    ) -> bool:
        """Request unsubscription from multiple mods."""
        return self._operations.unsubscribe_from_mods(mod_ids, progress_callback)

    async def delete_mod_folder(self, mod_id: str) -> tuple[bool, bool]:
        """Permanently delete a mod's folder from disk and ACF entry."""
        return await self._operations.delete_mod_folder(mod_id)

    async def update_all_required_mods(
        self,
        progress_callback: ModDownloadProgressCallback | None = None,
    ) -> tuple[int, int]:
        """Update all mods required by favorite servers."""
        async with self._ops_lock:
            return await self._operations.update_all_required_mods(progress_callback)

    async def update_server_mods(
        self,
        mod_ids: list[str],
        progress_callback: ModDownloadProgressCallback | None = None,
        cancellation_token: CancellationToken | None = None,
        outdated_mod_ids: set[str] | None = None,
    ) -> ModOperationResult:
        """Update mods for a specific server."""
        async with self._ops_lock:
            return await self._update_server_mods_internal(
                mod_ids, progress_callback, cancellation_token, outdated_mod_ids
            )

    async def _update_server_mods_internal(
        self,
        mod_ids: list[str],
        progress_callback: ModDownloadProgressCallback | None = None,
        cancellation_token: CancellationToken | None = None,
        outdated_mod_ids: set[str] | None = None,
    ) -> ModOperationResult:
        """Update server mods without lock (for internal calls only)."""
        return await self._operations.update_server_mods(
            mod_ids, progress_callback, cancellation_token, outdated_mod_ids
        )

    async def repair_server_mods(
        self,
        mod_ids: list[str],
        progress_callback: ModDownloadProgressCallback | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> ModOperationResult:
        """Repair mods by deleting local files and ACF entries, then re-downloading."""
        async with self._ops_lock:
            return await self._operations.repair_server_mods(
                mod_ids, progress_callback, cancellation_token
            )

    async def clean_unused_mods(self, mod_ids: set[str] | None = None) -> bool:
        """Clean unused mods."""
        async with self._ops_lock:
            return await self._cleanup.clean_unused_mods(mod_ids)

    async def cleanup_unused_mods(
        self,
        acf_manager: Any = None,
        unused_mod_ids: set[str] | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        """Clean up unused mods (not required by favorites)."""
        async with self._ops_lock:
            return await self._cleanup.cleanup_unused_mods(
                acf_manager, unused_mod_ids, progress_callback
            )

    def validate_mod_operation(self, mod_ids: list[str]) -> bool:
        """Validate that mod operations can proceed."""
        return self._validation.validate_mod_operation(mod_ids)

    def _validate_mod_id_sync(self, mod_id: str) -> bool:
        """Validate mod ID format synchronously."""
        return self._validation._validate_mod_id_sync(mod_id)

    async def _validate_mod_id_async(self, mod_id: str) -> bool:
        """Validate mod ID format asynchronously."""
        return await self._validation._validate_mod_id_async(mod_id)

    def open_workshop_page(self, mod_id: str) -> bool:
        """Open the Steam Workshop page for a mod.

        Warning:
            Blocks the calling thread for up to 10s waiting on
            ``AsyncRuntime`` for the Steam check. Never call this from the
            GUI thread; offload it (e.g. ``asyncio.to_thread``).
        """
        try:
            try:
                future: Future[bool] = async_runtime.submit_coroutine(
                    self._steam_integration.is_steam_running()
                )
                is_running = future.result(timeout=10)
            except (
                AttributeError,
                RuntimeError,
                OSError,
                ValueError,
                TypeError,
                ConnectionError,
                TimeoutError,
            ):
                is_running = False

            if not is_running:
                logger.warning("Cannot open workshop page: Steam not running")
                return False

            steam_url = f"steam://url/CommunityFilePage/{mod_id}"
            try:
                self._external_links.open_url(steam_url)
                logger.info(f"Opened Steam Workshop page for mod {mod_id}")
                return True
            except (OSError, RuntimeError, ConnectionError):
                web_url = (
                    f"https://steamcommunity.com/sharedfiles/filedetails/?id={mod_id}"
                )
                self._external_links.open_url(web_url)
                logger.info(f"Opened web Workshop page for mod {mod_id}")
                return True

        except (OSError, RuntimeError, ConnectionError) as e:
            logger.error(f"Failed to open workshop page for {mod_id}: {e}")
            return False

    def invalidate_cache(self, domain: str | None = None) -> None:
        """Invalidate mod-related caches."""
        self._cache_section.invalidate_cache(domain)

    def _invalidate_mod_caches(self) -> None:
        """Invalidate all mod-related caches."""
        self._cache_section.invalidate_mod_caches()

    async def _ensure_workshop_display_service(self) -> None:
        """Ensure workshop_display_service is available."""
        if self.workshop_display_service is None:
            logger.error(
                "WorkshopModDisplayService is not available and was not injected."
            )
            raise RuntimeError(
                "WorkshopModDisplayService must be injected in constructor."
            )
