"""
Tests for SteamAPIServerSource.
Verifies dependency injection, parsing logic, cache behavior, and optimized filters.
"""

import json
from unittest.mock import MagicMock, patch

import pytest
import requests

from core.interfaces.infrastructure_interfaces import (
    ICacheService,
    IPreferencesController,
)
from core.interfaces.server_interfaces import IFavoritesStore
from core.services.servers.steam_api_server_source import SteamAPIServerSource
from core.types.server import Server


@pytest.fixture
def mock_cache_service() -> MagicMock:
    return MagicMock(spec=ICacheService)


@pytest.fixture
def mock_preferences_controller() -> MagicMock:
    mock = MagicMock(spec=IPreferencesController)
    mock.get.side_effect = lambda key, default=None: (
        "test_api_key" if key == "steam_api_key" else default
    )
    return mock


@pytest.fixture
def mock_favorites_store() -> MagicMock:
    return MagicMock(spec=IFavoritesStore)


class TestSteamAPIOptimizedFilters:
    """Test optimized filter building logic."""

    def test_optimized_filters_with_restrictions(
        self, mock_cache_service: MagicMock, mock_preferences_controller: MagicMock
    ) -> None:
        """secure_only on: restricted queries only, no bare fallbacks.

        Bare map queries return servers without any VAC flag, so they
        cannot honor secure_only and are skipped entirely.
        """
        # Mock preferences with restrictions
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_exclude_empty": True,
            "steam_secure_only": True,
        }.get(key, default)

        source = SteamAPIServerSource(mock_cache_service, mock_preferences_controller)

        # 6 high-traffic + 3 low-traffic restricted filters, no bare ones
        assert len(source.server_filters) == 9
        assert all(
            "\\empty\\1" in f or "\\secure\\1" in f for f in source.server_filters
        )

        filters_str = " ".join(source.server_filters)
        assert r"\map\esseker\empty\1\secure\1" in filters_str
        assert r"\map\takistanplus\empty\1\secure\1" in filters_str
        assert r"\map\pripyat\empty\1\secure\1" in filters_str
        # Badlands DLC is queried as \map\nasdara (high-traffic: strict only)
        assert r"\map\nasdara\empty\1\secure\1" in filters_str
        assert r"\map\nasdara" not in source.server_filters
        assert not any("badlands" in f for f in source.server_filters)

    def test_optimized_filters_bare_fallbacks_when_secure_off(
        self, mock_cache_service: MagicMock, mock_preferences_controller: MagicMock
    ) -> None:
        """exclude_empty on + secure_only off: bare fallbacks are allowed.

        Empty servers pulled by bare queries are filtered client-side, and
        non-secure servers are acceptable since secure_only is off.
        """
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_exclude_empty": True,
            "steam_secure_only": False,
        }.get(key, default)

        source = SteamAPIServerSource(mock_cache_service, mock_preferences_controller)

        # Low-traffic maps get a bare fallback next to the restricted one
        assert r"\map\esseker\empty\1" in source.server_filters
        assert r"\map\esseker" in source.server_filters
        assert r"\map\takistanplus" in source.server_filters
        assert r"\map\pripyat" in source.server_filters
        # Ultra-broad catch-all is restored
        assert r"\map\chernarusplus" in source.server_filters

    def test_optimized_filters_without_restrictions(
        self, mock_cache_service: MagicMock, mock_preferences_controller: MagicMock
    ) -> None:
        """Test that optimized filters work without restrictions."""
        # Mock preferences without restrictions
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_exclude_empty": False,
            "steam_secure_only": False,
        }.get(key, default)

        source = SteamAPIServerSource(mock_cache_service, mock_preferences_controller)

        # Should have filters for all maps (5 high-traffic maps; low-traffic
        # maps get map-only filters when no restrictions are set).
        assert len(source.server_filters) >= 8

        # Should have map-only filters when no restrictions
        filters_str = " ".join(source.server_filters)
        assert r"\map\chernarusplus" in filters_str
        assert r"\map\namalsk" in filters_str
        assert r"\map\sakhal" in filters_str

    def test_catch_all_filter_removed(
        self, mock_cache_service: MagicMock, mock_preferences_controller: MagicMock
    ) -> None:
        """The malformed '\\or\\4' catch-all filter must no longer be built.

        It consistently returned 0 servers (\\or\\4 declared 4 operands but
        listed 6 maps) while costing one full API request per refresh.
        """
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_exclude_empty": False,
            "steam_secure_only": False,
        }.get(key, default)

        source = SteamAPIServerSource(mock_cache_service, mock_preferences_controller)

        assert not any("or\\4" in f for f in source.server_filters)
        # Livonia is covered by \map\enoch (same map on Steam).
        assert not any("livonia" in f for f in source.server_filters)


