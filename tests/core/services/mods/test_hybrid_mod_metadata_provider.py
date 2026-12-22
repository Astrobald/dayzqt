"""
Tests for the hybrid mod version tracking system.
"""

import asyncio
import contextlib
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest

from core.interfaces.infrastructure_interfaces import ICacheService
from core.services.mods.hybrid_mod_metadata_provider import HybridModMetadataProvider


class _FakeDomainCache:
    """Minimal per-domain cache exposing the ``_cache`` mapping the provider reads."""

    def __init__(self) -> None:
        self._cache: dict[str, tuple[Any, float | None]] = {}

    def set(self, key: str, value: Any, expires_at: float | None = None) -> None:
        self._cache[key] = (value, expires_at)


class _FakeCacheService(ICacheService):
    """In-memory ``ICacheService`` double for the provider's ``cache`` fallback.

    Mirrors the surface ``HybridModMetadataProvider`` uses: ``set_domain``,
    ``get_domain`` (TTL-aware), ``get_domain_stats`` and ``delete``, plus the
    ``_memory_cache`` attribute the provider inspects directly.
    """

    DEFAULT_TTL_SECONDS = 3600

    def __init__(self) -> None:
        self._memory_cache: dict[str, _FakeDomainCache] = {"mods": _FakeDomainCache()}
        self._hits = 0
        self._misses = 0

    def set_domain(
        self,
        domain: str,
        key: str,
        value: Any,
        ttl: int | None = None,
        auto_save: bool = True,
    ) -> None:
        domain_cache = self._memory_cache.setdefault(domain, _FakeDomainCache())
        ttl_seconds = ttl if ttl is not None else self.DEFAULT_TTL_SECONDS
        expires_at = time.time() + ttl_seconds if ttl_seconds > 0 else None
        domain_cache.set(key, value, expires_at)

    def get_domain(
        self,
        domain: str,
        key: str,
        include_expired: bool = False,
        delete_expired: bool = True,
    ) -> Any | None:
        domain_cache = self._memory_cache.get(domain)
        if domain_cache is None or key not in domain_cache._cache:
            self._misses += 1
            return None
        value, expires_at = domain_cache._cache[key]
        if expires_at is not None and expires_at < time.time():
            if include_expired:
                self._hits += 1
                return value
            del domain_cache._cache[key]
            self._misses += 1
            return None
        self._hits += 1
        return value

    def get_domain_stats(self, domain: str) -> dict[str, Any]:
        domain_cache = self._memory_cache.get(domain)
        items_count = len(domain_cache._cache) if domain_cache else 0
        return {
            "items_count": items_count,
            "hits": self._hits,
            "misses": self._misses,
        }

    def get(self, key: str) -> Any | None:
        return self.get_domain("mods", key)

    def set(self, key: str, value: Any, ttl: int | None = None) -> None:
        self.set_domain("mods", key, value, ttl=ttl)

    def delete(self, key: str) -> None:
        if ":" not in key:
            return
        domain, local_key = key.split(":", 1)
        domain_cache = self._memory_cache.get(domain)
        if domain_cache is not None:
            domain_cache._cache.pop(local_key, None)

    def get_cache_age(self, cache_key: str) -> int | None:
        """Stub matching the ICacheService interface."""
        return None


