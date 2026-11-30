"""Tests for ModsCacheService."""

import hashlib
import json
import sqlite3
import time
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from core.services.cache.mods_cache_service import ModsCacheService


@pytest.fixture
def cache_dir(tmp_path: Path) -> Path:
    """Create a temporary cache directory."""
    return tmp_path / "cache"


@pytest.fixture
def service(cache_dir: Path) -> Any:
    """Create a ModsCacheService instance."""
    svc = ModsCacheService(cache_dir)
    yield svc
    svc.close()


class TestCompressDecompress:
    """Tests for _compress_data and _decompress_data static methods."""

    def test_compress_data_returns_bytes_and_size(self) -> None:
        """_compress_data returns compressed bytes and original size."""
        data = {"key": "value" * 100, "num": 42, "items": list(range(50))}
        compressed, size = ModsCacheService._compress_data(data)
        assert isinstance(compressed, bytes)
        assert size > 0
        assert len(compressed) < size

    def test_decompress_data_roundtrip(self) -> None:
        """Decompressing compressed data returns the original data."""
        data = {"key": "value", "nested": {"a": 1}}
        compressed, size = ModsCacheService._compress_data(data)
        result = ModsCacheService._decompress_data(compressed, size)
        assert result == data


class TestGetModData:
    """Tests for get_mod_data."""

    def test_get_returns_stored_data(self, service: Any) -> None:
        """Data stored via set_mod_data can be retrieved."""
        mod_data = {"name": "Test Mod", "version": "1.0"}
        service.set_mod_data("123", mod_data)
        result = service.get_mod_data("123")
        assert result == mod_data

    def test_get_returns_none_for_missing(self, service: Any) -> None:
        """Missing workshop ID returns None."""
        assert service.get_mod_data("nonexistent") is None

    def test_get_returns_none_when_expired(self, service: Any) -> None:
        """Expired entries are not returned."""
        service.set_mod_data("123", {"name": "Mod"}, ttl_seconds=1)
        with service.connection() as conn:
            conn.execute("UPDATE mods SET expires_at = 0 WHERE workshop_id = '123'")
            conn.commit()

        assert service.get_mod_data("123") is None

    def test_get_invalid_cache_structure(self, service: Any) -> None:
        """Non-dict decompressed data returns None with warning."""
        compressed, size = ModsCacheService._compress_data("not a dict")
        checksum = "0" * 64
        with service.connection() as conn:
            conn.execute(
                "INSERT INTO mods (workshop_id, data_compressed, original_size, "
                "expires_at, data_checksum) VALUES (?, ?, ?, ?, ?)",
                ("123", compressed, size, time.time() + 86400, checksum),
            )
            conn.commit()

        assert service.get_mod_data("123") is None

    def test_get_unsupported_cache_version(self, service: Any) -> None:
        """Unsupported cache version returns None."""
        data = {
            "workshop_id": "123",
            "cache_version": "0.9",
            "mod_data": {"name": "Mod"},
        }
        compressed, size = ModsCacheService._compress_data(data)
        checksum = "0" * 64
        with service.connection() as conn:
            conn.execute(
                "INSERT INTO mods (workshop_id, data_compressed, original_size, "
                "expires_at, data_checksum) VALUES (?, ?, ?, ?, ?)",
                ("123", compressed, size, time.time() + 86400, checksum),
            )
            conn.commit()

        assert service.get_mod_data("123") is None

    def test_get_invalid_mod_data_structure(self, service: Any) -> None:
        """Non-dict mod_data returns None."""
        data = {
            "workshop_id": "123",
            "cache_version": "1.0",
            "mod_data": "not a dict",
        }
        compressed, size = ModsCacheService._compress_data(data)
        checksum = "0" * 64
        with service.connection() as conn:
            conn.execute(
                "INSERT INTO mods (workshop_id, data_compressed, original_size, "
                "expires_at, data_checksum) VALUES (?, ?, ?, ?, ?)",
                ("123", compressed, size, time.time() + 86400, checksum),
            )
            conn.commit()

        assert service.get_mod_data("123") is None

    def test_get_workshop_id_mismatch(self, service: Any) -> None:
        """Mismatched workshop_id in data returns None."""
        data = {
            "workshop_id": "999",
            "cache_version": "1.0",
            "mod_data": {"name": "Mod"},
        }
        compressed, size = ModsCacheService._compress_data(data)
        checksum = "0" * 64
        with service.connection() as conn:
            conn.execute(
                "INSERT INTO mods (workshop_id, data_compressed, original_size, "
                "expires_at, data_checksum) VALUES (?, ?, ?, ?, ?)",
                ("123", compressed, size, time.time() + 86400, checksum),
            )
            conn.commit()

        assert service.get_mod_data("123") is None

    def test_get_checksum_mismatch(self, service: Any) -> None:
        """Corrupt data (checksum mismatch) returns None."""
        mod_data = {"name": "Mod"}
        compressed, size = ModsCacheService._compress_data(
            {
                "workshop_id": "123",
                "cache_version": "1.0",
                "mod_data": mod_data,
            }
        )
        with service.connection() as conn:
            conn.execute(
                "INSERT INTO mods (workshop_id, data_compressed, original_size, "
                "expires_at, data_checksum) VALUES (?, ?, ?, ?, ?)",
                ("123", compressed, size, time.time() + 86400, "bad_checksum"),
            )
            conn.commit()

        assert service.get_mod_data("123") is None

    def test_get_sqlite_error_returns_none(self, service: Any) -> None:
        """sqlite3.Error in get_mod_data returns None."""
        with patch.object(
            service, "connection", side_effect=sqlite3.Error("read fail")
        ):
            assert service.get_mod_data("123") is None

    def test_get_unexpected_error_returns_none(self, service: Any) -> None:
        """Unexpected errors in get_mod_data return None."""
        with patch.object(service, "connection", side_effect=ValueError("unexpected")):
            assert service.get_mod_data("123") is None

    def test_get_update_error_ignored(self, service: Any) -> None:
        """Access time update error is caught and data still returned."""
        service.set_mod_data("123", {"name": "Mod"})

        with service.connection() as conn:
            row = conn.execute(
                "SELECT data_compressed, original_size, expires_at, "
                "data_checksum FROM mods WHERE workshop_id = ?",
                ("123",),
            ).fetchone()

        compressed_data, original_size, expires_at, stored_checksum = row
        mock_conn = MagicMock()
        mock_conn.row_factory = sqlite3.Row

        def execute_side_effect(query: str, params: tuple[Any, ...] = ()) -> Any:
            if "UPDATE" in query:
                raise sqlite3.Error("update fail")
            cursor = MagicMock()
            cursor.fetchone.return_value = (
                compressed_data,
                original_size,
                expires_at,
                stored_checksum,
            )
            return cursor

        mock_conn.execute.side_effect = execute_side_effect

        with patch.object(service, "connection") as mock_ctx:
            mock_ctx.return_value.__enter__.return_value = mock_conn
            result = service.get_mod_data("123")

        assert result == {"name": "Mod"}


