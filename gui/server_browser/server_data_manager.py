"""Server data management: loading from cache/API, refreshing stale data, querying mods via A2S, and distance calculation."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from core.config.default_config import DefaultConfig
from core.controllers.launcher_controller import ILauncherController
from core.i18n import _
from core.interfaces.infrastructure_interfaces import IPreferencesController
from core.interfaces.server_interfaces import IServerSource
from core.services.geolocation.country_resolver import CountryResolver
from core.services.geolocation.geolocation_service.main import (
    GeolocationService as IPGeolocationService,
)
from core.services.servers.async_a2s_query_service import (
    AsyncA2SQueryService as A2SQueryService,
)
from core.types.server import Server
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

ServerData = dict[str, Any]


class ServerDataManager:
    """Coordinates data-plane operations for servers.

    - load from cache / fetch from API
    - refresh stale data via the launcher controller
    - query mods via A2S
    """

    # Preference keys
    PREF_SERVER_CACHE_ENABLED = "server_cache_enabled"
    PREF_SERVER_CACHE_TTL = "server_cache_ttl"
    PREF_SERVER_MAX_DISPLAYED = "server_max_displayed"
    PREF_USER_LATITUDE = "user_latitude"
    PREF_USER_LONGITUDE = "user_longitude"

    def __init__(
        self,
        server_source: IServerSource,
        preferences_controller: IPreferencesController,
        launcher_controller: ILauncherController,
        a2s_query_service: A2SQueryService,
        ip_geolocation_service: IPGeolocationService | None = None,
        country_resolver: Any | None = None,
    ) -> None:
        """Initialize the ServerDataManager.

        ``country_resolver`` defaults to the shared ``CountryResolver``
        instance.
        """
        self.server_source = server_source
        self.preferences_controller = preferences_controller
        self.launcher_controller = launcher_controller
        self.a2s_query_service = a2s_query_service
        self._ip_geolocation_service = ip_geolocation_service
        self._country_resolver = (
            country_resolver
            if country_resolver is not None
            else CountryResolver.get_instance()
        )

    def is_cache_enabled(self) -> bool:
        """Check if server caching is enabled."""
        return bool(
            self.preferences_controller.get(self.PREF_SERVER_CACHE_ENABLED, True)
        )

    def load_servers_from_cache(self, limit: int | None = None) -> list[Server]:
        """Load servers from cache for initial display."""
        max_displayed = self.preferences_controller.get(
            "server_max_displayed", DefaultConfig.SERVER_MAX_DISPLAYED
        )
        effective_limit = limit if limit is not None else max_displayed
        all_cached_servers: list[Server] = []
        try:
            for page in self.server_source.get_servers_paginated(force_refresh=False):
                if page:
                    safe_page = [Server.from_dict(s) for s in page]
                    all_cached_servers.extend(safe_page)

                    if effective_limit and len(all_cached_servers) >= effective_limit:
                        logger.info(
                            f"Loaded {len(all_cached_servers)} servers from cache "
                            f"(limited to {effective_limit})."
                        )
                        break

            if not effective_limit or len(all_cached_servers) < effective_limit:
                logger.info(f"Loaded {len(all_cached_servers)} servers from cache.")
            return all_cached_servers
        except (AttributeError, RuntimeError, OSError, KeyError, ValueError) as e:
            logger.error(f"Error loading servers from cache: {e}")
            return []

    def fetch_servers(
        self,
        force_refresh: bool,
        filters: dict[str, Any],
        max_pages: int,
        page_size: int,
        progress_callback: Callable[[int], None] | None = None,
    ) -> list[Server]:
        """Fetch all servers from API with pagination."""
        max_displayed = self.preferences_controller.get(
            "server_max_displayed", DefaultConfig.SERVER_MAX_DISPLAYED
        )
        all_servers: list[Server] = []
        page_count = 0
        max_displayed_logged = False

        source_handles_progress = hasattr(self.server_source, "primary_source")

        if progress_callback and not source_handles_progress:
            logger.debug("fetch_servers: Setting initial progress 0")
            progress_callback(0)

        for page in self.server_source.get_servers_paginated(
            filters=filters,
            force_refresh=force_refresh,
            progress_callback=progress_callback,
        ):
            if page:
                page_count += 1

                if progress_callback and not source_handles_progress:
                    expected_max = self._calculate_expected_max_pages(
                        max_pages, page_size
                    )
                    progress = min(95, int((page_count / expected_max) * 100))
                    logger.debug(
                        f"fetch_servers: page_count={page_count}, "
                        f"expected_max_pages={expected_max}, progress={progress}"
                    )
                    progress_callback(progress)

                if page_count > max_pages:
                    logger.info(
                        f"Reached max pages limit ({max_pages}). Stopping fetch."
                    )
                    break

                # Only copy servers we need for display. Keep draining
                # the generator so the server source can cache results
                # and rebuild indexes — breaking early abandons the
                # generator, leaving cache and _ip_port_index empty,
                # which causes redundant full fetches during the
                # subsequent favorite-server refresh (Issue: triple
                # "Fetching servers from Steam API" on cold start).
                if max_displayed > 0 and len(all_servers) >= max_displayed:
                    if not max_displayed_logged:
                        logger.info(
                            f"Reached max displayed limit ({max_displayed}). "
                            f"Continuing drain for cache population."
                        )
                        max_displayed_logged = True
                    continue

                safe_page = [Server.from_dict(s) for s in page]
                if max_displayed > 0:
                    remaining = max_displayed - len(all_servers)
                    if remaining < len(safe_page):
                        safe_page = safe_page[:remaining]
                all_servers.extend(safe_page)

        if progress_callback and not source_handles_progress:
            logger.debug("fetch_servers: Setting final progress 100")
            progress_callback(100)

        logger.debug(f"fetch_servers: Returning {len(all_servers)} servers")

        return all_servers

    def _calculate_expected_max_pages(self, user_max_pages: int, page_size: int) -> int:
        """Calculate expected max pages based on server source and settings."""
        battlemetrics_max_servers: int = int(
            self.preferences_controller.get(
                "battlemetrics_max_servers", DefaultConfig.BATTLEMETRICS_MAX_SERVERS
            )
        )
        source_type: str = str(
            self.preferences_controller.get(
                "server_source", DefaultConfig.SERVER_SOURCE
            )
        )

        if source_type == "battlemetrics":
            expected_max = max(1, battlemetrics_max_servers // page_size)
            return min(expected_max, user_max_pages)
        elif source_type == "steam_api":
            return min(user_max_pages, 50)
        else:
            return min(user_max_pages, 20)

    def refresh_server_data_if_needed(self, server: ServerData) -> ServerData:
        """Refresh server data from API if needed."""
        server_id = server.get("id")
        is_from_favorites = server.get("_from_favorites", False)

        has_fresh_data = (
            server.get("rank") is not None
            and server.get("players") is not None
            and server.get("maxPlayers") is not None
            and server.get("status") is not None
        )

        needs_refresh = not has_fresh_data or is_from_favorites

        if server_id and needs_refresh:
            try:
                fresh_server = self.launcher_controller.find_server_by_id(server_id)
                if fresh_server:
                    # Preserve the locally-computed geolocation country. The
                    # API rarely provides it (or returns None), so we must not
                    # overwrite a valid country already resolved for this server.
                    original_country = server.get("country")
                    for key, value in fresh_server.items():
                        server[key] = value
                    if not server.get("country") and original_country:
                        server["country"] = original_country
                    logger.debug(
                        f"Updated server {server_id} with fresh data from API"
                        f"{' (from favorites)' if is_from_favorites else ''}"
                    )
            except (AttributeError, RuntimeError, OSError, KeyError, ValueError) as e:
                logger.warning(f"Could not refresh server data for {server_id}: {e}")

        return server

    def calculate_distance(self, server: ServerData) -> str:
        """Calculate distance to server and return formatted string."""
        try:
            from core.services.geolocation.geolocation_service.main import (
                GeolocationService,
            )
            from core.utils.gps_utils import GPSUtils

            user_lat_str = self.preferences_controller.get(self.PREF_USER_LATITUDE, "")
            user_lon_str = self.preferences_controller.get(self.PREF_USER_LONGITUDE, "")

            user_lat = float(user_lat_str) if user_lat_str else None
            user_lon = float(user_lon_str) if user_lon_str else None

            server_lat = server.get("lat")
            server_lon = server.get("lon")
            server_ip = server.get("ip")

            distance_km = None

            if (
                user_lat is not None
                and user_lon is not None
                and server_lat is not None
                and server_lon is not None
            ):
                distance_km = GPSUtils.calculate_distance_to_server(
                    user_lat, user_lon, server_lat, server_lon
                )

            if (
                distance_km is None
                and user_lat is not None
                and user_lon is not None
                and server_ip
                and self._ip_geolocation_service is not None
            ):
                distance_km = (
                    self._ip_geolocation_service.calculate_distance_to_server_ip(
                        user_lat, user_lon, server_ip
                    )
                )

            if (
                distance_km is None
                and user_lat is not None
                and user_lon is not None
                and self._country_resolver.get_country(server)
            ):
                server_country = (
                    str(self._country_resolver.get_country(server) or "")
                    .upper()
                    .strip()
                )
                if server_country:
                    if self._ip_geolocation_service is not None:
                        country_coords = (
                            self._ip_geolocation_service.get_country_coordinates(
                                server_country
                            )
                        )
                    else:
                        service_instance = GeolocationService.get_instance()
                        country_coords = service_instance.get_country_coordinates(
                            server_country
                        )

                    if country_coords:
                        country_lat, country_lon, _country_name = country_coords
                        distance_km = GPSUtils.calculate_distance_to_server(
                            user_lat, user_lon, country_lat, country_lon
                        )

            return GPSUtils.format_distance(distance_km)

        except (ValueError, TypeError) as e:
            logger.warning(f"Error calculating distance: {e}")
            return _("N/A")
