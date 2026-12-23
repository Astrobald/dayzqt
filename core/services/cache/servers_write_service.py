"""Servers write service - write operations for the server cache.

Provides methods to store, delete, and manage server entries in the
SQLite cache, including TTL-aware writes, cleanup, and optimization.
"""

import gzip
import json
import sqlite3
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from core.services.cache.cache_size_manager import CacheConfig
from core.services.cache.servers_cache_base import (
    SERVER_LAST_SEEN_FIELD,
    ServersCacheBase,
)
from core.types.server import Server
from core.utils.cache_exceptions import (
    CacheConnectionError,
    CacheError,
    CacheSerializationError,
)

__all__ = ["ServersWriteService"]

_MAX_CATALOGUE_ENTRY_AGE_SECONDS = 3 * 24 * 60 * 60


class ServersWriteService(ServersCacheBase):
    """Write operations for the servers SQLite cache.

    Inherits shared infrastructure (connection, tables, lifecycle)
    from :class:`ServersCacheBase` and adds mutation methods.
    """

    def __init__(
        self,
        cache_dir: Path,
        size_config: CacheConfig | None = None,
        country_resolver: Any | None = None,
    ) -> None:
        """Initialize the service and its deferred-write buffer."""
        super().__init__(cache_dir, size_config, country_resolver)
        self._pending: dict[str, tuple[list[dict[str, Any]], int | None]] = {}

    @staticmethod
    def _calculate_dynamic_ttl(servers: Sequence[dict[str, Any]]) -> int:
        """Calculate dynamic TTL based on average server activity.

        - Very active servers (avg > 30 players): Short TTL (15 min)
        - Moderately active servers (avg 10-30 players): Medium TTL (30 min)
        - Low activity servers (avg < 10 players): Long TTL (1 hour)

        Args:
            servers: List of server dictionaries.

        Returns:
            TTL in seconds.

        """
        if not servers:
            return 3600

        total_players = sum(s.get("players", 0) for s in servers)
        avg_players = total_players / len(servers)

        if avg_players > 30:
            return 900
        elif avg_players > 10:
            return 1800
        else:
            return 3600

    def set_servers(
        self,
        cache_key: str,
        servers: Sequence[dict[str, Any]],
        ttl_seconds: int | None = None,
        auto_save: bool = True,
    ) -> bool:
        """Store servers in cache.

        Args:
            cache_key: Unique cache key for the server list.
            servers: List of server dictionaries to cache.
            ttl_seconds: Time to live in seconds (None = auto-calculate).
            auto_save: Whether to save to disk immediately.

        Returns:
            True if successful, False otherwise.

        """
        if ttl_seconds is None:
            ttl_seconds = ServersWriteService._calculate_dynamic_ttl(servers)

        if not auto_save:
            with self._lock:
                self._pending[cache_key] = (list(servers), ttl_seconds)
            return True

        with self._lock:
            try:
                if not self.size_manager.check_size_limits("servers", self.db_path):
                    self._check_and_enforce_size_limits()

                assert ttl_seconds is not None
                expires_at = (
                    (time.time() / 86400.0) + (float(ttl_seconds) / 86400.0) + 2440587.5
                )

                with self._connection() as conn:
                    merged_servers = self._merge_with_existing(conn, cache_key, servers)
                    self._stamp_countries(merged_servers)
                    serialized_data = json.dumps(merged_servers).encode("utf-8")
                    compressed_data = gzip.compress(serialized_data)
                    original_size = len(serialized_data)

                    conn.execute(
                        """
                        INSERT OR REPLACE INTO servers
                        (cache_key, data_compressed, original_size, expires_at)
                        VALUES (?, ?, ?, ?)
                        """,
                        (cache_key, compressed_data, original_size, expires_at),
                    )
                    conn.commit()

                self.logger.debug(
                    f"Cached {len(merged_servers)} servers with key '{cache_key}' "
                    f"for {ttl_seconds}s"
                )

                self._check_and_enforce_size_limits()

                return True

            except sqlite3.Error as e:
                self.logger.error(f"Database connection failed in set_servers: {e}")
                raise CacheConnectionError(
                    f"Failed to store servers for key '{cache_key}'",
                    "set_servers",
                    e,
                ) from e
            except TypeError as e:
                self.logger.error(f"JSON serialization failed in set_servers: {e}")
                return False
            except (json.JSONDecodeError, UnicodeDecodeError) as e:
                self.logger.error(f"JSON serialization failed in set_servers: {e}")
                raise CacheSerializationError(
                    f"Failed to serialize servers for key '{cache_key}'",
                    "set_servers",
                    e,
                ) from e
            except (OSError, ValueError, RuntimeError) as e:
                self.logger.error(f"Unexpected error in set_servers: {e}")
                raise CacheError(
                    f"Unexpected error storing servers for key '{cache_key}' "
                    f"(set_servers): {e}",
                    "set_servers",
                ) from e

    def _merge_with_existing(
        self,
        conn: sqlite3.Connection,
        cache_key: str,
        servers: Sequence[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Merge fresh servers into the existing catalogue entry.

        Entries are deduplicated by ``Server.key_of`` identity with fresh
        data winning. Each stored entry carries a ``_last_seen`` timestamp;
        entries not seen for ``_MAX_CATALOGUE_ENTRY_AGE_SECONDS`` are
        evicted, and legacy entries without the field get a grace stamp.

        Args:
            conn: Open database connection (caller holds the lock).
            cache_key: Cache key of the entry being replaced.
            servers: Freshly fetched server dictionaries.

        Returns:
            Merged server list to persist.

        """
        existing: list[Any] = []
        cursor = conn.execute(
            "SELECT data_compressed, original_size FROM servers WHERE cache_key = ?",
            (cache_key,),
        )
        row = cursor.fetchone()
        if row is not None:
            try:
                existing = self._decompress_data(row[0], row[1], keep_internal=True)
            except CacheError as e:
                self.logger.warning(
                    f"Ignoring unreadable cache entry '{cache_key}': {e}"
                )

        now = time.time()
        merged: dict[str, dict[str, Any]] = {}
        unkeyed: list[dict[str, Any]] = []
        evicted = 0
        for entry in existing:
            if not isinstance(entry, dict):
                continue
            key = Server.key_of(entry)
            if key is None:
                unkeyed.append(entry)
                continue
            last_seen = entry.get(SERVER_LAST_SEEN_FIELD)
            if last_seen is not None:
                try:
                    if now - float(last_seen) > _MAX_CATALOGUE_ENTRY_AGE_SECONDS:
                        evicted += 1
                        continue
                except (TypeError, ValueError):
                    entry[SERVER_LAST_SEEN_FIELD] = now
            else:
                entry[SERVER_LAST_SEEN_FIELD] = now
            merged[key] = entry

        refreshed = 0
        added = 0
        for server in servers:
            stored = dict(server)
            stored[SERVER_LAST_SEEN_FIELD] = now
            key = Server.key_of(stored)
            if key is None:
                unkeyed.append(stored)
            else:
                if key in merged:
                    refreshed += 1
                else:
                    added += 1
                merged[key] = stored

        self.logger.debug(
            f"Cache merge for '{cache_key}': kept={len(merged) - added} "
            f"refreshed={refreshed} new={added} evicted={evicted}"
        )
        return list(merged.values()) + unkeyed

    def _stamp_countries(self, servers: list[dict[str, Any]]) -> None:
        """Persist the last known country on each cached server entry.

        ``CountryResolver`` is the runtime source of truth for the
        displayed country; stamping its value (or the already persisted
        ``country`` field, via the resolver fallback) lets the SQLite
        pre-filter narrow by country while unresolved entries stay
        eligible for the in-memory chain.

        Staleness is bounded: catalogue entries are evicted after
        ``_MAX_CATALOGUE_ENTRY_AGE_SECONDS`` (3 days) and every refresh
        re-stamps from the resolver, so a stamp can lag the live
        resolution by at most one cache-write cycle.
        """
        for server in servers:
            country = self._country_resolver.get_country(server)
            if country:
                server["country"] = country

    def delete_servers(self, cache_key: str) -> bool:
        """Delete specific servers from cache.

        Args:
            cache_key: Cache key to delete.

        Returns:
            True if successful, False otherwise.

        """
        with self._lock:
            try:
                with self._connection() as conn:
                    cursor = conn.execute(
                        "DELETE FROM servers WHERE cache_key = ?", (cache_key,)
                    )
                    deleted_count = cursor.rowcount
                    conn.commit()

                self.logger.debug(
                    f"Deleted servers cache entry '{cache_key}' "
                    f"({deleted_count} rows)"
                )
                return deleted_count > 0

            except sqlite3.Error as e:
                self.logger.error(f"Database connection failed in delete_servers: {e}")
                raise CacheConnectionError(
                    f"Failed to delete servers for key '{cache_key}'",
                    "delete_servers",
                    e,
                ) from e
            except OSError as e:
                self.logger.error(f"Unexpected error in delete_servers: {e}")
                raise CacheError(
                    f"Unexpected error deleting servers for key '{cache_key}' "
                    f"(delete_servers): {e}",
                    "delete_servers",
                ) from e

    def clear_cache(self) -> bool:
        """Clear all entries from cache.

        Returns:
            True if successful, False otherwise.

        """
        with self._lock:
            try:
                with self._connection() as conn:
                    conn.execute("DELETE FROM servers")
                    conn.commit()
                    conn.execute("VACUUM")

                self.logger.info("Servers cache cleared")
                return True

            except sqlite3.Error as e:
                self.logger.error(f"Database connection failed in clear_cache: {e}")
                raise CacheConnectionError(
                    "Failed to clear servers cache", "clear_cache", e
                ) from e
            except OSError as e:
                self.logger.error(f"Unexpected error in clear_cache: {e}")
                raise CacheError(
                    f"Unexpected error clearing servers cache (clear_cache): {e}",
                    "clear_cache",
                ) from e

    def optimize_database(self) -> bool:
        """Optimize the database for better performance.

        Returns:
            True if successful, False otherwise.

        """
        with self._lock:
            try:
                with self._connection() as conn:
                    conn.execute("ANALYZE")
                    conn.execute("VACUUM")
                    integrity_result = conn.execute("PRAGMA integrity_check").fetchone()
                    is_valid: bool = (
                        integrity_result[0] == "ok" if integrity_result else False
                    )

                self.logger.info(f"Servers cache optimized (integrity: {is_valid})")
                return is_valid

            except sqlite3.Error as e:
                self.logger.error(
                    f"Database connection failed in optimize_database: {e}"
                )
                raise CacheConnectionError(
                    "Failed to optimize servers cache",
                    "optimize_database",
                    e,
                ) from e
            except OSError as e:
                self.logger.error(f"Unexpected error in optimize_database: {e}")
                raise CacheError(
                    f"Unexpected error optimizing servers cache "
                    f"(optimize_database): {e}",
                    "optimize_database",
                ) from e

    def delete_domain(self, domain: str, key: str) -> None:
        """Delete a specific entry from cache by domain and key."""
        try:
            self.delete_servers(key)
        except (CacheError, sqlite3.Error, OSError) as e:
            self.logger.debug(f"Failed to delete {key} from domain {domain}: {e}")

    def set(self, key: str, value: Any, ttl: int | None = None) -> None:
        """Set a cached value by key."""
        if key == "servers" and isinstance(value, list):
            self.set_servers(key, value, ttl_seconds=ttl)

    def set_domain(
        self,
        domain: str,
        key: str,
        value: Any,
        ttl: int | None = None,
        auto_save: bool = True,
    ) -> None:
        """Set in domain - delegates to set_servers for server domains."""
        if self.is_server_domain(domain) and isinstance(value, list):
            self.set_servers(key, value, ttl_seconds=ttl, auto_save=auto_save)

    def delete(self, key: str) -> None:
        """Delete a cached value by key."""
        if key == "servers":
            self.delete_servers(key)

    def flush_pending(self) -> int:
        """Persist all buffered deferred sets.

        Returns:
            Number of keys flushed.

        """
        with self._lock:
            pending = dict(self._pending)
            self._pending.clear()
        flushed = 0
        for cache_key, (servers, ttl_seconds) in pending.items():
            if self.set_servers(
                cache_key, servers, ttl_seconds=ttl_seconds, auto_save=True
            ):
                flushed += 1
        return flushed

    def cleanup_all_domains(self) -> int:
        """Clean up all expired entries across all domains.

        Returns:
            Number of entries deleted.

        """
        try:
            result = self.cleanup_expired_entries()
            return int(result.get("deleted_entries", 0))
        except (CacheError, sqlite3.Error, OSError) as e:
            self.logger.error(f"Failed to cleanup all domains: {e}")
            return 0

    def invalidate_cache(self, domain: str | None = None) -> bool:
        """Invalidate cache entries for a specific domain or all domains.

        Args:
            domain: Domain to invalidate. If None, invalidates all server
                cache entries.

        Returns:
            True if successful, False otherwise.

        """
        try:
            if domain is None or domain in ("server_cache", "servers", "all"):
                self.clear_cache()
                self.logger.info(f"Invalidated server cache (domain: {domain})")
                return True
            else:
                self.logger.debug(
                    f"Cache invalidation requested for domain '{domain}' "
                    "- no action needed for servers cache"
                )
                return True
        except (CacheError, sqlite3.Error, OSError) as e:
            self.logger.error(f"Failed to invalidate cache for domain '{domain}': {e}")
            return False
