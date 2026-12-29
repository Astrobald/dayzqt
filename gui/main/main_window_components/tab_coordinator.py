"""Tab coordination for the main window.

This module owns the tab coordinator, including server browser tab
creation, console tab management, and tab visibility toggling.
"""

from __future__ import annotations

from typing import Any

from PyQt6.QtWidgets import QTabWidget

from core.i18n import _
from core.interfaces.infrastructure_interfaces import IPreferencesController
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.utils.safe_logging import get_safe_logger
from gui.common.console_widget import ConsoleWidget
from gui.server_browser import ServerBrowserTab
from gui.theming.theme_manager import IThemeManager

logger = get_safe_logger(__name__)


class ITabCoordinator:
    """Interface for coordinating tab management."""

    server_source: Any

    def setup_tabs(self, tab_widget: QTabWidget) -> None:
        """Set up all main window tabs on the given tab widget."""
        raise NotImplementedError

    def create_server_browser_tab(self, ctx: Any = None) -> ServerBrowserTab:
        """Create and return the server browser tab."""
        raise NotImplementedError

    def get_server_browser_tab(self) -> ServerBrowserTab | None:
        """Return the server browser tab, if already created."""
        raise NotImplementedError

    def setup_console_tab(
        self, console_widget: ConsoleWidget, tab_widget: QTabWidget
    ) -> None:
        """Add the console widget as a tab of the given tab widget."""
        raise NotImplementedError

    def toggle_console_tab_visibility(self, tab_widget: QTabWidget, show: bool) -> None:
        """Show or hide the console tab of the given tab widget."""
        raise NotImplementedError


class TabCoordinator(ITabCoordinator):
    """Coordinates tab creation and management.

    Manages the setup and lifecycle of all tabs in the main window including
    the server browser and console tabs.
    """

    def __init__(
        self,
        server_source: Any,
        preferences_controller: IPreferencesController,
        launcher_controller: Any,
        server_manager_service: Any,
        a2s_query_service: Any,
        mod_metadata_provider: Any,
        steam_integration_service: ISteamIntegrationService,
        theme_manager: IThemeManager,
        log_display_service: Any,
        ctx: Any = None,
    ) -> None:
        """Initialize the tab coordinator."""
        self.server_source = server_source
        self.preferences_controller = preferences_controller
        self.launcher_controller = launcher_controller
        self.server_manager_service = server_manager_service
        self.a2s_query_service = a2s_query_service
        self.mod_metadata_provider = mod_metadata_provider
        self.steam_integration_service = steam_integration_service
        self._ctx = ctx
        self.theme_manager = theme_manager
        self.log_display_service = log_display_service
        self.console_widget: ConsoleWidget | None = None
        self.server_browser_tab: ServerBrowserTab | None = None

    def setup_tabs(self, tab_widget: QTabWidget) -> None:
        """Set up all tabs in the tab widget."""
        server_browser_tab = self.create_server_browser_tab(self._ctx)
        server_browser_tab.server_selected.connect(self._update_selected_server)
        self.server_browser_tab = server_browser_tab
        self.theme_manager.register_themeable_widget(server_browser_tab)
        tab_widget.addTab(server_browser_tab, "\U0001f310 " + _("Server Browser"))

        self.console_widget = ConsoleWidget()
        self.theme_manager.register_themeable_widget(self.console_widget)
        self.setup_console_tab(self.console_widget, tab_widget)

    def create_server_browser_tab(self, ctx: Any = None) -> ServerBrowserTab:
        """Create and return the server browser tab."""
        return ServerBrowserTab(
            server_source=self.server_source,
            preferences_controller=self.preferences_controller,
            launcher_controller=self.launcher_controller,
            server_manager_service=self.server_manager_service,
            a2s_query_service=self.a2s_query_service,
            mod_metadata_provider=self.mod_metadata_provider,
            steam_integration_service=self.steam_integration_service,
            theme_manager=self.theme_manager,
            ctx=ctx,
        )

    def get_server_browser_tab(self) -> ServerBrowserTab | None:
        """Get the server browser tab instance."""
        return self.server_browser_tab

    def setup_console_tab(
        self, console_widget: ConsoleWidget, tab_widget: QTabWidget
    ) -> None:
        """Set up the console tab or widget."""
        show_console_tab = self.preferences_controller.get("show_console_tab", True)
        if show_console_tab:
            tab_widget.addTab(console_widget, "\U0001f5a5\ufe0f " + _("Console"))

    def toggle_console_tab_visibility(self, tab_widget: QTabWidget, show: bool) -> None:
        """Add or remove the console tab from the tab widget."""
        if not self.console_widget:
            self.console_widget = ConsoleWidget()
            self.theme_manager.register_themeable_widget(self.console_widget)

        index = tab_widget.indexOf(self.console_widget)
        if show and index == -1:
            tab_widget.addTab(self.console_widget, "\U0001f5a5\ufe0f " + _("Console"))
            tab_bar = tab_widget.tabBar()
            if tab_bar is not None:
                tab_bar.moveTab(
                    tab_widget.indexOf(self.console_widget), tab_widget.count() - 1
                )
        elif not show and index != -1:
            tab_widget.removeTab(index)

    def _update_selected_server(self, server: dict[str, Any]) -> None:
        """Update the currently selected server in preferences."""
        server_name = server.get("name", _("Unknown"))
        server_id = server.get("id")
        server_ip = server.get("ip")
        server_port = server.get("port")

        self.preferences_controller.set("server_id", server_id)
        self.preferences_controller.set("server_name", server_name)
        self.preferences_controller.set("server_ip", server_ip)
        self.preferences_controller.set("server_port", server_port)
