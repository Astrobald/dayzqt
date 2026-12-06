"""Async Steam-related interfaces for DayZQt.

This module provides async interfaces for Steam Workshop API interaction.
Sync wrapper methods are also defined for call sites that do not use async.

Classes:
    IWorkshopAPIClientAsync: Async interface for Steam Workshop API client.
"""

from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any


class IWorkshopAPIClientAsync(ABC):
    """Async interface for Steam Workshop API client.

    Defines the contract for services that interact with the Steam Workshop API.
    Sync wrapper methods are also defined.
    """

    @abstractmethod
    async def get_mod_details_async(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        """Fetch detailed information for a list of mod IDs from the Steam Workshop API.

        Args:
            mod_ids (List[str]): A list of Steam Workshop item IDs.
            progress_callback (Optional[Callable[[int, int], None]]): Callback for progress updates.
            force_refresh (bool): If True, bypasses the cache and fetches fresh data.

        Returns:
            Dict[str, Any]: Dictionary mapping mod IDs to their details.

        """

    @abstractmethod
    def get_mod_details(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        """Get mod details synchronously.

        Args:
            mod_ids (List[str]): A list of Steam Workshop item IDs.
            progress_callback (Optional[Callable[[int, int], None]]): Callback for progress updates.
            force_refresh (bool): If True, bypasses the cache and fetches fresh data.

        Returns:
            Dict[str, Any]: Dictionary mapping mod IDs to their details.

        """

    @abstractmethod
    async def validate_mods_async(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Validate a list of workshop mod IDs.

        Args:
            mod_ids: List of mod IDs to validate
            progress_callback: Optional callback for progress updates

        Returns:
            Dict mapping mod_id to validation result

        """

    @abstractmethod
    def validate_mods(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Validate mods synchronously.

        Args:
            mod_ids: List of mod IDs to validate
            progress_callback: Optional callback for progress updates

        Returns:
            Dict mapping mod_id to validation result

        """

    @abstractmethod
    async def clear_cache_async(self, mod_ids: list[str]) -> None:
        """Clear cache entries for the specified mod IDs.

        Args:
            mod_ids: List of mod IDs to clear from cache

        """

    @abstractmethod
    def clear_cache(self, mod_ids: list[str]) -> None:
        """Clear the cache synchronously.

        Args:
            mod_ids: List of mod IDs to clear from cache

        """

    @abstractmethod
    async def subscribe_mods(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        """Subscribe the user to Steam Workshop items.

        Args:
            mod_ids (List[str]): Workshop item IDs to subscribe to.
            progress_callback: Optional callback invoked as (done, total).

        Returns:
            Dict[str, Any]: Report with "subscribed", "failed" and
                "skipped" keys.

        """

    @abstractmethod
    async def unsubscribe_mods(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        """Unsubscribe the user from Steam Workshop items.

        Args:
            mod_ids (List[str]): Workshop item IDs to unsubscribe from.
            progress_callback: Optional callback invoked as (done, total).

        Returns:
            Dict[str, Any]: Report with "unsubscribed", "failed" and
                "skipped" keys.

        """
