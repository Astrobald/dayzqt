import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any, ClassVar
from unittest.mock import MagicMock

import pytest

from core.services.map_filter_service import MapFilterService
from core.services.mod_filter_service import ModFilterService
from core.services.servers.server_filter_service import (
    CountryFilter,
    FavoritesFilter,
    MapFilter,
    ModdedFilter,
    ModFilter,
    PerspectiveFilter,
    PlayerCountFilter,
    RecentServersFilter,
    SearchTextFilter,
    ServerFilter,
    ServerFilterService,
    ServerTypeFilter,
)
from core.types.a2s_data_classes import ModStatus


class TestServerFilters:
    """Test cases for individual server filters."""

    def setup_method(self) -> None:
        """Set up test fixtures."""
        self.sample_servers = [
            {
                "name": "Test Server 1",
                "country": "US",
                "players": 20,
                "map": "Chernarus",
                "perspective": "1PP",
                "type": "Community",
                "mods": ["mod1", "mod2"],
                "ip": "192.168.1.1",
            },
            {
                "name": "Test Server 2",
                "country": "DE",
                "players": 50,
                "map": "Livonia",
                "perspective": "3PP",
                "type": "Official",
                "mods": ["mod3"],
                "ip": "192.168.1.2",
            },
            {
                "name": "EU Server",
                "country": "FR",
                "players": 10,
                "map": "Chernarus",
                "perspective": "1PP",
                "type": "Community",
                "mods": [],
                "ip": "192.168.1.3",
            },
            {
                "name": "Special Server",
                "country": "US",
                "players": 30,
                "map": "Namalsk",
                "perspective": "3PP",
                "type": "Official",
                "mods": ["mod1", "mod4"],
                "ip": "192.168.1.4",
            },
        ]

    def test_country_filter(self) -> None:
        """Test country filtering."""
        filter = CountryFilter()

        # Filter by US
        result = filter.apply(self.sample_servers, {"country": "US"})
        assert len(result) == 2
        assert all(s["country"] == "US" for s in result)

        # Filter by DE
        result = filter.apply(self.sample_servers, {"country": "DE"})
        assert len(result) == 1
        assert result[0]["name"] == "Test Server 2"

        # No country filter
        result = filter.apply(self.sample_servers, {})
        assert len(result) == 4

    def test_search_text_filter(self) -> None:
        """Test search text filtering."""
        filter = SearchTextFilter()

        # Search for "EU"
        result = filter.apply(self.sample_servers, {"search_text": "EU"})
        assert len(result) == 1
        assert result[0]["name"] == "EU Server"

        # Search for "test" (case insensitive)
        result = filter.apply(self.sample_servers, {"search_text": "test"})
        assert len(result) == 2

        # No search filter
        result = filter.apply(self.sample_servers, {})
        assert len(result) == 4

    def test_player_count_filter(self) -> None:
        """Test player count filtering."""
        filter = PlayerCountFilter()

        # Min players only
        result = filter.apply(self.sample_servers, {"min_players": 25})
        assert len(result) == 2
        assert all(s["players"] >= 25 for s in result)

        # Max players only
        result = filter.apply(self.sample_servers, {"max_players": 15})
        assert len(result) == 1
        assert result[0]["players"] == 10

        # Both min and max
        result = filter.apply(
            self.sample_servers, {"min_players": 15, "max_players": 35}
        )
        assert len(result) == 2
        assert all(15 <= s["players"] <= 35 for s in result)

        # No player filter
        result = filter.apply(self.sample_servers, {})
        assert len(result) == 4

    def test_perspective_filter(self) -> None:
        """Test perspective filtering."""
        filter = PerspectiveFilter()

        # Filter by 1PP
        result = filter.apply(self.sample_servers, {"perspective": "1PP"})
        assert len(result) == 2
        assert all(s["perspective"] == "1PP" for s in result)

        # Filter by 3PP
        result = filter.apply(self.sample_servers, {"perspective": "3PP"})
        assert len(result) == 2
        assert all(s["perspective"] == "3PP" for s in result)

        # No perspective filter
        result = filter.apply(self.sample_servers, {})
        assert len(result) == 4

    def test_server_type_filter(self) -> None:
        """Test server type filtering."""
        filter = ServerTypeFilter()

        # Filter by Community
        result = filter.apply(self.sample_servers, {"server_type": "Community"})
        assert len(result) == 2
        assert all(s["type"] == "Community" for s in result)

        # Filter by Official
        result = filter.apply(self.sample_servers, {"server_type": "Official"})
        assert len(result) == 2
        assert all(s["type"] == "Official" for s in result)

        # No type filter
        result = filter.apply(self.sample_servers, {})
        assert len(result) == 4

    def test_map_filter_simple(self) -> None:
        """Test map filtering without service."""
        filter = MapFilter()

        # Filter by Chernarus
        result = filter.apply(self.sample_servers, {"map": "Chernarus"})
        assert len(result) == 2
        assert all("chernarus" in s["map"].lower() for s in result)

        # Filter by non-existent map
        result = filter.apply(self.sample_servers, {"map": "NonExistent"})
        assert len(result) == 0

        # No map filter
        result = filter.apply(self.sample_servers, {})
        assert len(result) == 4

    def test_map_filter_excludes_dev_maps_with_service(self) -> None:
        """Servers on excluded maps never match through the service path."""
        filter = MapFilter(map_filter_service=MapFilterService())
        servers = [
            {"name": "Dev Server", "map": "development", "players": 1},
            {"name": "Real Server", "map": "Chernarus", "players": 1},
        ]
        result = filter.apply(servers, {"map": "Development"})
        assert result == []

    def test_mod_filter_simple(self) -> None:
        """Test mod filtering without service."""
        filter = ModFilter()

        # Filter by mod1
        result = filter.apply(self.sample_servers, {"mod_filter": "mod1"})
        assert len(result) == 2
        assert all(any("mod1" in str(mod).lower() for mod in s["mods"]) for s in result)

        # Filter by mod3
        result = filter.apply(self.sample_servers, {"mod_filter": "mod3"})
        assert len(result) == 1
        assert result[0]["name"] == "Test Server 2"

        # Filter by non-existent mod
        result = filter.apply(self.sample_servers, {"mod_filter": "nonexistent"})
        assert len(result) == 0

        # No mod filter
        result = filter.apply(self.sample_servers, {})
        assert len(result) == 4

    def test_mod_filter_by_mod_names(self) -> None:
        """Mods filter should also match against resolved mod names (e.g. DZSA)."""
        filter = ModFilter()

        servers = [
            {
                "name": "Paragon Server",
                "mods": ["1559212036"],
                "mod_names": ["Paragon"],
            },
            {
                "name": "Other Server",
                "mods": ["999"],
                "mod_names": ["Some Other Mod"],
            },
        ]

        # Match by resolved mod name (case-insensitive substring)
        result = filter.apply(servers, {"mod_filter": "paragon"})
        assert len(result) == 1
        assert result[0]["name"] == "Paragon Server"

        # No mod filter keeps everything
        result = filter.apply(servers, {})
        assert len(result) == 2

    def test_mod_filter_via_service_uses_mod_names(self) -> None:
        """The service path also matches resolved mod names."""
        servers = [
            {
                "name": "Paragon Server",
                "mods": ["1559212036"],
                "mod_names": ["Paragon"],
            },
            {
                "name": "Other Server",
                "mods": ["999"],
                "mod_names": ["Some Other Mod"],
            },
        ]
        result = ModFilterService.filter_servers_by_mod(servers, "Paragon")
        assert len(result) == 1
        assert result[0]["name"] == "Paragon Server"

    def test_favorites_filter_simple(self) -> None:
        """Test favorites filtering without service."""
        filter = FavoritesFilter()

        # Add favorite flag to some servers
        servers_with_favorites = self.sample_servers.copy()
        servers_with_favorites[0]["favorite"] = True
        servers_with_favorites[2]["favorite"] = True

        # Filter favorites only
        result = filter.apply(servers_with_favorites, {"favorites_only": True})
        assert len(result) == 2
        assert all(s.get("favorite", False) for s in result)

        # No favorites filter
        result = filter.apply(servers_with_favorites, {})
        assert len(result) == 4

    def test_recent_filter_by_id_and_ip_port(self) -> None:
        """Recent filter matches provider id, else canonical ip:port."""
        filter = RecentServersFilter()
        servers: list[dict[str, Any]] = [
            {"id": "dzsa_1", "name": "A"},
            {"ip": "1.2.3.4", "port": 2302, "name": "B"},
            {"id": "dzsa_3", "name": "C"},
        ]
        result = filter.apply(
            servers, {"recent_only": True, "recent_ids": ["dzsa_3", "1.2.3.4:2302"]}
        )
        assert [s["name"] for s in result] == ["B", "C"]

        # Disabled or absent: pass-through.
        assert len(filter.apply(servers, {})) == 3
        assert len(filter.apply(servers, {"recent_only": False})) == 3
        # Enabled with no recents recorded: empty result.
        assert filter.apply(servers, {"recent_only": True, "recent_ids": []}) == []

    def test_recent_filter_matches_across_id_forms(self) -> None:
        """Recorded ip:port matches a server later listed with a provider id."""
        filter = RecentServersFilter()
        servers: list[dict[str, Any]] = [
            {"id": "dzsa_9", "ip": "9.9.9.9", "port": 2302, "name": "Cross"},
            {"id": "dzsa_8", "ip": "8.8.8.8", "port": 2302, "name": "Other"},
        ]
        result = filter.apply(
            servers, {"recent_only": True, "recent_ids": ["9.9.9.9:2302"]}
        )
        assert [s["name"] for s in result] == ["Cross"]

    def test_modded_filter_hidden_excludes_only_modded(self) -> None:
        """Test 'Hide Modded Servers': only confirmed-modded servers are hidden.

        Vanilla, unknown, and not-yet-queried servers are kept so the list
        does not flicker while mod status probes run.
        """
        filter = ModdedFilter()
        servers: list[dict[str, Any]] = [
            {"name": "Vanilla 1", "mod_status": ModStatus.VANILLA.name},
            {"name": "Modded 1", "mod_status": ModStatus.MODDED.name},
            {"name": "Unknown 1", "mod_status": ModStatus.UNKNOWN.name},
            {"name": "Unprobed 1", "mod_status": None},
        ]

        # Disabled: nothing is filtered out.
        result = filter.apply(servers, {"hide_modded": False})
        assert len(result) == 4

        # Enabled: only the confirmed-modded server is excluded.
        result = filter.apply(servers, {"hide_modded": True})
        assert [s["name"] for s in result] == [
            "Vanilla 1",
            "Unknown 1",
            "Unprobed 1",
        ]

    def test_modded_filter_is_modded_key(self) -> None:
        """Test 'is_modded' selects confirmed-modded or non-modded servers."""
        filter = ModdedFilter()
        servers: list[dict[str, Any]] = [
            {"name": "Vanilla 1", "mod_status": ModStatus.VANILLA.name},
            {"name": "Modded 1", "mod_status": ModStatus.MODDED.name},
            {"name": "Unknown 1", "mod_status": ModStatus.UNKNOWN.name},
            {"name": "Unprobed 1", "mod_status": None},
        ]

        result = filter.apply(servers, {"is_modded": True})
        assert [s["name"] for s in result] == ["Modded 1"]

        result = filter.apply(servers, {"is_modded": False})
        assert [s["name"] for s in result] == [
            "Vanilla 1",
            "Unknown 1",
            "Unprobed 1",
        ]


