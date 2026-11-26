"""Tests for LookupSection of the geolocation service."""

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.services.geolocation.geolocation_service.lookup_section import (
    LookupSection,
)
from core.services.geolocation.geolocation_service.main import GeolocationService


def _make_parent(
    *,
    enhanced_geo: bool = True,
    online_geo: bool = False,
    coordinate_cache: dict[str, Any] | None = None,
    cache_country_map: dict[str, str | None] | None = None,
    country_coords: dict[str, Any] | None = None,
    active_lookup_result: str | None = None,
    active_lookup_side_effect: Exception | None = None,
) -> MagicMock:
    """Build a mock GeolocationService parent for LookupSection tests."""

    parent = MagicMock()
    parent._is_enhanced_geo_enabled.return_value = enhanced_geo
    parent._is_online_geo_enabled.return_value = online_geo
    parent._coordinate_cache = coordinate_cache if coordinate_cache is not None else {}
    parent._coordinate_cache_ttl = 3600
    parent._country_coordinates = country_coords or {
        "FR": (46.0, 2.0, "France"),
        "DE": (51.0, 10.0, "Germany"),
    }

    cache = MagicMock()
    cache.get_country.side_effect = lambda ip: (cache_country_map or {}).get(ip)
    parent._cache = cache

    active_lookup = MagicMock()
    if active_lookup_side_effect is not None:
        active_lookup.get_country.side_effect = active_lookup_side_effect
    else:
        active_lookup.get_country.return_value = active_lookup_result
    parent._active_lookup = active_lookup

    parent.get_countries_batch_async = AsyncMock()

    return parent


@pytest.fixture
def parent() -> MagicMock:
    """Provide a default mock parent."""
    return _make_parent()


class TestGetCountry:
    """Tests for LookupSection.get_country."""

    def test_invalid_ip_returns_none(self, parent: MagicMock) -> None:
        """0.0.0.0, 127.0.0.1, and empty strings are skipped."""
        lookup = LookupSection(parent)
        assert lookup.get_country("0.0.0.0") is None
        assert lookup.get_country("127.0.0.1") is None
        assert lookup.get_country("") is None

    def test_geo_disabled_returns_none(self, parent: MagicMock) -> None:
        """Both geo methods disabled: no lookup attempted."""
        parent._is_enhanced_geo_enabled.return_value = False
        parent._is_online_geo_enabled.return_value = False
        lookup = LookupSection(parent)
        assert lookup.get_country("1.2.3.4") is None
        parent._active_lookup.get_country.assert_not_called()

    def test_cache_hit_returns_country(self, parent: MagicMock) -> None:
        """SQLite cache hit returns the cached country."""
        parent._cache.get_country.side_effect = lambda ip: "FR"
        lookup = LookupSection(parent)
        assert lookup.get_country("1.2.3.4") == "FR"
        parent._active_lookup.get_country.assert_not_called()

    def test_cache_miss_active_lookup_hit(self, parent: MagicMock) -> None:
        """Cache miss falls through to active lookup and stores result."""
        parent._active_lookup.get_country.return_value = "DE"
        lookup = LookupSection(parent)
        assert lookup.get_country("1.2.3.4") == "DE"
        parent._cache.set_country.assert_called_once_with("1.2.3.4", "DE")

    def test_cache_miss_active_lookup_miss_returns_none(
        self, parent: MagicMock
    ) -> None:
        """All lookups fail: returns None."""
        parent._cache.get_country.side_effect = lambda ip: None
        parent._active_lookup.get_country.return_value = None
        lookup = LookupSection(parent)
        assert lookup.get_country("1.2.3.4") is None

    def test_active_lookup_exception_handled(self, parent: MagicMock) -> None:
        """Exception during active lookup is caught."""
        parent._cache.get_country.side_effect = lambda ip: None
        parent._active_lookup.get_country.side_effect = RuntimeError("boom")
        lookup = LookupSection(parent)
        assert lookup.get_country("1.2.3.4") is None

    def test_stale_memory_cache_entry_evicted(self, parent: MagicMock) -> None:
        """Stale in-memory entry is evicted and lookup chain re-runs."""
        import time

        parent._coordinate_cache["1.2.3.4"] = (
            (46.0, 2.0, "FR"),
            time.time() - 7200,
        )
        parent._active_lookup.get_country.return_value = "DE"
        lookup = LookupSection(parent)
        result = lookup.get_country("1.2.3.4")
        assert result == "DE"
        # Entry was re-added with the refreshed data
        cached = parent._coordinate_cache.get("1.2.3.4")
        assert cached is not None
        assert cached[0][2] == "DE"

    def test_memory_cache_hit_returns_coords(self, parent: MagicMock) -> None:
        """Fresh in-memory cache entry returns country without lookup."""
        import time

        parent._coordinate_cache["1.2.3.4"] = (
            (46.0, 2.0, "FR"),
            time.time(),
        )
        lookup = LookupSection(parent)
        assert lookup.get_country("1.2.3.4") == "FR"
        parent._active_lookup.get_country.assert_not_called()

    def test_cache_hit_populates_memory_cache(self, parent: MagicMock) -> None:
        """SQLite cache hit populates the in-memory coordinate cache."""
        parent._cache.get_country.side_effect = lambda ip: "FR"
        lookup = LookupSection(parent)
        result = lookup.get_country("1.2.3.4")
        assert result == "FR"
        assert "1.2.3.4" in parent._coordinate_cache

    def test_offline_cache_disabled_bypasses_sqlite(self, parent: MagicMock) -> None:
        """use_offline_geolocation_cache=False skips SQLite read and write."""
        prefs = MagicMock()
        prefs.get.return_value = False
        parent._active_lookup.get_country.return_value = "DE"
        lookup = LookupSection(parent)
        with patch.object(GeolocationService, "_preferences_controller", prefs):
            result = lookup.get_country("1.2.3.4")
        assert result == "DE"
        parent._cache.get_country.assert_not_called()
        parent._cache.set_country.assert_not_called()


