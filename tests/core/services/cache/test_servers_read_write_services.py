"""Unit tests for ServersReadService and ServersWriteService.

Tests verify the read and write service classes directly, ensuring the
Phase 3 extraction preserved all behavior.
"""

import gzip
import json
import tempfile
import time
from collections.abc import Generator
from pathlib import Path
from typing import Any, ClassVar
from unittest.mock import MagicMock, patch

import pytest

from core.services.cache.servers_read_service import ServersReadService
from core.services.cache.servers_write_service import ServersWriteService
from core.utils.cache_exceptions import CacheSerializationError

SAMPLE_SERVERS: list[dict[str, Any]] = [
    {"id": "s1", "name": "Server 1", "players": 15},
    {"id": "s2", "name": "Server 2", "players": 5},
]


@pytest.fixture
def temp_cache_dir() -> Generator[Path, None, None]:
    with tempfile.TemporaryDirectory() as temp_dir:
        yield Path(temp_dir)


@pytest.fixture
def read_service(temp_cache_dir: Path) -> ServersReadService:
    with patch.object(ServersReadService, "_start_periodic_cleanup"):
        return ServersReadService(temp_cache_dir)


@pytest.fixture
def write_service(temp_cache_dir: Path) -> ServersWriteService:
    with patch.object(ServersWriteService, "_start_periodic_cleanup"):
        return ServersWriteService(temp_cache_dir)


class TestServersReadService:
    """Tests for ServersReadService."""

    def test_get_nonexistent_servers(self, read_service: ServersReadService) -> None:
        """get_servers returns None for missing key."""
        assert read_service.get_servers("nonexistent") is None

    def test_get_with_include_expired(
        self,
        read_service: ServersReadService,
        temp_cache_dir: Path,
    ) -> None:
        """get_servers with include_expired=True returns expired entries."""
        write_service = ServersWriteService(temp_cache_dir)
        with patch.object(ServersWriteService, "_start_periodic_cleanup"):
            write_service.set_servers("expire_test", SAMPLE_SERVERS, ttl_seconds=1)
            time.sleep(2)
            result = read_service.get_servers("expire_test", include_expired=True)
            assert result == SAMPLE_SERVERS
            write_service.shutdown()

    def test_get_cache_age_not_found(self, read_service: ServersReadService) -> None:
        """get_cache_age returns None for missing key."""
        assert read_service.get_cache_age("nonexistent") is None

    def test_get_cache_age_found(
        self,
        read_service: ServersReadService,
        temp_cache_dir: Path,
    ) -> None:
        """get_cache_age returns a valid age for an existing entry."""
        write_service = ServersWriteService(temp_cache_dir)
        with patch.object(ServersWriteService, "_start_periodic_cleanup"):
            write_service.set_servers("age_test", SAMPLE_SERVERS)
            time.sleep(2)
            age = read_service.get_cache_age("age_test")
            assert age is not None
            assert age >= 0
            write_service.shutdown()

    def test_get_cache_stats_empty(self, read_service: ServersReadService) -> None:
        """get_cache_stats returns empty stats for a fresh cache."""
        stats = read_service.get_cache_stats()
        assert stats["total_entries"] == 0
        assert stats["expired_entries"] == 0
        assert stats["cache_type"] == "servers"

    def test_get_cache_stats_after_write(
        self,
        read_service: ServersReadService,
        temp_cache_dir: Path,
    ) -> None:
        """get_cache_stats reflects written entries."""
        write_service = ServersWriteService(temp_cache_dir)
        with patch.object(ServersWriteService, "_start_periodic_cleanup"):
            write_service.set_servers("stats1", SAMPLE_SERVERS)
            write_service.set_servers("stats2", SAMPLE_SERVERS[:1])
            stats = read_service.get_cache_stats()
            assert stats["total_entries"] == 2
            assert stats["expired_entries"] == 0
            assert stats["database_size_bytes"] > 0
            write_service.shutdown()

    def test_get_returns_none_for_non_server_key(
        self, read_service: ServersReadService
    ) -> None:
        """get returns None for keys other than 'servers'."""
        assert read_service.get("other_key") is None

    def test_get_domain_non_server_returns_none(
        self, read_service: ServersReadService
    ) -> None:
        """get_domain returns None for non-server domains."""
        assert read_service.get_domain("mods", "test_key") is None

    def test_get_domain_server_delegates_to_get_servers(
        self,
        read_service: ServersReadService,
        temp_cache_dir: Path,
    ) -> None:
        """get_domain delegates to get_servers for server domains."""
        write_service = ServersWriteService(temp_cache_dir)
        with patch.object(ServersWriteService, "_start_periodic_cleanup"):
            write_service.set_servers("dzsa_key", SAMPLE_SERVERS)
            result = read_service.get_domain("dayzsa_servers", "dzsa_key")
            assert result == SAMPLE_SERVERS
            write_service.shutdown()

    def test_get_domain_stats_returns_cache_stats(
        self, read_service: ServersReadService
    ) -> None:
        """get_domain_stats returns the servers domain statistics."""
        stats = read_service.get_domain_stats("servers")
        assert "total_entries" in stats
        assert "expired_entries" in stats
        assert "cache_type" in stats
        assert stats["cache_type"] == "servers"


