"""Workshop mod downloader.

This module provides the main implementation for downloading Steam Workshop
mods. It coordinates download triggering, monitoring, and validation using
specialized injected services.

Exports:
    WorkshopModDownloader: Main downloader service implementing IModDownloader.
    create: Class method that builds a downloader from its dependencies
        (the single wiring path, also used by the composition root).
"""

from typing import Any

from core.config.app_config import TimeoutConfig
from core.interfaces.download_interfaces import (
    IDownloadTrigger,
    IModExistenceChecker,
    IPathResolver,
    IWorkshopUrlBuilder,
)
from core.interfaces.infrastructure_interfaces import IExternalLinkService
from core.interfaces.mod_interfaces import IModMetadataProvider
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.services.mods.download.download_coordinator import DownloadCoordinator
from core.services.mods.download.download_helpers import (
    ModExistenceChecker,
    SteamDownloadTrigger,
    SteamPathResolver,
    SteamWorkshopUrlBuilder,
)
from core.services.mods.download.download_monitor_service import DownloadMonitorService
from core.services.mods.download.timeout_management_service import (
    TimeoutManagementService,
)
from core.services.mods.download.validation_service import ValidationService
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class WorkshopModDownloader(DownloadCoordinator):
    """Main downloader service for Steam Workshop mods.

    Coordinates download triggering, monitoring, and validation using
    specialized injected services. Implements the IModDownloader interface.

    Extends ``DownloadCoordinator`` with a convenience constructor for
    building a downloader from its dependencies.
    """

    @classmethod
    def create(
        cls,
        external_links: IExternalLinkService,
        steam_integration: ISteamIntegrationService,
        acf_manager: Any,
        mod_metadata_provider: IModMetadataProvider,
        app_id: int,
        workshop_api_client: Any | None = None,
        workshop_display_service: Any | None = None,
    ) -> "WorkshopModDownloader":
        """Create a WorkshopModDownloader instance with all dependencies injected.

        Build a downloader from its dependencies using the default
        parameter order. This is the single wiring path for the download
        stack (existence checker, trigger, path resolver, validator,
        monitor); the composition root delegates here.

        Args:
            external_links: Service for external link operations
            steam_integration: Service for Steam integration
            acf_manager: Manager for ACF file operations
            mod_metadata_provider: Provider for mod metadata
            app_id: Steam AppID for workshop content
            workshop_api_client: Optional Steam Workshop API client used to
                subscribe mods before their download is triggered
            workshop_display_service: Optional display service for mod info

        Returns:
            Configured WorkshopModDownloader instance

        """
        existence_checker = ModExistenceChecker(app_id=app_id)
        url_builder = SteamWorkshopUrlBuilder(app_id=app_id)
        download_trigger = SteamDownloadTrigger(external_links, url_builder)
        path_resolver = SteamPathResolver(steam_integration, app_id=app_id)

        timeout = TimeoutConfig.calculate_download_timeout(1)
        validator = ValidationService()
        monitor = DownloadMonitorService(
            existence_checker,
            path_resolver,
            timeout=timeout,
            acf_manager=acf_manager,
            steam_integration=steam_integration,
            validator=validator,
            timeout_tracker=TimeoutManagementService(),
        )

        return cls(
            existence_checker=existence_checker,
            download_trigger=download_trigger,
            download_monitor=monitor,
            path_resolver=path_resolver,
            mod_metadata_provider=mod_metadata_provider,
            workshop_display_service=workshop_display_service,
            steam_integration=steam_integration,
            acf_manager=acf_manager,
            validator=validator,
            workshop_api_client=workshop_api_client,
        )

    def __init__(
        self,
        existence_checker: IModExistenceChecker,
        download_trigger: IDownloadTrigger,
        download_monitor: Any,
        path_resolver: IPathResolver,
        mod_metadata_provider: IModMetadataProvider,
        workshop_display_service: Any | None = None,
        steam_integration: ISteamIntegrationService | None = None,
        acf_manager: Any | None = None,
        validator: ValidationService | None = None,
        workshop_api_client: Any | None = None,
    ) -> None:
        """Initialize the workshop mod downloader.

        Args:
            existence_checker: Service to check mod existence
            download_trigger: Service to trigger downloads
            download_monitor: Service to monitor progress
            path_resolver: Service to resolve paths
            mod_metadata_provider: Service for metadata
            workshop_display_service: Optional UI cache service
            steam_integration: Optional Steam integration service for ensuring
                the Steam client is running before triggering downloads
            acf_manager: Optional ACF manager used to verify that Steam
                recorded the downloaded workshop version
            validator: Optional validation service shared with the monitor
            workshop_api_client: Optional Steam Workshop API client used to
                subscribe mods before their download is triggered

        """
        super().__init__(
            existence_checker=existence_checker,
            download_trigger=download_trigger,
            download_monitor=download_monitor,
            path_resolver=path_resolver,
            mod_metadata_provider=mod_metadata_provider,
            workshop_display_service=workshop_display_service,
            steam_integration=steam_integration,
            acf_manager=acf_manager,
            validator=validator,
            workshop_api_client=workshop_api_client,
        )


__all__ = [
    "DownloadCoordinator",
    "DownloadMonitorService",
    "IDownloadTrigger",
    "IModExistenceChecker",
    "IPathResolver",
    "IWorkshopUrlBuilder",
    "ModExistenceChecker",
    "SteamDownloadTrigger",
    "SteamPathResolver",
    "SteamWorkshopUrlBuilder",
    "TimeoutManagementService",
    "WorkshopModDownloader",
]
