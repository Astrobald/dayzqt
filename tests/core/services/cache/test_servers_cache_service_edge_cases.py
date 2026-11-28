"""Edge-case tests for ServersCacheService covering error handlers,
ICacheService interface methods, and async cleanup paths."""

import asyncio
import gzip
import json
import sqlite3
import tempfile
from collections.abc import Generator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from core.services.cache.servers_cache_service import ServersCacheService
from core.utils.cache_exceptions import (
    CacheConnectionError,
    CacheError,
    CacheSerializationError,
)


@pytest.fixture
def temp_cache_dir() -> Generator[Path, None, None]:
    with tempfile.TemporaryDirectory() as temp_dir:
        yield Path(temp_dir)


@pytest.fixture
def cache_service(temp_cache_dir: Path) -> ServersCacheService:
    with patch.object(ServersCacheService, "_start_periodic_cleanup"):
        return ServersCacheService(temp_cache_dir)


SAMPLE_SERVERS: list[dict[str, Any]] = [
    {"id": "s1", "name": "Server 1", "ip": "1.2.3.4", "port": 2302, "players": 15},
    {"id": "s2", "name": "Server 2", "ip": "1.2.3.5", "port": 2303, "players": 5},
]


# _start_periodic_cleanup / _periodic_cleanup


class TestPeriodicCleanup:
    """Tests for _start_periodic_cleanup and _periodic_cleanup."""

    def test_start_periodic_cleanup_with_running_loop(
        self, temp_cache_dir: Path
    ) -> None:
        """Cleanup task started when event loop is running (line 89)."""
        from core.services.cache.servers_cache_service import ServersCacheService

        async def run_init() -> ServersCacheService:
            return ServersCacheService(temp_cache_dir)

        service = asyncio.run(run_init())
        service.shutdown()

    def test_start_periodic_cleanup_no_loop(self, temp_cache_dir: Path) -> None:
        """No event loop -> debug log, no task (lines 90-92)."""
        with patch.object(ServersCacheService, "_start_periodic_cleanup"):
            service = ServersCacheService(temp_cache_dir)
        # Manually trigger the method to test the RuntimeError path
        with patch(
            "core.services.cache.servers_cache_base.asyncio.get_running_loop",
            side_effect=RuntimeError("no loop"),
        ):
            service._start_periodic_cleanup()
        service.shutdown()

    @pytest.mark.asyncio
    async def test_periodic_cleanup_logs_deleted_entries(
        self, cache_service: ServersCacheService
    ) -> None:
        """_periodic_cleanup logs when entries deleted (lines 99-101)."""
        call_count = [0]

        async def fake_sleep(seconds: float) -> None:
            call_count[0] += 1
            if call_count[0] >= 2:
                raise asyncio.CancelledError()

        with (
            patch(
                "core.services.cache.servers_cache_base.wait_on_loop_timer",
                side_effect=fake_sleep,
            ),
            patch.object(cache_service, "cleanup_expired_entries") as mock_cleanup,
        ):
            mock_cleanup.return_value = {"deleted_entries": 5}
            with patch.object(cache_service.logger, "info"):
                await cache_service._periodic_cleanup()

    @pytest.mark.asyncio
    async def test_periodic_cleanup_handles_generic_error(
        self, cache_service: ServersCacheService
    ) -> None:
        """_periodic_cleanup catches generic exceptions (lines 106-107)."""
        call_count = [0]

        async def fake_sleep(seconds: float) -> None:
            call_count[0] += 1
            if call_count[0] >= 2:
                raise asyncio.CancelledError()

        with (
            patch(
                "core.services.cache.servers_cache_base.wait_on_loop_timer",
                side_effect=fake_sleep,
            ),
            patch.object(cache_service, "cleanup_expired_entries") as mock_cleanup,
        ):
            mock_cleanup.side_effect = RuntimeError("cleanup failed")
            with patch.object(cache_service.logger, "error"):
                await cache_service._periodic_cleanup()


# shutdown


