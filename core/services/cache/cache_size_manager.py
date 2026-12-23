"""Cache size management and LRU eviction service.

This module provides cache size management including size tracking,
size limit enforcement, and LRU eviction policies for cache cleanup.

Classes:
    EvictionPolicy: Cache eviction policies (LRU, FIFO, LFU, TTL).
    CacheConfig: Configuration for cache size limits.
    CacheSizeInfo: Information about cache size.
    CacheSizeManager: Cache size management service.
"""

import contextlib
import sqlite3
import threading
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from core.utils.cache_exceptions import CacheConnectionError
from core.utils.safe_logging import get_safe_logger

VALID_CACHE_TYPES = frozenset(["servers", "mods"])


class EvictionPolicy(Enum):
    """Cache eviction policies."""

    LRU = "lru"  # Least Recently Used
    FIFO = "fifo"  # First In, First Out
    LFU = "lfu"  # Least Frequently Used
    TTL = "ttl"  # Time To Live only


@dataclass
class CacheConfig:
    """Configuration for cache size limits."""

    max_size_mb: float = 100.0  # Maximum size in MB
    max_entries: int = 10000  # Maximum number of entries
    cleanup_threshold: float = 0.9  # Cleanup when 90% full
    eviction_policy: EvictionPolicy = EvictionPolicy.LRU
    min_free_space_mb: float = 10.0  # Minimum free space to maintain
    auto_cleanup_interval: int = 300  # Auto-cleanup every 5 minutes


@dataclass
class CacheSizeInfo:
    """Information about cache size."""

    cache_type: str
    current_size_mb: float
    current_entries: int
    max_size_mb: float
    max_entries: int
    utilization_percent: float
    needs_cleanup: bool


