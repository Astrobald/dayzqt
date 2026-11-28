"""Selected server components: display, refresh, distance, mod query, launch, favorites, preferences."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    pass

from PyQt6.QtWidgets import QPushButton

from core.controllers.launcher_controller import ILauncherController
from core.i18n import _
from core.interfaces.infrastructure_interfaces import (
    IServerManagerService,
)
from core.utils.safe_logging import get_safe_logger
from gui.common.dialog_factory import DialogFactory  # pylint: disable=ungrouped-imports

# Create a module-level logger
logger = get_safe_logger(__name__)


class IFavoritesManager(ABC):
    """Interface for managing server favorites."""

    @abstractmethod
    def toggle_favorite(self, server_data: dict[str, Any] | None) -> None:
        """Toggle favorite status for the current server."""

    @abstractmethod
    def is_server_favorited(self, server_data: dict[str, Any]) -> bool:
        """Check if server is favorited."""

    @abstractmethod
    def update_favorite_button_state(
        self, button: QPushButton, server_data: dict[str, Any] | None
    ) -> None:
        """Update favorite button text and tooltip."""


class FavoritesManager(IFavoritesManager):
    """Manages server favorites functionality."""

    def __init__(
        self,
        server_manager_service: IServerManagerService,
        launcher_controller: ILauncherController,
        preferences_controller: Any | None = None,
        theme_manager: Any | None = None,
        parent: Any | None = None,
    ):
        """Initialize the FavoritesManager.

        Args:
            server_manager_service: Service for managing favorite servers.
            launcher_controller: Launcher controller for game operations.
            preferences_controller: Preferences controller for settings
                (used to respect the custom title bar setting).
            theme_manager: Theme manager for styling custom dialogs.
            parent: Parent widget for modal dialogs.
        """
        self.server_manager_service = server_manager_service
        self.launcher_controller = launcher_controller
        self.preferences_controller = preferences_controller
        self.theme_manager = theme_manager
        self.parent_widget = parent

    def toggle_favorite(self, server_data: dict[str, Any] | None) -> None:
        """Toggle favorite status for the current server."""
        if not server_data:
            DialogFactory.warning(
                self.parent_widget,
                self.theme_manager,
                self.preferences_controller,
                _("No Server"),
                _("No server is currently selected."),
            )
            return

        server_name = server_data.get("name", _("Unknown"))

        try:
            if self.is_server_favorited(server_data):
                # Remove from favorites
                self.server_manager_service.remove_favorite_server(server_data)
                message = _("Server '{}' has been removed from favorites.").format(
                    server_name
                )
                title = _("Favorite Removed")
            else:
                # Add to favorites
                self.server_manager_service.add_favorite_server(server_data)
                message = _("Server '{}' has been added to favorites.").format(
                    server_name
                )
                title = _("Favorite Added")

            DialogFactory.information(
                self.parent_widget,
                self.theme_manager,
                self.preferences_controller,
                title,
                message,
            )

        except (AttributeError, RuntimeError, OSError, KeyError, ValueError) as e:
            logger.error(
                "Failed to update favorite status for server %s: %s",
                server_data.get("id"),
                e,
            )
            DialogFactory.critical(
                self.parent_widget,
                self.theme_manager,
                self.preferences_controller,
                _("Operation Failed"),
                _("Failed to update favorite status for '{}'.").format(server_name),
            )

    def is_server_favorited(self, server_data: dict[str, Any]) -> bool:
        """Check if server is favorited."""
        if not server_data:
            return False
        return self.server_manager_service.is_favorite(server_data)

    def update_favorite_button_state(
        self, button: QPushButton, server_data: dict[str, Any] | None
    ) -> None:
        """Update favorite button text and tooltip."""
        if not server_data:
            button.setText("\u2b50 " + _("Add to Favorite"))
            button.setToolTip(
                _(
                    "<div><b>Add to favorites</b><br>"
                    "Pins this server in the list and includes its mod list in "
                    "the required-mods computation used for launches and "
                    "downloads.</div>"
                )
            )
            return

        is_favorited = self.is_server_favorited(server_data)

        if is_favorited:
            button.setText("\U0001f494 " + _("Remove Favorite"))
            button.setToolTip(
                _(
                    "<div><b>Remove from favorites</b><br>"
                    "The server will no longer be pinned, and its mods will not "
                    "count as required for launches and downloads.</div>"
                )
            )
        else:
            button.setText("\u2b50 " + _("Add to Favorite"))
            button.setToolTip(
                _(
                    "<div><b>Add to favorites</b><br>"
                    "Pins this server in the list and includes its mod list in "
                    "the required-mods computation used for launches and "
                    "downloads.</div>"
                )
            )