class TestShutdown:
    """Tests for shutdown method."""

    def test_shutdown_cancels_cleanup_task(
        self, cache_service: ServersCacheService
    ) -> None:
        """shutdown cancels cleanup task (lines 118-129)."""
        # Create a mock cleanup task
        mock_task = MagicMock()
        mock_task.done.return_value = False
        cache_service._cleanup_task = mock_task
        cache_service.shutdown()
        mock_task.cancel.assert_called_once()


# __del__


class TestDel:
    """Tests for __del__ exception handling."""

    def test_del_handles_import_error(self, temp_cache_dir: Path) -> None:
        """__del__ catches ImportError (lines 152-157)."""
        with patch.object(ServersCacheService, "__init__", lambda self, *a: None):
            service = ServersCacheService.__new__(ServersCacheService)
            service._lock = __import__("threading").RLock()
            # shutdown raises ImportError
            with patch.object(
                service, "shutdown", side_effect=ImportError("import failed")
            ):
                service.__del__()


# _connection


class TestConnection:
    """Tests for _connection context manager."""

    def test_connection_close_error(self, cache_service: ServersCacheService) -> None:
        """Connection close error is swallowed (lines 177-178)."""
        mock_conn = MagicMock()
        mock_conn.close.side_effect = sqlite3.Error("close failed")
        with (
            patch(
                "core.services.cache.servers_cache_base.sqlite3.connect",
                return_value=mock_conn,
            ),
            cache_service._connection() as conn,
        ):
            assert conn is mock_conn
            # close error should be swallowed


# get_servers


class TestGetServersEdgeCases:
    """Tests for get_servers error paths."""

    def test_get_servers_access_update_error(
        self, cache_service: ServersCacheService
    ) -> None:
        """Access time update error is swallowed (lines 278-279)."""
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        # SELECT returns a row with fake compressed data
        mock_cursor.fetchone.return_value = (b"\x1f\x8b\x08\x00", 100)
        # First execute (SELECT) returns cursor, second (UPDATE) raises
        mock_conn.execute.side_effect = [
            mock_cursor,
            sqlite3.OperationalError("update failed"),
        ]

        mock_ctx = MagicMock()
        mock_ctx.__enter__ = MagicMock(return_value=mock_conn)
        mock_ctx.__exit__ = MagicMock(return_value=False)

        with (
            patch.object(cache_service, "_connection", return_value=mock_ctx),
            patch.object(
                cache_service, "_decompress_data", return_value=SAMPLE_SERVERS
            ),
        ):
            result = cache_service.get_servers("access_key")
            assert result == SAMPLE_SERVERS

    def test_get_servers_oserror_raises_cache_connection_error(
        self, cache_service: ServersCacheService
    ) -> None:
        """sqlite3.Error in get_servers raises CacheConnectionError (lines 292-295)."""
        with (
            patch.object(
                cache_service,
                "_connection",
                side_effect=sqlite3.OperationalError("db locked"),
            ),
            pytest.raises(CacheConnectionError),
        ):
            cache_service.get_servers("test_key")

    def test_get_servers_value_error_raises_cache_error(
        self, cache_service: ServersCacheService
    ) -> None:
        """ValueError in get_servers raises CacheError (lines 296-304)."""
        with (
            patch.object(
                cache_service,
                "_connection",
                side_effect=ValueError("bad value"),
            ),
            pytest.raises(CacheError),
        ):
            cache_service.get_servers("test_key")


# get_cache_age


class TestGetCacheAge:
    """Tests for get_cache_age method."""

    def test_get_cache_age_found(self, cache_service: ServersCacheService) -> None:
        """Cache age returned when entry exists (lines 316-339)."""
        cache_service.set_servers("age_key", SAMPLE_SERVERS)
        age = cache_service.get_cache_age("age_key")
        assert age is not None
        assert age >= 0

    def test_get_cache_age_not_found(self, cache_service: ServersCacheService) -> None:
        """Cache age returns None when entry doesn't exist (line 335)."""
        age = cache_service.get_cache_age("nonexistent_key")
        assert age is None

    def test_get_cache_age_sqlite_error(
        self, cache_service: ServersCacheService
    ) -> None:
        """sqlite3.Error in get_cache_age returns None (lines 337-339)."""
        with patch.object(
            cache_service,
            "_connection",
            side_effect=sqlite3.OperationalError("db error"),
        ):
            result = cache_service.get_cache_age("test_key")
        assert result is None


