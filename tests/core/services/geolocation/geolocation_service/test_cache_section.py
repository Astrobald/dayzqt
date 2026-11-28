"""Edge-case tests for GeoCache cache_section."""

import sqlite3
import time
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from core.services.geolocation.geolocation_service.cache_section import GeoCache
from core.services.geolocation.geolocation_service.helpers import CACHE_TTL_SECONDS
from core.services.geolocation.geolocation_service.main import GeolocationService


@pytest.fixture
def geo_cache(tmp_path: Path) -> Any:
    """Provides a GeoCache backed by a temporary SQLite database."""
    cache = GeoCache(tmp_path, cache_ttl=3600)
    yield cache
    cache.cleanup()


class TestGetCacheTtlFromConfig:
    """Tests for _get_cache_ttl_from_config."""

    def test_with_preferences_returns_config_value(self) -> None:
        """Preferences controller set returns its value."""
        prefs = MagicMock()
        prefs.get.return_value = 7200
        original = GeolocationService._preferences_controller
        GeolocationService._preferences_controller = prefs
        try:
            assert GeoCache._get_cache_ttl_from_config() == 7200
        finally:
            GeolocationService._preferences_controller = original

    def test_with_none_preferences_returns_default(self) -> None:
        """No preferences controller uses DefaultConfig."""
        original = GeolocationService._preferences_controller
        GeolocationService._preferences_controller = None
        try:
            result = GeoCache._get_cache_ttl_from_config()
            assert result > 0
        finally:
            GeolocationService._preferences_controller = original

    def test_exception_returns_cache_ttl(self) -> None:
        """Exception during preferences access returns CACHE_TTL_SECONDS."""
        prefs = MagicMock()
        prefs.get.side_effect = AttributeError("fail")
        original = GeolocationService._preferences_controller
        GeolocationService._preferences_controller = prefs
        try:
            assert GeoCache._get_cache_ttl_from_config() == CACHE_TTL_SECONDS
        finally:
            GeolocationService._preferences_controller = original


class TestInitDb:
    """Tests for _init_db edge cases."""

    def test_already_initialized_is_noop(self, geo_cache: GeoCache) -> None:
        """Calling _init_db again when already initialized does nothing."""
        geo_cache._init_db()  # Should return immediately

    def test_migration_adds_timestamp_column(self, tmp_path: Path) -> None:
        """Old schema without timestamp column is migrated."""
        db_path = tmp_path / "geo_cache.db"
        conn = sqlite3.connect(str(db_path))
        conn.execute("""
            CREATE TABLE geo_cache (
                ip TEXT PRIMARY KEY,
                country TEXT NOT NULL
            )
            """)
        conn.execute("INSERT INTO geo_cache (ip, country) VALUES ('1.2.3.4', 'FR')")
        conn.commit()
        conn.close()

        cache = GeoCache(tmp_path, cache_ttl=3600)
        assert cache._conn is not None
        with cache._conn as conn:
            columns = [
                row[1]
                for row in conn.execute("PRAGMA table_info(geo_cache)").fetchall()
            ]
            assert "timestamp" in columns
        cache.cleanup()

    def test_migration_other_error_logged(self, tmp_path: Path) -> None:
        """Non-'duplicate column' migration errors are logged at debug."""
        mock_conn = MagicMock()

        def mock_execute(sql: str, *args: Any) -> MagicMock:
            if "ALTER TABLE" in sql and "ADD COLUMN timestamp" in sql:
                raise sqlite3.OperationalError("no such table: geo_cache")
            return MagicMock()

        mock_conn.execute.side_effect = mock_execute

        with patch(
            "core.services.geolocation.geolocation_service.cache_section.sqlite3.connect",
            return_value=mock_conn,
        ):
            cache = GeoCache(tmp_path, cache_ttl=3600)

        cache.cleanup()


class TestGetCountry:
    """Tests for GeoCache.get_country edge cases."""

    def test_get_country_sqlite_error_returns_none(self, geo_cache: GeoCache) -> None:
        """sqlite3.Error during lookup returns None."""
        mock_conn = MagicMock()
        mock_conn.execute.side_effect = sqlite3.Error("read fail")
        geo_cache._conn = mock_conn
        assert geo_cache.get_country("1.2.3.4") is None
        # Restore real conn for fixture cleanup
        geo_cache._conn = None
        geo_cache._initialized = False

    def test_get_country_not_initialized_returns_none(self, tmp_path: Path) -> None:
        """Not initialized: warning logged, None returned."""
        cache = GeoCache(tmp_path, cache_ttl=3600)
        cache._initialized = False
        cache._conn = None
        assert cache.get_country("1.2.3.4") is None
        cache._initialized = True
        cache.cleanup()

    def test_get_country_no_result_returns_none(self, geo_cache: GeoCache) -> None:
        """IP not in cache returns None."""
        assert geo_cache.get_country("9.9.9.9") is None

    def test_get_country_expired_returns_none_and_removes(
        self, geo_cache: GeoCache
    ) -> None:
        """Expired entry returns None and is deleted."""
        geo_cache.set_country("5.5.5.5", "DE")
        assert geo_cache._conn is not None
        with geo_cache._conn as conn:
            conn.execute(
                "UPDATE geo_cache SET timestamp = ?",
                (time.time() - 999_999,),
            )
            conn.commit()
        assert geo_cache.get_country("5.5.5.5") is None
        assert geo_cache.get_country("5.5.5.5") is None  # Already removed