class TestServerFilterService:
    """Test cases for ServerFilterService."""

    def setup_method(self) -> None:
        """Set up test fixtures."""
        self.sample_servers = [
            {
                "name": "Test Server 1",
                "country": "US",
                "players": 20,
                "map": "Chernarus",
                "perspective": "1PP",
                "type": "Community",
                "mods": ["mod1", "mod2"],
                "ip": "192.168.1.1",
            },
            {
                "name": "Test Server 2",
                "country": "DE",
                "players": 50,
                "map": "Livonia",
                "perspective": "3PP",
                "type": "Official",
                "mods": ["mod3"],
                "ip": "192.168.1.2",
            },
            {
                "name": "EU Server",
                "country": "FR",
                "players": 10,
                "map": "Chernarus",
                "perspective": "1PP",
                "type": "Community",
                "mods": [],
                "ip": "192.168.1.3",
            },
            {
                "name": "Special Server",
                "country": "US",
                "players": 30,
                "map": "Namalsk",
                "perspective": "3PP",
                "type": "Official",
                "mods": ["mod1", "mod4"],
                "ip": "192.168.1.4",
            },
        ]

        self.filter_service = ServerFilterService()

    def test_unhashable_keywords_does_not_crash(self) -> None:
        """A non-hashable field value (e.g. list keywords) must not crash."""
        servers = [
            {
                "id": "1",
                "name": "Alpha",
                "ip": "1.2.3.4",
                "port": 27015,
                "keywords": ["a", "b"],
            }
        ]

        result = self.filter_service.filter_servers(servers, {"search_text": "a"})

        assert isinstance(result, list)

    def test_multiple_filters_combined(self) -> None:
        """Test multiple filters applied together."""
        filters = {"country": "US", "min_players": 25, "perspective": "3PP"}

        result = self.filter_service.filter_servers(self.sample_servers, filters)

        # Should only match "Special Server"
        assert len(result) == 1
        assert result[0]["name"] == "Special Server"

    def test_empty_server_list(self) -> None:
        """Test filtering empty server list."""
        result: list[dict[str, Any]] = self.filter_service.filter_servers(
            [], {"country": "US"}
        )
        assert result == []

    def test_empty_filters(self) -> None:
        """Test with no filters applied."""
        result = self.filter_service.filter_servers(self.sample_servers, {})
        assert len(result) == 4

    def test_filter_stats(self) -> None:
        """Test filter statistics."""
        filters = {"country": "US"}

        stats = self.filter_service.get_filter_stats(self.sample_servers, filters)

        assert stats["original_count"] == 4
        assert stats["filtered_count"] == 2
        assert stats["filtered_out"] == 2

    def test_with_mock_services(self) -> None:
        """Test filter service with mock services."""
        mock_map_service = MagicMock()
        mock_map_service.normalize_map_name.return_value = "TestMap"

        mock_mod_service = MagicMock()
        mock_mod_service.filter_servers_by_mod.return_value = [
            s for s in self.sample_servers if "mod1" in str(s["mods"])
        ]

        mock_favorites_service = MagicMock()
        mock_favorites_service.is_favorite.return_value = True

        service_with_mocks = ServerFilterService(
            map_filter_service=mock_map_service,
            mod_filter_service=mock_mod_service,
            favorites_service=mock_favorites_service,
        )

        result = service_with_mocks.filter_servers(
            self.sample_servers,
            {"map": "TestMap", "mod_filter": "test_mod", "favorites_only": True},
        )

        # Verify services were called

        # Verify services were called
        mock_map_service.normalize_map_name.assert_called()
        mock_mod_service.filter_servers_by_mod.assert_called()
        mock_favorites_service.is_favorite.assert_called()
        """Test error handling in filtering."""

        # Create a filter that will raise an exception
        class BrokenFilter(ServerFilter):
            def apply(
                self, servers: list[dict[str, Any]], filters: dict[str, Any]
            ) -> list[dict[str, Any]]:
                raise RuntimeError("Test error")

        # Replace first filter in chain with broken one
        self.filter_service.filter_chain = BrokenFilter()

        # Should handle error gracefully
        result = self.filter_service.filter_servers(
            self.sample_servers, {"country": "US"}
        )

        # Should return original list on error
        assert len(result) == 4

    def test_player_count_filter_with_none_players(self) -> None:
        """Servers with players=None must not crash the player count filter."""
        servers: list[dict[str, Any]] = [
            {"id": "1", "name": "No info", "players": None},
            {"id": "2", "name": "Full", "players": 50},
        ]

        result = self.filter_service.filter_servers(servers, {"min_players": 10})

        assert [s["name"] for s in result] == ["Full"]

    def test_cache_invalidated_on_filtered_field_mutation(self) -> None:
        """Mutating a field read by the active filter busts the cache."""
        servers: list[dict[str, Any]] = [
            {"id": "1", "name": "A", "country": "FR"},
            {"id": "2", "name": "B", "country": "US"},
        ]
        filters = {"country": "US"}

        first = self.filter_service.filter_servers(servers, filters)
        assert [s["name"] for s in first] == ["B"]

        # Geolocation resolves server A to the US: it must appear without
        # waiting for a filter change or refresh.
        servers[0]["country"] = "US"
        second = self.filter_service.filter_servers(servers, filters)
        assert [s["name"] for s in second] == ["A", "B"]

    def test_cache_kept_on_unrelated_field_mutation(self) -> None:
        """Mutating a field not read by active filters keeps the cache."""
        servers: list[dict[str, Any]] = [
            {"id": "1", "name": "A", "country": "US", "players": 10}
        ]
        filters = {"country": "US"}

        self.filter_service.filter_servers(servers, filters)
        assert len(self.filter_service._filter_cache) == 1

        servers[0]["players"] = 99  # not read by the country filter
        self.filter_service.filter_servers(servers, filters)
        assert len(self.filter_service._filter_cache) == 1  # same cache key

    def test_cache_invalidated_on_mod_status_mutation(self) -> None:
        """hide_modded must see mod_status updates from mod queries."""
        servers: list[dict[str, Any]] = [
            {"id": "1", "name": "A", "mod_status": "MODDED"}
        ]
        filters = {"hide_modded": True}

        first = self.filter_service.filter_servers(servers, filters)
        assert first == []

        servers[0]["mod_status"] = "VANILLA"
        second = self.filter_service.filter_servers(servers, filters)
        assert len(second) == 1

    def test_sqlite_path_intersects_input_preserving_objects(self) -> None:
        """The SQLite path only contributes matching ids: input order,
        object identity and runtime fields are preserved, and servers
        absent from the cache result are dropped."""
        servers = [
            {"id": "1", "name": "S1", "api_rank": 1},
            {"id": "2", "name": "S2", "api_rank": 2},
            {"id": "3", "name": "S3", "api_rank": 3},
        ]
        cache_service = MagicMock()
        # Cache matches ids 3 and 1, in cache order — the input order
        # (1 before 3) must win.
        cache_service.filter_servers_sql.return_value = [
            {"id": "3"},
            {"id": "1"},
        ]

        result = self.filter_service.filter_servers(
            servers, {}, cache_service=cache_service, cache_key="k"
        )

        assert result == [servers[0], servers[2]]
        assert result[0] is servers[0]
        assert result[0]["api_rank"] == 1

    def test_sqlite_path_empty_match_returns_empty(self) -> None:
        """A cache result with no matching ids filters everything out."""
        servers = [{"id": "1", "name": "S1"}]
        cache_service = MagicMock()
        cache_service.filter_servers_sql.return_value = []

        result = self.filter_service.filter_servers(
            servers, {}, cache_service=cache_service, cache_key="k"
        )

        assert result == []

    def test_sqlite_path_keeps_from_favorites_outside_cache(self) -> None:
        """Injected favorites are not cache members and must survive."""
        servers: list[dict[str, Any]] = [
            {"id": "1", "name": "S1"},
            {"id": "fav", "name": "Fav", "_from_favorites": True},
        ]
        cache_service = MagicMock()
        cache_service.filter_servers_sql.return_value = [{"id": "1"}]

        result = self.filter_service.filter_servers(
            servers, {}, cache_service=cache_service, cache_key="k"
        )

        assert result == servers

    def test_sqlite_path_suspicious_reduction_falls_back(self) -> None:
        """Near-total SQL reduction with no active filters is ignored."""
        servers = [{"id": str(i), "name": f"S{i}"} for i in range(25)]
        cache_service = MagicMock()
        cache_service.filter_servers_sql.return_value = [{"id": "1"}]

        result = self.filter_service.filter_servers(
            servers, {}, cache_service=cache_service, cache_key="k"
        )

        assert result == servers

    def test_sqlite_path_error_falls_back_to_in_memory(self) -> None:
        """A SQLite pre-filter error leaves the in-memory chain in charge."""
        servers = [{"id": "1", "name": "S1"}]
        cache_service = MagicMock()
        cache_service.filter_servers_sql.side_effect = sqlite3.OperationalError(
            "locked"
        )

        result = self.filter_service.filter_servers(
            servers, {}, cache_service=cache_service, cache_key="k"
        )

        assert result == servers

    def test_sqlite_path_unexpected_error_propagates(self) -> None:
        """Errors outside the expected SQLite/IO set are not swallowed."""
        servers = [{"id": "1", "name": "S1"}]
        cache_service = MagicMock()
        cache_service.filter_servers_sql.side_effect = LookupError("bug")

        with pytest.raises(LookupError):
            self.filter_service.filter_servers(
                servers, {}, cache_service=cache_service, cache_key="k"
            )


