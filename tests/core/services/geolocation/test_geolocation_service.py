"""
Unit tests for the unified GeolocationService.

Covers GeoCache (SQLite persistence, TTL expiry, stats), the multi-layer
lookup chain of GeolocationService (memory -> SQLite -> MaxMind), the
coordinate mapping, distance calculation (haversine), coordinate
validation, and the singleton lifecycle.

MaxMind lookups are mocked (no .mmdb file or network access required).
"""

import json
import time
from collections.abc import Generator
from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest
from pytest_mock import MockerFixture

from core.services.geolocation.geolocation_service.main import (
    GeoCache,
    GeolocationService,
)

# GeoCache


@pytest.fixture
def geo_cache(tmp_path: Path) -> Generator[GeoCache, None, None]:
    """Provides a GeoCache backed by a temporary SQLite database."""
    cache = GeoCache(tmp_path, cache_ttl=3600)
    yield cache
    cache.cleanup()


class TestGeoCache:
    """Tests for the SQLite-based geolocation cache."""

    def test_set_and_get_roundtrip(self, geo_cache: GeoCache) -> None:
        """A stored country is returned for the same IP."""
        geo_cache.set_country("1.2.3.4", "FR")
        assert geo_cache.get_country("1.2.3.4") == "FR"

    def test_get_unknown_ip_returns_none(self, geo_cache: GeoCache) -> None:
        """Unknown IPs are not in the cache."""
        assert geo_cache.get_country("9.9.9.9") is None

    def test_expired_entry_is_removed(self, geo_cache: GeoCache) -> None:
        """An entry older than the TTL is purged and returns None."""
        geo_cache.set_country("1.2.3.4", "FR")
        # Backdate the entry far beyond the 3600s TTL
        assert geo_cache._conn is not None
        geo_cache._conn.execute(
            "UPDATE geo_cache SET timestamp = ? WHERE ip = ?",
            (time.time() - 999_999, "1.2.3.4"),
        )
        geo_cache._conn.commit()

        assert geo_cache.get_country("1.2.3.4") is None
        # The expired row must have been deleted
        row = geo_cache._conn.execute(
            "SELECT COUNT(*) FROM geo_cache WHERE ip = ?", ("1.2.3.4",)
        ).fetchone()
        assert row[0] == 0

    def test_clear_removes_all_entries(self, geo_cache: GeoCache) -> None:
        """clear() empties the cache."""
        geo_cache.set_country("1.2.3.4", "FR")
        geo_cache.set_country("5.6.7.8", "DE")
        geo_cache.clear()
        assert geo_cache.get_country("1.2.3.4") is None
        assert geo_cache.get_country("5.6.7.8") is None

    def test_get_stats_counts_entries(self, geo_cache: GeoCache) -> None:
        """get_stats reports totals and top countries."""
        geo_cache.set_country("1.2.3.4", "FR")
        geo_cache.set_country("5.6.7.8", "FR")
        geo_cache.set_country("9.10.11.12", "DE")

        stats = geo_cache.get_stats()

        assert stats["total_entries"] == 3
        assert stats["expired_entries"] == 0
        assert stats["valid_entries"] == 3
        assert stats["top_countries"]["FR"] == 2

    def test_operations_after_cleanup_are_safe(self, geo_cache: GeoCache) -> None:
        """After cleanup(), get/set degrade gracefully without raising."""
        geo_cache.cleanup()
        geo_cache.set_country("1.2.3.4", "FR")  # No crash
        assert geo_cache.get_country("1.2.3.4") is None


# GeolocationService


@pytest.fixture
def geo_service(tmp_path: Path) -> Generator[GeolocationService, None, None]:
    """Provides a fresh GeolocationService singleton with a mocked lookup.

    The singleton state is saved and restored so other tests in the same
    session are not affected.
    """
    saved_instance = GeolocationService._instance
    saved_initialized = GeolocationService._initialized_class
    saved_prefs = GeolocationService._preferences_controller

    GeolocationService._instance = None
    GeolocationService._initialized_class = False
    GeolocationService._preferences_controller = None

    service = GeolocationService(cache_dir=tmp_path)
    # Replace the MaxMind layer with a mock (no .mmdb file in tests)
    service._active_lookup = MagicMock()

    yield service

    service._cache.cleanup()
    GeolocationService._instance = saved_instance
    GeolocationService._initialized_class = saved_initialized
    GeolocationService._preferences_controller = saved_prefs


