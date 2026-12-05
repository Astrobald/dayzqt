"""Servers cache base class - shared SQLite infrastructure.

Provides database connection management, table creation, WAL cleanup,
background cleanup task lifecycle, and size-limit enforcement shared
between the read and write cache services.
"""

import asyncio
import gzip
import json
import sqlite3
import threading
import time
import zlib
from collections.abc import Generator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

from core.services.cache.cache_size_manager import (
    CacheConfig,
    CacheSizeManager,
    EvictionPolicy,
)
from core.services.geolocation.country_resolver import CountryResolver
from core.utils.async_helpers import wait_on_loop_timer
from core.utils.cache_exceptions import CacheError, CacheSerializationError
from core.utils.safe_logging import get_safe_logger

__all__ = ["ServersCacheBase"]

logger = get_safe_logger(__name__)

_SERVER_DOMAINS = frozenset(
    {"servers", "dayzsa_servers", "battlemetrics_servers", "steam_servers"}
)

SERVER_LAST_SEEN_FIELD = "_last_seen"


class ServersCacheBase:
    """Shared infrastructure for server cache services.

    Owns the SQLite database file, connection management, periodic
    cleanup lifecycle, and size-limit enforcement. Subclasses add the
    domain-specific read or write operations.
    """

    _INSTALLED_MODS_SCAN_TTL_SECONDS = 30.0
    # Cap on decompressed payloads: protects against gzip bombs in a
    # corrupted or tampered cache database.
    MAX_DECOMPRESSED_SIZE: int = 64 * 1024 * 1024

    def __init__(
        self,
        cache_dir: Path,
        size_config: CacheConfig | None = None,
        country_resolver: Any | None = None,
    ) -> None:
        """Initialize servers cache base infrastructure.

        Args:
            cache_dir: Directory where cache files are stored.
            size_config: Optional size configuration for cache limits.
            country_resolver: Optional resolver used to stamp country codes
                on cached entries; the shared singleton is used when omitted.

        """
        self.cache_dir = cache_dir
        self._country_resolver: CountryResolver = (
            country_resolver or CountryResolver.get_instance()
        )
        self.db_path = cache_dir / "servers_cache.db"
        self.logger = get_safe_logger(self.__class__.__module__)
        self._lock = threading.RLock()

        self.size_config = size_config or CacheConfig(
            max_size_mb=50.0,
            max_entries=5000,
            eviction_policy=EvictionPolicy.LRU,
        )
        self.size_manager = CacheSizeManager(cache_dir, self.size_config)

        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._cleanup_orphaned_wal_files()
        self._cleanup_task: asyncio.Task[None] | None = None
        self._cleanup_task_threadsafe = False
        self._cleanup_started = False
        self._start_periodic_cleanup()
        self._create_tables()
        self._check_and_enforce_size_limits()

        self.logger.info(f"ServersCacheBase initialized with database: {self.db_path}")

    def _start_periodic_cleanup(self) -> None:
        """Start periodic cleanup task in background.

        The service is usually constructed before any event loop is
        running, so when no loop is available locally the cleanup is
        submitted to the shared AsyncRuntime loop instead. The attempt is
        retried on each database access until scheduling succeeds.
        """
        if self._cleanup_started:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is None:
            self._submit_cleanup_to_runtime()
            return
        if self._cleanup_task is None or self._cleanup_task.done():
            self._cleanup_task = loop.create_task(self._periodic_cleanup())
            self._cleanup_task_threadsafe = False
        self._cleanup_started = True

    def _submit_cleanup_to_runtime(self) -> None:
        """Schedule the periodic cleanup on the shared AsyncRuntime loop."""
        try:
            from core.async_runtime import async_runtime
        except ImportError:
            return
        if not async_runtime.is_running():
            self.logger.debug("No event loop available for periodic cleanup")
            return
        try:
            async_runtime.submit_coroutine(self._run_periodic_cleanup)
        except RuntimeError as e:
            self.logger.debug(f"Could not schedule periodic cleanup: {e}")
            return
        self._cleanup_started = True

    async def _run_periodic_cleanup(self) -> None:
        """Run the cleanup loop and expose its task for shutdown.

        Executed inside the AsyncRuntime wrapper task, so the tracked
        task lives on the runtime loop and must be cancelled via
        ``call_soon_threadsafe``.
        """
        task = asyncio.current_task()
        if task is not None:
            self._cleanup_task = task
            self._cleanup_task_threadsafe = True
        await self._periodic_cleanup()

    async def _periodic_cleanup(self) -> None:
        """Periodic cleanup task that runs every hour."""
        while True:
            try:
                await wait_on_loop_timer(3600)
                result = self.cleanup_expired_entries()
                if result.get("deleted_entries", 0) > 0:
                    self.logger.info(
                        f"Periodic cleanup deleted {result['deleted_entries']} "
                        "expired entries"
                    )
            except asyncio.CancelledError:
                break
            except (
                AttributeError,
                CacheError,
                RuntimeError,
                OSError,
                sqlite3.Error,
                ValueError,
                TypeError,
            ) as e:
                self.logger.error(f"Error in periodic cleanup: {e}")

    def shutdown(self) -> None:
        """Perform a clean shutdown of the database.

        Ensures WAL files are merged and deleted if possible.
        Also cancels any background cleanup tasks.
        """
        with self._lock:
            task = self._cleanup_task
            if task is not None and not task.done():
                if self._cleanup_task_threadsafe:
                    # The task lives on the AsyncRuntime loop: Task.cancel()
                    # is not thread-safe, marshal it onto that loop.
                    with suppress(RuntimeError):
                        task.get_loop().call_soon_threadsafe(task.cancel)
                else:
                    task.cancel()
                self.logger.debug("ServersCacheBase cleanup task cancelled")

            try:
                with self._connection() as conn:
                    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                self.logger.info(
                    f"ServersCacheBase database closed cleanly: {self.db_path}"
                )
            except sqlite3.Error as e:
                if "unable to open database file" in str(
                    e
                ) or "database is locked" in str(e):
                    self.logger.debug(
                        f"ServersCacheBase shutdown skipped "
                        f"(expected during parallel tests): {e}"
                    )
                else:
                    self.logger.warning(f"Error during ServersCacheBase shutdown: {e}")

    def __del__(self) -> None:
        """Cleanup background task and persistent connection on deletion."""
        try:
            self.shutdown()
        except (ImportError, RuntimeError):
            pass
        except (AttributeError, OSError, ValueError, TypeError, KeyError):
            pass

    @contextmanager
    def _connection(self) -> Generator[sqlite3.Connection, None, None]:
        """Context manager for thread-safe database connections."""
        conn = None
        with self._lock:
            self._start_periodic_cleanup()
            try:
                conn = sqlite3.connect(
                    self.db_path, timeout=30.0, check_same_thread=False
                )
                self._apply_pragmas(conn)
                yield conn
            finally:
                if conn is not None:
                    with suppress(sqlite3.Error):
                        conn.close()

    def _create_tables(self) -> None:
        """Create database tables and indexes."""
        with self._lock:
            try:
                with self._connection() as conn:
                    self._apply_pragmas(conn)
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS servers (
                            cache_key TEXT PRIMARY KEY,
                            data_compressed BLOB,
                            original_size INTEGER,
                            expires_at REAL,
                            created_at REAL DEFAULT (julianday('now')),
                            accessed_at REAL DEFAULT (julianday('now'))
                        )
                        """)
                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_servers_cache_key "
                        "ON servers(cache_key)"
                    )
                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_servers_expires_at "
                        "ON servers(expires_at)"
                    )
                    conn.commit()
                    self.logger.debug("Servers cache tables created successfully")
            except sqlite3.Error as e:
                self.logger.error(f"Failed to create servers cache tables: {e}")
                raise CacheError(
                    f"Database creation failed: {e}", "create_tables"
                ) from e

    def _apply_pragmas(self, conn: sqlite3.Connection) -> None:
        """Apply SQLite PRAGMAs to a live connection."""
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA cache_size=-64000")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA busy_timeout=5000")

    def _check_and_enforce_size_limits(self) -> None:
        """Check and enforce size limits if needed."""
        try:
            if not self.size_manager.check_size_limits("servers", self.db_path):
                self.logger.warning(
                    "Servers cache exceeds size limits, enforcing cleanup"
                )
                eviction_stats = self.size_manager.enforce_size_limits(
                    "servers", self.db_path
                )
                if eviction_stats["evicted_entries"] > 0:
                    self.logger.info(
                        f"Evicted {eviction_stats['evicted_entries']} entries, "
                        f"freed {eviction_stats['freed_space_mb']:.2f}MB"
                    )
        except CacheError as e:
            # CacheSizeManager wraps sqlite failures in CacheConnectionError;
            # size enforcement is best-effort and must never break callers.
            self.logger.warning(f"Cache size enforcement failed: {e}")
        except sqlite3.DatabaseError as e:
            if self._is_corruption_error(e):
                self.logger.error(
                    f"Database corruption detected during size enforcement: {e}. "
                    "Reinitializing cache..."
                )
                self._reset_cache_database()
            elif "database is locked" in str(e).lower():
                self.logger.warning(
                    f"Database locked during size enforcement (will retry later): {e}"
                )
            else:
                self.logger.error(f"Database error during size enforcement: {e}")
        except OSError as e:
            self.logger.error(f"File system error during size enforcement: {e}")

    @staticmethod
    def _is_corruption_error(e: Exception) -> bool:
        """Determine if a database error indicates corruption.

        Transient errors (locked database, busy, I/O) and constraint
        violations are not corruption; only errors whose message reports an
        actually malformed database image qualify.
        """
        if isinstance(e, sqlite3.OperationalError):
            return False
        message = str(e).lower()
        return any(
            marker in message
            for marker in ("corrupt", "malformed", "not a database", "disk image")
        )

    def _reset_cache_database(self) -> None:
        """Reset the cache database to a clean state after corruption."""
        try:
            if self.db_path.exists():
                self.db_path.unlink(missing_ok=True)
                self.logger.info(
                    "Cache database deleted due to corruption, will be recreated"
                )
            self._cleanup_orphaned_wal_files()
            self._create_tables()
            self.logger.info("Cache database recreated after corruption")
        except OSError as e:
            self.logger.error(f"Failed to reset cache database: {e}")

    def _cleanup_orphaned_wal_files(self) -> None:
        """Remove orphaned WAL/SHM files from previous sessions."""
        try:
            wal_path = self.db_path.with_suffix(".db-wal")
            shm_path = self.db_path.with_suffix(".db-shm")
            if wal_path.exists():
                wal_path.unlink()
                self.logger.debug(f"Removed orphaned WAL file: {wal_path}")
            if shm_path.exists():
                shm_path.unlink()
                self.logger.debug(f"Removed orphaned SHM file: {shm_path}")
        except OSError as e:
            self.logger.warning(f"Failed to cleanup orphaned WAL files: {e}")

    def purge_connection(self) -> None:
        """No-op.

        With the context manager pattern, connections are automatically
        closed after each operation, so manual connection purging is not
        needed.
        """

    def is_server_domain(self, domain: str) -> bool:
        """Return True if *domain* is a server cache domain."""
        return domain in _SERVER_DOMAINS

    def cleanup_expired_entries(self, max_age_days: int = 7) -> dict[str, Any]:
        """Clean up expired entries from the cache.

        Args:
            max_age_days: Maximum age in days for entries to keep.

        Returns:
            Cleanup statistics dictionary.

        """
        with self._lock:
            try:
                with self._connection() as conn:
                    cursor = conn.execute("""
                        DELETE FROM servers
                        WHERE expires_at < julianday('now')
                        """)
                    expired_deleted = cursor.rowcount

                    cutoff_time = (
                        (time.time() - (max_age_days * 86400)) / 86400.0
                    ) + 2440587.5
                    cursor = conn.execute(
                        """
                        DELETE FROM servers
                        WHERE created_at < ?
                        """,
                        (cutoff_time,),
                    )
                    old_deleted = cursor.rowcount

                    conn.commit()
                    conn.execute("VACUUM")

                    total_deleted = expired_deleted + old_deleted

                    self.logger.info(
                        f"Servers cache cleanup: {total_deleted} entries deleted "
                        f"({expired_deleted} expired, {old_deleted} old)"
                    )

                    return {
                        "deleted_entries": total_deleted,
                        "expired_deleted": expired_deleted,
                        "old_deleted": old_deleted,
                    }

            except sqlite3.Error as e:
                self.logger.error(f"Failed to cleanup servers cache: {e}")
                return {
                    "deleted_entries": 0,
                    "expired_deleted": 0,
                    "old_deleted": 0,
                }

    def _decompress_data(
        self,
        compressed_data: bytes,
        original_size: int,
        keep_internal: bool = False,
    ) -> list[dict[str, Any]]:
        """Decompress data from gzip and parse JSON.

        Args:
            compressed_data: Compressed data bytes.
            original_size: Original uncompressed size.
            keep_internal: Keep internal bookkeeping fields (e.g. last-seen
                timestamps) that are stripped from regular reads.

        Returns:
            Decompressed server list.

        """
        try:
            # Decompress with gzip, bounding the output size so a crafted
            # compressed payload cannot exhaust memory.
            decompressor = zlib.decompressobj(wbits=zlib.MAX_WBITS | 16)
            decompressed = decompressor.decompress(
                compressed_data, self.MAX_DECOMPRESSED_SIZE + 1
            )
            if (
                len(decompressed) > self.MAX_DECOMPRESSED_SIZE
                or decompressor.unconsumed_tail
                or not decompressor.eof
            ):
                raise ValueError("Decompressed cache data exceeds maximum size")

            try:
                data = json.loads(decompressed.decode("utf-8"))
                if isinstance(data, list):
                    result = data
                elif isinstance(data, dict):
                    result = (
                        list(data.values())
                        if all(isinstance(v, dict) for v in data.values())
                        else []
                    )
                else:
                    self.logger.warning(
                        f"Unexpected data format in cache: {type(data)}"
                    )
                    return []
            except (json.JSONDecodeError, UnicodeDecodeError) as e:
                self.logger.error(
                    f"JSON deserialization failed in _decompress_data: {e}"
                )
                raise CacheSerializationError(
                    "Failed to decompress JSON data",
                    "_decompress_data",
                    e,
                ) from e

            if not keep_internal:
                for entry in result:
                    if isinstance(entry, dict):
                        entry.pop(SERVER_LAST_SEEN_FIELD, None)
            return result

        except (
            OSError,
            gzip.BadGzipFile,
            ValueError,
            RuntimeError,
            zlib.error,
        ) as e:
            self.logger.error(f"Unexpected error in _decompress_data: {e}")
            raise CacheError(
                "Unexpected error decompressing cache data",
                "_decompress_data",
                e,
            ) from e
