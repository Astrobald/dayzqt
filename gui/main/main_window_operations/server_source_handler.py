"""MainWindow operations handlers - extracted from MainWindow for better organization.

This module contains the handler classes that manage specific operations
in the main window, reducing its complexity and improving maintainability.

Classes:
    ModOperationsHandler: Handles mod-related menu actions (force update, clean unused)
    AcfManagementHandler: Handles ACF file management operations
    SettingsApplier: Applies settings changes in real-time
    ServerSourceHandler: Handles server source configuration changes
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from core.config.default_config import DefaultConfig
from core.i18n import _
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


def apply_server_source_change(
    preferences_controller: Any,
    server_source_factory: Any,
    tab_coordinator: Any | None,
    append_log: Callable[[str], None],
    new_source_name: str | None = None,
) -> bool:
    """Recreate the server source when the configured source changed.

    Args:
        preferences_controller: Controller holding ``server_source`` and
            the ``_previous_server_source`` bookkeeping key.
        server_source_factory: Factory used to create server sources.
        tab_coordinator: Coordinator owning the server browser tab, or
            None when unavailable.
        append_log: Callback receiving the change notification message.
        new_source_name: Source name override; when None, the
            ``server_source`` preference is used.

    Returns:
        True when a new source was created and propagated, False when the
        source is unchanged (or was just initialized).

    """
    if new_source_name is None:
        new_source_name = preferences_controller.get(
            "server_source", DefaultConfig.SERVER_SOURCE
        )

    old_source_name = preferences_controller.get("_previous_server_source", None)

    if old_source_name is None:
        preferences_controller.set("_previous_server_source", new_source_name)
        if hasattr(preferences_controller, "save_config"):
            preferences_controller.save_config()
        return False

    if old_source_name == new_source_name:
        return False

    logger.info("Applying server source change to: %s", new_source_name)

    new_server_source = server_source_factory.create_server_source()

    if tab_coordinator:
        tab_coordinator.server_source = new_server_source

        server_browser_tab = tab_coordinator.get_server_browser_tab()
        if server_browser_tab:
            server_browser_tab.server_source = new_server_source

            if hasattr(server_browser_tab, "controller"):
                controller = server_browser_tab.controller
                controller.update_server_source(new_server_source)

    # Record the applied source only after creation and propagation
    # succeeded: on failure the next settings save must retry instead of
    # believing the change already took effect.
    preferences_controller.set("_previous_server_source", new_source_name)
    if hasattr(preferences_controller, "save_config"):
        preferences_controller.save_config()

    append_log(_("\U0001f504 Server source changed to: {}").format(new_source_name))
    return True


class ServerSourceHandler:
    """Handles server source configuration changes.

    Manages dynamic switching between server data sources.

    Args:
        preferences_controller: Controller for application preferences.
        tab_coordinator: Coordinator for tab management.
        append_log: Callback to append log messages.
        server_source_factory: Factory used to create server sources.

    """

    def __init__(
        self,
        preferences_controller: Any,
        tab_coordinator: Any,
        append_log: Callable[[str], None],
        server_source_factory: Any,
    ) -> None:
        """Initialize the ServerSourceHandler."""
        self._preferences = preferences_controller
        self._tab_coordinator = tab_coordinator
        self._append_log = append_log
        self._server_source_factory = server_source_factory

    def update_server_source(self, new_source_name: str | None = None) -> None:
        """Update the server source dynamically."""
        apply_server_source_change(
            self._preferences,
            self._server_source_factory,
            self._tab_coordinator,
            self._append_log,
            new_source_name,
        )