def _make_prefs(values: dict[str, Any]) -> MagicMock:
    """Build a mock preferences controller returning the given values."""
    prefs = MagicMock()
    prefs.get.side_effect = lambda key, default=None: values.get(key, default)
    return prefs


@pytest.fixture
def mock_lookup(geo_service: GeolocationService) -> MagicMock:
    """Typed access to the mocked MaxMind lookup installed by geo_service."""
    return cast(MagicMock, geo_service._active_lookup)


class TestGetCountryLayers:
    """Tests for the layered lookup chain in get_country()."""

    def test_disabled_geolocation_returns_none(
        self, geo_service: GeolocationService, mock_lookup: MagicMock
    ) -> None:
        """Both geolocation methods disabled: no lookup is attempted."""
        GeolocationService._preferences_controller = _make_prefs(
            {"use_enhanced_geolocation": False, "use_online_geolocation": False}
        )

        assert geo_service.get_country("1.2.3.4") is None
        mock_lookup.get_country.assert_not_called()

    def test_maxmind_result_is_cached_in_memory_and_sqlite(
        self, geo_service: GeolocationService, mock_lookup: MagicMock
    ) -> None:
        """Layer 3 result is stored in both cache layers."""
        mock_lookup.get_country.return_value = "FR"

        assert geo_service.get_country("1.2.3.4") == "FR"
        # Second call must be served by the in-memory cache
        assert geo_service.get_country("1.2.3.4") == "FR"
        mock_lookup.get_country.assert_called_once()
        # SQLite layer was populated too
        assert geo_service._cache.get_country("1.2.3.4") == "FR"

    def test_sqlite_cache_hit_skips_maxmind(
        self, geo_service: GeolocationService, mock_lookup: MagicMock
    ) -> None:
        """Layer 2 hit: MaxMind is not called when SQLite has the entry."""
        geo_service._cache.set_country("1.2.3.4", "DE")

        assert geo_service.get_country("1.2.3.4") == "DE"
        mock_lookup.get_country.assert_not_called()

    def test_all_layers_fail_returns_none(
        self, geo_service: GeolocationService, mock_lookup: MagicMock
    ) -> None:
        """No cache entry and MaxMind returns None: result is None."""
        mock_lookup.get_country.return_value = None
        assert geo_service.get_country("203.0.113.7") is None

    def test_maxmind_exception_is_handled(
        self, geo_service: GeolocationService, mock_lookup: MagicMock
    ) -> None:
        """A lookup exception is caught and None is returned."""
        mock_lookup.get_country.side_effect = RuntimeError("boom")
        assert geo_service.get_country("203.0.113.7") is None

    def test_expired_memory_entry_is_evicted(
        self, geo_service: GeolocationService, mock_lookup: MagicMock
    ) -> None:
        """A stale in-memory entry is dropped and the lookup chain re-runs."""
        geo_service._coordinate_cache["1.2.3.4"] = (
            (46.0, 2.0, "FR"),
            time.time() - geo_service._coordinate_cache_ttl - 1,
        )
        mock_lookup.get_country.return_value = "DE"

        assert geo_service.get_country("1.2.3.4") == "DE"


class TestCoordinates:
    """Tests for coordinate resolution and mapping."""

    def test_get_coordinates_maps_country(
        self, geo_service: GeolocationService, mock_lookup: MagicMock
    ) -> None:
        """A resolved country is mapped to its JSON coordinates."""
        mock_lookup.get_country.return_value = "FR"
        expected = geo_service._country_coordinates["FR"]

        result = geo_service.get_coordinates("1.2.3.4")

        assert result is not None
        lat, lon, country, city = result
        assert (lat, lon) == (expected[0], expected[1])
        assert country == "FR"
        assert city == ""

    def test_get_coordinates_unknown_country_returns_none(
        self, geo_service: GeolocationService, mock_lookup: MagicMock
    ) -> None:
        """A country without a coordinate mapping yields None."""
        mock_lookup.get_country.return_value = "XX"
        assert geo_service.get_coordinates("1.2.3.4") is None

    def test_get_coordinates_lookup_failure_returns_none(
        self, geo_service: GeolocationService, mock_lookup: MagicMock
    ) -> None:
        """No country resolvable: no coordinates."""
        mock_lookup.get_country.return_value = None
        assert geo_service.get_coordinates("203.0.113.7") is None

    def test_get_country_coordinates_normalizes_case(
        self, geo_service: GeolocationService
    ) -> None:
        """Lowercase country codes are accepted."""
        assert geo_service.get_country_coordinates("fr") == (
            geo_service._country_coordinates["FR"]
        )
        assert geo_service.get_country_coordinates("ZZ") is None