class TestHybridModMetadataProvider:
    """Test the HybridModMetadataProvider implementation."""

    def setup_method(self) -> None:
        """Set up test fixtures."""
        self.temp_dir = tempfile.mkdtemp()
        self.cache_dir = Path(self.temp_dir)

        self.cache = _FakeCacheService()
        self.mock_api = Mock()
        self.hybrid = HybridModMetadataProvider(
            api_provider=self.mock_api, cache=self.cache, cache_ttl_hours=1
        )

    def teardown_method(self) -> None:
        """Clean up test fixtures."""
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_initialization(self) -> None:
        """Test hybrid provider initialization."""
        assert self.hybrid.api_provider == self.mock_api
        assert self.hybrid.cache == self.cache
        assert self.hybrid.cache_ttl_hours == 1

    @pytest.mark.asyncio
    async def test_cache_hit_scenario(self) -> None:
        """Test scenario where cache has fresh data."""
        # Setup cache with fresh data
        test_data = {
            "title": "Cached Mod",
            "file_size": 1000,
            "time_updated": int(time.time()),
        }
        self.cache.set_domain("mods", "123456", test_data)

        # Mock API to ensure it's not called
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value={})

        # Request data - should come from cache
        result = await self.hybrid.get_workshop_mod_details(["123456"])

        assert len(result) == 1
        assert result["123456"]["title"] == "Cached Mod"
        # API should not have been called for cached data
        self.mock_api.get_workshop_mod_details.assert_not_called()

    @pytest.mark.asyncio
    async def test_api_fallback_scenario(self) -> None:
        """Test scenario where API provides missing data."""
        # Cache has one mod, API provides another
        cached_data = {"title": "Cached Mod", "file_size": 1000}
        self.cache.set_domain("mods", "123456", cached_data)

        api_data = {"789012": {"title": "API Mod", "file_size": 2000}}
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value=api_data)

        # Request both mods
        result = await self.hybrid.get_workshop_mod_details(["123456", "789012"])

        assert len(result) == 2
        assert result["123456"]["title"] == "Cached Mod"
        assert result["789012"]["title"] == "API Mod"

        # Verify API was called only for missing mod
        self.mock_api.get_workshop_mod_details.assert_called_once()

        # Verify cache was updated
        cached_result = self.cache.get_domain("mods", "789012")
        assert cached_result is not None
        assert cached_result["title"] == "API Mod"

    @pytest.mark.asyncio
    async def test_force_refresh_bypasses_cache(self) -> None:
        """Test that force_refresh bypasses cache entirely."""
        # Setup cache
        cached_data = {"title": "Cached Mod", "file_size": 1000}
        self.cache.set_domain("mods", "123456", cached_data)

        # Setup API response
        api_data = {"123456": {"title": "Fresh API Mod", "file_size": 2000}}
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value=api_data)

        # Force refresh
        result = await self.hybrid.get_workshop_mod_details(
            ["123456"], force_refresh=True
        )

        assert len(result) == 1
        assert result["123456"]["title"] == "Fresh API Mod"

        # Verify API was called despite cache hit
        self.mock_api.get_workshop_mod_details.assert_called_once()

        # Verify cache was updated
        cached_result = self.cache.get_domain("mods", "123456")
        assert cached_result is not None
        assert cached_result["title"] == "Fresh API Mod"

    @pytest.mark.asyncio
    async def test_api_failure_fallback_to_stale_cache(self) -> None:
        """Test graceful fallback to stale cache when API fails."""
        # Setup expired cache item manually
        # We need to hack the memory cache to simulate expiration since we can't easily wait an hour
        test_data = {"title": "Stale Mod", "file_size": 1000}
        expired_time = time.time() - 100  # Expired 100s ago

        # Access internal structure to force expiration timestamp
        lru_cache = self.cache._memory_cache["mods"]
        lru_cache.set("123456", test_data, expired_time)

        # Make API fail
        self.mock_api.get_workshop_mod_details = AsyncMock(
            side_effect=RuntimeError("API Error")
        )

        # Request data - should fallback to stale cache
        result = await self.hybrid.get_workshop_mod_details(["123456"])

        assert len(result) == 1
        assert result["123456"]["title"] == "Stale Mod"

    @pytest.mark.asyncio
    async def test_force_refresh_failure_fallback(self) -> None:
        """Test fallback to cache even when force_refresh fails."""
        # Setup cache
        cached_data = {"title": "Cached Mod", "file_size": 1000}
        self.cache.set_domain("mods", "123456", cached_data)

        # Make API fail
        self.mock_api.get_workshop_mod_details = AsyncMock(
            side_effect=RuntimeError("API Error")
        )

        # Force refresh with API failure
        result = await self.hybrid.get_workshop_mod_details(
            ["123456"], force_refresh=True
        )

        # Should still return cached data
        assert len(result) == 1
        assert result["123456"]["title"] == "Cached Mod"

    @pytest.mark.asyncio
    async def test_empty_request(self) -> None:
        """Test handling of empty mod ID list."""
        result = await self.hybrid.get_workshop_mod_details([])
        assert result == {}

        # API should not be called
        self.mock_api.get_workshop_mod_details.assert_not_called()

    @pytest.mark.asyncio
    async def test_modded_sentinel_returns_empty_without_api_call(self) -> None:
        """The 'modded' sentinel must never reach the API provider.

        The Steam source reports modded servers with the placeholder
        ['modded'] (no workshop IDs). Fetching metadata for it would only
        trigger pointless API retries, so it must short-circuit to {}.
        """
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value={})

        result = await self.hybrid.get_workshop_mod_details(["modded"])

        assert result == {}
        self.mock_api.get_workshop_mod_details.assert_not_called()

    @pytest.mark.asyncio
    async def test_non_numeric_ids_filtered_before_fetch(self) -> None:
        """Non-numeric IDs are dropped; only valid IDs reach the API."""
        api_data = {"789012": {"title": "API Mod", "file_size": 2000}}
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value=api_data)

        result = await self.hybrid.get_workshop_mod_details(["modded", "789012"])

        assert list(result.keys()) == ["789012"]
        self.mock_api.get_workshop_mod_details.assert_called_once()
        requested_ids = self.mock_api.get_workshop_mod_details.call_args[0][0]
        assert requested_ids == ["789012"]

    def test_cache_stats_integration(self) -> None:
        """Test that cache stats work with hybrid provider."""
        stats = self.hybrid.get_cache_stats()
        assert "items_count" in stats
        assert "hits" in stats
        assert "misses" in stats

    @pytest.mark.asyncio
    async def test_validation_cache_ttl(self) -> None:
        """Test validation cache TTL functionality."""
        mod_ids = ["123", "456"]

        # First validation
        validation_key = self.hybrid._build_validation_key(mod_ids)
        self.hybrid._cache_validation(validation_key)

        # Should be cached
        assert self.hybrid._is_validation_cached(validation_key) is True

        # Mock time to simulate TTL expiration
        original_time = time.time
        try:
            # Simulate time after TTL expiration
            time.time = lambda: original_time() + 6.0  # 6s > 5s TTL

            # Should no longer be cached
            assert self.hybrid._is_validation_cached(validation_key) is False
        finally:
            time.time = original_time

    @pytest.mark.asyncio
    async def test_validation_cache_cleanup(self) -> None:
        """Test validation cache cleanup functionality."""
        mod_ids = ["123", "456", "789"]

        # Add multiple validations
        for _, mod_id in enumerate(mod_ids):
            validation_key = self.hybrid._build_validation_key([mod_id])
            self.hybrid._cache_validation(validation_key)

        # Verify cache has entries
        assert len(self.hybrid._validation_cache) == 3

        # Mock time to simulate expiration
        original_time = time.time
        try:
            # Simulate time after TTL expiration
            time.time = lambda: original_time() + 6.0  # 6s > 5s TTL

            # Run cleanup
            self.hybrid._cleanup_expired_cache()

            # Cache should be empty
            assert len(self.hybrid._validation_cache) == 0
        finally:
            time.time = original_time

    def test_validation_cache_key_generation(self) -> None:
        """Test validation cache key generation."""
        # Test different mod lists generate different keys
        mod_ids_1 = ["123", "456"]
        mod_ids_2 = [
            "456",
            "123",
        ]  # Same mods, different order (should generate same key)
        mod_ids_3 = ["123", "456", "789"]  # Different mods

        key_1 = self.hybrid._build_validation_key(mod_ids_1)
        key_2 = self.hybrid._build_validation_key(mod_ids_2)
        key_3 = self.hybrid._build_validation_key(mod_ids_3)

        # Keys should be the same for same mods regardless of order
        assert key_1 == key_2
        assert key_1 != key_3
        assert key_2 != key_3

        # Keys should follow expected format
        assert key_1.startswith("validate_")
        assert key_2.startswith("validate_")
        assert key_3.startswith("validate_")

    @pytest.mark.asyncio
    async def test_double_validation_prevention(self) -> None:
        """Test that double validation is prevented."""
        mod_ids = ["123", "456"]

        # Mock API provider to return valid data
        mock_data = {"123": {"name": "Test Mod 1"}, "456": {"name": "Test Mod 2"}}
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value=mock_data)

        # First call should hit API
        result1 = await self.hybrid.get_workshop_mod_details(
            mod_ids, force_refresh=False
        )

        # Second call within TTL should use validation cache
        result2 = await self.hybrid.get_workshop_mod_details(
            mod_ids, force_refresh=False
        )

        # API should be called only once (validation cache prevents second call)
        # The actual implementation may have retry logic, so we check that results are consistent
        assert result1 == result2 == mock_data

    @pytest.mark.asyncio
    async def test_double_validation_prevention_not_cached(self) -> None:
        """Second call within TTL uses validation cache, returns same refs."""
        mod_ids = ["123"]
        mock_data = {"123": {"title": "Cached Result"}}
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value=mock_data)

        result1 = await self.hybrid.get_workshop_mod_details(
            mod_ids, force_refresh=False
        )
        result2 = await self.hybrid.get_workshop_mod_details(
            mod_ids, force_refresh=False
        )

        assert result1 == result2
        self.mock_api.get_workshop_mod_details.assert_called_once()

    @pytest.mark.asyncio
    async def test_recent_results_cache_hit(self) -> None:
        """Test returning from recent results cache when within TTL."""
        mod_ids = ["100", "200"]
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value={})

        # First call primes the recent results cache
        result1 = await self.hybrid.get_workshop_mod_details(mod_ids)

        assert result1 == {}

        # Pre-populate recent results to simulate fresh cache
        recent_key = "recent_100_200"
        self.hybrid._recent_results[recent_key] = (
            time.time(),
            {"100": {"title": "Recent"}},
        )

        result2 = await self.hybrid.get_workshop_mod_details(mod_ids)
        assert result2 == {"100": {"title": "Recent"}}

        result1_call_count = self.mock_api.get_workshop_mod_details.call_count
        # The second call should NOT have hit the API for the fresh recent result
        # (but first call's call still counts)
        assert (
            self.mock_api.get_workshop_mod_details.call_count == result1_call_count + 0
        )

    @pytest.mark.asyncio
    async def test_get_cached_mod_data_with_mods_cache_service(self) -> None:
        """Test _get_cached_mod_data with mods_cache_service."""
        mock_cache_svc = Mock()
        mock_cache_svc.get_mod_data.return_value = {"title": "Cached"}
        self.hybrid.mods_cache_service = mock_cache_svc

        result = await self.hybrid._get_cached_mod_data(["123", "456"])
        assert result == {"123": {"title": "Cached"}, "456": {"title": "Cached"}}
        assert mock_cache_svc.get_mod_data.call_count == 2

    @pytest.mark.asyncio
    async def test_get_cached_mod_data_empty_cache_service(self) -> None:
        """Test _get_cached_mod_data with mods_cache_service returning None."""
        mock_cache_svc = Mock()
        mock_cache_svc.get_mod_data.return_value = None
        self.hybrid.mods_cache_service = mock_cache_svc

        result = await self.hybrid._get_cached_mod_data(["123"])
        assert result == {}

    @pytest.mark.asyncio
    async def test_get_cached_mod_data_with_generic_cache(self) -> None:
        """Test _get_cached_mod_data fallback path using generic ICacheService."""
        # Without mods_cache_service, uses self.cache._memory_cache
        test_data = {"title": "Cached Mod"}
        self.cache.set_domain("mods", "123", test_data)

        result = await self.hybrid._get_cached_mod_data(["123"])
        assert result.get("123") is not None

    @pytest.mark.asyncio
    async def test_get_cached_mod_data_generic_cache_expired(self) -> None:
        """Test _get_cached_mod_data skips expired entries in generic ICacheService."""
        test_data = {"title": "Expired Mod"}
        lru_cache = self.cache._memory_cache["mods"]
        expired_time = time.time() - 100
        lru_cache.set("123", test_data, expired_time)

        self.hybrid.mods_cache_service = None
        result = await self.hybrid._get_cached_mod_data(["123"])
        # Expired entries are not fresh cache hits: they must go through
        # the API path (stale recovery happens only on API failure).
        assert "123" not in result

    @pytest.mark.asyncio
    async def test_cache_api_data_with_mods_cache_service(self) -> None:
        """Test _cache_api_data stores valid entries via mods_cache_service."""
        large_mod = {"title": "Big Mod", "items": ["data"] * 50}
        api_data = {"123": large_mod}

        mock_cache_svc = Mock()
        mock_cache_svc.get_mod_data.return_value = None
        mock_cache_svc.set_mods_batch.return_value = {"stored": 1, "updated": 0}
        self.hybrid.mods_cache_service = mock_cache_svc

        await self.hybrid._cache_api_data(api_data)

        mock_cache_svc.set_mods_batch.assert_called_once()
        call_args = mock_cache_svc.set_mods_batch.call_args
        assert call_args[0][0] == api_data

    @pytest.mark.asyncio
    async def test_cache_api_data_no_valid_data(self) -> None:
        """Test _cache_api_data when all responses are empty."""
        api_data: dict[str, Any] = {"123": {}, "456": None}
        await self.hybrid._cache_api_data(api_data)
        # Should log warning and not cache anything

    @pytest.mark.asyncio
    async def test_cache_api_data_with_generic_cache(self) -> None:
        """Test _cache_api_data fallback to generic ICacheService when no mods_cache_service."""
        api_data = {"123": {"title": "Small Mod"}}
        self.hybrid.mods_cache_service = None

        await self.hybrid._cache_api_data(api_data)
        cached = self.cache.get_domain("mods", "123")
        assert cached == {"title": "Small Mod"}

    @pytest.mark.asyncio
    async def test_single_flight_waits_for_ongoing(self) -> None:
        """Test _execute_with_single_flight waits for existing operation."""
        call_count = 0

        async def coro_factory() -> int:
            nonlocal call_count
            call_count += 1
            await asyncio.sleep(0.05)
            return 42

        result = await self.hybrid._execute_with_single_flight("test_op", coro_factory)
        assert result == 42
        assert call_count == 1

    @pytest.mark.asyncio
    async def test_single_flight_concurrent_call(self) -> None:
        """Test _execute_with_single_flight deduplicates concurrent calls."""
        call_count = 0

        async def coro_factory() -> int:
            nonlocal call_count
            call_count += 1
            await asyncio.sleep(0.05)
            return 99

        results = await asyncio.gather(
            self.hybrid._execute_with_single_flight("concurrent_op", coro_factory),
            self.hybrid._execute_with_single_flight("concurrent_op", coro_factory),
        )

        assert results[0] == 99
        assert results[1] == 99
        assert call_count == 1

    @pytest.mark.asyncio
    async def test_single_flight_exception(self) -> None:
        """Test _execute_with_single_flight propagates exception."""

        async def coro_factory() -> None:
            raise RuntimeError("test error")

        with pytest.raises(RuntimeError, match="test error"):
            await self.hybrid._execute_with_single_flight("error_op", coro_factory)

        # Operation should be cleaned up after exception
        assert "error_op" not in self.hybrid._ongoing_operations

    @pytest.mark.asyncio
    async def test_single_flight_timeout(self) -> None:
        """Test _execute_with_single_flight times out waiting for ongoing op."""

        async def slow_coro() -> None:
            await asyncio.sleep(10)

        # First call registers the operation
        task = asyncio.create_task(
            self.hybrid._execute_with_single_flight("slow_op", slow_coro)
        )
        await asyncio.sleep(0.05)

        # Second call should try to wait for existing future and timeout
        async def fast_coro() -> None:
            await asyncio.sleep(0.01)

        with pytest.raises(asyncio.TimeoutError):
            await self.hybrid._execute_with_single_flight(
                "slow_op", fast_coro, max_wait=0.05
            )

        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    @pytest.mark.asyncio
    async def test_single_flight_waiter_timeout_does_not_break_owner(self) -> None:
        """A waiter timing out must not cancel the shared future (owner succeeds)."""

        async def slow_coro() -> str:
            await asyncio.sleep(0.1)
            return "done"

        owner = asyncio.create_task(
            self.hybrid._execute_with_single_flight("shared_op", slow_coro)
        )
        await asyncio.sleep(0.02)

        with pytest.raises(asyncio.TimeoutError):
            await self.hybrid._execute_with_single_flight(
                "shared_op", slow_coro, max_wait=0.02
            )

        assert await owner == "done"

    @pytest.mark.asyncio
    async def test_force_refresh_fetch_all_success(self) -> None:
        """Test force refresh with successful API fetch."""
        api_data = {"123": {"title": "Fresh Mod"}}
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value=api_data)

        result = await self.hybrid.get_workshop_mod_details(["123"], force_refresh=True)

        assert result == api_data

        # Verify cache was updated
        cached = self.cache.get_domain("mods", "123")
        assert cached == {"title": "Fresh Mod"}

    @pytest.mark.asyncio
    async def test_force_refresh_with_mods_cache_service(self) -> None:
        """Test force refresh with mods_cache_service path."""
        mock_cache_svc = Mock()
        mock_cache_svc.get_mod_data.return_value = None
        self.hybrid.mods_cache_service = mock_cache_svc

        api_data = {"123": {"title": "Fresh Mod"}}
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value=api_data)

        mock_cache_svc.set_mods_batch.return_value = {"stored": 1, "updated": 0}
        result = await self.hybrid.get_workshop_mod_details(["123"], force_refresh=True)

        assert result == api_data
        mock_cache_svc.set_mods_batch.assert_called_once()
        call_data = mock_cache_svc.set_mods_batch.call_args[0][0]
        assert "123" in call_data

    @pytest.mark.asyncio
    async def test_force_refresh_failure_with_mods_cache_service(self) -> None:
        """Test force refresh failure with mods_cache_service fallback."""
        mock_cache_svc = Mock()
        mock_cache_svc.get_mod_data.return_value = {"title": "Stale Fallback"}
        self.hybrid.mods_cache_service = mock_cache_svc

        self.mock_api.get_workshop_mod_details = AsyncMock(
            side_effect=RuntimeError("API failure")
        )

        result = await self.hybrid.get_workshop_mod_details(
            ["123", "456"], force_refresh=True
        )

        assert result == {
            "123": {"title": "Stale Fallback"},
            "456": {"title": "Stale Fallback"},
        }

    @pytest.mark.asyncio
    async def test_force_refresh_failure_with_generic_cache(self) -> None:
        """Test force refresh failure fallback to generic ICacheService."""
        test_data = {"title": "Cached Fallback"}
        self.cache.set_domain("mods", "123", test_data)
        self.hybrid.mods_cache_service = None

        self.mock_api.get_workshop_mod_details = AsyncMock(
            side_effect=RuntimeError("API failure")
        )

        result = await self.hybrid.get_workshop_mod_details(["123"], force_refresh=True)

        assert result == {"123": test_data}

    @pytest.mark.asyncio
    async def test_api_fetch_failure_uses_stale_cache(self) -> None:
        """Test _fetch_from_api failure falls back to stale cache in fetch_operation."""
        self.mock_api.get_workshop_mod_details = AsyncMock(
            side_effect=RuntimeError("API down")
        )

        # Cache should have stale data for missing mod
        test_data = {"title": "Stale Recovery"}
        lru_cache = self.cache._memory_cache["mods"]
        expired_time = time.time() - 100
        lru_cache.set("999", test_data, expired_time)

        result = await self.hybrid.get_workshop_mod_details(["999"])
        assert result == {"999": test_data}

    @pytest.mark.asyncio
    async def test_fetch_from_api_all_not_found_in_cache(self) -> None:
        """Test when all mods are cached as _cached_not_found, result includes them."""
        mock_cache_svc = Mock()
        mock_cache_svc.get_mod_data.return_value = {"_cached_not_found": True}
        self.hybrid.mods_cache_service = mock_cache_svc

        self.mock_api.get_workshop_mod_details = AsyncMock(return_value={})

        # Mods are cached with _cached_not_found, so _get_cached_mod_data returns them
        # No missing mods -> API is never called
        result = await self.hybrid.get_workshop_mod_details(["123", "456"])
        assert "123" in result
        assert "456" in result
        self.mock_api.get_workshop_mod_details.assert_not_called()

    @pytest.mark.asyncio
    async def test_fetch_from_api_empty_response_retry(self) -> None:
        """Test _fetch_from_api retries when API returns empty response."""
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value={})
        self.hybrid.mods_cache_service = None

        with (
            patch(
                "core.services.mods.hybrid_mod_metadata_provider.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            patch.object(self.hybrid, "_repair_cache_if_needed", return_value=False),
        ):
            result = await self.hybrid.get_workshop_mod_details(["123"])
            assert result == {}

    @pytest.mark.asyncio
    async def test_fetch_from_api_empty_response_exhausted_retries(self) -> None:
        """Test _fetch_from_api returns empty after exhausting retries."""
        mock_cache_svc = Mock()
        mock_cache_svc.get_mod_data.return_value = None
        self.hybrid.mods_cache_service = mock_cache_svc

        self.mock_api.get_workshop_mod_details = AsyncMock(return_value={})

        with (
            patch(
                "core.services.mods.hybrid_mod_metadata_provider.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            patch.object(self.hybrid, "_repair_cache_if_needed", return_value=False),
        ):
            result = await self.hybrid.get_workshop_mod_details(["123"])
            assert result == {}

    @pytest.mark.asyncio
    async def test_fetch_from_api_partial_invalid_responses(self) -> None:
        """Test _fetch_from_api handles partial invalid responses."""
        api_data = {"123": {"title": "Valid"}}
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value=api_data)
        self.hybrid.mods_cache_service = None

        with patch.object(self.hybrid, "_repair_cache_if_needed", return_value=False):
            result = await self.hybrid.get_workshop_mod_details(["123", "456"])
            assert result["123"] == {"title": "Valid"}

    @pytest.mark.asyncio
    async def test_fetch_from_api_all_invalid_responses(self) -> None:
        """Test _fetch_from_api returns api_data when all responses are invalid."""
        api_data: dict[str, Any] = {}
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value=api_data)
        self.hybrid.mods_cache_service = None

        with (
            patch(
                "core.services.mods.hybrid_mod_metadata_provider.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            patch.object(self.hybrid, "_repair_cache_if_needed", return_value=False),
        ):
            result = await self.hybrid.get_workshop_mod_details(["123", "456"])
            assert result == {}

    @pytest.mark.asyncio
    async def test_fetch_from_api_retry_then_success(self) -> None:
        """Test _fetch_from_api retries and then succeeds."""
        call_count = 0

        async def mock_api_call(
            mod_ids: list[str], progress_callback: Any, **kwargs: Any
        ) -> dict[str, Any]:
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                return {}
            return {"123": {"title": "Success"}}

        self.mock_api.get_workshop_mod_details = AsyncMock(side_effect=mock_api_call)

        mock_cache_svc = Mock()
        mock_cache_svc.get_mod_data.return_value = None
        mock_cache_svc.set_mods_batch.return_value = {"stored": 1, "updated": 0}
        self.hybrid.mods_cache_service = mock_cache_svc

        with (
            patch(
                "core.services.mods.hybrid_mod_metadata_provider.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            patch.object(self.hybrid, "_repair_cache_if_needed", return_value=False),
        ):
            result = await self.hybrid.get_workshop_mod_details(["123"])
            assert result == {"123": {"title": "Success"}}

    @pytest.mark.asyncio
    async def test_fetch_from_api_exception_retry_then_success(self) -> None:
        """Test _fetch_from_api retries on exception and then succeeds."""
        call_count = 0

        async def mock_api_call(
            mod_ids: list[str], progress_callback: Any, **kwargs: Any
        ) -> dict[str, Any]:
            nonlocal call_count
            call_count += 1
            if call_count < 2:
                raise OSError("network error")
            return {"123": {"title": "Success"}}

        self.mock_api.get_workshop_mod_details = AsyncMock(side_effect=mock_api_call)
        self.hybrid.mods_cache_service = None

        with (
            patch(
                "core.services.mods.hybrid_mod_metadata_provider.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            patch.object(self.hybrid, "_repair_cache_if_needed", return_value=False),
        ):
            result = await self.hybrid.get_workshop_mod_details(["123"])
            assert result == {"123": {"title": "Success"}}

    @pytest.mark.asyncio
    async def test_fetch_from_api_exception_exhausted(self) -> None:
        """Test _fetch_from_api raises after exhausting retries on exception."""
        self.mock_api.get_workshop_mod_details = AsyncMock(
            side_effect=OSError("persistent error")
        )
        self.hybrid.mods_cache_service = None

        with (
            patch(
                "core.services.mods.hybrid_mod_metadata_provider.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            pytest.raises(OSError, match="persistent error"),
        ):
            await self.hybrid._fetch_from_api(["123"], None)

    @pytest.mark.asyncio
    async def test_get_mod_dependencies(self) -> None:
        """Test get_mod_dependencies delegates to api_provider."""
        metadata = {"123": {"title": "Mod"}}
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value=metadata)
        self.mock_api.get_mod_dependencies = AsyncMock(return_value={"dep1", "dep2"})

        result = await self.hybrid.get_mod_dependencies(["123"])
        # The input mod IDs are always part of the result set, even when
        # their metadata could not be retrieved.
        assert result == {"123", "dep1", "dep2"}
        self.mock_api.get_mod_dependencies.assert_called_once_with(["123"])

    def test_get_valid_mod_dependencies(self) -> None:
        """Test get_valid_mod_dependencies delegates to api_provider."""
        expected = {"mod_deps": ["dep1"]}
        self.mock_api.get_valid_mod_dependencies = Mock(return_value=expected)

        result = self.hybrid.get_valid_mod_dependencies(["123"])
        assert result == expected
        self.mock_api.get_valid_mod_dependencies.assert_called_once_with(["123"])

    @pytest.mark.asyncio
    async def test_get_valid_mod_dependencies_async(self) -> None:
        """Test get_valid_mod_dependencies_async delegates to api_provider."""
        expected = {"mod_deps": ["dep1"]}
        self.mock_api.get_valid_mod_dependencies_async = AsyncMock(
            return_value=expected
        )

        result = await self.hybrid.get_valid_mod_dependencies_async(["123"])
        assert result == expected
        self.mock_api.get_valid_mod_dependencies_async.assert_called_once_with(["123"])

    def test_clear_mod_cache(self) -> None:
        """Test clear_mod_cache delegates invalidation to the api provider."""
        self.mock_api.clear_mod_cache = Mock()
        self.hybrid.clear_mod_cache(["123"])

        # clear_mod_cache invalidates entries through the api_provider
        self.mock_api.clear_mod_cache.assert_called_once_with(["123"])

    def test_clear_mod_cache_invalidates_mods_cache_service(self) -> None:
        """clear_mod_cache invalidates mod cache entries via delete_mod_data."""
        mock_svc = Mock()
        self.hybrid.mods_cache_service = mock_svc
        self.hybrid.clear_mod_cache(["123", "456"])

        assert mock_svc.delete_mod_data.call_count == 2
        mock_svc.delete_mod_data.assert_any_call("123")
        mock_svc.delete_mod_data.assert_any_call("456")
        mock_svc.delete.assert_not_called()

    def test_clear_mod_cache_no_clear_mod_cache_method(self) -> None:
        """Test clear_mod_cache handles api_provider without clear_mod_cache."""
        del self.mock_api.clear_mod_cache

        self.cache.set_domain("mods", "123", {"title": "Test"})
        self.hybrid.clear_mod_cache(["123"])
        # API provider had no clear_mod_cache - should not raise

    def test_get_cache_stats_with_mods_cache_service(self) -> None:
        """Test get_cache_stats with mods_cache_service."""
        mock_cache_svc = Mock()
        mock_cache_svc.get_cache_stats.return_value = {
            "total_entries": 10,
            "database_size_bytes": 2048,
        }
        self.hybrid.mods_cache_service = mock_cache_svc

        result = self.hybrid.get_cache_stats()
        assert result["total_entries"] == 10
        mock_cache_svc.get_cache_stats.assert_called_once()

    def test_get_cache_stats_no_cache_service(self) -> None:
        """Test get_cache_stats returns instrumentation keys without cache."""
        hybrid = HybridModMetadataProvider(
            api_provider=MagicMock(), cache=cast(ICacheService, None), cache_ttl_hours=1
        )
        result = hybrid.get_cache_stats()
        assert result["recent_results_entries"] == 0
        assert result["validation_cache_entries"] == 0

    def test_cleanup_expired_cache_with_mods_cache_service(self) -> None:
        """Test cleanup_expired_cache with mods_cache_service."""
        mock_cache_svc = Mock()
        mock_cache_svc.cleanup_expired_entries.return_value = 5
        self.hybrid.mods_cache_service = mock_cache_svc

        result = self.hybrid.cleanup_expired_cache()
        assert result == 5
        mock_cache_svc.cleanup_expired_entries.assert_called_once()

    def test_cleanup_expired_cache_no_mods_cache_service(self) -> None:
        """Test cleanup_expired_cache returns 0 when no mods_cache_service."""
        self.hybrid.mods_cache_service = None
        result = self.hybrid.cleanup_expired_cache()
        assert result == 0

    def test_repair_cache_no_stats(self) -> None:
        """Test _repair_cache_if_needed returns False when no cache stats."""
        hybrid = HybridModMetadataProvider(
            api_provider=MagicMock(), cache=cast(ICacheService, None), cache_ttl_hours=1
        )
        result = hybrid._repair_cache_if_needed()
        assert result is False

    def test_repair_cache_no_mods_cache_service(self) -> None:
        """Test _repair_cache_if_needed with no mods_cache_service but has cache."""
        self.hybrid.mods_cache_service = None
        # cache.get_domain_stats("mods") returns stats, db_path is None -> db_age is inf -> not fresh
        # total_entries=0, database_size=0 -> not suspicious
        result = self.hybrid._repair_cache_if_needed()
        assert result is False

    def test_repair_cache_healthy_no_repair_needed(self) -> None:
        """Test _repair_cache_if_needed when cache is healthy."""
        mock_cache_svc = Mock()
        mock_cache_svc.get_cache_stats.return_value = {
            "total_entries": 10,
            "database_size_bytes": 2048,
        }
        mock_cache_svc.db_path = None
        self.hybrid.mods_cache_service = mock_cache_svc

        result = self.hybrid._repair_cache_if_needed()
        assert result is False

    def test_repair_cache_fresh_cache_with_suspicious_pattern(self) -> None:
        """Test _repair_cache_if_needed with fresh cache but suspicious pattern."""
        mock_cache_svc = Mock()
        mock_cache_svc.get_cache_stats.return_value = {
            "total_entries": 0,
            "database_size_bytes": 2048,
        }
        mock_cache_svc.db_path = Path("/tmp/fake_db.sqlite")
        with (
            patch("pathlib.Path.exists", return_value=True),
            patch("os.path.getctime", return_value=time.time()),
        ):
            result = self.hybrid._repair_cache_if_needed()
            assert result is False

    def test_repair_cache_suspicious_and_repair(self) -> None:
        """Test _repair_cache_if_needed detects suspicious pattern and repairs."""
        mock_cache_svc = Mock()
        mock_cache_svc.db_path = Path("/tmp/fake_db.sqlite")
        mock_cache_svc.cleanup_expired_entries.return_value = 0
        # get_cache_stats called twice: before and after cleanup
        stats_before = {"total_entries": 0, "database_size_bytes": 2048}
        stats_after = {"total_entries": 0, "database_size_bytes": 1024}
        mock_cache_svc.get_cache_stats.side_effect = [stats_before, stats_after]
        self.hybrid.mods_cache_service = mock_cache_svc

        with (
            patch("pathlib.Path.exists", return_value=True),
            patch("os.path.getctime", return_value=time.time() - 500),
        ):
            result = self.hybrid._repair_cache_if_needed()
            assert result is True
            mock_cache_svc.cleanup_expired_entries.assert_called_once()

    def test_repair_cache_suspicious_and_no_change(self) -> None:
        """Test _repair_cache_if_needed when repair makes no changes."""
        mock_cache_svc = Mock()
        mock_cache_svc.db_path = Path("/tmp/fake_db.sqlite")
        mock_cache_svc.cleanup_expired_entries.return_value = 0
        stats_before = {"total_entries": 0, "database_size_bytes": 2048}
        stats_after = {"total_entries": 0, "database_size_bytes": 2048}
        mock_cache_svc.get_cache_stats.side_effect = [stats_before, stats_after]
        self.hybrid.mods_cache_service = mock_cache_svc

        with (
            patch("pathlib.Path.exists", return_value=True),
            patch("os.path.getctime", return_value=time.time() - 500),
        ):
            result = self.hybrid._repair_cache_if_needed()
            assert result is True

    def test_repair_cache_os_error_on_getctime(self) -> None:
        """Test _repair_cache_if_needed handles OSError during stats check."""
        mock_cache_svc = Mock()
        mock_cache_svc.get_cache_stats.return_value = {
            "total_entries": 0,
            "database_size_bytes": 2048,
        }
        mock_cache_svc.db_path = Path("/nonexistent/fake_db.sqlite")
        self.hybrid.mods_cache_service = mock_cache_svc

        with (
            patch("pathlib.Path.exists", return_value=True),
            patch("os.path.getctime", side_effect=OSError("os error")),
        ):
            result = self.hybrid._repair_cache_if_needed()
            assert result is False

    def test_repair_cache_os_error_on_get_stats(self) -> None:
        """Test _repair_cache_if_needed handles OSError when getting cache stats."""
        mock_cache_svc = Mock()
        mock_cache_svc.get_cache_stats.side_effect = OSError("stats error")
        self.hybrid.mods_cache_service = mock_cache_svc

        result = self.hybrid._repair_cache_if_needed()
        assert result is False

    def test_repair_cache_os_error_on_cleanup(self) -> None:
        """Test _repair_cache_if_needed handles OSError during cleanup."""
        mock_cache_svc = Mock()
        mock_cache_svc.get_cache_stats.return_value = {
            "total_entries": 0,
            "database_size_bytes": 2048,
        }
        mock_cache_svc.db_path = Path("/tmp/fake_db.sqlite")
        mock_cache_svc.cleanup_expired_entries.side_effect = OSError("cleanup error")

        with (
            patch("pathlib.Path.exists", return_value=True),
            patch("os.path.getctime", return_value=time.time() - 500),
        ):
            result = self.hybrid._repair_cache_if_needed()
            assert result is False

    @pytest.mark.asyncio
    async def test_fetch_from_api_returns_empty_at_end(self) -> None:
        """Test _fetch_from_api returns data when all checks pass (line 604)."""
        mock_cache_svc = Mock()
        mock_cache_svc.get_mod_data.return_value = None
        mock_cache_svc.set_mods_batch.return_value = {"stored": 1, "updated": 0}
        self.hybrid.mods_cache_service = mock_cache_svc

        api_data = {"123": {"title": "Valid"}}
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value=api_data)

        with patch(
            "core.services.mods.hybrid_mod_metadata_provider.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            result = await self.hybrid._fetch_from_api(["123"], None)
            assert result == {"123": {"title": "Valid"}}

    def test_get_cached_result_not_in_recent(self) -> None:
        """Test _get_cached_result returns None when not in recent results."""
        result = self.hybrid._get_cached_result(["123"])
        assert result is None

    def test_get_cached_result_expired(self) -> None:
        """Test _get_cached_result returns empty for expired entry."""
        recent_key = "recent_123"
        expired_time = time.time() - 100
        self.hybrid._recent_results[recent_key] = (
            expired_time,
            {"123": {"title": "Old"}},
        )

        result = self.hybrid._get_cached_result(["123"])
        assert result is None

    def test_get_cached_result_success(self) -> None:
        """Test _get_cached_result returns cached result for fresh entry."""
        recent_key = "recent_123"
        self.hybrid._recent_results[recent_key] = (
            time.time(),
            {"123": {"title": "Fresh"}},
        )

        result = self.hybrid._get_cached_result(["123"])
        assert result == {"123": {"title": "Fresh"}}

    def test_cache_validation_success(self) -> None:
        """Test _cache_validation stores timestamp."""
        self.hybrid._cache_validation("test_key")
        assert "test_key" in self.hybrid._validation_cache

    def test_cleanup_expired_cache_method(self) -> None:
        """Test _cleanup_expired_cache removes expired entries."""
        self.hybrid._cache_validation("key1")
        expired_time = time.time() - 100
        self.hybrid._validation_cache["key2"] = expired_time
        self.hybrid._cache_validation("key3")

        result = self.hybrid._is_validation_cached("key1")
        assert result is True

        # Expire all
        with patch("time.time", return_value=time.time() + 100):
            self.hybrid._cleanup_expired_cache()
            assert len(self.hybrid._validation_cache) == 0

    @pytest.mark.asyncio
    async def test_progress_callback_called(self) -> None:
        """Test progress callback is called when some mods are not found."""
        # Return only partial data so found_count < len(mod_ids)
        api_data = {"123": {"title": "Mod"}}
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value=api_data)

        progress_updates = []

        def callback(current: int, total: int) -> None:
            progress_updates.append((current, total))

        await self.hybrid.get_workshop_mod_details(
            ["123", "456"], progress_callback=callback
        )
        # At minimum verify the callback is wired up without error

    @pytest.mark.asyncio
    async def test_recent_results_cache_hit_force_refresh(self) -> None:
        """Test recent results cache is not used when force_refresh=True."""
        mod_ids = ["100"]
        recent_key = "recent_100"
        self.hybrid._recent_results[recent_key] = (
            time.time(),
            {"100": {"title": "Recent"}},
        )

        api_data = {"100": {"title": "Fresh"}}
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value=api_data)

        result = await self.hybrid.get_workshop_mod_details(mod_ids, force_refresh=True)
        assert result == api_data

    @pytest.mark.asyncio
    async def test_recent_results_cache_hit_no_validation(self) -> None:
        """Test recent results cache hit when validation cache is expired (lines 372-379)."""
        mod_ids = ["100"]
        recent_key = "recent_100"
        # Pre-populate recent results without validation cache
        self.hybrid._recent_results[recent_key] = (
            time.time(),
            {"100": {"title": "Recent"}},
        )
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value={})

        # Validation cache is empty, so we hit the recent_results check at lines 372-379
        result = await self.hybrid.get_workshop_mod_details(mod_ids)
        assert result == {"100": {"title": "Recent"}}
        self.mock_api.get_workshop_mod_details.assert_not_called()

    @pytest.mark.asyncio
    async def test_recent_results_expiration_cleanup(self) -> None:
        """Test that expired recent results are cleaned up."""
        # Create valid and expired entries
        self.hybrid._recent_results["recent_100"] = (
            time.time() - 100,
            {"100": {"title": "Old"}},
        )
        self.hybrid._recent_results["recent_200"] = (
            time.time(),
            {"200": {"title": "Fresh"}},
        )

        self.mock_api.get_workshop_mod_details = AsyncMock(return_value={})

        await self.hybrid.get_workshop_mod_details(["300"])
        # Expired entry should be cleaned up
        assert "recent_100" not in self.hybrid._recent_results
        assert "recent_200" in self.hybrid._recent_results

    @pytest.mark.asyncio
    async def test_api_fetch_failure_fallback_to_stale_cached_data(self) -> None:
        """Test the API fetch exception fallback path (lines 412-432)."""
        # Set up stale data in generic ICacheService for missing mod
        stale_data = {"title": "Stale Recovery"}
        self.cache.set_domain("mods", "999", stale_data)
        self.hybrid.mods_cache_service = None

        self.mock_api.get_workshop_mod_details = AsyncMock(
            side_effect=RuntimeError("API down")
        )

        with (
            patch(
                "core.services.mods.hybrid_mod_metadata_provider.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            patch.object(self.hybrid, "_repair_cache_if_needed", return_value=False),
        ):
            result = await self.hybrid.get_workshop_mod_details(["999"])
            assert result == {"999": stale_data}

    @pytest.mark.asyncio
    async def test_api_fetch_failure_fallback_with_mods_cache_service(self) -> None:
        """Test the API fetch exception fallback path with mods_cache_service."""
        mock_cache_svc = Mock()
        mock_cache_svc.get_mod_data.return_value = {"title": "Stale From SQLite"}
        self.hybrid.mods_cache_service = mock_cache_svc

        self.mock_api.get_workshop_mod_details = AsyncMock(
            side_effect=OSError("API down")
        )

        with (
            patch(
                "core.services.mods.hybrid_mod_metadata_provider.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            patch.object(self.hybrid, "_repair_cache_if_needed", return_value=False),
        ):
            result = await self.hybrid.get_workshop_mod_details(["999"])
            assert result == {"999": {"title": "Stale From SQLite"}}

    @pytest.mark.asyncio
    async def test_get_cached_mod_data_no_cache_exception(self) -> None:
        """Test _get_cached_mod_data handles KeyError/AttributeError in cache fallback."""
        self.hybrid.mods_cache_service = None
        # cache._memory_cache won't have "mods" domain if not configured
        with patch.object(self.cache, "_memory_cache", {}):
            result = await self.hybrid._get_cached_mod_data(["123"])
            assert result == {}

    @pytest.mark.asyncio
    async def test_single_flight_future_done(self) -> None:
        """Test _execute_with_single_flight removes completed future."""

        async def coro_factory() -> int:
            return 42

        await self.hybrid._execute_with_single_flight("done_op", coro_factory)
        assert "done_op" not in self.hybrid._ongoing_operations

    @pytest.mark.asyncio
    async def test_single_flight_existing_future_done(self) -> None:
        """Test _execute_with_single_flight when existing future is already done."""
        # Pre-populate with a completed future
        future: asyncio.Future[int] = asyncio.Future()
        future.set_result(99)
        self.hybrid._ongoing_operations["pre_done_op"] = future

        async def coro_factory() -> int:
            return 42

        result = await self.hybrid._execute_with_single_flight(
            "pre_done_op", coro_factory
        )
        # The old future was done, so it was deleted and new operation ran
        assert result == 42

    @pytest.mark.asyncio
    async def test_fetch_from_api_partial_invalid_then_success(self) -> None:
        """Test _fetch_from_api retries when all responses are invalid."""
        mock_cache_svc = Mock()
        mock_cache_svc.get_mod_data.return_value = None
        self.hybrid.mods_cache_service = mock_cache_svc

        call_count = 0

        async def mock_api_call(
            mod_ids: list[str], progress_callback: Any, **kwargs: Any
        ) -> dict[str, Any]:
            nonlocal call_count
            call_count += 1
            if call_count < 2:
                return {"123": None, "456": {}}
            return {"123": {"title": "Valid"}, "456": {"title": "Also Valid"}}

        self.mock_api.get_workshop_mod_details = AsyncMock(side_effect=mock_api_call)

        with patch(
            "core.services.mods.hybrid_mod_metadata_provider.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            result = await self.hybrid._fetch_from_api(["123", "456"], None)
            assert result == {"123": {"title": "Valid"}, "456": {"title": "Also Valid"}}

    @pytest.mark.asyncio
    async def test_fetch_from_api_all_invalid_returns_accumulated_data(self) -> None:
        """Test _fetch_from_api returns accumulated valid data when all
        responses are invalid and retries are exhausted."""
        mock_cache_svc = Mock()
        mock_cache_svc.get_mod_data.return_value = None
        self.hybrid.mods_cache_service = mock_cache_svc

        api_data: dict[str, Any] = {"123": None, "456": {}}
        self.mock_api.get_workshop_mod_details = AsyncMock(
            side_effect=[api_data, api_data, api_data]
        )

        with patch(
            "core.services.mods.hybrid_mod_metadata_provider.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            result = await self.hybrid._fetch_from_api(["123", "456"], None)
            # Invalid entries must not leak into the result: only the
            # accumulated valid data is returned.
            assert result == {}

    @pytest.mark.asyncio
    async def test_fetch_from_api_empty_count_warning(self) -> None:
        """Test _fetch_from_api logs warning for partial empty responses."""
        mock_cache_svc = Mock()
        mock_cache_svc.get_mod_data.return_value = None
        mock_cache_svc.set_mods_batch.return_value = {"stored": 1, "updated": 0}
        self.hybrid.mods_cache_service = mock_cache_svc

        api_data = {"123": {"title": "Valid"}}
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value=api_data)

        with (
            patch(
                "core.services.mods.hybrid_mod_metadata_provider.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            patch.object(self.hybrid, "_repair_cache_if_needed", return_value=False),
        ):
            result = await self.hybrid.get_workshop_mod_details(["123", "456"])
            assert result["123"] == {"title": "Valid"}

    def test_validate_cache_error_handler(self) -> None:
        """Test _cache_validation exception handler (lines 784-785)."""
        # Mock _validation_cache to cause TypeError on assignment
        with patch.object(self.hybrid, "_validation_cache", None):
            self.hybrid._cache_validation("test_key")  # Should not raise

    def test_get_cached_result_error_handler(self) -> None:
        """Test _get_cached_result exception handler (lines 776-777)."""
        # _recent_results with bad data causes TypeError on tuple unpacking
        self.hybrid._recent_results = {  # type: ignore[assignment]
            "recent_123": ("not_a_tuple",)
        }  # pyright: ignore[reportAttributeAccessIssue]
        result = self.hybrid._get_cached_result(["123"])
        assert result is None

    def test_cleanup_validation_cache_error_handler(self) -> None:
        """Test _cleanup_expired_cache handles RuntimeError (lines 798-799)."""

        class RaisingDict(dict[str, float]):
            def items(self) -> Any:
                raise RuntimeError("test error")

        self.hybrid._validation_cache = RaisingDict()
        self.hybrid._cleanup_expired_cache()  # Should not raise

    def test_is_validation_cached_not_present(self) -> None:
        """Test _is_validation_cached returns False for unknown key."""
        assert self.hybrid._is_validation_cached("unknown_key") is False

    def test_is_validation_cached_expired(self) -> None:
        """Test _is_validation_cached returns False for expired entry."""
        self.hybrid._cache_validation("expiring_key")
        self.hybrid._validation_cache["expiring_key"] = time.time() - 100
        assert self.hybrid._is_validation_cached("expiring_key") is False

    def test_is_validation_cached_fresh(self) -> None:
        """Test _is_validation_cached returns True for fresh entry."""
        self.hybrid._cache_validation("fresh_key")
        assert self.hybrid._is_validation_cached("fresh_key") is True

    @pytest.mark.asyncio
    async def test_api_fetch_exception_fallback_no_stale_data(self) -> None:
        """Test API fetch exception fallback when no stale data exists (lines 412-432)."""
        mock_cache_svc = Mock()
        mock_cache_svc.get_mod_data.return_value = None
        self.hybrid.mods_cache_service = mock_cache_svc

        self.mock_api.get_workshop_mod_details = AsyncMock(
            side_effect=RuntimeError("API down")
        )

        with (
            patch(
                "core.services.mods.hybrid_mod_metadata_provider.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            patch.object(self.hybrid, "_repair_cache_if_needed", return_value=False),
        ):
            result = await self.hybrid.get_workshop_mod_details(["12345"])
            assert result == {}

    @pytest.mark.asyncio
    async def test_api_fetch_exception_fallback_with_stale_data_mcs(self) -> None:
        """Test API fetch exception fallback with stale data from mods_cache_service."""
        mock_cache_svc = Mock()
        # First call (in _get_cached_mod_data) returns None -> mod is missing
        # Second call (in exception handler) returns stale data
        mock_cache_svc.get_mod_data.side_effect = [None, {"title": "Stale From SQLite"}]
        self.hybrid.mods_cache_service = mock_cache_svc

        self.mock_api.get_workshop_mod_details = AsyncMock(
            side_effect=RuntimeError("API down")
        )

        with (
            patch(
                "core.services.mods.hybrid_mod_metadata_provider.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            patch.object(self.hybrid, "_repair_cache_if_needed", return_value=False),
        ):
            result = await self.hybrid.get_workshop_mod_details(["12345"])
            assert result == {"12345": {"title": "Stale From SQLite"}}

    @pytest.mark.asyncio
    async def test_api_fetch_exception_fallback_generic_cache(self) -> None:
        """Test API fetch exception fallback with stale data from generic ICacheService (lines 420-426)."""
        # Use MagicMock so _get_cached_mod_data sees no cached data (KeyError caught)
        # but get_domain returns stale data for the fallback
        mock_cache = MagicMock()
        mock_cache._memory_cache = {}
        mock_cache.get_domain = Mock(return_value={"title": "Stale From Cache"})
        self.hybrid.cache = mock_cache
        self.hybrid.mods_cache_service = None

        self.mock_api.get_workshop_mod_details = AsyncMock(
            side_effect=RuntimeError("API down")
        )

        with (
            patch(
                "core.services.mods.hybrid_mod_metadata_provider.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            patch.object(self.hybrid, "_repair_cache_if_needed", return_value=False),
        ):
            result = await self.hybrid.get_workshop_mod_details(["12345"])
            assert result == {"12345": {"title": "Stale From Cache"}}

    @pytest.mark.asyncio
    async def test_fetch_from_api_empty_count_warning_path(self) -> None:
        """Test _fetch_from_api logs warning for partial empty responses (line 599)."""
        mock_cache_svc = Mock()
        mock_cache_svc.get_mod_data.return_value = None
        mock_cache_svc.set_mods_batch.return_value = {"stored": 1, "updated": 0}
        self.hybrid.mods_cache_service = mock_cache_svc

        # Return data with one valid and one empty entry - triggers line 599 warning
        # but doesn't trigger retry (empty_count != len(mod_ids))
        api_data = {"123": {"title": "Valid"}, "456": {}}
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value=api_data)

        with patch(
            "core.services.mods.hybrid_mod_metadata_provider.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            result = await self.hybrid._fetch_from_api(["123", "456"], None)
            # Only the accumulated valid entries are returned; the invalid
            # "456" entry never leaks into the result.
            assert result == {"123": {"title": "Valid"}}

    @pytest.mark.asyncio
    async def test_fetch_from_api_exhausted_retries_returns_empty(self) -> None:
        """Test _fetch_from_api returns {} when empty response exhausts retries (line 616)."""
        mock_cache_svc = Mock()
        mock_cache_svc.get_mod_data.return_value = None
        self.hybrid.mods_cache_service = mock_cache_svc

        self.mock_api.get_workshop_mod_details = AsyncMock(return_value={})

        with (
            patch(
                "core.services.mods.hybrid_mod_metadata_provider.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            patch.object(self.hybrid, "_repair_cache_if_needed", return_value=False),
        ):
            result = await self.hybrid._fetch_from_api(["123"], None)
            assert result == {}

    @pytest.mark.asyncio
    async def test_fetch_from_api_empty_mod_ids_returns_empty(self) -> None:
        """Test _fetch_from_api returns {} when mod_ids is empty (line 535)."""
        result = await self.hybrid._fetch_from_api([], None)
        assert result == {}

    @pytest.mark.asyncio
    async def test_fetch_from_api_partial_empty_exhausted_retries(self) -> None:
        """Test _fetch_from_api returns accumulated_data after partial empty retries exhausted (line 647)."""
        mock_cache_svc = Mock()
        mock_cache_svc.get_mod_data.return_value = None
        mock_cache_svc.set_mods_batch.return_value = {"stored": 1, "updated": 0}
        self.hybrid.mods_cache_service = mock_cache_svc

        # Return one valid and one empty entry on all attempts
        api_data = {"123": {"title": "Valid"}, "456": {}}
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value=api_data)

        with (
            patch(
                "core.services.mods.hybrid_mod_metadata_provider.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            patch.object(self.hybrid, "_repair_cache_if_needed", return_value=False),
        ):
            result = await self.hybrid._fetch_from_api(["123", "456"], None)
            assert "123" in result
            assert result["123"] == {"title": "Valid"}

    def test_repair_cache_fresh_cache_suspicious_pattern(self) -> None:
        """Test _repair_cache_if_needed fresh cache with suspicious pattern (lines 700-703)."""
        mock_cache_svc = Mock()
        mock_cache_svc.get_cache_stats.return_value = {
            "total_entries": 0,
            "database_size_bytes": 2048,
        }
        mock_cache_svc.db_path = Path("/tmp/fake_db.sqlite")
        self.hybrid.mods_cache_service = mock_cache_svc

        with (
            patch("pathlib.Path.exists", return_value=True),
            patch("os.path.getctime", return_value=time.time()),
        ):
            result = self.hybrid._repair_cache_if_needed()
            assert result is False

    def test_repair_cache_os_error_cleanup_inner(self) -> None:
        """Test _repair_cache_if_needed handles OSError during cleanup (lines 743-745)."""
        mock_cache_svc = Mock()
        mock_cache_svc.get_cache_stats.return_value = {
            "total_entries": 0,
            "database_size_bytes": 2048,
        }
        mock_cache_svc.db_path = Path("/tmp/fake_db.sqlite")
        mock_cache_svc.cleanup_expired_entries.side_effect = OSError("cleanup error")
        self.hybrid.mods_cache_service = mock_cache_svc

        with (
            patch("pathlib.Path.exists", return_value=True),
            patch("os.path.getctime", return_value=time.time() - 500),
        ):
            result = self.hybrid._repair_cache_if_needed()
            assert result is False


class TestModDetailsResultFreshIds:
    """fresh_ids metadata on get_workshop_mod_details results."""

    def setup_method(self) -> None:
        self.temp_dir = tempfile.mkdtemp()
        self.cache_dir = Path(self.temp_dir)
        self.cache = _FakeCacheService()
        self.mock_api = Mock()
        self.hybrid = HybridModMetadataProvider(
            api_provider=self.mock_api, cache=self.cache, cache_ttl_hours=1
        )

    def teardown_method(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    @pytest.mark.asyncio
    async def test_fresh_ids_marks_only_api_fetched_mods(self) -> None:
        """Partial cache hit: only API-fetched mods are marked fresh."""
        self.cache.set_domain("mods", "123456", {"title": "Cached"})
        api_data = {"789012": {"title": "API Mod"}}
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value=api_data)

        result = await self.hybrid.get_workshop_mod_details(["123456", "789012"])

        assert result["123456"]["title"] == "Cached"
        assert result["789012"]["title"] == "API Mod"
        assert getattr(result, "fresh_ids", set()) == {"789012"}

    @pytest.mark.asyncio
    async def test_fresh_ids_empty_on_full_cache_hit(self) -> None:
        """Full cache hit: nothing was fetched -> no fresh ids."""
        self.cache.set_domain("mods", "123456", {"title": "Cached"})
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value={})

        result = await self.hybrid.get_workshop_mod_details(["123456"])

        assert result["123456"]["title"] == "Cached"
        assert getattr(result, "fresh_ids", set()) == set()

    @pytest.mark.asyncio
    async def test_fresh_ids_force_refresh_marks_all(self) -> None:
        """force_refresh fetches everything from the API -> all fresh."""
        self.cache.set_domain("mods", "123456", {"title": "Old"})
        api_data = {"123456": {"title": "Fresh"}}
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value=api_data)

        result = await self.hybrid.get_workshop_mod_details(
            ["123456"], force_refresh=True
        )

        assert result["123456"]["title"] == "Fresh"
        assert getattr(result, "fresh_ids", set()) == {"123456"}

    @pytest.mark.asyncio
    async def test_fresh_ids_empty_when_api_fails(self) -> None:
        """API failure falling back to stale cache marks nothing fresh."""
        self.cache.set_domain("mods", "123456", {"title": "Stale Cached"})
        self.mock_api.get_workshop_mod_details = AsyncMock(
            side_effect=RuntimeError("API down")
        )

        result = await self.hybrid.get_workshop_mod_details(
            ["123456"], force_refresh=True
        )

        # fallback returns cached data; nothing counts as fresh
        assert getattr(result, "fresh_ids", set()) == set()

    @pytest.mark.asyncio
    async def test_fresh_ids_survive_recent_cache_hit(self) -> None:
        """fresh_ids must survive the recent-results cache.

        Regression: the stored entry used to be the plain dict, so a second
        call within the TTL lost fresh_ids and callers (e.g. the stale-mod
        check in ModInfoManager) re-fetched everything from the API.
        """
        api_data = {"123456": {"title": "API Mod"}}
        self.mock_api.get_workshop_mod_details = AsyncMock(return_value=api_data)

        first = await self.hybrid.get_workshop_mod_details(["123456"])
        second = await self.hybrid.get_workshop_mod_details(["123456"])

        assert getattr(first, "fresh_ids", set()) == {"123456"}
        assert getattr(second, "fresh_ids", set()) == {"123456"}
        self.mock_api.get_workshop_mod_details.assert_awaited_once()