class TestFilterChain:
    """Test cases for filter chain functionality."""

    def test_chain_of_responsibility(self) -> None:
        """Test that filters are chained correctly."""
        # Create custom filters
        filter1 = CountryFilter()
        filter2 = SearchTextFilter(filter1)

        servers = [
            {"name": "US Server", "country": "US"},
            {"name": "DE Server", "country": "DE"},
        ]

        # Apply chain
        result = filter2.filter(servers, {"country": "US", "search_text": "US"})

        # Should apply both filters
        assert len(result) == 1
        assert result[0]["name"] == "US Server"

    def test_filter_order(self) -> None:
        """Test that filter order matters."""
        # Test different order of same filters
        country_first = CountryFilter(SearchTextFilter())
        search_first = SearchTextFilter(CountryFilter())

        servers = [
            {"name": "US Server", "country": "US"},
            {"name": "DE Server", "country": "DE"},
        ]

        # Apply with country first
        result1 = country_first.filter(
            servers, {"country": "US", "search_text": "Server"}
        )

        # Apply with search first
        result2 = search_first.filter(
            servers, {"country": "US", "search_text": "Server"}
        )

        # Results should be the same for this case
        assert len(result1) == len(result2) == 1
        assert result1[0]["name"] == result2[0]["name"] == "US Server"


