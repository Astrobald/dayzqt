"""A2S INFO batch prober for the visible server page.

Probes A2S_INFO (single round-trip, no rules/mods challenge) for the
servers currently displayed, bounded by a global semaphore. Results are
merged into the server dicts and emitted one by one so the table can
refresh progressively. Successful results are cached in the shared
A2S cache; failures mark the server offline for the offline TTL.
"""

from __future__ import annotations

import asyncio
import threading
import time
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QObject, pyqtSignal

from core.interfaces.infrastructure_interfaces import IAsyncRuntime
from core.types.a2s_data_classes import ServerInfo
from core.utils.safe_logging import get_safe_logger

from ..input_validator import InputValidator

if TYPE_CHECKING:
    from core.interfaces.server_interfaces import IAsyncA2SQueryService

logger = get_safe_logger(__name__)

BATCH_MAX_CONCURRENT = 32
BATCH_QUERY_TIMEOUT = 3.0


class A2SInfoProber(QObject):
    """Background A2S_INFO prober for the visible page of servers."""

    server_info_updated = pyqtSignal(dict)

    def __init__(
        self,
        a2s_query_service: IAsyncA2SQueryService,
        parent: QObject | None = None,
        async_runtime: IAsyncRuntime | None = None,
    ) -> None:
        """Initialize the prober with the shared A2S query service."""
        super().__init__(parent)
        self._service = a2s_query_service
        self._async_runtime = async_runtime
        self._probe_running = False
        self._probe_again = False
        self._pending_servers: list[dict[str, Any]] = []
        # Ownership token of the currently running probe pass. Guards
        # _probe_running/_probe_again/_pending_servers: they are written
        # from the GUI thread and read on the AsyncRuntime loop.
        self._state_lock = threading.Lock()
        self._probe_owner: object | None = None

    def probe_servers(self, servers: list[dict[str, Any]]) -> None:
        """Schedule a probe pass over the given servers.

        Single-flight: if a pass is already running, the latest server
        list is stored and probed again once the current pass ends.
        """
        with self._state_lock:
            self._pending_servers = list(servers)
            if self._probe_running:
                self._probe_again = True
                return
            self._probe_running = True
            self._probe_again = False
            owner = object()
            self._probe_owner = owner
        try:
            if self._async_runtime is None:
                raise RuntimeError("AsyncRuntime not available")
            self._async_runtime.submit_fire_and_forget(self._run_probe(owner))
        except RuntimeError:
            with self._state_lock:
                self._probe_running = False
                self._probe_owner = None
            logger.debug("AsyncRuntime unavailable, skipping A2S batch probe")

    async def _run_probe(self, owner: object | None = None) -> None:
        """Run probe passes until no newer page was requested.

        ``owner`` identifies this pass: the finally block only clears
        ``_probe_running`` when it still owns the flag, so a pass that
        was superseded by a newer ``probe_servers`` call cannot clobber
        the new owner's state.
        """
        try:
            while True:
                with self._state_lock:
                    servers = self._pending_servers
                    self._probe_again = False
                await self._probe_batch(servers)
                with self._state_lock:
                    if not self._probe_again:
                        self._probe_running = False
                        break
        finally:
            with self._state_lock:
                if owner is None or self._probe_owner is owner:
                    self._probe_running = False
                    if owner is not None:
                        self._probe_owner = None

    async def _probe_batch(self, servers: list[dict[str, Any]]) -> None:
        """Probe all servers with bounded concurrency."""
        semaphore = asyncio.Semaphore(BATCH_MAX_CONCURRENT)
        ttl = self._service.info_cache_ttl
        outcomes: dict[str, int] = {}

        async def _probe_one(server: dict[str, Any]) -> None:
            async with semaphore:
                outcome = await self._probe_server(server, ttl)
                outcomes[outcome] = outcomes.get(outcome, 0) + 1

        await asyncio.gather(
            *(_probe_one(server) for server in servers),
            return_exceptions=True,
        )
        responded = outcomes.get("ok", 0) + outcomes.get("cached", 0)
        unreachable = outcomes.get("unreachable", 0) + outcomes.get("offline", 0)
        fresh = outcomes.get("fresh", 0)
        if responded or unreachable or fresh:
            parts = []
            if fresh:
                parts.append(f"{fresh} fresh")
            if responded:
                parts.append(f"{responded} responded")
            if unreachable:
                parts.append(f"{unreachable} unreachable")
            # A pass where every server is still fresh carries no new
            # information; keep it at debug to avoid duplicate-looking logs.
            log = logger.debug if fresh == len(servers) else logger.info
            log(
                "A2S page probe: %d server(s) [%s]",
                len(servers),
                ", ".join(parts),
            )

    async def _probe_server(self, server: dict[str, Any], info_ttl: int) -> str:
        """Probe a single server and emit the update signal.

        Returns:
            Outcome label: "fresh", "offline", "cached", "ok" or "unreachable".
        """
        ip = server.get("ip")
        port_raw = server.get("port")
        if not ip or port_raw is None:
            return "fresh"
        game_port = InputValidator.safe_int_conversion(port_raw, 0, "port")
        if game_port <= 0:
            return "fresh"
        query_port_raw = server.get("portQuery") or port_raw
        query_port = InputValidator.safe_int_conversion(
            query_port_raw, game_port, "portQuery"
        )
        if query_port <= 0:
            query_port = game_port

        now = time.time()
        if now - float(server.get("_a2s_info_ts") or 0.0) < info_ttl:
            return "fresh"

        cache_key = f"{ip}:{query_port}"
        if self._service.is_server_cached_offline(cache_key):
            self._apply_offline(server)
            self.server_info_updated.emit(server)
            return "offline"

        cached_info = self._service.get_cached_server_info(cache_key)
        if cached_info is not None:
            self._apply_info(server, cached_info)
            self.server_info_updated.emit(server)
            return "cached"

        try:
            info = await self._service.get_server_info_async(
                str(ip), query_port, BATCH_QUERY_TIMEOUT, quiet=True
            )
        except (OSError, RuntimeError, ValueError, TypeError) as e:
            logger.debug("A2S info probe failed for %s: %s", cache_key, e)
            info = None

        if info is None:
            self._service.cache_server_offline(cache_key)
            self._apply_offline(server)
            outcome = "unreachable"
        else:
            self._service.cache_server_info(cache_key, info)
            self._apply_info(server, info)
            outcome = "ok"
        self.server_info_updated.emit(server)
        return outcome

    @staticmethod
    def _apply_info(server: dict[str, Any], info: ServerInfo) -> None:
        """Merge A2S_INFO fields into the server dict."""
        if info.name:
            server["name"] = info.name
        if info.map_name:
            server["map"] = info.map_name
        server["players"] = info.players
        server["maxPlayers"] = info.max_players
        server["password"] = bool(info.visibility)
        server["vac"] = info.vac
        if info.version:
            server["version"] = info.version
        if info.environment:
            server["environment"] = info.environment
        if info.ping is not None:
            server["ping"] = info.ping
        if info.keywords:
            server["keywords"] = info.keywords
        if server.get("status", "").lower() in ("offline", "unknown"):
            server["status"] = "online"
        server["_a2s_info_ts"] = time.time()

    @staticmethod
    def _apply_offline(server: dict[str, Any]) -> None:
        """Mark the server as A2S-unreachable without touching players."""
        server["status"] = "offline"
        server["ping"] = 9999
