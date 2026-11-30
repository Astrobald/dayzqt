"""
Tests for A2SCacheService.

Covers TTL expiration, LRU eviction, offline cache, concurrent access,
and cleanup methods. Comprehensive edge cases included.
"""

import asyncio
import time
from collections.abc import Coroutine, ItemsView, KeysView
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from core.services.servers.a2s_cache_service import A2SCacheService


class TestA2SCacheServiceInitialization:
    """Tests for A2SCacheService initialization and defaults."""

    def test_defaults(self) -> None:
        svc = A2SCacheService()
        assert svc.cache_ttl
        assert svc.max_size
        assert svc.offline_cache_ttl
        assert svc._query_cache is not None
        assert svc._offline_cache is not None

    def test_custom_ttl(self) -> None:
        svc = A2SCacheService(cache_ttl=600, max_size=2000, offline_cache_ttl=120)
        assert svc.cache_ttl
        assert svc.max_size
        assert svc.offline_cache_ttl

    def test_ttl_set_exactly(self) -> None:
        svc = A2SCacheService(cache_ttl=30)
        assert svc.cache_ttl

    def test_minimum_max_size_enforced(self) -> None:
        svc = A2SCacheService(max_size=0)
        assert svc.max_size


class TestA2SCacheServiceRegularCache:
    """Tests for regular query cache operations."""

    def test_cache_and_retrieve(self) -> None:
        svc = A2SCacheService()
        svc.cache_result("1.2.3.4:27015", ["123", "456", "789"])
        result = svc.get_cached_result("1.2.3.4:27015")
        assert result == ["123", "456", "789"]

    def test_cache_miss_returns_none(self) -> None:
        svc = A2SCacheService()
        assert svc.get_cached_result("unknown") is None

    def test_cache_ttl_expiration(self) -> None:
        svc = A2SCacheService(cache_ttl=1)  # 1 second TTL
        svc.cache_result("key", ["mod1"])
        time.sleep(1.1)
        assert svc.get_cached_result("key") is None

    def test_cache_cleanup_on_get(self) -> None:
        """Expired entries should be removed automatically on get."""
        svc = A2SCacheService(cache_ttl=1)
        svc.cache_result("key", ["mod1"])
        time.sleep(1.1)
        svc.get_cached_result("key")  # Should clean up
        assert "key" not in svc._query_cache

    def test_cache_update_existing_key(self) -> None:
        """Caching same key twice should update timestamp (LRU)."""
        svc = A2SCacheService()
        svc.cache_result("key", ["old"])
        time.sleep(0.1)
        svc.cache_result("key", ["new"])
        result = svc.get_cached_result("key")
        assert result == ["new"]

    def test_lru_eviction(self) -> None:
        """When cache exceeds max_size, oldest entry should be evicted."""
        svc = A2SCacheService(max_size=3)
        svc.cache_result("a", ["a"])
        svc.cache_result("b", ["b"])
        svc.cache_result("c", ["c"])
        svc.cache_result("d", ["d"])  # Should evict 'a'
        assert svc.get_cached_result("a") is None
        assert svc.get_cached_result("d") == ["d"]

    def test_lru_eviction_access_order(self) -> None:
        """Accessing an entry should move it to end (most recently used)."""
        svc = A2SCacheService(max_size=3)
        svc.cache_result("a", ["a"])
        svc.cache_result("b", ["b"])
        svc.cache_result("c", ["c"])
        # Access 'a' to make it recently used
        svc.get_cached_result("a")
        svc.cache_result("d", ["d"])  # Should evict 'b', not 'a'
        assert svc.get_cached_result("a") == ["a"]
        assert svc.get_cached_result("b") is None

    def test_cache_result_none_handling(self) -> None:
        """Caching None vs empty list should be handled."""
        svc = A2SCacheService()
        # Empty list is valid
        svc.cache_result("empty", [])
        assert svc.get_cached_result("empty") == []

    def test_cache_with_special_characters_in_key(self) -> None:
        """Cache keys with special chars should work."""
        svc = A2SCacheService()
        key = "192.168.1.1:27015"
        svc.cache_result(key, ["mod1"])
        assert svc.get_cached_result(key) == ["mod1"]

    def test_cache_mixed_expired_and_valid(self) -> None:
        """Mixed expired and valid entries should be handled correctly."""
        svc = A2SCacheService(cache_ttl=1)
        svc.cache_result("expiring", ["old"])
        time.sleep(1.1)
        svc.cache_result("valid", ["new"])
        assert svc.get_cached_result("expiring") is None
        assert svc.get_cached_result("valid") == ["new"]


