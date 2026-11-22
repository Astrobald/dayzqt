"""Cache section for GeolocationService.

This module owns the SQLite-based geolocation cache with WAL mode and TTL support.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.safe_logging import get_safe_logger

from .helpers import CACHE_TTL_SECONDS

logger = get_safe_logger(__name__)


def _close_sqlite_connection(conn: Any, db_path: Any, log: Any = None) -> None:
    """Close a SQLite connection outside ``GeoCache.__del__``.

    Extracted as a module-level function so it stays callable during
    interpreter shutdown, when bound methods and module globals of the
    owning instance may already be torn down. All errors are suppressed
    because finalizers must never raise.

    Args:
        conn: SQLite connection to checkpoint and close.
        db_path: Database path used for debug logging.
        log: Optional logger-like object with ``debug``/``warning``.

    """
    import contextlib
    import sqlite3 as _sqlite3

    try:
        with contextlib.suppress(_sqlite3.Error):
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        with contextlib.suppress(Exception):
            conn.close()
        if log is not None:
            with contextlib.suppress(Exception):
                log.debug(f"GeoCache database closed cleanly: {db_path}")
    except Exception:
        pass


class GeoCache:
    """SQLite-based geolocation cache with WAL mode and TTL support."""

    __slots__ = ("_cache_ttl", "_conn", "_db_path", "_initialized", "_lock")

    def __init__(self, cache_dir: Path, cache_ttl: int = CACHE_TTL_SECONDS) -> None:
        """Initialize the geo cache."""
        self._db_path = cache_dir / "geo_cache.db"
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.RLock()
        self._initialized = False
        self._cache_ttl: int = cache_ttl
        self._init_db()

    @staticmethod
    def _get_cache_ttl_from_config() -> int:
        """Read the geo cache TTL from user preferences."""
        try:
            from core.services.geolocation.geolocation_service.main import (
                GeolocationService,
            )

            preferences = GeolocationService._preferences_controller
            if preferences is None:
                logger.debug(
                    "preferences_controller not set for geolocation TTL, "
                    "using default cache TTL"
                )
            from core.config.default_config import DefaultConfig

            default_ttl = DefaultConfig.CACHE_CONFIG.get(
                "geo_cache_ttl", CACHE_TTL_SECONDS
            )
            return (
                int(preferences.get("geo_cache_ttl", default_ttl))
                if preferences
                else default_ttl
            )
        except EXPECTED_ERRORS:
            return CACHE_TTL_SECONDS

    def _init_db(self) -> None:
        """Initialize the SQLite database with WAL mode."""
        if self._initialized:
            return

        self._db_path.parent.mkdir(parents=True, exist_ok=True)

        conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS geo_cache (
                ip TEXT PRIMARY KEY,
                country TEXT NOT NULL,
                timestamp REAL NOT NULL
            )
            """)

        try:
            conn.execute("ALTER TABLE geo_cache ADD COLUMN timestamp REAL")
            conn.execute("UPDATE geo_cache SET timestamp = ?", (time.time(),))
            logger.info("Migrated geo_cache table: added timestamp column")
        except sqlite3.OperationalError as e:
            if "duplicate column name" not in str(e).lower():
                logger.debug(f"Migration check: {e}")

        conn.commit()
        self._conn = conn
        self._initialized = True
        logger.debug(f"GeoCache initialized at {self._db_path}")

    def get_country(self, ip: str) -> str | None:
        """Get country from cache."""
        if not self._initialized or self._conn is None:
            logger.warning(f"Cache not initialized, cannot lookup IP: {ip}")
            return None

        with self._lock:
            try:
                current_time = time.time()
                result = self._conn.execute(
                    "SELECT country, timestamp FROM geo_cache WHERE ip = ?", (ip,)
                ).fetchone()

                if result:
                    country: str = result[0]
                    timestamp: float = result[1]
                    if current_time - timestamp > self._cache_ttl:
                        self._conn.execute("DELETE FROM geo_cache WHERE ip = ?", (ip,))
                        self._conn.commit()
                        logger.trace(f"Expired cache entry removed for IP: {ip}")
                        return None
                    return country
                return None
            except sqlite3.Error as e:
                logger.error(f"Database error during cache lookup for IP {ip}: {e}")
                return None

    def set_country(self, ip: str, country: str) -> None:
        """Store country in cache with timestamp."""
        if not self._initialized or self._conn is None:
            logger.warning(f"Cache not initialized, cannot store country for IP: {ip}")
            return

        with self._lock:
            try:
                current_time = time.time()
                self._conn.execute(
                    "INSERT OR REPLACE INTO geo_cache (ip, country, timestamp) VALUES (?, ?, ?)",
                    (ip, country, current_time),
                )
                self._conn.commit()
            except sqlite3.Error as e:
                logger.error(f"Database error during cache store for IP {ip}: {e}")

    def get_stats(self) -> dict[str, Any]:
        """Get cache statistics."""
        if not self._initialized or self._conn is None:
            return {"error": "Cache not initialized"}

        with self._lock:
            current_time = time.time()
            expired_threshold = current_time - self._cache_ttl

            total = self._conn.execute("SELECT COUNT(*) FROM geo_cache").fetchone()[0]
            expired = self._conn.execute(
                "SELECT COUNT(*) FROM geo_cache WHERE timestamp < ?",
                (expired_threshold,),
            ).fetchone()[0]
            countries = self._conn.execute(
                "SELECT country, COUNT(*) as count FROM geo_cache GROUP BY country ORDER BY count DESC LIMIT 10"
            ).fetchall()

            return {
                "total_entries": total,
                "expired_entries": expired,
                "valid_entries": total - expired,
                "top_countries": dict(countries),
                "database_size": (
                    self._db_path.stat().st_size if self._db_path.exists() else 0
                ),
                "ttl_days": self._cache_ttl / (24 * 60 * 60),
            }

    def clear(self) -> None:
        """Clear all cached entries."""
        if not self._initialized or self._conn is None:
            return

        with self._lock:
            self._conn.execute("DELETE FROM geo_cache")
            self._conn.commit()
            logger.debug("All cache entries cleared")

    def cleanup(self) -> None:
        """Clean up database connection."""
        with self._lock:
            if self._conn:
                try:
                    self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                    self._conn.close()
                    logger.debug(f"GeoCache database closed cleanly: {self._db_path}")
                except sqlite3.Error as e:
                    logger.warning(f"Error during GeoCache cleanup: {e}")
                finally:
                    self._conn = None
                    self._initialized = False

    def __del__(self) -> None:
        """Close the SQLite connection when garbage-collected.

        The connection is persistent (WAL mode), so without this the
        interpreter emits ``ResourceWarning: unclosed database`` when the
        owning ``GeolocationService`` singleton is collected — e.g. in
        tests that construct the singleton via a settings page and never
        call ``clear_cache``/``cleanup``. Finalizers must never raise, so
        all errors are suppressed (also covers interpreter shutdown,
        where module globals may already be ``None``).
        """
        try:
            conn = self._conn
            if conn is None:
                return
            try:
                acquired = self._lock.acquire(blocking=False)
            except (AttributeError, RuntimeError):
                acquired = False
            try:
                _close_sqlite_connection(
                    conn, getattr(self, "_db_path", "?"), globals().get("logger")
                )
            finally:
                try:
                    self._conn = None
                    self._initialized = False
                except AttributeError:
                    pass
                if acquired:
                    try:  # noqa: SIM105 - contextlib unusable at shutdown
                        self._lock.release()
                    except (AttributeError, RuntimeError):
                        pass
        except Exception:
            pass
