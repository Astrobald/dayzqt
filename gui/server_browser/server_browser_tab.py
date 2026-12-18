"""Server Browser Tab - Main Server Interface.

Main tab widget containing the entire server browser interface.
Coordinates all server browsing components and provides unified user experience.
"""

from __future__ import annotations

import contextlib
import re
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QEvent, QObject, Qt, QTimer
from PyQt6.QtCore import pyqtSignal as Signal
from PyQt6.QtCore import pyqtSlot as Slot
from PyQt6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QLabel,
    QProgressBar,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from core.config.default_config import DefaultConfig
from core.controllers.launcher_controller import ILauncherController
from core.i18n import _
from core.interfaces.infrastructure_interfaces import (
    IPreferencesController,
    IServerManagerService,
)
from core.interfaces.mod_interfaces import IModMetadataProvider
from core.interfaces.server_interfaces import IServerSource
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.utils.safe_logging import get_safe_logger
from gui.common.dialog_factory import DialogFactory
from gui.common.theme_manager import IThemeManager
from gui.server_browser.server_manager import ServerManager

from .direct_connect_dialog import DirectConnectDialog
from .direct_connect_utils import build_direct_connect_server
from .selected_server_widget import SelectedServerWidget
from .server_browser_controller import IServerBrowserController, ServerBrowserController
from .server_browser_pagination_mixin import ServerBrowserPaginationMixin
from .server_browser_panels import (
    SelectedServerPanel,
    ServerBrowserLeftPanel,
    ServerBrowserTablePanel,
    ServerModsPanel,
)
from .server_browser_services import ServerBrowserServices
from .server_browser_window_mixin import ServerBrowserWindowMixin
from .server_filters_widget import ServerFiltersWidget
from .server_mods_list_widget import ServerModsListWidget
from .server_search_widget import ServerSearchWidget
from .server_table_widget import ServerTableWidget

if TYPE_CHECKING:
    from core.interfaces.server_interfaces import (
        IAsyncA2SQueryService as A2SQueryService,
    )

# Create a module-level logger
logger = get_safe_logger(__name__)


