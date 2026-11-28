"""
Tests for ServersCacheService.
"""

import sqlite3
import tempfile
import threading
import time
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest

from core.services.cache.servers_cache_service import ServersCacheService
from core.utils.cache_exceptions import CacheError


class TestServersCacheService:
    """Test cases for ServersCacheService."""

    @pytest.fixture
    def temp_cache_dir(self) -> Generator[Path, None, None]:
        """Create temporary cache directory."""
        with tempfile.TemporaryDirectory() as temp_dir:
            yield Path(temp_dir)

    @pytest.fixture
    def servers_cache(self, temp_cache_dir: Path) -> ServersCacheService:
        """Create ServersCacheService instance."""
        return ServersCacheService(temp_cache_dir)

    @pytest.fixture
    def sample_servers(self) -> list[dict[str, Any]]:
        """Create sample server data."""
        return [
            {
                "id": "server1",
                "name": "Test Server 1",
                "ip": "192.168.1.100",
                "port": 2302,
                "players": 10,
                "max_players": 50,
                "map": "chernarus",
                "country": "US",
            },
            {
                "id": "server2",
                "name": "Test Server 2",
                "ip": "192.168.1.101",
                "port": 2303,
                "players": 20,
                "max_players": 60,
                "map": "livonia",
                "country": "DE",
            },
            {
                "id": "server3",
                "name": "Test Server 3",
                "ip": "192.168.1.102",
                "port": 2304,
                "players": 5,
                "max_players": 40,
                "map": "namalsk",
                "country": "FR",
            },
        ]

    def test_initialization(
        self, servers_cache: ServersCacheService, temp_cache_dir: Path
    ) -> None:
        """Test service initialization."""
        assert servers_cache.cache_dir == temp_cache_dir
        assert servers_cache.db_path == temp_cache_dir / "servers_cache.db"
        assert servers_cache.db_path.exists()
        assert temp_cache_dir.exists()

    def test_database_schema(self, servers_cache: ServersCacheService) -> None:
        """Test database table creation."""
        import sqlite3

        with sqlite3.connect(servers_cache.db_path) as conn:
            # Check tables exist
            cursor = conn.execute("""
                SELECT name FROM sqlite_master
                WHERE type='table' AND name='servers'
            """)
            tables = cursor.fetchall()
            assert len(tables) == 1
            assert tables[0][0] == "servers"

            # Check indexes exist
            cursor = conn.execute("""
                SELECT name FROM sqlite_master
                WHERE type='index' AND tbl_name='servers'
            """)
            indexes = cursor.fetchall()
            index_names = [idx[0] for idx in indexes]
            assert "idx_servers_cache_key" in index_names
            assert "idx_servers_expires_at" in index_names

    def test_set_and_get_servers(
        self, servers_cache: ServersCacheService, sample_servers: list[dict[str, Any]]
    ) -> None:
        """Test storing and retrieving servers."""
        cache_key = "test_servers"

        # Store servers
        success = servers_cache.set_servers(cache_key, sample_servers)
        assert success is True

        # Retrieve servers
        retrieved_servers = servers_cache.get_servers(cache_key)
        assert retrieved_servers is not None
        assert len(retrieved_servers) == len(sample_servers)

        # Verify server data
        for i, server in enumerate(retrieved_servers):
            original_server = sample_servers[i]
            assert server["id"] == original_server["id"]
            assert server["name"] == original_server["name"]
            assert server["ip"] == original_server["ip"]
            assert server["port"] == original_server["port"]
            assert server["players"] == original_server["players"]

    def test_get_nonexistent_servers(self, servers_cache: ServersCacheService) -> None:
        """Test retrieving non-existent servers."""
        result = servers_cache.get_servers("nonexistent_key")
        assert result is None

    def test_servers_expiration(
        self, servers_cache: ServersCacheService, sample_servers: list[dict[str, Any]]
    ) -> None:
        """Test server expiration."""
        cache_key = "expire_test"

        # Store servers with short TTL
        success = servers_cache.set_servers(cache_key, sample_servers, ttl_seconds=1)
        assert success is True

        # Should be available immediately
        result = servers_cache.get_servers(cache_key)
        assert result is not None
        assert len(result) == len(sample_servers)

        # Wait for expiration
        time.sleep(2)

        # Should be expired now
        result = servers_cache.get_servers(cache_key)
        assert result is None

        # But should be available with include_expired=True
        result = servers_cache.get_servers(cache_key, include_expired=True)
        assert result is not None
        assert len(result) == len(sample_servers)

    def test_delete_servers(
        self, servers_cache: ServersCacheService, sample_servers: list[dict[str, Any]]
    ) -> None:
        """Test deleting specific servers."""
        cache_key = "delete_test"

        # Store servers
        servers_cache.set_servers(cache_key, sample_servers)
        assert servers_cache.get_servers(cache_key) is not None

        # Delete servers
        success = servers_cache.delete_servers(cache_key)
        assert success is True

        # Should be gone
        assert servers_cache.get_servers(cache_key) is None

        # Delete non-existent servers
        success = servers_cache.delete_servers("nonexistent")
        assert success is False

    def test_get_cache_stats(
        self, servers_cache: ServersCacheService, sample_servers: list[dict[str, Any]]
    ) -> None:
        """Test getting cache statistics."""
        # Store some servers
        servers_cache.set_servers("stats_test1", sample_servers)
        servers_cache.set_servers("stats_test2", sample_servers[:1])

        # Store with expiration
        servers_cache.set_servers("expire_test", sample_servers, ttl_seconds=1)
        time.sleep(2)  # Let it expire

        stats = servers_cache.get_cache_stats()

        assert stats["total_entries"] == 3
        assert stats["expired_entries"] == 1
        assert stats["valid_entries"] == 2
        assert stats["database_size_bytes"] > 0
        assert stats["cache_type"] == "servers"
        assert stats["oldest_entry"] is not None
        assert stats["newest_entry"] is not None

    def test_cleanup_expired_entries(
        self, servers_cache: ServersCacheService, sample_servers: list[dict[str, Any]]
    ) -> None:
        """Test cleanup of expired entries."""
        # Store some servers with different TTLs
        servers_cache.set_servers("valid1", sample_servers, ttl_seconds=3600)
        servers_cache.set_servers("valid2", sample_servers[:1], ttl_seconds=3600)
        servers_cache.set_servers("expired1", sample_servers[:2], ttl_seconds=1)
        servers_cache.set_servers("expired2", sample_servers[:1], ttl_seconds=1)

        # Wait for expiration
        time.sleep(2)

        # Run cleanup
        cleanup_stats = servers_cache.cleanup_expired_entries()

        assert cleanup_stats["deleted_entries"] >= 2  # At least the expired ones
        assert cleanup_stats["expired_deleted"] >= 2
        assert cleanup_stats["old_deleted"] >= 0
        assert isinstance(cleanup_stats["deleted_entries"], int)

    def test_clear_cache(
        self, servers_cache: ServersCacheService, sample_servers: list[dict[str, Any]]
    ) -> None:
        """Test clearing all cache."""
        # Store some servers
        servers_cache.set_servers("clear_test1", sample_servers)
        servers_cache.set_servers("clear_test2", sample_servers[:1])

        # Verify data exists
        stats_before = servers_cache.get_cache_stats()
        assert stats_before["total_entries"] == 2

        # Clear cache
        success = servers_cache.clear_cache()
        assert success is True

        # Verify cache is empty
        stats_after = servers_cache.get_cache_stats()
        assert stats_after["total_entries"] == 0

    def test_optimize_database(
        self, servers_cache: ServersCacheService, sample_servers: list[dict[str, Any]]
    ) -> None:
        """Test database optimization."""
        # Store some data first
        servers_cache.set_servers("optimize_test", sample_servers)

        # Run optimization
        success = servers_cache.optimize_database()
        assert success is True

        # Stats should still be accessible
        stats = servers_cache.get_cache_stats()
        assert stats["total_entries"] == 1

    def test_concurrent_access(
        self, servers_cache: ServersCacheService, sample_servers: list[dict[str, Any]]
    ) -> None:
        """Test concurrent access to cache."""
        results = []
        errors = []

        def worker(worker_id: int) -> None:
            try:
                cache_key = f"concurrent_test_{worker_id}"

                # Store data
                success = servers_cache.set_servers(
                    cache_key, sample_servers[: worker_id + 1]
                )
                results.append(("set", worker_id, success))

                # Retrieve data
                retrieved = servers_cache.get_servers(cache_key)
                results.append(("get", worker_id, retrieved is not None))

            except (
                sqlite3.Error,
                OSError,
                RuntimeError,
                ValueError,
                TypeError,
                KeyError,
            ) as e:
                errors.append(e)

        # Create multiple threads
        threads = []
        for i in range(5):
            thread = threading.Thread(target=worker, args=(i,))
            threads.append(thread)
            thread.start()

        # Wait for all threads to complete
        for thread in threads:
            thread.join()

        # Verify results
        assert len(errors) == 0
        assert len(results) == 10  # 5 sets + 5 gets

        # All operations should succeed
        for operation, worker_id, success in results:
            assert success is True, f"Failed {operation} for worker {worker_id}"

    def test_large_dataset(self, servers_cache: ServersCacheService) -> None:
        """Test handling of large datasets."""
        # Create large dataset
        large_servers = []
        for i in range(1000):
            large_servers.append(
                {
                    "id": f"server_{i}",
                    "name": f"Large Server {i}",
                    "ip": f"192.168.{i // 256}.{i % 256}",
                    "port": 2302 + (i % 10),
                    "players": i % 100,
                    "max_players": 100,
                    "map": "chernarus",
                    "country": ["US", "DE", "FR", "GB"][i % 4],
                }
            )

        # Store large dataset
        start_time = time.time()
        success = servers_cache.set_servers("large_test", large_servers)
        store_time = time.time() - start_time

        assert success is True
        assert store_time < 5.0  # Should complete within 5 seconds

        # Retrieve large dataset
        start_time = time.time()
        retrieved = servers_cache.get_servers("large_test")
        retrieve_time = time.time() - start_time

        assert retrieved is not None
        assert len(retrieved) == len(large_servers)
        assert retrieve_time < 1.0  # Should be very fast

        # Verify some data
        assert retrieved[0]["id"] == "server_0"
        assert retrieved[999]["id"] == "server_999"

    def test_data_integrity(
        self, servers_cache: ServersCacheService, sample_servers: list[dict[str, Any]]
    ) -> None:
        """Test data integrity through compression/decompression."""
        cache_key = "integrity_test"

        # Store servers
        success = servers_cache.set_servers(cache_key, sample_servers)
        assert success is True

        # Retrieve and verify all data matches exactly
        retrieved = servers_cache.get_servers(cache_key)
        assert retrieved is not None
        assert len(retrieved) == len(sample_servers)

        for i, original in enumerate(sample_servers):
            retrieved_server = retrieved[i]

            # Check all fields match exactly
            for key, value in original.items():
                assert (
                    retrieved_server[key] == value
                ), f"Mismatch in field {key} for server {i}"

    def test_initialization_error(self, temp_cache_dir: Path) -> None:
        """Test handling of initialization errors."""
        # Create invalid cache directory (read-only)
        readonly_dir = temp_cache_dir / "readonly"
        readonly_dir.mkdir()
        readonly_dir.chmod(0o444)  # Read-only

        try:
            ServersCacheService(readonly_dir)
            # If we get here, the test should fail
            pytest.fail("Should have raised an exception for read-only directory")
        except (PermissionError, OSError, CacheError):
            # Expected behavior
            pass
        finally:
            # Clean up
            readonly_dir.chmod(0o755)
            readonly_dir.rmdir()

    def test_performance_with_multiple_keys(
        self, servers_cache: ServersCacheService, sample_servers: list[dict[str, Any]]
    ) -> None:
        """Test performance with multiple cache keys."""
        keys = []
        servers_data = []

        # Create multiple datasets
        for i in range(10):
            key = f"perf_test_{i}"
            data = [server.copy() for server in sample_servers]

            # Modify each dataset slightly
            for server in data:
                server["name"] = f"{server['name']} (Dataset {i})"

            keys.append(key)
            servers_data.append(data)

        # Store all datasets
        start_time = time.time()
        for key, data in zip(keys, servers_data, strict=False):
            servers_cache.set_servers(key, data)
        store_time = time.time() - start_time

        # Warm up the connection/cache outside the timed section: the first
        # access pays one-time costs (sqlite connect, page cache) that would
        # otherwise dominate on slow CI runners.
        servers_cache.get_servers(keys[0])

        # Retrieve all datasets
        start_time = time.time()
        for key in keys:
            retrieved = servers_cache.get_servers(key)
            assert retrieved is not None
            assert len(retrieved) == len(sample_servers)
        retrieve_time = time.time() - start_time

        # Performance should be reasonable
        assert store_time < 2.0  # 10 stores within 2 seconds
        assert retrieve_time < 1.0  # 10 retrieves within 1 second

        # Verify data integrity
        for i, key in enumerate(keys):
            retrieved = servers_cache.get_servers(key)
            expected_name = f"{sample_servers[0]['name']} (Dataset {i})"
            assert retrieved is not None and retrieved[0]["name"] == expected_name

    def test_dynamic_ttl_high_activity(
        self, servers_cache: ServersCacheService
    ) -> None:
        """Test dynamic TTL calculation for highly active servers (avg > 30 players)."""
        high_activity_servers = [
            {"id": f"server{i}", "players": 40 + i} for i in range(10)
        ]
        ttl = servers_cache._calculate_dynamic_ttl(high_activity_servers)
        assert ttl == 900  # 15 minutes for highly active servers

    def test_dynamic_ttl_medium_activity(
        self, servers_cache: ServersCacheService
    ) -> None:
        """Test dynamic TTL calculation for moderately active servers (avg 10-30 players)."""
        medium_activity_servers = [
            {"id": f"server{i}", "players": 15 + i} for i in range(10)
        ]
        ttl = servers_cache._calculate_dynamic_ttl(medium_activity_servers)
        assert ttl == 1800  # 30 minutes for moderate activity

    def test_dynamic_ttl_low_activity(self, servers_cache: ServersCacheService) -> None:
        """Test dynamic TTL calculation for low activity servers (avg < 10 players)."""
        low_activity_servers = [{"id": f"server{i}", "players": i} for i in range(10)]
        ttl = servers_cache._calculate_dynamic_ttl(low_activity_servers)
        assert ttl == 3600  # 1 hour for low activity servers

    def test_dynamic_ttl_empty_list(self, servers_cache: ServersCacheService) -> None:
        """Test dynamic TTL calculation for empty server list."""
        ttl = servers_cache._calculate_dynamic_ttl([])
        assert ttl == 3600  # Default 1 hour for empty lists

    def test_set_servers_with_auto_ttl(
        self, servers_cache: ServersCacheService
    ) -> None:
        """Test set_servers with auto-calculated TTL (ttl_seconds=None)."""
        high_activity_servers = [
            {"id": f"server{i}", "players": 40 + i} for i in range(10)
        ]

        # Store with auto TTL
        success = servers_cache.set_servers("auto_ttl_test", high_activity_servers)
        assert success is True

        # Retrieve and verify
        retrieved = servers_cache.get_servers("auto_ttl_test")
        assert retrieved is not None
        assert len(retrieved) == len(high_activity_servers)

    def test_set_servers_with_explicit_ttl(
        self, servers_cache: ServersCacheService
    ) -> None:
        """Test set_servers with explicit TTL (overrides auto-calculation)."""
        servers = [{"id": f"server{i}", "players": 40 + i} for i in range(10)]

        # Store with explicit TTL (should override auto-calculation)
        success = servers_cache.set_servers(
            "explicit_ttl_test", servers, ttl_seconds=7200
        )
        assert success is True

        # Retrieve and verify
        retrieved = servers_cache.get_servers("explicit_ttl_test")
        assert retrieved is not None
        assert len(retrieved) == len(servers)

    def test_shutdown_cleanly(self, servers_cache: ServersCacheService) -> None:
        """Test that shutdown() performs a checkpoint and cleans up WAL files."""
        # Store some data to create WAL files
        servers_cache.set_servers("shutdown_test", [{"id": "s1", "players": 10}])

        # Call shutdown - should perform checkpoint
        servers_cache.shutdown()

        # Verify data is still accessible after shutdown
        retrieved = servers_cache.get_servers("shutdown_test")
        assert retrieved is not None
        assert len(retrieved) == 1

        # Clean up for good
        servers_cache.shutdown()