class TestSetModData:
    """Tests for set_mod_data."""

    def test_set_returns_true_on_success(self, service: Any) -> None:
        """set_mod_data returns True on success."""
        assert service.set_mod_data("123", {"name": "Mod"}) is True

    def test_set_empty_workshop_id_returns_false(self, service: Any) -> None:
        """Empty workshop_id returns False."""
        assert service.set_mod_data("", {"name": "Mod"}) is False

    def test_set_empty_data_returns_false(self, service: Any) -> None:
        """Empty data returns False."""
        assert service.set_mod_data("123", {}) is False

    def test_set_invalid_ttl_returns_false(self, service: Any) -> None:
        """TTL <= 0 returns False."""
        assert service.set_mod_data("123", {"name": "Mod"}, ttl_seconds=0) is False
        assert service.set_mod_data("123", {"name": "Mod"}, ttl_seconds=-1) is False

    def test_set_sqlitedate_overwrite(self, service: Any) -> None:
        """Setting existing data overwrites previous value."""
        service.set_mod_data("123", {"name": "Old"})
        service.set_mod_data("123", {"name": "New"})
        assert service.get_mod_data("123") == {"name": "New"}

    def test_set_sqlite_error_returns_false(self, service: Any) -> None:
        """sqlite3.Error in set_mod_data returns False."""
        with patch.object(
            service, "connection", side_effect=sqlite3.Error("write fail")
        ):
            assert service.set_mod_data("123", {"name": "Mod"}) is False

    def test_set_unexpected_error_returns_false(self, service: Any) -> None:
        """Unexpected errors in set_mod_data return False."""
        with patch.object(service, "connection", side_effect=ValueError("unexpected")):
            assert service.set_mod_data("123", {"name": "Mod"}) is False


