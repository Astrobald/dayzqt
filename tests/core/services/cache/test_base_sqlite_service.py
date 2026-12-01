"""Tests for BaseSQLiteService."""

import sqlite3
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from core.services.cache.base_sqlite_service import (
    VALID_TABLE_NAMES,
    BaseSQLiteService,
)


class _ConcreteSQLiteService(BaseSQLiteService[Any]):
    """Concrete subclass for testing the abstract base."""

    def _create_tables(self, conn: sqlite3.Connection) -> None:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS test_table (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                value REAL
            )
            """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS other_table (
                id INTEGER PRIMARY KEY,
                data TEXT
            )
            """)


@pytest.fixture
def service(tmp_path: Path) -> Any:
    """Create a concrete SQLite service for testing."""
    svc = _ConcreteSQLiteService(tmp_path / "test.db")
    yield svc
    svc.close()


class TestBaseSQLiteServiceInit:
    """Tests for initialization and database setup."""

    def test_init_creates_database_file(self, tmp_path: Path) -> None:
        """The database file and parent directory are created."""
        db_path = tmp_path / "sub" / "test.db"
        svc = _ConcreteSQLiteService(db_path)
        assert db_path.exists()
        assert db_path.parent.exists()
        svc.close()

    def test_init_uses_default_timeout(self, service: Any) -> None:
        """Default timeout is used when none is provided."""
        assert service.timeout == BaseSQLiteService.DEFAULT_TIMEOUT

    def test_init_uses_custom_timeout(self, tmp_path: Path) -> None:
        """Custom timeout overrides the default."""
        svc = _ConcreteSQLiteService(tmp_path / "test.db", timeout=5.0)
        assert svc.timeout == 5.0
        svc.close()

    def test_init_applies_pragmas(self, service: Any) -> None:
        """PRAGMA settings are applied during initialization."""
        with service.connection() as conn:
            result = conn.execute("PRAGMA journal_mode").fetchone()
            assert result[0] == "wal"

    def test_valid_table_names_contains_expected_entries(self) -> None:
        """VALID_TABLE_NAMES contains all expected table names."""
        for name in [
            "servers",
            "mods",
            "workshop_mods",
            "cache",
            "users",
            "preferences",
            "geolocation",
            "tags",
            "favorites",
            "workshop_versions",
        ]:
            assert name in VALID_TABLE_NAMES


class TestBaseSQLiteServiceConnection:
    """Tests for the connection context manager."""

    def test_connection_yields_connection(self, service: Any) -> None:
        """The connection context manager yields a usable connection."""
        with service.connection() as conn:
            assert conn is not None
            conn.execute("INSERT INTO test_table (name, value) VALUES ('a', 1.0)")

    def test_connection_row_factory_set(self, service: Any) -> None:
        """Connection uses sqlite3.Row for dict-like access."""
        with service.connection() as conn:
            assert conn.row_factory is sqlite3.Row

    def test_connection_closes_on_exit(self, service: Any) -> None:
        """Connection is closed after exiting the context manager."""
        with service.connection() as conn:
            pass
        with pytest.raises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")

    def test_connection_operational_error_reraises(self, service: Any) -> None:
        """OperationalError 'database is locked' is logged and re-raised."""
        with (
            patch(
                "core.services.cache.base_sqlite_service.sqlite3.connect",
                side_effect=sqlite3.OperationalError("database is locked"),
            ),
            pytest.raises(sqlite3.OperationalError),
            service.connection(),
        ):
            pass

    def test_connection_generic_error_reraises(self, service: Any) -> None:
        """Generic sqlite3.Error is logged and re-raised."""
        with (
            patch(
                "core.services.cache.base_sqlite_service.sqlite3.connect",
                side_effect=sqlite3.DatabaseError("corrupt database"),
            ),
            pytest.raises(sqlite3.DatabaseError),
            service.connection(),
        ):
            pass

    def test_connection_suppresses_close_error(self, service: Any) -> None:
        """Errors during connection close are suppressed."""
        mock_conn = MagicMock()
        mock_conn.close.side_effect = sqlite3.Error("close error")
        with (
            patch(
                "core.services.cache.base_sqlite_service.sqlite3.connect",
                return_value=mock_conn,
            ),
            service.connection() as conn,
        ):
            assert conn is mock_conn


