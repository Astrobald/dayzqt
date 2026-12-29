"""Mediator wiring the Server Browser feature panels.

Owns the cross-feature interactions: the mods-panel launch signals are
bound to the selected server widget requests, and server activation is
fanned out to the selection panel, the mods panel and the search fields.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from gui.server_browser.feature_interfaces import IServerSearchFilters


class ServerBrowserMediator:
    """Wire and coordinate the Server Browser feature panels."""

    def __init__(
        self,
        selected_server_widget: Any,
        mods_panel: Any,
        search_filters: IServerSearchFilters,
        record_visit: Callable[[dict[str, Any]], None],
        notify_selected: Callable[[dict[str, Any]], None],
    ) -> None:
        """Store the feature handles and the tab callbacks."""
        self._selected_server_widget = selected_server_widget
        self._mods_panel = mods_panel
        self._search_filters = search_filters
        self._record_visit = record_visit
        self._notify_selected = notify_selected

    def bind(self) -> None:
        """Connect the mods panel signals to the selected server widget."""
        self._mods_panel.launch_requested.connect(
            self._selected_server_widget.request_launch_preparation
        )
        self._mods_panel.connect_requested.connect(
            self._selected_server_widget.request_final_connect
        )
        self._mods_panel.preparation_cancelled.connect(
            self._selected_server_widget.cancel_launch_preparation
        )
        self._mods_panel.cancel_after_current_download_requested.connect(
            self._selected_server_widget.request_cancel_after_current_download
        )

    def activate_server(
        self,
        server: dict[str, Any],
        display_rank: int | None,
        *,
        cached_only: bool = False,
        record_visit: bool = True,
    ) -> bool:
        """Fan out an activated server to the feature panels.

        Updates the selected server panel, the mods panel and the search
        fields, records the visit and notifies the main window. Returns
        False when the selection panel rejects the server.
        """
        if cached_only:
            updated = self._selected_server_widget.update_selected_server_cached_only(
                server, display_rank
            )
        else:
            updated = self._selected_server_widget.update_selected_server(
                server, display_rank
            )
        if not updated:
            return False
        if record_visit:
            self._record_visit(server)
        self._mods_panel.update_mods(server)
        self._search_filters.update_server_id_field(server.get("id", ""))
        self._search_filters.update_server_ip_field(
            server.get("ip", ""), server.get("port", 0)
        )
        self._notify_selected(server)
        return True