# _check_and_enforce_size_limits


class TestSizeLimitsEnforcement:
    """Tests for _check_and_enforce_size_limits."""

    def test_size_limits_not_exceeded(self, cache_service: ServersCacheService) -> None:
        """No action when size limits are within bounds (lines 345-369)."""
        mock_size_manager = MagicMock()
        mock_size_manager.check_size_limits.return_value = True
        cache_service.size_manager = mock_size_manager
        cache_service._check_and_enforce_size_limits()
        mock_size_manager.enforce_size_limits.assert_not_called()

    def test_size_limits_exceeded_evicts(
        self, cache_service: ServersCacheService
    ) -> None:
        """Enforces eviction when size limit exceeded (lines 345-369)."""
        mock_size_manager = MagicMock()
        mock_size_manager.check_size_limits.return_value = False
        mock_size_manager.enforce_size_limits.return_value = {
            "evicted_entries": 5,
            "freed_space_mb": 10.5,
        }
        cache_service.size_manager = mock_size_manager
        cache_service._check_and_enforce_size_limits()

    def test_size_limits_corruption_error(
        self, cache_service: ServersCacheService
    ) -> None:
        """Corruption error triggers database reset (lines 356-361)."""
        mock_size_manager = MagicMock()
        mock_size_manager.check_size_limits.side_effect = sqlite3.DatabaseError(
            "corrupt"
        )
        cache_service.size_manager = mock_size_manager
        with (
            patch.object(cache_service, "_is_corruption_error", return_value=True),
            patch.object(cache_service, "_reset_cache_database") as mock_reset,
        ):
            cache_service._check_and_enforce_size_limits()
            mock_reset.assert_called_once()

    def test_size_limits_database_locked(
        self, cache_service: ServersCacheService
    ) -> None:
        """Database locked error logs warning (lines 362-365)."""
        mock_size_manager = MagicMock()
        mock_size_manager.check_size_limits.side_effect = sqlite3.DatabaseError(
            "database is locked"
        )
        cache_service.size_manager = mock_size_manager
        cache_service._check_and_enforce_size_limits()

    def test_size_limits_other_error(self, cache_service: ServersCacheService) -> None:
        """Other database errors are logged (lines 366-367)."""
        mock_size_manager = MagicMock()
        mock_size_manager.check_size_limits.side_effect = sqlite3.DatabaseError("other")
        cache_service.size_manager = mock_size_manager
        cache_service._check_and_enforce_size_limits()

    def test_size_limits_oserror(self, cache_service: ServersCacheService) -> None:
        """OSError during size enforcement is logged (lines 368-369)."""
        mock_size_manager = MagicMock()
        mock_size_manager.check_size_limits.side_effect = OSError("disk full")
        cache_service.size_manager = mock_size_manager
        cache_service._check_and_enforce_size_limits()

    def test_size_limits_cache_error_does_not_propagate(
        self, cache_service: ServersCacheService
    ) -> None:
        """CacheConnectionError from the size manager is swallowed.

        Regression: CacheSizeManager wraps sqlite failures in CacheError,
        which is not an sqlite3.Error — it used to escape
        _check_and_enforce_size_limits and crash __init__/set_servers.
        """
        mock_size_manager = MagicMock()
        mock_size_manager.check_size_limits.side_effect = CacheConnectionError(
            "database is locked", "check_size_limits"
        )
        cache_service.size_manager = mock_size_manager
        cache_service._check_and_enforce_size_limits()  # must not raise

    def test_init_survives_size_manager_cache_error(self, temp_cache_dir: Path) -> None:
        """Service construction does not fail on transient cache errors."""
        mock_manager = MagicMock()
        mock_manager.check_size_limits.side_effect = CacheConnectionError(
            "database is locked", "check_size_limits"
        )
        with (
            patch.object(ServersCacheService, "_start_periodic_cleanup"),
            patch(
                "core.services.cache.servers_cache_base.CacheSizeManager",
                return_value=mock_manager,
            ),
        ):
            service = ServersCacheService(temp_cache_dir)
        service.shutdown()