class TestCleanupExpiredEntries:
    """Tests for cleanup_expired_entries."""

    def test_cleanup_removes_expired(self, service: Any) -> None:
        """Expired entries are removed."""
        service.set_mod_data("123", {"name": "Mod"}, ttl_seconds=1)
        with service.connection() as conn:
            conn.execute("UPDATE mods SET expires_at = 0 WHERE workshop_id = '123'")
            conn.commit()

        count = service.cleanup_expired_entries()
        assert count == 1

    def test_cleanup_no_expired_returns_zero(self, service: Any) -> None:
        """No expired entries returns 0."""
        service.set_mod_data("123", {"name": "Mod"}, ttl_seconds=86400)
        assert service.cleanup_expired_entries() == 0

    def test_cleanup_sqlite_error_returns_zero(self, service: Any) -> None:
        """sqlite3.Error in cleanup returns 0."""
        with patch.object(
            service, "connection", side_effect=sqlite3.Error("cleanup fail")
        ):
            assert service.cleanup_expired_entries() == 0


class TestGetCacheStats:
    """Tests for get_cache_stats."""

    def test_stats_with_data(self, service: Any) -> None:
        """Stats are computed correctly when data exists."""
        service.set_mod_data("123", {"name": "Mod"}, ttl_seconds=86400)
        stats = service.get_cache_stats()
        assert stats["total_entries"] == 1
        assert stats["valid_entries"] == 1
        assert stats["expired_entries"] == 0
        assert stats["total_original_size"] > 0
        assert "oldest_entry" in stats
        assert "newest_entry" in stats

    def test_stats_empty_cache(self, service: Any) -> None:
        """Stats for empty cache return zeros."""
        stats = service.get_cache_stats()
        assert stats["total_entries"] == 0
        assert stats["valid_entries"] == 0
        assert stats["expired_entries"] == 0
        assert stats["total_original_size"] == 0
        assert stats["compression_ratio_percent"] == 0.0

    def test_stats_sqlite_error_returns_empty(self, service: Any) -> None:
        """sqlite3.Error returns empty dict."""
        with patch.object(
            service, "connection", side_effect=sqlite3.Error("stats fail")
        ):
            assert service.get_cache_stats() == {}


class TestSetModsBatch:
    """Tests for set_mods_batch."""

    def test_batch_stores_all_mods(self, service: Any) -> None:
        """Batch insert stores all mods."""
        mods = {
            "1": {"name": "Mod1"},
            "2": {"name": "Mod2"},
            "3": {"name": "Mod3"},
        }
        stats = service.set_mods_batch(mods)
        assert stats["total"] == 3
        assert stats["stored"] == 3
        assert stats["errors"] == 0
        assert stats["duration"] >= 0.0

    def test_batch_empty_returns_early(self, service: Any) -> None:
        """Empty mods dict returns immediately with zeros."""
        stats = service.set_mods_batch({})
        assert stats["total"] == 0
        assert stats["stored"] == 0

    def test_batch_individual_error_in_compression(self, service: Any) -> None:
        """Individual mod errors are counted without aborting batch."""
        with patch.object(
            ModsCacheService,
            "_compress_data",
            side_effect=ValueError("compress fail"),
        ):
            stats = service.set_mods_batch({"1": {"name": "Mod1"}})
        assert stats["total"] == 1
        assert stats["stored"] == 0
        assert stats["errors"] == 1

    def test_batch_sqlite_error(self, service: Any) -> None:
        """sqlite3.Error during batch sets errors to total."""
        with patch.object(
            service, "transaction", side_effect=sqlite3.Error("batch fail")
        ):
            stats = service.set_mods_batch({"1": {"name": "Mod"}})
        assert stats["errors"] == 1
        assert stats["stored"] == 0


