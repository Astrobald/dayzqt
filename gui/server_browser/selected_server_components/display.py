"""Selected server components: display, refresh, distance, mod query, launch, favorites, preferences."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

from PyQt6.QtWidgets import QLabel

from core.i18n import _
from core.interfaces.infrastructure_interfaces import (
    IPreferencesController,
)
from core.utils.safe_logging import get_safe_logger
from gui.theme.colors import current_palette

from ..server_display_formatter import ServerDisplayFormatter
from ..theme_color_manager import ServerThemeColorManager

if TYPE_CHECKING:
    from core.interfaces.server_interfaces import (
        IAsyncA2SQueryService as A2SQueryService,
    )

# Create a module-level logger
logger = get_safe_logger(__name__)


class IServerDisplayManager(ABC):
    """Interface for managing server information display."""

    @abstractmethod
    def update_server_display(
        self, server: dict[str, Any], display_rank: int | None = None
    ) -> None:
        """Update all display elements with server information."""

    @abstractmethod
    def clear_server_display(self) -> None:
        """Clear all display elements."""


class ServerDisplayManager(IServerDisplayManager):
    """Manages the display of server information in UI labels."""

    def __init__(
        self,
        server_name_label: QLabel,
        rank_label: QLabel,
        player_count_label: QLabel,
        game_address_label: QLabel,
        query_address_label: QLabel,
        mods_label: QLabel,
        map_label: QLabel,
        version_label: QLabel,
        environment_label: QLabel,
        vac_label: QLabel,
        password_label: QLabel,
        distance_label: QLabel,
        time_label: QLabel,
        motd_caption_label: QLabel,
        motd_label: QLabel,
        preferences_controller: IPreferencesController,
        a2s_query_service: A2SQueryService | None = None,
    ):
        """Initialize the ServerDisplayManager."""
        self.server_name_label = server_name_label
        self.rank_label = rank_label
        self.player_count_label = player_count_label
        self.game_address_label = game_address_label
        self.query_address_label = query_address_label
        self.mods_label = mods_label
        self.map_label = map_label
        self.version_label = version_label
        self.environment_label = environment_label
        self.vac_label = vac_label
        self.password_label = password_label
        self.distance_label = distance_label
        self.time_label = time_label
        self.motd_caption_label = motd_caption_label
        self.motd_label = motd_label
        self.preferences_controller = preferences_controller
        self.a2s_query_service = a2s_query_service
        self._current_server: dict[str, Any] | None = None
        self._current_rank: int | None = None

    def update_server_display(
        self, server: dict[str, Any], display_rank: int | None = None
    ) -> None:
        """Update all display elements with server information."""
        self._current_server = server
        self._current_rank = display_rank
        ServerDisplayFormatter.update_server_name(self.server_name_label, server)
        ServerDisplayFormatter.update_rank(self.rank_label, server, display_rank)
        ServerDisplayFormatter.update_player_count(self.player_count_label, server)
        ServerDisplayFormatter.update_addresses(
            self.game_address_label, self.query_address_label, server
        )
        ServerDisplayFormatter.update_mods_count(self.mods_label, server)
        ServerDisplayFormatter.update_motd(
            self.motd_caption_label, self.motd_label, server
        )
        game_time = ServerDisplayFormatter.update_map(self.map_label, server)
        ServerDisplayFormatter.update_version(self.version_label, server)

        palette = current_palette()
        status = ServerDisplayFormatter.update_status(
            palette, self.environment_label, server, self.a2s_query_service
        )
        vac_status = ServerDisplayFormatter.update_vac(self.vac_label, server, palette)
        password_status = ServerDisplayFormatter.update_password(
            self.password_label, server, palette
        )
        ping_int = ServerDisplayFormatter.update_time_and_ping(
            self.time_label, server, game_time, palette
        )

        ServerDisplayFormatter.save_server_preferences(
            self.preferences_controller,
            server,
            vac_status,
            password_status,
            ping_int,
            status,
        )

    def clear_server_display(self) -> None:
        """Clear all display elements."""
        self.server_name_label.setText(_("No server selected"))
        self.rank_label.setText("-")
        self.player_count_label.setText("-")
        self.game_address_label.setText("-")
        self.query_address_label.setText("-")
        self.mods_label.setText("-")
        self.map_label.setText("-")
        self.version_label.setText("-")
        self.environment_label.setText("-")
        self.environment_label.setStyleSheet("")  # Reset status color
        self.environment_label.setToolTip("")
        self.vac_label.setText("-")
        self.vac_label.setStyleSheet("")  # Reset VAC color
        self.password_label.setText("-")
        self.password_label.setStyleSheet("")  # Reset password color
        self.distance_label.setText("-")
        self.time_label.setText("-")
        self.time_label.setStyleSheet("")  # Reset time color
        self.motd_label.setText("")
        self.motd_label.setVisible(False)
        self.motd_caption_label.setVisible(False)

    def update_theme(self) -> None:
        """Update colors when theme changes."""
        if self._current_server is not None:
            # Regenerate the server name label so the link picks up the new
            # accent colour (rich-text links do not react to a stylesheet alone).
            ServerDisplayFormatter.update_server_name(
                self.server_name_label, self._current_server
            )
            server_data = self._current_server
        else:
            current_server_id = self.preferences_controller.get("server_id")
            current_server_name = self.preferences_controller.get("server_name")

            if not (current_server_id and current_server_name):
                return

            server_data = {
                "id": current_server_id,
                "name": current_server_name,
                "vac": self.preferences_controller.get("server_vac"),
                "password": self.preferences_controller.get("server_passworded"),
                "ping": self.preferences_controller.get("server_ping"),
                "status": self.preferences_controller.get("server_status"),
            }

            ServerDisplayFormatter.update_server_name(
                self.server_name_label, server_data
            )

        palette = current_palette()
        ServerThemeColorManager.update_vac_color(
            palette, self.vac_label, server_data.get("vac")
        )
        ServerThemeColorManager.update_password_color(
            palette, self.password_label, server_data.get("password")
        )
        ServerThemeColorManager.update_status_color(
            palette, self.environment_label, server_data.get("status", "")
        )
        ServerThemeColorManager.update_ping_color(
            palette, self.time_label, server_data.get("ping")
        )
