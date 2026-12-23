"""Mods cache service using SQLite for workshop mods metadata.

Provides high-performance storage and retrieval of compressed mod data.
Refactored to inherit from BaseSQLiteService for centralized SQLite
best practices including thread-safe operations, connection management,
and optimizations.

Classes:
    ModsCacheService: SQLite-based cache for workshop mods metadata.
"""

import gzip
import hashlib
import json
import sqlite3
import time
import zlib
from pathlib import Path
from typing import Any, cast

from core.services.cache.base_sqlite_service import BaseSQLiteService
from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.memory_utils import get_process_rss_bytes


class ModsCacheService(BaseSQLiteService[dict[str, Any]]):
    """SQLite-based cache for workshop mods metadata.

    Provides high-performance storage and retrieval of compressed mod data
    with automatic migration from JSON cache files.

    Inherits from BaseSQLiteService for:
    - Thread-safe operations with RLock
    - Proper connection management with context managers
    - SQLite optimizations (WAL mode, cache size, etc.)
    - Robust error handling
    - Connection timeout management
    - Database integrity checks

    Cache fallback: This service does not implement an in-memory fallback.
    On SQLite errors, operations return None/False.

    Cache versioning:
        ``CACHE_VERSION`` is bumped whenever the on-disk format of a cached
        entry changes (new field, renamed key, different compression, ...).
        Entries written with an older version are rejected on read, so a
        format change invalidates the whole cache automatically without
        requiring a manual migration or a schema change.  To bump: change
        ``CACHE_VERSION`` to the next value (e.g. ``"1.1"``) and all old
        entries will be rejected on read and overwritten on the next fetch.

    """

    CACHE_VERSION: str = "1.0"
    SCHEMA_VERSION: int = 1
    # Cap on decompressed payloads: protects against gzip bombs in a
    # corrupted or tampered cache database.
    MAX_DECOMPRESSED_SIZE: int = 64 * 1024 * 1024

    def __init__(self, cache_dir: Path):
        """Initialize mods cache service.

        Args:
            cache_dir: Directory where cache files are stored

        """
        self.cache_dir = cache_dir
        db_path = cache_dir / "mods.db"

        # Initialize base class (handles lock, connection, pragmas, etc.)
        super().__init__(db_path)

    def _verify_integrity(self, conn: sqlite3.Connection) -> None:
        """Verify database integrity and recreate if corrupted.

        If the integrity check fails, the database file is deleted and
        recreated from scratch, so the application can continue running
        with an empty cache instead of crashing on every query.

        Args:
            conn: SQLite connection (provided by BaseSQLiteService).

        """
        try:
            result = conn.execute("PRAGMA integrity_check").fetchone()
            if result and result[0] != "ok":
                self.logger.warning(
                    f"Database integrity check failed: {result[0]}. "
                    f"Recreating the database."
                )
                conn.close()
                self._recreate_database()
                return
        except sqlite3.Error as e:
            self.logger.warning(f"Could not verify database integrity: {e}")

    def _recreate_database(self) -> None:
        """Delete and recreate the database file.

        Called when the database is corrupted.  All cached data is lost,
        but the application can continue running with an empty cache.

        """
        import contextlib

        with contextlib.suppress(OSError):
            self.db_path.unlink()
        with contextlib.suppress(OSError):
            (self.db_path.parent / (self.db_path.name + "-wal")).unlink()
        with contextlib.suppress(OSError):
            (self.db_path.parent / (self.db_path.name + "-shm")).unlink()
        # Re-initialize
        with self._lock:
            conn = sqlite3.connect(self.db_path, timeout=self.timeout)
            try:
                self._apply_pragmas(conn)
                self._create_tables(conn)
                conn.commit()
                self.logger.info("Database recreated successfully.")
            finally:
                conn.close()

    def _create_tables(self, conn: sqlite3.Connection) -> None:
        """Create database tables and indexes if they don't exist.

        Args:
            conn: SQLite connection (provided by BaseSQLiteService)

        """
        # Create schema version table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS schema_version (
                version INTEGER PRIMARY KEY,
                applied_at REAL DEFAULT (julianday('now'))
            )
        """)

        # Check schema version and migrate if needed
        cursor = conn.execute("SELECT MAX(version) FROM schema_version")
        row = cursor.fetchone()
        current_version = row[0] if row and row[0] is not None else 0
        if current_version < self.SCHEMA_VERSION:
            self.logger.info(
                f"Migrating schema from v{current_version} to v{self.SCHEMA_VERSION}"
            )
            conn.execute(
                "INSERT OR REPLACE INTO schema_version (version) VALUES (?)",
                (self.SCHEMA_VERSION,),
            )

        # Create mods table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS mods (
                workshop_id TEXT PRIMARY KEY,
                data_compressed BLOB,
                original_size INTEGER,
                expires_at REAL,
                created_at REAL DEFAULT (julianday('now')),
                accessed_at REAL DEFAULT (julianday('now')),
                data_checksum TEXT
            )
        """)

        # Migration: Add data_checksum column if missing (for older databases)
        try:
            conn.execute("ALTER TABLE mods ADD COLUMN data_checksum TEXT")
            self.logger.info(
                "Added data_checksum column to mods table (database migration)"
            )
        except sqlite3.Error:
            # Column already exists, ignore
            pass

        # Ensure all DDL is committed
        conn.commit()

        # Create indexes for performance
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_mods_workshop
            ON mods(workshop_id)
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_mods_expires
            ON mods(expires_at)
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_mods_accessed
            ON mods(accessed_at)
        """)

    @staticmethod
    def _compress_data(data: Any) -> tuple[bytes, int]:
        """Compress data using gzip and JSON.

        Args:
            data: Data to compress

        Returns:
            Tuple of (compressed_bytes, original_size)

        """
        # Serialize with JSON
        serialized = json.dumps(data).encode("utf-8")
        original_size = len(serialized)

        # Compress with gzip
        compressed = gzip.compress(serialized)

        return compressed, original_size

    @staticmethod
    def _decompress_data(compressed_data: bytes, original_size: int) -> Any:
        """Decompress data from gzip and parse JSON.

        Args:
            compressed_data: Compressed data bytes
            original_size: Original uncompressed size

        Returns:
            Decompressed data

        """
        # Decompress with gzip, bounding the output size so a crafted
        # compressed payload cannot exhaust memory.
        decompressor = zlib.decompressobj(wbits=zlib.MAX_WBITS | 16)
        try:
            decompressed = decompressor.decompress(
                compressed_data, ModsCacheService.MAX_DECOMPRESSED_SIZE + 1
            )
        except zlib.error as e:
            raise ValueError(f"Invalid compressed cache data: {e}") from e
        if (
            len(decompressed) > ModsCacheService.MAX_DECOMPRESSED_SIZE
            or decompressor.unconsumed_tail
            or decompressor.unused_data
            or not decompressor.eof
        ):
            raise ValueError("Decompressed cache data exceeds maximum size")

        # Parse JSON
        data = json.loads(decompressed.decode("utf-8"))

        return data

    def get_cache_age(self, cache_key: str) -> int | None:
        """Get the age of cached mod data in seconds.

        Args:
            cache_key: The cache key (workshop ID).

        Returns:
            Age in seconds if found, None otherwise.
        """
        with self._lock:
            conn = None
            try:
                conn = sqlite3.connect(self.db_path, timeout=self.timeout)
                cursor = conn.execute(
                    """
                    SELECT accessed_at
                    FROM mods
                    WHERE workshop_id = ?
                    """,
                    (cache_key,),
                )
                result = cursor.fetchone()

                if result:
                    accessed_at_julian = result[0]
                    current_julian = time.time() / 86400.0 + 2440587.5
                    age_seconds = int((current_julian - accessed_at_julian) * 86400)
                    return age_seconds
                return None
            except (OSError, sqlite3.Error) as e:
                self.logger.error(f"Failed to get cache age: {e}")
                return None
            finally:
                if conn is not None:
                    conn.close()

    def get_mod_data(self, workshop_id: str) -> dict[str, Any] | None:
        """Get mod data for workshop ID with TTL and checksum validation.

        Args:
            workshop_id: Workshop ID to lookup

        Returns:
            Mod data if found, not expired, and checksum matches, None otherwise

        """
        try:
            with self.connection() as conn:
                # Check if mod exists, is not expired, and retrieve checksum
                cursor = conn.execute(
                    """
                    SELECT data_compressed, original_size, expires_at, data_checksum
                    FROM mods
                    WHERE workshop_id = ? AND expires_at > julianday('now')
                """,
                    (workshop_id,),
                )

                result = cursor.fetchone()

                if result:
                    compressed_data, original_size, _, stored_checksum = result

                    # Decompress and validate data structure
                    decompressed_data = ModsCacheService._decompress_data(
                        compressed_data, original_size
                    )

                    # Validate cache structure and extract mod data
                    if not isinstance(decompressed_data, dict):
                        self.logger.warning(
                            f"Invalid cache structure for {workshop_id}"
                        )
                        return None

                    # Update access time only after the data is usable
                    try:
                        conn.execute(
                            """
                            UPDATE mods
                            SET accessed_at = julianday('now')
                            WHERE workshop_id = ?
                        """,
                            (workshop_id,),
                        )
                        conn.commit()
                    except sqlite3.Error:
                        # Ignore update errors, still return the data
                        pass

                    # Check cache version
                    cache_version = decompressed_data.get("cache_version")
                    if cache_version != ModsCacheService.CACHE_VERSION:
                        self.logger.warning(
                            f"Unsupported cache version {cache_version} for {workshop_id}"
                        )
                        return None

                    # Extract and validate mod data
                    mod_data = decompressed_data.get("mod_data")
                    if not isinstance(mod_data, dict):
                        self.logger.warning(
                            f"Invalid mod data structure for {workshop_id}"
                        )
                        return None

                    # Check if workshop_id matches (data integrity)
                    cached_workshop_id = decompressed_data.get("workshop_id")
                    if cached_workshop_id != workshop_id:
                        self.logger.warning(f"Workshop ID mismatch for {workshop_id}")
                        return None

                    # Calculate checksum of the retrieved compressed data
                    calculated_checksum = hashlib.sha256(compressed_data).hexdigest()

                    # Compare with stored checksum (skip when no checksum stored,
                    # e.g. pre-migration rows)
                    if (
                        stored_checksum is not None
                        and stored_checksum != calculated_checksum
                    ):
                        self.logger.warning(
                            f"Checksum mismatch for {workshop_id}: expected {stored_checksum}, got {calculated_checksum}. Cache entry is corrupt."
                        )
                        return None

                    # Log cache hit with age information
                    cached_at = decompressed_data.get("cached_at", 0)
                    age_seconds = time.time() - cached_at
                    ttl_seconds = decompressed_data.get("ttl_seconds", 86400)

                    self.logger.trace(
                        f"\U0001f4e6 Cache hit for {workshop_id} (age: {age_seconds:.1f}s, TTL: {ttl_seconds}s, checksum: {stored_checksum[:8] if stored_checksum else 'n/a'}...)"
                    )

                    return mod_data

                return None

        except sqlite3.Error as e:
            self.logger.warning(f"Failed to get mod data for {workshop_id}: {e}")
            return None
        except EXPECTED_ERRORS as e:
            self.logger.error(
                f"Unexpected error getting mod data for {workshop_id}: {e}"
            )
            return None

    def set_mod_data(
        self, workshop_id: str, data: dict[str, Any], ttl_seconds: int = 86400
    ) -> bool:
        """Set mod data for workshop ID with TTL and validation.

        Args:
            workshop_id: Workshop ID
            data: Mod data to store
            ttl_seconds: Time to live in seconds (default: 24 hours)

        Returns:
            True if successful, False otherwise

        """
        try:
            # Validate input data
            if not workshop_id:
                self.logger.error("Invalid workshop_id provided")
                return False

            if not data:
                self.logger.error("Mod data must be provided")
                return False

            if ttl_seconds <= 0:
                self.logger.error("TTL must be positive")
                return False

            # Add metadata for validation
            enhanced_data = {
                "workshop_id": workshop_id,
                "cached_at": time.time(),
                "cache_version": ModsCacheService.CACHE_VERSION,
                "ttl_seconds": ttl_seconds,
                "mod_data": data,
            }

            # Compress data
            compressed_data, original_size = ModsCacheService._compress_data(
                enhanced_data
            )

            # Calculate SHA-256 checksum of compressed data
            checksum = hashlib.sha256(compressed_data).hexdigest()

            # Calculate expiration time in Julian days (SQLite's julianday scale)
            # time.time() is Unix timestamp (seconds since 1970-01-01)
            # Julian day is days since 4713-01-01 BC
            # Conversion: (unix_ts / 86400) + 2440587.5
            expires_at = (time.time() + ttl_seconds) / 86400.0 + 2440587.5

            with self.connection() as conn:
                # Insert or replace mod data, including checksum
                conn.execute(
                    """
                    INSERT OR REPLACE INTO mods
                    (workshop_id, data_compressed, original_size, expires_at, created_at, accessed_at, data_checksum)
                    VALUES (?, ?, ?, ?, julianday('now'), julianday('now'), ?)
                """,
                    (workshop_id, compressed_data, original_size, expires_at, checksum),
                )
                conn.commit()

                self.logger.trace(
                    f"\U0001f4e6 Cached mod {workshop_id} with TTL {ttl_seconds}s and checksum {checksum[:8]}..."
                )
                return True

        except sqlite3.Error as e:
            self.logger.error(f"Failed to set mod data for {workshop_id}: {e}")
            return False
        except EXPECTED_ERRORS as e:
            self.logger.error(
                f"Unexpected error setting mod data for {workshop_id}: {e}"
            )
            return False

    def delete_mod_data(self, workshop_id: str) -> bool:
        """Delete the cached data of a single mod.

        Args:
            workshop_id: Workshop ID whose cached data must be removed.

        Returns:
            True if the entry was deleted (or was already absent), False on
            error.

        """
        if not workshop_id:
            self.logger.error("Invalid workshop_id provided")
            return False

        try:
            with self.connection() as conn:
                conn.execute("DELETE FROM mods WHERE workshop_id = ?", (workshop_id,))
                conn.commit()
            self.logger.trace(f"\U0001f5d1 Removed cached mod {workshop_id}")
            return True

        except sqlite3.Error as e:
            self.logger.error(f"Failed to delete mod data for {workshop_id}: {e}")
            return False
        except EXPECTED_ERRORS as e:
            self.logger.error(
                f"Unexpected error deleting mod data for {workshop_id}: {e}"
            )
            return False

    def cleanup_expired_entries(self) -> int:
        """Clean up expired cache entries.

        Returns:
            Number of entries cleaned up

        """
        try:
            with self.connection() as conn:
                cursor = conn.execute("""
                    DELETE FROM mods
                    WHERE expires_at <= julianday('now')
                """)
                deleted_count = cursor.rowcount
                conn.commit()

                if deleted_count > 0:
                    self.logger.info(
                        f"\U0001f9f9 Cleaned up {deleted_count} expired cache entries"
                    )

                return cast(int, deleted_count)

        except sqlite3.Error as e:
            self.logger.error(f"Failed to cleanup expired entries: {e}")
            return 0

    def get_cache_stats(self) -> dict[str, Any]:
        """Get cache statistics.

        Returns:
            Dictionary with cache statistics

        """
        try:
            with self.connection() as conn:
                # Total entries
                cursor = conn.execute("SELECT COUNT(*) FROM mods")
                total_entries = cursor.fetchone()[0]

                # Expired entries
                cursor = conn.execute(
                    "SELECT COUNT(*) FROM mods WHERE expires_at <= julianday('now')"
                )
                expired_entries = cursor.fetchone()[0]

                # Valid entries
                valid_entries = total_entries - expired_entries

                # Total original size (sum of uncompressed data sizes)
                cursor = conn.execute("SELECT SUM(original_size) FROM mods")
                total_original_size = cursor.fetchone()[0] or 0

                # Total compressed size (sum of BLOB lengths)
                cursor = conn.execute("SELECT SUM(LENGTH(data_compressed)) FROM mods")
                total_compressed_size = cursor.fetchone()[0] or 0

                # Compression ratio
                if total_original_size > 0:
                    compression_ratio_percent = (
                        total_compressed_size / total_original_size
                    ) * 100
                else:
                    compression_ratio_percent = 0.0

                # Database file size
                row = conn.execute("PRAGMA database_list").fetchone()
                db_path = (
                    Path(row[2]) if row and len(row) >= 3 and row[2] else self.db_path
                )
                database_size_bytes = db_path.stat().st_size if db_path.exists() else 0

                # Oldest and newest entries
                cursor = conn.execute(
                    "SELECT MIN(created_at), MAX(created_at) FROM mods"
                )
                oldest, newest = cursor.fetchone()

                def _julian_to_timestamp(
                    julian_date: float | None,
                ) -> float | None:
                    if julian_date:
                        return (julian_date - 2440587.5) * 86400.0
                    return None

                return {
                    "total_entries": total_entries,
                    "valid_entries": valid_entries,
                    "expired_entries": expired_entries,
                    "total_original_size": total_original_size,
                    "total_compressed_size": total_compressed_size,
                    "compression_ratio_percent": compression_ratio_percent,
                    "database_size_bytes": database_size_bytes,
                    "oldest_entry": _julian_to_timestamp(oldest),
                    "newest_entry": _julian_to_timestamp(newest),
                    "process_rss_bytes": get_process_rss_bytes(),
                }

        except sqlite3.Error as e:
            self.logger.error(f"Failed to get cache stats: {e}")
            return {}

    def set_mods_batch(
        self, mods_data: dict[str, dict[str, Any]], ttl_seconds: int = 86400
    ) -> dict[str, Any]:
        """Set multiple mod data entries in batch.

        Args:
            mods_data: Dictionary of workshop IDs to mod data (raw mod data)
            ttl_seconds: Time to live in seconds (default: 24 hours)

        Returns:
            Statistics about the operation

        """
        stats = {"total": len(mods_data), "stored": 0, "errors": 0, "duration": 0.0}

        if not mods_data:
            return stats

        start_time = time.time()

        try:
            with self.transaction() as conn:
                # Prepare batch insert data
                batch_data = []
                expires_at = (
                    time.time() + ttl_seconds
                ) / 86400.0 + 2440587.5  # Convert to Julian day

                for workshop_id, mod_data in mods_data.items():
                    try:
                        # Wrap mod data in enhanced structure (same as set_mod_data)
                        enhanced_data = {
                            "workshop_id": workshop_id,
                            "cached_at": time.time(),
                            "cache_version": ModsCacheService.CACHE_VERSION,
                            "ttl_seconds": ttl_seconds,
                            "mod_data": mod_data,
                        }
                        compressed_data, original_size = (
                            ModsCacheService._compress_data(enhanced_data)
                        )
                        # Calculate checksum for this compressed data
                        checksum = hashlib.sha256(compressed_data).hexdigest()
                        batch_data.append(
                            (
                                workshop_id,
                                compressed_data,
                                original_size,
                                expires_at,
                                checksum,
                            )
                        )
                    except (OSError, ValueError, TypeError):
                        stats["errors"] += 1

                # Insert batch
                conn.executemany(
                    """
                    INSERT OR REPLACE INTO mods
                    (workshop_id, data_compressed, original_size, expires_at, created_at, accessed_at, data_checksum)
                    VALUES (?, ?, ?, ?, julianday('now'), julianday('now'), ?)
                """,
                    batch_data,
                )

                stats["stored"] = len(batch_data)

        except sqlite3.Error as e:
            self.logger.warning(f"Batch insert failed: {e}")
            stats["errors"] = len(mods_data)

        stats["duration"] = time.time() - start_time
        return stats

    def clear_cache(self) -> bool:
        """Clear all entries from cache.

        Returns:
            True if successful, False otherwise

        """
        try:
            # Delete all entries in a transaction
            with self.transaction() as conn:
                conn.execute("DELETE FROM mods")

            # Then vacuum outside the transaction to reclaim space
            try:
                with self.connection() as conn:
                    conn.execute("VACUUM")
            except sqlite3.Error as e:
                self.logger.debug(f"VACUUM failed (non-critical): {e}")

            self.logger.info("Mods cache cleared")
            return True

        except sqlite3.Error as e:
            self.logger.warning(f"Failed to clear cache: {e}")
            return False

    def export_to_json(self, output_path: Path) -> bool:
        """Export cache data to JSON file.

        Args:
            output_path: Path for output JSON file

        Returns:
            True if successful, False otherwise

        """
        import json

        try:
            with self.connection() as conn:
                cursor = conn.execute("""
                    SELECT workshop_id, data_compressed, original_size, expires_at
                    FROM mods
                    ORDER BY workshop_id
                """)

                data = {}
                for row in cursor.fetchall():
                    workshop_id, compressed_data, original_size, expires_at = row

                    try:
                        decompressed = ModsCacheService._decompress_data(
                            compressed_data, original_size
                        )

                        # Extract raw mod data from enhanced structure
                        if (
                            isinstance(decompressed, dict)
                            and "mod_data" in decompressed
                        ):
                            mod_data = decompressed["mod_data"]
                        else:
                            # Legacy format: decompressed is the raw mod data itself
                            mod_data = decompressed

                        data[workshop_id] = {
                            "value": mod_data,
                            "expires_at": expires_at,
                        }
                    except (OSError, ValueError, TypeError, gzip.BadGzipFile) as e:
                        self.logger.warning(f"Failed to decompress {workshop_id}: {e}")

                with open(output_path, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=2, sort_keys=True)

                self.logger.info(f"Exported {len(data)} entries to {output_path}")
                return True

        except (OSError, ValueError, TypeError) as e:
            self.logger.error(f"Export failed: {e}")
            return False

    def invalidate_cache(self, domain: str | None = None) -> bool:
        """Invalidate cache entries for a specific domain or all domains.

        Args:
            domain: Domain to invalidate (e.g., "mod_cache", "mods").
                   If None, invalidates all mod cache entries.

        Returns:
            True if successful, False otherwise

        """
        try:
            if domain is None or domain in ["mod_cache", "mods", "all"]:
                # Clear all mod cache entries; propagate the clear result
                # so callers do not report success on a failed clear.
                cleared = self.clear_cache()
                if cleared:
                    self.logger.info(f"Invalidated mod cache (domain: {domain})")
                return cleared
            else:
                # For other domains, just log and return True
                # This method is called generically, so we handle gracefully
                self.logger.debug(
                    f"Cache invalidation requested for domain '{domain}' - no action needed for mods cache"
                )
                return True
        except (OSError, ValueError, TypeError) as e:
            self.logger.error(f"Failed to invalidate cache for domain '{domain}': {e}")
            return False