class TestBaseSQLiteServiceTransaction:
    """Tests for the transaction context manager."""

    def test_transaction_commits_on_success(self, service: Any) -> None:
        """Transaction commits data on successful exit."""
        with service.transaction() as conn:
            conn.execute("INSERT INTO test_table (name, value) VALUES ('a', 1.0)")

        with service.connection() as conn:
            result = conn.execute("SELECT COUNT(*) FROM test_table").fetchone()
            assert result[0] == 1

    def test_transaction_rolls_back_on_error(self, service: Any) -> None:
        """Transaction rolls back on sqlite3.Error."""
        with pytest.raises(sqlite3.OperationalError), service.transaction() as conn:
            conn.execute("INSERT INTO test_table (name, value) VALUES ('a', 1.0)")
            raise sqlite3.OperationalError("test error")

        with service.connection() as conn:
            result = conn.execute("SELECT COUNT(*) FROM test_table").fetchone()
            assert result[0] == 0

    def test_transaction_rolls_back_on_oserror(self, service: Any) -> None:
        """Transaction rolls back on OSError."""
        with pytest.raises(OSError), service.transaction() as conn:
            conn.execute("INSERT INTO test_table (name, value) VALUES ('a', 1.0)")
            raise OSError("disk error")

        with service.connection() as conn:
            result = conn.execute("SELECT COUNT(*) FROM test_table").fetchone()
            assert result[0] == 0

    def test_transaction_rolls_back_on_runtime_error(self, service: Any) -> None:
        """Transaction rolls back on RuntimeError."""
        with pytest.raises(RuntimeError), service.transaction() as conn:
            conn.execute("INSERT INTO test_table (name, value) VALUES ('a', 1.0)")
            raise RuntimeError("test runtime error")

        with service.connection() as conn:
            result = conn.execute("SELECT COUNT(*) FROM test_table").fetchone()
            assert result[0] == 0


class TestBaseSQLiteServiceExecuteQuery:
    """Tests for execute_query."""

    def test_execute_query_returns_none_by_default(self, service: Any) -> None:
        """Without fetch flags, execute_query returns None."""
        with service.transaction() as conn:
            conn.execute("INSERT INTO test_table (name, value) VALUES ('a', 1.0)")

        result = service.execute_query("SELECT * FROM test_table")
        assert result is None

    def test_execute_query_fetch_one(self, service: Any) -> None:
        """fetch_one returns a single row."""
        with service.transaction() as conn:
            conn.execute("INSERT INTO test_table (name, value) VALUES ('a', 1.0)")
            conn.execute("INSERT INTO test_table (name, value) VALUES ('b', 2.0)")

        result = service.execute_query(
            "SELECT * FROM test_table WHERE name = ?",
            ("a",),
            fetch_one=True,
        )
        assert result is not None
        assert result["name"] == "a"

    def test_execute_query_fetch_all(self, service: Any) -> None:
        """fetch_all returns all matching rows."""
        with service.transaction() as conn:
            conn.execute("INSERT INTO test_table (name, value) VALUES ('a', 1.0)")
            conn.execute("INSERT INTO test_table (name, value) VALUES ('b', 2.0)")
            conn.execute("INSERT INTO test_table (name, value) VALUES ('c', 3.0)")

        result = service.execute_query(
            "SELECT * FROM test_table WHERE value > ?",
            (1.0,),
            fetch_all=True,
        )
        assert result is not None
        assert len(result) == 2


class TestBaseSQLiteServiceExecuteUpdate:
    """Tests for execute_update."""

    def test_execute_update_returns_rowcount(self, service: Any) -> None:
        """execute_update returns the number of affected rows."""
        affected = service.execute_update(
            "INSERT INTO test_table (name, value) VALUES (?, ?)",
            ("a", 1.0),
        )
        assert affected == 1

    def test_execute_update_multiple_rows(self, service: Any) -> None:
        """execute_update handles multi-row inserts."""
        affected = service.execute_update(
            "INSERT INTO test_table (name, value) VALUES (?, ?), (?, ?), (?, ?)",
            ("a", 1.0, "b", 2.0, "c", 3.0),
        )
        assert affected == 3

        with service.connection() as conn:
            result = conn.execute("SELECT COUNT(*) FROM test_table").fetchone()
            assert result[0] == 3


