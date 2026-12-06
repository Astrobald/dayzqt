"""Application composition root.

This module creates and configures the ApplicationContext by registering
all services in dependency order. It is the single source of truth for
service wiring.

Examples:
    >>> from gui.composition_root import create_application_context
    >>> ctx = create_application_context()
    >>> prefs = ctx.get("preferences_controller")

Notes:
    - Services are resolved lazily on first access.
    - Critical services (cache, preferences) are eagerly initialized.
    - The ApplicationContext is NOT a singleton; create one at startup.

"""

from __future__ import annotations

from typing import Any

from core.application_context import ApplicationContext
from core.async_runtime import async_runtime
from core.config.app_config import AppConfig
from core.i18n import _
from core.utils.safe_logging import get_safe_logger
from gui.common.gui_thread_safe import marshal_to_gui_thread

logger = get_safe_logger(__name__)

# Services that should be eagerly initialized at startup
_CRITICAL_SERVICES = [
    "servers_cache_service",
    "mods_cache_service",
    "config_store",
    "preferences_controller",
]

# Critical services that failed during eager initialization. No QApplication
# exists yet at that point, so failures are surfaced to the UI by
# notify_startup_service_errors() once the main window is shown.
_startup_service_errors: list[str] = []


def _create_async_http_client(ctx: ApplicationContext) -> Any:
    from core.services.network.async_http_client import AsyncHttpClient

    return AsyncHttpClient(ctx.get("async_runtime"))


def _create_path_auto_detector() -> Any:
    from core.services.path_auto_detector import PathAutoDetector

    return PathAutoDetector()


def _create_config_manager(ctx: ApplicationContext) -> Any:
    from core.services.infra.config_manager import ConfigManager

    return ConfigManager(path_auto_detector=ctx.get("path_auto_detector"))


def _create_preferences(ctx: ApplicationContext) -> Any:
    from core.controllers.preferences_controller import PreferencesController

    return PreferencesController(
        ctx.get("config_store"),
        signal_marshal=marshal_to_gui_thread,
    )


def _create_external_link(ctx: ApplicationContext) -> Any:
    from core.services.infra.external_link_service import ExternalLinkService

    return ExternalLinkService(ctx.get("steam_executable_finder"))


def _create_servers_cache(ctx: ApplicationContext) -> Any:
    from core.services.cache.servers_cache_service import ServersCacheService

    return ServersCacheService(
        AppConfig.get_user_cache_dir(),
        country_resolver=ctx.get("country_resolver"),
    )


def _create_mods_cache() -> Any:
    from core.services.cache.mods_cache_service import ModsCacheService

    return ModsCacheService(AppConfig.get_user_cache_dir())


def _create_cache_manager_service() -> Any:
    from core.services.mods.cache_manager_service import CacheManagerService

    return CacheManagerService(AppConfig.get_user_data_dir())


def _create_geolocation(ctx: ApplicationContext) -> Any:
    from core.services.geolocation import GeolocationService

    return GeolocationService.get_instance(
        preferences_controller=ctx.get("preferences_controller")
    )


def _create_favorites_store() -> Any:
    from core.services.servers.tags_store import (
        FallbackStore,
        HybridFavoritesManager,
        TagsStore,
    )

    return HybridFavoritesManager(
        TagsStore(str(AppConfig.get_tags_path())),
        FallbackStore(),
        signal_marshal=marshal_to_gui_thread,
    )


def _create_bm_client(ctx: ApplicationContext) -> Any:
    from core.services.servers.battlemetrics_api_client import (
        BattleMetricsAPIClientAsync,
    )

    preferences = ctx.get("preferences_controller")
    api_key = preferences.get("battlemetrics_api_key", "") or ""
    return BattleMetricsAPIClientAsync(api_key=api_key)


def _create_server_source_factory(ctx: ApplicationContext) -> Any:
    from core.services.servers.battlemetrics_response_parser import (
        BattleMetricsResponseParser,
    )
    from core.services.servers.server_source_factory import ServerSourceFactory

    parser = BattleMetricsResponseParser(server_heuristics=None)
    return ServerSourceFactory(
        cache_service=ctx.get("servers_cache_service"),
        preferences_controller=ctx.get("preferences_controller"),
        battlemetrics_api_client=ctx.get("battlemetrics_api_client"),
        battlemetrics_response_parser=parser,
        favorites_store=ctx.get("favorites_store"),
    )


