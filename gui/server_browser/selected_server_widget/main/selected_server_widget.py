"""Selected Server Widget — View for displaying and managing the selected DayZ server."""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import pyqtSignal as Signal
from PyQt6.QtWidgets import (
    QLabel,
    QWidget,
)

from core.controllers.launcher_controller import ILauncherController
from core.interfaces.infrastructure_interfaces import (
    IExternalLinkService,
    IPreferencesController,
    IServerManagerService,
)
from core.interfaces.mod_interfaces import (
    IModBusinessLogicService,
    IModMetadataProvider,
)
from core.interfaces.steam_interfaces import ISteamIntegrationService
from gui.common.mod_info_manager import ModInfoManager
from gui.server_browser.selected_server_cache import (
    ISelectedServerCache,
    SelectedServerCache,
)
from gui.server_browser.selected_server_components import (
    DistanceCalculator,
    FavoritesManager,
    IDistanceCalculator,
    IFavoritesManager,
    ILaunchManager,
    IServerDataRefresher,
    LaunchManager,
    SelectedServerController,
    ServerDataRefresher,
    ServerDisplayManager,
    ServerModQueryService,
)
from gui.server_browser.selected_server_components.current_server_data import (
    CurrentServerData,
)
from gui.server_browser.selected_server_validator import (
    ISelectedServerValidator,
    SelectedServerValidator,
)
from gui.server_browser.server_browser_services import ServerBrowserServices
from gui.theme.colors import current_palette
from gui.theming.theme_manager import IThemeManager

from ..actions_section import ActionsSection
from ..mod_section import ModSection
from ..server_info_section import ServerInfoSection
from ..url_helpers import URLHelpers
from .base_mixin import SelectedServerWidgetBase
from .controller_slot_mixin import ControllerSlotMixin
from .launch_mixin import LaunchMixin
from .mod_query_mixin import ModQueryMixin
from .server_selection_mixin import ServerSelectionMixin
from .ui_helpers_mixin import UIHelpersMixin

if TYPE_CHECKING:
    from core.interfaces.geolocation_interfaces import IGeolocationService
    from core.interfaces.mod_interfaces import IWorkshopModDisplayService
    from core.interfaces.server_interfaces import (
        IA2SQueryLockManager,
        IModListApiService,
    )
from .ui_setup_mixin import UISetupMixin

__all__ = ["SelectedServerWidget"]