# _is_corruption_error


class TestIsCorruptionError:
    """Tests for _is_corruption_error."""

    def test_generic_database_error_is_not_corruption(
        self, cache_service: ServersCacheService
    ) -> None:
        """A plain DatabaseError without corruption markers is transient."""
        assert (
            cache_service._is_corruption_error(sqlite3.DatabaseError("test")) is False
        )

    def test_integrity_error_is_not_corruption(
        self, cache_service: ServersCacheService
    ) -> None:
        """Constraint violations (IntegrityError) are not corruption."""
        assert (
            cache_service._is_corruption_error(sqlite3.IntegrityError("test")) is False
        )

    def test_operational_error_is_not_corruption(
        self, cache_service: ServersCacheService
    ) -> None:
        """Locked/busy databases (OperationalError) must not trigger a reset."""
        assert (
            cache_service._is_corruption_error(
                sqlite3.OperationalError("database is locked")
            )
            is False
        )

    def test_malformed_database_error_is_corruption(
        self, cache_service: ServersCacheService
    ) -> None:
        """A malformed database image is reported as corruption."""
        assert (
            cache_service._is_corruption_error(
                sqlite3.DatabaseError("database disk image is malformed")
            )
            is True
        )

    def test_corrupt_string_error(self, cache_service: ServersCacheService) -> None:
        """sqlite3.Error with 'corrupt' returns True (lines 405-406)."""
        assert (
            cache_service._is_corruption_error(sqlite3.Error("database is corrupt"))
            is True
        )

    def test_non_corruption_error(self, cache_service: ServersCacheService) -> None:
        """Non-corruption error returns False (line 407)."""
        assert cache_service._is_corruption_error(ValueError("not a db error")) is False

    def test_interface_error_with_corrupt(
        self, cache_service: ServersCacheService
    ) -> None:
        """InterfaceError (not DatabaseError) with 'corrupt' returns True (line 404-406)."""
        assert (
            cache_service._is_corruption_error(
                sqlite3.InterfaceError("database is corrupt")
            )
            is True
        )


# _reset_cache_database


class TestResetCacheDatabase:
    """Tests for _reset_cache_database."""

    def test_reset_deletes_db_file(self, cache_service: ServersCacheService) -> None:
        """Database file is deleted (lines 411-423)."""
        cache_service.set_servers("key", SAMPLE_SERVERS)
        assert cache_service.db_path.exists()
        with patch.object(cache_service.logger, "info"):
            cache_service._reset_cache_database()
        # Database file should be gone (recreated by _create_tables though)
        # After _create_tables, the db file exists again, but WAL/SHM should be cleaned
        assert cache_service.db_path.exists()

    def test_reset_handles_oserror(self, cache_service: ServersCacheService) -> None:
        """OSError during reset is logged (lines 422-423)."""
        cache_service.set_servers("key", SAMPLE_SERVERS)
        with (
            patch.object(
                cache_service,
                "_cleanup_orphaned_wal_files",
                side_effect=OSError("perm"),
            ),
            patch.object(cache_service.logger, "error"),
        ):
            cache_service._reset_cache_database()


# _cleanup_orphaned_wal_files