class TestFormatActiveFilters:
    """Tests for ServerFilterService._format_active_filters."""

    def test_only_active_filters_with_values(self) -> None:
        """Empty/default values and service objects are skipped."""
        result = ServerFilterService._format_active_filters(
            {
                "search_text": "",
                "country": "France",
                "map": "Badlands",
                "map_filter_service": object(),
                "hide_modded": True,
                "min_players": 0,
                "max_players": 100,
                "favorites_only": False,
            }
        )
        assert result == [
            "country='France'",
            "map='Badlands'",
            "hide_modded=True",
            "max_players=100",
        ]

    def test_internal_keys_shown_as_counts(self) -> None:
        """favorite_ids/favorite_servers log their element count."""
        result = ServerFilterService._format_active_filters(
            {"favorite_ids": ["a", "b"], "favorite_servers": [{"id": "1"}]}
        )
        assert result == ["favorite_ids=2", "favorite_servers=1"]

    def test_long_values_are_truncated(self) -> None:
        """Values longer than 60 chars are truncated."""
        result = ServerFilterService._format_active_filters({"search_text": "x" * 100})
        assert len(result) == 1
        assert result[0].startswith("search_text='")
        assert "..." in result[0]

    def test_empty_filters_returns_empty(self) -> None:
        """No active filter produces an empty list."""
        assert ServerFilterService._format_active_filters({}) == []
        assert (
            ServerFilterService._format_active_filters(
                {"country": "", "hide_modded": False}
            )
            == []
        )


