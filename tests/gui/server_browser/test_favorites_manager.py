"""Tests for FavoritesManager component.

Tests cover the component at gui/server_browser/components/favorites_manager.py.
"""

# pylint: disable=W0621,C0302,W0613
# W0621: pytest fixtures redefining outer names is standard pattern
# C0302: test files routinely exceed 1000 lines
# W0613: pytest fixtures as unused args is standard signature pattern

from __future__ import annotations

import asyncio
import time
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FuturesTimeoutError
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtCore import Qt

from gui.server_browser.components.favorites_manager import FavoritesManager


@pytest.fixture
def sample_servers() -> list[dict[str, Any]]:
    """Create sample server list for testing."""
    return [
        {"id": "server1", "ip": "1.1.1.1", "port": 2302, "name": "Server 1"},
        {"id": "server2", "ip": "2.2.2.2", "port": 2303, "name": "Server 2"},
        {"id": "server3", "ip": "3.3.3.3", "port": 2304, "name": "Server 3"},
    ]


@pytest.fixture
def mock_controller() -> MagicMock:
    """Create a mock controller for testing."""
    controller = MagicMock()
    controller._all_servers = []
    controller._favorites_bulk_update = False
    controller._mod_list_api_service = MagicMock()
    controller.server_source = MagicMock()
    controller.preferences_controller = MagicMock()
    controller.preferences_controller.get.return_value = "steam_api"
    return controller


@pytest.fixture
def favorites_manager(mock_controller: MagicMock) -> FavoritesManager:
    """Create a FavoritesManager instance for testing."""
    return FavoritesManager(mock_controller)


class TestExtractServerIds:
    """Tests for _extract_server_ids helper method."""

    def test_extracts_top_level_id(self, favorites_manager: FavoritesManager) -> None:
        """Should extract top-level id field."""
        server = {"id": "server123", "ip": "1.2.3.4", "port": 2302}
        ids = favorites_manager._extract_server_ids(server)
        assert "server123" in ids

    def test_extracts_battlemetrics_id(
        self, favorites_manager: FavoritesManager
    ) -> None:
        """Should extract battlemetrics_id field."""
        server = {"battlemetrics_id": "bm123", "ip": "1.2.3.4", "port": 2302}
        ids = favorites_manager._extract_server_ids(server)
        assert "bm123" in ids

    def test_extracts_steam_id(self, favorites_manager: FavoritesManager) -> None:
        """Should extract steam_id field."""
        server = {"steam_id": "steam123", "ip": "1.2.3.4", "port": 2302}
        ids = favorites_manager._extract_server_ids(server)
        assert "steam123" in ids

    def test_extracts_nested_steam_id(
        self, favorites_manager: FavoritesManager
    ) -> None:
        """Should extract nested steamId from details."""
        server = {
            "details": {"steamId": "nested123"},
            "ip": "1.2.3.4",
            "port": 2302,
        }
        ids = favorites_manager._extract_server_ids(server)
        assert "nested123" in ids

    def test_extracts_multiple_ids(self, favorites_manager: FavoritesManager) -> None:
        """Should extract all available IDs."""
        server = {
            "id": "id1",
            "battlemetrics_id": "id2",
            "steam_id": "id3",
            "details": {"steamId": "id4", "id": "id5"},
        }
        ids = favorites_manager._extract_server_ids(server)
        assert ids == {"id1", "id2", "id3", "id4", "id5"}

    def test_handles_missing_fields(self, favorites_manager: FavoritesManager) -> None:
        """Should return empty set when no IDs present."""
        server: dict[str, Any] = {"ip": "1.2.3.4", "port": 2302}
        ids = favorites_manager._extract_server_ids(server)
        assert ids == set()

    def test_handles_numeric_ids(self, favorites_manager: FavoritesManager) -> None:
        """Should convert numeric IDs to strings."""
        server = {"id": 12345, "details": {"steamId": 67890}}
        ids = favorites_manager._extract_server_ids(server)
        assert "12345" in ids
        assert "67890" in ids