class TestServersWriteService:
    """Tests for ServersWriteService."""

    def test_set_and_get_servers(
        self,
        write_service: ServersWriteService,
        read_service: ServersReadService,
    ) -> None:
        """Write then read round-trips data correctly."""
        result = write_service.set_servers("test_key", SAMPLE_SERVERS)
        assert result is True
        retrieved = read_service.get_servers("test_key")
        assert retrieved == SAMPLE_SERVERS

    def test_set_servers_returns_false_on_type_error(
        self, write_service: ServersWriteService
    ) -> None:
        """set_servers returns False when data is not JSON-serializable."""
        unserializable = [{"id": "test", "data": {1, 2, 3}}]
        result = write_service.set_servers("bad_key", unserializable)
        assert result is False

    def test_set_servers_auto_save_false_buffers(
        self, write_service: ServersWriteService, read_service: ServersReadService
    ) -> None:
        """auto_save=False buffers the write until flush_pending."""
        result = write_service.set_servers(
            "deferred_key", SAMPLE_SERVERS, auto_save=False
        )
        assert result is True
        assert read_service.get_servers("deferred_key") is None

        flushed = write_service.flush_pending()
        assert flushed == 1
        assert read_service.get_servers("deferred_key") == SAMPLE_SERVERS

    def test_delete_servers_existing(
        self,
        write_service: ServersWriteService,
        read_service: ServersReadService,
    ) -> None:
        """delete_servers removes an existing entry."""
        write_service.set_servers("del_key", SAMPLE_SERVERS)
        assert read_service.get_servers("del_key") is not None
        assert write_service.delete_servers("del_key") is True
        assert read_service.get_servers("del_key") is None

    def test_delete_servers_nonexistent(
        self, write_service: ServersWriteService
    ) -> None:
        """delete_servers returns False for a missing key."""
        assert write_service.delete_servers("missing") is False

    def test_clear_cache(
        self,
        write_service: ServersWriteService,
        read_service: ServersReadService,
    ) -> None:
        """clear_cache removes all entries."""
        write_service.set_servers("k1", SAMPLE_SERVERS)
        write_service.set_servers("k2", SAMPLE_SERVERS[:1])
        assert read_service.get_cache_stats()["total_entries"] == 2
        assert write_service.clear_cache() is True
        assert read_service.get_cache_stats()["total_entries"] == 0

    def test_optimize_database(
        self,
        write_service: ServersWriteService,
        read_service: ServersReadService,
    ) -> None:
        """optimize_database returns True and data survives."""
        write_service.set_servers("opt_key", SAMPLE_SERVERS)
        assert write_service.optimize_database() is True
        assert read_service.get_servers("opt_key") == SAMPLE_SERVERS

    def test_cleanup_expired_entries(self, write_service: ServersWriteService) -> None:
        """cleanup_expired_entries removes expired entries."""
        write_service.set_servers("keep", SAMPLE_SERVERS, ttl_seconds=3600)
        write_service.set_servers("expire", SAMPLE_SERVERS, ttl_seconds=1)
        time.sleep(2)
        stats = write_service.cleanup_expired_entries()
        assert stats["expired_deleted"] >= 1

    def test_cleanup_all_domains(self, write_service: ServersWriteService) -> None:
        """cleanup_all_domains returns int count."""
        count = write_service.cleanup_all_domains()
        assert isinstance(count, int)

    def test_invalidate_cache_all(
        self,
        write_service: ServersWriteService,
        read_service: ServersReadService,
    ) -> None:
        """invalidate_cache(None) clears all entries."""
        write_service.set_servers("inv", SAMPLE_SERVERS)
        assert write_service.invalidate_cache(None) is True
        assert read_service.get_servers("inv") is None

    def test_invalidate_cache_none_domain(
        self, write_service: ServersWriteService
    ) -> None:
        """invalidate_cache with unknown domain returns True (no-op)."""
        assert write_service.invalidate_cache("mods") is True

    def test_set_with_ttl(
        self,
        write_service: ServersWriteService,
        read_service: ServersReadService,
    ) -> None:
        """set_domain delegates to set_servers for server domains."""
        write_service.set_domain("servers", "ttl_key", SAMPLE_SERVERS, ttl=7200)
        assert read_service.get_servers("ttl_key") is not None

    def test_set_non_list_ignored(self, write_service: ServersWriteService) -> None:
        """set ignores non-list values for 'servers' key."""
        write_service.set("servers", "not_a_list")

    def test_set_other_key_ignored(self, write_service: ServersWriteService) -> None:
        """set ignores keys other than 'servers'."""
        write_service.set("other", SAMPLE_SERVERS)

    def test_delete_domain_server(
        self,
        write_service: ServersWriteService,
        read_service: ServersReadService,
    ) -> None:
        """delete_domain removes entries for server domains."""
        write_service.set_servers("dd_key", SAMPLE_SERVERS)
        write_service.delete_domain("servers", "dd_key")
        assert read_service.get_servers("dd_key") is None

    def test_is_server_domain_true(self, write_service: ServersWriteService) -> None:
        """is_server_domain returns True for server domains."""
        assert write_service.is_server_domain("servers") is True
        assert write_service.is_server_domain("dayzsa_servers") is True
        assert write_service.is_server_domain("dzsa_servers") is False
        assert write_service.is_server_domain("battlemetrics_servers") is True
        assert write_service.is_server_domain("steam_servers") is True

    def test_is_server_domain_false(self, write_service: ServersWriteService) -> None:
        """is_server_domain returns False for non-server domains."""
        assert write_service.is_server_domain("mods") is False
        assert write_service.is_server_domain("unknown") is False

    @staticmethod
    def test_calculate_dynamic_ttl_high_activity() -> None:
        """High-activity servers get 900s TTL."""
        servers = [{"players": 40 + i} for i in range(10)]
        assert ServersWriteService._calculate_dynamic_ttl(servers) == 900

    @staticmethod
    def test_calculate_dynamic_ttl_medium_activity() -> None:
        """Medium-activity servers get 1800s TTL."""
        servers = [{"players": 15 + i} for i in range(10)]
        assert ServersWriteService._calculate_dynamic_ttl(servers) == 1800

    @staticmethod
    def test_calculate_dynamic_ttl_low_activity() -> None:
        """Low-activity servers get 3600s TTL."""
        servers = [{"players": i} for i in range(10)]
        assert ServersWriteService._calculate_dynamic_ttl(servers) == 3600

    @staticmethod
    def test_calculate_dynamic_ttl_empty() -> None:
        """Empty list gets default 3600s TTL."""
        assert ServersWriteService._calculate_dynamic_ttl([]) == 3600


