"""Favorites manager component.

Handles favorite sync and deduplication for the server browser.
"""

from __future__ import annotations

import asyncio
import time
from concurrent.futures import CancelledError
from concurrent.futures import TimeoutError as FuturesTimeoutError
from typing import Any, cast

from PyQt6.QtCore import Qt

from core.i18n import _
from core.interfaces.server_interfaces import IFavoritesStore
from core.types.server import Server
from core.utils.exceptions import ServerFetchError
from core.utils.safe_logging import get_safe_logger
from gui.common.background_worker import SignalManager, Worker
from gui.server_browser.components.mod_ids_resolver import ModIdsResolver

logger = get_safe_logger(__name__)


class FavoritesManager:
    """Handles favorite sync and deduplication.

    Responsible for managing favorite servers, refreshing their data,
    and ensuring consistency with the main server list.
    """

    # Cache TTL for mod IDs lives in ModIdsResolver; kept as an alias.
    MOD_CACHE_TTL_SECONDS = ModIdsResolver.MOD_CACHE_TTL_SECONDS

    def __init__(self, controller: Any) -> None:
        """Initialize with reference to the main controller for state access."""
        self._controller = controller
        self._mod_ids_resolver = ModIdsResolver(controller)
        # Server index for O(1) lookup: {server_id: server}
        self._server_index: dict[str, dict[str, Any]] | None = None

    @property
    def _mod_query_cache(self) -> dict[tuple[str, int], dict[str, Any]]:
        """Mod query cache owned by the resolver (tests poke it directly)."""
        return self._mod_ids_resolver.cache

    def ensure_included(self) -> None:
        """Ensure all favorite servers are included in the server list.

        Handles deduplication by ID and IP:Port to prevent 'Rank: N/A' duplicates.
        """
        favorite_servers = (
            self._controller.server_manager_service.get_favorite_servers()
        )
        logger.debug(
            "ensure_included: %d favorite server(s) loaded, %d server(s) in list",
            len(favorite_servers),
            len(self._controller._all_servers),
        )
        if not favorite_servers:
            return

        servers_before = len(self._controller._all_servers)

        # Create lookups for existing servers
        current_ids, current_ip_ports = self._create_lookups()

        # Process each favorite server
        favorites_to_update: list[dict[str, Any]] = []
        for fav_server in favorite_servers:
            self._process_favorite(
                fav_server, current_ids, current_ip_ports, favorites_to_update
            )

        # Update favorites if needed
        if favorites_to_update:
            for fav in favorites_to_update:
                self._controller.server_manager_service.add_favorite_server(fav)

        # Appended favorites break the sorted order of _all_servers
        if len(self._controller._all_servers) > servers_before:
            self._controller._needs_sort = True
        logger.debug(
            "ensure_included done: %d appended, %d favorite(s) processed",
            len(self._controller._all_servers) - servers_before,
            len(favorite_servers),
        )

    @staticmethod
    def _extract_server_ids(server: dict[str, Any]) -> set[str]:
        """Extract all possible IDs from a server dict.

        Returns a set of string IDs that can be used to identify the server.
        """
        ids: set[str] = set()

        # Top level IDs
        for key in ("id", "battlemetrics_id", "steam_id"):
            val = server.get(key)
            if val is not None:
                ids.add(str(val))

        # Nested IDs in details
        details = server.get("details")
        if isinstance(details, dict):
            for key in ("steamId", "id"):
                val = details.get(key)
                if val is not None:
                    ids.add(str(val))

        return ids

    def _create_lookups(self) -> tuple[set[str], set[str]]:
        """Create lookup sets for existing server IDs and IP:Port combinations."""
        current_ids: set[str] = set()
        current_ip_ports: set[str] = set()

        for server in self._controller._all_servers:
            # Extract all IDs using the helper method
            current_ids.update(self._extract_server_ids(server))

            # Extract IP:port combinations
            ip = server.get("ip")
            if ip:
                port = server.get("port")
                if port:
                    current_ip_ports.add(f"{ip}:{port}")
                port_query = server.get("portQuery")
                if port_query:
                    current_ip_ports.add(f"{ip}:{port_query}")

        return current_ids, current_ip_ports

    def _process_favorite(
        self,
        fav_server: dict[str, Any],
        current_ids: set[str],
        current_ip_ports: set[str],
        favorites_to_update: list[dict[str, Any]],
    ) -> None:
        """Process a single favorite server and add/update if needed."""
        fav_id = fav_server.get("id")
        fav_bm_id = fav_server.get("battlemetrics_id")
        fav_steam_id = fav_server.get("steam_id")

        fav_ip = fav_server.get("ip")
        fav_port = fav_server.get("port")
        fav_port_query = fav_server.get("portQuery")

        fav_ip_port = f"{fav_ip}:{fav_port}" if fav_ip and fav_port else None
        fav_ip_port_query = (
            f"{fav_ip}:{fav_port_query}" if fav_ip and fav_port_query else None
        )

        # Check if server exists by ID
        exists_by_id = self._exists_by_id(fav_id, fav_bm_id, fav_steam_id, current_ids)

        # Check if server exists by IP:Port
        exists_by_ip_port = (fav_ip_port and fav_ip_port in current_ip_ports) or (
            fav_ip_port_query and fav_ip_port_query in current_ip_ports
        )

        if not exists_by_id and not exists_by_ip_port:
            # Server not found in list -> Add it
            self._add_to_list(fav_server, current_ids, current_ip_ports)
        elif exists_by_id:
            # Server exists by ID -> Update rank if needed
            self._update_rank(
                fav_server, fav_id, fav_bm_id, fav_steam_id, favorites_to_update
            )

    @staticmethod
    def _exists_by_id(
        fav_id: Any, fav_bm_id: Any, fav_steam_id: Any, current_ids: set[str]
    ) -> bool:
        """Check if a server exists in the current list by ID."""
        return (
            (fav_id and str(fav_id) in current_ids)
            or (fav_bm_id and str(fav_bm_id) in current_ids)
            or (fav_steam_id and str(fav_steam_id) in current_ids)
        )

    def _add_to_list(
        self,
        fav_server: dict[str, Any],
        current_ids: set[str],
        current_ip_ports: set[str],
    ) -> None:
        """Add a favorite server to the server list and update lookups."""
        fav_server_copy = Server(fav_server)
        fav_server_copy.from_favorites = True
        self._controller._all_servers.append(fav_server_copy)

        # Update lookups to prevent adding duplicates if favorites list has duplicates
        fav_id = fav_server.get("id")
        fav_bm_id = fav_server.get("battlemetrics_id")
        fav_steam_id = fav_server.get("steam_id")
        fav_ip = fav_server.get("ip")
        fav_port = fav_server.get("port")
        fav_port_query = fav_server.get("portQuery")

        if fav_id:
            current_ids.add(str(fav_id))
        if fav_bm_id:
            current_ids.add(str(fav_bm_id))
        if fav_steam_id:
            current_ids.add(str(fav_steam_id))

        fav_ip_port = f"{fav_ip}:{fav_port}" if fav_ip and fav_port else None
        fav_ip_port_query = (
            f"{fav_ip}:{fav_port_query}" if fav_ip and fav_port_query else None
        )

        if fav_ip_port:
            current_ip_ports.add(fav_ip_port)
        if fav_ip_port_query:
            current_ip_ports.add(fav_ip_port_query)

    def _update_rank(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        fav_server: dict[str, Any],
        fav_id: Any,
        fav_bm_id: Any,
        fav_steam_id: Any,
        favorites_to_update: list[dict[str, Any]],
    ) -> None:
        """Update the rank of a favorite server if needed."""
        # Find the existing server object. Matching must mirror
        # _exists_by_id: any favorite id (id / battlemetrics_id / steam_id)
        # against any id carried by the server (top-level or details).
        fav_ids = {
            str(v)
            for v in (fav_id, fav_bm_id, fav_steam_id)
            if v is not None and str(v)
        }
        existing_server = next(
            (
                s
                for s in self._controller._all_servers
                if fav_ids & self._extract_server_ids(s)
            ),
            None,
        )
        if (
            existing_server
            and "api_rank" in existing_server
            and fav_server.get("api_rank") != existing_server["api_rank"]
        ):
            fav_server["api_rank"] = existing_server["api_rank"]
            favorites_to_update.append(fav_server)

    @staticmethod
    def _matches_server_id(server: dict[str, Any], server_id: str) -> bool:
        """Check whether a server dict matches a canonical favorite id.

        The canonical id is ``ip:port`` but API sources use their own id
        schemes (``steam_ip_port``, numeric BattleMetrics ids…), so both
        the ``id`` field and the ``ip:port`` pair are compared.
        """
        if str(server.get("id") or "") == server_id:
            return True
        ip = server.get("ip")
        port = server.get("port")
        return bool(ip and port and f"{ip}:{port}" == server_id)

    def handle_added(self, server_id: str, server: dict[str, Any]) -> None:
        """Handle realtime favorite added event."""
        if self._controller._favorites_bulk_update:
            return
        existing_server = next(
            (
                s
                for s in self._controller._all_servers
                if self._matches_server_id(s, server_id)
            ),
            None,
        )

        if existing_server is None:
            server_copy = Server(server)
            server_copy.from_favorites = True
            self._controller._all_servers.append(server_copy)
            # The appended server has no api_rank and breaks the sorted
            # order — flag the list dirty so apply_filters re-sorts.
            self._controller._needs_sort = True

        self.invalidate_server_index()
        # apply_filters() sorts via _prepare() when _needs_sort is set
        # and updates the UI itself.
        self._controller.apply_filters(self._controller._current_filters)

        logger.debug(f"Realtime favorite added: {server_id}")

    def handle_removed(self, server_id: str) -> None:
        """Handle realtime favorite removed event."""
        if self._controller._favorites_bulk_update:
            return
        self._controller._all_servers = [
            s
            for s in self._controller._all_servers
            if not (s.get("_from_favorites") and self._matches_server_id(s, server_id))
        ]

        self.invalidate_server_index()
        self._controller.apply_filters(self._controller._current_filters)

        logger.debug(f"Realtime favorite removed: {server_id}")

    def refresh_async(self) -> None:
        """Asynchronously refresh favorite servers data from API."""
        worker = Worker(self._refresh_worker, name="Refresh Favorite Servers")
        worker.signals.result.connect(self.handle_refresh_result, Qt.ConnectionType.UniqueConnection)  # type: ignore[call-arg]
        worker.signals.error.connect(
            self.handle_refresh_error,
            Qt.ConnectionType.UniqueConnection,  # type: ignore[call-arg]
        )
        if self._controller.threadpool is not None:
            self._controller.threadpool.start(worker)

    def _refresh_worker(self, **_kwargs: Any) -> tuple[list[dict[str, Any]], bool]:
        """Worker function to refresh favorite servers data.

        Returns a tuple of (updated_favorites, needs_update).

        Uses concurrent A2S queries limited to 5 parallel connections for
        performance, while preserving order of favorites in the result.
        """
        # Pre-flight: abort immediately if shutdown has been requested
        if SignalManager().is_shutdown_requested():
            logger.info("Favorite refresh skipped: application shutdown in progress")
            return [], False

        # Rebuild the lookup index from the current server list — _all_servers
        # may have been replaced since the last refresh.
        self.invalidate_server_index()
        self._get_server_index()

        favorite_servers = (
            self._controller.server_manager_service.get_favorite_servers()
        )
        if not favorite_servers:
            return [], False

        refresh_start = time.time()
        logger.info(f"Refreshing {len(favorite_servers)} favorite servers...")

        try:
            runtime = getattr(self._controller, "_async_runtime", None)
            if runtime is None or not runtime.is_running():
                raise RuntimeError("AsyncRuntime not started")

            async def _refresh_all() -> list[tuple[dict[str, Any], bool]]:
                semaphore = asyncio.Semaphore(5)

                async def _guarded(
                    fav: dict[str, Any],
                ) -> tuple[dict[str, Any], bool]:
                    async with semaphore:
                        loop = asyncio.get_running_loop()
                        return await loop.run_in_executor(
                            None, self._refresh_single, fav
                        )

                tasks = [
                    asyncio.ensure_future(_guarded(fav)) for fav in favorite_servers
                ]
                results = await asyncio.gather(*tasks, return_exceptions=True)
                processed: list[tuple[dict[str, Any], bool]] = []
                for fav, result in zip(favorite_servers, results, strict=True):
                    # BaseException: asyncio.CancelledError is not an
                    # Exception subclass and would slip through a plain
                    # isinstance check, then crash the tuple unpack below.
                    if isinstance(result, BaseException):
                        logger.error(
                            f"Error refreshing favorite {fav.get('id')}: {result}"
                        )
                        processed.append((fav, False))
                    else:
                        processed.append(result)
                return processed

            future = runtime.submit_coroutine(_refresh_all)

            # Poll for completion so we can detect shutdown requests
            # without blocking for the full 120s timeout.
            results: list[tuple[dict[str, Any], bool]] = []
            deadline = time.monotonic() + 120.0
            while True:
                try:
                    results = future.result(timeout=1.0)
                    break
                except FuturesTimeoutError:
                    if future.cancelled():
                        logger.info("Favorite refresh cancelled")
                        return [], False
                    if SignalManager().is_shutdown_requested():
                        logger.info(
                            "Favorite refresh cancelled: application shutdown in "
                            "progress"
                        )
                        return [], False
                    if time.monotonic() > deadline:
                        raise FuturesTimeoutError(
                            "Favorite refresh timed out after 120s"
                        ) from None
                except CancelledError:
                    logger.info("Favorite refresh cancelled")
                    return [], False
        except (
            RuntimeError,
            TimeoutError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
        ) as e:
            if SignalManager().is_shutdown_requested():
                return [], False
            logger.error(f"Parallel favorite refresh failed: {e}")
            results = [self._refresh_single(fav) for fav in favorite_servers]

        updated_favorites: list[dict[str, Any]] = []
        needs_update = False

        for updated_fav, server_updated in results:
            updated_favorites.append(updated_fav)
            if server_updated:
                needs_update = True

        # Safety check: ensure we didn't lose servers
        if len(updated_favorites) != len(favorite_servers):
            logger.error(
                f"CRITICAL: Lost servers during refresh! Input: "
                f"{len(favorite_servers)}, Output: {len(updated_favorites)}"
            )
            logger.info(
                "favorite_refresh finished success=False reason=lost_servers "
                "elapsed=%.1fs",
                time.time() - refresh_start,
            )
            return [], False

        logger.info(
            "favorite_refresh finished success=True count=%d updated=%s "
            "elapsed=%.1fs",
            len(updated_favorites),
            needs_update,
            time.time() - refresh_start,
        )
        return updated_favorites, needs_update

    def handle_refresh_result(self, result: tuple[list[dict[str, Any]], bool]) -> None:
        """Handle the result of the favorite servers refresh worker."""
        controller = self._controller
        controller._favorites_refresh_in_progress = False
        controller._favorites_refreshed = True
        updated_favorites, needs_update = result
        if not updated_favorites:
            return

        unresolved_keys: set[str] = set()
        skipped = 0
        # Suppress per-favorite realtime handlers during the bulk update —
        # each add_favorite_server emits favorite_added, and the final
        # apply_filters below covers all changes at once.
        controller._favorites_bulk_update = True
        try:
            for server_to_update in updated_favorites:
                if server_to_update.pop("_refresh_unresolved", False):
                    unresolved_key = self._unresolved_key(server_to_update)
                    if unresolved_key:
                        unresolved_keys.add(unresolved_key)

                old_server_id = server_to_update.get("_old_id")
                new_server_id = server_to_update.get("id")

                if old_server_id and new_server_id and old_server_id != new_server_id:
                    logger.info(
                        f"IP migration detected: {old_server_id} -> {new_server_id}"
                    )
                    controller.server_manager_service.remove_favorite_server_by_id(
                        old_server_id
                    )

                if not controller.server_manager_service.add_favorite_server(
                    server_to_update
                ):
                    skipped += 1
        finally:
            controller._favorites_bulk_update = False

        if skipped:
            logger.debug(f"Skipped {skipped} already-favorite server(s) during refresh")

        stale_changed = self._mark_stale_favorites(unresolved_keys)

        if controller._mod_business_logic_service is not None:
            controller._mod_business_logic_service.invalidate_required_mods_cache()

        if needs_update:
            controller.server_filter_service.invalidate_cache()
            controller._all_servers = [
                s for s in controller._all_servers if not s.get("_from_favorites")
            ]
            controller._full_servers = list(controller._all_servers)

            controller.apply_filters(controller._current_filters)

        if needs_update or stale_changed:
            controller._update_ui()

    def handle_refresh_error(self, error: str) -> None:
        """Handle a favorite refresh worker failure."""
        self._controller._favorites_refresh_in_progress = False
        logger.error(f"Error refreshing favorites: {error}")

        from gui.common.toast_notification import ToastLevel, show_toast

        show_toast(
            _("Error refreshing favorites: {}").format(error),
            ToastLevel.ERROR,
        )

    @staticmethod
    def _unresolved_key(server: dict[str, Any]) -> str:
        """Return the ip:port key used to match unresolved favorites."""
        ip = server.get("ip")
        port = server.get("port")
        if ip and port:
            return f"{ip}:{port}"
        return str(server.get("id") or "")

    def _mark_stale_favorites(self, unresolved_keys: set[str]) -> bool:
        """Flag favorite entries that could not be resolved by the source.

        Sets ``_favorite_stale`` on in-memory server dicts only — the flag
        is never persisted to the favorites store. Returns True when at
        least one flag changed.
        """
        controller = self._controller
        changed = False
        for server in controller._all_servers:
            if not controller.server_manager_service.is_favorite(server):
                continue
            key = self._unresolved_key(server)
            stale = key in unresolved_keys
            if server.favorite_stale != stale:
                server.favorite_stale = stale
                changed = True
        return changed

    def _build_server_index(self) -> dict[str, dict[str, Any]]:
        """Build an index of servers for O(1) lookup.

        Returns a dict mapping server IDs to server data.
        The index includes:
        - Top-level 'id' field
        - IP:port combination
        - Nested 'steamId' from details
        """
        index: dict[str, dict[str, Any]] = {}

        for server in self._controller._all_servers:
            # Index by top-level ID
            server_id_val = server.get("id")
            if server_id_val is not None:
                index[str(server_id_val)] = server

            # Index by stable platform identifiers
            for key in ("battlemetrics_id", "steam_id"):
                stable_id = server.get(key)
                if stable_id is not None:
                    index[str(stable_id)] = server

            # Index by IP:port combination
            ip = server.get("ip")
            port = server.get("port")
            if ip and port:
                index[f"{ip}:{port}"] = server

            # Index by nested steamId
            details = server.get("details")
            if isinstance(details, dict):
                steam_id = details.get("steamId")
                if steam_id is not None:
                    index[str(steam_id)] = server

        return index

    def _get_server_index(self) -> dict[str, dict[str, Any]]:
        """Get or build the server index."""
        if self._server_index is None:
            self._server_index = self._build_server_index()
        return self._server_index

    def _find_server_in_memory(self, server_id: str) -> dict[str, Any] | None:
        """Search for a server in the in-memory server list to avoid API calls.

        Uses an index for O(1) lookup performance.

        Args:
            server_id: The server ID (typically "ip:port").

        Returns:
            Server data if found in memory, None otherwise.

        """
        index = self._get_server_index()
        return index.get(server_id)

    def invalidate_server_index(self) -> None:
        """Invalidate the server index to force rebuild on next access."""
        self._server_index = None
        logger.debug("Server index invalidated")

    def _verify_server_consistency(
        self,
        fav_server: dict[str, Any],
        fresh_server_data: dict[str, Any],
        server_id: str,
    ) -> bool:
        """Verify that fresh_server_data corresponds to the expected server.

        Args:
            fav_server: The favorite server data.
            fresh_server_data: The fresh server data to verify.
            server_id: The expected server ID.

        Returns:
            True if data is consistent, False otherwise.

        """
        # Check IP:port match if available
        fav_ip = fav_server.get("ip")
        fav_port = fav_server.get("port")
        fresh_ip = fresh_server_data.get("ip")
        fresh_port = fresh_server_data.get("port")

        if (
            fav_ip
            and fav_port
            and fresh_ip
            and fresh_port
            and (fav_ip != fresh_ip or str(fav_port) != str(fresh_port))
        ):
            logger.warning(
                f"Server data mismatch for {server_id}: "
                f"expected {fav_ip}:{fav_port}, got {fresh_ip}:{fresh_port}"
            )
            return False

        return True

    def _find_by_stable_id(self, fav_server: dict[str, Any]) -> dict[str, Any] | None:
        """Find a server by stable platform identifiers.

        Uses ``battlemetrics_id`` (direct source lookup) and Steam identifiers
        (in-memory index) to locate a server whose IP **and** name changed.
        """
        battlemetrics_id = fav_server.get("battlemetrics_id")
        if battlemetrics_id:
            try:
                match = self._controller.server_source.get_server_by_id(
                    str(battlemetrics_id)
                )
            except (
                AttributeError,
                RuntimeError,
                OSError,
                ValueError,
                TypeError,
                KeyError,
                ServerFetchError,
            ) as e:
                logger.debug(f"Stable-ID lookup failed for {battlemetrics_id}: {e}")
                match = None
            if match:
                return cast(dict[str, Any], match)

        details = fav_server.get("details")
        candidates: list[Any] = [fav_server.get("steam_id")]
        if isinstance(details, dict):
            candidates.extend((details.get("steamId"), details.get("id")))
        for candidate in candidates:
            if candidate is None:
                continue
            match = self._find_server_in_memory(str(candidate))
            if match is not None:
                return match
        return None

    def _refresh_single(
        self, fav_server: dict[str, Any]
    ) -> tuple[dict[str, Any], bool]:
        """Refresh a single favorite server and return updated data with update flag."""
        server_id = fav_server.get("id")
        if not server_id:
            return fav_server, False

        try:
            # Optimization: search in-memory first to avoid API calls
            fresh_server_data = self._find_server_in_memory(server_id)
            from_memory = fresh_server_data is not None
            if fresh_server_data is not None:
                logger.debug(f"Server {server_id} found in memory cache")
            else:
                logger.debug(f"Server {server_id} not in memory, fetching from API")
                fresh_server_data = self._controller.server_source.get_server_by_id(
                    server_id
                )

            if fresh_server_data:
                # Verify data consistency before using it
                if not self._verify_server_consistency(
                    fav_server, fresh_server_data, server_id
                ):
                    logger.warning(f"Skipping inconsistent data for {server_id}")
                    return fav_server, False

                ip = fav_server.get("ip")
                port = fav_server.get("port")
                server_name = fav_server.get("name")
                # Prefer battlemetrics_id from fav_server, fallback to fresh data
                battlemetrics_id = fav_server.get(
                    "battlemetrics_id"
                ) or fresh_server_data.get("id")

                mod_ids: list[str] | None = None
                if ip and port:
                    mod_ids = self._query_mod_ids(
                        ip, port, server_name, battlemetrics_id, fresh_server_data
                    )
                    if mod_ids is not None:
                        # Only persist mod IDs that contain valid numeric workshop IDs.
                        # The "modded" placeholder indicates a modded server without
                        # retrievable workshop IDs, and should not be stored as modIds.
                        has_valid_mod_ids = any(str(m).isdigit() for m in mod_ids if m)
                        if has_valid_mod_ids:
                            if "details" not in fresh_server_data:
                                fresh_server_data["details"] = {}
                            fresh_server_data["details"]["modIds"] = mod_ids
                            fresh_server_data["mods"] = mod_ids

                # Summary log for debugging
                source = "memory" if from_memory else "API"
                mod_count = len(mod_ids) if mod_ids else 0
                is_modded = mod_ids == ["modded"] if mod_ids else False
                logger.debug(
                    f"Refreshed {server_id}: source={source}, "
                    f"mods={mod_count}, modded={is_modded}"
                )

                return self._update_with_fresh_data(
                    fav_server, fresh_server_data, server_id
                )

            # The server may have moved (new IP **and** new name): try stable
            # platform identifiers before falling back to name search.
            stable_match = self._find_by_stable_id(fav_server)
            if stable_match is not None:
                logger.info(
                    f"Server {server_id} found via stable identifier at "
                    f"{stable_match.get('ip')}:{stable_match.get('port')}"
                )
                updated_fav, _ = self._update_with_fresh_data(
                    fav_server, stable_match, server_id
                )
                new_id = IFavoritesStore.canonical_server_id(
                    stable_match.get("ip"), stable_match.get("port")
                )
                if new_id and new_id != server_id:
                    updated_fav["_old_id"] = server_id
                    logger.info(
                        f"Stable-ID migration detected: {server_id} -> {new_id}"
                    )
                if new_id:
                    updated_fav["id"] = new_id
                return updated_fav, True

            server_name = fav_server.get("name")
            if server_name:
                logger.info(
                    f"Server {server_id} not found by IP:PORT, trying search "
                    f"by name: {server_name}"
                )
                try:
                    for page in self._controller.server_source.get_servers_paginated(
                        filters={"search": server_name},
                        force_refresh=True,
                    ):
                        for server in page:
                            if server.get("name", "").lower() != server_name.lower():
                                continue
                            # Same name on a different map is likely a
                            # different community — refuse the migration
                            # rather than re-pointing the favorite to a
                            # homonym. Unknown maps on either side are
                            # tolerated (cannot disprove the match).
                            fav_map = str(fav_server.get("map") or "").lower()
                            srv_map = str(server.get("map") or "").lower()
                            if fav_map and srv_map and fav_map != srv_map:
                                logger.info(
                                    f"Skipping name match {server_name} on "
                                    f"map {server.get('map')}: favorite is on "
                                    f"{fav_server.get('map')}"
                                )
                                continue
                            logger.info(
                                f"Found server by name: {server_name} at new "
                                f"IP:PORT {server.get('ip')}:{server.get('port')}"
                            )
                            new_ip = server.get("ip")
                            new_port = server.get("port")
                            new_id = (
                                f"{new_ip}:{new_port}" if new_ip and new_port else None
                            )

                            updated_fav = fav_server.copy()
                            updated_fav["ip"] = new_ip
                            updated_fav["port"] = new_port

                            if new_id and new_id != server_id:
                                updated_fav["_old_id"] = server_id
                                logger.info(
                                    f"IP migration detected: {server_id} -> {new_id}"
                                )
                            updated_fav["id"] = new_id

                            return updated_fav, True
                except (
                    AttributeError,
                    RuntimeError,
                    OSError,
                    ValueError,
                    TypeError,
                    KeyError,
                ) as search_error:
                    logger.warning(
                        f"Search by name failed for {server_name}: {search_error}"
                    )

            logger.warning(
                f"Server {server_id} not found in source, keeping existing data."
            )
            unresolved = fav_server.copy()
            unresolved["_refresh_unresolved"] = True
            return unresolved, False
        except ConnectionError as e:
            logger.warning(f"Connection error refreshing {server_id}: {e}")
            return fav_server, False
        except TimeoutError as e:
            logger.warning(f"Timeout refreshing {server_id}: {e}")
            return fav_server, False
        except (OSError, RuntimeError) as e:
            logger.warning(f"System error refreshing {server_id}: {e}")
            return fav_server, False
        except (ValueError, TypeError, AttributeError, KeyError) as e:
            logger.warning(f"Data error refreshing {server_id}: {e}")
            return fav_server, False
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.error(
                f"Unexpected error refreshing {server_id}: {type(e).__name__}: {e}"
            )
            return fav_server, False

    def _get_cached_mod_ids(self, ip: str, port: int) -> list[str] | None:
        """Retrieve mod IDs from cache if valid (delegates to resolver)."""
        return self._mod_ids_resolver.get_cached_mod_ids(ip, port)

    def _set_cached_mod_ids(
        self, ip: str, port: int, mod_ids: list[str] | None
    ) -> None:
        """Store mod IDs in cache with current timestamp."""
        self._mod_ids_resolver.set_cached_mod_ids(ip, port, mod_ids)

    def _query_mod_ids(
        self,
        ip: str,
        port: int,
        server_name: str | None = None,
        battlemetrics_id: str | None = None,
        server_data: dict[str, Any] | None = None,
    ) -> list[str] | None:
        """Query mod IDs from the currently selected server source."""
        return self._mod_ids_resolver.query_mod_ids(
            ip, port, server_name, battlemetrics_id, server_data
        )

    def _query_dzsa_mod_ids(self, ip: str, port: int) -> list[str] | None:
        """Query DZSA for mod IDs for a specific server."""
        return self._mod_ids_resolver.query_dzsa_mod_ids(ip, port)

    def _query_battlemetrics_mod_ids(
        self,
        ip: str,
        port: int,
        server_name: str | None = None,
        battlemetrics_id: str | None = None,
    ) -> list[str] | None:
        """Query BattleMetrics for mod IDs for a specific server."""
        return self._mod_ids_resolver.query_battlemetrics_mod_ids(
            ip, port, server_name, battlemetrics_id
        )

    def _query_steam_mod_ids(
        self,
        ip: str,
        port: int,
        server_data: dict[str, Any] | None = None,
    ) -> list[str] | None:
        """Query Steam API for mod status for a specific server."""
        return self._mod_ids_resolver.query_steam_mod_ids(ip, port, server_data)

    @staticmethod
    def _update_with_fresh_data(
        fav_server: dict[str, Any],
        fresh_server_data: dict[str, Any],
        server_id: str,
    ) -> tuple[dict[str, Any], bool]:
        """Update a favorite server with fresh data, preserving existing mods."""
        updated_fav = fav_server.copy()

        existing_details = fav_server.get("details", {})
        existing_mod_ids = existing_details.get("modIds", [])
        existing_is_modded = fav_server.get("is_modded", False)
        existing_mod_status = fav_server.get("mod_status")

        valid_mod_ids = [
            str(m)
            for m in existing_mod_ids
            if m and str(m) != "modded" and str(m).isdigit()
        ]
        if valid_mod_ids:
            logger.debug(
                f"Preserving {len(valid_mod_ids)} existing mods for server {server_id}"
            )

        fresh_data_clean = fresh_server_data.copy()
        if "id" in fresh_data_clean:
            if str(fresh_data_clean["id"]).isdigit():
                updated_fav["battlemetrics_id"] = fresh_data_clean["id"]
            del fresh_data_clean["id"]

        fresh_details = fresh_data_clean.get("details", {})
        fresh_mod_ids = fresh_details.get("modIds", []) if fresh_details else []

        if not fresh_mod_ids and existing_is_modded and existing_mod_status == "MODDED":
            logger.debug(
                f"Fresh data has no modIds but server is known modded, "
                f"preserving mod status for {server_id}"
            )
            fresh_data_clean["is_modded"] = True
            fresh_data_clean["mod_status"] = "MODDED"

        updated_fav.update(fresh_data_clean)

        if valid_mod_ids:
            FavoritesManager._restore_mod_ids_to_favorite(
                updated_fav, fresh_server_data, valid_mod_ids, server_id
            )
        elif (
            not fresh_mod_ids and existing_is_modded and existing_mod_status == "MODDED"
        ):
            if "details" not in updated_fav:
                updated_fav["details"] = {}
            updated_fav["details"]["modIds"] = []
            logger.debug(f"Preserved modded status for {server_id} with empty modIds")

        return updated_fav, True

    @staticmethod
    def _restore_mod_ids_to_favorite(
        updated_fav: dict[str, Any],
        fresh_server_data: dict[str, Any],
        valid_mod_ids: list[str],
        server_id: str,
    ) -> None:
        """Restore modIds to a favorite server if they were wiped during update.

        Only restores if fresh data has no valid mod IDs, preserving existing
        valid mod IDs when fresh data contains only the "modded" placeholder.
        """
        if "details" not in updated_fav:
            updated_fav["details"] = {}

        fresh_details = fresh_server_data.get("details", {})
        fresh_mod_ids = fresh_details.get("modIds", [])

        # Check if fresh data has only "modded" placeholder (no valid IDs)
        has_valid_mod_ids = any(str(m).isdigit() for m in fresh_mod_ids if m)

        if not has_valid_mod_ids:
            updated_fav["details"]["modIds"] = valid_mod_ids
            logger.debug(
                f"Restored {len(valid_mod_ids)} mods for server {server_id} "
                f"after update (fresh data had only placeholder)"
            )
        else:
            # Fresh data has valid IDs, no need to restore existing IDs
            logger.debug(
                f"Fresh data has valid mod IDs for {server_id}, not restoring "
                f"existing IDs"
            )