class TestClearCache:
    """Tests for clear_cache."""

    def test_clear_removes_all_entries(self, service: Any) -> None:
        """clear_cache removes all entries."""
        service.set_mod_data("1", {"name": "Mod1"})
        service.set_mod_data("2", {"name": "Mod2"})

        assert service.clear_cache() is True

        with service.connection() as conn:
            count = conn.execute("SELECT COUNT(*) FROM mods").fetchone()[0]
            assert count == 0

    def test_clear_vacuum_error_handled(self, service: Any) -> None:
        """VACUUM failure in clear_cache is non-critical."""
        service.set_mod_data("1", {"name": "Mod"})
        call_count = [0]
        original_connection = service.connection

        def counting_connection() -> Any:
            call_count[0] += 1
            if call_count[0] > 1:
                raise sqlite3.Error("vacuum fail")
            return original_connection()

        with patch.object(service, "connection", side_effect=counting_connection):
            assert service.clear_cache() is True

    def test_clear_sqlite_error_returns_false(self, service: Any) -> None:
        """sqlite3.Error in clear_cache returns False."""
        with patch.object(
            service, "transaction", side_effect=sqlite3.Error("clear fail")
        ):
            assert service.clear_cache() is False


class TestExportToJson:
    """Tests for export_to_json."""

    def test_export_to_json(self, service: Any, tmp_path: Path) -> None:
        """Exported JSON contains mod data with correct structure."""
        service.set_mod_data("1", {"name": "Mod1"}, ttl_seconds=86400)
        service.set_mod_data("2", {"name": "Mod2"}, ttl_seconds=86400)

        output = tmp_path / "export.json"
        assert service.export_to_json(output) is True

        data = json.loads(output.read_text(encoding="utf-8"))
        assert "1" in data
        assert "2" in data
        assert data["1"]["value"] == {"name": "Mod1"}

    def test_export_empty_cache(self, service: Any, tmp_path: Path) -> None:
        """Exporting an empty cache produces valid JSON."""
        output = tmp_path / "export.json"
        assert service.export_to_json(output) is True
        data = json.loads(output.read_text(encoding="utf-8"))
        assert data == {}

    def test_export_handles_decompress_error(
        self, service: Any, tmp_path: Path
    ) -> None:
        """Corrupt entries are skipped during export."""
        mod_data = {"name": "Mod"}
        compressed, size = ModsCacheService._compress_data(
            {
                "workshop_id": "123",
                "cache_version": "1.0",
                "mod_data": mod_data,
            }
        )
        with service.connection() as conn:
            conn.execute(
                "INSERT INTO mods (workshop_id, data_compressed, original_size, "
                "expires_at, data_checksum) VALUES (?, ?, ?, ?, ?)",
                ("corrupt", b"bad data", 8, time.time() + 86400, "0" * 64),
            )
            conn.execute(
                "INSERT INTO mods (workshop_id, data_compressed, original_size, "
                "expires_at, data_checksum) VALUES (?, ?, ?, ?, ?)",
                ("good", compressed, size, time.time() + 86400, "x" * 64),
            )
            conn.commit()

        # Fix checksum for the good entry
        good_checksum = hashlib.sha256(compressed).hexdigest()
        with service.connection() as conn:
            conn.execute(
                "UPDATE mods SET data_checksum = ? WHERE workshop_id = 'good'",
                (good_checksum,),
            )
            conn.commit()

        output = tmp_path / "export.json"
        assert service.export_to_json(output) is True
        data = json.loads(output.read_text(encoding="utf-8"))
        assert "good" in data
        assert "corrupt" not in data

    def test_export_oserror_returns_false(self, service: Any, tmp_path: Path) -> None:
        """OSError during export returns False."""
        service.set_mod_data("1", {"name": "Mod"})
        with patch("builtins.open", side_effect=OSError("disk error")):
            assert service.export_to_json(tmp_path / "export.json") is False

    def test_export_legacy_format(self, service: Any, tmp_path: Path) -> None:
        """Export handles legacy format (data without mod_data wrapper)."""
        legacy_data = {"name": "Legacy Mod", "version": "1.0"}
        compressed, size = ModsCacheService._compress_data(legacy_data)
        checksum = hashlib.sha256(compressed).hexdigest()

        with service.connection() as conn:
            conn.execute(
                "INSERT INTO mods (workshop_id, data_compressed, original_size, "
                "expires_at, data_checksum) VALUES (?, ?, ?, ?, ?)",
                ("legacy", compressed, size, time.time() + 86400, checksum),
            )
            conn.commit()

        output = tmp_path / "export.json"
        assert service.export_to_json(output) is True

        data = json.loads(output.read_text(encoding="utf-8"))
        assert "legacy" in data
        assert data["legacy"]["value"] == legacy_data