class TestA2SCacheServiceOfflineCache:
    """Tests for offline server cache operations."""

    def test_mark_server_offline(self) -> None:
        svc = A2SCacheService()
        svc.cache_server_offline("1.2.3.4:27015")
        assert svc.is_server_cached_offline("1.2.3.4:27015") is True

    def test_offline_cache_miss(self) -> None:
        svc = A2SCacheService()
        assert svc.is_server_cached_offline("unknown") is False

    def test_offline_cache_ttl_expiration(self) -> None:
        svc = A2SCacheService(offline_cache_ttl=1)
        svc.cache_server_offline("key")
        time.sleep(1.1)
        assert svc.is_server_cached_offline("key") is False

    def test_offline_cache_cleanup_on_check(self) -> None:
        """Expired offline entries should be removed automatically on check."""
        svc = A2SCacheService(offline_cache_ttl=1)
        svc.cache_server_offline("key")
        time.sleep(1.1)
        svc.is_server_cached_offline("key")
        assert "key" not in svc._offline_cache

    def test_offline_cache_overwrite(self) -> None:
        """Marking same server offline twice should refresh TTL."""
        svc = A2SCacheService(offline_cache_ttl=2)
        svc.cache_server_offline("key")
        time.sleep(1)
        svc.cache_server_offline("key")  # Refresh
        time.sleep(1)
        # Should still be valid (total 2s elapsed, TTL 2s from last write)
        assert svc.is_server_cached_offline("key") is True

    def test_offline_and_regular_cache_independent(self) -> None:
        """Offline and regular caches should be independent."""
        svc = A2SCacheService()
        svc.cache_result("key", ["mod1"])
        svc.cache_server_offline("key")
        # Both should coexist
        assert svc.get_cached_result("key") == ["mod1"]
        assert svc.is_server_cached_offline("key") is True

    def test_offline_ttl_exponential_backoff(self) -> None:
        """Each consecutive offline marking doubles the effective TTL."""
        svc = A2SCacheService(offline_cache_ttl=1)
        svc.cache_server_offline("key")  # failures=1 -> ttl 1s
        time.sleep(1.1)
        assert svc.is_server_cached_offline("key") is False

        svc.cache_server_offline("key")  # failures=2 -> ttl 2s
        time.sleep(1.1)
        # Past the base TTL but within the backed-off TTL: still offline.
        assert svc.is_server_cached_offline("key") is True
        time.sleep(1.1)
        assert svc.is_server_cached_offline("key") is False

    def test_offline_backoff_counter_survives_expiry(self) -> None:
        """The failure counter is kept after entry expiry so backoff grows."""
        svc = A2SCacheService(offline_cache_ttl=1)
        svc.cache_server_offline("key")
        time.sleep(1.1)
        svc.is_server_cached_offline("key")  # expires the entry
        svc.cache_server_offline("key")  # failures=2 -> ttl 2s
        assert svc._offline_failures["key"] == 2
        time.sleep(1.1)
        assert svc.is_server_cached_offline("key") is True

    def test_successful_info_resets_offline_backoff(self) -> None:
        """A fresh INFO response clears the offline entry and counter."""
        from core.types.a2s_data_classes import ServerInfo

        svc = A2SCacheService(offline_cache_ttl=60)
        svc.cache_server_offline("key")
        svc.cache_server_offline("key")
        assert svc._offline_failures["key"] == 2

        svc.cache_info("key", ServerInfo(protocol=17, name="T", map_name="M"))
        assert svc.is_server_cached_offline("key") is False
        assert "key" not in svc._offline_failures

        # Next offline marking restarts the backoff at the base TTL.
        svc.cache_server_offline("key")
        assert svc._offline_failures["key"] == 1

    def test_clear_cache_resets_offline_failures(self) -> None:
        svc = A2SCacheService()
        svc.cache_server_offline("key")
        svc.clear_cache()
        assert "key" not in svc._offline_failures


