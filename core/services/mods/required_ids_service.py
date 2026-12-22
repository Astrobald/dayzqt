"""Service for fetching and aggregating required mod IDs.

This module provides services for fetching mod data from servers
and aggregating required mod IDs, extracted from ModBusinessLogicService
to follow SRP.
"""

import asyncio
import time
from typing import Any, cast

from core.config.default_config import DefaultConfig
from core.interfaces.infrastructure_interfaces import (
    IPreferencesController,
    IServerManagerService,
)
from core.interfaces.mod_interfaces import IModMetadataProvider
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.services.mods.cache_service import ModCacheService
from core.types.required_mods_report import RequiredModsReport
from core.utils.mod_id_rules import is_ascii_digit_mod_id
from core.utils.safe_logging import get_safe_logger
from core.utils.server_details import details_of, ensure_details

logger = get_safe_logger(__name__)


def _query_selected_mod_source(
    mod_list_service: Any,
    source_type: str,
    server_info: dict[str, Any],
    ip: str,
    port: int,
    server_name: str | None,
) -> list[str] | None:
    """Query the single API source selected in Settings for a server's mods.

    The API sources (DZSA, BattleMetrics, Steam) are alternatives and are
    never combined here; A2S remains the complementary fallback handled by
    the caller. Returns ``None`` when the selected source cannot answer
    (disabled, unconfigured, or unknown source type).
    """
    if source_type in ("dayz_sa_launcher", "dzsa"):
        return cast("list[str] | None", mod_list_service.query_dzsa(ip, port))
    if source_type == "battlemetrics":
        return cast(
            "list[str] | None",
            mod_list_service.query_battlemetrics(
                ip,
                port,
                server_name,
                server_info.get("battlemetrics_id"),
            ),
        )
    if source_type in ("steam_api", "steam"):
        return cast("list[str] | None", mod_list_service.query_steam(ip, port))
    return None


