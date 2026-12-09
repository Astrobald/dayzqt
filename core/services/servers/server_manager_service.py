"""Server Manager Service Module.

This module provides a service for managing favorite servers. It delegates
storage logic to the underlying IFavoritesStore and ensures canonical IDs
(ip:port) are used for operations.

Classes:
    ServerManagerService: Service for managing favorite servers.

Note:
    The service uses canonical IDs (ip:port) for server identification
    and fetches server details for tagged favorites when necessary.

"""

import threading
from typing import Any

from core.interfaces.infrastructure_interfaces import IServerManagerService
from core.interfaces.server_interfaces import IFavoritesStore, IServerSource
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class ServerManagerService(IServerManagerService):
    """Service for managing favorite servers.

    Delegates storage logic to the underlying IFavoritesStore and ensures
    canonical IDs (ip:port) are used for operations. Fetches server details
    for tagged favorites when necessary.

    Attributes:
        favorites_store: Store for favorite server data.
        server_source: Source for fetching server details.

    """

    def __init__(self, favorites_store: IFavoritesStore, server_source: IServerSource):
        """Initialize the ServerManagerService."""
        self.favorites_store = favorites_store
        self.server_source = server_source
        self._favorites_lock = threading.Lock()

    @property
    def favorite_added(self) -> Any:
        """Signal emitted when a favorite is added, if the store provides one."""
        return getattr(self.favorites_store, "favorite_added", None)

    @property
    def favorite_removed(self) -> Any:
        """Signal emitted when a favorite is removed, if the store provides one."""
        return getattr(self.favorites_store, "favorite_removed", None)

    @staticmethod
    def _get_canonical_id(server_data: dict[str, Any]) -> str | None:
        """Generate a canonical ID for a server using its IP and game port."""
        return IFavoritesStore.canonical_server_id(
            server_data.get("ip"), server_data.get("port")
        )

    def add_favorite_server(self, server_data: dict[str, Any]) -> bool:
        """Add a server to favorites. The underlying store will handle canonical ID generation.

        Returns:
            True if the server was added or updated, False if it was skipped.

        """
        if not server_data:
            logger.error("Cannot add favorite: Empty server data")
            return False

        if not server_data.get("ip") or not server_data.get("port"):
            logger.error("Cannot add favorite: Missing IP or Port for canonical ID.")
            return False

        # Check if server already exists with same data (avoid unnecessary log)
        canonical_id = self._get_canonical_id(server_data)
        if canonical_id and self.favorites_store.is_favorite(canonical_id):
            existing = self.get_favorite_server_by_canonical_id(canonical_id)
            if existing and self._servers_equal(existing, server_data):
                logger.debug(f"Server {canonical_id} already favorite, skipping")
                return False

        # Check if a server with the same name exists under a different canonical ID (IP change)
        server_name = server_data.get("name", "")
        if server_name and canonical_id:
            for fav in self.favorites_store.get_favorites():
                if (
                    fav.get("name") or ""
                ).strip().lower() == server_name.strip().lower():
                    fav_id = fav.get("id") or self._get_canonical_id(fav)
                    if fav_id and fav_id != canonical_id:
                        logger.info(
                            f"Favorite '{server_name}' changed IP: {fav_id} -> {canonical_id}"
                        )
                        break
            else:
                logger.info(f"Adding new favorite server: {server_name}")
        elif server_name:
            logger.info(f"Adding new favorite server: {server_name}")
        else:
            logger.info("Adding new favorite server: Unknown")

        return self.favorites_store.add_favorite(server_data)

    @staticmethod
    def _servers_equal(server1: dict[str, Any], server2: dict[str, Any]) -> bool:
        """Compare two servers for equality, ignoring dynamic fields.

        Dynamic fields (players, ping, rank...) change constantly and must
        not trigger a persistent re-save of favorites.
        """
        return IFavoritesStore.servers_equal(server1, server2)

    def remove_favorite_server(self, server_data: dict[str, Any]) -> None:
        """Remove a server from favorites using its canonical ID."""
        canonical_id = self._get_canonical_id(server_data)
        if canonical_id:
            logger.info(f"Removing favorite server with canonical ID: {canonical_id}")
            self.favorites_store.remove_favorite(canonical_id)
        else:
            logger.warning(
                f"Could not determine canonical ID for server to remove: {server_data.get('name')}"
            )

    def remove_favorite_server_by_id(self, server_id: str) -> bool:
        """Remove a server from favorites using its canonical ID (ip:port).

        Returns:
            True when removed (or absent), False when the store save failed.

        """
        logger.info(f"Removing favorite server by ID: {server_id}")
        return self.favorites_store.remove_favorite(server_id)

    def get_favorite_servers(self) -> list[dict[str, Any]]:
        """Retrieve the list of favorite servers, fetching details for tagged servers if necessary."""
        favorite_ids = set(self.get_favorite_server_ids())
        if not favorite_ids:
            return []

        with self._favorites_lock:
            servers_map: dict[str, dict[str, Any]] = {}
            for s in self.favorites_store.load_favorite_servers():
                sid = self._get_canonical_id(s)
                if sid:
                    servers_map[sid] = s

            missing_ids = [fid for fid in favorite_ids if fid not in servers_map]
            if not missing_ids:
                return [s for sid, s in servers_map.items() if sid in favorite_ids]

            logger.info(
                f"Fetching details for {len(missing_ids)} tagged favorite servers..."
            )
            for missing_id in missing_ids:
                try:
                    # The ID is ip:port; rsplit keeps IPv6 literals intact
                    # since the port is always the last colon-separated part.
                    ip, port_str = missing_id.rsplit(":", 1)
                    port = int(port_str)
                    server_data = self.server_source.get_server_by_ip_port(ip, port)
                    if server_data:
                        servers_map[missing_id] = server_data
                    else:
                        # If not found, create a minimal server object
                        servers_map[missing_id] = {
                            "ip": ip,
                            "port": port,
                            "id": missing_id,
                            "name": f"Favorite {missing_id}",
                        }
                except (ValueError, IndexError) as e:
                    logger.warning(f"Invalid canonical ID format for {missing_id}: {e}")
                except (OSError, RuntimeError) as e:
                    logger.error(f"Error fetching server {missing_id}: {e}")

            return [s for sid, s in servers_map.items() if sid in favorite_ids]

    def is_favorite(self, server_data: dict[str, Any]) -> bool:
        """Check if a server is in favorites using its canonical ID."""
        canonical_id = self._get_canonical_id(server_data)
        if canonical_id:
            return self.favorites_store.is_favorite(canonical_id)
        return False

    def get_favorite_server_ids(self) -> list[str]:
        """Retrieve a list of IDs for all favorite servers."""
        return self.favorites_store.get_favorite_server_ids()

    def get_favorite_server_by_canonical_id(
        self, canonical_id: str
    ) -> dict[str, Any] | None:
        """Retrieve a single favorite server by its canonical ID (ip:port)."""
        all_favorites = self.favorites_store.load_favorite_servers()
        for server in all_favorites:
            if self._get_canonical_id(server) == canonical_id:
                return server
        return None