class TestValidateCoordinates:
    """Tests for the static coordinate validation."""

    @pytest.mark.parametrize(
        "lat,lon,expected_valid",
        [
            (None, None, True),  # Optional pair
            (48.85, None, False),  # Incomplete pair
            (None, 2.35, False),  # Incomplete pair
            (91.0, 2.35, False),  # Latitude out of range
            (48.85, 181.0, False),  # Longitude out of range
            (-90.0, -180.0, True),  # Boundary values
            (48.85, 2.35, True),  # Nominal
        ],
    )
    def test_validation_cases(
        self, lat: float | None, lon: float | None, expected_valid: bool
    ) -> None:
        """Validation accepts valid pairs and rejects invalid ones."""
        is_valid, message = GeolocationService.validate_coordinates(lat, lon)
        assert is_valid is expected_valid
        if not expected_valid:
            assert message


class TestDistance:
    """Tests for haversine distance and calculate_distance()."""

    def test_haversine_paris_london(self) -> None:
        """Paris -> London is approximately 344 km."""
        distance = GeolocationService._haversine_distance(
            48.8566, 2.3522, 51.5074, -0.1278
        )
        assert 330.0 < distance < 355.0

    def test_haversine_same_point_is_zero(self) -> None:
        """Distance from a point to itself is zero."""
        assert GeolocationService._haversine_distance(45.0, 5.0, 45.0, 5.0) == 0.0

    def test_calculate_distance_with_resolved_server(
        self, geo_service: GeolocationService, mock_lookup: MagicMock
    ) -> None:
        """Distance uses the resolved server coordinates."""
        mock_lookup.get_country.return_value = "FR"
        fr_lat, fr_lon, _ = geo_service._country_coordinates["FR"]

        distance = geo_service.calculate_distance(fr_lat, fr_lon, "1.2.3.4")

        assert distance is not None
        assert distance == pytest.approx(0.0, abs=1e-6)

    def test_calculate_distance_invalid_coordinates(
        self, geo_service: GeolocationService
    ) -> None:
        """Invalid user coordinates yield None."""
        assert geo_service.calculate_distance(999.0, 2.35, "1.2.3.4") is None

    def test_calculate_distance_unresolvable_server(
        self, geo_service: GeolocationService, mock_lookup: MagicMock
    ) -> None:
        """Server IP without coordinates yields None."""
        mock_lookup.get_country.return_value = None
        assert geo_service.calculate_distance(48.85, 2.35, "203.0.113.7") is None


class TestServerDataAndBatch:
    """Tests for process_server_data() and offline batch lookup."""

    def test_process_server_data_adds_country(
        self, geo_service: GeolocationService, mock_lookup: MagicMock
    ) -> None:
        """The country field is added when the IP resolves."""
        mock_lookup.get_country.return_value = "DE"
        data = geo_service.process_server_data({"ip": "1.2.3.4", "name": "srv"})
        assert data["country"] == "DE"

    def test_process_server_data_without_ip(
        self, geo_service: GeolocationService
    ) -> None:
        """Missing IP: data is returned unchanged."""
        data = {"name": "srv"}
        assert geo_service.process_server_data(data) == {"name": "srv"}

    @pytest.mark.asyncio
    async def test_batch_offline_uses_individual_lookups(
        self, geo_service: GeolocationService, mock_lookup: MagicMock
    ) -> None:
        """Online geo disabled: batch falls back to per-IP get_country."""
        GeolocationService._preferences_controller = _make_prefs(
            {"use_online_geolocation": False, "use_enhanced_geolocation": True}
        )
        mock_lookup.get_country.side_effect = ["FR", "DE"]

        results = await geo_service.estimate_countries_batch_async(
            ["1.2.3.4", "5.6.7.8"]
        )

        assert results == {"1.2.3.4": "FR", "5.6.7.8": "DE"}


