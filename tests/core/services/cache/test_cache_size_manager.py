"""
Tests for cache size management and LRU eviction.
"""

import shutil
import sqlite3
import tempfile
import time as time_module
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from core.services.cache.cache_size_manager import (
    CacheConfig,
    CacheSizeInfo,
    CacheSizeManager,
    EvictionPolicy,
)


@pytest.fixture(autouse=True)
def _cleanup_mkdtemp_dirs(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[None]:
    """Remove every directory created via ``tempfile.mkdtemp`` during a test."""
    created: list[str] = []
    real_mkdtemp: Callable[..., str] = tempfile.mkdtemp

    def tracking_mkdtemp(*args: Any, **kwargs: Any) -> str:
        path = real_mkdtemp(*args, **kwargs)
        created.append(path)
        return path

    monkeypatch.setattr(tempfile, "mkdtemp", tracking_mkdtemp)
    yield
    for path in created:
        shutil.rmtree(path, ignore_errors=True)


class TestCacheSizeManager:
    """Tests for CacheSizeManager functionality."""

    def setup_method(self) -> None:
        """Set up test environment."""
        self.temp_dir = tempfile.mkdtemp()
        self.cache_dir = Path(self.temp_dir)

        # Create test database
        self.db_path = self.cache_dir / "test_cache.db"
        self._create_test_database()

        # Create size manager with small limits for testing
        self.config = CacheConfig(
            max_size_mb=1.0,  # 1MB limit
            max_entries=10,  # 10 entries limit
            cleanup_threshold=0.8,
            eviction_policy=EvictionPolicy.LRU,
        )
        self.size_manager = CacheSizeManager(self.cache_dir, self.config)

    def _create_test_database(self) -> None:
        """Create a test database with sample data."""
        with sqlite3.connect(self.db_path) as conn:
            # Create servers table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS servers (
                    cache_key TEXT PRIMARY KEY,
                    data_compressed BLOB,
                    original_size INTEGER,
                    created_at REAL DEFAULT (julianday('now')),
                    accessed_at REAL DEFAULT (julianday('now')),
                    expires_at REAL
                )
            """)

            # Insert test data
            test_data = [
                ("key1", b"data1", 1000, 1.0, 2.0),
                ("key2", b"data2", 2000, 1.5, 2.5),
                ("key3", b"data3", 1500, 2.0, 3.0),
            ]

            for cache_key, data, size, created, accessed in test_data:
                conn.execute(
                    """
                    INSERT INTO servers
                    (cache_key, data_compressed, original_size, created_at, accessed_at, expires_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (cache_key, data, size, created, accessed, accessed),
                )

            conn.commit()

    def test_get_cache_size_info(self) -> None:
        """Test getting cache size information."""
        size_info = self.size_manager.get_cache_size_info("servers", self.db_path)

        assert isinstance(size_info, CacheSizeInfo)
        assert size_info.cache_type == "servers"
        assert size_info.current_entries == 3
        assert size_info.max_size_mb == 1.0
        assert size_info.max_entries == 10
        assert size_info.utilization_percent > 0.0

    def test_check_size_limits_within_limits(self) -> None:
        """Test size limits check when within limits."""
        # Small database should be within limits
        assert self.size_manager.check_size_limits("servers", self.db_path) is True

    def test_check_size_limits_exceeds_limits(self) -> None:
        """Test size limits check when exceeding limits."""
        # Create a database that exceeds limits
        large_db_path = self.cache_dir / "large_cache.db"
        with sqlite3.connect(large_db_path) as conn:
            conn.execute("""
                CREATE TABLE servers (
                    cache_key TEXT PRIMARY KEY,
                    data_compressed BLOB,
                    original_size INTEGER,
                    created_at REAL DEFAULT (julianday('now')),
                    accessed_at REAL DEFAULT (julianday('now'))
                )
            """)

            # Insert many large entries
            for i in range(15):  # More than max_entries
                large_data = b"x" * 100000  # 100KB per entry
                conn.execute(
                    """
                    INSERT INTO servers
                    (cache_key, data_compressed, original_size)
                    VALUES (?, ?, ?)
                    """,
                    (f"key{i}", large_data, len(large_data)),
                )
            conn.commit()

        # Should exceed limits
        assert self.size_manager.check_size_limits("servers", large_db_path) is False

    def test_enforce_size_limits_lru_eviction(self) -> None:
        """Test LRU eviction when enforcing size limits."""
        # Create database that needs eviction
        large_db_path = self.cache_dir / "eviction_test.db"
        with sqlite3.connect(large_db_path) as conn:
            conn.execute("""
                CREATE TABLE servers (
                    cache_key TEXT PRIMARY KEY,
                    data_compressed BLOB,
                    original_size INTEGER,
                    created_at REAL DEFAULT (julianday('now')),
                    accessed_at REAL DEFAULT (julianday('now'))
                )
            """)

            # Insert entries with different access times
            base_time = 1.0
            for i in range(12):  # More than max_entries
                access_time = base_time + i * 0.1
                data = f"data{i}".encode()
                conn.execute(
                    """
                    INSERT INTO servers
                    (cache_key, data_compressed, original_size, accessed_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (f"key{i}", data, len(data), access_time),
                )
            conn.commit()

        # Enforce limits
        stats = self.size_manager.enforce_size_limits("servers", large_db_path)

        assert stats["evicted_entries"] > 0
        assert stats["freed_space_mb"] > 0.0
        assert stats["eviction_policy"] == "lru"

        # Verify remaining entries are within limits
        size_info = self.size_manager.get_cache_size_info("servers", large_db_path)
        assert size_info.current_entries <= self.config.max_entries * 0.8

    def test_enforce_size_limits_freed_space_is_real(self) -> None:
        """freed_space_mb reflects the evicted rows' original_size payload."""
        db_path = self.cache_dir / "freed_real.db"
        one_mb = 1024 * 1024
        with sqlite3.connect(db_path) as conn:
            conn.execute("""
                CREATE TABLE servers (
                    cache_key TEXT PRIMARY KEY,
                    data_compressed BLOB,
                    original_size INTEGER,
                    created_at REAL DEFAULT (julianday('now')),
                    accessed_at REAL DEFAULT (julianday('now'))
                )
            """)
            for i in range(12):  # max_entries=10 -> keep 8, evict 4
                conn.execute(
                    """
                    INSERT INTO servers
                    (cache_key, data_compressed, original_size, accessed_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (f"key{i}", b"x", one_mb, 1.0 + i * 0.1),
                )
            conn.commit()

        stats = self.size_manager.enforce_size_limits("servers", db_path)

        assert stats["evicted_entries"] == 4
        # 4 evicted rows x 1 MiB of original payload
        assert 3.5 < stats["freed_space_mb"] <= 4.5

    def test_different_eviction_policies(self) -> None:
        """Test different eviction policies."""
        # Test FIFO policy
        fifo_config = CacheConfig(
            max_size_mb=1.0, max_entries=5, eviction_policy=EvictionPolicy.FIFO
        )
        fifo_manager = CacheSizeManager(self.cache_dir, fifo_config)

        # Create database for FIFO test
        fifo_db_path = self.cache_dir / "fifo_test.db"
        with sqlite3.connect(fifo_db_path) as conn:
            conn.execute("""
                CREATE TABLE servers (
                    cache_key TEXT PRIMARY KEY,
                    data_compressed BLOB,
                    original_size INTEGER,
                    created_at REAL DEFAULT (julianday('now')),
                    accessed_at REAL DEFAULT (julianday('now'))
                )
            """)

            # Insert entries with different creation times
            for i in range(8):
                created_time = 1.0 + i * 0.1
                data = f"data{i}".encode()
                conn.execute(
                    """
                    INSERT INTO servers
                    (cache_key, data_compressed, original_size, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (f"key{i}", data, len(data), created_time),
                )
            conn.commit()

        # Enforce FIFO limits
        stats = fifo_manager.enforce_size_limits("servers", fifo_db_path)

        assert stats["evicted_entries"] > 0
        assert stats["eviction_policy"] == "fifo"

    def test_ttl_eviction_policy(self) -> None:
        """Test TTL-only eviction policy."""
        ttl_config = CacheConfig(
            max_size_mb=1.0, max_entries=10, eviction_policy=EvictionPolicy.TTL
        )
        ttl_manager = CacheSizeManager(self.cache_dir, ttl_config)

        # Create database with expired entries using real timestamps
        ttl_db_path = self.cache_dir / "ttl_test.db"
        current_time = time_module.time()

        # Calculate Julian day values
        # Expired: 1 day ago
        expired_julian = (current_time - 86400) / 86400.0 + 2440587.5
        # Valid: 1 day from now
        valid_julian = (current_time + 86400) / 86400.0 + 2440587.5

        with sqlite3.connect(ttl_db_path) as conn:
            conn.execute("""
                CREATE TABLE servers (
                    cache_key TEXT PRIMARY KEY,
                    data_compressed BLOB,
                    original_size INTEGER,
                    expires_at REAL
                )
            """)

            # Insert expired entries (3 entries)
            for i in range(3):
                data = f"expired_data{i}".encode()
                conn.execute(
                    """
                    INSERT INTO servers
                    (cache_key, data_compressed, original_size, expires_at)
                    VALUES (?, ?, ?, ?)
                """,
                    (f"expired_key{i}", data, len(data), expired_julian),
                )

            # Insert non-expired entries (2 entries)
            for i in range(2):
                data = f"valid_data{i}".encode()
                conn.execute(
                    """
                    INSERT INTO servers
                    (cache_key, data_compressed, original_size, expires_at)
                    VALUES (?, ?, ?, ?)
                """,
                    (f"valid_key{i}", data, len(data), valid_julian),
                )

            conn.commit()

        # Enforce TTL limits - should only evict expired entries
        stats = ttl_manager.enforce_size_limits("servers", ttl_db_path)

        # Should only evict expired entries (3)
        assert stats["evicted_entries"] == 3
        assert stats["eviction_policy"] == "ttl"

    def test_mods_cache_size_info(self) -> None:
        """Test size info for mods cache."""
        mods_db_path = self.cache_dir / "mods.db"
        with sqlite3.connect(mods_db_path) as conn:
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

            # Insert test data
            test_mods = [
                ("123456", b"mod_data_1", 5000, 2.0),
                ("789012", b"mod_data_2", 3000, 3.0),
            ]

            for workshop_id, data, size, expires in test_mods:
                conn.execute(
                    """
                    INSERT INTO mods
                    (workshop_id, data_compressed, original_size, expires_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (workshop_id, data, size, expires),
                )
            conn.commit()

        size_info = self.size_manager.get_cache_size_info("mods", mods_db_path)

        assert size_info.cache_type == "mods"
        assert size_info.current_entries == 2
        assert size_info.current_size_mb > 0.0


class TestCacheSizeManagerRemainingBranches:
    """Branches missed by earlier tests."""

    def _manager(self, policy: EvictionPolicy = EvictionPolicy.LRU) -> CacheSizeManager:
        config = CacheConfig(
            max_size_mb=1.0,
            max_entries=10,
            cleanup_threshold=0.8,
            eviction_policy=policy,
        )
        return CacheSizeManager(Path(tempfile.mkdtemp()), config)

    def _db(self, name: str, ddl: str, rows: list[tuple[object, ...]]) -> Path:
        db = Path(tempfile.mkdtemp()) / name
        with sqlite3.connect(db) as conn:
            conn.execute(ddl)
            conn.executemany(
                "INSERT INTO servers (cache_key, data_compressed, original_size, "
                "created_at, accessed_at, expires_at) VALUES (?,?,?,?,?,?)",
                rows,
            )
            conn.commit()
        return db

    def test_validate_cache_type_invalid(self) -> None:
        import pytest

        mgr = self._manager()
        with pytest.raises(ValueError, match="Invalid cache type"):
            mgr.enforce_size_limits("bogus", Path("/tmp/x.db"))

    def test_get_size_info_unknown_type(self) -> None:
        import pytest

        mgr = self._manager()
        db = Path(tempfile.mkdtemp()) / "u.db"
        with sqlite3.connect(db) as conn:
            conn.execute("CREATE TABLE servers (cache_key TEXT)")
        with pytest.raises(ValueError, match="Invalid cache type"):
            mgr.get_cache_size_info("unknown_type", db)

    def test_get_size_info_sqlite_error(self) -> None:
        import pytest

        from core.utils.cache_exceptions import CacheConnectionError

        mgr = self._manager()
        # path is a directory -> sqlite3.connect fails
        with pytest.raises(CacheConnectionError):
            mgr.get_cache_size_info("servers", Path(tempfile.mkdtemp()))

    def test_ttl_eviction_unix_expires_at(self) -> None:
        import time as _t

        mgr = self._manager(EvictionPolicy.TTL)
        now = _t.time()
        db = self._db(
            "ttl_unix.db",
            "CREATE TABLE servers (cache_key TEXT PRIMARY KEY, "
            "data_compressed BLOB, original_size INTEGER, created_at REAL, "
            "accessed_at REAL, expires_at REAL)",
            [
                ("old", b"x", 1, now, now, 100.0),  # small -> unix branch, expired
                ("new", b"y", 1, now, now, 200.0),  # small -> unix branch, expired too
            ],
        )
        stats = mgr.enforce_size_limits("servers", db)
        # both unix-style expires_at (100, 200) < time.time() -> deleted
        assert stats["evicted_entries"] == 2
        assert stats["eviction_policy"] == "ttl"

    def test_ttl_eviction_julian_expires_at(self) -> None:
        import time as _t

        mgr = self._manager(EvictionPolicy.TTL)
        julian_now = _t.time() / 86400.0 + 2440587.5
        db = self._db(
            "ttl_julian.db",
            "CREATE TABLE servers (cache_key TEXT PRIMARY KEY, "
            "data_compressed BLOB, original_size INTEGER, created_at REAL, "
            "accessed_at REAL, expires_at REAL)",
            [
                ("old", b"x", 1, julian_now, julian_now, julian_now - 10),
                ("new", b"y", 1, julian_now, julian_now, julian_now + 100000),
            ],
        )
        stats = mgr.enforce_size_limits("servers", db)
        assert stats["evicted_entries"] == 1

    def test_ttl_eviction_no_expires_column_fallback(
        self,
    ) -> None:
        mgr = self._manager(EvictionPolicy.TTL)
        db = Path(tempfile.mkdtemp()) / "noexp.db"
        old = 1.0
        with sqlite3.connect(db) as conn:
            conn.execute(
                "CREATE TABLE servers (cache_key TEXT PRIMARY KEY, "
                "data_compressed BLOB, original_size INTEGER, "
                "created_at REAL, accessed_at REAL)"
            )
            conn.execute(
                "INSERT INTO servers VALUES ('k', X'01', 1, ?, ?)",
                (old, old),
            )
            conn.commit()
        stats = mgr.enforce_size_limits("servers", db)
        # created_at fallback deletes old julian-comparable entry or not;
        # just verify no crash and stats shape
        assert "evicted_entries" in stats

    def test_lru_fallback_created_at(self) -> None:
        config = CacheConfig(
            max_size_mb=0.0001,
            max_entries=1,
            eviction_policy=EvictionPolicy.LRU,
        )
        mgr2 = CacheSizeManager(Path(tempfile.mkdtemp()), config)
        db = Path(tempfile.mkdtemp()) / "lru_fb.db"
        with sqlite3.connect(db) as conn:
            conn.execute(
                "CREATE TABLE servers (cache_key TEXT PRIMARY KEY, "
                "data_compressed BLOB, original_size INTEGER, "
                "created_at REAL)"
            )
            for i in range(4):
                conn.execute(
                    "INSERT INTO servers VALUES (?, X'01', 1, ?)",
                    (f"k{i}", 1.0 + i),
                )
            conn.commit()
        stats = mgr2.enforce_size_limits("servers", db)
        assert "evicted_entries" in stats

    def test_enforce_sqlite_error(self) -> None:
        import pytest

        from core.utils.cache_exceptions import CacheConnectionError

        mgr = self._manager()
        with pytest.raises(CacheConnectionError):
            mgr.enforce_size_limits("servers", Path(tempfile.mkdtemp()))

    def test_ttl_all_null_expires_at(self) -> None:
        mgr = self._manager(EvictionPolicy.TTL)
        db = Path(tempfile.mkdtemp()) / "null_exp.db"
        with sqlite3.connect(db) as conn:
            conn.execute(
                "CREATE TABLE servers (cache_key TEXT PRIMARY KEY, " "expires_at REAL)"
            )
            conn.execute("INSERT INTO servers VALUES ('k', NULL)")
            conn.commit()
        stats = mgr.enforce_size_limits("servers", db)
        assert stats["evicted_entries"] == 0

    def test_ttl_no_expires_falls_back_accessed_at(self) -> None:
        mgr = self._manager(EvictionPolicy.TTL)
        db = Path(tempfile.mkdtemp()) / "acc.db"
        with sqlite3.connect(db) as conn:
            conn.execute(
                "CREATE TABLE servers (cache_key TEXT PRIMARY KEY, " "accessed_at REAL)"
            )
            conn.execute("INSERT INTO servers VALUES ('k', 1.0)")
            conn.commit()
        stats = mgr.enforce_size_limits("servers", db)
        assert "evicted_entries" in stats

    def test_ttl_no_time_columns_select_zero(self) -> None:
        mgr = self._manager(EvictionPolicy.TTL)
        db = Path(tempfile.mkdtemp()) / "notime.db"
        with sqlite3.connect(db) as conn:
            conn.execute("CREATE TABLE servers (cache_key TEXT PRIMARY KEY)")
            conn.execute("INSERT INTO servers VALUES ('k')")
            conn.commit()
        stats = mgr.enforce_size_limits("servers", db)
        assert stats["evicted_entries"] == 0

    def test_lru_empty_table_no_entries_to_keep(self) -> None:
        # tiny max_size -> needs_cleanup true even for empty table
        config = CacheConfig(
            max_size_mb=0.00001,
            max_entries=10,
            eviction_policy=EvictionPolicy.LRU,
        )
        mgr = CacheSizeManager(Path(tempfile.mkdtemp()), config)
        db = Path(tempfile.mkdtemp()) / "empty_lru.db"
        with sqlite3.connect(db) as conn:
            conn.execute(
                "CREATE TABLE servers (cache_key TEXT PRIMARY KEY, " "accessed_at REAL)"
            )
            conn.commit()
        stats = mgr.enforce_size_limits("servers", db)
        assert stats["evicted_entries"] == 0
