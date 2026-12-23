"""Fallback favorites store for offline/direct-IP servers.

``FallbackStore`` persists complete server dicts for favorites that are
not available via the tag-based API path (offline or direct-IP servers)
as a schema-versioned JSON document, ensuring data integrity through
atomic writes. Every field read back from disk is validated and
bounded, so a corrupt or hand-edited file degrades to the backup, then
to an empty store — never to a crash.
"""

import copy
import json
import shutil
import threading
from pathlib import Path
from typing import Any

from core.interfaces.server_interfaces import IFavoritesStore
from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.file_utils import atomic_write
from core.utils.safe_logging import get_safe_logger
from core.utils.server_identity import matches_server_identity, server_identity_id

logger = get_safe_logger(__name__)

_SCHEMA_VERSION = 1
_MAX_FILE_BYTES = 10 * 1024 * 1024
_MAX_SERVERS = 500
_MAX_ID_LENGTH = 128
_MAX_NAME_LENGTH = 200
_MAX_IP_LENGTH = 64
_MAX_FIELD_LENGTH = 1000
_MAX_PORT = 65535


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

        Returns ``(servers, needs_rewrite)`` where servers is the
        normalized list or None when the file is missing, unreadable,
        corrupt, or fails validation; ``needs_rewrite`` reports whether
        the file should be rewritten in the current format (legacy
        layout or transient ``_old_id`` keys removed during cleaning).
        """
        if not path.exists():
            return None, False
        try:
            if path.stat().st_size > _MAX_FILE_BYTES:
                logger.warning(f"Fallback servers file {path} exceeds size limit")
                return None, False
            with path.open("r", encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            logger.warning(f"Could not load fallback servers file {path}: {e}")
            return None, False
        legacy_format = False
        if isinstance(raw, dict):
            if raw.get("schemaVersion") != _SCHEMA_VERSION:
                logger.warning(f"Unknown fallback servers schema in {path}")
                return None, False
            data = raw.get("servers")
        elif isinstance(raw, list):
            data = raw
            legacy_format = True
        else:
            logger.warning(f"Invalid fallback servers data format in {path}")
            return None, False
        if not isinstance(data, list):
            logger.warning(f"Invalid fallback servers data format in {path}")
            return None, False
        cleaned_data = []
        stripped_old_id = False
        for server in data:
            normalized = self._normalize_server(server)
            if normalized is None:
                continue
            if normalized.pop("_old_id", None) is not None:
                stripped_old_id = True
            cleaned_data.append(normalized)
        if len(cleaned_data) > _MAX_SERVERS:
            logger.warning(
                f"Truncating fallback servers from {len(cleaned_data)} "
                f"to {_MAX_SERVERS} entries"
            )
            cleaned_data = cleaned_data[-_MAX_SERVERS:]
        return cleaned_data, legacy_format or stripped_old_id

    @staticmethod
    def _normalize_server(server: Any) -> dict[str, Any] | None:
        """Validate and bound one persisted server entry.

        Returns a normalized copy, or None when the entry is unusable
        (not a mapping or carrying no usable server identity).
        """
        if not isinstance(server, dict):
            return None
        normalized = server.copy()
        if "id" in normalized:
            raw_id = normalized["id"]
            if isinstance(raw_id, str) and raw_id.strip():
                normalized["id"] = raw_id.strip()[:_MAX_ID_LENGTH]
            else:
                del normalized["id"]
        for key, limit in (("name", _MAX_NAME_LENGTH), ("ip", _MAX_IP_LENGTH)):
            if key not in normalized:
                continue
            value = normalized[key]
            if isinstance(value, str):
                normalized[key] = value[:limit]
            else:
                del normalized[key]
        if "port" in normalized:
            port = FallbackStore._bounded_port(normalized["port"])
            if port is None:
                del normalized["port"]
            else:
                normalized["port"] = port
        for key, value in normalized.items():
            if isinstance(value, str) and len(value) > _MAX_FIELD_LENGTH:
                normalized[key] = value[:_MAX_FIELD_LENGTH]
        if not server_identity_id(normalized):
            return None
        return normalized

    @staticmethod
    def _bounded_port(value: Any) -> int | None:
        """Return ``value`` as a valid port number, or None when invalid."""
        try:
            port = int(str(value).strip())
        except (TypeError, ValueError):
            return None
        return port if 1 <= port <= _MAX_PORT else None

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
            servers, needs_rewrite = self._read_servers_file(self.fallback_file_path)
            source_path = self.fallback_file_path
            if servers is None:
                servers, needs_rewrite = self._read_servers_file(self.backup_file_path)
                source_path = self.backup_file_path
                if servers is not None:
                    logger.warning(
                        "Restored %d favorite server(s) from backup file %s",
                        len(servers),
                        self.backup_file_path,
                    )
            if servers is None:
                servers = []
            elif needs_rewrite and source_path == self.fallback_file_path:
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
            atomic_write(
                self.fallback_file_path,
                {"schemaVersion": _SCHEMA_VERSION, "servers": servers},
            )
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
        return server_identity_id(server)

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
        return matches_server_identity(server, target_id)

    def is_favorite(self, server_id: str) -> bool:
        """Check if a server exists in the fallback store.

        Matches on the canonical id and on any legacy id alias, the
        same rule ``has_favorite`` uses.
        """
        servers = self._load_fallback_servers()
        return any(
            self._get_server_id(s) == server_id or self._matches_any_id(s, server_id)
            for s in servers
        )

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
            if not isinstance(
                server, dict
            ):  # pyright: ignore[reportUnnecessaryIsInstance]
                logger.error(f"Server at index {i} is not a mapping.")
                return False
            if "id" not in server and ("ip" not in server or "port" not in server):
                logger.error(
                    f"Server at index {i} is missing required identification fields ('id' or 'ip'/'port')."
                )
                return False
        return True