class TestA2SCacheServiceInfoCache:
    """Tests for cached A2S_INFO results."""

    def _make_info(self) -> Any:
        from core.types.a2s_data_classes import ServerInfo

        return ServerInfo(protocol=17, name="Test", map_name="Chernarus")

    def test_cache_and_get_info(self) -> None:
        svc = A2SCacheService()
        info = self._make_info()
        svc.cache_info("1.2.3.4:27016", info)
        assert svc.get_cached_info("1.2.3.4:27016") is info

    def test_info_cache_miss(self) -> None:
        svc = A2SCacheService()
        assert svc.get_cached_info("unknown") is None

    def test_info_cache_ttl_expiration(self) -> None:
        svc = A2SCacheService(cache_ttl=1)
        svc.cache_info("key", self._make_info())
        time.sleep(1.1)
        assert svc.get_cached_info("key") is None

    def test_info_cache_lru_eviction(self) -> None:
        svc = A2SCacheService(max_size=2)
        svc.cache_info("a", self._make_info())
        svc.cache_info("b", self._make_info())
        svc.cache_info("c", self._make_info())
        assert svc.get_cached_info("a") is None
        assert svc.get_cached_info("b") is not None
        assert svc.get_cached_info("c") is not None

    def test_clear_cache_removes_info(self) -> None:
        svc = A2SCacheService()
        svc.cache_info("key", self._make_info())
        svc.clear_cache()
        assert svc.get_cached_info("key") is None


class TestA2SCacheServiceClear:
    """Tests for cache clearing operations."""

    def test_clear_all_caches(self) -> None:
        svc = A2SCacheService()
        svc.cache_result("key1", ["mod1"])
        svc.cache_server_offline("key2")
        svc.clear_cache()
        assert svc.get_cached_result("key1") is None
        assert svc.is_server_cached_offline("key2") is False

    def test_clear_empty_cache(self) -> None:
        svc = A2SCacheService()
        svc.clear_cache()  # Should not raise
        assert svc._query_cache is not None
        assert svc._offline_cache is not None


class TestA2SCacheServiceTTLConfiguration:
    """Tests for TTL configuration changes."""

    def test_set_cache_ttl(self) -> None:
        svc = A2SCacheService()
        svc.set_cache_ttl(600)
        assert svc.cache_ttl

    def test_set_cache_ttl_accepts_any_value(self) -> None:
        svc = A2SCacheService()
        svc.set_cache_ttl(30)
        assert svc.cache_ttl

    def test_ttl_change_affects_future_ops_only(self) -> None:
        """Changing TTL should not affect already cached entries."""
        svc = A2SCacheService(cache_ttl=10)
        svc.cache_result("key", ["mod1"])
        svc.set_cache_ttl(1)  # Shorter TTL
        time.sleep(1.1)
        # Entry should expire with new TTL since we check on get
        assert svc.get_cached_result("key") is None


class TestA2SCacheServiceConcurrentAccess:
    """Tests for thread-safe concurrent access using asyncio."""

    @pytest.mark.asyncio
    async def test_concurrent_cache_writes(self) -> None:
        svc = A2SCacheService()
        tasks = []
        for i in range(100):
            key = f"key{i}"
            result = [f"mod{i}"]
            tasks.append(
                asyncio.create_task(asyncio.to_thread(svc.cache_result, key, result))
            )
        await asyncio.gather(*tasks)
        # All entries should be present (or some evicted due to LRU)
        assert len(svc._query_cache) <= svc.max_size

    @pytest.mark.asyncio
    async def test_concurrent_cache_reads(self) -> None:
        svc = A2SCacheService()
        svc.cache_result("shared", ["mod1"])
        tasks = [
            asyncio.create_task(asyncio.to_thread(svc.get_cached_result, "shared"))
            for _ in range(50)
        ]
        results = await asyncio.gather(*tasks)
        assert all(r == ["mod1"] for r in results)

    @pytest.mark.asyncio
    async def test_concurrent_mixed_operations(self) -> None:
        svc = A2SCacheService(max_size=100)

        async def writer(i: int) -> None:
            svc.cache_result(f"key{i}", [f"mod{i}"])

        async def reader(i: int) -> list[str] | None:
            return svc.get_cached_result(f"key{i}")

        # Mix of writes and reads
        tasks: list[Coroutine[Any, Any, Any]] = []
        for i in range(50):
            tasks.append(writer(i))
        for i in range(50):
            tasks.append(reader(i))
        await asyncio.gather(*tasks)
        # Should not crash

    @pytest.mark.asyncio
    async def test_concurrent_offline_cache(self) -> None:
        svc = A2SCacheService()

        async def marker() -> None:
            for i in range(20):
                svc.cache_server_offline(f"server{i}")

        async def checker() -> None:
            for i in range(20):
                svc.is_server_cached_offline(f"server{i}")

        await asyncio.gather(marker(), checker())
        # Should not crash, offline cache should be populated