def _create_server_manager(ctx: ApplicationContext) -> Any:
    from core.services.servers.server_manager_service import ServerManagerService

    return ServerManagerService(
        ctx.get("favorites_store"),
        ctx.get("server_source"),
    )


def _create_a2s_service(ctx: ApplicationContext) -> Any:
    from core.config.default_config import DefaultConfig
    from core.services.servers.async_a2s_query_service import AsyncA2SQueryService

    preferences = ctx.get("preferences_controller")
    max_retries = preferences.get("a2s_max_retries", DefaultConfig.A2S_MAX_RETRIES)
    logger.info(
        f"Creating A2S query service with max_retries={max_retries} "
        f"(default={DefaultConfig.A2S_MAX_RETRIES})"
    )
    service = AsyncA2SQueryService(
        None,
        max_retries=max_retries,
        mod_list_api_service=ctx.get("mod_list_api_service"),
    )
    service.battlemetrics_client = ctx.get("battlemetrics_api_client")
    return service


def _create_mod_list_api(ctx: ApplicationContext) -> Any:
    from core.config.default_config import DefaultConfig
    from core.services.servers.mod_list_api_service import ModListApiService

    factory = ctx.get("server_source_factory")
    steam_source = factory.create_steam_api_server_source()
    preferences = ctx.get("preferences_controller")
    return ModListApiService(
        steam_api_source=steam_source,
        battlemetrics_api_client=ctx.get("battlemetrics_api_client"),
        battlemetrics_enabled=preferences.get(
            "battlemetrics_api_enabled",
            DefaultConfig.BATTLEMETRICS_API_ENABLED,
        ),
        dzsa_enabled=preferences.get(
            "dzsa_api_enabled",
            DefaultConfig.DZSA_API_ENABLED,
        ),
    )


def _create_a2s_lock_manager() -> Any:
    from core.services.servers.a2s_query_lock_manager import A2SQueryLockManager

    return A2SQueryLockManager()


def _create_steam_executable_finder() -> Any:
    import sys

    if sys.platform == "darwin":
        from core.services.steam.steam_executable_finder_macos import (
            SteamExecutableFinderMacOS,
        )

        return SteamExecutableFinderMacOS()

    from core.services.steam.steam_executable_finder import SteamExecutableFinder

    return SteamExecutableFinder()


def _create_steam_integration(ctx: ApplicationContext) -> Any:
    from core.services.steam.steam_integration_service import SteamIntegrationService

    return SteamIntegrationService(
        ctx.get("steam_executable_finder"),
        ctx.get("preferences_controller"),
        ctx.get("path_auto_detector"),
    )


def _create_steam_user_api(ctx: ApplicationContext) -> Any:
    from core.services.steam.steam_user_api_client import SteamUserAPIClient

    return SteamUserAPIClient(ctx.get("preferences_controller"))


def _create_steam_ownership_verifier(ctx: ApplicationContext) -> Any:
    from core.services.steam.steam_ownership_verifier import SteamOwnershipVerifier
    from core.utils.game_app_id import get_game_app_id

    app_id = int(get_game_app_id(ctx.get("preferences_controller")))
    return SteamOwnershipVerifier(
        ctx.get("steam_user_api_client"),
        app_id=app_id,
    )


def _create_dayzqt(ctx: ApplicationContext) -> Any:
    from core.services.steam.dayzqt import DayZQt

    return DayZQt(
        ctx.get("external_link_service"),
        ctx.get("steam_integration_service"),
        ctx.get("preferences_controller"),
    )


def _create_workshop_api_client(ctx: ApplicationContext) -> Any:
    from core.services.mods.workshop_api_client import WorkshopAPIClient

    return WorkshopAPIClient(
        preferences_controller=ctx.get("preferences_controller"),
        cache_service=ctx.get("servers_cache_service"),
        mods_cache_service=ctx.get("mods_cache_service"),
        http_client=ctx.get("async_http_client"),
    )