class TestSqlPythonParity:
    """The SQLite pre-filter must never exclude a Python-chain match.

    ``filter_servers`` may narrow the working set through
    ``ServersReadService.filter_servers_sql``; the full filter chain then
    runs on the intersection. These tests seed a real cache and assert the
    final IDs are identical with and without the SQL path, for every
    combination of criteria — including the ``0``/"Any" sentinels the
    filters widget always emits.
    """

    SERVERS: ClassVar[list[dict[str, Any]]] = [
        {
            "id": f"s{i}",
            "name": f"Alpha Server {i}",
            "ip": f"10.0.0.{i}",
            "port": 2302,
            "players": i * 3,
            "map": "Chernarus" if i % 2 else "Livonia",
            "type": "Community" if i % 3 else "Official",
            "perspective": "1PP" if i % 2 else "3PP",
            "country": "FR" if i % 4 == 0 else ("US" if i % 4 == 1 else "DE"),
            "keywords": "mod" if i % 5 == 0 else "",
            "mod_status": "MODDED" if i % 7 == 0 else "VANILLA",
        }
        for i in range(1, 41)
    ]
    # One server exposed only via ``server_type`` (no ``type`` key): the
    # SQL ``type or server_type`` fallback must stay a superset of the
    # Python ``s.get("type")`` read.
    SERVERS.append(
        {
            "id": "s_st_only",
            "name": "Legacy Type Server",
            "ip": "10.9.9.9",
            "port": 2302,
            "players": 7,
            "server_type": "Community",
            "perspective": "1PP",
            "country": "FR",
            "mod_status": "VANILLA",
        }
    )

    FILTER_CASES: ClassVar[list[dict[str, Any]]] = [
        {},
        {"min_players": 0, "max_players": 0},
        {"min_players": 10},
        {"max_players": 30},
        {"min_players": 10, "max_players": 30},
        {"search_text": "alpha"},
        {"search_text": "CHERNARUS"},
        # Keys the SQL layer accepts but no chain filter reads must not
        # narrow the working set (they are filtered out before the call).
        {"search": "alpha"},
        {"type": "Community"},
        {"search": "alpha", "search_text": "server"},
        {"country": "FR"},
        {"country": "JP"},
        {"server_type": "Community"},
        {"server_type": "Official"},
        {"perspective": "1PP"},
        {"perspective": "3PP"},
        {"hide_modded": True},
        {
            "search_text": "server",
            "min_players": 5,
            "max_players": 60,
            "country": "US",
            "perspective": "3PP",
        },
    ]

    @pytest.fixture
    def cache_service(self, tmp_path: Path) -> Iterator[tuple[Any, Any]]:
        from unittest.mock import patch

        from core.services.cache.servers_read_service import ServersReadService
        from core.services.cache.servers_write_service import ServersWriteService

        with (
            patch.object(ServersReadService, "_start_periodic_cleanup"),
            patch.object(ServersWriteService, "_start_periodic_cleanup"),
        ):
            writer = ServersWriteService(tmp_path)
            reader = ServersReadService(tmp_path)
        writer.set_servers("k", list(self.SERVERS))
        yield reader, writer
        writer.shutdown()
        reader.shutdown()

    @pytest.mark.parametrize("filters", FILTER_CASES)
    def test_sql_path_matches_python_path(
        self, cache_service: tuple[Any, Any], filters: dict[str, Any]
    ) -> None:
        reader, _writer = cache_service
        items = list(self.SERVERS)

        plain = ServerFilterService().filter_servers(items, dict(filters))
        via_sql = ServerFilterService().filter_servers(
            items, dict(filters), cache_service=reader, cache_key="k"
        )

        assert [s["id"] for s in via_sql] == [s["id"] for s in plain]


