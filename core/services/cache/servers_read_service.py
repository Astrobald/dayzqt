"""Servers read service - read operations for the server cache.

Provides methods to retrieve server data from the SQLite cache,
including TTL-aware lookups, cache age queries, and statistics.
"""

import json
import sqlite3
import time
from typing import Any

from core.services.cache.servers_cache_base import ServersCacheBase
from core.utils.cache_exceptions import (
    CacheConnectionError,
    CacheError,
    CacheSerializationError,
)
from core.utils.memory_utils import get_process_rss_bytes

__all__ = ["ServersReadService"]


def _safe_int(value: Any) -> int:
    """Coerce a value to int, returning 0 on failure."""
    if value is None:
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return 0


class ServersReadService(ServersCacheBase):
    """Read-only operations for the servers SQLite cache.

    Inherits shared infrastructure (connection, tables, lifecycle)
    from :class:`ServersCacheBase` and adds query methods.
    """

    def get_servers(
        self,
        cache_key: str,
        include_expired: bool = False,
    ) -> list[dict[str, Any]] | None:
        """Get servers from cache.

        Args:
            cache_key: Unique cache key for the server list.
            include_expired: Include entries that have expired.

        Returns:
            List of servers if found and valid, ``None`` otherwise.

        """
        with self._lock:
            try:
                with self._connection() as conn:
                    if include_expired:
                        cursor = conn.execute(
                            """
                            SELECT data_compressed, original_size
                            FROM servers
                            WHERE cache_key = ?
                            """,
                            (cache_key,),
                        )
                    else:
                        cursor = conn.execute(
                            """
                            SELECT data_compressed, original_size
                            FROM servers
                            WHERE cache_key = ?
                              AND expires_at > julianday('now')
                            """,
                            (cache_key,),
                        )

                    result = cursor.fetchone()

                    if result:
                        compressed_data, original_size = result
                        servers = self._decompress_data(compressed_data, original_size)

                        try:
                            conn.execute(
                                """
                                UPDATE servers
                                SET accessed_at = julianday('now')
                                WHERE cache_key = ?
                                """,
                                (cache_key,),
                            )
                            conn.commit()
                        except sqlite3.Error:
                            pass
                        return servers
                    else:
                        return None

            except CacheSerializationError:
                raise
            except sqlite3.Error as e:
                self.logger.error(f"Database error in get_servers: {e}")
                raise CacheConnectionError(
                    f"Failed to retrieve servers for key '{cache_key}'",
                    "get_servers",
                    e,
                ) from e
            except (OSError, ValueError, RuntimeError) as e:
                self.logger.error(
                    f"Unexpected error retrieving servers for key "
                    f"'{cache_key}': {e}"
                )
                raise CacheError(
                    f"Failed to retrieve servers for key '{cache_key}'",
                    "get_servers",
                ) from e

    def get_cache_age(self, cache_key: str) -> int | None:
        """Get the age of cached data in seconds.

        Args:
            cache_key: Unique cache key for the server list.

        Returns:
            Age in seconds if found, ``None`` otherwise.

        """
        with self._lock:
            try:
                with self._connection() as conn:
                    cursor = conn.execute(
                        """
                        SELECT accessed_at
                        FROM servers
                        WHERE cache_key = ?
                        """,
                        (cache_key,),
                    )
                    result = cursor.fetchone()

                    if result:
                        accessed_at_julian = result[0]
                        current_julian = time.time() / 86400.0 + 2440587.5
                        age_seconds = int((current_julian - accessed_at_julian) * 86400)
                        return age_seconds
                    else:
                        return None

            except (OSError, sqlite3.Error) as e:
                self.logger.error(f"Failed to get cache age: {e}")
                return None

    def filter_servers_sql(
        self,
        cache_key: str,
        filters: dict[str, Any],
        include_expired: bool = False,
    ) -> list[dict[str, Any]] | None:
        """Filter cached servers using parametrized SQLite queries.

        Loads the cached server list for ``cache_key`` and applies the
        fetch-time-static scalar filters (search text, type, perspective)
        via a parametrized SQL query on an in-memory table. Returns the
        matching server dictionaries, or ``None`` when the cache entry is
        missing.

        Only fields that cannot diverge from the in-memory catalogue are
        eligible: ``players`` is rewritten by A2S probes after the fetch,
        and ``mod_status``/``is_modded`` are refined by A2S probes —
        filtering on them here could silently drop servers the in-memory
        chain would keep. ``country`` uses the last-known stamp persisted
        by ``ServersWriteService``; entries whose stamp differs from the
        filter are excluded, while unstamped entries always pass through
        to the in-memory chain. Those filters, plus complex ones (map,
        mods, favorites), remain the caller's responsibility and are
        applied on the returned subset.
        """
        conn: sqlite3.Connection | None = None
        try:
            servers = self.get_servers(cache_key, include_expired=include_expired)
            if servers is None:
                return None
            conn = sqlite3.connect(":memory:")
            conn.execute("""
                CREATE TABLE servers (
                    id TEXT,
                    ip TEXT,
                    country TEXT,
                    players INTEGER,
                    max_players INTEGER,
                    mission TEXT,
                    mapname TEXT,
                    server_type TEXT,
                    is_modded INTEGER,
                    perspective TEXT,
                    searchable TEXT,
                    data TEXT NOT NULL
                )
                """)

            rows = []
            for server in servers:
                ip = str(server.get("ip", "") or "")
                port = server.get("port")
                searchable_parts = [
                    str(server.get("name", "") or ""),
                    ip,
                    f"{ip}:{port}" if ip and port else "",
                    str(server.get("keywords", "") or ""),
                    str(server.get("mission", "") or ""),
                    str(server.get("map", "") or server.get("mapname", "") or ""),
                ]
                # Normalize is_modded to 0/1: handle bool, str, or None.
                raw_is_modded = server.get("is_modded")
                if isinstance(raw_is_modded, str):
                    is_modded_val = (
                        1
                        if raw_is_modded.strip().lower() in ("true", "1", "yes")
                        else 0
                    )
                else:
                    is_modded_val = 1 if raw_is_modded else 0
                rows.append(
                    (
                        str(server.get("id", "")),
                        ip,
                        str(server.get("country", "") or ""),
                        _safe_int(server.get("players", 0)),
                        _safe_int(server.get("max_players", 0)),
                        str(server.get("mission", "") or server.get("name", "") or ""),
                        str(server.get("map", "") or server.get("mapname", "") or ""),
                        str(
                            server.get("type", "")
                            or server.get("server_type", "")
                            or ""
                        ),
                        is_modded_val,
                        str(server.get("perspective", "") or ""),
                        " ".join(searchable_parts),
                        json.dumps(server, default=str),
                    )
                )
            conn.executemany(
                "INSERT INTO servers VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows
            )
            conn.commit()

            where_clauses: list[str] = []
            params: list[Any] = []

            country = filters.get("country")
            if country and country != "All" and isinstance(country, str):
                # Keep unstamped entries: their country may still resolve
                # at runtime, so only a *known different* stamp excludes.
                where_clauses.append("(country = ? OR country IS NULL OR country = '')")
                params.append(country)

            search_text = filters.get("search") or filters.get("search_text")
            if (
                isinstance(search_text, str)
                and search_text.strip()
                # SQLite LIKE folds only ASCII case while the Python chain
                # uses str.lower() (full Unicode): a non-ASCII term could
                # be excluded here yet match in memory, so it is left to
                # the caller's filter chain entirely.
                and search_text.isascii()
            ):
                where_clauses.append("searchable LIKE ?")
                params.append(f"%{search_text.strip()}%")

            server_type = filters.get("type") or filters.get("server_type")
            if isinstance(server_type, str) and server_type and server_type != "All":
                where_clauses.append("server_type = ?")
                params.append(server_type)

            perspective = filters.get("perspective")
            if isinstance(perspective, str) and perspective and perspective != "All":
                where_clauses.append("perspective = ?")
                params.append(perspective)

            sql = "SELECT data FROM servers"
            if where_clauses:
                sql += " WHERE " + " AND ".join(where_clauses)

            cursor = conn.execute(sql, params)
            result: list[dict[str, Any]] = []
            for (data,) in cursor.fetchall():
                try:
                    result.append(json.loads(data))
                except (json.JSONDecodeError, TypeError):
                    continue
            return result
        except (sqlite3.Error, ValueError, TypeError, OSError, CacheError) as e:
            self.logger.error(f"SQLite filter failed: {e}")
            return None
        finally:
            if conn is not None:
                conn.close()

    def get_cache_stats(self) -> dict[str, Any]:
        """Get comprehensive cache statistics.

        Returns:
            Dictionary with cache statistics.

        """
        with self._lock:
            try:
                with self._connection() as conn:
                    cursor = conn.execute("SELECT COUNT(*) FROM servers")
                    total_entries = cursor.fetchone()[0]

                    cursor = conn.execute("""
                        SELECT COUNT(*) FROM servers
                        WHERE expires_at < julianday('now')
                        """)
                    expired_entries = cursor.fetchone()[0]

                    if self.db_path.exists():
                        database_size = self.db_path.stat().st_size
                    else:
                        database_size = 0

                    cursor = conn.execute(
                        "SELECT MIN(created_at), MAX(created_at) FROM servers"
                    )
                    oldest_newest = cursor.fetchone()
                    oldest_entry = oldest_newest[0] if oldest_newest[0] else None
                    newest_entry = oldest_newest[1] if oldest_newest[1] else None

                    def julian_to_timestamp(
                        julian_date: float | None,
                    ) -> float | None:
                        if julian_date:
                            return (julian_date - 2440587.5) * 86400.0
                        return None

                return {
                    "total_entries": total_entries,
                    "expired_entries": expired_entries,
                    "valid_entries": total_entries - expired_entries,
                    "database_size_bytes": database_size,
                    "oldest_entry": julian_to_timestamp(oldest_entry),
                    "newest_entry": julian_to_timestamp(newest_entry),
                    "cache_type": "servers",
                    "process_rss_bytes": get_process_rss_bytes(),
                }

            except sqlite3.Error as e:
                self.logger.error(f"Failed to get servers cache stats: {e}")
                return {
                    "total_entries": 0,
                    "expired_entries": 0,
                    "valid_entries": 0,
                    "database_size_bytes": 0,
                    "oldest_entry": None,
                    "newest_entry": None,
                    "cache_type": "servers",
                    "process_rss_bytes": get_process_rss_bytes(),
                }

    def get_domain(
        self,
        domain: str,
        key: str,
        include_expired: bool = False,
        delete_expired: bool = True,
    ) -> Any | None:
        """Get from domain - delegates to get_servers for server domains.

        When ``delete_expired`` is true, expired entries are removed
        from the cache first.
        """
        if self.is_server_domain(domain):
            if delete_expired:
                self.cleanup_expired_entries()
            return self.get_servers(key, include_expired=include_expired)
        return None

    def get_domain_stats(self, domain: str) -> dict[str, Any]:
        """Get statistics for a specific cache domain."""
        if not self.is_server_domain(domain):
            return {}
        return self.get_cache_stats()

    def get(self, key: str) -> Any | None:
        """Get a cached value by key."""
        if key == "servers":
            return self.get_servers("servers")
        return None