class TestSingleton:
    """Tests for the singleton lifecycle."""

    def test_same_instance_returned(self, geo_service: GeolocationService) -> None:
        """Subsequent constructions return the existing singleton."""
        assert GeolocationService() is geo_service
        assert GeolocationService.get_instance() is geo_service

    def test_get_instance_stores_preferences(
        self, geo_service: GeolocationService
    ) -> None:
        """get_instance() injects the preferences controller class-wide."""
        prefs = _make_prefs({})
        instance = GeolocationService.get_instance(preferences_controller=prefs)
        assert instance is geo_service
        assert GeolocationService._preferences_controller is prefs


# Parallel batch lookup


class TestGetCountriesBatchAsync:
    """Tests for the async batch geolocation with parallel HTTP dispatch."""

    def setup_method(self) -> None:
        """Reset the rate-limit state before each test."""
        GeolocationService._ip_api_request_count = 0
        GeolocationService._ip_api_window_start = 0.0

    @pytest.mark.asyncio
    async def test_empty_input_returns_empty_dict(self) -> None:
        result = await GeolocationService.get_countries_batch_async([])
        assert result == {}

    @pytest.mark.asyncio
    async def test_single_batch_under_100_ips(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A single batch (<100 IPs) triggers exactly one HTTP call."""
        calls: list[list[str]] = []

        def fake_lookup(batch: list[str]) -> dict[str, str | None]:
            calls.append(batch)
            return {ip: "FR" for ip in batch}

        monkeypatch.setattr(
            GeolocationService, "_ip_api_lookup_batch", staticmethod(fake_lookup)
        )

        ips = [f"10.0.0.{i}" for i in range(50)]
        result = await GeolocationService.get_countries_batch_async(ips)

        assert len(calls) == 1
        assert len(calls[0]) == 50
        assert result == {ip: "FR" for ip in ips}

    @pytest.mark.asyncio
    async def test_large_input_is_split_into_batches(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """1000 IPs are split into 10 batches of 100 each."""
        calls: list[list[str]] = []

        def fake_lookup(batch: list[str]) -> dict[str, str | None]:
            calls.append(batch)
            return {ip: "DE" for ip in batch}

        monkeypatch.setattr(
            GeolocationService, "_ip_api_lookup_batch", staticmethod(fake_lookup)
        )

        ips = [f"10.0.{i // 256}.{i % 256}" for i in range(1000)]
        result = await GeolocationService.get_countries_batch_async(ips)

        assert len(calls) == 10
        for c in calls:
            assert len(c) == 100
        assert len(result) == 1000

    @pytest.mark.asyncio
    async def test_batches_dispatched_in_parallel(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """All batches are submitted concurrently (not serially)."""
        import time

        call_times: list[float] = []

        def fake_lookup(batch: list[str]) -> dict[str, str | None]:
            call_times.append(time.monotonic())
            time.sleep(0.05)  # simulate HTTP latency
            return {ip: "US" for ip in batch}

        monkeypatch.setattr(
            GeolocationService, "_ip_api_lookup_batch", staticmethod(fake_lookup)
        )

        # 3 batches (300 IPs / 100)
        ips = [f"10.0.0.{i}" for i in range(300)]
        start = time.monotonic()
        await GeolocationService.get_countries_batch_async(ips)
        elapsed = time.monotonic() - start

        # All 3 batches must start within a tiny window (parallel dispatch)
        if len(call_times) >= 2:
            spread = max(call_times) - min(call_times)
            assert spread < 0.04, f"Batches not parallel: spread={spread:.3f}s"
        # Wall time ~= one batch latency, not 3x
        assert elapsed < 0.15

    @pytest.mark.asyncio
    async def test_failed_batch_does_not_block_others(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """One failing batch is reported but doesn't poison the others."""

        fail_ips = {"1.1.1.1"}

        def fake_lookup(batch: list[str]) -> dict[str, str | None]:
            if any(ip in fail_ips for ip in batch):
                raise RuntimeError("simulated network error")
            return {ip: "JP" for ip in batch}

        monkeypatch.setattr(
            GeolocationService, "_ip_api_lookup_batch", staticmethod(fake_lookup)
        )

        # 1.1.1.1 is the only failing IP — but it sits in the first batch
        # alongside 99 other IPs that we declare to fail as a whole.
        batch_with_failure = ["1.1.1.1"] + [f"10.0.0.{i}" for i in range(99)]
        ips_ok = [f"10.1.0.{i}" for i in range(50)]
        ips = batch_with_failure + ips_ok
        result = await GeolocationService.get_countries_batch_async(ips)

        # Successful batch is included
        for ip in ips_ok:
            assert result.get(ip) == "JP", f"Expected JP for {ip}"
        # Failing batch is reported as None for each of its IPs (logged,
        # not raised)
        assert result.get("1.1.1.1") is None


class TestGeolocationServiceRemaining:
    """Cover coordinate cache, lookup switching and ip-api batch paths."""

    def test_get_coordinates_cache_hit(self, geo_service: GeolocationService) -> None:
        """A fresh cache entry short-circuits country resolution."""
        geo_service._coordinate_cache["5.6.7.8"] = (
            (10.0, 20.0, "FR"),
            time.time(),
        )
        result = geo_service.get_coordinates("5.6.7.8")
        assert result == (10.0, 20.0, "FR", "")

    def test_get_coordinates_expired_entry_evicted(
        self,
        geo_service: GeolocationService,
        mock_lookup: MagicMock,
    ) -> None:
        """An expired cache entry is dropped and re-resolved."""
        geo_service._coordinate_cache["5.6.7.8"] = (
            (10.0, 20.0, "FR"),
            time.time() - geo_service._coordinate_cache_ttl - 1,
        )
        mock_lookup.get_country.return_value = "DE"
        result = geo_service.get_coordinates("5.6.7.8")
        assert result is not None
        assert result[2] == "DE"
        assert "5.6.7.8" in geo_service._coordinate_cache

    def test_set_active_lookup_maxmind_and_unknown(
        self, geo_service: GeolocationService, mock_lookup: MagicMock
    ) -> None:
        maxmind = geo_service._maxmind_lookup
        geo_service.set_active_lookup("maxmind")
        assert geo_service._active_lookup is maxmind
        geo_service.set_active_lookup("bogus")
        assert geo_service._active_lookup is maxmind  # unchanged

    def test_reload_database_clears_coordinate_cache(
        self, geo_service: GeolocationService
    ) -> None:
        geo_service._coordinate_cache["1.1.1.1"] = ((1.0, 2.0, "FR"), time.time())
        with patch.object(geo_service._maxmind_lookup, "reload") as reload_mock:
            geo_service.reload_database()
        assert geo_service._coordinate_cache == {}
        reload_mock.assert_called_once()

    def test_process_server_data_no_ip_returns_unchanged(
        self, geo_service: GeolocationService
    ) -> None:
        server = {"name": "NoIP"}
        assert geo_service.process_server_data(server) is server
        assert "country" not in server

    def test_get_countries_batch_empty_input(self) -> None:
        assert GeolocationService.get_countries_batch([]) == {}

    def test_ip_api_lookup_batch_success(self, mocker: MockerFixture) -> None:
        """Successful ip-api.com batch maps country codes per IP."""
        response = MagicMock()
        response.read.return_value = json.dumps(
            [
                {"status": "success", "countryCode": "FR"},
                {"status": "fail", "message": "reserved"},
            ]
        ).encode()
        response.__enter__ = MagicMock(return_value=response)
        response.__exit__ = MagicMock(return_value=False)
        mocker.patch("urllib.request.urlopen", return_value=response)

        result = GeolocationService._ip_api_lookup_batch(["1.1.1.1", "2.2.2.2"])
        assert result == {"1.1.1.1": "FR", "2.2.2.2": None}

    def test_ip_api_lookup_batch_url_error(self, mocker: MockerFixture) -> None:
        import urllib.error

        mocker.patch(
            "urllib.request.urlopen",
            side_effect=urllib.error.URLError("no net"),
        )
        result = GeolocationService._ip_api_lookup_batch(["1.1.1.1"])
        assert result == {"1.1.1.1": None}

    def test_ip_api_lookup_batch_bad_json(self, mocker: MockerFixture) -> None:
        response = MagicMock()
        response.read.return_value = b"not json"
        response.__enter__ = MagicMock(return_value=response)
        response.__exit__ = MagicMock(return_value=False)
        mocker.patch("urllib.request.urlopen", return_value=response)
        result = GeolocationService._ip_api_lookup_batch(["1.1.1.1"])
        assert result == {"1.1.1.1": None}

    def test_ip_api_lookup_batch_generic_error(self, mocker: MockerFixture) -> None:
        mocker.patch("urllib.request.urlopen", side_effect=RuntimeError("boom"))
        result = GeolocationService._ip_api_lookup_batch(["1.1.1.1"])
        assert result == {"1.1.1.1": None}

    def test_ip_api_lookup_batch_empty_input(self) -> None:
        assert GeolocationService._ip_api_lookup_batch([]) == {}

    def test_get_countries_batch_sync_splits_batches(
        self, mocker: MockerFixture
    ) -> None:
        from core.services.geolocation.geolocation_service.helpers import (
            IP_API_BATCH_SIZE,
        )

        calls: list[int] = []

        def fake_batch(ips: list[str]) -> dict[str, str | None]:
            calls.append(len(ips))
            return {ip: "US" for ip in ips}

        mocker.patch.object(
            GeolocationService, "_ip_api_lookup_batch", staticmethod(fake_batch)
        )
        ips = [f"10.0.{i // 256}.{i % 256}" for i in range(IP_API_BATCH_SIZE + 5)]
        result = GeolocationService.get_countries_batch(ips)
        assert calls == [IP_API_BATCH_SIZE, 5]
        assert len(result) == IP_API_BATCH_SIZE + 5

    def test_default_cache_dir_uses_app_config(
        self, tmp_path: Path, mocker: MockerFixture
    ) -> None:
        """cache_dir=None falls back to AppConfig user cache dir."""
        mocker.patch(
            "core.config.app_config.AppConfig.get_user_cache_dir",
            return_value=tmp_path / "geo",
        )
        saved_instance = GeolocationService._instance
        saved_init = GeolocationService._initialized_class
        try:
            GeolocationService._instance = None
            GeolocationService._initialized_class = False
            service = GeolocationService()
            assert service is not None
        finally:
            GeolocationService._instance = saved_instance
            GeolocationService._initialized_class = saved_init

    def test_estimate_countries_batch_delegates(
        self, geo_service: GeolocationService
    ) -> None:
        geo_service._lookup = MagicMock()
        geo_service._lookup.estimate_countries_batch.return_value = {"1.1.1.1": "FR"}
        assert geo_service.estimate_countries_batch(["1.1.1.1"]) == {"1.1.1.1": "FR"}

    def test_calculate_distance_to_server_ip_delegates(
        self, geo_service: GeolocationService
    ) -> None:
        geo_service._distance = MagicMock()
        geo_service._distance.calculate_distance_to_server_ip.return_value = 42.0
        assert geo_service.calculate_distance_to_server_ip(1.0, 2.0, "1.2.3.4") == 42.0

    def test_get_statistics_and_clear_cache(
        self, geo_service: GeolocationService
    ) -> None:
        geo_service._coordinates = MagicMock()
        geo_service._coordinates.get_statistics.return_value = {"x": 1}
        assert geo_service.get_statistics() == {"x": 1}
        geo_service.clear_cache()  # must not raise

    def test_ip_api_rate_limit_waits(self, mocker: MockerFixture) -> None:
        """Rate limit reached: sleeps and resets the window."""
        from core.services.geolocation.geolocation_service.helpers import (
            IP_API_RATE_LIMIT,
            IP_API_RATE_LIMIT_WINDOW,
        )

        GeolocationService._ip_api_request_count = IP_API_RATE_LIMIT
        GeolocationService._ip_api_window_start = time.time()
        sleep = mocker.patch(
            "core.services.geolocation.geolocation_service.main.time.sleep"
        )
        response = MagicMock()
        response.read.return_value = b'[{"status":"success","countryCode":"US"}]'
        response.__enter__ = MagicMock(return_value=response)
        response.__exit__ = MagicMock(return_value=False)
        mocker.patch("urllib.request.urlopen", return_value=response)
        try:
            result = GeolocationService._ip_api_lookup_batch(["1.1.1.1"])
        finally:
            GeolocationService._ip_api_request_count = 0
            GeolocationService._ip_api_window_start = 0.0
        sleep.assert_called_once()
        assert IP_API_RATE_LIMIT_WINDOW > 0
        assert result == {"1.1.1.1": "US"}
