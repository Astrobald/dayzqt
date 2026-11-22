"""Selected server components: display, refresh, distance, mod query, launch, favorites, preferences."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    pass


from core.controllers.launcher_controller import ILauncherController
from core.utils.safe_logging import get_safe_logger

# Create a module-level logger
logger = get_safe_logger(__name__)


class IServerDataRefresher(ABC):
    """Interface for refreshing server data."""

    @abstractmethod
    def refresh_server_data_if_needed(self, server: dict[str, Any]) -> dict[str, Any]:
        """Refresh server data from API if needed."""


class ServerDataRefresher(IServerDataRefresher):
    """Handles refreshing server data from external sources."""

    def __init__(self, launcher_controller: ILauncherController):
        """Initialize the ServerDataRefresher."""
        self.launcher_controller = launcher_controller

    def refresh_server_data_if_needed(self, server: dict[str, Any]) -> dict[str, Any]:
        """Refresh server data from API if needed."""
        server_id = server.get("id")
        is_from_favorites = server.get("_from_favorites", False)

        # Check if server data is already fresh
        has_fresh_data = (
            server.get("rank") is not None
            and server.get("players") is not None
            and server.get("maxPlayers") is not None
            and server.get("status") is not None
        )

        # Always refresh data for servers from favorites, as they might be stale
        # For other servers, only refresh if data doesn't look fresh
        needs_refresh = not has_fresh_data or is_from_favorites

        # Try to get fresh server data for accurate display
        if server_id and needs_refresh:
            try:
                # Get fresh data from API to ensure all information is up to date
                fresh_server = self.launcher_controller.find_server_by_id(server_id)
                if fresh_server:
                    # Preserve the locally-computed geolocation country. Free
                    # APIs (Steam, DZSA) don't provide it and often return None,
                    # so we must not overwrite a valid country already resolved
                    # for this server.
                    original_country = server.get("country")
                    # Merge fresh data with saved server data, preserving any
                    # additional saved fields
                    for key, value in fresh_server.items():
                        server[key] = value
                    if not server.get("country") and original_country:
                        server["country"] = original_country
                    logger.debug(
                        "Updated server %s with fresh data from API%s",
                        server_id,
                        " (from favorites)" if is_from_favorites else "",
                    )
            except (AttributeError, RuntimeError, OSError, KeyError, ValueError) as e:
                logger.warning("Could not refresh server data for %s: %s", server_id, e)

        return server