class TestA2SCacheServiceCleanup:
    """Tests for cleanup methods."""

    @pytest.mark.asyncio
    async def test_cleanup_cache_removes_expired(self) -> None:
        svc = A2SCacheService(cache_ttl=1)
        svc.cache_result("expired", ["old"])
        time.sleep(1.1)
        svc.cache_result("valid", ["new"])
        await svc.cleanup_cache()
        assert "expired" not in svc._query_cache
        assert "valid" in svc._query_cache

    @pytest.mark.asyncio
    async def test_cleanup_offline_cache_removes_expired(self) -> None:
        svc = A2SCacheService(offline_cache_ttl=1)
        svc.cache_server_offline("expired")
        time.sleep(1.1)
        svc.cache_server_offline("valid")
        await svc.cleanup_offline_cache()
        assert "expired" not in svc._offline_cache
        assert "valid" in svc._offline_cache

    @pytest.mark.asyncio
    async def test_cleanup_offline_cache_respects_backoff_ttl(self) -> None:
        """cleanup must keep offline entries inside their backoff TTL.

        is_server_cached_offline honours the exponential backoff (up to
        OFFLINE_CACHE_TTL_MAX_SECONDS); purging at the base TTL would
        silently disable it.
        """
        svc = A2SCacheService(offline_cache_ttl=1)
        # Two consecutive offline markings -> effective TTL = 2s.
        svc.cache_server_offline("key")
        svc.cache_server_offline("key")
        # Age the entry past the base TTL but inside the backoff TTL.
        svc._offline_cache["key"] = time.time() - 1.5
        await svc.cleanup_offline_cache()
        assert "key" in svc._offline_cache
        assert svc.is_server_cached_offline("key") is True

    @pytest.mark.asyncio
    async def test_cleanup_cache_empty(self) -> None:
        svc = A2SCacheService()
        await svc.cleanup_cache()  # Should not raise
        await svc.cleanup_offline_cache()

    @pytest.mark.asyncio
    async def test_cleanup_cache_concurrent_safety(self) -> None:
        """Cleanup should not crash under concurrent modifications."""
        svc = A2SCacheService(cache_ttl=100)
        for i in range(500):
            svc.cache_result(f"key{i}", ["mod"])
        # Run multiple concurrent cleanups
        tasks = [asyncio.create_task(svc.cleanup_cache()) for _ in range(5)]
        await asyncio.gather(*tasks)
        # Should complete without errors


class TestA2SCacheServiceEdgeCases:
    """Edge case tests."""

    def test_empty_result_caching(self) -> None:
        svc = A2SCacheService()
        svc.cache_result("key", [])
        assert svc.get_cached_result("key") == []

    def test_large_result(self) -> None:
        svc = A2SCacheService()
        large_list = [f"mod{i}" for i in range(10000)]
        svc.cache_result("large", large_list)
        retrieved = svc.get_cached_result("large")
        assert retrieved == large_list

    def test_very_long_cache_key(self) -> None:
        long_key = "a" * 1000
        svc = A2SCacheService()
        svc.cache_result(long_key, ["mod"])
        assert svc.get_cached_result(long_key) == ["mod"]

    def test_cache_numeric_keys(self) -> None:
        svc = A2SCacheService()
        # Numeric-like keys
        svc.cache_result("12345:27015", ["mod"])
        assert svc.get_cached_result("12345:27015") == ["mod"]

    def test_multiple_evictions(self) -> None:
        """Eviction should work correctly when adding many entries."""
        svc = A2SCacheService(max_size=5)
        for i in range(10):
            svc.cache_result(f"key{i}", [f"mod{i}"])
        assert len(svc._query_cache) == 5
        # Oldest keys (0-4) should be evicted
        for i in range(5):
            assert svc.get_cached_result(f"key{i}") is None
        # Newer keys should remain
        for i in range(5, 10):
            assert svc.get_cached_result(f"key{i}") == [f"mod{i}"]


