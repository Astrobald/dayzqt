"""Wrapper panel hosting the SelectedServerWidget."""

from __future__ import annotations

from typing import Any

from PyQt6.QtWidgets import QVBoxLayout, QWidget

from core.controllers.launcher_controller import ILauncherController
from core.interfaces.infrastructure_interfaces import IPreferencesController
from core.interfaces.mod_interfaces import IModMetadataProvider
from core.interfaces.steam_interfaces import ISteamIntegrationService
from gui.server_browser.selected_server_widget.main import SelectedServerWidget
from gui.server_browser.server_browser_services import ServerBrowserServices
from gui.theming.theme_manager import IThemeManager


class SelectedServerPanel(QWidget):
    """Wrapper panel for SelectedServerWidget."""

    def __init__(
        self,
        preferences_controller: IPreferencesController,
        launcher_controller: ILauncherController,
        a2s_query_service: Any,
        mod_metadata_provider: IModMetadataProvider,
        steam_integration_service: ISteamIntegrationService,
        server_manager_service: Any,
        ip_geolocation_service: Any,
        theme_manager: IThemeManager,
        workshop_display_service: Any,
        mod_business_logic: Any,
        external_link_service: Any,
        parent: QWidget | None = None,
        services: ServerBrowserServices | None = None,
    ) -> None:
        """Initialize the SelectedServerPanel."""
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.widget = SelectedServerWidget(
            preferences_controller=preferences_controller,
            launcher_controller=launcher_controller,
            a2s_query_service=a2s_query_service,
            mod_metadata_provider=mod_metadata_provider,
            steam_integration_service=steam_integration_service,
            server_manager_service=server_manager_service,
            ip_geolocation_service=ip_geolocation_service,
            theme_manager=theme_manager,
            workshop_display_service=workshop_display_service,
            mod_business_logic=mod_business_logic,
            external_link_service=external_link_service,
            parent=self,
            services=services,
        )
        layout.addWidget(self.widget)

        # Keep the Battlemetrics link colour in sync with theme changes.
        display_manager = getattr(self.widget, "display_manager", None)
        if display_manager is not None:
            theme_manager.register_theme_change_callback(display_manager.update_theme)

    def update_selected_server(self, server: dict[str, Any], display_rank: Any) -> bool:
        """Update the selected server. Returns False when rejected as invalid."""
        return self.widget.update_selected_server(server, display_rank)

    def update_selected_server_cached_only(
        self, server: dict[str, Any], display_rank: int
    ) -> bool:
        """Update selected server from cache only. Returns False when invalid."""
        return self.widget.update_selected_server_cached_only(server, display_rank)

    def on_favorites_changed(self) -> None:
        """Handle favorites changed signal."""
        self.widget.on_favorites_changed()