class CacheSizeManager:
    """Cache size management service with thread-safe database access."""

    def __init__(self, cache_dir: Path, config: CacheConfig | None = None):
        """Initialize cache size manager.

        Args:
            cache_dir: Directory containing cache files
            config: Size configuration (uses default if None)

        """
        self.cache_dir = cache_dir
        self.config = config or CacheConfig()
        self._lock = threading.RLock()  # Guards database access across threads
        self.logger = get_safe_logger(__name__)

    def _validate_cache_type(self, cache_type: str) -> str:
        """Validate cache type against whitelist to prevent SQL injection."""
        if cache_type not in VALID_CACHE_TYPES:
            raise ValueError(f"Invalid cache type: {cache_type}")
        return cache_type

    @staticmethod
    def _payload_bytes(conn: sqlite3.Connection, table: str) -> float:
        """Sum the uncompressed payload size of a cache table.

        Returns 0.0 when the table lacks an ``original_size`` column.
        ``table`` must already be validated against ``VALID_CACHE_TYPES``.
        """
        try:
            row = conn.execute(
                f"SELECT COALESCE(SUM(original_size), 0) FROM {table}"
            ).fetchone()
            return float(row[0] or 0)
        except sqlite3.Error:
            return 0.0

    def get_cache_size_info(self, cache_type: str, db_path: Path) -> CacheSizeInfo:
        """Get current size information for a cache."""
        if not db_path.exists():
            raise CacheConnectionError(
                f"Cache database not found: {db_path}", "get_cache_size_info"
            )
        self._validate_cache_type(cache_type)
        conn = None
        try:
            conn = sqlite3.connect(db_path)
            # Get database file size
            file_size_mb = db_path.stat().st_size / (1024 * 1024)

            # Get entry count
            if cache_type == "servers":
                cursor = conn.execute("SELECT COUNT(*) FROM servers")
                entry_count = cursor.fetchone()[0] or 0
            elif cache_type == "mods":
                cursor = conn.execute("SELECT COUNT(*) FROM mods")
                entry_count = cursor.fetchone()[0] or 0
            else:
                entry_count = 0

            current_size_mb = file_size_mb

            # Calculate utilization
            utilization_percent = (
                current_size_mb / self.config.max_size_mb * 100
                if self.config.max_size_mb > 0.0
                else 0
            )

            # Check if cleanup is needed
            needs_cleanup = (
                current_size_mb
                > self.config.max_size_mb * self.config.cleanup_threshold
                or entry_count > self.config.max_entries * self.config.cleanup_threshold
            )

            size_info = CacheSizeInfo(
                cache_type=cache_type,
                current_size_mb=current_size_mb,
                current_entries=entry_count,
                max_size_mb=self.config.max_size_mb,
                max_entries=self.config.max_entries,
                utilization_percent=utilization_percent,
                needs_cleanup=needs_cleanup,
            )

            return size_info

        except sqlite3.Error as e:
            raise CacheConnectionError(
                f"Failed to get cache size info for {cache_type}", "get_size_info", e
            ) from e
        finally:
            if conn:
                with contextlib.suppress(sqlite3.Error):
                    conn.close()

    def check_size_limits(self, cache_type: str, db_path: Path) -> bool:
        """Check if cache is within size limits."""
        size_info = self.get_cache_size_info(cache_type, db_path)
        return (
            size_info.current_size_mb <= self.config.max_size_mb
            and size_info.current_entries <= self.config.max_entries
        )

    def enforce_size_limits(self, cache_type: str, db_path: Path) -> dict[str, Any]:
        """Enforce size limits through eviction."""
        start_time = time.time()
        stats: dict[str, Any] = {
            "evicted_entries": 0,
            "freed_space_mb": 0.0,
            "duration": 0.0,
            "eviction_policy": "",
        }

        validated_cache_type = self._validate_cache_type(cache_type)

        with self._lock:
            conn = None
            try:
                conn = sqlite3.connect(db_path)
                size_info = self.get_cache_size_info(cache_type, db_path)
                payload_before = self._payload_bytes(conn, validated_cache_type)

                # For TTL policy, always check for expired entries
                # For other policies, only cleanup if needed
                if (
                    self.config.eviction_policy == EvictionPolicy.TTL
                    or size_info.needs_cleanup
                ):
                    # TTL eviction should always run to clean expired entries
                    if self.config.eviction_policy == EvictionPolicy.TTL:
                        # TTL eviction: remove expired entries based on expires_at
                        # Use current time as cutoff - entries with expires_at < current_time are expired
                        current_time_unix = time.time()
                        current_time_julian = current_time_unix / 86400.0 + 2440587.5

                        # First try expires_at column (for TTL-specific tables)
                        evicted_entries = 0
                        try:
                            # For expires_at, we need to handle both Unix and Julian timestamps
                            cursor = conn.execute(
                                f"SELECT COUNT(*) FROM {validated_cache_type} WHERE expires_at IS NOT NULL"
                            )
                            has_expires_at = cursor.fetchone()[0] > 0

                            if has_expires_at:
                                # Check if expires_at values are Julian (very large numbers)
                                cursor = conn.execute(
                                    f"SELECT expires_at FROM {validated_cache_type} WHERE expires_at IS NOT NULL LIMIT 1"
                                )
                                sample_expires_at = cursor.fetchone()[0]

                                if sample_expires_at < 100000000.0:
                                    # Likely Julian date (float comparison)
                                    # Compare against current Julian time
                                    cursor = conn.execute(
                                        f"DELETE FROM {validated_cache_type} WHERE expires_at < ? AND expires_at IS NOT NULL",
                                        (current_time_julian,),
                                    )
                                else:
                                    # Use Unix timestamp directly
                                    cursor = conn.execute(
                                        f"DELETE FROM {validated_cache_type} WHERE expires_at < ? AND expires_at IS NOT NULL",
                                        (current_time_unix,),
                                    )
                                evicted_entries = max(int(cursor.rowcount), 0)
                        except sqlite3.OperationalError:
                            # Fallback to created_at for TTL logic
                            try:
                                cursor = conn.execute(
                                    f"DELETE FROM {validated_cache_type} WHERE created_at < ? AND created_at IS NOT NULL",
                                    (current_time_julian,),
                                )
                                evicted_entries = max(int(cursor.rowcount), 0)
                            except sqlite3.OperationalError:
                                try:
                                    cursor = conn.execute(
                                        f"DELETE FROM {validated_cache_type} WHERE accessed_at < ?",
                                        (current_time_julian,),
                                    )
                                    evicted_entries = max(int(cursor.rowcount), 0)
                                except sqlite3.OperationalError:
                                    # No usable timestamp column -> nothing to evict
                                    pass
                        conn.commit()
                        stats["evicted_entries"] = evicted_entries

                    # LRU eviction when cleanup is needed and not TTL policy
                    elif size_info.needs_cleanup:
                        target_entries = int(self.config.max_entries * 0.8)

                        # LRU eviction - keep the most recent target_entries entries
                        # Delete entries with oldest accessed_at
                        try:
                            # Debug: check current state
                            cursor = conn.execute(
                                f"SELECT COUNT(*) FROM {validated_cache_type}"
                            )
                            count_before = cursor.fetchone()[0]
                            self.logger.debug(
                                f"LRU eviction: {count_before} entries before, target={target_entries}"
                            )

                            # Get rowids to keep
                            cursor = conn.execute(
                                f"SELECT rowid FROM {validated_cache_type} ORDER BY accessed_at DESC LIMIT {target_entries}"
                            )
                            keep_rowids = [str(row[0]) for row in cursor.fetchall()]

                            if len(keep_rowids) > 0:
                                # Delete entries not in the keep list
                                cursor = conn.execute(
                                    f"DELETE FROM {validated_cache_type} WHERE rowid NOT IN ({','.join(keep_rowids)})"
                                )
                                deleted_count = cursor.rowcount
                                self.logger.debug(
                                    f"LRU eviction: deleted {deleted_count} entries"
                                )
                                conn.commit()

                                # Verify deletion
                                cursor = conn.execute(
                                    f"SELECT COUNT(*) FROM {validated_cache_type}"
                                )
                                count_after = cursor.fetchone()[0]
                                self.logger.debug(
                                    f"LRU eviction: {count_after} entries after"
                                )
                            else:
                                deleted_count = 0
                                self.logger.debug("LRU eviction: no entries to keep")

                        except sqlite3.OperationalError:
                            # Fallback to created_at if accessed_at doesn't exist
                            cursor = conn.execute(
                                f"DELETE FROM {validated_cache_type} WHERE rowid NOT IN "
                                f"(SELECT rowid FROM {validated_cache_type} ORDER BY created_at DESC LIMIT {target_entries})"
                            )
                            deleted_count = cursor.rowcount
                            conn.commit()
                        except (sqlite3.Error, OSError) as e:
                            self.logger.error(f"LRU eviction error: {e}")
                            deleted_count = 0
                        stats["evicted_entries"] = int(deleted_count)

                if stats["evicted_entries"] > 0:
                    payload_after = self._payload_bytes(conn, validated_cache_type)
                    stats["freed_space_mb"] = max(
                        0.0, (payload_before - payload_after) / (1024 * 1024)
                    )

                stats["duration"] = time.time() - start_time
                stats["eviction_policy"] = self.config.eviction_policy.value
                return stats

            except sqlite3.Error as e:
                raise CacheConnectionError(
                    f"Failed to enforce size limits for {cache_type}",
                    "enforce_limits",
                    e,
                ) from e
            finally:
                if conn:
                    with contextlib.suppress(sqlite3.Error):
                        conn.close()