class TestSqlPrefilterPerformance:
    """Performance guard for the SQLite pre-filter path."""

    def test_sql_path_within_budget(self, tmp_path: Path) -> None:
        """12k-server catalogue: SQL pre-filter + chain stays under 1s.

        The documented target is ~100 ms for the SQL path on this size;
        the bound is deliberately loose to stay stable on slow CI while
        still catching order-of-magnitude regressions.
        """
        import statistics
        import time
        from unittest.mock import patch

        from core.services.cache.servers_read_service import ServersReadService
        from core.services.cache.servers_write_service import ServersWriteService

        servers = [
            {
                "id": f"perf_{i}",
                "name": f"Perf Server {i}",
                "ip": f"10.{i // 65536}.{(i // 256) % 256}.{i % 256}",
                "port": 2302,
                "players": i % 60,
                "map": "Chernarus",
                "type": "Community" if i % 2 else "Official",
                "perspective": "1PP",
                "country": "FR" if i % 3 == 0 else "DE",
                "keywords": "",
                "mod_status": "VANILLA",
            }
            for i in range(12000)
        ]
        filters = {
            "search_text": "server",
            "country": "FR",
            "min_players": 0,
            "max_players": 0,
        }

        with (
            patch.object(ServersReadService, "_start_periodic_cleanup"),
            patch.object(ServersWriteService, "_start_periodic_cleanup"),
        ):
            writer = ServersWriteService(tmp_path)
            reader = ServersReadService(tmp_path)
        try:
            writer.set_servers("k", servers)
            service = ServerFilterService()
            timings = []
            result: list[Any] = []
            for _ in range(3):
                start = time.perf_counter()
                result = service.filter_servers(
                    list(servers),
                    dict(filters),
                    cache_service=reader,
                    cache_key="k",
                )
                timings.append(time.perf_counter() - start)
            assert len(result) > 0
            assert statistics.median(timings) < 1.0
        finally:
            writer.shutdown()
            reader.shutdown()