class TestServerIndex:
    """Tests for server index functionality."""

    def test_build_server_index_by_id(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should index servers by top-level id."""
        mock_controller._all_servers = [
            {"id": "server1", "ip": "1.1.1.1", "port": 2302},
            {"id": "server2", "ip": "2.2.2.2", "port": 2303},
        ]
        index = favorites_manager._build_server_index()
        assert "server1" in index
        assert "server2" in index

    def test_build_server_index_by_ip_port(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should index servers by IP:port combination."""
        mock_controller._all_servers = [
            {"id": "s1", "ip": "1.1.1.1", "port": 2302},
            {"id": "s2", "ip": "2.2.2.2", "port": 2303},
        ]
        index = favorites_manager._build_server_index()
        assert "1.1.1.1:2302" in index
        assert "2.2.2.2:2303" in index

    def test_build_server_index_by_steam_id(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should index servers by nested steamId."""
        mock_controller._all_servers = [
            {
                "id": "s1",
                "ip": "1.1.1.1",
                "port": 2302,
                "details": {"steamId": "steam1"},
            },
        ]
        index = favorites_manager._build_server_index()
        assert "steam1" in index

    def test_get_server_index_caches(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should cache the index after first build."""
        mock_controller._all_servers = [{"id": "s1", "ip": "1.1.1.1", "port": 2302}]
        index1 = favorites_manager._get_server_index()
        index2 = favorites_manager._get_server_index()
        assert index1 is index2

    def test_invalidate_server_index(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should invalidate cache and force rebuild."""
        mock_controller._all_servers = [{"id": "s1", "ip": "1.1.1.1", "port": 2302}]
        index1 = favorites_manager._get_server_index()
        favorites_manager.invalidate_server_index()
        index2 = favorites_manager._get_server_index()
        assert index1 is not index2

    def test_find_server_in_memory_by_id(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should find server by id."""
        server = {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        mock_controller._all_servers = [server]
        result = favorites_manager._find_server_in_memory("server1")
        assert result == server

    def test_find_server_in_memory_by_ip_port(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should find server by IP:port."""
        server = {"id": "s1", "ip": "1.1.1.1", "port": 2302}
        mock_controller._all_servers = [server]
        result = favorites_manager._find_server_in_memory("1.1.1.1:2302")
        assert result == server

    def test_find_server_in_memory_not_found(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should return None when server not found."""
        mock_controller._all_servers = [{"id": "s1", "ip": "1.1.1.1", "port": 2302}]
        result = favorites_manager._find_server_in_memory("nonexistent")
        assert result is None


class TestModCache:
    """Tests for mod query cache functionality."""

    def test_get_cached_mod_ids_miss(self, favorites_manager: FavoritesManager) -> None:
        """Should return None on cache miss."""
        result = favorites_manager._get_cached_mod_ids("1.1.1.1", 2302)
        assert result is None

    def test_set_and_get_cached_mod_ids(
        self, favorites_manager: FavoritesManager
    ) -> None:
        """Should store and retrieve mod IDs from cache."""
        mod_ids = ["mod1", "mod2", "mod3"]
        favorites_manager._set_cached_mod_ids("1.1.1.1", 2302, mod_ids)
        result = favorites_manager._get_cached_mod_ids("1.1.1.1", 2302)
        assert result == mod_ids

    def test_set_cached_mod_ids_none(self, favorites_manager: FavoritesManager) -> None:
        """Should not cache None values."""
        favorites_manager._set_cached_mod_ids("1.1.1.1", 2302, None)
        result = favorites_manager._get_cached_mod_ids("1.1.1.1", 2302)
        assert result is None

    def test_set_cached_mod_ids_empty_list_not_cached(
        self, favorites_manager: FavoritesManager
    ) -> None:
        """An empty mod list (vanilla server) must not be cached.

        Caching ``[]`` would serve a stale "no mods" verdict for the whole
        TTL if the server later adds mods.
        """
        favorites_manager._set_cached_mod_ids("1.1.1.1", 2302, [])
        result = favorites_manager._get_cached_mod_ids("1.1.1.1", 2302)
        assert result is None

    def test_cache_expiration(self, favorites_manager: FavoritesManager) -> None:
        """Should expire cache after TTL."""
        mod_ids = ["mod1", "mod2"]
        favorites_manager._set_cached_mod_ids("1.1.1.1", 2302, mod_ids)

        # Manually expire the cache by setting timestamp to past
        cache_key = ("1.1.1.1", 2302)
        favorites_manager._mod_query_cache[cache_key]["timestamp"] = (
            time.time() - favorites_manager.MOD_CACHE_TTL_SECONDS - 1
        )

        result = favorites_manager._get_cached_mod_ids("1.1.1.1", 2302)
        assert result is None


class TestVerifyServerConsistency:
    """Tests for _verify_server_consistency method."""

    def test_consistent_data(self, favorites_manager: FavoritesManager) -> None:
        """Should return True when data is consistent."""
        fav_server = {"ip": "1.1.1.1", "port": 2302}
        fresh_data = {"ip": "1.1.1.1", "port": 2302, "name": "Server"}
        result = favorites_manager._verify_server_consistency(
            fav_server, fresh_data, "1.1.1.1:2302"
        )
        assert result is True

    def test_inconsistent_ip(self, favorites_manager: FavoritesManager) -> None:
        """Should return False when IP doesn't match."""
        fav_server = {"ip": "1.1.1.1", "port": 2302}
        fresh_data = {"ip": "2.2.2.2", "port": 2302, "name": "Server"}
        result = favorites_manager._verify_server_consistency(
            fav_server, fresh_data, "1.1.1.1:2302"
        )
        assert result is False

    def test_inconsistent_port(self, favorites_manager: FavoritesManager) -> None:
        """Should return False when port doesn't match."""
        fav_server = {"ip": "1.1.1.1", "port": 2302}
        fresh_data = {"ip": "1.1.1.1", "port": 2303, "name": "Server"}
        result = favorites_manager._verify_server_consistency(
            fav_server, fresh_data, "1.1.1.1:2302"
        )
        assert result is False

    def test_missing_ip_in_fav(self, favorites_manager: FavoritesManager) -> None:
        """Should return True when fav_server has no IP."""
        fav_server = {"port": 2302}
        fresh_data = {"ip": "1.1.1.1", "port": 2302}
        result = favorites_manager._verify_server_consistency(
            fav_server, fresh_data, "server1"
        )
        assert result is True

    def test_port_as_string(self, favorites_manager: FavoritesManager) -> None:
        """Should handle port as string comparison."""
        fav_server = {"ip": "1.1.1.1", "port": 2302}
        fresh_data = {"ip": "1.1.1.1", "port": "2302"}
        result = favorites_manager._verify_server_consistency(
            fav_server, fresh_data, "1.1.1.1:2302"
        )
        assert result is True


class TestQueryModIdsWithCache:
    """Tests for _query_mod_ids with cache integration."""

    def test_cache_hit_returns_cached(
        self, favorites_manager: FavoritesManager
    ) -> None:
        """Should return cached mod IDs on cache hit."""
        cached_mods = ["cached_mod1", "cached_mod2"]
        favorites_manager._set_cached_mod_ids("1.1.1.1", 2302, cached_mods)

        result = favorites_manager._query_mod_ids("1.1.1.1", 2302)

        assert result == cached_mods

    def test_cache_miss_queries_source(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should query source on cache miss."""
        mock_controller._mod_list_api_service.query_steam.return_value = [
            "mod1",
            "mod2",
        ]

        result = favorites_manager._query_mod_ids("1.1.1.1", 2302)

        assert result == ["mod1", "mod2"]
        mock_controller._mod_list_api_service.query_steam.assert_called_once()

    def test_cache_miss_stores_result(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should store result in cache after query."""
        mock_controller._mod_list_api_service.query_steam.return_value = [
            "mod1",
            "mod2",
        ]

        favorites_manager._query_mod_ids("1.1.1.1", 2302)

        cached = favorites_manager._get_cached_mod_ids("1.1.1.1", 2302)
        assert cached == ["mod1", "mod2"]

    def test_dzsa_source(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should query DZSA source when configured."""
        mock_controller.preferences_controller.get.return_value = "dayz_sa_launcher"
        mock_controller._mod_list_api_service.query_dzsa.return_value = ["dzsa_mod1"]

        result = favorites_manager._query_mod_ids("1.1.1.1", 2302)

        assert result == ["dzsa_mod1"]
        mock_controller._mod_list_api_service.query_dzsa.assert_called_once()

    def test_battlemetrics_source(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should query BattleMetrics source when configured."""
        mock_controller.preferences_controller.get.return_value = "battlemetrics"
        mock_controller._mod_list_api_service.query_battlemetrics.return_value = [
            "bm_mod1"
        ]

        result = favorites_manager._query_mod_ids(
            "1.1.1.1", 2302, "Server Name", "bm123"
        )

        assert result == ["bm_mod1"]
        mock_controller._mod_list_api_service.query_battlemetrics.assert_called_once()


class TestRefreshSingle:
    """Tests for _refresh_single method."""

    def test_server_not_found(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should flag unresolved marker when server is not found."""
        mock_controller._all_servers = []
        mock_controller.server_source.get_server_by_id.return_value = None

        fav_server = {"id": "nonexistent", "ip": "1.1.1.1", "port": 2302}
        result, updated = favorites_manager._refresh_single(fav_server)

        assert result["_refresh_unresolved"] is True
        assert {k: v for k, v in result.items() if k != "_refresh_unresolved"} == (
            fav_server
        )
        assert updated is False
        # The stored favorite dict must not be mutated.
        assert "_refresh_unresolved" not in fav_server

    def test_server_found_in_memory(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should use in-memory server data when available."""
        server_data = {
            "id": "server1",
            "ip": "1.1.1.1",
            "port": 2302,
            "name": "Test Server",
        }
        mock_controller._all_servers = [server_data]
        mock_controller._mod_list_api_service.query_steam.return_value = ["mod1"]

        fav_server = {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        _, updated = favorites_manager._refresh_single(fav_server)

        assert updated is True
        mock_controller.server_source.get_server_by_id.assert_not_called()

    def test_server_fetched_from_api(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should fetch from API when not in memory."""
        mock_controller._all_servers = []
        api_data = {
            "id": "server1",
            "ip": "1.1.1.1",
            "port": 2302,
            "name": "API Server",
        }
        mock_controller.server_source.get_server_by_id.return_value = api_data
        mock_controller._mod_list_api_service.query_steam.return_value = ["mod1"]

        fav_server = {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        _, updated = favorites_manager._refresh_single(fav_server)

        assert updated is True
        mock_controller.server_source.get_server_by_id.assert_called_once_with(
            "server1"
        )

    def test_inconsistent_data_skipped(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should skip inconsistent data."""
        mock_controller._all_servers = [
            {"id": "server1", "ip": "2.2.2.2", "port": 2302}  # Different IP
        ]

        fav_server = {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        result, updated = favorites_manager._refresh_single(fav_server)

        assert result == fav_server
        assert updated is False

    def test_uses_battlemetrics_id_from_fav(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should prefer battlemetrics_id from fav_server."""
        server_data = {
            "id": "server1",
            "ip": "1.1.1.1",
            "port": 2302,
        }
        mock_controller._all_servers = [server_data]
        mock_controller.preferences_controller.get.return_value = "battlemetrics"
        mock_controller._mod_list_api_service.query_battlemetrics.return_value = [
            "mod1"
        ]

        fav_server = {
            "id": "server1",
            "ip": "1.1.1.1",
            "port": 2302,
            "battlemetrics_id": "fav_bm_id",
        }
        favorites_manager._refresh_single(fav_server)

        mock_controller._mod_list_api_service.query_battlemetrics.assert_called_once_with(
            "1.1.1.1", 2302, None, "fav_bm_id"
        )

    def test_connection_error_handled(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should handle ConnectionError gracefully."""
        mock_controller._all_servers = []
        mock_controller.server_source.get_server_by_id.side_effect = ConnectionError(
            "Network error"
        )

        fav_server = {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        result, updated = favorites_manager._refresh_single(fav_server)

        assert result == fav_server
        assert updated is False

    def test_timeout_error_handled(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should handle TimeoutError gracefully."""
        mock_controller._all_servers = []
        mock_controller.server_source.get_server_by_id.side_effect = TimeoutError(
            "Timeout"
        )

        fav_server = {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        result, updated = favorites_manager._refresh_single(fav_server)

        assert result == fav_server
        assert updated is False

    def test_data_error_handled(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should handle data errors gracefully."""
        mock_controller._all_servers = []
        mock_controller.server_source.get_server_by_id.side_effect = ValueError(
            "Invalid data"
        )

        fav_server = {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        result, updated = favorites_manager._refresh_single(fav_server)

        assert result == fav_server
        assert updated is False


class TestCreateLookups:
    """Tests for _create_lookups method."""

    def test_creates_id_lookup(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should create set of all server IDs."""
        mock_controller._all_servers = [
            {"id": "s1", "battlemetrics_id": "bm1", "ip": "1.1.1.1", "port": 2302},
            {"id": "s2", "steam_id": "st2", "ip": "2.2.2.2", "port": 2303},
        ]
        ids, _ = favorites_manager._create_lookups()
        assert "s1" in ids
        assert "bm1" in ids
        assert "s2" in ids
        assert "st2" in ids

    def test_creates_ip_port_lookup(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should create set of IP:port combinations."""
        mock_controller._all_servers = [
            {"id": "s1", "ip": "1.1.1.1", "port": 2302},
            {"id": "s2", "ip": "2.2.2.2", "port": 2303, "portQuery": 2304},
        ]
        _, ip_ports = favorites_manager._create_lookups()
        assert "1.1.1.1:2302" in ip_ports
        assert "2.2.2.2:2303" in ip_ports
        assert "2.2.2.2:2304" in ip_ports

    def test_handles_nested_details(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should extract IDs from nested details."""
        mock_controller._all_servers = [
            {
                "id": "s1",
                "ip": "1.1.1.1",
                "port": 2302,
                "details": {"steamId": "nested1", "id": "detail1"},
            }
        ]
        ids, _ = favorites_manager._create_lookups()
        assert "nested1" in ids
        assert "detail1" in ids


class TestEnsureIncluded:
    """Tests for ensure_included method."""

    def test_no_favorites_does_nothing(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should do nothing when no favorites exist."""
        mock_controller.server_manager_service.get_favorite_servers.return_value = []
        mock_controller._create_lookups.return_value = (set(), set())
        mock_controller.server_manager_service.add_favorite_server = MagicMock()
        favorites_manager.ensure_included()
        mock_controller.server_manager_service.add_favorite_server.assert_not_called()

    def test_existing_favorite_not_added(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should not add a favorite that already exists in server list."""
        mock_controller.server_manager_service.get_favorite_servers.return_value = [
            {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        ]
        mock_controller._all_servers = [
            {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        ]
        mock_controller._create_lookups.return_value = ({"server1"}, set())
        mock_controller.server_manager_service.add_favorite_server = MagicMock()
        favorites_manager.ensure_included()
        mock_controller.server_manager_service.add_favorite_server.assert_not_called()

    def test_missing_favorite_added(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should add a favorite server that doesn't exist in server list."""
        mock_controller.server_manager_service.get_favorite_servers.return_value = [
            {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        ]
        mock_controller._all_servers = []
        mock_controller._create_lookups.return_value = (set(), set())
        mock_controller.server_manager_service.add_favorite_server = MagicMock()
        favorites_manager.ensure_included()
        assert len(mock_controller._all_servers) == 1
        assert mock_controller._all_servers[0]["_from_favorites"] is True

    def test_duplicate_ip_port_prevents_add(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should not add duplicate by IP:port even if ID differs."""
        mock_controller.server_manager_service.get_favorite_servers.return_value = [
            {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        ]
        mock_controller._all_servers = [
            {"id": "server2", "ip": "1.1.1.1", "port": 2302}
        ]
        mock_controller._create_lookups.return_value = (
            {"server2"},
            {"1.1.1.1:2302"},
        )
        mock_controller.server_manager_service.add_favorite_server = MagicMock()
        favorites_manager.ensure_included()
        mock_controller.server_manager_service.add_favorite_server.assert_not_called()


class TestProcessFavorite:
    """Tests for _process_favorite method."""

    def test_server_exists_by_id(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should not add server if it exists by ID."""
        mock_controller._all_servers = [
            {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        ]
        current_ids = {"server1", "1.1.1.1:2302"}
        current_ip_ports = {"1.1.1.1:2302"}
        favorites_to_update: list[dict[str, Any]] = []
        fav_server = {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        favorites_manager._process_favorite(
            fav_server, current_ids, current_ip_ports, favorites_to_update
        )
        assert len(favorites_to_update) == 0

    def test_server_exists_by_ip_port(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should not add server if it exists by IP:port."""
        mock_controller._all_servers = [
            {"id": "server2", "ip": "1.1.1.1", "port": 2302}
        ]
        current_ids = {"server2"}
        current_ip_ports = {"1.1.1.1:2302"}
        favorites_to_update: list[dict[str, Any]] = []
        fav_server = {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        favorites_manager._process_favorite(
            fav_server, current_ids, current_ip_ports, favorites_to_update
        )
        assert len(favorites_to_update) == 0


class TestUpdateRank:
    """Tests for _update_rank method."""

    def test_rank_updated_when_different(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should update rank when API rank differs."""
        mock_controller._all_servers = [
            {"id": "server1", "api_rank": 5, "ip": "1.1.1.1", "port": 2302}
        ]
        favorites_to_update: list[dict[str, Any]] = []
        fav_server = {
            "id": "server1",
            "ip": "1.1.1.1",
            "port": 2302,
            "api_rank": 3,
        }
        favorites_manager._update_rank(
            fav_server, "server1", None, None, favorites_to_update
        )
        assert len(favorites_to_update) == 1
        assert favorites_to_update[0]["api_rank"] == 5

    def test_rank_not_updated_when_same(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should not update rank when same."""
        mock_controller._all_servers = [
            {"id": "server1", "api_rank": 5, "ip": "1.1.1.1", "port": 2302}
        ]
        favorites_to_update: list[dict[str, Any]] = []
        fav_server = {
            "id": "server1",
            "ip": "1.1.1.1",
            "port": 2302,
            "api_rank": 5,
        }
        favorites_manager._update_rank(
            fav_server, "server1", None, None, favorites_to_update
        )
        assert len(favorites_to_update) == 0

    def test_rank_not_updated_when_no_api_rank(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should not update when no api_rank in existing server."""
        mock_controller._all_servers = [
            {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        ]
        favorites_to_update: list[dict[str, Any]] = []
        fav_server = {
            "id": "server1",
            "ip": "1.1.1.1",
            "port": 2302,
            "api_rank": 3,
        }
        favorites_manager._update_rank(
            fav_server, "server1", None, None, favorites_to_update
        )
        assert len(favorites_to_update) == 0


class TestHandleAdded:
    """Tests for handle_added method (realtime favorite added)."""

    def test_existing_server_not_duplicated(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should keep the existing server without duplicating it."""
        server = {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        mock_controller._all_servers = [server]
        favorites_manager.handle_added("server1", server)
        assert len(mock_controller._all_servers) == 1
        assert "_from_favorites" not in server

    def test_new_server_added_to_list(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should add new server to list if not exists."""
        server = {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        mock_controller._all_servers = []
        favorites_manager.handle_added("server1", server)
        assert len(mock_controller._all_servers) == 1
        assert mock_controller._all_servers[0]["_from_favorites"] is True

    def test_filters_and_ui_applied(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should apply filters; apply_filters refreshes the UI itself."""
        server = {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        mock_controller._all_servers = []
        favorites_manager.handle_added("server1", server)
        mock_controller.apply_filters.assert_called_once()
        mock_controller._update_ui.assert_not_called()

    def test_matches_existing_server_by_ip_port(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should not duplicate when id differs but ip:port matches."""
        server = {"id": "steam_1.1.1.1_2302", "ip": "1.1.1.1", "port": 2302}
        mock_controller._all_servers = [server]
        favorites_manager.handle_added("1.1.1.1:2302", {"id": "1.1.1.1:2302"})
        assert len(mock_controller._all_servers) == 1
        assert "_from_favorites" not in server

    def test_skipped_during_bulk_update(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should no-op while a bulk favorites refresh is in flight."""
        mock_controller._favorites_bulk_update = True
        mock_controller._all_servers = []
        favorites_manager.handle_added("1.1.1.1:2302", {"id": "1.1.1.1:2302"})
        assert mock_controller._all_servers == []
        mock_controller.apply_filters.assert_not_called()


class TestHandleRemoved:
    """Tests for handle_removed method (realtime favorite removed)."""

    def test_server_from_favorites_removed(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should remove server marked from favorites."""
        server1 = {
            "id": "server1",
            "ip": "1.1.1.1",
            "port": 2302,
            "_from_favorites": True,
        }
        server2 = {"id": "server2", "ip": "2.2.2.2", "port": 2303}
        mock_controller._all_servers = [server1, server2]
        favorites_manager.handle_removed("server1")
        assert len(mock_controller._all_servers) == 1
        assert mock_controller._all_servers[0]["id"] == "server2"

    def test_other_server_unmarked_not_removed(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should keep regular server when only a from-favorites entry matches."""
        server = {
            "id": "server1",
            "ip": "1.1.1.1",
            "port": 2302,
        }
        mock_controller._all_servers = [server]
        favorites_manager.handle_removed("server1")
        assert len(mock_controller._all_servers) == 1
        assert server["id"] == "server1"

    def test_filters_and_ui_applied(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should apply filters; apply_filters refreshes the UI itself."""
        mock_controller._all_servers = []
        favorites_manager.handle_removed("server1")
        mock_controller.apply_filters.assert_called_once()
        mock_controller._update_ui.assert_not_called()


class TestRefreshAsync:
    """Tests for refresh_async method."""

    def test_with_threadpool_connects_signals(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should create worker, connect signals and start on threadpool."""
        mock_controller.threadpool = MagicMock()
        with patch(
            "gui.server_browser.components.favorites_manager.Worker"
        ) as MockWorker:
            favorites_manager.refresh_async()
        worker = MockWorker.return_value
        MockWorker.assert_called_once()
        passed_worker = MockWorker.call_args.args[0]
        passed_func = passed_worker.__func__
        assert passed_func is cast(Any, favorites_manager._refresh_worker).__func__
        worker.signals.result.connect.assert_called_once_with(
            favorites_manager.handle_refresh_result,
            Qt.ConnectionType.UniqueConnection,
        )
        worker.signals.error.connect.assert_called_once_with(
            favorites_manager.handle_refresh_error,
            Qt.ConnectionType.UniqueConnection,
        )
        mock_controller.threadpool.start.assert_called_once_with(worker)

    def test_without_threadpool_not_started(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should create and connect worker but not start on threadpool."""
        mock_controller.threadpool = None
        with patch(
            "gui.server_browser.components.favorites_manager.Worker"
        ) as MockWorker:
            favorites_manager.refresh_async()
        worker = MockWorker.return_value
        worker.signals.result.connect.assert_called_once()
        worker.signals.error.connect.assert_called_once()


class TestRefreshWorker:
    """Tests for _refresh_worker method."""

    def _prepare_runtime(self) -> MagicMock:
        """Build a mocked AsyncRuntime that accepts coroutines."""
        mock_runtime = MagicMock()
        mock_runtime.is_running.return_value = True
        return mock_runtime

    def test_shutdown_preflight_returns_empty(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should return empty when shutdown is already requested."""
        with patch(
            "gui.server_browser.components.favorites_manager.SignalManager"
        ) as MockSignal:
            mock_signal = MagicMock()
            mock_signal.is_shutdown_requested.return_value = True
            MockSignal.return_value = mock_signal
            results, needs_update = favorites_manager._refresh_worker()
        assert results == []
        assert needs_update is False

    def test_no_favorites_returns_empty(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should return empty when no favorite servers exist."""
        mock_controller.server_manager_service.get_favorite_servers.return_value = []
        with patch(
            "gui.server_browser.components.favorites_manager.SignalManager"
        ) as MockSignal:
            mock_signal = MagicMock()
            mock_signal.is_shutdown_requested.return_value = False
            MockSignal.return_value = mock_signal
            results, needs_update = favorites_manager._refresh_worker()
        assert results == []
        assert needs_update is False

    def test_success_path_returns_updated(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should return updated favorites with needs_update on success."""
        fav_server = {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        future: Future[list[tuple[dict[str, Any], bool]]] = Future()
        future.set_result([(dict(fav_server), True)])
        mock_runtime = self._prepare_runtime()
        mock_runtime.submit_coroutine.return_value = future
        mock_controller.server_manager_service.get_favorite_servers.return_value = [
            fav_server
        ]
        mock_controller._all_servers = [fav_server]

        with (
            patch(
                "gui.server_browser.components.favorites_manager.AsyncRuntime",
            ) as MockRuntime,
            patch(
                "gui.server_browser.components.favorites_manager.SignalManager"
            ) as MockSignal,
        ):
            MockRuntime.return_value = mock_runtime
            mock_signal = MagicMock()
            mock_signal.is_shutdown_requested.return_value = False
            MockSignal.return_value = mock_signal
            results, needs_update = favorites_manager._refresh_worker()

        assert len(results) == 1
        assert needs_update is True
        mock_runtime.submit_coroutine.assert_called_once()

    def test_timeout_with_shutdown_returns_empty(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should return empty when timeout occurs during shutdown."""
        fav_server = {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        future: Future[list[tuple[dict[str, Any], bool]]] = Future()
        future.set_exception(FuturesTimeoutError("timeout"))
        mock_runtime = self._prepare_runtime()
        mock_runtime.submit_coroutine.return_value = future
        mock_controller.server_manager_service.get_favorite_servers.return_value = [
            fav_server
        ]
        mock_controller._all_servers = [fav_server]

        with (
            patch(
                "gui.server_browser.components.favorites_manager.AsyncRuntime",
            ) as MockRuntime,
            patch(
                "gui.server_browser.components.favorites_manager.SignalManager"
            ) as MockSignal,
        ):
            MockRuntime.return_value = mock_runtime
            mock_signal = MagicMock()
            # First call is pre-flight (False), second is inside the polling
            # loop where shutdown is requested (True).
            mock_signal.is_shutdown_requested.side_effect = [False, True]
            MockSignal.return_value = mock_signal
            results, needs_update = favorites_manager._refresh_worker()

        assert results == []
        assert needs_update is False

    def test_runtime_not_started_falls_back(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should fall back to sequential refresh when runtime not running."""
        fav_server = {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        mock_runtime = MagicMock()
        mock_runtime.is_running.return_value = False
        mock_controller.server_manager_service.get_favorite_servers.return_value = [
            fav_server
        ]
        mock_controller._all_servers = [fav_server]
        favorites_manager._refresh_single = MagicMock(  # type: ignore[method-assign]
            return_value=(dict(fav_server), True)
        )

        with (
            patch(
                "gui.server_browser.components.favorites_manager.AsyncRuntime",
            ) as MockRuntime,
            patch(
                "gui.server_browser.components.favorites_manager.SignalManager"
            ) as MockSignal,
        ):
            MockRuntime.return_value = mock_runtime
            mock_signal = MagicMock()
            mock_signal.is_shutdown_requested.return_value = False
            MockSignal.return_value = mock_signal
            results, needs_update = favorites_manager._refresh_worker()

        assert len(results) == 1
        assert needs_update is True
        refresh_single_mock = cast(Any, favorites_manager._refresh_single)
        refresh_single_mock.assert_called_once_with(fav_server)

    def test_lost_servers_returns_empty(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should return empty when results lose favorite servers."""
        fav1 = {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        fav2 = {"id": "server2", "ip": "2.2.2.2", "port": 2303}
        future: Future[list[tuple[dict[str, Any], bool]]] = Future()
        future.set_result([(dict(fav1), False)])
        mock_runtime = self._prepare_runtime()
        mock_runtime.submit_coroutine.return_value = future
        mock_controller.server_manager_service.get_favorite_servers.return_value = [
            fav1,
            fav2,
        ]
        mock_controller._all_servers = [fav1, fav2]

        with (
            patch(
                "gui.server_browser.components.favorites_manager.AsyncRuntime",
            ) as MockRuntime,
            patch(
                "gui.server_browser.components.favorites_manager.SignalManager"
            ) as MockSignal,
        ):
            MockRuntime.return_value = mock_runtime
            mock_signal = MagicMock()
            mock_signal.is_shutdown_requested.return_value = False
            MockSignal.return_value = mock_signal
            results, needs_update = favorites_manager._refresh_worker()

        assert results == []
        assert needs_update is False


class TestRefreshSingleSearchByName:
    """Tests for _refresh_single name-search fallback."""

    def test_found_by_name_migrates_ip(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should migrate to new IP:port when found by name."""
        mock_controller._all_servers = []
        mock_controller.server_source.get_server_by_id.return_value = None
        mock_controller.server_source.get_servers_paginated.return_value = [
            [{"name": "My Server", "ip": "9.9.9.9", "port": 7777}]
        ]

        fav_server = {
            "id": "1.1.1.1:2302",
            "ip": "1.1.1.1",
            "port": 2302,
            "name": "My Server",
        }
        result, updated = favorites_manager._refresh_single(fav_server)

        assert updated is True
        assert result["ip"] == "9.9.9.9"
        assert result["port"] == 7777
        assert result["id"] == "9.9.9.9:7777"
        assert result["_old_id"] == "1.1.1.1:2302"
        mock_controller.server_source.get_servers_paginated.assert_called_once_with(
            filters={"search": "My Server"}, force_refresh=True
        )

    def test_search_exception_keeps_data(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should keep existing data when search raises an exception."""
        mock_controller._all_servers = []
        mock_controller.server_source.get_server_by_id.return_value = None
        mock_controller.server_source.get_servers_paginated.side_effect = RuntimeError(
            "boom"
        )

        fav_server = {
            "id": "1.1.1.1:2302",
            "ip": "1.1.1.1",
            "port": 2302,
            "name": "My Server",
        }
        result, updated = favorites_manager._refresh_single(fav_server)

        assert result["_refresh_unresolved"] is True
        assert updated is False

    def test_no_name_match_keeps_data(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should keep existing data when no page matches by name."""
        mock_controller._all_servers = []
        mock_controller.server_source.get_server_by_id.return_value = None
        mock_controller.server_source.get_servers_paginated.return_value = [
            [{"name": "Different Server", "ip": "9.9.9.9", "port": 7777}]
        ]

        fav_server = {
            "id": "1.1.1.1:2302",
            "ip": "1.1.1.1",
            "port": 2302,
            "name": "My Server",
        }
        result, updated = favorites_manager._refresh_single(fav_server)

        assert result["_refresh_unresolved"] is True
        assert updated is False

    def test_same_name_different_map_not_migrated(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should refuse migration when the name match is on another map."""
        mock_controller._all_servers = []
        mock_controller.server_source.get_server_by_id.return_value = None
        mock_controller.server_source.get_servers_paginated.return_value = [
            [
                {
                    "name": "My Server",
                    "ip": "9.9.9.9",
                    "port": 7777,
                    "map": "enoch",
                }
            ]
        ]

        fav_server = {
            "id": "1.1.1.1:2302",
            "ip": "1.1.1.1",
            "port": 2302,
            "name": "My Server",
            "map": "namalsk",
        }
        result, updated = favorites_manager._refresh_single(fav_server)

        assert result["_refresh_unresolved"] is True
        assert result["ip"] == "1.1.1.1"
        assert updated is False

    def test_same_name_same_map_migrates(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should migrate when name and map both match."""
        mock_controller._all_servers = []
        mock_controller.server_source.get_server_by_id.return_value = None
        mock_controller.server_source.get_servers_paginated.return_value = [
            [
                {
                    "name": "My Server",
                    "ip": "9.9.9.9",
                    "port": 7777,
                    "map": "Namalsk",
                }
            ]
        ]

        fav_server = {
            "id": "1.1.1.1:2302",
            "ip": "1.1.1.1",
            "port": 2302,
            "name": "My Server",
            "map": "namalsk",
        }
        result, updated = favorites_manager._refresh_single(fav_server)

        assert updated is True
        assert result["id"] == "9.9.9.9:7777"
        assert result["_old_id"] == "1.1.1.1:2302"


class TestQueryModSourceErrors:
    """Tests for mod source query error paths."""

    def test_dzsa_no_service_returns_none(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should return None when DZSA service is unavailable."""
        mock_controller._mod_list_api_service = None
        assert favorites_manager._query_dzsa_mod_ids("1.1.1.1", 2302) is None

    def test_dzsa_exception_returns_none(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should return None when DZSA query raises."""
        mock_controller._mod_list_api_service.query_dzsa.side_effect = RuntimeError(
            "fail"
        )
        assert favorites_manager._query_dzsa_mod_ids("1.1.1.1", 2302) is None

    def test_dzsa_connection_error_returns_none(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should return None on DZSA connection error."""
        mock_controller._mod_list_api_service.query_dzsa.side_effect = ConnectionError(
            "offline"
        )
        assert favorites_manager._query_dzsa_mod_ids("1.1.1.1", 2302) is None

    def test_battlemetrics_no_service_returns_none(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should return None when BattleMetrics service is unavailable."""
        mock_controller._mod_list_api_service = None
        assert favorites_manager._query_battlemetrics_mod_ids("1.1.1.1", 2302) is None

    def test_battlemetrics_exception_returns_none(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should return None when BattleMetrics query raises."""
        mock_controller._mod_list_api_service.query_battlemetrics.side_effect = (
            RuntimeError("fail")
        )
        assert (
            favorites_manager._query_battlemetrics_mod_ids(
                "1.1.1.1", 2302, "Server", "bm1"
            )
            is None
        )

    def test_steam_no_service_returns_none(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should return None when Steam service is unavailable."""
        mock_controller._mod_list_api_service = None
        assert favorites_manager._query_steam_mod_ids("1.1.1.1", 2302) is None

    def test_steam_exception_returns_none(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should return None when Steam query raises."""
        mock_controller._mod_list_api_service.query_steam.side_effect = ValueError(
            "bad data"
        )
        assert favorites_manager._query_steam_mod_ids("1.1.1.1", 2302) is None


class TestUpdateWithFreshData:
    """Tests for _update_with_fresh_data static method."""

    def test_preserves_existing_mods(self, favorites_manager: FavoritesManager) -> None:
        """Should restore valid mod IDs when fresh data has none."""
        fav_server = {"id": "server1", "details": {"modIds": [123, 456]}}
        fresh = {"id": "server1", "name": "New Name", "ip": "1.1.1.1", "port": 2302}

        result, updated = FavoritesManager._update_with_fresh_data(
            fav_server, fresh, "server1"
        )

        assert updated is True
        assert result["name"] == "New Name"
        assert result["details"]["modIds"] == ["123", "456"]

    def test_numeric_id_becomes_battlemetrics_id(
        self, favorites_manager: FavoritesManager
    ) -> None:
        """Should store numeric fresh id as battlemetrics_id."""
        fav_server = {"id": "server1"}
        fresh = {"id": "12345", "name": "Server X"}

        result, updated = FavoritesManager._update_with_fresh_data(
            fav_server, fresh, "server1"
        )

        assert updated is True
        assert result["battlemetrics_id"] == "12345"
        assert result["id"] == "server1"
        assert result["name"] == "Server X"

    def test_preserves_modded_status(self, favorites_manager: FavoritesManager) -> None:
        """Should preserve modded status when fresh data has no mods."""
        fav_server = {
            "id": "server1",
            "is_modded": True,
            "mod_status": "MODDED",
            "details": {},
        }
        fresh = {"id": "server1", "name": "Server X", "ip": "1.1.1.1", "port": 2302}

        result, updated = FavoritesManager._update_with_fresh_data(
            fav_server, fresh, "server1"
        )

        assert updated is True
        assert result["is_modded"] is True
        assert result["mod_status"] == "MODDED"
        assert result["details"]["modIds"] == []


class TestRestoreModIds:
    """Tests for _restore_mod_ids_to_favorite static method."""

    def test_restores_when_fresh_missing(self) -> None:
        """Should restore mod IDs when fresh data lacks them."""
        updated_fav: dict[str, Any] = {"details": {}}
        fresh: dict[str, Any] = {"details": {}}
        FavoritesManager._restore_mod_ids_to_favorite(
            updated_fav, fresh, ["1", "2"], "server1"
        )
        assert updated_fav["details"]["modIds"] == ["1", "2"]

    def test_creates_details_when_missing(self) -> None:
        """Should create details dict when absent."""
        updated_fav: dict[str, Any] = {}
        fresh: dict[str, Any] = {}
        FavoritesManager._restore_mod_ids_to_favorite(
            updated_fav, fresh, ["1"], "server1"
        )
        assert updated_fav["details"]["modIds"] == ["1"]

    def test_does_not_override_fresh_mods(self) -> None:
        """Should not restore when fresh data already provides mods."""
        updated_fav: dict[str, Any] = {"details": {}}
        fresh: dict[str, Any] = {"details": {"modIds": ["999"]}}
        FavoritesManager._restore_mod_ids_to_favorite(
            updated_fav, fresh, ["1"], "server1"
        )
        assert "modIds" not in updated_fav["details"]


class TestAddToList:  # pylint: disable=too-few-public-methods
    """Tests for _add_to_list method."""

    def test_adds_with_multiple_ids(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should index all IDs and IP:port combinations."""
        fav_server = {
            "id": "s1",
            "battlemetrics_id": "bm1",
            "steam_id": "st1",
            "ip": "1.1.1.1",
            "port": 2302,
            "portQuery": 9001,
        }
        ids: set[str] = set()
        ip_ports: set[str] = set()

        favorites_manager._add_to_list(fav_server, ids, ip_ports)

        assert "s1" in ids
        assert "bm1" in ids
        assert "st1" in ids
        assert "1.1.1.1:2302" in ip_ports
        assert "1.1.1.1:9001" in ip_ports
        assert mock_controller._all_servers[0]["_from_favorites"] is True


class TestEnsureIncludedRank:  # pylint: disable=too-few-public-methods
    """Tests for ensure_included rank update path."""

    def test_existing_favorite_rank_updated(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should call add_favorite_server when rank differs."""
        mock_controller.server_manager_service.get_favorite_servers.return_value = [
            {"id": "server1", "ip": "1.1.1.1", "port": 2302, "api_rank": 1}
        ]
        mock_controller._all_servers = [
            {"id": "server1", "ip": "1.1.1.1", "port": 2302, "api_rank": 5}
        ]
        mock_controller._create_lookups.return_value = ({"server1"}, set())
        mock_controller.server_manager_service.add_favorite_server = MagicMock()

        favorites_manager.ensure_included()

        mock_controller.server_manager_service.add_favorite_server.assert_called_once()
        called_fav = (
            mock_controller.server_manager_service.add_favorite_server.call_args[0][0]
        )
        assert called_fav["api_rank"] == 5

    def test_existing_favorite_rank_updated_via_battlemetrics_id(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Rank sync must also match on battlemetrics_id/steam_id pairs.

        ``_exists_by_id`` treats any id field as an identity, so a favorite
        matched only through ``battlemetrics_id`` must still receive the
        fresh ``api_rank`` — the previous asymmetric matcher skipped it.
        """
        mock_controller.server_manager_service.get_favorite_servers.return_value = [
            {
                "id": "1.2.3.4:2302",
                "ip": "1.2.3.4",
                "port": 2302,
                "battlemetrics_id": "bm-42",
                "api_rank": 1,
            }
        ]
        mock_controller._all_servers = [
            {
                "id": "9.9.9.9:2302",
                "ip": "9.9.9.9",
                "port": 2302,
                "battlemetrics_id": "bm-42",
                "api_rank": 7,
            }
        ]
        mock_controller.server_manager_service.add_favorite_server = MagicMock()

        favorites_manager.ensure_included()

        mock_controller.server_manager_service.add_favorite_server.assert_called_once()
        called_fav = (
            mock_controller.server_manager_service.add_favorite_server.call_args[0][0]
        )
        assert called_fav["api_rank"] == 7


class TestRefreshWorkerGaps:
    """Tests for extra _refresh_worker error paths."""

    def test_submit_coroutine_error_with_shutdown_returns_empty(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should return empty when runtime error occurs during shutdown."""
        fav_server = {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        mock_runtime = MagicMock()
        mock_runtime.is_running.return_value = True
        mock_runtime.submit_coroutine.side_effect = RuntimeError("boom")
        mock_controller.server_manager_service.get_favorite_servers.return_value = [
            fav_server
        ]
        mock_controller._all_servers = [fav_server]

        with (
            patch(
                "gui.server_browser.components.favorites_manager.AsyncRuntime",
            ) as MockRuntime,
            patch(
                "gui.server_browser.components.favorites_manager.SignalManager"
            ) as MockSignal,
        ):
            MockRuntime.return_value = mock_runtime
            mock_signal = MagicMock()
            # First call is pre-flight (False), second is the except handler
            # where shutdown is requested (True).
            mock_signal.is_shutdown_requested.side_effect = [False, True]
            MockSignal.return_value = mock_signal
            results, needs_update = favorites_manager._refresh_worker()

        assert results == []
        assert needs_update is False

    def test_timeout_deadline_falls_back(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should fall back to sequential refresh after polling deadline."""
        fav_server = {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        future: Future[list[tuple[dict[str, Any], bool]]] = Future()
        future.set_exception(FuturesTimeoutError("timeout"))
        mock_runtime = MagicMock()
        mock_runtime.is_running.return_value = True
        mock_runtime.submit_coroutine.return_value = future
        mock_controller.server_manager_service.get_favorite_servers.return_value = [
            fav_server
        ]
        mock_controller._all_servers = [fav_server]
        favorites_manager._refresh_single = MagicMock(  # type: ignore[method-assign]
            return_value=(dict(fav_server), True)
        )

        with (
            patch(
                "gui.server_browser.components.favorites_manager.AsyncRuntime",
            ) as MockRuntime,
            patch(
                "gui.server_browser.components.favorites_manager.SignalManager"
            ) as MockSignal,
            patch(
                "gui.server_browser.components.favorites_manager.time.monotonic",
                side_effect=[100.0, 300.0],
            ),
        ):
            MockRuntime.return_value = mock_runtime
            mock_signal = MagicMock()
            mock_signal.is_shutdown_requested.return_value = False
            MockSignal.return_value = mock_signal
            results, needs_update = favorites_manager._refresh_worker()

        assert len(results) == 1
        assert needs_update is True
        refresh_single_mock = cast(Any, favorites_manager._refresh_single)
        refresh_single_mock.assert_called_once_with(fav_server)

    def test_async_coroutine_execution_path(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should execute the parallel refresh coroutine for real."""
        fav_server = {
            "id": "server1",
            "ip": "1.1.1.1",
            "port": 2302,
            "name": "Server 1",
        }
        mock_controller.server_manager_service.get_favorite_servers.return_value = [
            fav_server
        ]
        mock_controller._all_servers = [dict(fav_server)]
        mock_controller._mod_list_api_service.query_steam.return_value = ["mod1"]

        def _fake_submit(coro_or_factory: Any) -> Future[Any]:
            """Run the coroutine factory to completion and store result."""
            real_future: Future[Any] = Future()

            async def _runner() -> None:
                coro = coro_or_factory()
                result = await coro
                real_future.set_result(result)

            asyncio.run(_runner())
            return real_future

        mock_runtime = MagicMock()
        mock_runtime.is_running.return_value = True
        mock_runtime.submit_coroutine.side_effect = _fake_submit

        with (
            patch(
                "gui.server_browser.components.favorites_manager.AsyncRuntime",
            ) as MockRuntime,
            patch(
                "gui.server_browser.components.favorites_manager.SignalManager"
            ) as MockSignal,
        ):
            MockRuntime.return_value = mock_runtime
            mock_signal = MagicMock()
            mock_signal.is_shutdown_requested.return_value = False
            MockSignal.return_value = mock_signal
            results, needs_update = favorites_manager._refresh_worker()

        assert len(results) == 1
        assert needs_update is True

    def test_async_coroutine_error_path(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should capture exceptions raised inside the parallel coroutine."""
        fav_server = {
            "id": "server1",
            "ip": "1.1.1.1",
            "port": 2302,
            "name": "Server 1",
        }
        mock_controller.server_manager_service.get_favorite_servers.return_value = [
            fav_server
        ]
        mock_controller._all_servers = [dict(fav_server)]
        favorites_manager._refresh_single = MagicMock(  # type: ignore[method-assign]
            side_effect=RuntimeError("boom")
        )

        def _fake_submit(coro_or_factory: Any) -> Future[Any]:
            """Run the coroutine factory to completion and store result."""
            real_future: Future[Any] = Future()

            async def _runner() -> None:
                coro = coro_or_factory()
                result = await coro
                real_future.set_result(result)

            asyncio.run(_runner())
            return real_future

        mock_runtime = MagicMock()
        mock_runtime.is_running.return_value = True
        mock_runtime.submit_coroutine.side_effect = _fake_submit

        with (
            patch(
                "gui.server_browser.components.favorites_manager.AsyncRuntime",
            ) as MockRuntime,
            patch(
                "gui.server_browser.components.favorites_manager.SignalManager"
            ) as MockSignal,
        ):
            MockRuntime.return_value = mock_runtime
            mock_signal = MagicMock()
            mock_signal.is_shutdown_requested.return_value = False
            MockSignal.return_value = mock_signal
            results, needs_update = favorites_manager._refresh_worker()

        assert len(results) == 1
        assert results[0]["id"] == "server1"
        assert needs_update is False


class TestRefreshSingleGaps:
    """Tests for remaining _refresh_single error paths."""

    def test_no_server_id_returns_unchanged(
        self, favorites_manager: FavoritesManager
    ) -> None:
        """Should return unchanged server when no id present."""
        fav_server: dict[str, Any] = {"ip": "1.1.1.1", "port": 2302}
        result, updated = favorites_manager._refresh_single(fav_server)
        assert result == fav_server
        assert updated is False

    def test_system_error_handled(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should handle OSError gracefully."""
        mock_controller._all_servers = []
        mock_controller.server_source.get_server_by_id.side_effect = OSError(
            "System down"
        )

        fav_server = {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        result, updated = favorites_manager._refresh_single(fav_server)

        assert result == fav_server
        assert updated is False

    def test_unexpected_error_handled(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should handle unexpected exceptions gracefully."""
        mock_controller._all_servers = []
        mock_controller.server_source.get_server_by_id.side_effect = Exception(
            "unexpected"
        )

        fav_server = {"id": "server1", "ip": "1.1.1.1", "port": 2302}
        result, updated = favorites_manager._refresh_single(fav_server)

        assert result == fav_server
        assert updated is False


class TestQueryModIdsUnknownSource:  # pylint: disable=too-few-public-methods
    """Tests for _query_mod_ids with unrecognized source type."""

    def test_unknown_source_falls_back_to_dzsa(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should query DZSA when source type is unrecognized."""
        mock_controller.preferences_controller.get.return_value = "unknown_source"
        mock_controller._mod_list_api_service.query_dzsa.return_value = ["dzsa_mod1"]

        result = favorites_manager._query_mod_ids("1.1.1.1", 2302)

        assert result == ["dzsa_mod1"]
        mock_controller._mod_list_api_service.query_dzsa.assert_called_once_with(
            "1.1.1.1", 2302
        )


class TestUpdateWithFreshDataGaps:  # pylint: disable=too-few-public-methods
    """Tests for _update_with_fresh_data edge cases."""

    def test_preserves_modded_status_without_details(self) -> None:
        """Should create details dict when absent but modded preserved."""
        fav_server: dict[str, Any] = {
            "id": "server1",
            "is_modded": True,
            "mod_status": "MODDED",
        }
        fresh: dict[str, Any] = {
            "id": "server1",
            "name": "Server X",
            "ip": "1.1.1.1",
            "port": 2302,
        }

        result, updated = FavoritesManager._update_with_fresh_data(
            fav_server, fresh, "server1"
        )

        assert updated is True
        assert result["is_modded"] is True
        assert result["mod_status"] == "MODDED"
        assert result["details"]["modIds"] == []


class TestModIdsPlaceholderProtection:
    """Regression tests for D4: the "modded" placeholder must not wipe modIds."""

    def test_update_with_fresh_data_keeps_mod_ids_when_fresh_has_placeholder(
        self,
    ) -> None:
        """A refresh carrying only the placeholder must not erase known mod IDs."""
        fav_server: dict[str, Any] = {
            "id": "s1",
            "name": "Srv",
            "ip": "1.1.1.1",
            "port": 2302,
            "is_modded": True,
            "mod_status": "MODDED",
            "details": {"modIds": ["1559212036", "1646187754"]},
        }
        fresh: dict[str, Any] = {
            "id": "s1",
            "name": "Srv",
            "ip": "1.1.1.1",
            "port": 2302,
            "details": {"modIds": ["modded"]},
        }

        result, updated = FavoritesManager._update_with_fresh_data(
            fav_server, fresh, "s1"
        )

        assert updated is True
        assert result["details"]["modIds"] == ["1559212036", "1646187754"]

    def test_restore_mod_ids_ignores_placeholder_only_fresh_data(self) -> None:
        """Restoring happens when fresh data holds no valid numeric mod ID."""
        updated_fav: dict[str, Any] = {"details": {"modIds": ["modded"]}}
        fresh: dict[str, Any] = {"details": {"modIds": ["modded"]}}

        FavoritesManager._restore_mod_ids_to_favorite(
            updated_fav, fresh, ["100", "200"], "s1"
        )

        assert updated_fav["details"]["modIds"] == ["100", "200"]


class TestRefreshSingleStableId:
    """Tests for _refresh_single stable-identifier migration."""

    def test_battlemetrics_id_migrates_ip_and_name(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should migrate when battlemetrics_id resolves to a moved server."""
        mock_controller._all_servers = []
        mock_controller.server_source.get_server_by_id.side_effect = lambda sid: (
            None
            if sid == "1.1.1.1:2302"
            else {
                "id": "123456",
                "name": "Renamed Server",
                "ip": "9.9.9.9",
                "port": 7777,
                "map": "chernarusplus",
            }
        )
        mock_controller.server_source.get_servers_paginated.return_value = [[]]

        fav_server = {
            "id": "1.1.1.1:2302",
            "ip": "1.1.1.1",
            "port": 2302,
            "name": "Old Name",
            "battlemetrics_id": "123456",
            "map": "chernarusplus",
        }
        result, updated = favorites_manager._refresh_single(fav_server)

        assert updated is True
        assert result["ip"] == "9.9.9.9"
        assert result["port"] == 7777
        assert result["id"] == "9.9.9.9:7777"
        assert result["name"] == "Renamed Server"
        assert result["_old_id"] == "1.1.1.1:2302"
        # Name search must not run when a stable ID already matched.
        mock_controller.server_source.get_servers_paginated.assert_not_called()

    def test_steam_id_memory_match_migrates(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Should migrate via steam_id found in the in-memory index."""
        moved = {
            "id": "steam_9.9.9.9_7777",
            "name": "Moved Server",
            "ip": "9.9.9.9",
            "port": 7777,
            "details": {"steamId": "76561198000000001"},
        }
        mock_controller._all_servers = [moved]
        favorites_manager._server_index = None
        mock_controller.server_source.get_server_by_id.return_value = None
        mock_controller.server_source.get_servers_paginated.return_value = [[]]

        fav_server = {
            "id": "1.1.1.1:2302",
            "ip": "1.1.1.1",
            "port": 2302,
            "name": "Old Name",
            "steam_id": "76561198000000001",
        }
        result, updated = favorites_manager._refresh_single(fav_server)

        assert updated is True
        assert result["ip"] == "9.9.9.9"
        assert result["id"] == "9.9.9.9:7777"
        assert result["_old_id"] == "1.1.1.1:2302"

    def test_stable_id_same_address_updates_without_migration(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Stable-ID hit on the same ip:port is a plain refresh."""
        same = {
            "id": "123456",
            "name": "Same Server",
            "ip": "1.1.1.1",
            "port": 2302,
        }
        mock_controller._all_servers = []
        mock_controller.server_source.get_server_by_id.side_effect = lambda sid: (
            None if ":" in sid else same
        )
        mock_controller.server_source.get_servers_paginated.return_value = [[]]

        fav_server = {
            "id": "1.1.1.1:2302",
            "ip": "1.1.1.1",
            "port": 2302,
            "name": "Same Server",
            "battlemetrics_id": "123456",
        }
        result, updated = favorites_manager._refresh_single(fav_server)

        assert updated is True
        assert "_old_id" not in result
        assert result["id"] == "1.1.1.1:2302"

    def test_no_stable_id_falls_back_to_name_search(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Without stable IDs the name-search fallback still applies."""
        mock_controller._all_servers = []
        mock_controller.server_source.get_server_by_id.return_value = None
        mock_controller.server_source.get_servers_paginated.return_value = [
            [{"name": "My Server", "ip": "9.9.9.9", "port": 7777}]
        ]

        fav_server = {
            "id": "1.1.1.1:2302",
            "ip": "1.1.1.1",
            "port": 2302,
            "name": "My Server",
        }
        result, updated = favorites_manager._refresh_single(fav_server)

        assert updated is True
        assert result["_old_id"] == "1.1.1.1:2302"

    def test_stable_id_lookup_error_falls_back_to_name_search(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """A failing stable-ID lookup must not break the name-search path."""
        mock_controller._all_servers = []

        def _by_id(sid: str) -> None:
            if sid == "123456":
                raise RuntimeError("api down")
            return None

        mock_controller.server_source.get_server_by_id.side_effect = _by_id
        mock_controller.server_source.get_servers_paginated.return_value = [
            [{"name": "My Server", "ip": "9.9.9.9", "port": 7777}]
        ]

        fav_server = {
            "id": "1.1.1.1:2302",
            "ip": "1.1.1.1",
            "port": 2302,
            "name": "My Server",
            "battlemetrics_id": "123456",
        }
        result, updated = favorites_manager._refresh_single(fav_server)

        assert updated is True
        assert result["_old_id"] == "1.1.1.1:2302"


class TestRemainingBranches:
    """Coverage for previously missed defensive branches."""

    def test_handle_removed_skipped_during_bulk_update(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Bulk updates suppress per-server removal handling (line 288)."""
        mock_controller._favorites_bulk_update = True
        mock_controller._all_servers = [{"id": "s1", "_from_favorites": True}]
        favorites_manager.handle_removed("s1")
        assert len(mock_controller._all_servers) == 1
        mock_controller.apply_filters.assert_not_called()

    def test_build_server_index_by_top_level_stable_ids(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Top-level battlemetrics_id/steam_id keys are indexed (line 443)."""
        mock_controller._all_servers = [
            {
                "id": "s1",
                "ip": "1.1.1.1",
                "port": 2302,
                "battlemetrics_id": "bm123",
                "steam_id": "st456",
            }
        ]
        index = favorites_manager._build_server_index()
        assert index["bm123"]["id"] == "s1"
        assert index["st456"]["id"] == "s1"

    def test_find_by_stable_id_uses_details_candidates(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """details.steamId/details.id are tried as in-memory candidates."""
        mock_controller._all_servers = [
            {"id": "srv-x", "details": {"steamId": "cand-1"}}
        ]
        fav = {"id": "fav1", "details": {"steamId": "cand-1", "id": "other"}}
        match = favorites_manager._find_by_stable_id(fav)
        assert match is not None
        assert match["id"] == "srv-x"

    def test_refresh_single_persists_valid_mod_ids(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Numeric workshop IDs are written into fresh data details/mods."""
        fresh: dict[str, Any] = {
            "id": "s1",
            "ip": "1.1.1.1",
            "port": 2302,
            "name": "Srv",
        }
        mock_controller._all_servers = [fresh]
        mock_controller._mod_list_api_service.query_steam.return_value = ["1559212036"]
        fav_server = {"id": "s1", "ip": "1.1.1.1", "port": 2302}
        favorites_manager._refresh_single(fav_server)
        assert fresh["details"]["modIds"] == ["1559212036"]
        assert fresh["mods"] == ["1559212036"]

    def test_refresh_single_keeps_existing_details(
        self, favorites_manager: FavoritesManager, mock_controller: MagicMock
    ) -> None:
        """Existing details dict is reused when persisting mod IDs."""
        fresh: dict[str, Any] = {
            "id": "s1",
            "ip": "1.1.1.1",
            "port": 2302,
            "name": "Srv",
            "details": {"existing": True},
        }
        mock_controller._all_servers = [fresh]
        mock_controller._mod_list_api_service.query_steam.return_value = ["42"]
        fav_server = {"id": "s1", "ip": "1.1.1.1", "port": 2302}
        favorites_manager._refresh_single(fav_server)
        assert fresh["details"]["existing"] is True
        assert fresh["details"]["modIds"] == ["42"]
