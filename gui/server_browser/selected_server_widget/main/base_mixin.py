"""Shared base for SelectedServerWidget mixins.

Declares the instance attributes that mixins rely on, so static
type checkers (mypy/pyright) can resolve attribute access on ``self``.

Data attributes are typed with their concrete types. Cross-mixin
methods are declared as stubs with their actual signatures so
``self.<name>(...)`` type-checks across mixins.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from PyQt6.QtWidgets import QPushButton

    from core.controllers.launcher_controller import ILauncherController
    from core.interfaces.geolocation_interfaces import IGeolocationService
    from core.interfaces.infrastructure_interfaces import (
        IExternalLinkService,
        IPreferencesController,
        IServerManagerService,
    )
    from core.interfaces.mod_interfaces import (
        IModBusinessLogicService,
        IModMetadataProvider,
        IWorkshopModDisplayService,
    )
    from core.interfaces.server_interfaces import (
        IA2SQueryLockManager,
        IModListApiService,
    )
    from core.interfaces.steam_interfaces import ISteamIntegrationService
    from gui.common.mod_info_manager import ModInfoManager
    from gui.common.theme_manager import IThemeManager
    from gui.server_browser.components import SelectedServerController
    from gui.server_browser.components.current_server_data import (
        CurrentServerData,
    )
    from gui.server_browser.selected_server_cache import ISelectedServerCache
    from gui.server_browser.selected_server_components import (
        IDistanceCalculator,
        IFavoritesManager,
        ILaunchManager,
        IServerDataRefresher,
        ServerDisplayManager,
        ServerModQueryService,
    )
    from gui.server_browser.selected_server_validator import (
        ISelectedServerValidator,
    )
    from gui.server_browser.selected_server_widget.actions_section import (
        ActionsSection,
    )
    from gui.server_browser.selected_server_widget.mod_section import ModSection
    from gui.server_browser.selected_server_widget.server_info_section import (
        ServerInfoSection,
    )
    from gui.server_browser.selected_server_widget.url_helpers import URLHelpers


class SelectedServerWidgetBase:
    """Base declaring shared attributes for all mixins."""

    # Injected services
    preferences_controller: IPreferencesController
    launcher_controller: ILauncherController
    a2s_query_service: Any
    mod_metadata_provider: IModMetadataProvider
    steam_integration_service: ISteamIntegrationService
    server_manager_service: IServerManagerService
    ip_geolocation_service: IGeolocationService | None
    theme_manager: IThemeManager
    workshop_display_service: IWorkshopModDisplayService
    mod_business_logic: IModBusinessLogicService | None
    _external_link_service: IExternalLinkService | None

    # Collaborators
    display_manager: ServerDisplayManager | None
    launch_manager: ILaunchManager
    favorites_manager: IFavoritesManager
    mod_info_manager: ModInfoManager
    _controller: SelectedServerController
    _mod_list_api_service: IModListApiService | None
    _cache: ISelectedServerCache
    _validator: ISelectedServerValidator
    _lock_manager: IA2SQueryLockManager
    mod_query_service: ServerModQueryService
    data_refresher: IServerDataRefresher
    distance_calculator: IDistanceCalculator

    # UI sections
    _server_info_section: ServerInfoSection
    _actions_section: ActionsSection
    _mod_section: ModSection
    _url_helpers: URLHelpers

    # UI widgets
    server_name_label: Any
    rank_label: Any
    player_count_label: Any
    game_address_label: Any
    query_address_label: Any
    mods_label: Any
    map_label: Any
    version_label: Any
    environment_label: Any
    vac_label: Any
    password_label: Any
    distance_label: Any
    time_label: Any
    motd_caption_label: Any
    motd_label: Any
    save_server_button: QPushButton | None
    refresh_infos_button: QPushButton | None
    find_mods_button: QPushButton | None
    launch_steam_button: QPushButton | None
    actions_frame: Any

    # State
    _current_server_data: CurrentServerData
    _mod_query_sequence: int
    _update_sequence: int
    _last_display_rank: int | None
    _preferences_controller_for_links: IPreferencesController

    # Qt signals (declared in main class)
    server_saved: Any
    server_data_updated: Any
    a2s_lock_state_changed: Any

    # Computed property (delegates to _current_server_data)
    _current_selected_server_full_data: Any

    # Cross-mixin methods (resolved via MRO at runtime): each is
    # implemented by exactly one mixin; the stubs only declare the
    # signatures so self.<name>(...) type-checks across mixins.
    def _on_controller_server_selected(self, server: dict[str, Any]) -> None: ...

    def _on_controller_server_save_requested(self, server: dict[str, Any]) -> None: ...

    def _on_controller_launch_steam_requested(self) -> None: ...

    def _on_controller_external_link_requested(self, url: str) -> None: ...

    def _setup_ui(self) -> None: ...

    def _create_server_group(self) -> Any: ...

    def _create_server_name_layout(self) -> Any: ...

    def _create_details_frame(self) -> Any: ...

    def _create_actions_frame(self) -> Any: ...

    def _apply_favorite_style(self, _server: dict[str, Any]) -> None: ...

    _final_mod_ids: Any

    def _reset_mod_query_buttons(self) -> None: ...

    def _next_mod_query_seq(self) -> int:
        return 0

    def _is_mod_query_seq_current(self, seq: int) -> bool:
        return False

    def _make_stale_filtered_callback(
        self, callback: Callable[[Any], None], seq: int
    ) -> Callable[[Any], None]:
        return lambda _result: None

    def update_selected_server(
        self, server: dict[str, Any], display_rank: int | None = None
    ) -> bool:
        """Update the displayed server and refresh its data."""
        return False

    def update_selected_server_cached_only(
        self, server: dict[str, Any], display_rank: int | None = None
    ) -> bool:
        """Update the displayed server from cached data only."""
        return False

    def _display_cached_server_data(
        self, server: dict[str, Any], display_rank: int | None
    ) -> None: ...

    def _update_favorite_button(self, server: dict[str, Any]) -> None: ...

    def _should_refresh_server_cache(self, server_id: str) -> bool:
        return False

    def _start_server_update_worker(
        self, server: dict[str, Any], display_rank: int | None
    ) -> None: ...

    def update_theme(self) -> None:
        """Re-apply the current theme to the widget."""
        ...

    def _display_initial_server_data(
        self, server: dict[str, Any], display_rank: int | None
    ) -> None: ...

    def _disable_buttons_during_update(self) -> None: ...

    def _enable_buttons_after_update(self) -> None: ...

    def _update_server_worker(
        self, server: dict[str, Any], display_rank: int | None, **_: Any
    ) -> dict[str, Any]:
        return {}

    def _on_server_update_finished(self, server: dict[str, Any]) -> None: ...

    def _on_server_update_error(
        self, error_tuple: tuple[type, BaseException, Any]
    ) -> None: ...

    def _on_refresh_infos_clicked(self) -> None: ...

    def _on_find_mods_clicked(self) -> None: ...

    def _on_mods_query_finished(self, server: dict[str, Any]) -> None: ...

    def _on_mods_query_error(
        self, error_tuple: tuple[type, BaseException, Any]
    ) -> None: ...

    def _on_mods_api_query_finished(self, result: object) -> None: ...

    def _on_mods_api_query_error(
        self, error_tuple: tuple[type, BaseException, Any]
    ) -> None: ...

    def on_favorites_changed(self) -> None:
        """Refresh the favorite button state."""
        ...

    def _on_mod_query_progress(self, status: str, message: str) -> None: ...

    def _show_offline_server_dialog(self, server_id: str) -> None: ...

    def _on_battlemetrics_url_resolved(self, resolved_url: str) -> None: ...

    def _on_battlemetrics_url_resolve_error(
        self, error_tuple: tuple[type, BaseException, Any]
    ) -> None: ...

    def _open_url_external(self, url: str) -> None: ...

    @staticmethod
    def _safe_set_enabled(widget: QPushButton, enabled: bool) -> None: ...

    @staticmethod
    def _safe_set_tooltip(widget: QPushButton, tooltip: str) -> None: ...

    def request_launch_preparation(self) -> None:
        """Start launch preparation for the selected server."""
        ...

    def request_final_connect(self) -> None:
        """Execute the final game launch after preparation."""
        ...

    def cancel_launch_preparation(self) -> None:
        """Cancel the launch preparation in progress, if any."""
        ...

    def request_cancel_after_current_download(self) -> None:
        """Stop the preparation once the current mod download finishes."""
        ...

    def _on_save_server_clicked(self) -> None: ...

    def _on_server_name_link_clicked(self, url: str) -> None: ...

    def _on_motd_link_clicked(self, url: str) -> None: ...

    def _on_launch_steam_clicked(self) -> None: ...

    def _connect_controller_signals(self) -> None: ...
