"""Server source switcher component.

Handles switching the controller's active server source: closing the
previous source's sessions, propagating the new source, resetting sort
defaults and triggering a refresh.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from core.interfaces.infrastructure_interfaces import IAsyncRuntime
from core.interfaces.server_interfaces import (
    IBattleMetricsAPIClientAsync,
    IServerSource,
)
from core.utils.safe_logging import get_safe_logger

if TYPE_CHECKING:
    from gui.server_browser.model.server_manager import ServerManager

logger = get_safe_logger(__name__)

__all__ = ["SourceSwitcher"]


class _SourceSwitcherController(Protocol):
    """Controller surface used by :class:`SourceSwitcher`.

    Declares only the members the switcher actually reads, writes, or
    calls; ``ServerBrowserController`` satisfies it structurally.
    """

    _is_refreshing: bool
    _pending_refresh: tuple[bool, bool] | None
    _async_runtime: IAsyncRuntime | None
    _battlemetrics_api_client: IBattleMetricsAPIClientAsync | None
    server_source: IServerSource
    server_manager: ServerManager

    def _init_sorting_state(self) -> None: ...

    def _cleanup_unused_server_caches(self, server_source: IServerSource) -> None: ...

    def refresh_servers(
        self, force_refresh: bool, is_auto_refresh: bool = False
    ) -> None: ...


class SourceSwitcher:
    """Switches the active server source and refreshes server data."""

    def __init__(self, controller: _SourceSwitcherController) -> None:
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
        runtime = controller._async_runtime

        # Close BattleMetrics API client session
        try:
            bm_client = controller._battlemetrics_api_client
            shutdown_method = getattr(bm_client, "shutdown", None)
            if shutdown_method is not None and runtime is not None:
                runtime.submit_fire_and_forget(shutdown_method())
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
