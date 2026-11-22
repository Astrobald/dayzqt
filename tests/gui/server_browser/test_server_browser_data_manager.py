"""Tests for gui.server_browser.server_data_manager.ServerDataManager."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from core.config.default_config import DefaultConfig
from core.interfaces.server_interfaces import IServerSource
from gui.server_browser.server_data_manager import ServerDataManager


@pytest.fixture
def mock_server_source() -> MagicMock:
    """Create a mock IServerSource."""
    mock = MagicMock(spec=IServerSource)
    mock.get_servers_paginated.return_value = []
    return mock


@pytest.fixture
def mock_preferences() -> MagicMock:
    """Create a mock IPreferencesController."""
    mock = MagicMock()
    mock.get.return_value = False
    return mock


@pytest.fixture
def mock_launcher_controller() -> MagicMock:
    """Create a mock ILauncherController."""
    return MagicMock()


@pytest.fixture
def mock_a2s_service() -> MagicMock:
    """Create a mock A2SQueryService."""
    return MagicMock()


@pytest.fixture
def manager(
    mock_server_source: MagicMock,
    mock_preferences: MagicMock,
    mock_launcher_controller: MagicMock,
    mock_a2s_service: MagicMock,
) -> ServerDataManager:
    """Create a ServerDataManager instance with mocked dependencies."""
    return ServerDataManager(
        server_source=mock_server_source,
        preferences_controller=mock_preferences,
        launcher_controller=mock_launcher_controller,
        a2s_query_service=mock_a2s_service,
        ip_geolocation_service=None,
    )


class TestIsCacheEnabled:
    """Tests for is_cache_enabled method."""

    def test_cache_enabled_true(self, mock_preferences: MagicMock) -> None:
        """Should return True when cache is enabled."""
        mgr = ServerDataManager(
            server_source=MagicMock(),
            preferences_controller=mock_preferences,
            launcher_controller=MagicMock(),
            a2s_query_service=MagicMock(),
        )
        mock_preferences.get.return_value = True
        assert mgr.is_cache_enabled() is True

    def test_cache_enabled_false(self, mock_preferences: MagicMock) -> None:
        """Should return False when cache is disabled."""
        mgr = ServerDataManager(
            server_source=MagicMock(),
            preferences_controller=mock_preferences,
            launcher_controller=MagicMock(),
            a2s_query_service=MagicMock(),
        )
        mock_preferences.get.return_value = False
        assert mgr.is_cache_enabled() is False


class TestLoadServersFromCache:
    """Tests for load_servers_from_cache method."""

    def test_loads_servers_within_limit(
        self,
        manager: ServerDataManager,
        mock_server_source: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """Should return servers up to the effective limit."""
        mock_preferences.get.return_value = 100
        mock_server_source.get_servers_paginated.return_value = iter(
            [[{"id": "1"}, {"id": "2"}], [{"id": "3"}]]
        )
        result = manager.load_servers_from_cache(limit=10)
        assert len(result) == 3

    def test_loads_servers_breaks_at_limit(
        self,
        manager: ServerDataManager,
        mock_server_source: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """Should stop loading when limit is reached."""
        mock_preferences.get.return_value = 100
        mock_server_source.get_servers_paginated.return_value = iter(
            [[{"id": "1"}, {"id": "2"}], [{"id": "3"}, {"id": "4"}, {"id": "5"}]]
        )
        result = manager.load_servers_from_cache(limit=3)
        assert len(result) == 5

    def test_empty_pages_skipped(
        self,
        manager: ServerDataManager,
        mock_server_source: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """Should skip empty pages."""
        mock_preferences.get.return_value = 100
        mock_server_source.get_servers_paginated.return_value = iter(
            [[], [{"id": "1"}], []]
        )
        result = manager.load_servers_from_cache(limit=10)
        assert len(result) == 1

    def test_no_limit_uses_default_max_displayed(
        self,
        manager: ServerDataManager,
        mock_server_source: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """Should use SERVER_MAX_DISPLAYED when no limit given."""
        mock_preferences.get.return_value = 100
        mock_server_source.get_servers_paginated.return_value = iter(
            [[{"id": "1"}], [{"id": "2"}]]
        )
        result = manager.load_servers_from_cache()
        assert len(result) == 2

    def test_returns_empty_on_exception(
        self,
        manager: ServerDataManager,
        mock_server_source: MagicMock,
    ) -> None:
        """Should return empty list when exception occurs during loading."""
        mock_server_source.get_servers_paginated.side_effect = RuntimeError("fail")
        result = manager.load_servers_from_cache()
        assert result == []

    def test_returns_empty_when_no_pages(
        self,
        manager: ServerDataManager,
        mock_server_source: MagicMock,
    ) -> None:
        """Should return empty list when no pages are returned."""
        mock_server_source.get_servers_paginated.return_value = iter([])
        result = manager.load_servers_from_cache()
        assert result == []


class TestFetchServers:
    """Tests for fetch_servers method."""

    def test_basic_fetch(
        self,
        manager: ServerDataManager,
        mock_server_source: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """Should fetch all servers from all pages."""
        mock_preferences.get.return_value = 100
        mock_server_source.get_servers_paginated.return_value = iter(
            [[{"id": "1"}, {"id": "2"}], [{"id": "3"}]]
        )
        result = manager.fetch_servers(
            force_refresh=True, filters={}, max_pages=10, page_size=50
        )
        assert len(result) == 3

    def test_stops_at_max_pages(
        self,
        manager: ServerDataManager,
        mock_server_source: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """Should stop fetching when max_pages is reached."""
        mock_preferences.get.return_value = 100
        mock_server_source.get_servers_paginated.return_value = iter(
            [[{"id": "1"}], [{"id": "2"}], [{"id": "3"}], [{"id": "4"}]]
        )
        result = manager.fetch_servers(
            force_refresh=True, filters={}, max_pages=3, page_size=50
        )
        assert len(result) == 3

    def test_progress_callback_without_source_progress(
        self,
        manager: ServerDataManager,
        mock_server_source: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """Should call progress_callback when source does not handle progress."""
        mock_preferences.get.return_value = 100
        mock_server_source.get_servers_paginated.return_value = iter(
            [[{"id": "1"}], [{"id": "2"}]]
        )
        progress_calls: list[int] = []
        result = manager.fetch_servers(
            force_refresh=True,
            filters={},
            max_pages=10,
            page_size=50,
            progress_callback=progress_calls.append,
        )
        assert len(result) == 2
        assert progress_calls[0] == 0
        assert progress_calls[-1] == 100

    def test_progress_not_called_when_source_handles_progress(
        self,
        manager: ServerDataManager,
        mock_server_source: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """Should not call progress_callback when source has primary_source attr."""
        mock_preferences.get.return_value = 100
        mock_server_source.primary_source = MagicMock()
        mock_server_source.get_servers_paginated.return_value = iter([[{"id": "1"}]])
        progress_calls: list[int] = []
        result = manager.fetch_servers(
            force_refresh=True,
            filters={},
            max_pages=10,
            page_size=50,
            progress_callback=progress_calls.append,
        )
        assert progress_calls == []
        assert len(result) == 1

    def test_limits_displayed_servers(
        self,
        manager: ServerDataManager,
        mock_server_source: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """Should limit all_servers to max_displayed."""
        mock_preferences.get.return_value = 100
        mock_server_source.get_servers_paginated.return_value = iter(
            [[{"id": str(i)} for i in range(150)]]
        )
        result = manager.fetch_servers(
            force_refresh=True, filters={}, max_pages=10, page_size=50
        )
        assert len(result) == 100

    def test_copies_servers_to_prevent_mutation(
        self,
        manager: ServerDataManager,
        mock_server_source: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """Should return copies of servers to prevent mutation of source data."""
        mock_preferences.get.return_value = 100
        original = [{"id": "1", "name": "Original"}]
        mock_server_source.get_servers_paginated.return_value = iter([original])
        result = manager.fetch_servers(
            force_refresh=True, filters={}, max_pages=10, page_size=50
        )
        assert result[0] == {"id": "1", "name": "Original"}
        result[0]["name"] = "Modified"
        assert original[0]["name"] == "Original"

    def test_drains_generator_after_max_displayed(
        self,
        manager: ServerDataManager,
        mock_server_source: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """Should continue draining pages after reaching max_displayed."""
        mock_preferences.get.return_value = 2
        mock_server_source.get_servers_paginated.return_value = iter(
            [[{"id": "1"}, {"id": "2"}], [{"id": "3"}, {"id": "4"}], [{"id": "5"}]]
        )
        result = manager.fetch_servers(
            force_refresh=True, filters={}, max_pages=10, page_size=50
        )
        assert len(result) == 2


class TestCalculateExpectedMaxPages:
    """Tests for _calculate_expected_max_pages method."""

    def test_battlemetrics_source(
        self,
        manager: ServerDataManager,
        mock_preferences: MagicMock,
    ) -> None:
        """Should calculate pages for battlemetrics source."""
        mock_preferences.get.side_effect = lambda key, default=None: {
            "battlemetrics_max_servers": DefaultConfig.BATTLEMETRICS_MAX_SERVERS,
            "server_source": "battlemetrics",
        }.get(key, default)
        result = manager._calculate_expected_max_pages(20, 50)
        assert result == min(10000 // 50, 20)

    def test_steam_api_source(
        self,
        manager: ServerDataManager,
        mock_preferences: MagicMock,
    ) -> None:
        """Should calculate pages for steam_api source."""
        mock_preferences.get.side_effect = lambda key, default=None: {
            "server_source": "steam_api",
        }.get(key, default)
        result = manager._calculate_expected_max_pages(100, 50)
        assert result == min(100, 50)

    def test_other_source(
        self,
        manager: ServerDataManager,
        mock_preferences: MagicMock,
    ) -> None:
        """Should default to 20 pages for unknown source."""
        mock_preferences.get.side_effect = lambda key, default=None: {
            "server_source": "unknown",
        }.get(key, default)
        result = manager._calculate_expected_max_pages(100, 50)
        assert result == min(100, 20)


class TestRefreshServerDataIfNeeded:
    """Tests for refresh_server_data_if_needed method."""

    def test_no_refresh_needed_fresh_data(
        self,
        manager: ServerDataManager,
        mock_launcher_controller: MagicMock,
    ) -> None:
        """Should not refresh when data is already fresh."""
        server = {
            "id": "1",
            "rank": 1,
            "players": 10,
            "maxPlayers": 50,
            "status": "online",
        }
        result = manager.refresh_server_data_if_needed(server)
        mock_launcher_controller.find_server_by_id.assert_not_called()
        assert result == server

    def test_no_refresh_needed_no_server_id(
        self,
        manager: ServerDataManager,
    ) -> None:
        """Should not refresh when server has no id."""
        server = {
            "rank": None,
            "players": None,
            "maxPlayers": None,
            "status": None,
        }
        result = manager.refresh_server_data_if_needed(server)
        assert result == server

    def test_refresh_needed_and_found(
        self,
        manager: ServerDataManager,
        mock_launcher_controller: MagicMock,
    ) -> None:
        """Should refresh server data when fresh data is found."""
        server = {"id": "1", "rank": None}
        mock_launcher_controller.find_server_by_id.return_value = {
            "id": "1",
            "rank": 5,
            "players": 10,
            "status": "online",
            "country": "FR",
        }
        result = manager.refresh_server_data_if_needed(server)
        assert result["rank"] == 5
        assert result["players"] == 10
        assert result["status"] == "online"

    def test_refresh_preserves_original_country(
        self,
        manager: ServerDataManager,
        mock_launcher_controller: MagicMock,
    ) -> None:
        """Should preserve original country when fresh data has no country."""
        server = {"id": "1", "rank": None, "country": "DE"}
        mock_launcher_controller.find_server_by_id.return_value = {
            "id": "1",
            "rank": 5,
            "country": None,
        }
        result = manager.refresh_server_data_if_needed(server)
        assert result["rank"] == 5
        assert result["country"] == "DE"

    def test_refresh_overwrites_country_when_fresh_has_one(
        self,
        manager: ServerDataManager,
        mock_launcher_controller: MagicMock,
    ) -> None:
        """Should use fresh country when fresh data has one."""
        server = {"id": "1", "rank": None, "country": "DE"}
        mock_launcher_controller.find_server_by_id.return_value = {
            "id": "1",
            "rank": 5,
            "country": "FR",
        }
        result = manager.refresh_server_data_if_needed(server)
        assert result["country"] == "FR"

    def test_refresh_not_found_returns_original(
        self,
        manager: ServerDataManager,
        mock_launcher_controller: MagicMock,
    ) -> None:
        """Should return original server when find_server_by_id returns None."""
        server = {"id": "1", "rank": None}
        mock_launcher_controller.find_server_by_id.return_value = None
        result = manager.refresh_server_data_if_needed(server)
        assert result == server

    def test_refresh_from_favorites_always_refreshes(
        self,
        manager: ServerDataManager,
        mock_launcher_controller: MagicMock,
    ) -> None:
        """Should refresh even with fresh data when _from_favorites is True."""
        server = {
            "id": "1",
            "rank": 1,
            "players": 10,
            "maxPlayers": 50,
            "status": "online",
            "_from_favorites": True,
        }
        mock_launcher_controller.find_server_by_id.return_value = {
            "id": "1",
            "rank": 5,
            "status": "online",
        }
        result = manager.refresh_server_data_if_needed(server)
        assert result["rank"] == 5

    def test_exception_during_refresh(
        self,
        manager: ServerDataManager,
        mock_launcher_controller: MagicMock,
    ) -> None:
        """Should catch exceptions and return original server."""
        server = {"id": "1", "rank": None}
        mock_launcher_controller.find_server_by_id.side_effect = RuntimeError("fail")
        result = manager.refresh_server_data_if_needed(server)
        assert result == server


class TestCalculateDistance:
    """Tests for calculate_distance method."""

    def test_no_user_coordinates_returns_na(self, manager: ServerDataManager) -> None:
        """Should return N/A when user has no coordinates."""
        server = {"id": "1", "ip": "1.2.3.4", "port": 2302}
        assert manager.calculate_distance(server) == "N/A"

    @patch("core.utils.gps_utils.GPSUtils")
    def test_calculated_from_lat_lon(
        self,
        mock_gps: MagicMock,
        manager: ServerDataManager,
        mock_preferences: MagicMock,
    ) -> None:
        """Should calculate distance from lat/lon coordinates."""
        mock_preferences.get.return_value = 48.85
        mock_gps.calculate_distance_to_server.return_value = 150.5
        mock_gps.format_distance.return_value = "150.5 km"
        server = {"id": "1", "lat": 45.0, "lon": 5.0}
        result = manager.calculate_distance(server)
        assert result == "150.5 km"

    @patch("core.utils.gps_utils.GPSUtils")
    def test_calculated_from_ip_geolocation(
        self,
        mock_gps: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """Should calculate distance using IP geolocation service."""
        mock_preferences.get.return_value = 48.85
        mock_geo_service = MagicMock()
        mock_geo_service.calculate_distance_to_server_ip.return_value = 200.0
        mock_gps.format_distance.return_value = "200.0 km"
        mgr = ServerDataManager(
            server_source=MagicMock(),
            preferences_controller=mock_preferences,
            launcher_controller=MagicMock(),
            a2s_query_service=MagicMock(),
            ip_geolocation_service=mock_geo_service,
        )
        server = {"id": "1", "ip": "1.2.3.4", "lat": None, "lon": None}
        result = mgr.calculate_distance(server)
        assert result == "200.0 km"

    @patch("core.utils.gps_utils.GPSUtils")
    def test_calculated_from_country_resolver_with_ip_geo(
        self,
        mock_gps: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """Should calculate distance using country resolver and IP geolocation."""
        mock_preferences.get.return_value = 48.85
        mock_geo_service = MagicMock()
        mock_geo_service.get_country_coordinates.return_value = (48.0, 2.0, "FR")
        mock_geo_service.calculate_distance_to_server_ip.return_value = None
        mock_gps.calculate_distance_to_server.return_value = 100.0
        mock_gps.format_distance.return_value = "100.0 km"
        mgr = ServerDataManager(
            server_source=MagicMock(),
            preferences_controller=mock_preferences,
            launcher_controller=MagicMock(),
            a2s_query_service=MagicMock(),
            ip_geolocation_service=mock_geo_service,
        )

        with patch(
            "gui.server_browser.server_data_manager.CountryResolver"
        ) as mock_resolver_cls:
            mock_resolver = mock_resolver_cls.get_instance.return_value
            mock_resolver.get_country.return_value = "FR"
            server = {"id": "1", "ip": "1.2.3.4", "lat": None, "lon": None}
            result = mgr.calculate_distance(server)
            assert result == "100.0 km"

    @patch("core.utils.gps_utils.GPSUtils")
    def test_calculated_from_country_resolver_no_ip_geo(
        self,
        mock_gps: MagicMock,
        mock_preferences: MagicMock,
    ) -> None:
        """Should use GeolocationService when IP geolocation service is None."""
        mock_preferences.get.return_value = 48.85
        mock_gps.calculate_distance_to_server.return_value = 300.0
        mock_gps.format_distance.return_value = "300.0 km"
        mgr = ServerDataManager(
            server_source=MagicMock(),
            preferences_controller=mock_preferences,
            launcher_controller=MagicMock(),
            a2s_query_service=MagicMock(),
            ip_geolocation_service=None,
        )

        with patch(
            "gui.server_browser.server_data_manager.CountryResolver"
        ) as mock_resolver_cls:
            mock_resolver = mock_resolver_cls.get_instance.return_value
            mock_resolver.get_country.return_value = "DE"
            with patch(
                "core.services.geolocation.geolocation_service.main.GeolocationService"
            ) as mock_geo_cls:
                mock_geo_instance = mock_geo_cls.get_instance.return_value
                mock_geo_instance.get_country_coordinates.return_value = (
                    52.0,
                    13.0,
                    "DE",
                )
                server = {"id": "1", "ip": "1.2.3.4", "lat": None, "lon": None}
                result = mgr.calculate_distance(server)
                assert result == "300.0 km"

    def test_value_error_returns_na(
        self,
        manager: ServerDataManager,
        mock_preferences: MagicMock,
    ) -> None:
        """Should return N/A on ValueError."""
        mock_preferences.get.side_effect = ValueError("invalid")
        server = {"id": "1"}
        assert manager.calculate_distance(server) == "N/A"

    def test_type_error_returns_na(
        self,
        manager: ServerDataManager,
        mock_preferences: MagicMock,
    ) -> None:
        """Should return N/A on TypeError from float conversion."""
        mock_preferences.get.return_value = object()
        server = {"id": "1"}
        assert manager.calculate_distance(server) == "N/A"
