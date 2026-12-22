"""
Tests for ModsCacheService.
"""

import json
import sqlite3
import tempfile
import time
from collections.abc import Generator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from core.services.cache.mods_cache_service import ModsCacheService


class TestModsCacheService:
    """Test cases for ModsCacheService."""

    @pytest.fixture
    def temp_cache_dir(self) -> Generator[Path, None, None]:
        """Create temporary cache directory."""
        with tempfile.TemporaryDirectory() as temp_dir:
            yield Path(temp_dir)

    @pytest.fixture
    def mods_cache(self, temp_cache_dir: Path) -> ModsCacheService:
        """Create ModsCacheService instance."""
        return ModsCacheService(temp_cache_dir)

    @pytest.fixture
    def sample_mod_data(self) -> dict[str, Any]:
        """Create sample mod data."""
        return {
            "name": "Test Mod",
            "description": "A test mod for testing",
            "size": 1024000,
            "author": "Test Author",
            "tags": ["test", "mod"],
            "created_at": time.time(),
        }

    @pytest.fixture
    def sample_json_cache(
        self, temp_cache_dir: Path, sample_mod_data: dict[str, Any]
    ) -> tuple[Path, dict[str, Any]]:
        """Create sample JSON cache file."""
        # Create JSON data in the new format (without pickle)
        json_data = {
            "123456789": {
                "value": sample_mod_data,
                "expires_at": time.time() + 86400,
            },
            "987654321": {
                "value": {**sample_mod_data, "name": "Another Mod"},
                "expires_at": time.time() + 86400,
            },
        }

        json_path = temp_cache_dir / "mods_cache.json"
        with open(json_path, "w") as f:
            json.dump(json_data, f)

        return json_path, json_data

    def test_initialization(self, temp_cache_dir: Path) -> None:
        """Test service initialization."""
        service = ModsCacheService(temp_cache_dir)

        assert service.cache_dir == temp_cache_dir
        assert service.db_path == temp_cache_dir / "mods.db"
        assert service.db_path.exists()

    def test_get_cache_age_not_found(self, mods_cache: ModsCacheService) -> None:
        """get_cache_age returns None for a missing key."""
        assert mods_cache.get_cache_age("missing") is None

    def test_get_cache_age_found(self, mods_cache: ModsCacheService) -> None:
        """get_cache_age returns a non-negative age for an existing entry."""
        with sqlite3.connect(mods_cache.db_path) as conn:
            conn.execute(
                "INSERT INTO mods (workshop_id, created_at) VALUES (?, ?)",
                ("123", time.time() / 86400.0 + 2440587.5),
            )

        age = mods_cache.get_cache_age("123")

        assert age is not None
        assert age >= 0

    def test_database_schema(self, mods_cache: ModsCacheService) -> None:
        """Test database table creation."""
        with sqlite3.connect(mods_cache.db_path) as conn:
            cursor = conn.execute("""
                SELECT name FROM sqlite_master
                WHERE type='table' AND name='mods'
            """)
            assert cursor.fetchone() is not None

            # Check indexes
            cursor = conn.execute("""
                SELECT name FROM sqlite_master
                WHERE type='index' AND tbl_name='mods'
            """)
            indexes = [row[0] for row in cursor.fetchall()]
            assert "idx_mods_workshop" in indexes
            assert "idx_mods_expires" in indexes
            assert "idx_mods_accessed" in indexes

    def test_set_and_get_mod_data(
        self, mods_cache: ModsCacheService, sample_mod_data: dict[str, Any]
    ) -> None:
        """Test setting and getting mod data."""
        # Set mod data
        assert mods_cache.set_mod_data("123456789", sample_mod_data) is True

        # Get mod data
        retrieved_data = mods_cache.get_mod_data("123456789")
        assert retrieved_data is not None
        assert retrieved_data["name"] == sample_mod_data["name"]
        assert retrieved_data["description"] == sample_mod_data["description"]
        assert retrieved_data["size"] == sample_mod_data["size"]

    def test_get_nonexistent_mod(self, mods_cache: ModsCacheService) -> None:
        """Test getting mod data for non-existent workshop ID."""
        assert mods_cache.get_mod_data("999999999") is None

    def test_mod_expiration(
        self, mods_cache: ModsCacheService, sample_mod_data: dict[str, Any]
    ) -> None:
        """Test mod data expiration."""
        # Set mod data with very short TTL
        assert (
            mods_cache.set_mod_data("123456789", sample_mod_data, ttl_seconds=1) is True
        )

        # Should be available immediately
        assert mods_cache.get_mod_data("123456789") is not None

        # Wait for expiration
        time.sleep(2)

        # Should be expired
        assert mods_cache.get_mod_data("123456789") is None

    def test_set_mods_batch(
        self, mods_cache: ModsCacheService, sample_mod_data: dict[str, Any]
    ) -> None:
        """Test batch insertion of mod data."""
        mods_data = {
            "123456789": sample_mod_data,
            "987654321": {**sample_mod_data, "name": "Another Mod"},
            "555555555": {**sample_mod_data, "description": "Different description"},
        }

        stats = mods_cache.set_mods_batch(mods_data)

        assert stats["total"] == 3
        assert stats["stored"] == 3
        assert stats["errors"] == 0
        assert stats["duration"] >= 0

    def test_set_mods_batch_empty(self, mods_cache: ModsCacheService) -> None:
        """Test batch insertion with empty data."""
        stats = mods_cache.set_mods_batch({})

        assert stats["total"] == 0
        assert stats["stored"] == 0
        assert stats["errors"] == 0

    def test_get_cache_stats(
        self, mods_cache: ModsCacheService, sample_mod_data: dict[str, Any]
    ) -> None:
        """Test getting cache statistics."""
        # Add some test data
        mods_cache.set_mod_data("123456789", sample_mod_data)
        mods_cache.set_mod_data("987654321", {**sample_mod_data, "name": "Another Mod"})

        stats = mods_cache.get_cache_stats()

        assert stats["total_entries"] == 2
        assert stats["valid_entries"] == 2
        assert stats["expired_entries"] == 0
        assert "oldest_entry" in stats
        assert "newest_entry" in stats
        assert stats["total_original_size"] > 0
        assert stats["total_compressed_size"] > 0
        assert stats["compression_ratio_percent"] >= 0
        assert stats["database_size_bytes"] > 0

    def test_cleanup_expired_entries(
        self, mods_cache: ModsCacheService, sample_mod_data: dict[str, Any]
    ) -> None:
        """Test cleanup of expired entries."""
        # Add test data with short TTL
        mods_cache.set_mod_data("123456789", sample_mod_data, ttl_seconds=1)
        mods_cache.set_mod_data(
            "987654321", sample_mod_data, ttl_seconds=3600
        )  # Valid entry

        # Wait for first entry to expire
        time.sleep(2)

        # Cleanup expired entries
        deleted_count = mods_cache.cleanup_expired_entries()

        assert isinstance(deleted_count, int)
        assert deleted_count == 1

        # Verify only valid entry remains
        assert mods_cache.get_mod_data("123456789") is None
        assert mods_cache.get_mod_data("987654321") is not None

    def test_clear_cache(
        self, mods_cache: ModsCacheService, sample_mod_data: dict[str, Any]
    ) -> None:
        """Test clearing all cache entries."""
        # Add test data
        mods_cache.set_mod_data("123456789", sample_mod_data)
        mods_cache.set_mod_data("987654321", sample_mod_data)

        # Clear cache
        assert mods_cache.clear_cache() is True

        # Verify all entries are gone
        assert mods_cache.get_mod_data("123456789") is None
        assert mods_cache.get_mod_data("987654321") is None

    def test_export_to_json(
        self, mods_cache: ModsCacheService, sample_mod_data: dict[str, Any]
    ) -> None:
        """Test exporting cache to JSON."""
        # Add test data
        mods_cache.set_mod_data("123456789", sample_mod_data)
        mods_cache.set_mod_data("987654321", {**sample_mod_data, "name": "Another Mod"})

        output_path = mods_cache.cache_dir / "export.json"

        # Export
        assert mods_cache.export_to_json(output_path) is True
        assert output_path.exists()

        # Verify exported data
        with open(output_path) as f:
            exported_data = json.load(f)

        assert len(exported_data) == 2
        assert "123456789" in exported_data
        assert "987654321" in exported_data
        assert exported_data["123456789"]["value"]["name"] == sample_mod_data["name"]

    def test_export_to_json_error(self, mods_cache: ModsCacheService) -> None:
        """Test export with invalid path."""
        invalid_path = Path("/invalid/path/export.json")

        assert mods_cache.export_to_json(invalid_path) is False

    def test_compression_decompression(
        self, mods_cache: ModsCacheService, sample_mod_data: dict[str, Any]
    ) -> None:
        """Test data compression and decompression."""
        # Test compression
        compressed, original_size = mods_cache._compress_data(sample_mod_data)

        assert isinstance(compressed, bytes)
        assert len(compressed) < original_size  # Should be smaller after compression

        # Test decompression
        decompressed = mods_cache._decompress_data(compressed, original_size)

        assert decompressed == sample_mod_data

    def test_large_data_handling(self, mods_cache: ModsCacheService) -> None:
        """Test handling of large mod data."""
        # Create large mod data (1MB)
        large_data = {
            "name": "Large Mod",
            "description": "A" * 100000,  # 100KB description
            "files": [{"content": "B" * 1000} for _ in range(900)],  # ~900KB of files
            "metadata": {f"key_{i}": f"value_{i}" for i in range(1000)},
        }

        # Store and retrieve large data
        assert mods_cache.set_mod_data("large_mod", large_data) is True

        retrieved_data = mods_cache.get_mod_data("large_mod")
        assert retrieved_data is not None
        assert retrieved_data["name"] == large_data["name"]
        assert len(retrieved_data["description"]) == len(large_data["description"])
        assert len(retrieved_data["files"]) == len(large_data["files"])

    def test_database_error_handling(self, mods_cache: ModsCacheService) -> None:
        """Test handling of database errors."""
        # Mock database connection error during operations (not initialization)
        with patch("sqlite3.connect") as mock_connect:
            mock_connect.side_effect = sqlite3.Error("Database error")

            # Operations should handle errors gracefully
            get_result = mods_cache.get_mod_data("123456789")
            assert get_result is None

            set_result = mods_cache.set_mod_data("123456789", {"test": "data"})
            assert set_result is False

    def test_access_time_update(
        self, mods_cache: ModsCacheService, sample_mod_data: dict[str, Any]
    ) -> None:
        """Test that access time is updated on lookup."""
        # Set initial data
        mods_cache.set_mod_data("123456789", sample_mod_data)

        # Get initial access time
        with sqlite3.connect(mods_cache.db_path) as conn:
            cursor = conn.execute(
                """
                SELECT accessed_at FROM mods WHERE workshop_id = ?
            """,
                ("123456789",),
            )
            initial_access_time = cursor.fetchone()[0]

        # Access the data
        mods_cache.get_mod_data("123456789")

        # Wait a moment to ensure time difference
        time.sleep(0.01)

        # Access the data again
        mods_cache.get_mod_data("123456789")

        # Check that access time was updated
        with sqlite3.connect(mods_cache.db_path) as conn:
            cursor = conn.execute(
                """
                SELECT accessed_at FROM mods WHERE workshop_id = ?
            """,
                ("123456789",),
            )
            updated_access_time = cursor.fetchone()[0]

        assert updated_access_time > initial_access_time

    def test_concurrent_access(
        self, mods_cache: ModsCacheService, sample_mod_data: dict[str, Any]
    ) -> None:
        """Test concurrent access to cache."""
        import threading

        results = []
        errors = []

        def worker(workshop_id_suffix: int) -> None:
            try:
                workshop_id = f"12345678{workshop_id_suffix}"
                mods_cache.set_mod_data(
                    workshop_id,
                    {**sample_mod_data, "name": f"Mod {workshop_id_suffix}"},
                )
                result = mods_cache.get_mod_data(workshop_id)
                results.append(result)
            except (
                sqlite3.Error,
                OSError,
                RuntimeError,
                ValueError,
                TypeError,
            ) as e:
                errors.append(e)

        # Create multiple threads
        threads = []
        for i in range(10):
            thread = threading.Thread(target=worker, args=(i,))
            threads.append(thread)
            thread.start()

        # Wait for all threads to complete
        for thread in threads:
            thread.join()

        # Verify results
        assert len(errors) == 0
        assert len(results) == 10
        assert all(result is not None for result in results)

    def test_batch_performance(self, mods_cache: ModsCacheService) -> None:
        """Test performance with large batch insertion."""
        # Create large dataset
        large_data = {
            f"workshop_{i}": {
                "name": f"Mod {i}",
                "size": i * 1024,
                "description": f"Description for mod {i}",
            }
            for i in range(1000)
        }

        stats = mods_cache.set_mods_batch(large_data)

        assert stats["total"] == 1000
        assert stats["stored"] == 1000
        assert stats["errors"] == 0
        assert stats["duration"] < 10.0  # Should complete within 10 seconds
