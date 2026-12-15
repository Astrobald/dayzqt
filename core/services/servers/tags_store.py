"""Tags store for server metadata.

``TagsStore`` persists per-server tags (including the ``favorite`` tag
for API servers) to a JSON file with atomic writes and backups. The
fallback store and hybrid favorites manager live in their own modules
(``favorites_fallback_store`` / ``hybrid_favorites_manager``) and are
re-exported here for callers importing them from this module.
"""

import json
import shutil
import threading
from pathlib import Path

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


# Re-exports: the fallback store and hybrid manager live in their own
# modules and remain importable from this module.
from core.services.servers.favorites_fallback_store import FallbackStore  # noqa: E402
from core.services.servers.hybrid_favorites_manager import (  # noqa: E402
    HybridFavoritesManager,
)

__all__ = ["FallbackStore", "HybridFavoritesManager", "TagsStore"]