class TestServersReadServiceRemaining:
    """Cover filter_servers_sql, error paths and decompress formats."""

    @staticmethod
    def _seed(temp_cache_dir: Path, key: str, servers: list[dict[str, Any]]) -> None:
        with patch.object(ServersWriteService, "_start_periodic_cleanup"):
            write_service = ServersWriteService(temp_cache_dir)
            write_service.set_servers(key, servers)
            write_service.shutdown()

    FILTER_SERVERS: ClassVar[list[dict[str, Any]]] = [
        {
            "id": "a1",
            "ip": "1.1.1.1",
            "name": "Alpha",
            "country": "FR",
            "players": 10,
            "max_players": 50,
            "map": "chernarus",
            "type": "community",
            "is_modded": True,
            "perspective": "third",
        },
        {
            "id": "b2",
            "ip": "2.2.2.2",
            "name": "Beta",
            "country": "DE",
            "players": 30,
            "max_players": 60,
            "mapname": "namalsk",
            "server_type": "official",
            "is_modded": False,
            "perspective": "first",
        },
    ]

    def test_filter_servers_sql_missing_cache(
        self, read_service: ServersReadService
    ) -> None:
        assert read_service.filter_servers_sql("nope", {}) is None

    def test_filter_servers_sql_corrupt_payload_returns_none(
        self, read_service: ServersReadService
    ) -> None:
        """A cache payload that fails to decompress is treated as absent."""
        with patch.object(
            read_service,
            "get_servers",
            side_effect=CacheSerializationError("corrupt payload", "_decompress_data"),
        ):
            assert read_service.filter_servers_sql("k", {}) is None

    def test_filter_servers_sql_empty_filters_returns_all(
        self, read_service: ServersReadService, temp_cache_dir: Path
    ) -> None:
        self._seed(temp_cache_dir, "k", self.FILTER_SERVERS)
        result = read_service.filter_servers_sql("k", {})
        assert result is not None
        assert {s["id"] for s in result} == {"a1", "b2"}

    def test_filter_servers_sql_scalar_filters(
        self, read_service: ServersReadService, temp_cache_dir: Path
    ) -> None:
        self._seed(temp_cache_dir, "k", self.FILTER_SERVERS)
        result = read_service.filter_servers_sql(
            "k",
            {
                "country": "FR",
                "min_players": 5,
                "max_players": 20,
                "search": "alpha",
                "type": "community",
                "is_modded": True,
                "perspective": "third",
            },
        )
        assert result is not None
        assert [s["id"] for s in result] == ["a1"]

    def test_filter_servers_sql_no_match_returns_empty(
        self, read_service: ServersReadService, temp_cache_dir: Path
    ) -> None:
        self._seed(temp_cache_dir, "k", self.FILTER_SERVERS)
        # country narrows only on the persisted stamp: JP matches no
        # stamped entry, FR keeps a1 (b2 is stamped DE).
        result = read_service.filter_servers_sql("k", {"country": "JP"})
        assert result == []
        result = read_service.filter_servers_sql("k", {"country": "FR"})
        assert result is not None
        assert [s["id"] for s in result] == ["a1"]
        # players is rewritten by A2S probes and must not narrow the SQL
        # pre-filter either.
        result = read_service.filter_servers_sql(
            "k", {"min_players": 100, "max_players": 0}
        )
        assert result is not None
        assert {s["id"] for s in result} == {"a1", "b2"}
        result = read_service.filter_servers_sql("k", {"search": "zzz-no-match"})
        assert result == []

    def test_filter_servers_sql_ignores_all_sentinels(
        self, read_service: ServersReadService, temp_cache_dir: Path
    ) -> None:
        self._seed(temp_cache_dir, "k", self.FILTER_SERVERS)
        result = read_service.filter_servers_sql(
            "k",
            {
                "country": "All",
                "type": "All",
                "perspective": "All",
                "search": "   ",
                "min_players": "not-a-number",
            },
        )
        assert result is not None
        assert len(result) == 2

    def test_filter_servers_sql_search_matches_name_and_keywords(
        self, read_service: ServersReadService, temp_cache_dir: Path
    ) -> None:
        """Search covers the same fields as the Python filter haystack.

        A server carrying both ``mission`` and ``name`` must still match a
        search on its name, and ``keywords`` must be searchable too.
        """
        servers = [
            {
                "id": "n1",
                "ip": "1.1.1.1",
                "name": "Nightfall",
                "mission": "dayzOffline.chernarusplus",
                "keywords": "military roleplay",
            },
            {
                "id": "n2",
                "ip": "2.2.2.2",
                "name": "Other",
                "mission": "dayzOffline.enoch",
            },
        ]
        self._seed(temp_cache_dir, "k", servers)

        by_name = read_service.filter_servers_sql("k", {"search": "night"})
        assert by_name is not None
        assert [s["id"] for s in by_name] == ["n1"]

        by_keyword = read_service.filter_servers_sql("k", {"search": "roleplay"})
        assert by_keyword is not None
        assert [s["id"] for s in by_keyword] == ["n1"]

    def test_get_servers_sqlite_error_raises_connection_error(
        self, read_service: ServersReadService
    ) -> None:
        import sqlite3

        from core.utils.cache_exceptions import CacheConnectionError

        with (
            patch.object(
                read_service, "_connection", side_effect=sqlite3.Error("db gone")
            ),
            pytest.raises(CacheConnectionError),
        ):
            read_service.get_servers("k")

    def test_get_servers_unexpected_error_raises_cache_error(
        self, read_service: ServersReadService
    ) -> None:
        from core.utils.cache_exceptions import CacheError

        with (
            patch.object(
                read_service, "_decompress_data", side_effect=ValueError("bad")
            ),
            patch.object(ServersReadService, "_connection") as conn_ctx,
        ):
            conn = MagicMock()
            cursor = MagicMock()
            cursor.fetchone.return_value = (b"data", 4)
            conn.execute.return_value = cursor
            conn_ctx.return_value.__enter__.return_value = conn
            with pytest.raises(CacheError):
                read_service.get_servers("k")

    def test_get_servers_serialization_error_propagates(
        self, read_service: ServersReadService
    ) -> None:
        from core.utils.cache_exceptions import CacheSerializationError

        with (
            patch.object(
                read_service,
                "_decompress_data",
                side_effect=CacheSerializationError("bad json", "m", ValueError()),
            ),
            patch.object(ServersReadService, "_connection") as conn_ctx,
        ):
            conn = MagicMock()
            cursor = MagicMock()
            cursor.fetchone.return_value = (b"data", 4)
            conn.execute.return_value = cursor
            conn_ctx.return_value.__enter__.return_value = conn
            with pytest.raises(CacheSerializationError):
                read_service.get_servers("k")

    def test_get_cache_age_sqlite_error_returns_none(
        self, read_service: ServersReadService
    ) -> None:
        import sqlite3

        with patch.object(
            read_service, "_connection", side_effect=sqlite3.Error("db gone")
        ):
            assert read_service.get_cache_age("k") is None

    def test_get_cache_stats_with_data(
        self, read_service: ServersReadService, temp_cache_dir: Path
    ) -> None:
        self._seed(temp_cache_dir, "k", SAMPLE_SERVERS)
        stats = read_service.get_cache_stats()
        assert stats["total_entries"] == 1
        assert stats["valid_entries"] == 1
        assert stats["cache_type"] == "servers"
        assert stats["oldest_entry"] is not None
        assert stats["newest_entry"] is not None

    def test_get_cache_stats_sqlite_error_returns_zeros(
        self, read_service: ServersReadService
    ) -> None:
        import sqlite3

        with patch.object(
            read_service, "_connection", side_effect=sqlite3.Error("db gone")
        ):
            stats = read_service.get_cache_stats()
        assert stats["total_entries"] == 0
        assert stats["cache_type"] == "servers"

    def test_get_domain_and_generic_get(
        self, read_service: ServersReadService, temp_cache_dir: Path
    ) -> None:
        self._seed(temp_cache_dir, "servers", SAMPLE_SERVERS)
        assert read_service.get_domain("servers", "servers") == SAMPLE_SERVERS
        assert read_service.get_domain("other", "servers") is None
        assert read_service.get("servers") == SAMPLE_SERVERS
        assert read_service.get("other") is None

    def test_decompress_data_dict_of_dicts(
        self, read_service: ServersReadService
    ) -> None:
        payload = {"a": {"id": "a"}, "b": {"id": "b"}}
        compressed = gzip.compress(json.dumps(payload).encode())
        assert read_service._decompress_data(compressed, 0) == [
            {"id": "a"},
            {"id": "b"},
        ]

    def test_decompress_data_dict_mixed_values_returns_empty(
        self, read_service: ServersReadService
    ) -> None:
        compressed = gzip.compress(json.dumps({"a": 1, "b": {"id": "b"}}).encode())
        assert read_service._decompress_data(compressed, 0) == []

    def test_decompress_data_scalar_returns_empty(
        self, read_service: ServersReadService
    ) -> None:
        compressed = gzip.compress(b'"just a string"')
        assert read_service._decompress_data(compressed, 0) == []

    def test_decompress_data_bad_json_raises_serialization(
        self, read_service: ServersReadService
    ) -> None:
        from core.utils.cache_exceptions import CacheSerializationError

        compressed = gzip.compress(b"not json at all")
        with pytest.raises(CacheSerializationError):
            read_service._decompress_data(compressed, 0)

    def test_decompress_data_exceeding_size_limit_raises_cache_error(
        self, read_service: ServersReadService
    ) -> None:
        """A gzip payload decompressing past the cap is rejected."""
        from core.services.cache.servers_cache_base import ServersCacheBase
        from core.utils.cache_exceptions import CacheError

        payload = [{"id": str(i), "pad": "x" * 100} for i in range(50)]
        compressed = gzip.compress(json.dumps(payload).encode())

        original = ServersCacheBase.MAX_DECOMPRESSED_SIZE
        ServersCacheBase.MAX_DECOMPRESSED_SIZE = 1024
        try:
            with pytest.raises(CacheError):
                read_service._decompress_data(compressed, 0)
        finally:
            ServersCacheBase.MAX_DECOMPRESSED_SIZE = original

    def test_decompress_data_bad_gzip_raises_cache_error(
        self, read_service: ServersReadService
    ) -> None:
        from core.utils.cache_exceptions import CacheError

        with pytest.raises(CacheError):
            read_service._decompress_data(b"not gzip data", 0)

    def test_get_servers_accessed_at_update_failure_is_swallowed(
        self, read_service: ServersReadService
    ) -> None:
        """A failing accessed_at UPDATE must not break the read."""
        import sqlite3

        payload = gzip.compress(json.dumps(SAMPLE_SERVERS).encode())
        conn = MagicMock()

        def execute(sql: str, params: Any = None) -> MagicMock:
            if sql.strip().upper().startswith("UPDATE"):
                raise sqlite3.Error("readonly")
            cursor = MagicMock()
            cursor.fetchone.return_value = (payload, len(payload))
            return cursor

        conn.execute.side_effect = execute
        with patch.object(ServersReadService, "_connection") as conn_ctx:
            conn_ctx.return_value.__enter__.return_value = conn
            result = read_service.get_servers("k")
        assert result == SAMPLE_SERVERS

    def test_filter_servers_sql_corrupt_row_is_skipped(
        self, read_service: ServersReadService, temp_cache_dir: Path
    ) -> None:
        """A row whose stored JSON is corrupt is skipped, not fatal."""
        self._seed(temp_cache_dir, "k", self.FILTER_SERVERS)
        real_loads = json.loads

        def fake_loads(data: Any, *args: Any, **kwargs: Any) -> Any:
            if isinstance(data, str) and data.startswith('{"id": "a1"'):
                raise json.JSONDecodeError("corrupt", data, 0)
            return real_loads(data, *args, **kwargs)

        with patch(
            "core.services.cache.servers_read_service.json.loads",
            side_effect=fake_loads,
        ):
            result = read_service.filter_servers_sql("k", {})
        assert result is not None
        assert [s["id"] for s in result] == ["b2"]

    def test_filter_servers_sql_sqlite_failure_returns_none(
        self, read_service: ServersReadService, temp_cache_dir: Path
    ) -> None:
        """An in-memory SQLite failure degrades to None."""
        import sqlite3

        self._seed(temp_cache_dir, "k", self.FILTER_SERVERS)
        real_connect = sqlite3.connect

        def fake_connect(path: Any, *args: Any, **kwargs: Any) -> Any:
            if path == ":memory:":
                raise sqlite3.Error("no memory")
            return real_connect(path, *args, **kwargs)

        with patch("sqlite3.connect", side_effect=fake_connect):
            assert read_service.filter_servers_sql("k", {}) is None

    def test_get_cache_stats_missing_db_file_reports_zero_size(
        self, read_service: ServersReadService, temp_cache_dir: Path
    ) -> None:
        """db_path.exists() False branch reports a zero database size."""
        from pathlib import Path as _Path

        self._seed(temp_cache_dir, "k", SAMPLE_SERVERS)
        ghost = _Path(temp_cache_dir) / "ghost.db"
        read_service.db_path = ghost
        # _connection would fail on the missing file's parent being fine but
        # table absent; instead keep the real connection by pointing only the
        # exists() check: patch Path.exists for this instance's db_path.
        read_service.db_path = temp_cache_dir / "servers_cache.db"
        real_exists = _Path.exists

        def fake_exists(self_path: _Path) -> bool:
            if self_path == read_service.db_path:
                return False
            return real_exists(self_path)

        with patch.object(_Path, "exists", fake_exists):
            stats = read_service.get_cache_stats()
        assert stats["database_size_bytes"] == 0
        assert stats["total_entries"] == 1