class TestInvalidateCache:
    """Tests for invalidate_cache."""

    def test_invalidate_none_clears_cache(self, service: Any) -> None:
        """invalidate_cache(None) clears all entries."""
        service.set_mod_data("1", {"name": "Mod"})
        assert service.invalidate_cache() is True
        assert service.get_mod_data("1") is None

    def test_invalidate_mods_domain(self, service: Any) -> None:
        """invalidate_cache('mods') clears cache."""
        service.set_mod_data("1", {"name": "Mod"})
        assert service.invalidate_cache("mods") is True
        assert service.get_mod_data("1") is None

    def test_invalidate_mod_cache_domain(self, service: Any) -> None:
        """invalidate_cache('mod_cache') clears cache."""
        service.set_mod_data("1", {"name": "Mod"})
        assert service.invalidate_cache("mod_cache") is True
        assert service.get_mod_data("1") is None

    def test_invalidate_all_domain(self, service: Any) -> None:
        """invalidate_cache('all') clears cache."""
        service.set_mod_data("1", {"name": "Mod"})
        assert service.invalidate_cache("all") is True
        assert service.get_mod_data("1") is None

    def test_invalidate_unknown_domain_no_action(self, service: Any) -> None:
        """Unknown domain returns True without clearing cache."""
        service.set_mod_data("1", {"name": "Mod"})
        assert service.invalidate_cache("unknown") is True
        assert service.get_mod_data("1") == {"name": "Mod"}

    def test_invalidate_error_returns_false(self, service: Any) -> None:
        """Error during invalidation returns False."""
        with patch.object(service, "clear_cache", side_effect=ValueError("fail")):
            assert service.invalidate_cache() is False


class TestCreateTablesMigration:
    """Tests for _create_tables migration logic."""

    def test_migration_adds_checksum_column(self, tmp_path: Path) -> None:
        """ALTER TABLE migration adds data_checksum when missing."""
        cache_dir = tmp_path / "cache"
        cache_dir.mkdir()
        db_path = cache_dir / "mods.db"

        conn = sqlite3.connect(str(db_path))
        conn.execute("""
            CREATE TABLE mods (
                workshop_id TEXT PRIMARY KEY,
                data_compressed BLOB,
                original_size INTEGER,
                expires_at REAL,
                created_at REAL DEFAULT (julianday('now')),
                accessed_at REAL DEFAULT (julianday('now'))
            )
            """)
        conn.commit()
        conn.close()

        svc = ModsCacheService(cache_dir)
        with svc.connection() as conn:
            columns = [
                row[1] for row in conn.execute("PRAGMA table_info(mods)").fetchall()
            ]
            assert "data_checksum" in columns
        svc.close()


