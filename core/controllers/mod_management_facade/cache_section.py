"""Cache invalidation section for ModManagementFacade.

This module owns cache invalidation logic for mod-related caches,
keeping the main facade focused on orchestration.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from core.utils.safe_logging import get_safe_logger

if TYPE_CHECKING:
    from core.controllers.mod_management_facade.main import ModManagementFacade

logger = get_safe_logger(__name__)

_SERVER_ONLY_DOMAINS = frozenset({"server_cache", "servers", "server_list"})
_MOD_ONLY_DOMAINS = frozenset(
    {"mod_cache", "mods", "installed_mods", "workshop", "workshop_mods"}
)


class CacheSection:
    """Mod-related cache invalidation logic."""

    def __init__(self, parent: ModManagementFacade) -> None:
        """Initialize the cache section.

        Args:
            parent: The owning ModManagementFacade.

        """
        self.parent = parent

    def invalidate_mod_caches(
        self,
        mod_ids: Iterable[str] | None = None,
        *,
        include_servers: bool = True,
        include_mods: bool = True,
    ) -> None:
        """Invalidate mod-related caches.

        Args:
            mod_ids: When provided, only the workshop metadata of these mods
                is dropped and the server list cache is preserved (server
                lists do not depend on local mod state). When None, all
                mod-related caches are fully invalidated.
            include_servers: When False, the server list cache is left
                untouched.
            include_mods: When False, mod metadata caches and the installed
                mods cache are left untouched.

        """
        parent = self.parent
        try:
            if mod_ids is None:
                if include_servers:
                    servers_cache = parent._servers_cache_service
                    if servers_cache is None:
                        logger.debug(
                            "servers_cache_service not injected, "
                            "skipping server cache invalidation"
                        )
                    else:
                        servers_cache.invalidate_cache("server_cache")
                        logger.debug("Server cache invalidated")

                if include_mods:
                    mods_cache = parent._mods_cache_service
                    if mods_cache is None:
                        logger.debug(
                            "mods_cache_service not injected, "
                            "skipping mod cache invalidation"
                        )
                    else:
                        mods_cache.invalidate_cache()
                        logger.debug("Mod cache invalidated")
            elif include_mods:
                mod_id_list = list(mod_ids)
                mods_cache = parent._mods_cache_service
                if mods_cache is None:
                    logger.debug(
                        "mods_cache_service not injected, "
                        "skipping mod cache invalidation"
                    )
                else:
                    for mod_id in mod_id_list:
                        mods_cache.delete_mod_data(mod_id)
                    logger.debug(
                        f"Mod metadata invalidated for {len(mod_id_list)} mod(s)"
                    )

            if include_mods and parent.workshop_display_service is not None:
                parent.workshop_display_service.invalidate_installed_mods_cache()
                logger.debug("Installed mods cache invalidated")

            logger.info("Mod caches invalidated after operation")
        except (KeyError, RuntimeError, AttributeError, OSError, ValueError) as e:
            logger.warning("Failed to invalidate caches: %s", e)

    def invalidate_cache(self, domain: str | None = None) -> None:
        """Invalidate mod-related caches, optionally scoped to a domain.

        Args:
            domain: Optional cache domain to invalidate. ``None`` (or an
                unknown domain) invalidates everything; server-only domains
                (``server_cache``, ``servers``, ``server_list``) leave the
                mod caches untouched, and mod-only domains
                (``mod_cache``, ``mods``, ``installed_mods``, ``workshop``,
                ``workshop_mods``) leave the server list cache untouched.

        """
        if domain is None:
            self.invalidate_mod_caches()
            return

        normalized = domain.strip().lower()
        if normalized in _SERVER_ONLY_DOMAINS:
            self.invalidate_mod_caches(include_servers=True, include_mods=False)
        elif normalized in _MOD_ONLY_DOMAINS:
            self.invalidate_mod_caches(include_servers=False, include_mods=True)
        else:
            logger.warning(
                "Unknown cache domain %r: invalidating all mod-related caches",
                domain,
            )
            self.invalidate_mod_caches()