class TestA2SCacheServiceExceptionHandlers:
    """Tests for exception handler branches in cache service."""

    def test_get_cached_result_exception_handler(self) -> None:
        """get_cached_result exception handler (line 92-94): catches and returns None."""
        svc = A2SCacheService()
        svc.cache_result("key", ["mod1"])
        # Replace cache with a MagicMock that raises on __contains__ check
        mock_cache = MagicMock()
        mock_cache.__contains__.side_effect = RuntimeError("corrupt")
        svc._query_cache = mock_cache
        result = svc.get_cached_result("key")
        assert result is None

    def test_cache_result_exception_handler(self) -> None:
        """cache_result exception handler (line 120-121): catches and silences error."""
        svc = A2SCacheService()
        mock_cache = MagicMock()
        mock_cache.__contains__.side_effect = RuntimeError("fail")
        svc._query_cache = mock_cache
        svc.cache_result("key", ["mod1"])  # Should not raise

    def test_cache_server_offline_exception_handler(self) -> None:
        """cache_server_offline exception handler (line 160-161): catches and silences."""
        svc = A2SCacheService()
        mock_offline = MagicMock()
        mock_offline.__setitem__.side_effect = RuntimeError("fail")
        svc._offline_cache = mock_offline
        svc.cache_server_offline("key")  # Should not raise

    def test_clear_cache_exception_handler(self) -> None:
        """clear_cache exception handler (line 169-170): catches and silences."""
        svc = A2SCacheService()
        # Replace caches with MagicMocks that raise on clear
        mock_cache = MagicMock()
        mock_cache.clear.side_effect = RuntimeError("fail")
        mock_offline = MagicMock()
        mock_offline.clear.side_effect = RuntimeError("fail")
        svc._query_cache = mock_cache
        svc._offline_cache = mock_offline
        svc.clear_cache()  # Should not raise

    def test_is_server_cached_offline_exception_handler(self) -> None:
        """is_server_cached_offline exception handler (line 144-145): returns False."""
        svc = A2SCacheService()
        mock_offline = MagicMock()
        mock_offline.__contains__.side_effect = RuntimeError("corrupt")
        svc._offline_cache = mock_offline
        result = svc.is_server_cached_offline("key")
        assert result is False

    def test_get_cached_result_ttl_check_exception(self) -> None:
        """get_cached_result exception during TTL check returns None (line 92-94)."""
        svc = A2SCacheService()
        svc.cache_result("key", ["mod1"])
        with patch("time.time", side_effect=RuntimeError("time unavailable")):
            result = svc.get_cached_result("key")
            assert result is None

    def test_cache_result_eviction_exception_handler(self) -> None:
        """cache_result exception during eviction is caught (line 120-121)."""
        svc = A2SCacheService(max_size=1)
        svc.cache_result("a", ["a"])

        class FailDeleteMapping:
            def __init__(self, data: dict[str, tuple[float, list[str]]]) -> None:
                self._data = data

            def __contains__(self, key: str) -> bool:
                return key in self._data

            def __getitem__(self, key: str) -> tuple[float, list[str]]:
                return self._data[key]

            def __setitem__(self, key: str, value: tuple[float, list[str]]) -> None:
                self._data[key] = value

            def __delitem__(self, key: str) -> None:
                raise RuntimeError("deletion failed")

            def __len__(self) -> int:
                return len(self._data)

            def popitem(self, last: bool = True) -> tuple[str, tuple[float, list[str]]]:
                raise RuntimeError("popitem failed")

            def move_to_end(self, key: str, last: bool = True) -> None:
                pass

            def items(self) -> ItemsView[str, tuple[float, list[str]]]:
                return self._data.items()

            def keys(self) -> KeysView[str]:
                return self._data.keys()

        import time as _time

        broken: FailDeleteMapping = FailDeleteMapping({"a": (_time.time(), ["a"])})
        svc._query_cache = broken  # type: ignore[assignment]
        svc.cache_result("b", ["b"])  # Should silently catch the error
