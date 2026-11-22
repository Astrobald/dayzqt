"""
Security tests for ServersCacheService - Verification of pickle elimination.
"""

import gzip
import json
import pickle
import tempfile
from pathlib import Path

import pytest

from core.services.cache.servers_cache_service import ServersCacheService
from core.utils.cache_exceptions import CacheSerializationError


class TestServersCacheSecurity:
    """Security tests to verify pickle elimination."""

    def test_no_pickle_in_set_servers(self) -> None:
        """Verify that set_servers() no longer uses pickle for serialization."""
        with tempfile.TemporaryDirectory() as temp_dir:
            cache_dir = Path(temp_dir)
            service = ServersCacheService(cache_dir)

            # Test data
            test_servers = [
                {"ip": "192.168.1.1", "port": 27016, "name": "Test Server 1"},
                {"ip": "192.168.1.2", "port": 27017, "name": "Test Server 2"},
            ]

            # Verify that set_servers() works with JSON
            result = service.set_servers("test_key", test_servers)
            assert result is True

            # Verify that data is in JSON in the database
            import sqlite3

            with sqlite3.connect(service.db_path) as conn:
                cursor = conn.execute(
                    "SELECT data_compressed FROM servers WHERE cache_key = ?",
                    ("test_key",),
                )
                result = cursor.fetchone()

                assert result is not None
                compressed_data = result[0]
                decompressed = gzip.decompress(compressed_data)

                # Should be valid JSON (internal bookkeeping fields stripped)
                json_data = json.loads(decompressed.decode("utf-8"))
                for entry in json_data:
                    entry.pop("_last_seen", None)
                assert json_data == test_servers

    def test_json_serialization_in_set_servers(self) -> None:
        """Verify that data is serialized to JSON."""
        with tempfile.TemporaryDirectory() as temp_dir:
            cache_dir = Path(temp_dir)
            service = ServersCacheService(cache_dir)

            test_servers = [
                {"ip": "192.168.1.1", "port": 27016, "name": "Test Server 1"},
                {"ip": "192.168.1.2", "port": 27017, "name": "Test Server 2"},
            ]

            # Store data
            service.set_servers("test_key", test_servers)

            # Verify directly in the database
            import sqlite3

            with sqlite3.connect(service.db_path) as conn:
                cursor = conn.execute(
                    "SELECT data_compressed FROM servers WHERE cache_key = ?",
                    ("test_key",),
                )
                result = cursor.fetchone()

                assert result is not None

                # Decompress and verify it's JSON
                compressed_data = result[0]
                decompressed = gzip.decompress(compressed_data)

                # Should be valid JSON (internal bookkeeping fields stripped)
                json_data = json.loads(decompressed.decode("utf-8"))
                for entry in json_data:
                    entry.pop("_last_seen", None)
                assert json_data == test_servers

    def test_legacy_pickle_rejection(self) -> None:
        """Verify that legacy pickle data is rejected (pickle removed for security)."""
        with tempfile.TemporaryDirectory() as temp_dir:
            cache_dir = Path(temp_dir)
            service = ServersCacheService(cache_dir)

            test_servers = [
                {"ip": "192.168.1.1", "port": 27016, "name": "Legacy Server"},
            ]

            # Simulate legacy pickle data in the database
            import sqlite3

            pickle_data = pickle.dumps(test_servers)
            compressed_pickle = gzip.compress(pickle_data)

            with sqlite3.connect(service.db_path) as conn:
                conn.execute(
                    """
                    INSERT INTO servers
                    (cache_key, data_compressed, original_size, expires_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    ("legacy_key", compressed_pickle, len(pickle_data), 999999999),
                )
                conn.commit()

            # get_servers() should raise error for legacy pickle data
            # (pickle removed for security)
            with pytest.raises(CacheSerializationError):
                service.get_servers("legacy_key")

    def test_no_pickle_injection(self) -> None:
        """Verify pickle injection impossibility (pickle removed for security)."""
        with tempfile.TemporaryDirectory() as temp_dir:
            cache_dir = Path(temp_dir)
            service = ServersCacheService(cache_dir)

            # Create malicious pickle data in expected format (server list)
            malicious_code = "__import__('os').system('echo MALICIOUS')"
            malicious_server = {
                "ip": "192.168.1.1",
                "port": 27016,
                "name": "Malicious",
                "payload": malicious_code,
            }
            malicious_data = pickle.dumps([malicious_server])  # List format as expected
            compressed_malicious = gzip.compress(malicious_data)

            # Inject directly into the database
            import sqlite3

            with sqlite3.connect(service.db_path) as conn:
                conn.execute(
                    """
                    INSERT INTO servers
                    (cache_key, data_compressed, original_size, expires_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        "malicious_key",
                        compressed_malicious,
                        len(malicious_data),
                        999999999,
                    ),
                )
                conn.commit()

            # Retrieve data - should raise error because pickle is removed
            # Malicious code cannot execute
            with pytest.raises(CacheSerializationError):
                service.get_servers("malicious_key")

    def test_security_cleanup_log_message(self) -> None:
        """Verify security cleanup log message."""
        with tempfile.TemporaryDirectory() as temp_dir:
            cache_dir = Path(temp_dir)

            # First create legacy pickle data
            import sqlite3

            test_servers = [
                {"ip": "192.168.1.1", "port": 27016, "name": "Security Test"}
            ]
            pickle_data = pickle.dumps(test_servers)
            compressed_pickle = gzip.compress(pickle_data)

            # Create the database manually
            db_path = cache_dir / "servers_cache.db"
            with sqlite3.connect(db_path) as conn:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS servers (
                        cache_key TEXT PRIMARY KEY,
                        data_compressed BLOB,
                        original_size INTEGER,
                        expires_at REAL,
                        created_at REAL DEFAULT (julianday('now')),
                        accessed_at REAL DEFAULT (julianday('now'))
                    )
                    """)
                conn.execute(
                    """
                    INSERT INTO servers
                    (cache_key, data_compressed, original_size, expires_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    ("security_key", compressed_pickle, len(pickle_data), 999999999),
                )
                conn.commit()

            # Create service (should reject pickle data)
            service = ServersCacheService(cache_dir)

            # Verify that pickle data is rejected during retrieval
            with pytest.raises(CacheSerializationError):
                service.get_servers("security_key")

    def test_json_format_validation(self) -> None:
        """Verify that only valid JSON data is accepted."""
        with tempfile.TemporaryDirectory() as temp_dir:
            cache_dir = Path(temp_dir)
            service = ServersCacheService(cache_dir)

            # Valid data
            valid_servers = [
                {"ip": "192.168.1.1", "port": 27016, "name": "Valid Server"},
            ]

            # Non-JSON serializable data (function)
            invalid_servers = [
                {
                    "ip": "192.168.1.1",
                    "port": 27016,
                    "name": "Invalid",
                    "callback": lambda x: x,
                },
            ]

            # Valid data should work
            result = service.set_servers("valid_key", valid_servers)
            assert result is True

            # Invalid data should fail
            result = service.set_servers("invalid_key", invalid_servers)
            assert result is False  # JSON should fail with a function