def _create_mod_dependency_resolver(ctx: ApplicationContext) -> Any:
    from core.services.mods.mod_dependency_resolver import ModDependencyResolver

    return ModDependencyResolver(ctx.get("workshop_api_client"))


def _create_mod_metadata_service(ctx: ApplicationContext) -> Any:
    from core.services.mods.mod_metadata_service import ModMetadataService

    return ModMetadataService(
        ctx.get("workshop_api_client"),
        ctx.get("mod_dependency_resolver"),
    )


def _create_hybrid_mod_metadata_provider(ctx: ApplicationContext) -> Any:
    from core.config.default_config import DefaultConfig
    from core.services.mods.hybrid_mod_metadata_provider import (
        HybridModMetadataProvider,
    )

    preferences = ctx.get("preferences_controller")
    mod_cache_ttl_seconds = preferences.get(
        "mod_cache_ttl", DefaultConfig.MOD_CACHE_TTL
    )
    return HybridModMetadataProvider(
        ctx.get("mod_metadata_service"),
        cache=ctx.get("servers_cache_service"),
        mods_cache_service=ctx.get("mods_cache_service"),
        cache_ttl_hours=mod_cache_ttl_seconds // 3600,
    )


def _create_acf_manager(ctx: ApplicationContext) -> Any:
    from core.services.mods.acf import ACFManager
    from core.utils.game_app_id import get_game_app_id

    return ACFManager(
        steam_integration=ctx.get("steam_integration_service"),
        workshop_api_client=ctx.get("workshop_api_client"),
        game_app_id=get_game_app_id(ctx.get("preferences_controller")),
    )


def _create_mod_file_system(ctx: ApplicationContext) -> Any:
    from core.services.mods.mod_file_system_service import ModFileSystemService

    return ModFileSystemService(ctx.get("acf_manager"))


def _create_local_mod_parser(ctx: ApplicationContext) -> Any:
    from core.services.mods.local_mod_services import LocalModParserService
    from core.utils.game_app_id import get_game_app_id

    return LocalModParserService(
        ctx.get("steam_integration_service"),
        app_id=get_game_app_id(ctx.get("preferences_controller")),
    )


def _create_workshop_mod_downloader(ctx: ApplicationContext) -> Any:
    from core.config.app_config import TimeoutConfig
    from core.services.mods.download.timeout_management_service import (
        TimeoutManagementService,
    )
    from core.services.mods.download.validation_service import ValidationService
    from core.services.mods.workshop_mod_downloader import (
        DownloadMonitorService,
        ModExistenceChecker,
        SteamDownloadTrigger,
        SteamPathResolver,
        SteamWorkshopUrlBuilder,
        WorkshopModDownloader,
    )
    from core.utils.game_app_id import get_game_app_id

    app_id = int(get_game_app_id(ctx.get("preferences_controller")))
    checker = ModExistenceChecker(app_id=app_id)
    url_builder = SteamWorkshopUrlBuilder(app_id=app_id)
    trigger = SteamDownloadTrigger(
        ctx.get("external_link_service"),
        url_builder,
    )
    path_resolver = SteamPathResolver(
        ctx.get("steam_integration_service"), app_id=app_id
    )
    timeout = TimeoutConfig.calculate_download_timeout(1)
    validator = ValidationService()
    monitor = DownloadMonitorService(
        checker,
        path_resolver,
        timeout=timeout,
        acf_manager=ctx.get("acf_manager"),
        steam_integration=ctx.get("steam_integration_service"),
        validator=validator,
        timeout_tracker=TimeoutManagementService(),
    )
    return WorkshopModDownloader(
        checker,
        trigger,
        monitor,
        path_resolver,
        ctx.get("mod_metadata_provider"),
        ctx.get("workshop_mod_display_service"),
        ctx.get("steam_integration_service"),
        acf_manager=ctx.get("acf_manager"),
        validator=validator,
        workshop_api_client=ctx.get("workshop_api_client"),
    )


def _create_workshop_display(ctx: ApplicationContext) -> Any:
    from core.services.mods.workshop_mod_display_service import (
        WorkshopModDisplayService,
    )

    return WorkshopModDisplayService(
        ctx.get("preferences_controller"),
        ctx.get("steam_integration_service"),
        user_data_dir=AppConfig.get_user_data_dir(),
    )