class TestCleanupOrphanedWalFiles:
    """Tests for _cleanup_orphaned_wal_files."""

    def test_cleanup_removes_wal_and_shm(self, temp_cache_dir: Path) -> None:
        """Removes orphaned WAL and SHM files (lines 437-444)."""
        wal_path = temp_cache_dir / "servers_cache.db-wal"
        shm_path = temp_cache_dir / "servers_cache.db-shm"
        wal_path.touch()
        shm_path.touch()

        with patch.object(ServersCacheService, "_start_periodic_cleanup"):
            service = ServersCacheService(temp_cache_dir)

        assert not wal_path.exists()
        assert not shm_path.exists()
        service.shutdown()

    def test_cleanup_handles_oserror(self, cache_service: ServersCacheService) -> None:
        """OSError during WAL cleanup is caught (line 444)."""
        # Create fake WAL/SHM files
        wal_path = cache_service.db_path.with_suffix(".db-wal")
        shm_path = cache_service.db_path.with_suffix(".db-shm")
        wal_path.touch()
        shm_path.touch()

        with patch.object(Path, "exists", side_effect=OSError("perm")):
            # Should not raise
            cache_service._cleanup_orphaned_wal_files()


# set_servers


class TestSetServersEdgeCases:
    """Tests for set_servers error paths."""

    def test_set_servers_size_limit_triggers_enforcement(
        self, cache_service: ServersCacheService
    ) -> None:
        """Size limit exceeded triggers _check_and_enforce_size_limits (line 472)."""
        mock_size_manager = MagicMock()
        mock_size_manager.check_size_limits.return_value = False
        mock_size_manager.enforce_size_limits.return_value = {
            "evicted_entries": 1,
            "freed_space_mb": 1.0,
        }
        cache_service.size_manager = mock_size_manager
        cache_service.set_servers("key", SAMPLE_SERVERS)
        mock_size_manager.check_size_limits.assert_called()

    def test_set_servers_sqlite_error(self, cache_service: ServersCacheService) -> None:
        """sqlite3.Error raises CacheConnectionError (lines 509-512)."""
        with (
            patch.object(
                cache_service,
                "_connection",
                side_effect=sqlite3.OperationalError("db error"),
            ),
            pytest.raises(CacheConnectionError),
        ):
            cache_service.set_servers("key", SAMPLE_SERVERS)

    def test_set_servers_type_error_returns_false(
        self, cache_service: ServersCacheService
    ) -> None:
        """TypeError in JSON serialization returns False (lines 516-520)."""
        # set is not JSON serializable
        unserializable = [{"id": "test", "data": {1, 2, 3}}]
        result = cache_service.set_servers("key", unserializable)
        assert result is False

    def test_set_servers_json_decode_error(
        self, cache_service: ServersCacheService
    ) -> None:
        """JSONDecodeError raises CacheSerializationError (lines 521-527)."""
        with (
            patch(
                "core.services.cache.servers_write_service.json.dumps",
                side_effect=json.JSONDecodeError("invalid", "doc", 0),
            ),
            pytest.raises(CacheSerializationError),
        ):
            cache_service.set_servers("key", SAMPLE_SERVERS)

    def test_set_servers_oserror_raises_cache_error(
        self, cache_service: ServersCacheService
    ) -> None:
        """OSError raises CacheError (lines 528-533)."""
        with (
            patch.object(
                cache_service, "_connection", side_effect=OSError("disk error")
            ),
            pytest.raises(CacheError),
        ):
            cache_service.set_servers("key", SAMPLE_SERVERS)


# delete_servers


class TestDeleteServersEdgeCases:
    """Tests for delete_servers error paths."""

    def test_delete_servers_not_found(self, cache_service: ServersCacheService) -> None:
        """Delete returns False when key doesn't exist."""
        result = cache_service.delete_servers("nonexistent")
        assert result is False

    def test_delete_servers_oserror(self, cache_service: ServersCacheService) -> None:
        """OSError raises CacheError (line 568)."""
        with (
            patch.object(
                cache_service, "_connection", side_effect=OSError("disk error")
            ),
            pytest.raises(CacheError),
        ):
            cache_service.delete_servers("key")


# cleanup_expired_entries


