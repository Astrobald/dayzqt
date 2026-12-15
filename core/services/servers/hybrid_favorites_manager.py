"""Hybrid favorites manager combining tag and fallback stores.

Combines a tag-based system for API servers with a fallback store for
offline or direct-IP servers, ensuring data integrity through atomic
writes. Favorite change events go through the Qt-free ``CallbackSignal``
bridge (``_FavoriteSignals``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from core.interfaces.server_interfaces import IFavoritesStore
from core.services.servers.favorites_fallback_store import FallbackStore
from core.utils.callback_signal import CallbackSignal, Marshal
from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.safe_logging import get_safe_logger

if TYPE_CHECKING:
    from core.services.servers.tags_store import TagsStore

logger = get_safe_logger(__name__)


class _FavoriteSignals:
    """Callback signals for favorite events.

    Attributes:
        favorite_added: Emitted when a server is added to favorites.
        favorite_removed: Emitted when a server is removed from favorites.
        favorite_add_failed: Emitted when a favorite addition fails.
        favorite_remove_failed: Emitted when a favorite removal fails.
    """

    def __init__(self, marshal: Marshal | None = None) -> None:
        """Initialize the favorite event signals."""
        self.favorite_added = CallbackSignal("favorite_added", marshal)
        self.favorite_removed = CallbackSignal("favorite_removed", marshal)
        self.favorite_add_failed = CallbackSignal("favorite_add_failed", marshal)
        self.favorite_remove_failed = CallbackSignal("favorite_remove_failed", marshal)


class HybridFavoritesManager(IFavoritesStore):
    """Hybrid favorites manager combining tag and fallback stores.

    Combines a tag-based system for API servers with a fallback store for
    offline or direct-IP servers. Uses canonical IDs (ip:port) for server
    identification and emits Qt signals for real-time UI updates.

    Attributes:
        signals: Qt signals for favorite events.
        tags_store: TagsStore for tag-based storage.
        fallback_store: FallbackStore for offline server data.

    Class Attributes:
        FAVORITE_TAG: Tag name for favorite servers ("favorite").

    """

    FAVORITE_TAG = "favorite"

    def __init__(
        self,
        tags_store: TagsStore,
        fallback_store: FallbackStore,
        signal_marshal: Marshal | None = None,
    ):
        """Initialize the HybridFavoritesManager.

        Args:
            tags_store: TagsStore for tag-based storage.
            fallback_store: FallbackStore for offline server data.
            signal_marshal: Optional callable marshaling event delivery
                onto another thread (the GUI composition root passes the
                Qt main-thread hop); ``None`` delivers synchronously.

        """
        super().__init__()
        self.signals = _FavoriteSignals(signal_marshal)
        self.tags_store = tags_store
        self.fallback_store = fallback_store

    @property
    def favorite_added(self) -> Any:
        """Return the signal emitted when a favorite is added."""
        return self.signals.favorite_added

    @property
    def favorite_removed(self) -> Any:
        """Return the signal emitted when a favorite is removed."""
        return self.signals.favorite_removed

    @property
    def favorite_add_failed(self) -> Any:
        """Return the signal emitted when adding a favorite fails."""
        return self.signals.favorite_add_failed

    @property
    def favorite_remove_failed(self) -> Any:
        """Return the signal emitted when removing a favorite fails."""
        return self.signals.favorite_remove_failed

    @staticmethod
    def _get_canonical_id(server_data: dict[str, Any]) -> str | None:
        """Generate a canonical ID for a server using its IP and game port."""
        return IFavoritesStore.canonical_server_id(
            server_data.get("ip"), server_data.get("port")
        )

    def load_favorite_servers(self) -> list[dict[str, Any]]:
        """Load favorite servers from the fallback store."""
        return self.fallback_store.load_favorite_servers()

    def add_favorite(self, server: dict[str, Any]) -> bool:
        """Add a server to favorites using a canonical ID (ip:port).

        The server is tagged and also saved to the fallback store for offline access.
        If a favorite with the same name exists but different IP, it is removed.

        Returns:
            bool: True if the operation succeeded, False otherwise.

        """
        canonical_id = self._get_canonical_id(server)
        if not canonical_id:
            logger.error("Cannot add favorite: server is missing IP or port.")
            return False

        # Check if server already exists with same data (avoid unnecessary save)
        current_servers = self.fallback_store.load_favorite_servers()
        for s in current_servers:
            s_id = FallbackStore._get_server_id(s)
            if s_id == canonical_id and FallbackStore._servers_equal(s, server):
                logger.debug(
                    f"Favorite {canonical_id} already exists with same data, skipping"
                )
                return True

        logger.debug(
            f"Adding favorite: {server.get('name')} with canonical ID: {canonical_id}"
        )

        # 1. Check for explicit IP migration (_old_id set by server_browser_controller)
        old_id = server.get("_old_id")
        if old_id and old_id != canonical_id:
            logger.info(f"Explicit IP migration detected: {old_id} -> {canonical_id}")
            try:
                self.remove_favorite(old_id)
            except EXPECTED_ERRORS as e:
                logger.error(f"Failed to remove old favorite {old_id}: {e}")

        # 2. Check for duplicate by name and remove old favorite (manual add)
        duplicate_id = self._find_duplicate_by_name(server)
        if duplicate_id and duplicate_id != old_id:
            logger.info(
                f"Server '{server.get('name')}' changed IP: {duplicate_id} -> {canonical_id}"
            )
            try:
                self.remove_favorite(duplicate_id)
            except EXPECTED_ERRORS as e:
                logger.error(f"Failed to remove old favorite {duplicate_id}: {e}")

        server_to_save = server.copy()
        server_to_save["id"] = canonical_id
        if "_old_id" in server_to_save:
            del server_to_save["_old_id"]

        if not self.fallback_store.add_favorite(server_to_save):
            error_msg = (
                f"Fallback store save failed for {canonical_id}. "
                "Aborting favorite addition - no tags will be created."
            )
            logger.error(error_msg)
            self.favorite_add_failed.emit(canonical_id, error_msg)
            return False

        self.tags_store.add_tag(canonical_id, self.FAVORITE_TAG)

        self.favorite_added.emit(canonical_id, server_to_save)
        return True

    def _find_duplicate_by_name(self, server: dict[str, Any]) -> str | None:
        """Find an existing favorite with the same server name but different IP."""
        # Source records can carry a null/non-string name (e.g. raw
        # BattleMetrics JSON); treat those as nameless instead of crashing.
        raw_name = server.get("name")
        server_name = raw_name.strip().lower() if isinstance(raw_name, str) else ""
        if not server_name:
            return None

        canonical_id = self._get_canonical_id(server)
        new_ip = server.get("ip", "")
        new_port = server.get("port")

        for fav in self.get_favorites():
            raw_fav_name = fav.get("name")
            fav_name = (
                raw_fav_name.strip().lower() if isinstance(raw_fav_name, str) else ""
            )
            fav_ip = fav.get("ip", "")
            fav_port = fav.get("port")

            same_port = (
                fav_port is not None
                and new_port is not None
                and str(fav_port) == str(new_port)
            )
            if fav_name == server_name and (fav_ip != new_ip or not same_port):
                fav_id = fav.get("id") or IFavoritesStore.canonical_server_id(
                    fav_ip, fav_port
                )
                if fav_id and fav_id != canonical_id:
                    return fav_id
        return None

    def remove_favorite(self, server_id: str) -> bool:
        """Remove a favorite from both the tag store and the fallback store.

        `server_id` is expected to be the canonical ID (ip:port).

        Returns:
            bool: True if the favorite was removed or didn't exist, False on actual failure.

        """
        logger.info(f"Explicitly removing favorite: {server_id}")
        # Both stores return False for "not found" and for "save failed";
        # check existence first so a failed save is reported as failure
        # instead of a false success.
        existed = self.tags_store.has_tag(
            server_id, self.FAVORITE_TAG
        ) or self.fallback_store.has_favorite(server_id)
        tag_removed = self.tags_store._remove_tag_no_backup(
            server_id, self.FAVORITE_TAG
        )
        fallback_removed = self.fallback_store._remove_favorite_no_backup(server_id)

        if not tag_removed and not fallback_removed:
            if existed:
                logger.warning(
                    f"Favorite {server_id} exists but could not be removed "
                    "(store save failed)."
                )
                return False
            logger.debug(
                f"Server {server_id} not found in either store - nothing to remove."
            )
            return True

        self.favorite_removed.emit(server_id)
        return True

    def is_favorite(self, server_id: str) -> bool:
        """Check if a server is a favorite by checking tags.

        `server_id` is expected to be the canonical ID (ip:port).
        """
        return self.tags_store.has_tag(server_id, self.FAVORITE_TAG)

    def get_favorite_server_ids(self) -> list[str]:
        """Return a list of all server IDs marked as favorite."""
        ids = self.tags_store.get_servers_with_tag(self.FAVORITE_TAG)
        return ids

    def get_favorites(self) -> list[dict[str, Any]]:
        """Get all favorite servers from the fallback store with full data."""
        return self.fallback_store.get_favorites()