@pytest.fixture
def steam_source(
    mock_cache_service: MagicMock,
    mock_preferences_controller: MagicMock,
    mock_favorites_store: MagicMock,
) -> SteamAPIServerSource:
    return SteamAPIServerSource(
        cache_service=mock_cache_service,
        preferences_controller=mock_preferences_controller,
        favorites_store=mock_favorites_store,
    )


class TestSteamAPIServerSource:
    def test_initialization(self, steam_source: SteamAPIServerSource) -> None:
        """Test that the source is initialized with correct dependencies."""
        assert steam_source.cache_service is not None
        assert steam_source.preferences_controller is not None
        assert steam_source.favorites_store is not None
        assert hasattr(steam_source, "_session")  # Check session creation

    def test_parse_server_address_standard(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test parsing of standard IP:Port address."""
        data = {"addr": "192.168.1.1:27016", "gameport": 2302}
        ip, query_port = steam_source._parse_server_address(data)
        assert ip == "192.168.1.1"
        assert query_port == 27016

    def test_parse_server_address_fallback(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test fallback parsing when addr is missing or invalid."""
        data = {"gameport": 2302}
        ip, query_port = steam_source._parse_server_address(data)
        assert ip is None
        assert query_port == 2303  # gameport + 1

    def test_parse_gametype_metadata(self, steam_source: SteamAPIServerSource) -> None:
        """Test parsing of gametype string for metadata."""
        gametype = "bwa,no3rd,lqs10,external,12:00"
        metadata = steam_source._parse_gametype_metadata(gametype)

        assert metadata["perspective"] == "1PP"
        assert metadata["queue"] == 10
        assert metadata["type"] == "Community"
        assert metadata["time"] == "12:00"

    def test_parse_gametype_metadata_defaults(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test default values when gametype is empty."""
        metadata = steam_source._parse_gametype_metadata("")

        assert metadata["perspective"] == "3PP"
        assert metadata["queue"] == 0
        assert metadata["type"] == "Official"
        assert metadata["time"] == "XX:XX"

    def test_parse_gametype_metadata_dayz_1_30_inverts_no3rd(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """On 1.30+, no3rd means third person is enabled."""
        gametype = "battleye,no3rd,external,privHive,lqs0,mod,13:32"
        metadata = steam_source._parse_gametype_metadata(gametype, "1.30.164289")
        assert metadata["perspective"] == "3PP"

    def test_parse_gametype_metadata_dayz_1_30_without_no3rd(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """On 1.30+, missing no3rd means first-person-only."""
        gametype = "battleye,external,privHive,lqs0,mod,13:32"
        metadata = steam_source._parse_gametype_metadata(gametype, "1.30.164289")
        assert metadata["perspective"] == "1PP"

    def test_get_server_by_ip_port_does_not_pollute_cache(
        self,
        steam_source: SteamAPIServerSource,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """
        Test that get_server_by_ip_port does NOT write to the global cache.
        This verifies the fix for the 'cache only contains favorites' bug.
        """
        # Cache disabled so the lookup goes straight to the targeted
        # \gameaddr query — no paginated fetch, no cache writes.
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_api_key",
            "server_cache_enabled": False,
        }.get(key, default)

        # Setup: Server not in cache
        mock_cache_service.get_domain.return_value = []

        # Mock the internal fetch method to return a server
        with patch.object(steam_source, "_fetch_servers_with_filter") as mock_fetch:
            mock_fetch.return_value = [
                {"ip": "127.0.0.1", "port": 2302, "id": "steam_127.0.0.1_2302"}
            ]

            server = steam_source.get_server_by_ip_port("127.0.0.1", 2302)

            assert server is not None
            assert server["ip"] == "127.0.0.1"

            # CRITICAL: Verify set_domain was NOT called
            mock_cache_service.set_domain.assert_not_called()

    def test_parse_steam_server_data_valid(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test parsing of valid Steam server data."""
        server_data = {
            "addr": "192.168.1.1:27016",
            "gameport": 2302,
            "name": "Test Server",
            "players": 10,
            "max_players": 50,
            "map": "chernarusplus",
            "version": "1.24",
            "country": "US",
            "gametype": "bwa,mod,external,no3rd",
        }

        result = steam_source._parse_steam_server_data(server_data)

        assert result is not None
        assert result["ip"] == "192.168.1.1"
        assert result["port"] == 2302
        assert result["portQuery"] == 27016
        assert result["name"] == "Test Server"
        assert result["players"] == 10
        assert result["maxPlayers"] == 50
        assert result["map"] == "Chernarus"
        assert result["version"] == "1.24"
        assert result["country"] == "US"
        assert result["is_modded"] is True
        assert result["mod_status"] == "MODDED"

    def test_parse_steam_server_data_invalid_ip(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test parsing returns None for invalid IP."""
        server_data = {
            "addr": "",
            "gameport": 2302,
            "name": "Test Server",
        }

        result = steam_source._parse_steam_server_data(server_data)
        assert result is None

    def test_parse_steam_server_data_invalid_port_range(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test parsing returns None for invalid port range."""
        server_data = {
            "addr": "192.168.1.1:27016",
            "gameport": 70000,  # Invalid port > 65535
            "name": "Test Server",
        }

        result = steam_source._parse_steam_server_data(server_data)
        assert result is None

    def test_parse_steam_server_data_empty_name(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test parsing with empty server name."""
        server_data = {
            "addr": "192.168.1.1:27016",
            "gameport": 2302,
            "name": "",
        }

        result = steam_source._parse_steam_server_data(server_data)

        assert result is not None
        assert result["name"] == "Unknown Server"

    def test_parse_steam_server_data_invalid_player_counts(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test parsing with invalid player counts."""
        server_data = {
            "addr": "192.168.1.1:27016",
            "gameport": 2302,
            "name": "Test Server",
            "players": -5,  # Invalid negative
            "max_players": "invalid",  # Invalid string
        }

        result = steam_source._parse_steam_server_data(server_data)

        assert result is not None
        assert result["players"] == 0
        assert result["maxPlayers"] == 0

    def test_parse_steam_server_data_vanilla_server(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test parsing of vanilla server (no mod in gametype)."""
        server_data = {
            "addr": "192.168.1.1:27016",
            "gameport": 2302,
            "name": "Vanilla Server",
            "gametype": "bwa,external",
        }

        result = steam_source._parse_steam_server_data(server_data)

        assert result is not None
        assert result["is_modded"] is False
        assert result["mod_status"] == "VANILLA"

    def test_parse_steam_server_data_unknown_mod_status(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test parsing with empty gametype (unknown mod status)."""
        server_data = {
            "addr": "192.168.1.1:27016",
            "gameport": 2302,
            "name": "Unknown Server",
            "gametype": "",
        }

        result = steam_source._parse_steam_server_data(server_data)

        assert result is not None
        assert result["is_modded"] is None
        assert result["mod_status"] == "UNKNOWN"

    def test_parse_steam_server_data_null_character_removal(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test that null characters are removed from server name."""
        server_data = {
            "addr": "192.168.1.1:27016",
            "gameport": 2302,
            "name": "Test\u0001Server",
        }

        result = steam_source._parse_steam_server_data(server_data)

        assert result is not None
        assert result["name"] == "TestServer"

    def test_parse_steam_server_data_offline_status(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test parsing of offline server (no players field)."""
        server_data = {
            "addr": "192.168.1.1:27016",
            "gameport": 2302,
            "name": "Offline Server",
            # No players field
        }

        result = steam_source._parse_steam_server_data(server_data)

        assert result is not None
        assert result["status"] == "offline"

    def test_parse_steam_server_data_gametype_metadata(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test that gametype metadata is parsed and included."""
        server_data = {
            "addr": "192.168.1.1:27016",
            "gameport": 2302,
            "name": "Test Server",
            "gametype": "bwa,no3rd,lqs5,external,14:30",
        }

        result = steam_source._parse_steam_server_data(server_data)

        assert result is not None
        assert result["perspective"] == "1PP"
        assert result["queue"] == 5
        assert result["type"] == "Community"
        assert result["time"] == "14:30"

    def test_normalize_map_name_chernarus(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test normalization of Chernarus map."""
        assert steam_source._normalize_map_name("chernarusplus") == "Chernarus"
        assert steam_source._normalize_map_name("ChernarusPlus") == "Chernarus"

    def test_normalize_map_name_livonia(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test normalization of Livonia map."""
        assert steam_source._normalize_map_name("enoch") == "Livonia"
        assert steam_source._normalize_map_name("Enoch") == "Livonia"

    def test_normalize_map_name_badlands(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Badlands DLC reports as nasdara on Steam."""
        assert steam_source._normalize_map_name("nasdara") == "Badlands"
        assert steam_source._normalize_map_name("Nasdara") == "Badlands"

    def test_normalize_map_name_sakhal(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test normalization of Sakhal map."""
        assert steam_source._normalize_map_name("sakhal") == "Sakhal"
        assert steam_source._normalize_map_name("Sakhal") == "Sakhal"

    def test_normalize_map_name_namalsk(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test normalization of Namalsk map."""
        assert steam_source._normalize_map_name("namalsk") == "Namalsk"
        assert steam_source._normalize_map_name("Namalsk") == "Namalsk"

    def test_normalize_map_name_esseker(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test normalization of Esseker map."""
        assert steam_source._normalize_map_name("esseker") == "Esseker"
        assert steam_source._normalize_map_name("Esseker") == "Esseker"

    def test_normalize_map_name_takistan(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test normalization of Takistan map."""
        assert steam_source._normalize_map_name("takistanplus") == "Takistan"
        assert steam_source._normalize_map_name("TakistanPlus") == "Takistan"

    def test_normalize_map_name_pripyat(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test normalization of Pripyat map."""
        assert steam_source._normalize_map_name("pripyat") == "Pripyat"
        assert steam_source._normalize_map_name("Pripyat") == "Pripyat"

    def test_normalize_map_name_deerisle(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test normalization of DeerIsle map."""
        assert steam_source._normalize_map_name("deerisle") == "DeerIsle"
        assert steam_source._normalize_map_name("DeerIsle") == "DeerIsle"

    def test_normalize_map_name_empty(self, steam_source: SteamAPIServerSource) -> None:
        """Test normalization of empty map name."""
        assert steam_source._normalize_map_name("") == "null"

    def test_normalize_map_name_unknown(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test normalization of unknown map name."""
        assert steam_source._normalize_map_name("custommap") == "Custommap"
        assert steam_source._normalize_map_name("dayz_test") == "Dayz_test"

    def test_rebuild_indexes_with_valid_servers(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test rebuilding indexes with valid server data."""
        servers = [
            {
                "id": "steam_192.168.1.1_2302",
                "ip": "192.168.1.1",
                "port": 2302,
                "portQuery": 27016,
            },
            {
                "id": "steam_192.168.1.2_2303",
                "ip": "192.168.1.2",
                "port": 2303,
                "portQuery": 27017,
            },
        ]

        steam_source._rebuild_indexes(servers)

        # Check server index
        assert "steam_192.168.1.1_2302" in steam_source._server_index
        assert "steam_192.168.1.2_2303" in steam_source._server_index

        # Check IP:port index
        assert "192.168.1.1:2302" in steam_source._ip_port_index
        assert "192.168.1.1:27016" in steam_source._ip_port_index
        assert "192.168.1.2:2303" in steam_source._ip_port_index
        assert "192.168.1.2:27017" in steam_source._ip_port_index

    def test_rebuild_indexes_clears_existing_indexes(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test that rebuilding indexes clears existing data."""
        # Add initial data
        initial_servers = [
            {
                "id": "steam_192.168.1.1_2302",
                "ip": "192.168.1.1",
                "port": 2302,
                "portQuery": 27016,
            }
        ]
        steam_source._rebuild_indexes(initial_servers)

        # Rebuild with different data
        new_servers = [
            {
                "id": "steam_192.168.1.3_2304",
                "ip": "192.168.1.3",
                "port": 2304,
                "portQuery": 27018,
            }
        ]
        steam_source._rebuild_indexes(new_servers)

        # Old data should be gone
        assert "steam_192.168.1.1_2302" not in steam_source._server_index
        assert "192.168.1.1:2302" not in steam_source._ip_port_index

        # New data should be present
        assert "steam_192.168.1.3_2304" in steam_source._server_index
        assert "192.168.1.3:2304" in steam_source._ip_port_index

    def test_rebuild_indexes_handles_missing_fields(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test rebuilding indexes with servers missing optional fields."""
        servers = [
            {
                "id": "steam_192.168.1.1_2302",
                "ip": "192.168.1.1",
                "port": 2302,
                # Missing portQuery
            },
            {
                "ip": "192.168.1.2",
                "port": 2303,
                "portQuery": 27017,
                # Missing id
            },
        ]

        steam_source._rebuild_indexes(servers)

        # Only server with ID should be in server index
        assert "steam_192.168.1.1_2302" in steam_source._server_index
        assert len(steam_source._server_index) == 1

        # Both servers should be in IP:port index if they have IP and port
        assert "192.168.1.1:2302" in steam_source._ip_port_index
        assert "192.168.1.2:2303" in steam_source._ip_port_index

    def test_rebuild_indexes_same_query_and_game_port(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test handling when query port equals game port."""
        servers = [
            {
                "id": "steam_192.168.1.1_2302",
                "ip": "192.168.1.1",
                "port": 2302,
                "portQuery": 2302,  # Same as game port
            }
        ]

        steam_source._rebuild_indexes(servers)

        # Should only have one entry (not duplicated)
        assert "192.168.1.1:2302" in steam_source._ip_port_index
        # Count entries manually since portQuery == port shouldn't duplicate
        count = sum(
            1 for key in steam_source._ip_port_index if key == "192.168.1.1:2302"
        )
        assert count == 1

    def test_get_server_by_ip_port_from_index(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test getting server by IP:port from fast index."""
        # Pre-populate index
        server_data = {
            "id": "steam_192.168.1.1_2302",
            "ip": "192.168.1.1",
            "port": 2302,
            "portQuery": 27016,
        }
        steam_source._ip_port_index["192.168.1.1:2302"] = Server(server_data)

        result = steam_source.get_server_by_ip_port("192.168.1.1", 2302)

        assert result is not None
        assert result["ip"] == "192.168.1.1"
        assert result["port"] == 2302

    def test_get_server_by_ip_port_from_index_query_port(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test getting server by query port from fast index."""
        # Pre-populate index with query port
        server_data = {
            "id": "steam_192.168.1.1_2302",
            "ip": "192.168.1.1",
            "port": 2302,
            "portQuery": 27016,
        }
        steam_source._ip_port_index["192.168.1.1:27016"] = Server(server_data)

        result = steam_source.get_server_by_ip_port("192.168.1.1", 27016)

        assert result is not None
        assert result["ip"] == "192.168.1.1"

    def test_get_server_by_ip_port_no_api_key(
        self, steam_source: SteamAPIServerSource, mock_preferences_controller: MagicMock
    ) -> None:
        """Test getting server when no API key is configured."""
        mock_preferences_controller.get.return_value = None

        result = steam_source.get_server_by_ip_port("192.168.1.1", 2302)

        assert result is None

    def test_get_server_by_ip_port_cache_fallback(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        """Test cache fallback when server not in index."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_key",
            "server_cache_enabled": True,
        }.get(key, default)

        # Mock cache to return server
        mock_cache_service.get_domain.return_value = [
            {
                "id": "steam_192.168.1.1_2302",
                "ip": "192.168.1.1",
                "port": 2302,
                "portQuery": 27016,
            }
        ]

        result = steam_source.get_server_by_ip_port("192.168.1.1", 2302)

        assert result is not None
        assert result["ip"] == "192.168.1.1"

    def test_get_server_by_ip_port_targeted_lookup_success(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test targeted lookup when cache is empty."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_key",
            "server_cache_enabled": False,
        }.get(key, default)

        with patch.object(steam_source, "_fetch_servers_with_filter") as mock_fetch:
            mock_fetch.return_value = [
                {
                    "id": "steam_192.168.1.1_2302",
                    "ip": "192.168.1.1",
                    "port": 2302,
                    "portQuery": 27016,
                }
            ]

            result = steam_source.get_server_by_ip_port("192.168.1.1", 2302)

            assert result is not None
            assert result["ip"] == "192.168.1.1"
            mock_fetch.assert_called_once()

    def test_get_server_by_ip_port_targeted_lookup_not_found(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test targeted lookup when server not found."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_key",
            "server_cache_enabled": False,
        }.get(key, default)

        with patch.object(steam_source, "_fetch_servers_with_filter") as mock_fetch:
            mock_fetch.return_value = []  # No servers found

            result = steam_source.get_server_by_ip_port("192.168.1.1", 2302)

            assert result is None

    def test_get_server_by_ip_port_targeted_lookup_error(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test targeted lookup when API call fails."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_key",
            "server_cache_enabled": False,
        }.get(key, default)

        with patch.object(steam_source, "_fetch_servers_with_filter") as mock_fetch:
            mock_fetch.side_effect = ConnectionError("API error")

            result = steam_source.get_server_by_ip_port("192.168.1.1", 2302)

            assert result is None

    def test_get_server_by_id_ip_port_format(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test getting server by ID in IP:port format."""
        with patch.object(steam_source, "get_server_by_ip_port") as mock_lookup:
            mock_lookup.return_value = {"ip": "192.168.1.1", "port": 2302}

            result = steam_source.get_server_by_id("192.168.1.1:2302")

            assert result is not None
            mock_lookup.assert_called_once_with("192.168.1.1", 2302)

    def test_get_server_by_id_steam_prefix(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test getting server by ID with steam_ prefix."""
        with patch.object(steam_source, "get_server_by_ip_port") as mock_lookup:
            mock_lookup.return_value = {"ip": "192.168.1.1", "port": 2302}

            result = steam_source.get_server_by_id("steam_192.168.1.1_2302")

            assert result is not None
            mock_lookup.assert_called_once_with("192.168.1.1", 2302)

    def test_get_server_by_id_dzsa_prefix(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test getting server by ID with dzsa_ prefix."""
        with patch.object(steam_source, "get_server_by_ip_port") as mock_lookup:
            mock_lookup.return_value = {"ip": "192.168.1.1", "port": 2302}

            result = steam_source.get_server_by_id("dzsa_192.168.1.1_2302")

            assert result is not None
            mock_lookup.assert_called_once_with("192.168.1.1", 2302)

    def test_get_server_by_id_invalid_steam_format(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test getting server by ID with invalid steam_ format."""
        result = steam_source.get_server_by_id("steam_invalid")

        assert result is None

    def test_get_server_by_id_invalid_ip_port_format(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test getting server by ID with invalid IP:port format."""
        result = steam_source.get_server_by_id("invalid:format:here")

        assert result is None

    def test_get_server_by_id_numeric_id_warning(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test that numeric ID returns None and logs warning."""
        result = steam_source.get_server_by_id("12345")

        assert result is None
        # Warning should be logged only once
        assert steam_source._id_lookup_warning_logged is True

    def test_get_server_by_id_http_url(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Test that HTTP URLs are not treated as IP:port."""
        result = steam_source.get_server_by_id("http://example.com:2302")

        assert result is None


class TestSteamAPICacheFallback:
    """Test cache fallback logic in get_servers_paginated."""

    def test_cache_hit_via_servers_cache(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test cache hit via ServersCacheService."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_key",
            "server_cache_enabled": True,
        }.get(key, default)

        # Mock ServersCacheService
        with patch.object(steam_source, "servers_cache") as mock_servers_cache:
            mock_servers_cache.get_servers.return_value = [
                {"id": "steam_192.168.1.1_2302", "ip": "192.168.1.1", "port": 2302}
            ]

            pages = list(steam_source.get_servers_paginated())
            servers = pages[0] if pages else []

            assert len(servers) == 1
            assert servers[0]["ip"] == "192.168.1.1"
            mock_servers_cache.get_servers.assert_called_once()

    def test_cache_hit_via_regular_cache(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        """Test cache hit via regular cache service."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_key",
            "server_cache_enabled": True,
        }.get(key, default)

        # Mock regular cache service
        mock_cache_service.get_domain.return_value = [
            {"id": "steam_192.168.1.1_2302", "ip": "192.168.1.1", "port": 2302}
        ]

        pages = list(steam_source.get_servers_paginated())
        servers = pages[0] if pages else []

        assert len(servers) == 1
        assert servers[0]["ip"] == "192.168.1.1"
        mock_cache_service.get_domain.assert_called_once()

    def test_cache_fallback_on_api_failure(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        """Test cache fallback when API fetch fails."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_key",
            "server_cache_enabled": True,
        }.get(key, default)

        # Mock cache to return stale data
        mock_cache_service.get_domain.return_value = [
            {"id": "steam_192.168.1.1_2302", "ip": "192.168.1.1", "port": 2302}
        ]

        # Mock API fetch to fail
        with patch.object(steam_source, "_fetch_from_api") as mock_fetch:
            mock_fetch.side_effect = ConnectionError("API error")

            pages = list(steam_source.get_servers_paginated(force_refresh=True))
            servers = pages[0] if pages else []

            assert len(servers) == 1
            assert servers[0]["ip"] == "192.168.1.1"

    def test_stale_cache_fallback(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        """Test stale cache fallback when API fails."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_key",
            "server_cache_enabled": True,
        }.get(key, default)

        # Mock cache to return stale data
        mock_cache_service.get_domain.return_value = [
            {"id": "steam_192.168.1.1_2302", "ip": "192.168.1.1", "port": 2302}
        ]

        # Mock API fetch to fail
        with patch.object(steam_source, "_fetch_from_api") as mock_fetch:
            mock_fetch.side_effect = ConnectionError("API error")

            pages = list(steam_source.get_servers_paginated(force_refresh=True))
            servers = pages[0] if pages else []

            assert len(servers) == 1
            assert servers[0]["ip"] == "192.168.1.1"
            # Should include expired cache
            mock_cache_service.get_domain.assert_called_with(
                steam_source.cache_domain,
                steam_source.cache_key,
                include_expired=True,
            )

    def test_cache_write_after_successful_fetch(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        """Test cache write after successful API fetch."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_key",
            "server_cache_enabled": True,
            "server_cache_ttl": 3600,
        }.get(key, default)

        # Mock empty cache
        mock_cache_service.get_domain.return_value = None

        # Mock successful API fetch
        with patch.object(steam_source, "_fetch_from_api") as mock_fetch:
            mock_fetch.return_value = [
                [{"id": "steam_192.168.1.1_2302", "ip": "192.168.1.1", "port": 2302}]
            ]

            servers = list(steam_source.get_servers_paginated(force_refresh=True))

            assert len(servers) == 1
            # Cache should be written
            mock_cache_service.set_domain.assert_called_once()

    def test_no_api_key_returns_empty(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test that no API key returns empty results."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": None,
            "server_cache_enabled": False,
        }.get(key, default)

        servers = list(steam_source.get_servers_paginated())

        assert len(servers) == 0


class TestSteamAPIFetchWithFilter:
    """Test _fetch_servers_with_filter method."""

    def test_fetch_servers_with_filter_success(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test successful fetch with filter."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_key",
        }.get(key, default)

        # Mock the session response
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "response": {
                "servers": [
                    {
                        "addr": "192.168.1.1:27016",
                        "gameport": 2302,
                        "name": "Test Server",
                        "players": 10,
                        "max_players": 50,
                        "map": "chernarusplus",
                    }
                ]
            }
        }

        with (
            patch.object(steam_source._session, "get", return_value=mock_response),
            patch(
                "core.services.servers.steam_api_server_source.SteamRateLimitService"
            ),
        ):
            servers = steam_source._fetch_servers_with_filter(
                r"\map\chernarusplus", "test_key"
            )

            assert len(servers) == 1
            assert servers[0]["ip"] == "192.168.1.1"
            assert servers[0]["port"] == 2302

    def test_fetch_servers_with_filter_circuit_breaker_open(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test fetch when circuit breaker is open."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_key",
        }.get(key, default)

        # Force circuit breaker open
        for _ in range(10):
            steam_source._circuit_breaker.record_failure()

        with patch(
            "core.services.servers.steam_api_server_source.SteamRateLimitService"
        ):
            servers = steam_source._fetch_servers_with_filter(
                r"\map\chernarusplus", "test_key"
            )

            assert len(servers) == 0

    def test_fetch_servers_with_filter_request_exception(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test fetch when request fails."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_key",
        }.get(key, default)

        with patch.object(steam_source._session, "get") as mock_get:
            mock_get.side_effect = requests.exceptions.RequestException("Network error")

            with patch(
                "core.services.servers.steam_api_server_source.SteamRateLimitService"
            ):
                servers = steam_source._fetch_servers_with_filter(
                    r"\map\chernarusplus", "test_key"
                )

                assert len(servers) == 0
                # Circuit breaker should record failure
                assert steam_source._circuit_breaker.failure_count > 0

    def test_fetch_servers_with_filter_json_decode_error(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test fetch when JSON parsing fails."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_key",
        }.get(key, default)

        # Mock response with invalid JSON
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.side_effect = json.JSONDecodeError("Invalid JSON", "", 0)

        with (
            patch.object(steam_source._session, "get", return_value=mock_response),
            patch(
                "core.services.servers.steam_api_server_source.SteamRateLimitService"
            ),
        ):
            servers = steam_source._fetch_servers_with_filter(
                r"\map\chernarusplus", "test_key"
            )

            assert len(servers) == 0

    def test_fetch_servers_with_filter_invalid_server_data(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test fetch with invalid server data that gets filtered out."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_key",
        }.get(key, default)

        # Mock response with invalid server data
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "response": {
                "servers": [
                    {"addr": "", "gameport": 2302},  # Invalid: empty addr
                    {
                        "addr": "192.168.1.1:27016",
                        "gameport": 70000,
                    },  # Invalid: port > 65535
                ]
            }
        }

        with (
            patch.object(steam_source._session, "get", return_value=mock_response),
            patch(
                "core.services.servers.steam_api_server_source.SteamRateLimitService"
            ),
        ):
            servers = steam_source._fetch_servers_with_filter(
                r"\map\chernarusplus", "test_key"
            )

            # Both servers should be filtered out
            assert len(servers) == 0

    def test_fetch_servers_with_filter_circuit_breaker_success(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test that circuit breaker records success on successful fetch."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_key",
        }.get(key, default)

        # Mock successful response
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"response": {"servers": []}}

        with (
            patch.object(steam_source._session, "get", return_value=mock_response),
            patch(
                "core.services.servers.steam_api_server_source.SteamRateLimitService"
            ),
        ):
            steam_source._fetch_servers_with_filter(r"\map\chernarusplus", "test_key")

            # Circuit breaker should record success
            assert steam_source._circuit_breaker.failure_count == 0
