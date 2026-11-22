"""Mod metadata service module for workshop and dependency management.

This module provides a service for managing mod metadata including
dependencies and workshop details. It delegates to the workshop API
client and dependency resolver for actual operations.

Classes:
    ModMetadataService: Service responsible for mod metadata operations.

Note:
    This service follows the Single Responsibility Principle by focusing
    only on metadata operations and delegating to specialized services.

"""

from collections.abc import Callable
from typing import Any

from core.interfaces.mod_interfaces import IModDependencyResolver, IModMetadataProvider
from core.interfaces.steam_interfaces_async import IWorkshopAPIClientAsync


class ModMetadataService(IModMetadataProvider):
    """Service responsible for mod metadata operations.

    Handles workshop details and dependencies by delegating to the
    workshop API client and dependency resolver. Follows the Single
    Responsibility Principle by focusing only on metadata operations.

    Args:
        workshop_api_client: Workshop API client for API interactions
        mod_dependency_resolver: Dependency resolver for dependency resolution

    """

    def __init__(
        self,
        workshop_api_client: IWorkshopAPIClientAsync,
        mod_dependency_resolver: IModDependencyResolver,
    ) -> None:
        """Initialize the mod metadata service.

        Args:
            workshop_api_client: Workshop API client for API interactions
            mod_dependency_resolver: Dependency resolver for dependency resolution

        """
        self.workshop_api_client = workshop_api_client
        self.mod_dependency_resolver = mod_dependency_resolver

    async def get_workshop_mod_details(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        """Fetch detailed information for a list of mod IDs from the Steam Workshop API.

        Args:
            mod_ids: List of mod IDs to fetch details for
            progress_callback: Optional callback for progress updates (current, total)
            force_refresh: Whether to bypass cache and fetch fresh data

        Returns:
            Dictionary mapping mod IDs to their detailed information

        """
        return await self.workshop_api_client.get_mod_details_async(
            mod_ids, progress_callback, force_refresh
        )

    async def get_mod_dependencies(self, mod_ids: list[str]) -> set[str]:
        """Recursively fetch all dependencies for a given list of mod IDs.

        Args:
            mod_ids: List of mod IDs to resolve dependencies for

        Returns:
            Set of dependency mod IDs

        """
        return await self.mod_dependency_resolver.get_mod_dependencies_async(mod_ids)

    def get_valid_mod_dependencies(self, mod_ids: list[str]) -> dict[str, Any]:
        """Fetch dependencies with validation and error handling.

        Enhanced version of get_mod_dependencies that returns both valid
        dependencies and validation errors.

        Args:
            mod_ids: List of mod IDs to resolve dependencies for

        Returns:
            Dictionary with 'valid' key containing valid dependencies
            and 'errors' key containing validation errors

        """
        return self.mod_dependency_resolver.get_valid_mod_dependencies(mod_ids)

    async def get_valid_mod_dependencies_async(
        self, mod_ids: list[str]
    ) -> dict[str, Any]:
        """Async version of get_valid_mod_dependencies with validation and error handling.

        Args:
            mod_ids: List of mod IDs to resolve dependencies for

        Returns:
            Dictionary with 'valid' key containing valid dependencies
            and 'errors' key containing validation errors

        """
        return await self.mod_dependency_resolver.get_valid_mod_dependencies_async(
            mod_ids
        )

    def clear_mod_cache(self, mod_ids: list[str]) -> None:
        """Clear cache entries for the specified mod IDs.

        Args:
            mod_ids: List of mod IDs to clear from cache

        """
        self.workshop_api_client.clear_cache(mod_ids)

    async def get_mod_name(self, mod_id: str) -> str:
        """Get display name for a mod.

        Args:
            mod_id: The mod ID to get the name for.

        Returns:
            The display name of the mod, or the mod ID if not found.

        """
        details: dict[str, Any] = await self.get_workshop_mod_details([mod_id])
        if mod_id in details and isinstance(details[mod_id].get("title"), str):
            return str(details[mod_id]["title"])
        return mod_id