class TestServerFilterServiceInvalidFilterTypes:
    """Filters with wrong value types are dropped instead of crashing."""

    def setup_method(self) -> None:
        """Set up test fixtures."""
        self.filter_service = ServerFilterService()
        self.sample_servers: list[dict[str, Any]] = [
            {"name": "US 1", "country": "US", "players": 20},
            {"name": "DE 1", "country": "DE", "players": 50},
            {"name": "FR 1", "country": "FR", "players": 10},
        ]

    def test_non_string_country_is_ignored(self) -> None:
        """A numeric country filter is dropped; every server is kept."""
        result = self.filter_service.filter_servers(
            self.sample_servers, {"country": 123}
        )
        assert len(result) == 3

    @pytest.mark.parametrize("bad_value", ["high", {"min": 1}, [1]])
    def test_non_numeric_min_players_is_ignored(self, bad_value: Any) -> None:
        """A non-numeric min_players filter is dropped."""
        result = self.filter_service.filter_servers(
            self.sample_servers, {"min_players": bad_value}
        )
        assert len(result) == 3

    def test_non_numeric_max_players_is_ignored(self) -> None:
        """A non-numeric max_players filter is dropped."""
        result = self.filter_service.filter_servers(
            self.sample_servers, {"max_players": "many"}
        )
        assert len(result) == 3

    def test_invalid_type_does_not_disable_valid_filters(self) -> None:
        """A valid country filter still applies when another is invalid."""
        result = self.filter_service.filter_servers(
            self.sample_servers, {"country": "US", "min_players": "high"}
        )
        assert [s["name"] for s in result] == ["US 1"]
