"""Base SQLite Service - Centralized best practices for SQLite operations.

This module provides a base class that encapsulates all SQLite best practices
to prevent "unable to open database file" errors and ensure thread-safe operations.

All cache services should inherit from this base class to ensure consistent
and safe database access patterns.
"""

import sqlite3
import threading
from abc import ABC, abstractmethod
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any, TypeVar

from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.safe_logging import get_safe_logger

T = TypeVar("T")

# Tables whose row counts are reported by get_stats(). Only data tables of
# the cache domain belong here: schema_version is bookkeeping, and the
# geolocation cache lives in its own database (not a BaseSQLiteService).
VALID_TABLE_NAMES = frozenset(
    [
        "servers",
        "mods",
    ]
)


class BaseSQLiteService[T](ABC):
    """Base class for SQLite-based services with built-in best practices.

    Provides thread-safe operations with RLock, proper connection management
    with context managers, SQLite optimizations (WAL mode, cache size, etc.),
    robust error handling, connection timeout management, and database
    integrity checks.

    Attributes:
        db_path: Path to SQLite database file.
        timeout: Connection timeout in seconds.
        logger: Logger instance for this service.
        _lock: Reentrant lock for thread safety.

    Constants:
        DEFAULT_TIMEOUT: Default connection timeout in seconds (30.0).
        DEFAULT_CACHE_SIZE: Default PRAGMA cache_size (10000).
        DEFAULT_BUSY_TIMEOUT: Default PRAGMA busy_timeout in milliseconds (5000).

    """

    # SQLite configuration constants
    DEFAULT_TIMEOUT = 30.0  # Connection timeout in seconds
    DEFAULT_CACHE_SIZE = 10000  # PRAGMA cache_size
    DEFAULT_BUSY_TIMEOUT = 5000  # PRAGMA busy_timeout in milliseconds

    def __init__(self, db_path: Path, timeout: float | None = None):
        """Initialize base SQLite service.

        Args:
            db_path: Path to SQLite database file
            timeout: Connection timeout in seconds (default: 30.0)

        """
        self.db_path = db_path
        self.timeout = timeout or self.DEFAULT_TIMEOUT
        self.logger = get_safe_logger(self.__class__.__name__)
        self._lock = threading.RLock()  # Reentrant lock for thread safety

        # Ensure parent directory exists
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        # Initialize database
        self._initialize_database()

    def _initialize_database(self) -> None:
        """Initialize database with proper schema and optimizations."""
        # Clean up any orphaned WAL/SHM files from previous sessions
        self._cleanup_orphaned_wal_files()

        with self.connection() as conn:
            # Apply SQLite optimizations
            self._apply_pragmas(conn)

            # Create tables (implemented by subclasses)
            self._create_tables(conn)

            # Verify integrity
            self._verify_integrity(conn)

            self.logger.debug(f"Database initialized: {self.db_path}")

    def _apply_pragmas(self, conn: sqlite3.Connection) -> None:
        """Apply SQLite PRAGMA optimizations.

        These settings improve performance and concurrency:
        - WAL mode: Allows concurrent reads and writes
        - NORMAL sync: Good balance of safety and performance
        - Cache size: Reduces disk I/O
        - Temp store: Uses memory for temporary tables
        - Busy timeout: Waits instead of raising "database is locked"
        """
        try:
            # WAL mode: Write-Ahead Logging for better concurrency
            conn.execute("PRAGMA journal_mode=WAL")

            # NORMAL sync: Good balance (FULL is safer but slower)
            conn.execute("PRAGMA synchronous=NORMAL")

            # Cache size: Negative value = KB, Positive = pages
            conn.execute(f"PRAGMA cache_size={self.DEFAULT_CACHE_SIZE}")

            # Store temporary tables in memory
            conn.execute("PRAGMA temp_store=memory")

            # Busy timeout: Wait up to X ms before raising "database is locked"
            conn.execute(f"PRAGMA busy_timeout={self.DEFAULT_BUSY_TIMEOUT}")

            # Optimize for faster reads
            conn.execute("PRAGMA read_uncommitted=0")

            self.logger.debug("SQLite PRAGMAs applied successfully")

        except sqlite3.Error as e:
            self.logger.warning(f"Failed to apply some PRAGMAs: {e}")

    def _verify_integrity(self, conn: sqlite3.Connection) -> None:
        """Verify database integrity and log warnings if issues found."""
        try:
            result = conn.execute("PRAGMA integrity_check").fetchone()
            if result and result[0] != "ok":
                self.logger.warning(
                    f"Database integrity check failed: {result[0]}. "
                    f"Consider running VACUUM or recreating the database."
                )
        except sqlite3.Error as e:
            self.logger.warning(f"Could not verify database integrity: {e}")

    @abstractmethod
    def _create_tables(self, conn: sqlite3.Connection) -> None:
        """Create database tables. Must be implemented by subclasses.

        Args:
            conn: SQLite connection

        """

    @contextmanager
    def connection(self) -> Any:
        """Context manager for safe database connections.

        Ensures thread-safe access via RLock, proper connection cleanup,
        timeout protection, and error handling.

        Yields:
            sqlite3.Connection: Database connection.

        """
        with self._lock:
            conn = None
            try:
                conn = sqlite3.connect(
                    self.db_path,
                    timeout=self.timeout,
                    check_same_thread=False,  # Allow cross-thread usage with lock
                )
                conn.row_factory = sqlite3.Row  # Enable dict-like access
                yield conn
            except sqlite3.OperationalError as e:
                if "database is locked" in str(e):
                    self.logger.warning(
                        f"Database locked, consider increasing busy_timeout. "
                        f"Current: {self.DEFAULT_BUSY_TIMEOUT}ms"
                    )
                raise
            except sqlite3.Error as e:
                self.logger.error(f"Database error: {e}")
                raise
            finally:
                if conn:
                    with suppress(sqlite3.Error):
                        conn.close()

    @contextmanager
    def transaction(self) -> Any:
        """Context manager for database transactions.

        Automatically commits on success, rolls back on error.

        Yields:
            sqlite3.Connection: Database connection within transaction.

        """
        with self.connection() as conn:
            try:
                yield conn
                conn.commit()
            except (sqlite3.Error, OSError, RuntimeError):
                conn.rollback()
                raise

    def execute_query(
        self,
        query: str,
        params: tuple[Any, ...] = (),
        fetch_one: bool = False,
        fetch_all: bool = False,
    ) -> Any:
        """Execute a SELECT query with automatic connection management.

        Args:
            query: SQL SELECT query
            params: Query parameters
            fetch_one: Return single row
            fetch_all: Return all rows

        Returns:
            Query result or None

        """
        with self.connection() as conn:
            cursor = conn.execute(query, params)
            if fetch_one:
                return cursor.fetchone()
            elif fetch_all:
                return cursor.fetchall()
            return None

    def execute_update(
        self,
        query: str,
        params: tuple[Any, ...] = (),
    ) -> int:
        """Execute an INSERT/UPDATE/DELETE query with automatic commit.

        Args:
            query: SQL INSERT/UPDATE/DELETE query
            params: Query parameters

        Returns:
            Number of affected rows

        """
        with self.transaction() as conn:
            cursor = conn.execute(query, params)
            return int(cursor.rowcount)

    def execute_batch(
        self,
        query: str,
        params_list: list[tuple[Any, ...]],
    ) -> int:
        """Execute a batch of queries efficiently.

        Args:
            query: SQL query to execute
            params_list: List of parameter tuples

        Returns:
            Number of affected rows

        """
        with self.transaction() as conn:
            cursor = conn.executemany(query, params_list)
            return int(cursor.rowcount)

    def vacuum(self) -> bool:
        """Optimize database by reclaiming space.

        Returns:
            True if successful

        """
        try:
            with self.connection() as conn:
                conn.execute("VACUUM")
            self.logger.info(f"Database vacuumed: {self.db_path}")
            return True
        except sqlite3.Error as e:
            self.logger.error(f"Vacuum failed: {e}")
            return False

    def get_stats(self) -> dict[str, Any]:
        """Get database statistics.

        Returns:
            Dictionary with database stats

        """
        try:
            with self.connection() as conn:
                # Get database file size
                db_size = self.db_path.stat().st_size if self.db_path.exists() else 0

                # Get table list
                tables = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()

                table_counts = {}
                for (table_name,) in tables:
                    if table_name in VALID_TABLE_NAMES:
                        cursor = conn.execute(f"SELECT COUNT(*) FROM {table_name}")
                        count = cursor.fetchone()[0]
                        table_counts[table_name] = count

                return {
                    "database_path": str(self.db_path),
                    "database_size_bytes": db_size,
                    "database_size_mb": round(db_size / (1024 * 1024), 2),
                    "tables": table_counts,
                    "total_entries": sum(table_counts.values()),
                }
        except sqlite3.Error as e:
            self.logger.error(f"Failed to get stats: {e}")
            return {"error": str(e)}

    def check_health(self) -> bool:
        """Check if database is healthy and accessible.

        Returns:
            True if healthy

        """
        try:
            with self.connection() as conn:
                result = conn.execute("PRAGMA integrity_check").fetchone()
                return result is not None and result[0] == "ok"
        except sqlite3.Error:
            return False

    def close(self) -> None:
        """Clean up resources. Can be overridden by subclasses."""
        self.shutdown()

    def shutdown(self) -> None:
        """Perform a clean shutdown of the database.

        This ensures that the WAL files are merged and deleted if possible.
        """
        try:
            with self.connection() as conn:
                # Perform a checkpoint to merge WAL data into the main database
                # TRUNCATE also zero-fills and usually helps SQLite delete the files
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                self.logger.debug(f"Database checkpointed: {self.db_path}")
        except sqlite3.Error as e:
            self.logger.warning(f"Error during database shutdown checkpoint: {e}")
        except EXPECTED_ERRORS as e:
            self.logger.debug(f"Non-critical error during shutdown: {e}")

    def reset(self) -> None:
        """Delete the database files and recreate an empty schema.

        Used to wipe the cache while the service stays alive. Deleting the
        files externally would leave the service pointing at a schema-less
        database until restart, so the schema is rebuilt here under the lock.
        """
        with self._lock:
            for path in (
                self.db_path,
                Path(f"{self.db_path}-wal"),
                Path(f"{self.db_path}-shm"),
            ):
                with suppress(OSError):
                    path.unlink()
            self._initialize_database()
            self.logger.info(f"Database reset: {self.db_path}")

    def _cleanup_orphaned_wal_files(self) -> None:
        """Remove orphaned WAL/SHM files from previous sessions.

        These files can be left behind if the application crashes or is
        terminated abruptly without proper shutdown.
        """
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