class TestEstimateBatchAsyncOnline:
    """Tests for the online path of estimate_countries_batch_async."""

    @pytest.mark.asyncio
    async def test_coordinate_cache_hits(self, parent: MagicMock) -> None:
        """IPs in coordinate cache are served from memory."""
        import time

        parent._is_online_geo_enabled.return_value = True
        parent._coordinate_cache["1.2.3.4"] = (
            (46.0, 2.0, "FR"),
            time.time(),
        )
        parent._coordinate_cache["5.6.7.8"] = (
            (51.0, 10.0, "DE"),
            time.time(),
        )
        lookup = LookupSection(parent)
        result = await lookup.estimate_countries_batch_async(["1.2.3.4", "5.6.7.8"])
        assert result == {"1.2.3.4": "FR", "5.6.7.8": "DE"}
        parent.get_countries_batch_async.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_sqlite_cache_hits(self, parent: MagicMock) -> None:
        """IPs in SQLite cache are served without batch lookup."""
        parent._is_online_geo_enabled.return_value = True
        parent._cache.get_country.side_effect = lambda ip: (
            "DE" if ip == "1.2.3.4" else "FR"
        )
        lookup = LookupSection(parent)
        result = await lookup.estimate_countries_batch_async(["1.2.3.4", "5.6.7.8"])
        assert result == {"1.2.3.4": "DE", "5.6.7.8": "FR"}
        parent.get_countries_batch_async.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_uncached_ips_go_to_batch(self, parent: MagicMock) -> None:
        """Uncached IPs are sent to get_countries_batch_async."""
        parent._is_online_geo_enabled.return_value = True
        parent._cache.get_country.side_effect = lambda ip: None
        parent.get_countries_batch_async = AsyncMock(
            return_value={"1.2.3.4": "FR", "5.6.7.8": "DE"}
        )
        lookup = LookupSection(parent)
        result = await lookup.estimate_countries_batch_async(["1.2.3.4", "5.6.7.8"])
        assert result == {"1.2.3.4": "FR", "5.6.7.8": "DE"}
        parent.get_countries_batch_async.assert_awaited_once_with(
            ["1.2.3.4", "5.6.7.8"]
        )

    @pytest.mark.asyncio
    async def test_batch_result_none_means_uncached(self, parent: MagicMock) -> None:
        """Batch lookup returning None doesn't populate coordinate cache."""
        parent._is_online_geo_enabled.return_value = True
        parent._cache.get_country.side_effect = lambda ip: None
        parent.get_countries_batch_async = AsyncMock(return_value={"1.2.3.4": None})
        lookup = LookupSection(parent)
        result = await lookup.estimate_countries_batch_async(["1.2.3.4"])
        assert result == {"1.2.3.4": None}

    @pytest.mark.asyncio
    async def test_batch_result_populates_cache_and_coords(
        self, parent: MagicMock
    ) -> None:
        """Successful batch results update SQLite cache and coordinate cache."""
        parent._is_online_geo_enabled.return_value = True
        parent._cache.get_country.side_effect = lambda ip: None
        parent.get_countries_batch_async = AsyncMock(return_value={"1.2.3.4": "FR"})
        lookup = LookupSection(parent)
        result = await lookup.estimate_countries_batch_async(["1.2.3.4"])
        assert result == {"1.2.3.4": "FR"}
        parent._cache.set_country.assert_called_once_with("1.2.3.4", "FR")
        assert "1.2.3.4" in parent._coordinate_cache