class TestDeleteModData:
    """Tests for ModsCacheService.delete_mod_data()."""

    def test_deletes_the_entry(self, service: ModsCacheService) -> None:
        """A cached mod is removed and no longer returned."""
        service.set_mod_data("12345", {"file_size": 1000})
        assert service.get_mod_data("12345") is not None

        assert service.delete_mod_data("12345") is True

        assert service.get_mod_data("12345") is None

    def test_deleting_an_absent_entry_is_not_an_error(
        self, service: ModsCacheService
    ) -> None:
        """Deleting an unknown mod succeeds."""
        assert service.delete_mod_data("99999") is True

    def test_rejects_an_empty_id(self, service: ModsCacheService) -> None:
        """An empty workshop ID is rejected."""
        assert service.delete_mod_data("") is False

    def test_sqlite_error_returns_false(self, service: ModsCacheService) -> None:
        """A sqlite failure while deleting is reported as False."""
        with patch.object(service, "connection", side_effect=sqlite3.Error("boom")):
            assert service.delete_mod_data("12345") is False

    def test_unexpected_error_returns_false(self, service: ModsCacheService) -> None:
        """A non-sqlite failure while deleting is reported as False."""
        with patch.object(service, "connection", side_effect=OSError("boom")):
            assert service.delete_mod_data("12345") is False


class TestVerifyIntegrity:
    """Tests for ModsCacheService._verify_integrity."""

    def test_corrupt_database_is_recreated(self, service: ModsCacheService) -> None:
        """A failed integrity check recreates the DB and stays usable."""
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = ("corrupt",)

        service._verify_integrity(conn)

        conn.close.assert_called_once()
        # The recreated database still accepts writes and reads.
        service.set_mod_data("12345", {"name": "Mod"})
        assert service.get_mod_data("12345") == {"name": "Mod"}

    def test_sqlite_error_does_not_recreate(self, service: ModsCacheService) -> None:
        """An unverifiable database logs a warning and keeps the file."""
        conn = MagicMock()
        conn.execute.side_effect = sqlite3.Error("boom")

        with patch.object(service, "_recreate_database") as recreate:
            service._verify_integrity(conn)

        recreate.assert_not_called()


class TestRecreateDatabase:
    """Tests for ModsCacheService._recreate_database."""

    def test_recreates_file_and_sidecars(self, service: ModsCacheService) -> None:
        """Corrupt files (db, wal, shm) are replaced by a working database."""
        db_path = service.db_path
        for suffix in ("", "-wal", "-shm"):
            Path(str(db_path) + suffix).write_bytes(b"garbage")

        service._recreate_database()

        assert db_path.exists()
        service.set_mod_data("12345", {"name": "Mod"})
        assert service.get_mod_data("12345") == {"name": "Mod"}


class TestDecompressDataGuards:
    """Tests for the decompression size/stream guards in _decompress_data."""

    def test_truncated_stream_raises_value_error(self) -> None:
        """A gzip payload cut before its end is rejected."""
        compressed, size = ModsCacheService._compress_data({"key": "value"})

        with pytest.raises(ValueError, match="maximum size"):
            ModsCacheService._decompress_data(compressed[:-5], size)

    def test_oversized_payload_raises_value_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A payload decompressing past the cap is rejected."""
        monkeypatch.setattr(ModsCacheService, "MAX_DECOMPRESSED_SIZE", 10)
        compressed, size = ModsCacheService._compress_data({"key": "a" * 100})

        with pytest.raises(ValueError, match="maximum size"):
            ModsCacheService._decompress_data(compressed, size)

    def test_trailing_bytes_after_stream_are_rejected(self) -> None:
        """Extra bytes appended after a valid gzip stream are rejected."""
        compressed, size = ModsCacheService._compress_data({"key": "value"})

        with pytest.raises(ValueError, match="maximum size"):
            ModsCacheService._decompress_data(compressed + b"junk", size)
