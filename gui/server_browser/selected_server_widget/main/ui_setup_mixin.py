"""UI setup mixin for SelectedServerWidget."""

from __future__ import annotations

from typing import Any, cast

from PyQt6.QtWidgets import QFrame, QGroupBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from core.i18n import _
from core.utils.safe_logging import get_safe_logger
from gui.server_browser.selected_server_components import ServerDisplayManager
from gui.theming.font_utils import get_header_font_css

from .base_mixin import SelectedServerWidgetBase

logger = get_safe_logger(__name__)


__all__ = ["UISetupMixin"]


class UISetupMixin(SelectedServerWidgetBase):
    """UI setup and theme methods extracted from SelectedServerWidget."""

    def _setup_ui(self) -> None:
        """Initialize the user interface for the selected server widget."""
        layout = QVBoxLayout(cast(QWidget, self))
        layout.setContentsMargins(0, 0, 0, 0)

        selected_server_group = self._create_server_group()
        layout.addWidget(selected_server_group)

        self.display_manager = ServerDisplayManager(
            self.server_name_label,
            self.rank_label,
            self.player_count_label,
            self.game_address_label,
            self.query_address_label,
            self.mods_label,
            self.map_label,
            self.version_label,
            self.environment_label,
            self.vac_label,
            self.password_label,
            self.distance_label,
            self.time_label,
            self.motd_caption_label,
            self.motd_label,
            self.preferences_controller,
            self.a2s_query_service,
        )

    def _create_server_group(self) -> QGroupBox:
        """Create the main server group widget."""
        selected_server_group = QGroupBox()
        title_label = QLabel(_("Selected Server"))
        title_label.setStyleSheet(get_header_font_css(bold=True))
        selected_layout = QVBoxLayout(selected_server_group)
        # No top margin: the title label is the first layout item and must
        # not stack on top of the QGroupBox padding-top.
        selected_layout.setContentsMargins(10, 0, 10, 10)

        selected_layout.addWidget(title_label)
        selected_layout.addLayout(self._create_server_name_layout())
        selected_layout.addWidget(self._create_details_frame())
        selected_layout.addWidget(self._create_actions_frame())

        return selected_server_group

    def _create_server_name_layout(self) -> QHBoxLayout:
        """Create the server name layout."""
        server_name_layout = self._server_info_section.create_server_name_layout()
        self.server_name_label.linkActivated.connect(self._on_server_name_link_clicked)
        # MOTD links get their own slot: they are announcement URLs, not
        # provider-supplied server links gated to BattleMetrics hosts.
        self.motd_label.linkActivated.connect(self._on_motd_link_clicked)
        return server_name_layout

    def _create_details_frame(self) -> QFrame:
        """Create the details frame."""
        frame = self._server_info_section.create_details_frame()
        assert isinstance(frame, QFrame)
        return frame

    def _create_actions_frame(self) -> QFrame:
        """Create the actions frame."""
        frame = self._actions_section.create_actions_frame(
            self._on_save_server_clicked,
            self._on_refresh_infos_clicked,
            self._on_find_mods_clicked,
            self._on_launch_steam_clicked,
        )
        assert isinstance(frame, QFrame)
        return frame

    def _apply_favorite_style(self, _server: dict[str, Any]) -> None:
        """Apply or removes the favorite background style to the actions frame.

        Note: The selection color from the theme is NOT used as background color
        for the buttons in the "Selected Server" widget. The actions_frame uses
        the native Qt style for consistency.
        """
        # Clear any custom stylesheet - use native Qt styling for buttons
        if self.actions_frame:
            self.actions_frame.setStyleSheet("")

        # Refresh the Battlemetrics link colour (and other theme-driven labels).
        if self.display_manager is not None:
            self.display_manager.update_theme()

    def update_theme(self) -> None:
        """Update widget appearance when theme changes."""
        logger.info(
            "SelectedServerWidget received theme update. Current server: %s",
            bool(self._current_selected_server_full_data),
        )
        # Clear any custom stylesheet - use native Qt styling for buttons
        if self.actions_frame:
            self.actions_frame.setStyleSheet("")

        # Refresh the Battlemetrics link colour (and other theme-driven labels).
        if self.display_manager is not None:
            self.display_manager.update_theme()

    def _display_initial_server_data(
        self, server: dict[str, Any], display_rank: int | None
    ) -> None:
        """Display initial server data before async update."""
        self._last_display_rank = display_rank
        if self.display_manager:
            self.display_manager.update_server_display(server, display_rank)
        self.distance_label.setText(_("Calculating..."))

    def _disable_buttons_during_update(self) -> None:
        """Disable buttons during server update."""
        self._mod_section._set_query_buttons_state(False)
        if self.save_server_button:
            self.save_server_button.setEnabled(False)

    def _enable_buttons_after_update(self) -> None:
        """Re-enable all buttons and notify parent tabs."""
        self._mod_section._set_query_buttons_state(True)
        if self.save_server_button:
            self.save_server_button.setEnabled(
                bool(self._current_selected_server_full_data)
            )
        # Reset refresh button text
        if self.refresh_infos_button:
            self.refresh_infos_button.setText("\U0001f504 " + _("Refresh Infos"))
        # Restore the Find Mods label if an A2S progress update replaced it
        self._mod_section.reset_find_mods_button()
        # Notify parent tabs that the A2S lock has been released so they can
        # re-enable their own buttons (e.g. Refresh List, Manage Mods in
        # server_browser_tab).
        self.a2s_lock_state_changed.emit(False)
