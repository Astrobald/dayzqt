"""Narrow interfaces for the internal Server Browser features.

The ServerBrowserTab orchestrator depends on these protocols only;
the concrete widgets implement them structurally.
"""

from __future__ import annotations

from typing import Any, Protocol

from core.types.server_filters import ServerFilters


class IServerSelectionPanel(Protocol):
    """Narrow surface of the selected server feature."""

    def update_selected_server(
        self, server: dict[str, Any], display_rank: int | None = ...
    ) -> bool:
        """Update the displayed server from the given data."""
        ...

    def update_selected_server_cached_only(
        self, server: dict[str, Any], display_rank: int | None = ...
    ) -> bool:
        """Update the displayed server from cached data only."""
        ...


class IServerModsPanel(Protocol):
    """Narrow surface of the server mods feature."""

    def update_mods(self, server: dict[str, Any]) -> None:
        """Refresh the mods list for the given server."""
        ...

    def start_launch(self) -> None:
        """Start the launch preparation for the current server."""
        ...

    def set_services_available(self, available: bool) -> None:
        """Report service reachability to the panel actions."""
        ...


class IServerSearchFilters(Protocol):
    """Narrow surface of the search-and-filters feature (left panel)."""

    def update_server_id_field(self, server_id: str) -> None:
        """Set the server ID field of the search widget."""
        ...

    def update_server_ip_field(self, ip: str, port: int) -> None:
        """Set the server IP/port fields of the search widget."""
        ...

    def restore_filters(self) -> None:
        """Restore the filter state from preferences."""
        ...

    def save_filters(self) -> None:
        """Persist the filter state to preferences."""
        ...

    def clear_all_filters(self) -> None:
        """Clear all filters."""
        ...

    def get_current_filters(self) -> ServerFilters:
        """Return the currently applied filters."""
        ...