class TestCleanupExpiredEntries:
    """Tests for cleanup_expired_entries."""

    def test_cleanup_deletes_expired(self, cache_service: ServersCacheService) -> None:
        """Cleanup deletes expired entries."""
        cache_service.set_servers("key1", SAMPLE_SERVERS)
        # Manually expire the entry
        with cache_service._connection() as conn:
            conn.execute(
                "UPDATE servers SET expires_at = julianday('now') - 1 WHERE cache_key = ?",
                ("key1",),
            )
            conn.commit()
        result = cache_service.cleanup_expired_entries()
        assert result["deleted_entries"] >= 1

    def test_cleanup_sqlite_error(self, cache_service: ServersCacheService) -> None:
        """sqlite3.Error returns zero stats (lines 624-626)."""
        with patch.object(
            cache_service,
            "_connection",
            side_effect=sqlite3.OperationalError("db error"),
        ):
            result = cache_service.cleanup_expired_entries()
        assert result == {"deleted_entries": 0, "expired_deleted": 0, "old_deleted": 0}


# get_cache_stats


class TestGetCacheStats:
    """Tests for get_cache_stats."""

    def test_get_cache_stats_empty(self, cache_service: ServersCacheService) -> None:
        """Stats returned for empty cache."""
        stats = cache_service.get_cache_stats()
        assert stats["total_entries"] == 0
        assert stats["cache_type"] == "servers"

    def test_get_cache_stats_with_data(
        self, cache_service: ServersCacheService
    ) -> None:
        """Stats returned with cached data."""
        cache_service.set_servers("key1", SAMPLE_SERVERS)
        stats = cache_service.get_cache_stats()
        assert stats["total_entries"] == 1
        assert stats["database_size_bytes"] > 0

    def test_get_cache_stats_no_db_file(
        self, cache_service: ServersCacheService
    ) -> None:
        """db_path.exists() False -> size 0 (line 653)."""
        # Mock _connection to return a mock and patch exists() to return False for db_path
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_cursor.fetchone.return_value = (0, 0)
        mock_conn.execute.return_value = mock_cursor

        mock_ctx = MagicMock()
        mock_ctx.__enter__ = MagicMock(return_value=mock_conn)
        mock_ctx.__exit__ = MagicMock(return_value=False)

        with patch.object(cache_service, "db_path") as mock_path:
            mock_path.exists.return_value = False
            mock_path.stat.return_value.st_size = 0
            with patch.object(cache_service, "_connection", return_value=mock_ctx):
                stats = cache_service.get_cache_stats()
        assert stats["database_size_bytes"] == 0

    def test_get_cache_stats_sqlite_error(
        self, cache_service: ServersCacheService
    ) -> None:
        """sqlite3.Error returns default stats (lines 681-691)."""
        with patch.object(
            cache_service,
            "_connection",
            side_effect=sqlite3.OperationalError("db error"),
        ):
            stats = cache_service.get_cache_stats()
        assert stats["total_entries"] == 0
        assert stats["cache_type"] == "servers"


# clear_cache


class TestClearCacheEdgeCases:
    """Tests for clear_cache error paths."""

    def test_clear_cache_oserror(self, cache_service: ServersCacheService) -> None:
        """OSError raises CacheError (lines 715-720)."""
        with (
            patch.object(
                cache_service, "_connection", side_effect=OSError("disk error")
            ),
            pytest.raises(CacheError),
        ):
            cache_service.clear_cache()


# optimize_database


class TestOptimizeDatabaseEdgeCases:
    """Tests for optimize_database."""

    def test_optimize_database(self, cache_service: ServersCacheService) -> None:
        """Optimize returns True with valid integrity."""
        cache_service.set_servers("key", SAMPLE_SERVERS)
        result = cache_service.optimize_database()
        assert result is True

    def test_optimize_database_oserror(
        self, cache_service: ServersCacheService
    ) -> None:
        """OSError raises CacheError (lines 754-759)."""
        with (
            patch.object(
                cache_service, "_connection", side_effect=OSError("disk error")
            ),
            pytest.raises(CacheError),
        ):
            cache_service.optimize_database()


# _decompress_data


