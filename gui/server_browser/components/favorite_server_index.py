"""Server index helpers for favorite lookup.

Builds and caches an O(1) lookup over the controller's server list so
favorite refresh can resolve servers without scanning or API calls.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


def build_server_index(servers: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Build an index of servers for O(1) lookup.

    Returns a dict mapping server IDs to server data.
    The index includes:
    - Top-level 'id' field
    - IP:port combination
    - Nested 'steamId' from details
    """
    index: dict[str, dict[str, Any]] = {}

    for server in servers:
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


class CachedServerIndex:
    """Lazy, invalidatable cache around :func:`build_server_index`.

    Args:
        get_servers: Callable returning the current server list; invoked
            on each rebuild so replacements of the underlying list are
            picked up.

    """

    def __init__(self, get_servers: Callable[[], list[dict[str, Any]]]) -> None:
        """Initialize the cache."""
        self._get_servers = get_servers
        self._index: dict[str, dict[str, Any]] | None = None

    def get(self) -> dict[str, dict[str, Any]]:
        """Get the index, building it on first access after invalidation."""
        if self._index is None:
            self._index = build_server_index(self._get_servers())
        return self._index

    def find(self, server_id: str) -> dict[str, Any] | None:
        """Return the server matching ``server_id`` or ``None``."""
        return self.get().get(server_id)

    def invalidate(self) -> None:
        """Force a rebuild on next access."""
        self._index = None