class ModRequiredIdsService:
    """Service for fetching and aggregating required mod IDs.

    Fetches mod data from favorite servers, resolves dependencies,
    and aggregates all required mod IDs.

    Attributes:
        mod_metadata_provider: Provider for mod metadata
        steam_integration: Service for Steam integration
        server_manager: Service for server management
        preferences_controller: Optional controller for preferences
        cache_service: Service for cache management

    """

    REQUIRED_MODS_CACHE_TTL: int = 1200  # 20 minutes

    def __init__(
        self,
        mod_metadata_provider: IModMetadataProvider,
        steam_integration: ISteamIntegrationService,
        server_manager: IServerManagerService,
        preferences_controller: IPreferencesController | None = None,
        cache_service: ModCacheService | None = None,
        mod_list_api_service: Any | None = None,
        server_source_service: Any | None = None,
        a2s_query_service: Any | None = None,
    ) -> None:
        """Initialize required IDs service.

        Args:
            mod_metadata_provider: Provider for mod metadata retrieval
            steam_integration: Service for Steam integration
            server_manager: Service for server management
            preferences_controller: Optional controller for preferences
            cache_service: Optional cache service
            mod_list_api_service: Optional mod list API service
            server_source_service: Optional server source service
            a2s_query_service: Optional A2S query service

        """
        self.mod_metadata_provider = mod_metadata_provider
        self.steam_integration = steam_integration
        self.server_manager = server_manager
        self.preferences_controller = preferences_controller
        self.cache_service = cache_service or ModCacheService()
        self._mod_list_api_service = mod_list_api_service
        self._server_source_service = server_source_service
        self._a2s_query_service = a2s_query_service
        # Unresolved favorite servers of the current cache generation.
        # Kept in memory alongside the cached mod IDs so that a cache hit
        # still reports whether the aggregation was complete.
        self._unresolved_servers: list[str] = []
        self._total_servers: int = 0
        # Same cache-generation bookkeeping for the mod classification
        # fields: they are recomputed only on a cache miss, so a cache hit
        # must replay them from memory to stay consistent.
        self._non_installable_mods: list[str] = []
        self._unresolved_mods: list[str] = []

    async def get_required_mod_ids(self) -> set[str]:
        """Aggregate all mod IDs from saved servers and resolves their dependencies.

        Thin wrapper around :meth:`get_required_mods_report` for callers that
        only need the ID set and do not delete anything.

        Returns:
            Set of required mod IDs

        """
        report = await self.get_required_mods_report()
        return report.mod_ids

    async def get_required_mods_report(self) -> RequiredModsReport:
        """Aggregate required mods and report which servers were unresolved.

        Same computation as :meth:`get_required_mod_ids`, but also returns
        the favorite servers whose mod list could not be determined. Callers
        that propose deleting installed mods MUST check
        :attr:`RequiredModsReport.is_complete` first: an incomplete report
        omits the mods of the unresolved servers, which would make their mods
        look unused.

        Returns:
            RequiredModsReport with the mod IDs and the unresolved servers.

        """
        start_time = time.time()

        non_installable_mod_ids: set[str] = set()

        # Check cache first. The cache has no event for a favorite server
        # changing its mod list remotely, so entries older than the TTL are
        # treated as a miss and recomputed.
        cached = self.cache_service.get_required_mods_cache()
        if cached is not None:
            cache_age = self.cache_service.get_required_mods_cache_age()
            if cache_age is not None and cache_age <= self.REQUIRED_MODS_CACHE_TTL:
                duration = time.time() - start_time
                if duration > 1.0:
                    logger.warning(f"Slow cache hit for required mods: {duration:.2f}s")
                logger.debug("Returning cached required mods.")
                return RequiredModsReport(
                    mod_ids=cached,
                    unresolved_servers=list(self._unresolved_servers),
                    total_servers=self._total_servers,
                    non_installable_mods=list(self._non_installable_mods),
                    unresolved_mods=list(self._unresolved_mods),
                )
            logger.debug(
                "Required mods cache expired (age=%.0fs, TTL=%ds); recomputing.",
                cache_age if cache_age is not None else -1.0,
                self.REQUIRED_MODS_CACHE_TTL,
            )

        all_base_mod_ids: set[str] = set()
        unresolved_servers: list[str] = []

        saved_servers = await self._get_all_favorite_servers_with_details()
        logger.debug(
            f"DEBUG: Found {len(saved_servers) if saved_servers else 0} saved servers"
        )

        if not saved_servers:
            logger.info("No saved servers found. No mods are considered required.")
            self._unresolved_servers = []
            self._non_installable_mods = []
            self._unresolved_mods = []
            self.cache_service.set_required_mods_cache(set())
            return RequiredModsReport(mod_ids=set(), total_servers=0)

        total_servers = len(saved_servers)

        logger.info(
            f"Found {len(saved_servers)} saved servers. Aggregating all base mod IDs..."
        )

        # OPTIMIZATION: For startup performance, skip network requests for mod details
        # Only use cached mod data. Network requests will be done lazily when needed.
        favorites_needing_update = []
        for server in saved_servers:
            server_mod_details = details_of(server)
            server_mod_status = server.get("mod_status")
            server_is_modded = server.get("is_modded", False)
            logger.debug(f"Checking server {server.get('name', 'Unknown')}")
            # CRITICAL FIX: Filter out special placeholder values like "modded"
            raw_mod_ids = server_mod_details.get("modIds", [])
            if not isinstance(raw_mod_ids, list):
                raw_mod_ids = []
            base_mod_ids: set[str] = set()
            for mod_id in raw_mod_ids:
                if not mod_id or not str(mod_id).strip():
                    continue
                mod_id_str = str(mod_id)
                if mod_id_str.lower() == "modded":
                    continue
                if is_ascii_digit_mod_id(mod_id_str):
                    base_mod_ids.add(mod_id_str)
                else:
                    # Non-Workshop IDs (local mods, placeholders, non-ASCII
                    # digits) cannot be fetched through the Workshop: they
                    # are reported as non installable.
                    non_installable_mod_ids.add(mod_id_str)

            # If server has cached mod data, use it
            if base_mod_ids:
                logger.debug(f"Server {server.get('name')} has cached mod data")
                all_base_mod_ids.update(base_mod_ids)
            elif server_mod_status == "MODDED" or server_is_modded:
                # Server is known modded but has empty modIds - needs update to verify
                favorites_needing_update.append(server)
                logger.debug(
                    f"Favorite server {server.get('name', server.get('id', 'Unknown'))} needs update"
                )
            else:
                favorites_needing_update.append(server)
                logger.debug(
                    f"Favorite server {server.get('name', server.get('id', 'Unknown'))} has no cached data"
                )

        # If we have favorites that need updating, fetch their mod data in parallel
        if favorites_needing_update:
            logger.info(
                f"Fetching mod data for {len(favorites_needing_update)} favorite servers without cached data..."
            )
            try:
                if (
                    self._mod_list_api_service is None
                    and self._server_source_service is None
                    and self._a2s_query_service is None
                ):
                    logger.warning(
                        "Required services not available, skipping mod fetch"
                    )
                    unresolved_servers.extend(
                        str(s.get("name", s.get("id", "Unknown")))
                        for s in favorites_needing_update
                    )
                    self._unresolved_servers = unresolved_servers
                    self._total_servers = total_servers
                    self._non_installable_mods = sorted(non_installable_mod_ids)
                    self._unresolved_mods = []
                    return RequiredModsReport(
                        mod_ids=set(all_base_mod_ids),
                        unresolved_servers=unresolved_servers,
                        total_servers=total_servers,
                        non_installable_mods=sorted(non_installable_mod_ids),
                    )

                # Check if we should use DayZSALauncher API first
                selected_server_source = (
                    self.preferences_controller.get(
                        "server_source", DefaultConfig.SERVER_SOURCE
                    )
                    if self.preferences_controller
                    else DefaultConfig.SERVER_SOURCE
                )

                updated_favorites = []

                # Helper function to fetch mods for a single server
                def fetch_server_mods(
                    server_info: dict[str, Any],
                    source_type: str,
                ) -> tuple[dict[str, Any], list[str] | None]:
                    server_id = server_info.get("id")
                    server_ip = server_info.get("ip")
                    server_port = server_info.get("port")
                    server_name = server_info.get("name", server_id)

                    mod_ids = None
                    existing_mod_status = server_info.get("mod_status")
                    existing_is_modded = server_info.get("is_modded", False)

                    try:
                        # Query only the selected server source: the API
                        # sources are alternatives, never combined.
                        try:
                            mod_list_service = self._mod_list_api_service
                            if mod_list_service and server_ip and server_port:
                                logger.debug(
                                    f"Querying ModListApiService ({source_type}) "
                                    f"for {server_name}"
                                )
                                mod_ids = _query_selected_mod_source(
                                    mod_list_service,
                                    source_type,
                                    server_info,
                                    server_ip,
                                    int(server_port),
                                    server_name,
                                )
                                if mod_ids:
                                    # A mod list without any numeric ID carries
                                    # no usable information (e.g. Steam's
                                    # ["modded"] placeholder): that is an
                                    # UNKNOWN state, never vanilla, so the A2S
                                    # fallback below must run.
                                    if not any(str(m).isdigit() for m in mod_ids if m):
                                        logger.info(
                                            f"ModListApiService returned no usable mod IDs "
                                            f"for {server_name} (source={source_type}), "
                                            f"using A2S fallback for actual mod IDs"
                                        )
                                        mod_ids = None
                                    else:
                                        logger.info(
                                            f"ModListApiService found {len(mod_ids)} mods for {server_name}"
                                        )
                                elif mod_ids == []:
                                    # API returned empty mod_ids: the source is
                                    # authoritative about "no mods", but a
                                    # known-modded server with no IDs is an
                                    # unknown state, not a vanilla one.
                                    if (
                                        existing_mod_status == "MODDED"
                                        or existing_is_modded
                                    ):
                                        logger.debug(
                                            f"ModListApiService returned empty mods for {server_name}, "
                                            f"but server is known modded - treating as unknown"
                                        )
                                        mod_ids = None
                                    else:
                                        logger.debug(
                                            f"ModListApiService returned no mods for {server_name} (vanilla)"
                                        )
                                # None means the source is unavailable or the
                                # server was not found: state stays unknown.
                        except (KeyError, RuntimeError) as e:
                            logger.debug(f"ModListApiService not available: {e}")

                        # Fallback to the selected server source data when the
                        # mod-list API could not answer for it.
                        if not mod_ids and source_type in [
                            "dayz_sa_launcher",
                            "steam_api",
                            "steam",
                            "dzsa",
                            "battlemetrics",
                        ]:
                            logger.debug(
                                f"Attempting fallback for {server_name} (source_type: {source_type})"
                            )
                            server_source_service = self._server_source_service

                            if server_source_service is not None and server_id:
                                fresh_data = server_source_service.get_server_by_id(
                                    server_id
                                )
                                if fresh_data and fresh_data.get("mods"):
                                    logger.debug(
                                        f"Found mods via server_source (ID) for {server_name}"
                                    )
                                    mod_ids = [
                                        (
                                            str(m)
                                            if isinstance(m, (str, int))
                                            else str(
                                                m.get("workshopId")
                                                or m.get("steamWorkshopId")
                                                or m.get("id", "")
                                            )
                                        )
                                        for m in fresh_data.get("mods", [])
                                    ]
                                    mod_ids = [
                                        m for m in mod_ids if m and str(m).isdigit()
                                    ]

                            if (
                                not mod_ids
                                and server_ip
                                and server_port
                                and server_source_service is not None
                            ):
                                logger.debug(
                                    f"Attempting fallback via IP/Port for {server_name}"
                                )
                                fresh_data = (
                                    server_source_service.get_server_by_ip_port(
                                        server_ip, int(server_port)
                                    )
                                )
                                if fresh_data and fresh_data.get("mods"):
                                    logger.debug(
                                        f"Found mods via server_source (IP/Port) for {server_name}"
                                    )
                                    mod_ids = [
                                        (
                                            str(m)
                                            if isinstance(m, (str, int))
                                            else str(
                                                m.get("workshopId")
                                                or m.get("steamWorkshopId")
                                                or m.get("id", "")
                                            )
                                        )
                                        for m in fresh_data.get("mods", [])
                                    ]
                                    mod_ids = [
                                        m for m in mod_ids if m and str(m).isdigit()
                                    ]

                        if not mod_ids:
                            logger.debug(
                                f"No mods found after all fetch attempts for {server_name}"
                            )

                        # Fallback to A2S if all else failed
                        if not mod_ids and server_ip and server_port and server_id:
                            # Only use A2S if explicitly requested or as fallback
                            a2s_service = self._a2s_query_service
                            # portQuery may be present but 0 (invalid from source):
                            # falling back to the game port avoids querying port 0.
                            server_query_port = (
                                server_info.get("portQuery") or server_port
                            )
                            timeout = (
                                8.0 if str(server_id).startswith("steam_") else 5.0
                            )

                            # Check if server is cached as offline - if so, use existing cached mod data
                            cache_key = f"{server_ip}:{int(server_query_port)}"
                            # Use public method if available, otherwise skip offline check
                            is_offline = (
                                a2s_service.is_server_cached_offline(cache_key)
                                if (
                                    a2s_service is not None
                                    and hasattr(a2s_service, "is_server_cached_offline")
                                )
                                else False
                            )
                            if is_offline:
                                logger.info(
                                    f"Server {server_name} is cached as offline, using existing mod data"
                                )
                                # For favorite servers, ALWAYS use existing cached mod data if available
                                # Favorite server mods are NEVER 'unused' regardless of server status
                                existing_mod_ids = details_of(server_info).get(
                                    "modIds", []
                                )
                                if existing_mod_ids:
                                    filtered_mod_ids = [
                                        str(mod_id)
                                        for mod_id in existing_mod_ids
                                        if mod_id and str(mod_id).isdigit()
                                    ]
                                    if filtered_mod_ids:
                                        mod_ids = filtered_mod_ids
                                        logger.info(
                                            f"Using cached mod data for favorite server {server_name}: {len(filtered_mod_ids)} mods (never unused)"
                                        )
                                        return server_info, filtered_mod_ids
                                # No usable cached mod data (absent or only the
                                # "modded" placeholder): the state is unknown.
                                return server_info, None  # Signal to skip this server
                            elif a2s_service is not None:
                                a2s_result = a2s_service.get_server_mods(
                                    server_ip,
                                    int(server_port),
                                    int(server_query_port),
                                    timeout=timeout,
                                )
                                if a2s_result and a2s_result[0]:
                                    mod_ids = [
                                        str(m.workshop_id) for m in a2s_result[0]
                                    ]
                                elif a2s_result and a2s_result[0] == []:
                                    # A2S answered with an empty mod list: the
                                    # server is confirmed vanilla.
                                    mod_ids = []
                                    logger.debug(
                                        f"A2S confirms no mods for {server_name} (vanilla)"
                                    )
                                else:
                                    # A2S unavailable or timed out: unknown state,
                                    # never assume vanilla.
                                    logger.warning(
                                        f"A2S did not answer for {server_name} - "
                                        f"mod list unknown, not vanilla"
                                    )

                        if mod_ids is not None:
                            # mod_ids can be [] (vanilla) or list of mod IDs
                            # Filter out empty mod IDs and the "modded" placeholder
                            # "modded" should never be persisted - it's a signal to re-fetch
                            filtered_mod_ids = [
                                str(mod_id)
                                for mod_id in mod_ids
                                if mod_id
                                and str(mod_id).isdigit()
                                and str(mod_id) != "modded"
                            ]
                            return server_info, filtered_mod_ids

                    except (
                        OSError,
                        RuntimeError,
                        ConnectionError,
                        TypeError,
                    ) as fetch_error:
                        logger.warning(
                            f"Failed to fetch mods for {server_name}: {fetch_error}"
                        )

                    return server_info, None

                # Execute in parallel using asyncio.to_thread so the event
                # loop stays free to process the async DZSA/A2S coroutines
                # that fetch_server_mods submits internally via async_runtime.
                # Using ThreadPoolExecutor + as_completed would block the
                # event loop and cause those submissions to deadlock.

                results = await asyncio.gather(
                    *(
                        asyncio.to_thread(
                            fetch_server_mods,
                            server,
                            selected_server_source,
                        )
                        for server in favorites_needing_update
                    ),
                    return_exceptions=True,
                )

                for result in results:
                    if isinstance(result, BaseException):
                        logger.error(
                            f"Error processing server mod fetch result: {result}"
                        )
                        continue
                    server, fetched_mod_ids = result
                    if fetched_mod_ids is not None:
                        logger.debug(
                            f"Fetched {len(fetched_mod_ids)} mods for server {server.get('name')}"
                        )
                        ensure_details(server)["modIds"] = fetched_mod_ids
                        all_base_mod_ids.update(fetched_mod_ids)
                        logger.info(
                            f"Retrieved {len(fetched_mod_ids)} mods for favorite server {server.get('name', server.get('id'))}"
                        )
                        updated_favorites.append(server)
                    else:
                        unresolved_servers.append(
                            str(server.get("name") or server.get("id") or "Unknown")
                        )
                        logger.warning(
                            f"No mod IDs fetched for {server.get('name')} - "
                            f"its mods are not counted as required"
                        )

                # Update the stored favorites with the new mod data
                # We only update fallback servers here. Tagged servers are not updated in fallback store.
                # This is acceptable as tagged servers should get fresh data from API anyway.
                if updated_favorites:
                    # Filter out servers that are not in fallback store to avoid adding them
                    fallback_ids = {
                        str(s.get("id"))
                        for s in self.server_manager.get_favorite_servers()
                    }
                    updates_for_fallback = [
                        s for s in updated_favorites if str(s.get("id")) in fallback_ids
                    ]

                    if updates_for_fallback:
                        for server_to_update in updates_for_fallback:
                            new_mod_ids = details_of(server_to_update).get("modIds", [])
                            server_id = str(server_to_update.get("id", ""))

                            # Check if mod data has actually changed before writing
                            existing_mod_ids: list[Any] = []
                            if server_id:
                                existing = self.server_manager.get_favorite_server_by_canonical_id(
                                    server_id
                                )
                                if existing:
                                    existing_mod_ids = details_of(existing).get(
                                        "modIds", []
                                    )

                            if new_mod_ids != existing_mod_ids:
                                # FIX D3: Don't overwrite existing data with empty result on fetch failure
                                if not new_mod_ids and existing_mod_ids:
                                    server_name = server_to_update.get(
                                        "name", server_id
                                    )
                                    logger.debug(
                                        f"Keeping existing modIds for {server_name} "
                                        f"(fetch returned no data, preserving {len(existing_mod_ids)} IDs)"
                                    )
                                    continue
                                logger.debug(
                                    f"Saving server {server_to_update.get('name')} with modIds: {new_mod_ids}"
                                )
                                self.server_manager.add_favorite_server(
                                    server_to_update
                                )
                            else:
                                logger.debug(
                                    f"Skipping update for {server_to_update.get('name')} - mod data unchanged"
                                )
                        logger.info(
                            f"Updated {len(updates_for_fallback)} fallback favorite servers with mod data"
                        )

                    # Invalidate the cache since we updated mod data
                    self.cache_service.invalidate_required_mods_cache()

            except (OSError, RuntimeError, ConnectionError) as e:
                logger.error(f"Failed to fetch mod data for favorite servers: {e}")

        if not all_base_mod_ids:
            logger.info("No mods found across all saved servers.")
            self._unresolved_servers = unresolved_servers
            self._total_servers = total_servers
            self._non_installable_mods = sorted(non_installable_mod_ids)
            self._unresolved_mods = []
            self.cache_service.set_required_mods_cache(set())
            return RequiredModsReport(
                mod_ids=set(),
                unresolved_servers=unresolved_servers,
                total_servers=total_servers,
                non_installable_mods=sorted(non_installable_mod_ids),
            )

        logger.info(
            f"Found {len(all_base_mod_ids)} unique base mods. Resolving all dependencies in one batch..."
        )

        logger.debug(f"Base mods before dependency resolution: {all_base_mod_ids}")

        try:
            # Get all dependencies
            all_required_mods = await self.mod_metadata_provider.get_mod_dependencies(
                list(all_base_mod_ids)
            )

            # CRITICAL FIX: Validate dependency compatibility
            validated_mods = await self._validate_dependency_compatibility(
                all_base_mod_ids, all_required_mods
            )

            if len(validated_mods) != len(all_required_mods):
                removed_mods = all_required_mods - validated_mods
                logger.warning(
                    f"Removed {len(removed_mods)} incompatible/broken dependencies: {removed_mods}"
                )
                all_required_mods = validated_mods

        except (OSError, RuntimeError, ConnectionError) as e:
            logger.error(f"Error resolving dependencies: {e}")
            # Fallback to base mods only if dependency resolution fails
            all_required_mods = all_base_mod_ids
            logger.warning(
                "Falling back to base mods only due to dependency resolution failure"
            )

        logger.info(
            f"Total unique mods required by all saved servers: {len(all_required_mods)}"
        )

        logger.debug(f"Required mods after dependency resolution: {all_required_mods}")

        # Upfront resolvability check: flag required mods whose Workshop
        # item cannot be resolved. They stay in mod_ids — they are still
        # required (consumers deciding which installed mods are safe to
        # delete must see them) — and are exposed via unresolved_mods so
        # install paths can skip or report them. An empty or failed
        # metadata response is unverifiable, not proof of absence, so it
        # fails open and flags nothing.
        unresolved_mods: list[str] = []
        if all_required_mods:
            try:
                mod_details = await self.mod_metadata_provider.get_workshop_mod_details(
                    list(all_required_mods)
                )
                if mod_details:
                    unresolved_mods = sorted(
                        mod_id
                        for mod_id in all_required_mods
                        if mod_id not in mod_details
                    )
                    if unresolved_mods:
                        logger.warning(
                            f"{len(unresolved_mods)} required mod(s) not resolvable: "
                            f"{unresolved_mods}"
                        )
            except (OSError, RuntimeError, ConnectionError, TimeoutError) as e:
                logger.warning(
                    f"Could not verify mod resolvability: {e}; "
                    "keeping all required mods"
                )

        self._unresolved_servers = unresolved_servers
        self._total_servers = total_servers
        self._non_installable_mods = sorted(non_installable_mod_ids)
        self._unresolved_mods = unresolved_mods
        if unresolved_servers:
            logger.warning(
                f"{len(unresolved_servers)} favorite server(s) could not be resolved: "
                f"{unresolved_servers}. Their mods are NOT counted as required."
            )
        self.cache_service.set_required_mods_cache(all_required_mods)
        return RequiredModsReport(
            mod_ids=all_required_mods,
            unresolved_servers=unresolved_servers,
            total_servers=total_servers,
            non_installable_mods=sorted(non_installable_mod_ids),
            unresolved_mods=unresolved_mods,
        )

    async def _get_all_favorite_servers_with_details(self) -> list[dict[str, Any]]:
        """Get all favorite servers with their details.

        Returns:
            List of favorite server dictionaries with details

        """
        servers = self.server_manager.get_favorite_servers()
        logger.debug(f"DEBUG: ServerManager returned {len(servers)} servers")
        return servers

    async def _validate_dependency_compatibility(
        self, base_mods: set[str], all_dependencies: set[str]
    ) -> set[str]:
        """Validate dependency compatibility.

        Args:
            base_mods: Set of base mod IDs
            all_dependencies: Set of all dependencies

        Returns:
            Set of validated mod IDs

        """
        from core.services.mods.validator_service import ModValidatorService

        validator = ModValidatorService(self.mod_metadata_provider)
        return await validator.validate_dependency_compatibility(
            base_mods, all_dependencies
        )