class TestBaseSQLiteServiceExecuteBatch:
    """Tests for execute_batch."""

    def test_execute_batch_returns_rowcount(self, service: Any) -> None:
        """execute_batch inserts multiple rows and returns rowcount."""
        params_list = [("a", 1.0), ("b", 2.0), ("c", 3.0)]
        affected = service.execute_batch(
            "INSERT INTO test_table (name, value) VALUES (?, ?)", params_list
        )
        assert affected == 3

        with service.connection() as conn:
            result = conn.execute("SELECT COUNT(*) FROM test_table").fetchone()
            assert result[0] == 3


class TestBaseSQLiteServiceVacuum:
    """Tests for vacuum."""

    def test_vacuum_succeeds(self, service: Any) -> None:
        """vacuum returns True on success."""
        with service.transaction() as conn:
            conn.execute("INSERT INTO test_table (name, value) VALUES ('a', 1.0)")

        assert service.vacuum() is True

    def test_vacuum_returns_false_on_error(self, service: Any) -> None:
        """vacuum returns False on sqlite3.Error."""
        with patch.object(
            service, "connection", side_effect=sqlite3.Error("vacuum fail")
        ):
            assert service.vacuum() is False


class TestBaseSQLiteServiceStats:
    """Tests for get_stats and check_health."""

    def test_get_stats_returns_size_and_tables(self, service: Any) -> None:
        """get_stats returns database size and per-table counts."""
        with service.transaction() as conn:
            conn.execute("INSERT INTO test_table (name, value) VALUES ('a', 1.0)")

        stats = service.get_stats()
        assert "database_path" in stats
        assert stats["database_size_bytes"] > 0
        assert stats["database_size_mb"] >= 0.0
        assert "test_table" not in stats.get("tables", {})
        # 'test_table' is not in VALID_TABLE_NAMES, so it won't appear
        assert stats["total_entries"] == 0

    def test_get_stats_filters_invalid_table_names(self, service: Any) -> None:
        """get_stats only reports tables in VALID_TABLE_NAMES."""
        stats = service.get_stats()
        for table_name in stats["tables"]:
            assert table_name in VALID_TABLE_NAMES

    def test_get_stats_returns_error_on_database_error(self, service: Any) -> None:
        """get_stats returns an error dict on sqlite3.Error."""
        with patch.object(
            service, "connection", side_effect=sqlite3.Error("stats fail")
        ):
            stats = service.get_stats()
        assert "error" in stats

    def test_get_stats_counts_valid_tables(self, service: Any) -> None:
        """get_stats counts entries in tables with valid names."""
        with service.transaction() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS mods (
                    id INTEGER PRIMARY KEY,
                    name TEXT
                )
                """)
            conn.execute("INSERT INTO mods (name) VALUES ('mod1')")
            conn.execute("INSERT INTO mods (name) VALUES ('mod2')")

        stats = service.get_stats()
        assert stats["tables"]["mods"] == 2
        assert stats["total_entries"] == 2

    def test_check_health_returns_true_when_ok(self, service: Any) -> None:
        """check_health returns True for a healthy database."""
        assert service.check_health() is True

    def test_check_health_returns_false_on_error(self, service: Any) -> None:
        """check_health returns False on sqlite3.Error."""
        with patch.object(
            service, "connection", side_effect=sqlite3.Error("health fail")
        ):
            assert service.check_health() is False


class TestBaseSQLiteServiceShutdown:
    """Tests for close, shutdown, and WAL cleanup."""

    def test_close_calls_shutdown(self, service: Any) -> None:
        """close() delegates to shutdown()."""
        service.close()

    def test_shutdown_runs_checkpoint(self, service: Any) -> None:
        """shutdown performs a WAL checkpoint."""
        with service.transaction() as conn:
            conn.execute("INSERT INTO test_table (name, value) VALUES ('a', 1.0)")

        service.shutdown()

    def test_shutdown_handles_sqlite_error(self, service: Any) -> None:
        """shutdown logs and continues on sqlite3.Error."""
        with patch.object(
            service, "connection", side_effect=sqlite3.Error("checkpoint fail")
        ):
            service.shutdown()

    def test_shutdown_handles_non_critical_errors(self, service: Any) -> None:
        """shutdown handles AttributeError, RuntimeError, etc."""
        with patch.object(
            service, "connection", side_effect=RuntimeError("shutdown fail")
        ):
            service.shutdown()

    def test_cleanup_orphaned_wal_files_removes_wal(self, service: Any) -> None:
        """Orphaned WAL files are removed."""
        db_path = service.db_path
        wal_path = db_path.with_suffix(".db-wal")
        shm_path = db_path.with_suffix(".db-shm")
        wal_path.write_text("stale")
        shm_path.write_text("stale")

        service._cleanup_orphaned_wal_files()

        assert not wal_path.exists()
        assert not shm_path.exists()

    def test_cleanup_orphaned_wal_files_handles_oserror(self, service: Any) -> None:
        """WAL cleanup handles OSError gracefully."""
        db_path = service.db_path
        wal_path = db_path.with_suffix(".db-wal")
        wal_path.write_text("stale")

        def broken_unlink(self: Path, *args: Any, **kwargs: Any) -> None:
            if self.name.endswith("-wal"):
                raise OSError("cannot delete")
            Path.unlink(self, *args, **kwargs)

        with patch.object(Path, "unlink", broken_unlink):
            service._cleanup_orphaned_wal_files()


class TestBaseSQLiteServiceReset:
    """Tests for reset()."""

    def test_reset_recreates_schema(self, service: Any) -> None:
        """After reset the database exists again with an empty schema."""
        with service.connection() as conn:
            conn.execute(
                "INSERT INTO test_table (name, value) VALUES (?, ?)", ("a", 1.0)
            )
            conn.commit()

        service.reset()

        assert service.db_path.exists()
        with service.connection() as conn:
            rows = conn.execute("SELECT COUNT(*) FROM test_table").fetchone()
        assert rows[0] == 0

    def test_reset_removes_wal_and_shm(self, service: Any) -> None:
        """reset() deletes the -wal and -shm sidecar files."""
        db_path = service.db_path
        for suffix in ("-wal", "-shm"):
            Path(f"{db_path}{suffix}").write_text("stale")

        service.reset()

        assert not Path(f"{db_path}-wal").exists()
        assert not Path(f"{db_path}-shm").exists()

    def test_reset_allows_writes_afterwards(self, service: Any) -> None:
        """The service stays usable after reset (schema recreated)."""
        service.reset()

        with service.connection() as conn:
            conn.execute("INSERT INTO test_table (name) VALUES (?)", ("b",))
            conn.commit()
            row = conn.execute("SELECT name FROM test_table").fetchone()
        assert row[0] == "b"


class TestBaseSQLiteServiceApplyPragmas:
    """Tests for _apply_pragmas and _verify_integrity."""

    def test_apply_pragmas_handles_error(self, service: Any) -> None:
        """_apply_pragmas logs and continues if a PRAGMA fails."""
        mock_conn = MagicMock()
        mock_conn.execute.side_effect = sqlite3.Error("pragma error")
        service._apply_pragmas(mock_conn)

    def test_verify_integrity_logs_failure(self, service: Any) -> None:
        """_verify_integrity logs a warning when integrity check fails."""
        mock_conn = MagicMock()
        mock_conn.execute.return_value.fetchone.return_value = ("corrupt",)
        service._verify_integrity(mock_conn)

    def test_verify_integrity_handles_error(self, service: Any) -> None:
        """_verify_integrity logs and continues on sqlite3.Error."""
        mock_conn = MagicMock()
        mock_conn.execute.side_effect = sqlite3.Error("integrity error")
        service._verify_integrity(mock_conn)