class TestServersWriteServiceMerge:
    """Regression tests for accumulative catalogue writes."""

    def _raw_merge(
        self,
        service: ServersWriteService,
        existing: list[dict[str, Any]],
        fresh: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Run ``_merge_with_existing`` against an in-memory row."""
        import sqlite3

        conn = sqlite3.connect(":memory:")
        conn.execute(
            "CREATE TABLE servers (cache_key TEXT, data_compressed BLOB, "
            "original_size INTEGER)"
        )
        payload = gzip.compress(json.dumps(existing).encode("utf-8"))
        conn.execute(
            "INSERT INTO servers VALUES (?, ?, ?)", ("k", payload, len(payload))
        )
        try:
            return service._merge_with_existing(conn, "k", fresh)
        finally:
            conn.close()

    def test_partial_refresh_preserves_unseen_entries(
        self,
        write_service: ServersWriteService,
        read_service: ServersReadService,
    ) -> None:
        """A degraded fetch must not shrink the stored catalogue."""
        full = [{"ip": f"10.0.0.{i}", "port": 2302, "name": f"S{i}"} for i in range(5)]
        write_service.set_servers("cat", full)
        partial = full[:2]
        write_service.set_servers("cat", partial)
        retrieved = read_service.get_servers("cat")
        assert retrieved is not None
        assert len(retrieved) == 5
        assert {s["ip"] for s in retrieved} == {f"10.0.0.{i}" for i in range(5)}

    def test_fresh_data_wins_on_identity_conflict(
        self,
        write_service: ServersWriteService,
        read_service: ServersReadService,
    ) -> None:
        """Same ip:port identity refreshes fields from the new payload."""
        write_service.set_servers(
            "cat", [{"ip": "1.2.3.4", "port": 2302, "name": "Old", "players": 1}]
        )
        write_service.set_servers(
            "cat", [{"ip": "1.2.3.4", "port": 2302, "name": "New", "players": 9}]
        )
        retrieved = read_service.get_servers("cat")
        assert retrieved is not None
        assert len(retrieved) == 1
        assert retrieved[0]["name"] == "New"
        assert retrieved[0]["players"] == 9

    def test_stale_entries_evicted_after_max_age(
        self, write_service: ServersWriteService
    ) -> None:
        """Entries unseen for longer than the max age are dropped."""
        import core.services.cache.servers_write_service as write_module

        old = time.time() - write_module._MAX_CATALOGUE_ENTRY_AGE_SECONDS - 60
        existing = [
            {
                "ip": "9.9.9.9",
                "port": 2302,
                "name": "Ghost",
                "_last_seen": old,
            },
            {"ip": "8.8.8.8", "port": 2302, "name": "Kept"},
        ]
        merged = self._raw_merge(
            write_service, existing, [{"ip": "7.7.7.7", "port": 2302}]
        )
        ips = {s["ip"] for s in merged}
        assert "9.9.9.9" not in ips
        assert "8.8.8.8" in ips
        assert "7.7.7.7" in ips

    def test_last_seen_stripped_from_public_reads(
        self,
        write_service: ServersWriteService,
        read_service: ServersReadService,
    ) -> None:
        """Internal timestamps never leak into get_servers results."""
        write_service.set_servers("cat", SAMPLE_SERVERS)
        write_service.set_servers("cat", SAMPLE_SERVERS[:1])
        retrieved = read_service.get_servers("cat")
        assert retrieved is not None
        assert all("_last_seen" not in s for s in retrieved)
        assert len(retrieved) == 2
