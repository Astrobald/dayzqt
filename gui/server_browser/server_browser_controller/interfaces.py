"""Controller interface for the server browser controller."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from core.interfaces.server_interfaces import IServerSource
from gui.server_browser.server_browser_controller.signals import ControllerSignals
from gui.server_browser.server_manager import ServerManager

__all__ = ["IServerBrowserController"]


class IServerBrowserController(ABC):
    """Interface for server browser controller."""

    # Qt signals for UI communication
    signals: ControllerSignals

    # Server manager property
    server_manager: ServerManager

    @abstractmethod
    def load_servers_from_cache(self, limit: int | None = None) -> None:
        """Load servers from cache for initial display with optional limit for lazy loading."""

    @abstractmethod
    def refresh_servers(
        self, force_refresh: bool, is_auto_refresh: bool = False
    ) -> None:
        """Refresh server list from API."""

    @abstractmethod
    def apply_filters(self, filters: dict[str, Any]) -> None:
        """Apply filters to server list."""

    @abstractmethod
    def record_recent_visit(self, server: dict[str, Any]) -> None:
        """Record a viewed server in the recent-visits store (no-op if absent)."""

    @abstractmethod
    def recent_server_ids(self) -> list[str]:
        """Return recently viewed server identities, most recent first."""

    @abstractmethod
    def sort_servers(self, column: int) -> None:
        """Sort servers by column."""

    @abstractmethod
    def navigate_page(self, direction: str) -> None:
        """Navigate to next/previous page."""

    @abstractmethod
    def get_current_page_servers(self) -> list[dict[str, Any]]:
        """Get servers for current page."""

    @abstractmethod
    def get_page_info(self) -> str:
        """Get current page information."""

    @abstractmethod
    def toggle_auto_refresh(self, enabled: bool) -> None:
        """Enable/disable auto refresh."""

    @abstractmethod
    def get_filtered_servers_count(self) -> int:
        """Get the count of filtered servers."""

    @abstractmethod
    def get_total_servers_count(self) -> int:
        """Get the total count of all servers."""

    @abstractmethod
    def get_current_page_number(self) -> int:
        """Get the current page number."""

    @abstractmethod
    def get_page_size(self) -> int:
        """Get the number of servers per page."""

    @abstractmethod
    def get_current_sort_state(self) -> tuple[int, bool]:
        """Get current sort column and direction."""

    @abstractmethod
    def cleanup(self) -> None:
        """Clean up resources, like stopping background threads."""

    @abstractmethod
    def update_server_source(self, server_source: IServerSource) -> None:
        """Update the server source and refresh data."""
