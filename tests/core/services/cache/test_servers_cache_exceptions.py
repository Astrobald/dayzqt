"""
Tests for the new exception-based error handling in ServersCacheService.
"""

import json
import shutil
import sqlite3
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from core.services.cache.servers_cache_service import ServersCacheService
from core.utils.cache_exceptions import (
    CacheConnectionError,
    CacheError,
    CacheSerializationError,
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


class TestServersCacheExceptions:
    """Tests for the new exception-based error handling."""

    def setup_method(self) -> None:
        """Set up test environment."""
        self.temp_dir = tempfile.mkdtemp()
        self.cache_dir = Path(self.temp_dir)
        self.service = ServersCacheService(self.cache_dir)

    def _get_conn_fails(self, msg: str = "Database locked") -> CacheConnectionError:
        """Helper: purge cached connection then patch sqlite3.connect to raise."""
        self.service.purge_connection()
        return CacheConnectionError(msg, "test_op")

    def test_get_servers_raises_exception_on_db_error(self) -> None:
        """Test that get_servers raises CacheConnectionError on database errors."""
        self.service.purge_connection()
        with patch("sqlite3.connect", side_effect=sqlite3.Error("Database locked")):
            with pytest.raises(CacheConnectionError) as exc_info:
                self.service.get_servers("test_key")
            assert "Failed to retrieve servers for key 'test_key'" in str(
                exc_info.value
            )
            assert exc_info.value.operation == "get_servers"

    def test_set_servers_raises_exception_on_db_error(self) -> None:
        """Test that set_servers raises CacheConnectionError on database errors."""
        self.service.purge_connection()
        with patch("sqlite3.connect", side_effect=sqlite3.Error("Connection failed")):
            with pytest.raises(CacheConnectionError) as exc_info:
                self.service.set_servers("test_key", [{"ip": "192.168.1.1"}])
            assert exc_info.value.operation in ("set_servers", "get_size_info")

    def test_set_servers_raises_exception_on_json_error(self) -> None:
        """Test that set_servers returns False on JSON errors."""
        unserializable_data = [{"callback": lambda x: x}]
        result = self.service.set_servers("test_key", unserializable_data)
        assert result is False

    def test_delete_servers_raises_exception_on_db_error(self) -> None:
        """Test that delete_servers raises CacheConnectionError on database errors."""
        self.service.purge_connection()
        with patch("sqlite3.connect", side_effect=sqlite3.Error("Database locked")):
            with pytest.raises(CacheConnectionError) as exc_info:
                self.service.delete_servers("test_key")
            assert "Failed to delete servers for key 'test_key'" in str(exc_info.value)
            assert exc_info.value.operation == "delete_servers"

    def test_clear_cache_raises_exception_on_db_error(self) -> None:
        """Test that clear_cache raises CacheConnectionError on database errors."""
        self.service.purge_connection()
        with patch("sqlite3.connect", side_effect=sqlite3.Error("Connection failed")):
            with pytest.raises(CacheConnectionError) as exc_info:
                self.service.clear_cache()
            assert "Failed to clear servers cache" in str(exc_info.value)
            assert exc_info.value.operation == "clear_cache"

    def test_optimize_database_raises_exception_on_db_error(self) -> None:
        """Test that optimize_database raises CacheConnectionError on database errors."""
        self.service.purge_connection()
        with patch("sqlite3.connect", side_effect=sqlite3.Error("Database locked")):
            with pytest.raises(CacheConnectionError) as exc_info:
                self.service.optimize_database()
            assert "Failed to optimize servers cache" in str(exc_info.value)
            assert exc_info.value.operation == "optimize_database"

    def test_decompress_data_raises_exception_on_json_error(self) -> None:
        """Test that _decompress_data raises CacheSerializationError on JSON errors."""
        import gzip

        invalid_json_data = gzip.compress(b'{"invalid": json}')
        with pytest.raises(CacheSerializationError) as exc_info:
            self.service._decompress_data(invalid_json_data, 100)
        assert "Failed to decompress JSON data" in str(exc_info.value)
        assert exc_info.value.operation == "_decompress_data"

    def test_decompress_data_raises_exception_on_unexpected_error(self) -> None:
        """Test that _decompress_data raises CacheError on unexpected errors."""
        import gzip

        valid_data = gzip.compress(json.dumps([{"ip": "192.168.1.1"}]).encode("utf-8"))
        with patch(
            "core.services.cache.servers_cache_base.zlib.decompressobj",
            side_effect=RuntimeError("Unexpected error"),
        ):
            with pytest.raises(CacheError) as exc_info:
                self.service._decompress_data(valid_data, 100)
            assert "Unexpected error decompressing cache data" in str(exc_info.value)
            assert exc_info.value.operation == "_decompress_data"
