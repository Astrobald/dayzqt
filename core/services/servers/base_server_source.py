"""Base Server Source Module.

Provides abstract base class for server source implementations with
shared caching and indexing logic.
"""

import threading
from collections.abc import Sequence
from typing import Any

from core.services.cache.servers_cache_service import ServersCacheService
from core.types.server import Server
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class BaseServerSource:
    """Abstract base class for server source implementations.

    Provides shared functionality for caching, indexing, and server lookup
    that is common across different server source implementations.

    Attributes:
        servers_cache: Optional ServersCacheService for better performance.
        cache_service: Cache service for server data.
        cache_key: Cache key for server data.
        cache_domain: Cache domain for server data.
        _fetch_lock: Thread lock for fetch operations.
        _server_index: Dictionary for fast server ID lookups.
        _ip_port_index: Dictionary for fast IP:port lookups.

    """

    cache_key: str
    cache_domain: str

    def __init__(
        self,
        servers_cache: ServersCacheService | None,
        cache_service: Any,
        cache_domain: str,
        cache_key: str,
    ):
        """Initialize the BaseServerSource."""
        self.servers_cache = servers_cache
        self.cache_service = cache_service
        self.cache_domain = cache_domain
        self.cache_key = cache_key
        self._fetch_lock = threading.Lock()
        self._server_index: dict[str, Server] = {}
        self._ip_port_index: dict[str, Server] = {}
        self.logger = get_safe_logger(__name__)

    def _rebuild_indexes(self, servers: Sequence[dict[str, Any]]) -> None:
        """Rebuild server indexes from a list of servers.

        Builds fresh dicts and swaps them in atomically so concurrent
        readers never observe a half-cleared index.
        """
        server_index: dict[str, Server] = {}
        ip_port_index: dict[str, Server] = {}
        for server in servers:
            typed = Server.from_dict(server)
            if server_id := typed.get("id"):
                server_index[str(server_id)] = typed
            ip = typed.get("ip")
            port = typed.get("port")
            if ip and port:
                ip_port_index[f"{ip}:{port}"] = typed
        self._server_index = server_index
        self._ip_port_index = ip_port_index

    def get_server_by_id(self, server_id: Any) -> Server | None:
        """Get server by its unique identifier."""
        return self._server_index.get(str(server_id))

    def get_server_by_ip_port(self, ip: str, port: int) -> Server | None:
        """Get server by IP and port."""
        return self._ip_port_index.get(f"{ip}:{port}")

    def _get_cached_servers(
        self,
        use_cache: bool,
        force_refresh: bool,
        has_filters: bool,
        cache_ttl_fresh: int = 300,
    ) -> list[dict[str, Any]] | None:
        """Get cached servers if available, handling cache lock and fallback.

        Returns cached servers when found, or None to indicate cache miss.
        """
        if not use_cache or force_refresh or has_filters:
            return None

        with self._fetch_lock:
            if self.servers_cache:
                try:
                    cached_servers = self.servers_cache.get_servers(self.cache_key)
                    if cached_servers:
                        cache_age = self.servers_cache.get_cache_age(self.cache_key)
                        use_fresh_cache = (
                            cache_age is not None and cache_age < cache_ttl_fresh
                        )
                        if not force_refresh or use_fresh_cache:
                            self.logger.info(
                                f"ServersCache hit: {len(cached_servers)} servers"
                                + (f" (fresh: {cache_age}s)" if use_fresh_cache else "")
                            )
                            self._rebuild_indexes(cached_servers)
                            return cached_servers
                except (OSError, RuntimeError, ValueError) as e:
                    self.logger.error(f"ServersCache read error: {e}")

            cached_servers = self.cache_service.get_domain(
                self.cache_domain, self.cache_key
            )
            if cached_servers:
                cache_age = self.cache_service.get_cache_age(self.cache_key)
                use_fresh_cache = cache_age is not None and cache_age < cache_ttl_fresh
                if not force_refresh or use_fresh_cache:
                    self.logger.info(
                        f"Cache hit for '{self.cache_key}'. Yielding {len(cached_servers)} servers."
                        + (f" (fresh: {cache_age}s)" if use_fresh_cache else "")
                    )
                    self._rebuild_indexes(cached_servers)
                    return list(cached_servers)

        return None

    def _set_cached_servers(
        self,
        all_servers: list[dict[str, Any]],
        use_cache: bool,
        cache_ttl: int,
    ) -> None:
        """Set servers in both ServersCache and regular cache service."""
        if not use_cache:
            return

        if self.servers_cache:
            try:
                self.servers_cache.set_servers(self.cache_key, all_servers)
                self.logger.info(f"Cached {len(all_servers)} servers via ServersCache")
            except (OSError, RuntimeError, ValueError) as e:
                self.logger.error(f"ServersCache write error: {e}")

        self.cache_service.set_domain(
            self.cache_domain,
            self.cache_key,
            all_servers,
            cache_ttl,
        )
        self.logger.info(f"Cached {len(all_servers)} servers via regular cache")
