"""Shared base for SelectedServerWidget mixins.

Declares the instance attributes that mixins rely on, so static
type checkers (mypy/pyright) can resolve attribute access on ``self``.

Data attributes are typed with their concrete types. Cross-mixin
callable attributes use ``Callable`` with their actual signatures
instead of ``Any`` for better type safety.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from PyQt6.QtWidgets import QPushButton

    from core.controllers.launcher_controller import ILauncherController
    from core.interfaces.infrastructure_interfaces import (
        IExternalLinkService,
        IPreferencesController,
        IServerManagerService,
    )
    from core.interfaces.mod_interfaces import IModMetadataProvider
    from core.interfaces.steam_interfaces import ISteamIntegrationService
    from core.services.geolocation.geolocation_service.main import (
        GeolocationService as IPGeolocationService,
    )
    from core.services.mods.mod_business_logic_service.main import (
        IModBusinessLogicService,
    )
    from core.services.mods.workshop_mod_display_service import (
        WorkshopModDisplayService,
    )
    from core.services.servers.a2s_query_lock_manager import A2SQueryLockManager
    from core.services.servers.mod_list_api_service import ModListApiService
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
        IPreferencesManager,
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
    ip_geolocation_service: IPGeolocationService | None
    theme_manager: IThemeManager
    workshop_display_service: WorkshopModDisplayService | None
    mod_business_logic: IModBusinessLogicService | None
    _external_link_service: IExternalLinkService | None

    # Collaborators
    display_manager: ServerDisplayManager | None
    launch_manager: ILaunchManager
    favorites_manager: IFavoritesManager
    mod_info_manager: ModInfoManager
    preferences_manager: IPreferencesManager
    _controller: SelectedServerController
    _mod_list_api_service: ModListApiService | None
    _cache: ISelectedServerCache
    _validator: ISelectedServerValidator
    _lock_manager: A2SQueryLockManager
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

    # Cross-mixin callable attributes (resolved via MRO at runtime)
    # Typed with Callable signatures instead of Any for type safety
    _on_controller_server_selected: Callable[[dict[str, Any]], None]
    _on_controller_server_save_requested: Callable[[dict[str, Any]], None]
    _on_controller_launch_steam_requested: Callable[[], None]
    _on_controller_external_link_requested: Callable[[str], None]
    _setup_ui: Callable[[], None]
    _create_server_group: Callable[[], Any]
    _create_server_name_layout: Callable[[], Any]
    _create_details_frame: Callable[[], Any]
    _create_actions_frame: Callable[[], Any]
    _apply_favorite_style: Callable[[dict[str, Any]], None]
    _final_mod_ids: Any
    _reset_mod_query_buttons: Callable[[], None]
    _next_mod_query_seq: Callable[[], int]
    _is_mod_query_seq_current: Callable[[int], bool]
    _make_stale_filtered_callback: Callable[
        [Callable[[Any], None], int], Callable[[Any], None]
    ]
    update_selected_server: Callable[[dict[str, Any], int | None], None]
    update_selected_server_cached_only: Callable[[dict[str, Any], int | None], None]
    _display_cached_server_data: Callable[[dict[str, Any], int | None], None]
    _update_favorite_button: Callable[[dict[str, Any]], None]
    _should_refresh_server_cache: Callable[[str], bool]
    _start_server_update_worker: Callable[[dict[str, Any], int | None], None]
    get_current_server_data: Callable[[], dict[str, Any] | None]
    update_theme: Callable[[], None]
    _display_initial_server_data: Callable[[dict[str, Any], int | None], None]
    _disable_buttons_during_update: Callable[[], None]
    _enable_buttons_after_update: Callable[[], None]
    _update_server_worker: Callable[[dict[str, Any], int | None], Any]
    _on_server_update_finished: Callable[[dict[str, Any]], None]
    _on_server_update_error: Callable[[tuple[type, BaseException, Any]], None]
    _on_refresh_infos_clicked: Callable[[], None]
    _on_find_mods_clicked: Callable[[], None]
    _on_mods_query_finished: Callable[[dict[str, Any]], None]
    _on_mods_query_error: Callable[[tuple[type, BaseException, Any]], None]
    _on_mods_api_query_finished: Callable[[Any], None]
    _on_mods_api_query_error: Callable[[tuple[type, BaseException, Any]], None]
    on_favorites_changed: Callable[[], None]
    _on_mod_query_progress: Callable[[str, str], None]
    _show_offline_server_dialog: Callable[[str], None]
    _on_battlemetrics_url_resolved: Callable[[str], None]
    _on_battlemetrics_url_resolve_error: Callable[
        [tuple[type, BaseException, Any]], None
    ]
    _open_url_external: Callable[[str], None]
    _safe_set_enabled: Callable[[Any, bool], None]
    _safe_set_tooltip: Callable[[Any, str], None]
    request_launch_preparation: Callable[[], None]
    request_final_connect: Callable[[], None]
    cancel_launch_preparation: Callable[[], None]
    _on_save_server_clicked: Callable[[], None]
    _on_server_name_link_clicked: Callable[[str], None]
    _on_launch_steam_clicked: Callable[[], None]
    _connect_controller_signals: Callable[[], None]