class TestSetCountry:
    """Tests for GeoCache.set_country edge cases."""

    def test_set_country_sqlite_error(self, geo_cache: GeoCache) -> None:
        """sqlite3.Error during store is logged."""
        mock_conn = MagicMock()
        mock_conn.execute.side_effect = sqlite3.Error("write fail")
        geo_cache._conn = mock_conn
        geo_cache.set_country("1.2.3.4", "FR")
        # Restore real conn for fixture cleanup
        geo_cache._conn = None
        geo_cache._initialized = False

    def test_set_country_not_initialized(self, tmp_path: Path) -> None:
        """Not initialized: warning logged, no crash."""
        cache = GeoCache(tmp_path, cache_ttl=3600)
        cache._initialized = False
        cache._conn = None
        cache.set_country("1.2.3.4", "FR")
        cache._initialized = True
        cache.cleanup()


class TestGetStats:
    """Tests for GeoCache.get_stats edge cases."""

    def test_get_stats_not_initialized(self, tmp_path: Path) -> None:
        """Not initialized returns error dict."""
        cache = GeoCache(tmp_path, cache_ttl=3600)
        cache._initialized = False
        cache._conn = None
        stats = cache.get_stats()
        assert stats == {"error": "Cache not initialized"}
        cache._initialized = True
        cache.cleanup()

    def test_get_stats_with_entries(self, geo_cache: GeoCache) -> None:
        """Stats reflect stored entries."""
        geo_cache.set_country("1.2.3.4", "FR")
        stats = geo_cache.get_stats()
        assert stats["total_entries"] == 1
        assert stats["expired_entries"] == 0
        assert stats["valid_entries"] == 1
        assert stats["top_countries"] == {"FR": 1}
        assert stats["database_size"] > 0
        assert stats["ttl_days"] == pytest.approx(3600 / (24 * 60 * 60))


class TestClear:
    """Tests for GeoCache.clear edge cases."""

    def test_clear_not_initialized(self, tmp_path: Path) -> None:
        """Not initialized: no crash."""
        cache = GeoCache(tmp_path, cache_ttl=3600)
        cache._initialized = False
        cache._conn = None
        cache.clear()
        cache._initialized = True
        cache.cleanup()

    def test_clear_removes_all_entries(self, geo_cache: GeoCache) -> None:
        """Clearing removes all cached entries."""
        geo_cache.set_country("1.2.3.4", "FR")
        geo_cache.set_country("5.5.5.5", "DE")
        geo_cache.clear()
        stats = geo_cache.get_stats()
        assert stats["total_entries"] == 0


class TestCleanupErrors:
    """Tests for error handling in GeoCache methods."""

    def test_cleanup_sqlite_error_handled(self, geo_cache: GeoCache) -> None:
        """sqlite3.Error during cleanup is logged and does not raise."""
        mock_conn = MagicMock()
        mock_conn.execute.side_effect = sqlite3.Error("close fail")
        geo_cache._conn = mock_conn
        geo_cache.cleanup()
        # No exception raised
        assert geo_cache._conn is None
        assert geo_cache._initialized is False


class TestCloseSqliteConnection:
    """Cover the module-level _close_sqlite_connection helper."""

    def test_normal_close_logs_debug(self) -> None:
        from core.services.geolocation.geolocation_service import (
            cache_section,
        )

        conn = MagicMock()
        log = MagicMock()
        cache_section._close_sqlite_connection(conn, "/tmp/x.db", log)
        conn.execute.assert_called_once_with("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.close.assert_called_once()
        log.debug.assert_called_once()

    def test_checkpoint_and_close_errors_suppressed(self) -> None:
        from core.services.geolocation.geolocation_service import (
            cache_section,
        )

        conn = MagicMock()
        conn.execute.side_effect = sqlite3.Error("busy")
        conn.close.side_effect = RuntimeError("already closed")
        log = MagicMock()
        log.debug.side_effect = RuntimeError("log fail")
        # Must not raise despite every step failing.
        cache_section._close_sqlite_connection(conn, "/tmp/x.db", log)

    def test_no_logger_is_safe(self) -> None:
        from core.services.geolocation.geolocation_service import (
            cache_section,
        )

        conn = MagicMock()
        cache_section._close_sqlite_connection(conn, "/tmp/x.db", None)
        conn.close.assert_called_once()


class TestDel:
    """Cover GeoCache.__del__ shutdown-safe finalizer."""

    def test_del_with_connection_closes_it(self, geo_cache: GeoCache) -> None:
        assert geo_cache._conn is not None
        geo_cache.__del__()
        assert geo_cache._conn is None
        assert geo_cache._initialized is False
        # Second call hits the conn-None early return.
        geo_cache.__del__()

    def test_del_lock_acquire_failure_still_closes(self, tmp_path: Path) -> None:
        cache = GeoCache(tmp_path, cache_ttl=3600)
        lock = MagicMock()
        lock.acquire.side_effect = RuntimeError("lock")
        cache._lock = lock
        cache.__del__()  # must not raise
        assert cache._conn is None

    def test_del_outer_exception_suppressed(self, tmp_path: Path) -> None:
        cache = GeoCache(tmp_path, cache_ttl=3600)
        lock = MagicMock()
        lock.acquire.side_effect = ValueError("boom")
        cache._lock = lock
        cache.__del__()  # outer except swallows it

    def test_close_helper_outer_exception_suppressed(self) -> None:
        from core.services.geolocation.geolocation_service import (
            cache_section,
        )

        conn = MagicMock()
        # Non-sqlite3 error escapes the inner suppress and hits the
        # outer except Exception: pass.
        conn.execute.side_effect = ValueError("not sqlite")
        cache_section._close_sqlite_connection(conn, "/tmp/x.db", None)

    def test_del_lock_release_error_suppressed(self, tmp_path: Path) -> None:
        cache = GeoCache(tmp_path, cache_ttl=3600)
        lock = MagicMock()
        lock.release.side_effect = RuntimeError("release fail")
        cache._lock = lock
        cache.__del__()  # must not raise
        assert cache._conn is None