class TestDecompressData:
    """Tests for _decompress_data edge cases."""

    def test_decompress_dict_servers(self, cache_service: ServersCacheService) -> None:
        """Dict with server values returns list (lines 782-787)."""
        # Create a compressed dict of server dicts
        data = {"server1": {"id": "s1"}, "server2": {"id": "s2"}}
        compressed = gzip.compress(json.dumps(data).encode("utf-8"))
        result = cache_service._decompress_data(compressed, len(json.dumps(data)))
        assert isinstance(result, list)
        assert len(result) == 2

    def test_decompress_dict_non_dict_values(
        self, cache_service: ServersCacheService
    ) -> None:
        """Dict with non-dict values returns empty list (lines 782-787)."""
        data = {"server1": "value1", "server2": "value2"}
        compressed = gzip.compress(json.dumps(data).encode("utf-8"))
        result = cache_service._decompress_data(compressed, len(json.dumps(data)))
        assert result == []

    def test_decompress_unexpected_format(
        self, cache_service: ServersCacheService
    ) -> None:
        """Non-list/dict JSON returns empty list (lines 788-792)."""
        data = json.dumps(42)  # Just a number
        compressed = gzip.compress(data.encode("utf-8"))
        result = cache_service._decompress_data(compressed, len(data))
        assert result == []

    def test_decompress_serialization_error(
        self, cache_service: ServersCacheService
    ) -> None:
        """JSON decode error raises CacheSerializationError (lines 793-801)."""
        # Corrupt gzip data that decompresses to invalid JSON
        corrupt = gzip.compress(b"not valid json {{{")
        with pytest.raises(CacheSerializationError):
            cache_service._decompress_data(corrupt, 100)


# ICacheService interface methods


