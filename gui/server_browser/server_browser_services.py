"""Optional services bundle for the server browser tab.

Groups the services that ``ServerBrowserTab`` resolves from the
``ApplicationContext``. All fields are optional: the tab degrades
gracefully when a service is not registered (tests, minimal contexts).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from core.utils.safe_logging import get_safe_logger

if TYPE_CHECKING:
    from core.interfaces.geolocation_interfaces import (
        ICountryResolver,
        IGeolocationService,
    )
    from core.interfaces.infrastructure_interfaces import IAsyncRuntime
    from core.interfaces.server_interfaces import IRecentVisitsStore

logger = get_safe_logger(__name__)

_RESOLVE_ERRORS = (ImportError, AttributeError, KeyError, TypeError, RuntimeError)


def try_get(ctx: Any, name: str) -> Any | None:
    """Resolve a service from the context, returning None when unavailable."""
    try:
        return ctx.get(name)
    except _RESOLVE_ERRORS as e:
        logger.debug("Optional service %r unavailable: %s", name, e)
        return None


@dataclass(frozen=True)
class ServerBrowserServices:
    """Optional services resolved once from the application context."""

    ip_geolocation_service: IGeolocationService | None = None
    battlemetrics_api_client: Any | None = None
    servers_cache_service: Any | None = None
    mod_business_logic_service: Any | None = None
    mod_list_api_service: Any | None = None
    workshop_mod_display_service: Any | None = None
    external_link_service: Any | None = None
    theme_manager: Any | None = None
    mod_lock_service: Any | None = None
    mod_management_controller: Any | None = None
    server_filter_service: Any | None = None
    a2s_query_lock_manager: Any | None = None
    map_filter_service: Any | None = None
    mod_filter_service: Any | None = None
    country_resolver: ICountryResolver | None = None
    async_runtime: IAsyncRuntime | None = None
    recent_visits_store: IRecentVisitsStore | None = None

    @classmethod
    def resolve(cls, ctx: Any | None) -> ServerBrowserServices:
        """Resolve all optional services from the context.

        Args:
            ctx: ApplicationContext or compatible object, may be None.

        Returns:
            A bundle with one field per service; None when unresolvable.

        """
        if ctx is None:
            return cls()

        mod_lock_service = None
        if hasattr(ctx, "has_service") and ctx.has_service("mod_lock_service"):
            mod_lock_service = try_get(ctx, "mod_lock_service")

        return cls(
            ip_geolocation_service=try_get(ctx, "ip_geolocation_service"),
            battlemetrics_api_client=try_get(ctx, "battlemetrics_api_client"),
            servers_cache_service=try_get(ctx, "servers_cache_service"),
            mod_business_logic_service=try_get(ctx, "mod_business_logic_service"),
            mod_list_api_service=try_get(ctx, "mod_list_api_service"),
            workshop_mod_display_service=try_get(ctx, "workshop_mod_display_service"),
            external_link_service=try_get(ctx, "external_link_service"),
            theme_manager=try_get(ctx, "theme_manager"),
            mod_lock_service=mod_lock_service,
            mod_management_controller=try_get(ctx, "mod_management_controller"),
            server_filter_service=try_get(ctx, "server_filter_service"),
            a2s_query_lock_manager=try_get(ctx, "a2s_query_lock_manager"),
            map_filter_service=try_get(ctx, "map_filter_service"),
            mod_filter_service=try_get(ctx, "mod_filter_service"),
            country_resolver=try_get(ctx, "country_resolver"),
            recent_visits_store=try_get(ctx, "recent_visits_store"),
            async_runtime=try_get(ctx, "async_runtime"),
        )