def _create_mod_business_logic(ctx: ApplicationContext) -> Any:
    from core.services.mods.mod_business_logic_service.main import (
        ModBusinessLogicService,
    )

    return ModBusinessLogicService(
        ctx.get("mod_metadata_service"),
        ctx.get("steam_integration_service"),
        ctx.get("server_manager_service"),
        ctx.get("preferences_controller"),
        ctx.get("workshop_mod_display_service"),
        favorites_store=ctx.get("favorites_store"),
        acf_manager=ctx.get("acf_manager"),
        mod_dependency_resolver=ctx.get("mod_dependency_resolver"),
        workshop_api_client=ctx.get("workshop_api_client"),
        mod_list_api_service=ctx.get("mod_list_api_service"),
        server_source_service=ctx.get("server_source"),
        a2s_query_service=ctx.get("a2s_query_service"),
    )


def _create_mod_management_facade(ctx: ApplicationContext) -> Any:
    from core.controllers.mod_management_facade.main import ModManagementFacade
    from core.controllers.mod_services_context import ModServicesContext

    return ModManagementFacade(
        services_context=ModServicesContext(
            mod_business_logic=ctx.get("mod_business_logic_service"),
            local_mod_parser=ctx.get("local_mod_parser_service"),
            mod_file_system=ctx.get("mod_file_system_service"),
            mod_metadata_provider=ctx.get("mod_metadata_provider"),
            mod_downloader=ctx.get("workshop_mod_downloader"),
            steam_integration=ctx.get("steam_integration_service"),
            external_links=ctx.get("external_link_service"),
            acf_manager=ctx.get("acf_manager"),
            workshop_display_service=ctx.get("workshop_mod_display_service"),
            servers_cache_service=ctx.get("servers_cache_service"),
            mods_cache_service=ctx.get("mods_cache_service"),
            preferences_controller=ctx.get("preferences_controller"),
            workshop_api_client=ctx.get("workshop_api_client"),
        )
    )


def _create_mod_management_controller(ctx: ApplicationContext) -> Any:
    from core.controllers.mod_management_controller import ModManagementController

    return ModManagementController(
        ctx.get("mod_management_facade"),
        signal_marshal=marshal_to_gui_thread,
    )


def _create_mod_downloader_factory(ctx: ApplicationContext) -> Any:
    from core.services.mods.mod_downloader_factory import ModDownloaderFactory

    return ModDownloaderFactory(
        external_link_service=ctx.get("external_link_service"),
        steam_integration_service=ctx.get("steam_integration_service"),
        acf_manager=ctx.get("acf_manager"),
        mod_metadata_provider=ctx.get("mod_metadata_provider"),
        workshop_api_client=ctx.get("workshop_api_client"),
    )


def _create_mod_lock_service(ctx: ApplicationContext) -> Any:
    from core.services.mods.mod_lock_service import ModLockService

    return ModLockService()


def _create_force_update_service(ctx: ApplicationContext) -> Any:
    from core.services.mods.force_update_service import ForceUpdateService

    return ForceUpdateService(
        mod_management_controller=ctx.get("mod_management_controller"),
        mod_lock_service=ctx.get("mod_lock_service"),
    )


def _create_map_filter_service(ctx: ApplicationContext) -> Any:
    from core.services.map_filter_service import MapFilterService

    return MapFilterService()


def _create_mod_filter_service(ctx: ApplicationContext) -> Any:
    from core.services.mod_filter_service import ModFilterService

    return ModFilterService()


def _create_country_resolver() -> Any:
    from core.services.geolocation.country_resolver import CountryResolver

    return CountryResolver.get_instance()


def _create_server_filter_service(ctx: ApplicationContext) -> Any:
    from core.services.servers.server_filter_service import ServerFilterService

    return ServerFilterService(
        map_filter_service=ctx.get("map_filter_service"),
        mod_filter_service=ctx.get("mod_filter_service"),
        favorites_service=ctx.get("server_manager_service"),
        country_resolver=ctx.get("country_resolver"),
    )