class SelectedServerWidget(
    UISetupMixin,
    ControllerSlotMixin,
    ServerSelectionMixin,
    ModQueryMixin,
    LaunchMixin,
    UIHelpersMixin,
    SelectedServerWidgetBase,
    QWidget,
):
    """Selected Server Widget — View component.

    Displays server details, mod list, and launch controls. Business logic
    is delegated to SelectedServerController; UI state is managed by
    CurrentServerData.
    """

    server_saved = Signal()
    server_data_updated = Signal(
        dict
    )  # Emitted when server data is refreshed (mods, players...)
    a2s_lock_state_changed = Signal(bool)  # Signal to notify A2S lock state changes
    cleanup_unused_mods_requested = (
        Signal()
    )  # Emitted when the user asks to clean unused mods after a favorite removal

    # Access to the selected server state. All reads
    # and writes are delegated to the encapsulated CurrentServerData
    # holder.

    # Type annotations for dynamically created labels
    server_name_label: QLabel
    rank_label: QLabel
    player_count_label: QLabel
    game_address_label: QLabel
    query_address_label: QLabel
    mods_label: QLabel
    map_label: QLabel
    version_label: QLabel
    environment_label: QLabel
    vac_label: QLabel
    password_label: QLabel
    distance_label: QLabel
    time_label: QLabel
    motd_caption_label: QLabel
    motd_label: QLabel

    # Type annotations for injected services
    workshop_display_service: IWorkshopModDisplayService
    mod_business_logic: IModBusinessLogicService | None
    _external_link_service: IExternalLinkService | None

    def __init__(
        self,
        preferences_controller: IPreferencesController,
        launcher_controller: ILauncherController,
        a2s_query_service: Any,
        mod_metadata_provider: IModMetadataProvider,
        steam_integration_service: ISteamIntegrationService,
        server_manager_service: IServerManagerService,
        ip_geolocation_service: IGeolocationService | None = None,
        theme_manager: IThemeManager | None = None,
        workshop_display_service: IWorkshopModDisplayService | None = None,
        mod_business_logic: IModBusinessLogicService | None = None,
        external_link_service: IExternalLinkService | None = None,
        a2s_query_lock_manager: IA2SQueryLockManager | None = None,
        parent: QWidget | None = None,
        services: ServerBrowserServices | None = None,
    ) -> None:
        """Initialize the SelectedServerWidget."""
        super().__init__(parent)

        # Optional services resolved from the application context by the
        # parent tab. Each falls back to a local instance or None below.
        mod_list_api_service = (
            services.mod_list_api_service if services is not None else None
        )

        # theme_manager: constructor param or context-resolved service;
        # a local instance would never receive apply_theme() calls.
        if theme_manager:
            self.theme_manager = theme_manager
        elif services is not None and services.theme_manager is not None:
            self.theme_manager = services.theme_manager
        else:
            raise ValueError(
                "SelectedServerWidget requires a theme_manager "
                "(constructor argument or services.theme_manager)"
            )

        # Register self to receive theme updates
        self.theme_manager.register_themeable_widget(self)

        # workshop_display_service: constructor-injected or context-resolved
        resolved_workshop_display = workshop_display_service
        if resolved_workshop_display is None and services is not None:
            resolved_workshop_display = services.workshop_mod_display_service
        if resolved_workshop_display is None:
            raise ValueError(
                "workshop_display_service is required: pass it directly or "
                "via ServerBrowserServices"
            )
        self.workshop_display_service = resolved_workshop_display

        # mod_business_logic: constructor-injected or context-resolved
        if mod_business_logic:
            self.mod_business_logic = mod_business_logic
        elif services is not None:
            self.mod_business_logic = services.mod_business_logic_service
        else:
            self.mod_business_logic = None

        # external_link_service: constructor-injected or context-resolved
        if external_link_service:
            self._external_link_service = external_link_service
        elif services is not None:
            self._external_link_service = services.external_link_service
        else:
            self._external_link_service = None

        # preferences_controller already injected; alias
        self._preferences_controller_for_links = preferences_controller

        # Keep View-level collaborators
        self.display_manager: ServerDisplayManager | None = None
        self.launch_manager: ILaunchManager = LaunchManager(
            steam_integration_service,
            launcher_controller,
            preferences_controller,
        )
        self.favorites_manager: IFavoritesManager = FavoritesManager(
            server_manager_service,
            launcher_controller,
            preferences_controller=preferences_controller,
            theme_manager=self.theme_manager,
            parent=self,
            on_cleanup_requested=self.cleanup_unused_mods_requested.emit,
        )

        # Initialize mod info manager
        self.mod_info_manager = ModInfoManager(
            mod_metadata_provider,
            self.workshop_display_service,
            steam_integration_service,
            current_palette(),
        )

        self.preferences_controller = preferences_controller
        self.launcher_controller = launcher_controller
        self.a2s_query_service = a2s_query_service
        self.steam_integration_service = steam_integration_service
        self.server_manager_service = server_manager_service
        self.ip_geolocation_service = ip_geolocation_service

        self._current_server_data = CurrentServerData()

        # Monotonic sequence counter for mod-query results.
        self._mod_query_sequence: int = 0
        # Rank shown for the current selection, kept across refreshes.
        self._last_display_rank: int | None = None

        # Mod list API service for querying DZSA/Steam/BattleMetrics
        self._mod_list_api_service: IModListApiService | None = None

        # Initialize cache manager and validator
        self._cache: ISelectedServerCache = SelectedServerCache()
        self._validator: ISelectedServerValidator = SelectedServerValidator()

        # Keep UI-level collaborators (used by worker methods in this View)
        resolved_lock_manager = a2s_query_lock_manager
        if resolved_lock_manager is None and services is not None:
            resolved_lock_manager = services.a2s_query_lock_manager
        if resolved_lock_manager is None:
            raise ValueError(
                "a2s_query_lock_manager is required: pass it directly or "
                "via ServerBrowserServices"
            )
        self._lock_manager = resolved_lock_manager
        self.mod_query_service: ServerModQueryService = ServerModQueryService(
            a2s_query_service, steam_integration_service, preferences_controller
        )
        self.mod_query_service.server_offline_signal.connect(
            self._show_offline_server_dialog
        )
        self.mod_query_service.mod_query_progress_signal.connect(
            self._on_mod_query_progress
        )
        self.data_refresher: IServerDataRefresher = ServerDataRefresher(
            launcher_controller
        )
        self.distance_calculator: IDistanceCalculator = DistanceCalculator(
            preferences_controller,
            ip_geolocation_service,
            country_resolver=(
                services.country_resolver if services is not None else None
            ),
        )

        # Initialize the controller
        self._controller = SelectedServerController(parent=self)
        self._update_sequence = 0

        # Initialize UI sections
        self._server_info_section = ServerInfoSection()
        self._actions_section = ActionsSection()
        self._mod_section = ModSection(
            self.mod_query_service, self._lock_manager, mod_list_api_service
        )
        self._url_helpers = URLHelpers(
            self._external_link_service,
            preferences_controller,
            self._on_battlemetrics_url_resolved,
            self._on_battlemetrics_url_resolve_error,
            lambda: self._current_selected_server_full_data,
            self.steam_integration_service,
        )

        # Set up labels from server info section BEFORE _setup_ui
        self.server_name_label = self._server_info_section.get_server_name_label()
        self.rank_label = self._server_info_section.rank_label
        self.player_count_label = self._server_info_section.player_count_label
        self.game_address_label = self._server_info_section.game_address_label
        self.query_address_label = self._server_info_section.query_address_label
        self.mods_label = self._server_info_section.mods_label
        self.map_label = self._server_info_section.map_label
        self.version_label = self._server_info_section.version_label
        self.environment_label = self._server_info_section.environment_label
        self.vac_label = self._server_info_section.vac_label
        self.password_label = self._server_info_section.password_label
        self.distance_label = self._server_info_section.get_distance_label()
        self.time_label = self._server_info_section.time_label
        self.motd_caption_label = self._server_info_section.motd_caption_label
        self.motd_label = self._server_info_section.motd_label

        self._setup_ui()
        self._connect_controller_signals()
        self.destroyed.connect(self._cleanup_controller_signals)

        # Set up button references from actions section
        self.save_server_button = self._actions_section.get_save_server_button()
        self.refresh_infos_button = self._actions_section.get_refresh_infos_button()
        self.find_mods_button = self._actions_section.get_find_mods_button()
        self.launch_steam_button = self._actions_section.get_launch_steam_button()
        self.actions_frame = self._actions_section.get_actions_frame()

        # Wire up button references to mod section
        find_mods_button = self._actions_section.get_find_mods_button()
        refresh_infos_button = self._actions_section.get_refresh_infos_button()
        if find_mods_button and refresh_infos_button:
            self._mod_section.set_buttons(find_mods_button, refresh_infos_button)

    @property
    def _current_selected_server_full_data(self) -> dict[str, Any] | None:
        """Get the current full server data (live reference)."""
        return self._current_server_data.get()

    @_current_selected_server_full_data.setter
    def _current_selected_server_full_data(self, server: dict[str, Any] | None) -> None:
        """Set (or clear with None) the current full server data."""
        self._current_server_data.set(server)

    def _cleanup_controller_signals(self) -> None:
        """Clean up Qt signal connections to prevent dangling callbacks.

        Called via the ``destroyed`` signal (emitted by Qt when the C++
        object is being destroyed), ensuring the Qt objects are still
        valid at cleanup time.
        """
        controller = getattr(self, "_controller", None)
        if controller is None:
            return
        for signal, slot in (
            (controller.server_selected, self._on_controller_server_selected),
            (
                controller.server_save_requested,
                self._on_controller_server_save_requested,
            ),
            (
                controller.launch_steam_requested,
                self._on_controller_launch_steam_requested,
            ),
            (
                controller.external_link_requested,
                self._on_controller_external_link_requested,
            ),
        ):
            with contextlib.suppress(RuntimeError, TypeError):
                signal.disconnect(slot)