class ServerBrowserTab(
    ServerBrowserPaginationMixin,
    ServerBrowserWindowMixin,
    QWidget,
):  # pylint: disable=too-many-instance-attributes
    """Server Browser Tab - Main Interface for DayZ Server Browsing."""

    server_selected = Signal(dict)
    server_count_changed = Signal(int, int)  # filtered_count, total_count
    cleanup_unused_mods_requested = (
        Signal()
    )  # forwarded from the selected server widget

    def __init__(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        server_source: IServerSource,
        preferences_controller: IPreferencesController,
        launcher_controller: ILauncherController,
        server_manager_service: IServerManagerService,
        a2s_query_service: A2SQueryService,
        mod_metadata_provider: IModMetadataProvider,
        steam_integration_service: ISteamIntegrationService,
        theme_manager: IThemeManager,  # Accept theme_manager here
        ctx: Any = None,
        parent: QWidget | None = None,
    ) -> None:
        """Initialize the ServerBrowserTab."""
        super().__init__(parent)
        self._services = ServerBrowserServices.resolve(ctx)
        self.server_source = server_source
        self.preferences_controller = preferences_controller
        self.launcher_controller = launcher_controller
        self.server_manager_service = server_manager_service
        self.a2s_query_service = a2s_query_service
        self.mod_metadata_provider = mod_metadata_provider
        self.steam_integration_service = steam_integration_service
        self.theme_manager = theme_manager  # Store theme_manager
        self._is_first_show = True
        self._a2s_locked = False
        # Load left panel visibility from preferences
        self._left_panel_visible = self.preferences_controller.get(
            "left_panel_visible", True
        )
        # Load mods list visibility from preferences
        self._mods_list_visible = self.preferences_controller.get(
            "mods_list_visible", True
        )

        self.controller: IServerBrowserController = self._create_controller()

        self._setup_ui()
        self._restore_filters()
        self._connect_controller_callbacks()
        # Connect the server manager to the filters widget for country updates
        self.controller.server_manager.server_filters_widget = (
            self.server_filters_widget
        )
        # Lazy loading: load only initial page of servers at startup
        lazy_loading_enabled = self.preferences_controller.get(
            "lazy_loading_enabled", True
        )
        if lazy_loading_enabled:
            initial_limit = self.preferences_controller.get(
                "initial_server_load_limit", DefaultConfig.INITIAL_SERVER_LOAD_LIMIT
            )
            self.controller.load_servers_from_cache(limit=initial_limit)
            logger.info(f"Lazy loading enabled: loading first {initial_limit} servers")
        else:
            self.controller.load_servers_from_cache()
        self.setup_auto_refresh()
        self.refresh_button.setToolTip(self._refresh_tooltip_base())

        self.installEventFilter(self)

    @property
    def server_search_widget(self) -> ServerSearchWidget:
        """Access the search widget."""
        return self.left_panel.server_search_widget

    @property
    def server_filters_widget(self) -> ServerFiltersWidget:
        """Access the filters widget."""
        return self.left_panel.server_filters_widget

    @property
    def server_list_tab(self) -> ServerTableWidget:
        """Access the server table widget."""
        return self.table_panel.server_list_tab

    @property
    def selected_server_widget(self) -> SelectedServerWidget:
        """Access the selected server widget."""
        return self.selected_server_panel.widget

    @property
    def server_mods_list_widget(self) -> ServerModsListWidget:
        """Access the server mods list widget."""
        return self.mods_panel.widget

    @property
    def refresh_button(self) -> QPushButton:
        """Access the refresh button."""
        return self.table_panel.refresh_button

    @property
    def previous_page_button(self) -> QPushButton:
        """Access the previous page button."""
        return self.table_panel.previous_page_button

    @property
    def page_label(self) -> QLabel:
        """Access the page label."""
        return self.table_panel.page_label

    @property
    def next_page_button(self) -> QPushButton:
        """Access the next page button."""
        return self.table_panel.next_page_button

    @property
    def progress_bar(self) -> QProgressBar:
        """Access the progress bar."""
        return self.table_panel.progress_bar

    def _restore_filters(self) -> None:
        """Restore filter state from preferences."""
        try:
            self.server_filters_widget.restore_filters()
        except (AttributeError, RuntimeError, OSError) as e:
            logger.warning(f"Could not restore filter state: {e}")

    @property
    def hide_panel_button(self) -> Any:
        """Access the hide panel button."""
        return self.table_panel.hide_panel_button

    @property
    def show_panel_button(self) -> Any:
        """Access the show panel button."""
        return self.table_panel.show_left_panel_button

    def closeEvent(self, a0: QCloseEvent | None) -> None:
        """Handle the window close event."""
        try:
            self.server_filters_widget.save_filters()
            self.preferences_controller.save_config()
        except (AttributeError, RuntimeError, OSError) as e:
            logger.warning(f"Could not save filter state: {e}")
        self.controller.cleanup()
        super().closeEvent(a0)

    def eventFilter(self, a0: QObject | None, a1: QEvent | None) -> bool:
        """Filter events to handle first show for auto-refresh."""
        if a0 is self and a1 and a1.type() == QEvent.Type.Show and self._is_first_show:
            self._is_first_show = False
            force_refresh = self.preferences_controller.get(
                "force_refresh_on_startup", False
            )
            use_cache = self.preferences_controller.get("server_cache_enabled", True)

            if not use_cache or force_refresh:
                self.controller.refresh_servers(force_refresh=True)
        return super().eventFilter(a0, a1)

    def _create_controller(self) -> IServerBrowserController:
        """Create and configure the server browser controller."""
        ip_geolocation_service = self._services.ip_geolocation_service

        assert (
            self._services.server_filter_service is not None
        ), "server_filter_service required"

        server_manager = ServerManager(
            server_source=self.server_source,
            preferences_controller=self.preferences_controller,
            launcher_controller=self.launcher_controller,
            a2s_query_service=self.a2s_query_service,
            mod_metadata_provider=self.mod_metadata_provider,
            steam_integration_service=self.steam_integration_service,
            server_manager_service=self.server_manager_service,
            ip_geolocation_service=ip_geolocation_service,
            country_resolver=self._services.country_resolver,
            sortable_columns=[1, 2, 3, 4, 5, 6],
            page_size=self._server_page_size(),
        )

        server_manager.refresh_requested.connect(self.auto_refresh)

        return ServerBrowserController(
            server_source=self.server_source,
            preferences_controller=self.preferences_controller,
            server_manager_service=self.server_manager_service,
            server_manager=server_manager,
            mod_list_api_service=self._services.mod_list_api_service,
            battlemetrics_api_client=self._services.battlemetrics_api_client,
            cache_service=self._services.servers_cache_service,
            mod_business_logic_service=self._services.mod_business_logic_service,
            recent_visits_store=self._services.recent_visits_store,
            a2s_query_service=self.a2s_query_service,
            server_filter_service=self._services.server_filter_service,
            async_runtime=self._services.async_runtime,
        )

    def _connect_controller_callbacks(self) -> None:
        """Connect controller signals to UI update methods."""
        self.controller.signals.servers_updated.connect(self._update_server_list)
        self.controller.signals.server_info_updated.connect(
            self.server_list_tab.update_server_row
        )
        self.controller.signals.page_info_updated.connect(self._update_page_label)
        self.controller.signals.status_updated.connect(self._update_status_text)
        self.controller.signals.refresh_started.connect(self._on_refresh_started)
        self.controller.signals.refresh_finished.connect(self._on_refresh_finished)
        self.controller.signals.refresh_progress.connect(self._on_refresh_progress)
        self.controller.signals.battlemetrics_subscription_blocked.connect(
            self._on_battlemetrics_subscription_blocked
        )
        self.controller.signals.geolocation_updated.connect(
            self.server_list_tab.update_server_country
        )
        self.controller.signals.error_occurred.connect(
            self.server_list_tab.show_error_state
        )

    def _build_left_panel(self) -> ServerBrowserLeftPanel:
        """Build the left panel containing search and filters.

        Returns:
            Configured ServerBrowserLeftPanel instance.

        """
        panel = ServerBrowserLeftPanel(
            preferences_controller=self.preferences_controller,
            launcher_controller=self.launcher_controller,
            server_manager_service=self.server_manager_service,
            parent=self,
            map_filter_service=self._services.map_filter_service,
            mod_filter_service=self._services.mod_filter_service,
        )
        panel.server_selected_from_search.connect(self._on_server_selected_from_search)
        panel.direct_connect_requested.connect(self._on_direct_connect_requested)
        panel.filters_changed.connect(self._on_filters_changed)
        panel.clear_filters_requested.connect(self._on_clear_filters_requested)
        panel.hide_panel_requested.connect(self._hide_left_panel)
        panel.show_panel_requested.connect(self._show_left_panel)
        return panel

    def _build_table_panel(self) -> ServerBrowserTablePanel:
        """Build the center panel containing table, pagination, and progress.

        Returns:
            Configured ServerBrowserTablePanel instance.

        """
        panel = ServerBrowserTablePanel(
            preferences_controller=self.preferences_controller,
            server_manager_service=self.server_manager_service,
            theme_manager=self.theme_manager,
            parent=self,
            country_resolver=self._services.country_resolver,
        )
        panel.server_selected_from_table.connect(self._on_server_selected_from_table)
        panel.server_selected_cached.connect(self._on_server_selected_cached)
        panel.clear_filters_requested.connect(self._on_clear_filters_requested)
        panel.header_clicked.connect(self._on_header_clicked)
        panel.favorites_changed.connect(self._on_favorites_changed)
        panel.load_requested.connect(self.manual_refresh)
        panel.server_list_tab.retry_requested.connect(self.manual_refresh)
        panel.server_launch_requested.connect(self._on_server_launch_requested)
        panel.previous_page_requested.connect(self._previous_page)
        panel.next_page_requested.connect(self._next_page)
        return panel

    def _build_selected_server_panel(self) -> SelectedServerPanel:
        """Build the selected server panel.

        Returns:
            Configured SelectedServerPanel instance.

        """
        panel = SelectedServerPanel(
            preferences_controller=self.preferences_controller,
            launcher_controller=self.launcher_controller,
            a2s_query_service=self.a2s_query_service,
            mod_metadata_provider=self.mod_metadata_provider,
            steam_integration_service=self.steam_integration_service,
            server_manager_service=self.server_manager_service,
            ip_geolocation_service=self._services.ip_geolocation_service,
            theme_manager=self.theme_manager,
            workshop_display_service=self._services.workshop_mod_display_service,
            mod_business_logic=self._services.mod_business_logic_service,
            external_link_service=self._services.external_link_service,
            parent=self,
            services=self._services,
        )
        panel.widget.server_saved.connect(self._on_server_saved)
        panel.widget.cleanup_unused_mods_requested.connect(
            self.cleanup_unused_mods_requested.emit
        )
        panel.widget.server_data_updated.connect(self.server_list_tab.update_server_row)
        panel.widget.server_data_updated.connect(self._on_server_data_updated)
        panel.widget.a2s_lock_state_changed.connect(self._on_a2s_lock_state_changed)
        return panel

    def _build_mods_panel(self) -> ServerModsPanel:
        """Build the server mods panel.

        Returns:
            Configured ServerModsPanel instance.

        """
        workshop_display_service = self._services.workshop_mod_display_service
        theme_manager = self._services.theme_manager or self.theme_manager
        mod_management_controller = self._services.mod_management_controller
        mod_lock_service = self._services.mod_lock_service

        assert (
            workshop_display_service is not None
        ), "workshop_mod_display_service required"

        panel = ServerModsPanel(
            mod_metadata_provider=self.mod_metadata_provider,
            steam_integration_service=self.steam_integration_service,
            workshop_display_service=workshop_display_service,
            preferences_controller=self.preferences_controller,
            mod_management_controller=mod_management_controller,
            theme_manager=theme_manager,
            launcher_controller=self.launcher_controller,
            mod_lock_service=mod_lock_service,
            async_runtime=self._services.async_runtime,
            parent=self,
        )
        return panel

    def _setup_ui(self) -> None:
        """Initialize the user interface for the server browser tab."""
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)

        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.setChildrenCollapsible(False)

        self.left_widget = QWidget()
        self.left_widget.setMinimumWidth(DefaultConfig.PANEL_LEFT_MIN_WIDTH)
        self.left_widget.setMaximumWidth(DefaultConfig.PANEL_LEFT_MAX_WIDTH)
        left_layout = QVBoxLayout(self.left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)

        self.left_panel = self._build_left_panel()
        left_layout.addWidget(self.left_panel)
        # A short window makes the row layout squeeze its items below their
        # size hint, which deforms the search and filter fields. Pinning the
        # natural height turns the panel into an immovable minimum, so the
        # expanding center column absorbs the deficit instead. Only the height
        # is pinned: the width stays bounded by the min/max set above so the
        # panel keeps a resize handle without masking the central column.
        self.left_panel.setMinimumHeight(self.left_panel.sizeHint().height())
        splitter.addWidget(self.left_widget)

        center_widget = QWidget()
        center_widget.setMinimumWidth(DefaultConfig.MAIN_WINDOW_MIN_WIDTH // 3)
        center_layout = QVBoxLayout(center_widget)
        center_layout.setContentsMargins(5, 0, 5, 0)

        self.table_panel = self._build_table_panel()
        center_layout.addWidget(self.table_panel)

        # Connect show/hide buttons from table panel to hide/show methods
        self.table_panel.show_left_panel_button.clicked.connect(self._show_left_panel)
        self.table_panel.hide_panel_requested.connect(self._hide_left_panel)
        self.table_panel.show_mods_button.clicked.connect(self._show_mods_list)
        self.table_panel.hide_mods_requested.connect(self._hide_mods_list)

        self.selected_server_panel = self._build_selected_server_panel()
        center_layout.addWidget(self.selected_server_panel)

        splitter.addWidget(center_widget)

        # Right panel - Server mods list
        self.right_widget = QWidget()
        self.right_widget.setMinimumWidth(DefaultConfig.PANEL_RIGHT_MIN_WIDTH)
        self.right_widget.setMaximumWidth(DefaultConfig.PANEL_RIGHT_MAX_WIDTH)
        right_layout = QVBoxLayout(self.right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)

        self.mods_panel = self._build_mods_panel()
        right_layout.addWidget(self.mods_panel)

        splitter.addWidget(self.right_widget)

        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes(
            [
                DefaultConfig.PANEL_LEFT_MIN_WIDTH,
                DefaultConfig.MAIN_WINDOW_WIDTH
                - DefaultConfig.PANEL_LEFT_MIN_WIDTH
                - DefaultConfig.PANEL_RIGHT_MIN_WIDTH,
                DefaultConfig.PANEL_RIGHT_MIN_WIDTH,
            ]
        )

        # Restore persisted splitter sizes when available.
        saved_sizes = self.preferences_controller.get(
            "server_browser_splitter_sizes", None
        )
        if isinstance(saved_sizes, (list, tuple)) and len(saved_sizes) == 3:
            with contextlib.suppress(TypeError, ValueError):
                splitter.setSizes([int(v) for v in saved_sizes])

        def _persist_splitter_sizes() -> None:
            try:
                self.preferences_controller.set(
                    "server_browser_splitter_sizes", splitter.sizes()
                )
                self.preferences_controller.save_config()
            except (AttributeError, RuntimeError, OSError, TypeError, ValueError):
                pass

        _save_timer = QTimer(self)
        _save_timer.setSingleShot(True)
        _save_timer.setInterval(500)
        _save_timer.timeout.connect(_persist_splitter_sizes)
        splitter.splitterMoved.connect(lambda _pos, _idx: _save_timer.start())

        # Keyboard shortcuts for panel toggles.
        left_shortcut = QShortcut(QKeySequence("Ctrl+Shift+L"), self)
        left_shortcut.activated.connect(self._toggle_left_panel)
        mods_shortcut = QShortcut(QKeySequence("Ctrl+Shift+M"), self)
        mods_shortcut.activated.connect(self._toggle_mods_list)

        main_layout.addWidget(splitter)

        # Apply saved left panel visibility state
        if not self._left_panel_visible:
            self.left_widget.setVisible(False)
            self.table_panel.show_left_panel_button.setVisible(True)
            self.table_panel.hide_panel_button.setVisible(False)
        else:
            self.left_widget.setVisible(True)
            self.table_panel.show_left_panel_button.setVisible(False)
            self.table_panel.hide_panel_button.setVisible(True)

        # Apply saved mods list visibility state
        if not self._mods_list_visible:
            self.mods_panel.setVisible(False)
            self.right_widget.setVisible(False)
            self.table_panel.show_mods_button.setVisible(True)
            self.table_panel.hide_mods_button.setVisible(False)
        else:
            self.mods_panel.setVisible(True)
            self.right_widget.setVisible(True)
            self.table_panel.show_mods_button.setVisible(False)
            self.table_panel.hide_mods_button.setVisible(True)

        # Wire the launch flow: right panel action button drives preparation
        # and automatic final launch through the selected server widget.
        self.selected_server_widget.launch_manager.set_progress_view(
            self.mods_panel.progress_panel
        )
        self.selected_server_widget.launch_manager.set_server_mods_widget(
            self.mods_panel.widget
        )
        self.mods_panel.launch_requested.connect(
            self.selected_server_widget.request_launch_preparation
        )
        self.mods_panel.connect_requested.connect(
            self.selected_server_widget.request_final_connect
        )
        self.mods_panel.preparation_cancelled.connect(
            self.selected_server_widget.cancel_launch_preparation
        )
        self.mods_panel.cancel_after_current_download_requested.connect(
            self.selected_server_widget.request_cancel_after_current_download
        )

    def _update_server_list(self, servers: list[dict[str, Any]]) -> None:
        """Update the server list table with new servers."""
        self.server_list_tab.set_servers(servers)
        kind = "source" if not self.controller.get_total_servers_count() else "filters"
        self.server_list_tab.set_empty_state_kind(kind)
        self._update_pagination_buttons()

    def _on_refresh_started(self) -> None:
        """Handle refresh started event."""
        self.refresh_button.setEnabled(False)
        self.previous_page_button.setEnabled(False)
        self.next_page_button.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        self.server_list_tab.setEnabled(False)

    def _on_refresh_finished(self) -> None:
        """Handle refresh finished event."""
        # Keep Refresh disabled while an A2S query still holds the lock:
        # re-enabling here would override the lock acquired mid-refresh.
        self.refresh_button.setEnabled(not self._a2s_locked)
        self.progress_bar.setVisible(False)

        self.server_list_tab.setEnabled(True)
        self._update_pagination_buttons()

    def _on_refresh_progress(self, progress: int) -> None:
        """Handle refresh progress update."""
        self.progress_bar.setValue(progress)

    def _on_battlemetrics_subscription_blocked(self) -> None:
        """Warn the user that the BattleMetrics API key was rejected.

        Emitted once per session when a server refresh fails because the
        BattleMetrics API now requires a paid subscription.
        """
        DialogFactory.warning(
            self,
            self.theme_manager,
            self.preferences_controller,
            _("BattleMetrics API Unavailable"),
            _(
                "Your BattleMetrics API key was rejected (HTTP 403).\n\n"
                "The BattleMetrics API now requires a paid subscription. "
                "Without an active subscription, the server list cannot be "
                "fetched from BattleMetrics.\n\n"
                "To keep browsing servers, switch the server list source to "
                "Steam or DayZSA in Settings, or subscribe to a BattleMetrics API plan."
            ),
        )

    def _on_a2s_lock_state_changed(self, is_locked: bool) -> None:
        """Handle A2S lock state change from SelectedServerWidget."""
        self._a2s_locked = is_locked
        if is_locked:
            # Disable buttons when A2S queries are in progress
            self.refresh_button.setEnabled(False)
            self.refresh_button.setToolTip(_("\u23f3 A2S query in progress..."))
        else:
            # Re-enable buttons when A2S queries are finished
            # Only enable if not in a global refresh state
            if self.progress_bar.isVisible():
                # Global refresh is in progress, keep buttons disabled
                return
            self.refresh_button.setEnabled(True)
            self.refresh_button.setToolTip(self._refresh_tooltip_base())

    def update_theme(self) -> None:
        """Update UI components when the theme changes."""
        if not self.theme_manager:
            return  # Early exit: no theme manager to drive updates

    def setup_auto_refresh(self) -> None:
        """Set up the auto-refresh mechanism based on preferences.

        Only the periodic timer is started here. The startup fetch is
        already owned by the cache loader (background API update on a
        cache hit, full refresh on a miss), so an immediate
        ``auto_refresh()`` call would just duplicate it milliseconds
        later.
        """
        auto_refresh_enabled = self.preferences_controller.get(
            "auto_refresh_enabled", True
        )
        self.controller.toggle_auto_refresh(auto_refresh_enabled)

    @Slot()
    def manual_refresh(self) -> None:
        """Manually refresh the server list."""
        logger.info("Manual refresh triggered by user.")
        self.controller.refresh_servers(force_refresh=True, is_auto_refresh=False)

    @Slot()
    def auto_refresh(self) -> None:
        """Perform an auto-refresh of the server list."""
        logger.info("Auto-refresh timer triggered.")
        self.controller.refresh_servers(force_refresh=False, is_auto_refresh=True)

    @Slot(dict)
    def _on_filters_changed(self, filters: dict[str, Any]) -> None:
        """Handle filter changes from the filters widget."""
        self.controller.apply_filters(filters)

    @Slot()
    def _on_clear_filters_requested(self) -> None:
        """Handle clear filters request from the filters widget."""
        self.server_filters_widget.clear_all_filters()

    def _refresh_tooltip_base(self) -> str:
        """Build the Refresh List tooltip naming the active server source."""
        source = self.preferences_controller.get(
            "server_source", DefaultConfig.SERVER_SOURCE
        )
        source_label = {
            "steam_api": "Steam API",
            "dayz_sa_launcher": "DayZ SA Launcher",
            "battlemetrics": "BattleMetrics",
        }.get(source, str(source))
        return _(
            "Re-fetch the server list from {}, bypassing the "
            "cache to get fresh data immediately."
        ).format(source_label)

    def _update_status_text(self, status_text: str) -> None:
        """Update the refresh button tooltip with status information."""
        self.refresh_button.setToolTip(
            self._refresh_tooltip_base() + "\n\n" + status_text
        )

    def _record_recent_server(self, server: dict[str, Any]) -> None:
        """Record a viewed server in the recent-visits store.

        The snapshot (players/map/ping as seen) is persisted by the store
        itself on every recorded visit; the recents filter reads the
        identity list back through the controller.
        """
        self.controller.record_recent_visit(server)

    def reconnect_to_server(self, server_id: str) -> None:
        """Select a previously visited server by its stored identity.

        Resolves the identity through the active server source and shows
        the usual not-found dialog when it cannot be resolved.
        """
        server = self.server_source.get_server_by_id(server_id)
        if server is None:
            DialogFactory.information(
                self,
                self.theme_manager,
                self.preferences_controller,
                _("Server not found"),
                _(
                    "The last visited server is no longer in the cache."
                    " Refresh the server list."
                ),
            )
            return
        self._on_server_selected_from_table(server, None)

    def clear_recent_history(self) -> None:
        """Clear the recent-visits store and refresh the active filters."""
        store = self._services.recent_visits_store
        if store is not None:
            store.clear()
        self._on_filters_changed(
            self.server_filters_widget.get_current_filters().to_dict()
        )

    @Slot(dict)
    def _on_server_selected_from_search(self, server: dict[str, Any]) -> None:
        """Handle server selection from the search widget (no rank)."""
        # Always show mods list when server is found via search
        if not self._mods_list_visible:
            self._show_mods_list()
        self._on_server_selected_from_table(server, display_rank=None)

    @Slot(dict, object)
    def _on_server_selected_from_table(
        self, server: dict[str, Any], display_rank: int | None
    ) -> None:
        """Display the selected server details and mod list."""
        if not self.selected_server_widget.update_selected_server(server, display_rank):
            return
        self._record_recent_server(server)
        self.mods_panel.update_mods(server)
        server_id = server.get("id", "")
        server_ip = server.get("ip", "")
        server_port = server.get("port", 0)
        self.server_search_widget.update_server_id_field(server_id)
        self.server_search_widget.update_server_ip_field(server_ip, server_port)
        self.server_selected.emit(server)

    @Slot(dict, object)
    def _on_server_selected_cached(
        self, server: dict[str, Any], display_rank: int
    ) -> None:
        """Display cached details for the selected server."""
        if not self.selected_server_widget.update_selected_server_cached_only(
            server, display_rank
        ):
            return
        self._record_recent_server(server)
        self.mods_panel.update_mods(server)
        server_id = server.get("id", "")
        server_ip = server.get("ip", "")
        server_port = server.get("port", 0)
        self.server_search_widget.update_server_id_field(server_id)
        self.server_search_widget.update_server_ip_field(server_ip, server_port)
        self.server_selected.emit(server)

    def set_services_available(self, available: bool) -> None:
        """Forward Steam services reachability to Steam-dependent actions."""
        self.mods_panel.set_services_available(available)

    @Slot(dict)
    def _on_server_launch_requested(self, server: dict[str, Any]) -> None:
        """Handle double-click on a server row to start launch preparation.

        Only ``request_launch_preparation`` is called here.  Preparation
        (mod validation/download) runs, and once complete the final launch
        is started automatically — the same one-step path used by the
        'Play DayZ' button.  Calling ``request_final_connect`` immediately
        would race with the still-running preparation and emit
        "Launch parameters not available." prematurely.
        """
        if not self.selected_server_widget.update_selected_server(
            server, display_rank=None
        ):
            return
        self.mods_panel.update_mods(server)
        self.server_selected.emit(server)
        # Route through the panel state machine: it arms the in-progress
        # guards and emits launch_requested, which is wired to
        # request_launch_preparation.
        self.mods_panel.start_launch()

    @Slot()
    def _on_direct_connect_requested(self) -> None:
        """Handle direct connect request from the search widget."""
        logger.debug("Received direct_connect_requested signal in ServerBrowserTab.")

        dialog = DirectConnectDialog(
            theme_manager=self.theme_manager,
            preferences_controller=self.preferences_controller,
            parent=self,
        )
        if dialog.exec() == DirectConnectDialog.DialogCode.Accepted:
            address = dialog.get_address()
            if not address:
                DialogFactory.warning(
                    self,
                    self.theme_manager,
                    self.preferences_controller,
                    _("Direct Connect"),
                    _("Address cannot be empty."),
                )
                return

            match = re.match(r"^(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}):(\d+)$", address)
            if not match:
                DialogFactory.warning(
                    self,
                    self.theme_manager,
                    self.preferences_controller,
                    _("Direct Connect"),
                    _(
                        "Invalid address format. Please use IP:Port "
                        "(e.g., 127.0.0.1:2302)."
                    ),
                )
                return

            ip, port_str = match.groups()
            try:
                port = int(port_str)
                if not 1 <= port <= 65535:
                    raise ValueError("Port out of range")
                query_port = dialog.get_query_port()
                if query_port is not None and not 1 <= query_port <= 65535:
                    raise ValueError("Query port out of range")
            except ValueError:
                DialogFactory.warning(
                    self,
                    self.theme_manager,
                    self.preferences_controller,
                    _("Direct Connect"),
                    _("Invalid port number."),
                )
                return

            logger.info(f"Attempting direct connect to {ip}:{port}...")
            # Find the server using the launcher controller
            server_data = self.launcher_controller.find_server_by_ip_port(ip, port)

            if server_data:
                logger.info(
                    f"Server '{server_data.get('name', 'Unknown')}' found. Displaying info."
                )
                server_data = dict(server_data)
                if query_port and not server_data.get("portQuery"):
                    server_data["portQuery"] = query_port
                self.select_server_programmatically(server_data)
            else:
                logger.info(
                    f"Server {ip}:{port} unknown to all sources. "
                    "Building a direct-connect entry and querying it via A2S."
                )
                self.select_server_programmatically(
                    build_direct_connect_server(ip, port, query_port)
                )

    @Slot(dict)
    def select_server_programmatically(self, server: dict[str, Any]) -> None:
        """Select a server and updates the UI as if it was selected by the user.

        This is used for functionalities like direct connect.
        """
        logger.info(
            "Programmatically selecting server: %s (%s:%s)",
            server.get("name", "Unknown"),
            server.get("ip"),
            server.get("port"),
        )
        # Update the selected server widget
        if not self.selected_server_widget.update_selected_server(
            server, display_rank=None
        ):
            return
        self.mods_panel.update_mods(server)

        # Update the search fields
        server_id = server.get("id", "")
        server_ip = server.get("ip", "")
        server_port = server.get("port", 0)
        self.server_search_widget.update_server_id_field(server_id)
        self.server_search_widget.update_server_ip_field(server_ip, server_port)

        # Emit the signal to notify the main window
        self.server_selected.emit(server)

    @Slot()
    def _on_server_saved(self) -> None:
        """Handle server saved signal from selected server widget."""
        mod_business_logic = self._services.mod_business_logic_service
        if mod_business_logic:
            mod_business_logic.invalidate_required_mods_cache()

    @Slot(dict)
    def _on_server_data_updated(self, server: dict[str, Any]) -> None:
        """Handle server data updated signal to refresh mods list."""
        self.mods_panel.update_mods(server)
        if not self._mods_list_visible:
            self._show_mods_list()

    @Slot()
    def _on_favorites_changed(self) -> None:
        """Handle favorites changed signal from server table."""
        self._on_filters_changed(
            self.server_filters_widget.get_current_filters().to_dict()
        )
