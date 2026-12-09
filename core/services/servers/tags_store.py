"""Tags Store Module.

This module provides tag-based storage for server metadata, including
favorites management. It exposes three components: ``TagsStore`` for
tag-based metadata, ``FallbackStore`` for offline/direct-IP server data,
and ``HybridFavoritesManager`` which combines both approaches.

Classes:
    TagsStore: Lightweight tag-based storage for server metadata.
    FallbackStore: Fallback storage for servers not available via API.
    _FavoriteSignals: Qt signals for favorite events.
    HybridFavoritesManager: Hybrid favorites manager combining tag and fallback stores.

Note:
    The hybrid system uses tags for API servers and a fallback store for
    offline or direct-IP servers, ensuring data integrity through atomic writes.

"""

import copy
import json
import shutil
import threading
from pathlib import Path
from typing import Any, cast

from core.interfaces.server_interfaces import IFavoritesStore
from core.utils.callback_signal import CallbackSignal, Marshal
from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.file_utils import atomic_write
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class TagsStore:
    """Lightweight tag-based storage for server metadata.

    Provides a simple and efficient way to associate tags with server IDs.
    Uses a single JSON file (tags.json) for storage and ensures data integrity
    through atomic writes and backups.

    Attributes:
        tags_file_path: Path to the tags JSON file.
        backup_file_path: Path to the backup file.
        _tags_cache: In-memory cache for tags data.

    Architecture:
        - tags.json: Dictionary mapping server_id to list of tags.
        - In-memory cache to reduce disk I/O for read operations.
        - Atomic writes for saving data to prevent corruption.
        - Automatic backup and restoration mechanism.

    """

    def __init__(self, tags_file_path: str | None = None):
        """Initialize the TagsStore."""
        from core.config.app_config import AppConfig

        self.tags_file_path = (
            Path(tags_file_path) if tags_file_path else AppConfig.get_tags_path()
        )
        self.backup_file_path = self.tags_file_path.with_suffix(".json.bak")
        self._tags_cache: dict[str, set[str]] | None = None
        # RLock: public methods hold it across load+mutate+save while
        # _load_tags/_save_tags re-acquire it internally.
        self._cache_lock = threading.RLock()

        self.tags_file_path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_file_exists()

    def _ensure_file_exists(self) -> None:
        """Ensure the tags file exists, restoring from backup if necessary."""
        if not self.tags_file_path.exists():
            if self.backup_file_path.exists():
                logger.info(
                    f"Main tags file missing, restoring from backup: {self.backup_file_path}"
                )
                try:
                    shutil.copy2(self.backup_file_path, self.tags_file_path)
                except OSError as e:
                    logger.error(f"Failed to restore tags from backup: {e}")
                    self._save_tags({})
            else:
                logger.debug(
                    f"Tags file {self.tags_file_path} not found, creating new."
                )
                self._save_tags({})
        else:
            logger.debug(f"Tags file exists: {self.tags_file_path}")

    def _load_tags(self) -> dict[str, set[str]]:
        """Load tags from the JSON file into the in-memory cache.

        Returns a dictionary where keys are server IDs and values are sets of tags.
        Thread-safe: uses lock to prevent concurrent cache initialization.
        """
        if self._tags_cache is not None:
            return self._tags_cache

        with self._cache_lock:
            # Double-check after acquiring lock
            if self._tags_cache is not None:
                return self._tags_cache

            if not self.tags_file_path.exists():
                self._tags_cache = {}
                return self._tags_cache

            tags = self._read_tags_file(self.tags_file_path)
            if tags is None and self.backup_file_path.exists():
                tags = self._read_tags_file(self.backup_file_path)
                if tags:
                    logger.warning(
                        "Restored tags from backup file %s",
                        self.backup_file_path,
                    )
            self._tags_cache = tags if tags is not None else {}

        return self._tags_cache

    @staticmethod
    def _read_tags_file(path: Path) -> dict[str, set[str]] | None:
        """Read a tags JSON file into a dict of server_id -> tag set.

        Returns None when the file is missing, unreadable, or invalid.
        """
        try:
            with path.open("r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            logger.warning(f"Could not load tags file {path}: {e}")
            return None
        if not isinstance(data, dict):
            logger.warning(f"Invalid tags data format in {path}")
            return None
        # Convert lists of tags to sets for efficient operations.
        # Non-iterable or non-string values are dropped instead of crashing
        # the load (set("abc") would silently produce a set of characters).
        tags_cache = {
            server_id: {t for t in tags if isinstance(t, str)}
            for server_id, tags in data.items()
            if isinstance(tags, (list, tuple, set))
        }
        logger.debug(f"Loaded {len(tags_cache)} servers with tags from {path}")
        return tags_cache

    def _save_tags(self, tags: dict[str, set[str]], create_backup: bool = True) -> bool:
        """Save the tags to the JSON file with backup and atomic write.

        Returns:
            bool: True if the operation succeeded, False otherwise.

        """
        # Create a serializable version of the tags (sets to lists)
        serializable_tags = {
            server_id: list(tag_set) for server_id, tag_set in tags.items()
        }

        # Backup existing file before writing
        if create_backup and self.tags_file_path.exists():
            try:
                shutil.copy2(self.tags_file_path, self.backup_file_path)
            except OSError as e:
                logger.warning(f"Failed to create backup of tags file: {e}")

        try:
            atomic_write(self.tags_file_path, serializable_tags)
            # Invalidate the cache only after successful write
            with self._cache_lock:
                self._tags_cache = None
            logger.debug(
                f"Saved tags for {len(tags)} servers to {self.tags_file_path}. Backup created: {create_backup}"
            )
            return True
        except EXPECTED_ERRORS as e:
            logger.error(f"Failed to save tags: {e}")
            return False

    def get_tags(self, server_id: str) -> set[str]:
        """Return the set of tags for a given server."""
        with self._cache_lock:
            all_tags = self._load_tags()
            # Return a copy: callers must not mutate the shared cache.
            return set(all_tags.get(server_id, set()))

    def has_tag(self, server_id: str, tag: str) -> bool:
        """Check if a server has a specific tag."""
        with self._cache_lock:
            all_tags = self._load_tags()
            # Membership test on the cached set directly: ``get_tags``
            # returns a copy, which is wasteful on this hot path.
            return tag in all_tags.get(server_id, ())

    def add_tag(self, server_id: str, tag: str) -> None:
        """Add a tag to a server."""
        with self._cache_lock:
            all_tags = self._load_tags()
            if server_id not in all_tags:
                all_tags[server_id] = set()

            if tag not in all_tags[server_id]:
                all_tags[server_id].add(tag)
                self._save_tags(all_tags)

    def remove_tag(self, server_id: str, tag: str) -> None:
        """Remove a tag from a server."""
        with self._cache_lock:
            all_tags = self._load_tags()
            if server_id in all_tags and tag in all_tags[server_id]:
                all_tags[server_id].remove(tag)
                if not all_tags[server_id]:
                    del all_tags[server_id]
                self._save_tags(all_tags)

    def _remove_tag_no_backup(self, server_id: str, tag: str) -> bool:
        """Remove a tag from a server without creating a backup.

        Returns:
            bool: True if the tag was removed, False otherwise.

        """
        with self._cache_lock:
            all_tags = self._load_tags()
            if server_id in all_tags and tag in all_tags[server_id]:
                all_tags[server_id].remove(tag)
                if not all_tags[server_id]:
                    del all_tags[server_id]
                success = self._save_tags(all_tags, create_backup=False)
                if success:
                    logger.info(
                        f"Removed tag '{tag}' from server {server_id} (no backup)."
                    )
                return success
            else:
                logger.debug(
                    f"Tag '{tag}' not found for server {server_id}, nothing to remove."
                )
                return False

    def get_servers_with_tag(self, tag: str) -> list[str]:
        """Return a list of server IDs that have a specific tag."""
        with self._cache_lock:
            all_tags = self._load_tags()
            return [server_id for server_id, tags in all_tags.items() if tag in tags]

    def get_all_tags(self) -> dict[str, set[str]]:
        """Return all tags data."""
        with self._cache_lock:
            all_tags = self._load_tags()
            return {server_id: set(tags) for server_id, tags in all_tags.items()}


class FallbackStore(IFavoritesStore):
    """Fallback storage for servers not available via API.

    Stores complete server data for offline access, acting as a cache for
    servers that cannot be retrieved from a central API (e.g., direct IP servers).
    Ensures data integrity through atomic writes and backups.

    Attributes:
        fallback_file_path: Path to the fallback JSON file.
        backup_file_path: Path to the backup file.

    """

    def __init__(self, fallback_file_path: str | None = None):
        """Initialize the FallbackStore."""
        from core.config.app_config import AppConfig

        self.fallback_file_path = (
            Path(fallback_file_path)
            if fallback_file_path
            else AppConfig.get_fallback_favorites_path()
        )
        self.backup_file_path = self.fallback_file_path.with_suffix(".json.bak")
        self._fallback_cache: list[dict[str, Any]] | None = None

        self.fallback_file_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._ensure_file_exists()

    def _ensure_file_exists(self) -> None:
        """Ensure the fallback file exists, restoring from backup if necessary."""
        if not self.fallback_file_path.exists():
            if self.backup_file_path.exists():
                logger.info("Main fallback file missing, restoring from backup.")
                try:
                    shutil.copy2(self.backup_file_path, self.fallback_file_path)
                except OSError as e:
                    logger.error(f"Failed to restore fallback from backup: {e}")
                    self._save_fallback_servers([])
            else:
                self._save_fallback_servers([])

    def _read_servers_file(
        self, path: Path
    ) -> tuple[list[dict[str, Any]] | None, bool]:
        """Read and validate a fallback servers JSON file.

        Returns ``(servers, stripped_old_id)`` where servers is the cleaned
        list or None when the file is missing, unreadable, corrupt, or fails
        validation; ``stripped_old_id`` reports whether transient ``_old_id``
        keys were removed during cleaning.
        """
        if not path.exists():
            return None, False
        try:
            with path.open("r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            logger.warning(f"Could not load fallback servers file {path}: {e}")
            return None, False
        if not isinstance(data, list) or not self._validate_servers_data(data):
            logger.warning(f"Invalid fallback servers data format in {path}")
            return None, False
        cleaned_data = []
        stripped_old_id = False
        for server in data:
            server_copy = server.copy()
            if server_copy.pop("_old_id", None) is not None:
                stripped_old_id = True
            cleaned_data.append(server_copy)
        return cast(list[dict[str, Any]], cleaned_data), stripped_old_id

    def _load_fallback_servers(self) -> list[dict[str, Any]]:
        """Load fallback servers from the JSON file.

        Falls back to the ``.bak`` file when the main file is missing or
        corrupt. Results are cached in memory and invalidated on every save;
        callers always receive deep copies so cached entries cannot be mutated.

        The whole load runs under ``self._lock`` (RLock) so the self-heal
        save cannot resurrect a stale cache over a concurrent write.
        """
        with self._lock:
            if self._fallback_cache is not None:
                return copy.deepcopy(self._fallback_cache)
            servers, stripped_old_id = self._read_servers_file(self.fallback_file_path)
            source_path = self.fallback_file_path
            if servers is None:
                servers, stripped_old_id = self._read_servers_file(
                    self.backup_file_path
                )
                source_path = self.backup_file_path
                if servers is not None:
                    logger.warning(
                        "Restored %d favorite server(s) from backup file %s",
                        len(servers),
                        self.backup_file_path,
                    )
            if servers is None:
                servers = []
            elif stripped_old_id and source_path == self.fallback_file_path:
                self._save_fallback_servers(servers, create_backup=False)
            self._fallback_cache = servers
            return copy.deepcopy(servers)

    def _save_fallback_servers(
        self, servers: list[dict[str, Any]], create_backup: bool = True
    ) -> bool:
        """Save the list of fallback servers atomically.

        Returns:
            bool: True if the operation succeeded, False otherwise.

        """
        if not self._validate_servers_data(servers):
            logger.error("Aborting save due to invalid server data.")
            return False

        if create_backup and self.fallback_file_path.exists():
            try:
                shutil.copy2(self.fallback_file_path, self.backup_file_path)
            except OSError as e:
                logger.warning(f"Failed to create backup of fallback file: {e}")

        try:
            atomic_write(self.fallback_file_path, servers)
            self._fallback_cache = None
            logger.debug(
                f"Saved {len(servers)} fallback servers to {self.fallback_file_path}. Backup created: {create_backup}"
            )
            return True
        except EXPECTED_ERRORS as e:
            logger.error(f"Failed to save fallback servers: {e}")
            return False

    def _remove_favorite_no_backup(self, server_id: str) -> bool:
        """Remove a server from the fallback store without creating a backup.

        Returns:
            bool: True if a server was removed, False otherwise.

        """
        with self._lock:
            current_servers = self._load_fallback_servers()
            initial_count = len(current_servers)

            filtered_servers = [
                s
                for s in current_servers
                if self._get_server_id(s) != server_id
                and not self._matches_any_id(s, server_id)
            ]

            if len(filtered_servers) < initial_count:
                success = self._save_fallback_servers(
                    filtered_servers, create_backup=False
                )
                if success:
                    logger.info(f"Removed server {server_id} from fallback store.")
                return success
            return False

    def has_favorite(self, server_id: str) -> bool:
        """Return True when a fallback entry matches ``server_id``.

        Matches on the canonical id and on any legacy id alias, the
        same rule removal uses.
        """
        return any(
            self._get_server_id(s) == server_id or self._matches_any_id(s, server_id)
            for s in self.load_favorite_servers()
        )

    def load_favorite_servers(self) -> list[dict[str, Any]]:
        """Load all fallback servers."""
        return self._load_fallback_servers()

    @staticmethod
    def _get_server_id(server: dict[str, Any]) -> str:
        """Get the server ID, preferring the 'id' field over ip:port construction."""
        server_id = server.get("id")
        if server_id is not None:
            return str(server_id)
        return (
            IFavoritesStore.canonical_server_id(server.get("ip"), server.get("port"))
            or ""
        )

    @staticmethod
    def _merge_server_data(  # pylint: disable=use-implicit-booleaness-not-comparison-to-string
        existing: dict[str, Any], new: dict[str, Any]
    ) -> dict[str, Any]:
        """Merge new server data with existing, preserving missing fields.

        Known mod IDs are never overwritten by an empty list or by the
        "modded" placeholder. The only exception is an explicit vanilla
        state (``mod_status == "VANILLA"``): a server that dropped all its
        mods then becomes cleanable again.
        """
        merged = existing.copy()
        # An empty mod list is only meaningful when the source explicitly
        # declares the server vanilla; otherwise it means "unknown".
        vanilla_declared = str(new.get("mod_status", "")).upper() == "VANILLA"

        def _is_placeholder(mod_ids: Any) -> bool:
            """Whether a mod ID payload carries no usable workshop ID."""
            if not mod_ids:
                return True
            if isinstance(mod_ids, (str, bytes)):
                return True
            if not isinstance(mod_ids, (list, tuple, set)):
                return True
            return not any(str(m).strip().isdigit() for m in mod_ids)

        for key, value in new.items():
            # Protect existing modIds: never overwrite with empty [] or ["modded"]
            if key == "details" and isinstance(existing.get("details"), dict):
                existing_details = existing.get("details", {})
                new_details = value if isinstance(value, dict) else {}
                merged_details = existing_details.copy()
                for new_key, new_value in new_details.items():
                    if new_key == "modIds" and _is_placeholder(new_value):
                        if not vanilla_declared:
                            continue
                        merged_details[new_key] = []
                        continue
                    merged_details[new_key] = new_value
                merged["details"] = merged_details
                continue
            # Also protect mods field at the same level
            if key == "mods":
                if value in ("modded", ["modded"]):
                    continue
                if not value and not vanilla_declared:
                    continue
            if value is not None and value != "":
                merged[key] = value
        if "_old_id" in merged:
            del merged["_old_id"]
        return merged

    def remove_favorite(self, server_id: str) -> bool:
        """Remove a server from the fallback store by its ID or ip:port.

        Returns:
            bool: True if a server was removed, False otherwise.

        """
        with self._lock:
            current_servers = self._load_fallback_servers()
            initial_count = len(current_servers)

            filtered_servers = [
                s
                for s in current_servers
                if self._get_server_id(s) != server_id
                and not self._matches_any_id(s, server_id)
            ]

            if len(filtered_servers) < initial_count:
                success = self._save_fallback_servers(
                    filtered_servers, create_backup=False
                )
                if success:
                    logger.info(f"Removed server {server_id} from fallback store.")
                return success
            return False

    def _matches_any_id(self, server: dict[str, Any], target_id: str) -> bool:
        """Check if server matches target_id via 'id' or ip:port."""
        # Check 'id' field
        if server.get("id") == target_id:
            return True
        # Check ip:port
        ip = server.get("ip")
        port = server.get("port")
        if ip and port:
            return f"{ip}:{port}" == target_id
        return False

    def is_favorite(self, server_id: str) -> bool:
        """Check if a server exists in the fallback store."""
        servers = self._load_fallback_servers()
        return any(self._get_server_id(s) == server_id for s in servers)

    def get_favorite_server_ids(self) -> list[str]:
        """Return all server IDs from the fallback store."""
        servers = self._load_fallback_servers()
        return [self._get_server_id(s) for s in servers]

    def get_favorites(self) -> list[dict[str, Any]]:
        """Get all favorite servers from the fallback store."""
        return self._load_fallback_servers()

    def add_favorite(self, server: dict[str, Any]) -> bool:
        """Add or updates a server in the fallback store.

        Returns:
            bool: True if the operation succeeded, False otherwise.

        """
        if not self._validate_servers_data([server]):
            logger.error("Cannot add favorite: server data validation failed.")
            return False

        with self._lock:
            current_servers = self._load_fallback_servers()
            server_id = self._get_server_id(server)

            # Check if server already exists with same data (avoid unnecessary save)
            for s in current_servers:
                s_id = self._get_server_id(s)
                if s_id == server_id and self._servers_equal(s, server):
                    logger.debug(
                        f"Favorite {server_id} already exists with same data, skipping save"
                    )
                    return True

            # Update existing or append new
            found = False
            for i, s in enumerate(current_servers):
                s_id = self._get_server_id(s)
                if s_id == server_id:
                    merged_server = self._merge_server_data(s, server)
                    current_servers[i] = merged_server
                    found = True
                    break

            if not found:
                server_copy = server.copy()
                if "_old_id" in server_copy:
                    del server_copy["_old_id"]
                current_servers.append(server_copy)

            return self._save_fallback_servers(current_servers)

    @staticmethod
    def _servers_equal(server1: dict[str, Any], server2: dict[str, Any]) -> bool:
        """Compare two servers for equality on static favorite fields."""
        return IFavoritesStore.servers_equal(server1, server2)

    @staticmethod
    def _validate_servers_data(servers: list[dict[str, Any]]) -> bool:
        """Perform basic validation on server data structure."""
        for i, server in enumerate(servers):
            if "id" not in server and ("ip" not in server or "port" not in server):
                logger.error(
                    f"Server at index {i} is missing required identification fields ('id' or 'ip'/'port')."
                )
                return False
        return True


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
