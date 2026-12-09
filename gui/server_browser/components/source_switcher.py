"""Server source switcher component.

Handles switching the controller's active server source: closing the
previous source's sessions, propagating the new source, resetting sort
defaults and triggering a refresh.
"""

from __future__ import annotations

from typing import Any

from core.interfaces.server_interfaces import IServerSource
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

__all__ = ["SourceSwitcher"]


class SourceSwitcher:
    """Switches the active server source and refreshes server data."""

    def __init__(self, controller: Any) -> None:
        """Initialize with a reference to the main controller."""
        self._controller = controller

    def switch(self, server_source: IServerSource) -> None:
        """Switch to ``server_source`` and refresh the server list."""
        controller = self._controller
        logger.info("Updating server source...")

        # Reset refreshing flag to ensure forced refresh always runs
        # (e.g., if auto-refresh is in progress). A queued pending
        # refresh is superseded by the forced refresh below.
        controller._is_refreshing = False
        controller._pending_refresh = None

        # Close old source's sessions before switching
        self._close_old_source_sessions()

        # Update the server source
        controller.server_source = server_source

        # Re-initialize sorting state for the new server source
        # (e.g., BattleMetrics → Rank ASC, other → Players DESC)
        controller._init_sorting_state()

        # Update server manager's server source if it has one
        if hasattr(controller.server_manager, "server_source"):
            controller.server_manager.server_source = server_source

        # Refresh source-dependent filter availability (e.g. mod filter)
        filters_widget = getattr(
            controller.server_manager, "server_filters_widget", None
        )
        if filters_widget is not None:
            update_availability = getattr(
                filters_widget, "update_mod_filter_availability", None
            )
            if update_availability is not None:
                update_availability()

        # Clear unused server cache files when switching sources
        controller._cleanup_unused_server_caches(server_source)

        # Force refresh with new server source
        controller.refresh_servers(force_refresh=True)

        logger.info("Server source updated and refresh triggered")

    def _close_old_source_sessions(self) -> None:
        """Close HTTP sessions from old server sources to prevent resource leaks."""
        controller = self._controller
        runtime = getattr(controller, "_async_runtime", None)

        # Close BattleMetrics API client session
        try:
            bm_client = controller._battlemetrics_api_client
            if bm_client and hasattr(bm_client, "shutdown") and runtime is not None:
                runtime.submit_fire_and_forget(bm_client.shutdown())
        except (AttributeError, RuntimeError, OSError, ValueError, TypeError) as e:
            logger.warning("Failed to close BattleMetrics session: %s", e)

        # Close DayZSA Launcher server source session
        try:
            dzsa_source = controller.server_source
            shutdown_method = getattr(dzsa_source, "shutdown", None)
            if shutdown_method is not None and runtime is not None:
                runtime.submit_fire_and_forget(shutdown_method())
        except (AttributeError, RuntimeError, OSError, ValueError, TypeError) as e:
            logger.warning("Failed to close DayZSA session: %s", e)