def _create_steam_launch_options_service(ctx: ApplicationContext) -> Any:
    from core.services.steam.steam_launch_options_service import (
        SteamLaunchOptionsService,
    )
    from core.utils.game_app_id import get_game_app_id

    return SteamLaunchOptionsService(
        app_id=get_game_app_id(ctx.get("preferences_controller"))
    )


def _create_maxmind_download_service(ctx: ApplicationContext) -> Any:
    from core.services.geolocation.maxmind_download_service import (
        MaxMindDownloadService,
    )

    return MaxMindDownloadService()


def _create_shutdown_service(ctx: ApplicationContext) -> Any:
    from PyQt6.QtCore import QThreadPool

    from core.services.shutdown_service import ShutdownService
    from core.utils.signal_manager import SignalManager

    return ShutdownService(ctx, SignalManager(), QThreadPool.globalInstance())


def _create_launcher_controller(ctx: ApplicationContext) -> Any:
    from core.controllers.launcher_controller import LauncherController

    return LauncherController(
        ctx.get("server_source"),
        ctx.get("preferences_controller"),
        ctx.get("server_manager_service"),
        ctx.get("steam_integration_service"),
        ctx.get("unified_game_launcher"),
        steam_ownership_verifier=ctx.get("steam_ownership_verifier"),
    )


def _create_game_launch_service(ctx: ApplicationContext) -> Any:
    from core.services.infra.game_launch_service import GameLaunchService
    from core.services.infra.launch.game_launch_context import (
        GameLaunchServicesContext,
    )
    from core.utils.game_app_id import get_game_app_id

    app_id = get_game_app_id(ctx.get("preferences_controller"))
    return GameLaunchService(
        context=GameLaunchServicesContext(
            server_source=ctx.get("server_source"),
            mod_manager=None,
            steam_service=ctx.get("steam_integration_service"),
            preferences=ctx.get("preferences_controller"),
            mod_file_system=ctx.get("mod_file_system_service"),
            dayzqt=ctx.get("dayzqt"),
            workshop_mod_downloader=ctx.get("workshop_mod_downloader"),
            mod_metadata_provider=ctx.get("mod_metadata_provider"),
            steam_ownership_verifier=ctx.get("steam_ownership_verifier"),
        ),
        app_id=app_id,
    )


def _create_theme_manager(ctx: ApplicationContext) -> Any:
    from gui.common.theme_manager import ThemeManager

    return ThemeManager(ctx.get("preferences_controller"))


def _create_gui_bridge(ctx: ApplicationContext) -> Any:
    from gui.common.gui_bridge_service import GUIBridgeService

    return GUIBridgeService(
        theme_manager=ctx.get("theme_manager"),
        preferences_controller=ctx.get("preferences_controller"),
    )