class TestEstimateBatchAsyncOffline:
    """Tests for the offline path of estimate_countries_batch_async."""

    @pytest.mark.asyncio
    async def test_offline_uses_get_country(self, parent: MagicMock) -> None:
        """Online geo disabled: falls back to per-IP get_country."""
        parent._is_online_geo_enabled.return_value = False
        parent._active_lookup.get_country.return_value = "FR"
        lookup = LookupSection(parent)
        result = await lookup.estimate_countries_batch_async(["1.2.3.4"])
        assert result == {"1.2.3.4": "FR"}


class TestEstimateCountriesBatch:
    """Tests for the synchronous batch wrapper."""

    def test_sync_batch_returns_results(self, parent: MagicMock) -> None:
        """estimate_countries_batch returns results from async path."""
        parent.get_countries_batch_async = AsyncMock(return_value={"1.2.3.4": "FR"})
        lookup = LookupSection(parent)

        mock_future = MagicMock()
        mock_future.result.return_value = {"1.2.3.4": "FR"}
        mock_runtime = MagicMock()
        mock_runtime.submit_coroutine.return_value = mock_future

        with patch("core.services.async_runtime.async_runtime", mock_runtime):
            result = lookup.estimate_countries_batch(["1.2.3.4"])

        assert result == {"1.2.3.4": "FR"}

    def test_sync_batch_error_returns_none_map(self, parent: MagicMock) -> None:
        """Async runtime failure returns None map for all IPs."""
        lookup = LookupSection(parent)

        mock_future = MagicMock()
        mock_future.result.side_effect = RuntimeError("async fail")
        mock_runtime = MagicMock()
        mock_runtime.submit_coroutine.return_value = mock_future

        with patch("core.services.async_runtime.async_runtime", mock_runtime):
            result = lookup.estimate_countries_batch(["1.2.3.4", "5.6.7.8"])

        assert result == {"1.2.3.4": None, "5.6.7.8": None}


class TestIsGeoEnabled:
    """Tests for _is_online_geo_enabled and _is_enhanced_geo_enabled."""

    def test_online_geo_enabled_with_prefs(self) -> None:
        """Preferences controller set returns its value."""
        prefs = MagicMock()
        prefs.get.return_value = True
        with patch.object(GeolocationService, "_preferences_controller", prefs):
            assert LookupSection._is_online_geo_enabled() is True

        prefs.get.return_value = False
        with patch.object(GeolocationService, "_preferences_controller", prefs):
            assert LookupSection._is_online_geo_enabled() is False

    def test_online_geo_enabled_no_prefs(self) -> None:
        """No preferences controller: online geo defaults to disabled."""
        with patch.object(GeolocationService, "_preferences_controller", None):
            assert LookupSection._is_online_geo_enabled() is False

    def test_enhanced_geo_enabled_with_prefs(self) -> None:
        """Preferences controller set returns its value."""
        prefs = MagicMock()
        prefs.get.return_value = True
        with patch.object(GeolocationService, "_preferences_controller", prefs):
            assert LookupSection._is_enhanced_geo_enabled() is True

        prefs.get.return_value = False
        with patch.object(GeolocationService, "_preferences_controller", prefs):
            assert LookupSection._is_enhanced_geo_enabled() is False

    def test_enhanced_geo_enabled_no_prefs(self) -> None:
        """No preferences controller: enhanced geo defaults to enabled."""
        with patch.object(GeolocationService, "_preferences_controller", None):
            assert LookupSection._is_enhanced_geo_enabled() is True

    def test_online_geo_enabled_exception_returns_false(self) -> None:
        """Exception accessing preferences returns False."""
        prefs = MagicMock()
        prefs.get.side_effect = KeyError("missing")
        with patch.object(GeolocationService, "_preferences_controller", prefs):
            assert LookupSection._is_online_geo_enabled() is False

    def test_enhanced_geo_enabled_exception_returns_true(self) -> None:
        """Exception accessing preferences returns default True."""
        prefs = MagicMock()
        prefs.get.side_effect = KeyError("missing")
        with patch.object(GeolocationService, "_preferences_controller", prefs):
            assert LookupSection._is_enhanced_geo_enabled() is True
