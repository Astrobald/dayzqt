"""Server fetcher service.

Owns the server fetch pipeline pieces that read cache/API sources: worker
filters cleanup, cache key lookup, scheduling of background refreshes and
refresh completion.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from core.utils.safe_logging import get_safe_logger

if TYPE_CHECKING:
    from core.services.cache.servers_cache_service import ServersCacheService
    from core.types.server import Server

logger = get_safe_logger(__name__)

__all__ = ["ServerFetcherService"]

_INTERNAL_FILTER_KEYS = (
    "favorite_ids",
    "favorites_only",
    "recent_ids",
    "recent_only",
    "favorite_servers",
    "map_filter_service",
    "mod_filter_service",
)


class ServerFetcherService:
    """Fetches server data from cache or API sources.

    All state is reached through injected accessors and callbacks so the
    owning loader stays free to expose or patch its own attribute names.
    """

    def __init__(
        self,
        *,
        get_current_filters: Callable[[], dict[str, Any]],
        fetch_servers: Callable[..., list[Server]],
        get_cache_service: Callable[[], ServersCacheService | None],
        get_cache_keys: Callable[[], tuple[str, ...]],
        is_offline_mode: Callable[[], bool],
        schedule_background_api_update: Callable[[], None],
        request_refresh: Callable[..., None],
        set_refreshing: Callable[[bool], None],
        take_pending_refresh: Callable[[], tuple[bool, bool] | None],
        replay_refresh: Callable[[bool, bool], None],
    ) -> None:
        """Initialize the service with its state accessors and callbacks."""
        self._get_current_filters = get_current_filters
        self._fetch_servers = fetch_servers
        self._get_cache_service = get_cache_service
        self._get_cache_keys = get_cache_keys
        self._is_offline_mode = is_offline_mode
        self._schedule_background_api_update = schedule_background_api_update
        self._request_refresh = request_refresh
        self._set_refreshing = set_refreshing
        self._take_pending_refresh = take_pending_refresh
        self._replay_refresh = replay_refresh

    def fetch_worker(
        self, force_refresh: bool, progress_callback: Any, **_kwargs: Any
    ) -> list[Server]:
        """Fetch ALL servers in the background.

        Args:
            force_refresh: Whether to bypass the API-side cache.
            progress_callback: Bound Qt signal or plain callable receiving
                progress updates.
            **_kwargs: Extra worker arguments, ignored.

        Returns:
            The list of freshly fetched servers.
        """
        api_filters = dict(self._get_current_filters())
        for key in _INTERNAL_FILTER_KEYS:
            api_filters.pop(key, None)

        # Accept both bound Qt signals (``.emit``) and plain callables.
        emit_progress = getattr(progress_callback, "emit", progress_callback)
        return self._fetch_servers(
            force_refresh=force_refresh,
            filters=api_filters,
            progress_callback=emit_progress,
        )

    def load_from_sources(self) -> list[dict[str, Any]]:
        """Load servers from the active source cache, if any.

        Returns the cached servers of the first non-empty cache key of the
        active source. In online mode, finding cached data schedules a
        background API update. An empty list means no cache was available.
        """
        cache_service = self._get_cache_service()
        cache_keys = self._get_cache_keys()

        if self._is_offline_mode():
            if cache_service:
                for cache_key in cache_keys:
                    servers = cache_service.get_servers(cache_key)
                    if servers:
                        logger.info(
                            f"Loaded {len(servers)} servers from cache "
                            f"(offline mode, key='{cache_key}')"
                        )
                        return servers
            logger.warning("Offline mode enabled but no cached servers available")
            return []

        if cache_service:
            for cache_key in cache_keys:
                servers = cache_service.get_servers(cache_key)
                if servers:
                    logger.info(
                        f"Loaded {len(servers)} servers from cache "
                        f"(key='{cache_key}')"
                    )
                    self._schedule_background_api_update()
                    return servers

        return []

    def schedule_background_api_update(self) -> None:
        """Schedule a background API refresh of cached data.

        Skipped when offline mode is enabled.
        """
        if self._is_offline_mode():
            logger.info("Offline mode enabled, skipping background API update")
            return

        self._request_refresh(force_refresh=False, is_auto_refresh=True)

    def complete_refresh(self) -> None:
        """End the current fetch and replay a queued refresh, if any."""
        self._set_refreshing(False)
        pending = self._take_pending_refresh()
        if pending is not None:
            logger.info("Running queued refresh.")
            self._replay_refresh(pending[0], pending[1])