def create_application_context() -> ApplicationContext:
    """Create and return the application context with all services registered.

    This is the single composition root for the application. All services
    are registered here in dependency order.

    Returns:
        Configured ApplicationContext ready for use.

    """
    global _startup_service_errors
    _startup_service_errors = []

    ctx = ApplicationContext()

    # Register the context itself so handlers can access lazy service resolution
    ctx.register("application_context", lambda c: c)

    ctx.register("async_runtime", lambda c: async_runtime)
    ctx.register("async_http_client", _create_async_http_client)

    # Start the async runtime
    if not async_runtime.is_running():
        async_runtime.start()
        logger.info("AsyncRuntime started")

    ctx.register("user_data_dir", lambda c: AppConfig.get_user_data_dir())
    ctx.register("path_auto_detector", lambda c: _create_path_auto_detector())
    ctx.register("config_store", _create_config_manager)
    ctx.register("preferences_controller", _create_preferences)
    ctx.register("external_link_service", _create_external_link)

    ctx.register("servers_cache_service", _create_servers_cache)
    ctx.register("mods_cache_service", lambda c: _create_mods_cache())
    ctx.register("cache_manager_service", lambda c: _create_cache_manager_service())

    ctx.register("geolocation_service", _create_geolocation)
    ctx.register("ip_geolocation_service", _create_geolocation)
    ctx.register("simple_geolocation_service", _create_geolocation)

    ctx.register("favorites_store", lambda c: _create_favorites_store())
    ctx.register("battlemetrics_api_client", _create_bm_client)
    ctx.register("server_source_factory", _create_server_source_factory)
    ctx.register(
        "server_source",
        lambda c: c.get("server_source_factory").create_server_source(),
    )
    ctx.register("server_manager_service", _create_server_manager)
    ctx.register("a2s_query_service", _create_a2s_service)
    ctx.register("mod_list_api_service", _create_mod_list_api)
    ctx.register("a2s_query_lock_manager", lambda c: _create_a2s_lock_manager())

    ctx.register("steam_executable_finder", lambda c: _create_steam_executable_finder())
    ctx.register("steam_integration_service", _create_steam_integration)
    ctx.register("steam_user_api_client", _create_steam_user_api)
    ctx.register("steam_ownership_verifier", _create_steam_ownership_verifier)
    ctx.register("dayzqt", _create_dayzqt)
    ctx.register("workshop_api_client", _create_workshop_api_client)
    ctx.register("mod_dependency_resolver", _create_mod_dependency_resolver)
    ctx.register("mod_metadata_service", _create_mod_metadata_service)
    ctx.register("mod_metadata_provider", _create_hybrid_mod_metadata_provider)
    ctx.register("acf_manager", _create_acf_manager)
    ctx.register("mod_file_system_service", _create_mod_file_system)
    ctx.register("local_mod_parser_service", _create_local_mod_parser)
    ctx.register("workshop_mod_downloader", _create_workshop_mod_downloader)
    ctx.register("workshop_mod_display_service", _create_workshop_display)
    ctx.register("mod_business_logic_service", _create_mod_business_logic)
    ctx.register("mod_management_facade", _create_mod_management_facade)
    ctx.register("mod_management_controller", _create_mod_management_controller)
    ctx.register("mod_downloader_factory", _create_mod_downloader_factory)
    ctx.register("mod_lock_service", _create_mod_lock_service)
    ctx.register("force_update_service", _create_force_update_service)

    ctx.register("map_filter_service", _create_map_filter_service)
    ctx.register("mod_filter_service", _create_mod_filter_service)
    ctx.register("country_resolver", lambda c: _create_country_resolver())
    ctx.register("server_filter_service", _create_server_filter_service)

    ctx.register("steam_launch_options_service", _create_steam_launch_options_service)
    ctx.register("maxmind_download_service", _create_maxmind_download_service)
    ctx.register("shutdown_service", _create_shutdown_service)

    ctx.register("launcher_controller", _create_launcher_controller)
    ctx.register("game_launch_service", _create_game_launch_service)
    ctx.register("unified_game_launcher", lambda c: c.get("game_launch_service"))

    ctx.register("theme_manager", _create_theme_manager)
    ctx.register("gui_bridge_service", _create_gui_bridge)

    # Eagerly initialize critical services
    for service_name in _CRITICAL_SERVICES:
        if ctx.has_service(service_name):
            try:
                ctx.get(service_name)
                logger.info(f"\u2705 Critical service initialized: {service_name}")
            except Exception as e:  # pylint: disable=broad-exception-caught
                # Broad catch is intentional: any critical-service init
                # failure (e.g. sqlite3.Error) must not abort startup.
                logger.error(
                    f"\u274c Failed to initialize critical service {service_name}: {e}"
                )
                _startup_service_errors.append(service_name)

    logger.info(
        f"Service Container initialized ({len(ctx.get_service_names())} services)"
    )
    return ctx


def notify_startup_service_errors(parent: Any = None) -> None:
    """Show a toast listing critical services that failed to initialize.

    Called once the main window is shown; does nothing when every critical
    service initialized successfully.
    """
    if not _startup_service_errors:
        return
    from gui.common.toast_notification import ToastLevel, show_toast

    labels = {
        "servers_cache_service": _("server list cache"),
        "mods_cache_service": _("mods cache"),
        "config_store": _("configuration store"),
        "preferences_controller": _("preferences"),
    }
    names = ", ".join(labels.get(name, name) for name in _startup_service_errors)
    show_toast(
        _(
            "Some services failed to initialize ({}). "
            "Some features may not work correctly."
        ).format(names),
        ToastLevel.ERROR,
        parent=parent,
    )