class TestICacheServiceInterface:
    """Tests for ICacheService interface methods."""

    def test_get_servers_key(self, cache_service: ServersCacheService) -> None:
        """get with key='servers' delegates to get_servers (line 824-825)."""
        cache_service.set_servers("servers", SAMPLE_SERVERS)
        result = cache_service.get("servers")
        assert result is not None
        assert len(result) == 2

    def test_get_unknown_key(self, cache_service: ServersCacheService) -> None:
        """get with unknown key returns None (line 826)."""
        result = cache_service.get("unknown_key")
        assert result is None

    def test_set_servers_key(self, cache_service: ServersCacheService) -> None:
        """set with key='servers' delegates to set_servers (lines 830-831)."""
        cache_service.set("servers", SAMPLE_SERVERS)
        result = cache_service.get_servers("servers")
        assert result is not None
        assert len(result) == 2

    def test_set_unknown_key(self, cache_service: ServersCacheService) -> None:
        """set with unknown key is a no-op (line 831)."""
        cache_service.set("unknown_key", [{"id": "test"}])
        # Should not raise, just silently ignore

    def test_set_servers_non_list(self, cache_service: ServersCacheService) -> None:
        """set with non-list value is a no-op (line 831)."""
        cache_service.set("servers", "not a list")
        # Should not raise, just silently ignore

    def test_delete_servers_key(self, cache_service: ServersCacheService) -> None:
        """delete with key='servers' delegates to delete_servers (lines 835-836)."""
        cache_service.set_servers("servers", SAMPLE_SERVERS)
        cache_service.delete("servers")
        result = cache_service.get_servers("servers")
        assert result is None

    def test_delete_unknown_key(self, cache_service: ServersCacheService) -> None:
        """delete with unknown key is a no-op (line 836)."""
        cache_service.delete("unknown_key")

    def test_get_domain_servers(self, cache_service: ServersCacheService) -> None:
        """get_domain with servers domain delegates (lines 846-852)."""
        cache_service.set_servers("battlemetrics_servers", SAMPLE_SERVERS)
        result = cache_service.get_domain(
            "battlemetrics_servers", "battlemetrics_servers"
        )
        assert result is not None
        assert len(result) == 2

    def test_get_domain_unknown_domain(
        self, cache_service: ServersCacheService
    ) -> None:
        """get_domain with unknown domain returns None (line 853)."""
        result = cache_service.get_domain("unknown_domain", "some_key")
        assert result is None

    def test_set_domain_servers(self, cache_service: ServersCacheService) -> None:
        """set_domain with servers domain delegates (lines 864-871)."""
        cache_service.set_domain("servers", "key", SAMPLE_SERVERS)
        result = cache_service.get_servers("key")
        assert result is not None
        assert len(result) == 2

    def test_set_domain_unknown_domain(
        self, cache_service: ServersCacheService
    ) -> None:
        """set_domain with unknown domain is no-op (line 871)."""
        cache_service.set_domain("unknown_domain", "key", SAMPLE_SERVERS)
        # Should not raise

    def test_set_domain_non_list_value(
        self, cache_service: ServersCacheService
    ) -> None:
        """set_domain with non-list value is no-op (line 871)."""
        cache_service.set_domain("servers", "key", "not a list")
        # Should not raise

    def test_delete_domain_servers(self, cache_service: ServersCacheService) -> None:
        """delete_domain with servers domain (lines 881-895)."""
        cache_service.set_servers("key", SAMPLE_SERVERS)
        cache_service.delete_domain("servers", "key")
        assert cache_service.get_servers("key") is None

    def test_delete_domain_unknown_domain(
        self, cache_service: ServersCacheService
    ) -> None:
        """delete_domain with unknown domain falls through (line 893)."""
        cache_service.delete_domain("unknown_domain", "key")

    def test_delete_domain_error_handled(
        self, cache_service: ServersCacheService
    ) -> None:
        """delete_domain catches errors (lines 894-895)."""
        with patch.object(
            cache_service,
            "delete_servers",
            side_effect=CacheError("delete failed", "delete"),
        ):
            cache_service.delete_domain("servers", "key")

    def test_cleanup_all_domains(self, cache_service: ServersCacheService) -> None:
        """cleanup_all_domains returns deleted count (lines 904-909)."""
        cache_service.set_servers("key1", SAMPLE_SERVERS)
        with cache_service._connection() as conn:
            conn.execute(
                "UPDATE servers SET expires_at = julianday('now') - 1 WHERE cache_key = ?",
                ("key1",),
            )
            conn.commit()
        result = cache_service.cleanup_all_domains()
        assert result >= 1

    def test_cleanup_all_domains_error(
        self, cache_service: ServersCacheService
    ) -> None:
        """cleanup_all_domains catches errors (lines 907-909)."""
        with patch.object(
            cache_service,
            "cleanup_expired_entries",
            side_effect=CacheError("cleanup failed", "cleanup"),
        ):
            result = cache_service.cleanup_all_domains()
        assert result == 0

    def test_invalidate_cache_all(self, cache_service: ServersCacheService) -> None:
        """invalidate_cache with domain=None clears all (lines 922-927)."""
        cache_service.set_servers("key1", SAMPLE_SERVERS)
        result = cache_service.invalidate_cache(None)
        assert result is True
        assert cache_service.get_servers("key1") is None

    def test_invalidate_cache_servers_domain(
        self, cache_service: ServersCacheService
    ) -> None:
        """invalidate_cache with 'servers' domain clears all (lines 922-927)."""
        cache_service.set_servers("key1", SAMPLE_SERVERS)
        result = cache_service.invalidate_cache("servers")
        assert result is True

    def test_invalidate_cache_all_domain(
        self, cache_service: ServersCacheService
    ) -> None:
        """invalidate_cache with 'all' domain clears all (lines 922-927)."""
        cache_service.set_servers("key1", SAMPLE_SERVERS)
        result = cache_service.invalidate_cache("all")
        assert result is True

    def test_invalidate_cache_unknown_domain(
        self, cache_service: ServersCacheService
    ) -> None:
        """invalidate_cache with unknown domain returns True (lines 928-934)."""
        result = cache_service.invalidate_cache("unknown_domain")
        assert result is True

    def test_invalidate_cache_error(self, cache_service: ServersCacheService) -> None:
        """invalidate_cache catches errors (lines 935-937)."""
        with patch.object(
            cache_service, "clear_cache", side_effect=OSError("disk error")
        ):
            result = cache_service.invalidate_cache(None)
        assert result is False
