"""Mod downloader factory module for creating mod downloader instances.

This module provides a factory for creating mod downloader instances.
It supports direct instantiation and optional downloader overrides.

Classes:
    ModDownloaderFactory: Factory for creating mod downloader instances.

Note:
    The factory uses the constructor pattern for WorkshopModDownloader.

"""

from typing import Any

from core.interfaces.infrastructure_interfaces import IExternalLinkService
from core.interfaces.mod_interfaces import (
    IACFManager,
    IModDownloader,
    IModMetadataProvider,
)
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.utils.safe_logging import get_safe_logger

from .workshop_mod_downloader import WorkshopModDownloader


class ModDownloaderFactory:
    """Factory for creating mod downloader instances.

    Provides direct instantiation of WorkshopModDownloader with support
    for custom downloader overrides.

    Args:
        external_link_service: Service for external link operations
        steam_integration_service: Service for Steam integration
        acf_manager: Manager for ACF file operations
        mod_metadata_provider: Provider for mod metadata

    """

    def __init__(
        self,
        external_link_service: IExternalLinkService,
        steam_integration_service: ISteamIntegrationService,
        acf_manager: IACFManager,
        mod_metadata_provider: IModMetadataProvider,
        workshop_api_client: Any | None = None,
    ) -> None:
        """Initialize the mod downloader factory.

        Args:
            external_link_service: Service for external link operations
            steam_integration_service: Service for Steam integration
            acf_manager: Manager for ACF file operations
            mod_metadata_provider: Provider for mod metadata
            workshop_api_client: Optional Steam Workshop API client used to
                subscribe mods before their download is triggered

        """
        self.external_link_service = external_link_service
        self.steam_integration_service = steam_integration_service
        self.acf_manager = acf_manager
        self.mod_metadata_provider = mod_metadata_provider
        self.workshop_api_client = workshop_api_client
        self.logger = get_safe_logger(__name__)
        self._override_downloader: IModDownloader | None = None

    def create_downloader(self) -> WorkshopModDownloader:
        """Create and return the Steam Workshop mod downloader.

        Uses direct instantiation without unnecessary complexity.

        Returns:
            WorkshopModDownloader instance configured with required services

        """
        return WorkshopModDownloader.legacy_constructor(
            self.external_link_service,
            self.steam_integration_service,
            self.acf_manager,
            self.mod_metadata_provider,
            int(self.steam_integration_service.app_id),
            workshop_api_client=self.workshop_api_client,
        )

    def override_downloader(self, downloader: IModDownloader) -> None:
        """Override the current downloader with a custom one.

        Store a custom downloader instance for later retrieval.

        Args:
            downloader: Custom downloader instance to use instead

        """
        self._override_downloader = downloader
        self.logger.info("Mod downloader has been overridden.")

    def get_mod_downloader(self) -> IModDownloader:
        """Get the mod downloader, returning any override if set.

        Returns:
            IModDownloader instance (either override or created instance)

        """
        if hasattr(self, "_override_downloader") and self._override_downloader:
            return self._override_downloader

        return self.create_downloader()
