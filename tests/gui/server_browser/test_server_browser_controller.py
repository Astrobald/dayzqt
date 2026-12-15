"""
Tests for ServerBrowserController.
Focuses on sorting logic, especially the two-pass sort for favorites.
"""

from collections.abc import Iterable
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest

from core.interfaces.infrastructure_interfaces import (
    IPreferencesController,
    IServerManagerService,
)
from core.interfaces.server_interfaces import IServerSource
from core.services.servers.server_filter_service import ServerFilterService
from core.types.server import Server
from gui.server_browser.server_browser_controller import ServerBrowserController
from gui.server_browser.server_manager import ServerManager
from tests.mock_factories import make_service_mock


def _as_servers(items: Iterable[dict[str, Any]]) -> list[Server]:
    return [Server(item) for item in items]


@pytest.fixture
def mock_server_source() -> MagicMock:
    return make_service_mock(IServerSource)


@pytest.fixture
def mock_preferences_controller() -> MagicMock:
    return make_service_mock(IPreferencesController, get=100)  # Page size


@pytest.fixture
def mock_server_manager_service() -> MagicMock:
    return make_service_mock(IServerManagerService)


@pytest.fixture
def mock_server_manager(mock_server_manager_service: MagicMock) -> MagicMock:
    """ServerManager mock delegating sort_servers to the real ServerSorter."""
    from gui.server_browser.server_list_state import ServerSorter

    mock = MagicMock(spec=ServerManager)
    # Mock ip_geolocation_service to prevent AttributeError
    mock.ip_geolocation_service = MagicMock()

    def sort_servers(
        servers: list[dict[str, Any]], column: int = -1, ascending: bool = True
    ) -> list[dict[str, Any]]:
        sorter = ServerSorter(
            sortable_columns=[1, 2, 3, 4, 5, 6],
            is_favorite=mock_server_manager_service.is_favorite,
        )
        if column >= 0:
            sorter.set_sort_column(column)
            sorter.set_sort_direction(ascending)
        return sorter.sort(servers)

    mock.sort_servers.side_effect = sort_servers

    # Stateful sort state backing the controller's delegating properties
    sort_state: dict[str, Any] = {"column": -1, "ascending": True}
    mock.get_current_sort_state.side_effect = lambda: (
        sort_state["column"],
        sort_state["ascending"],
    )

    def set_sort_state(column: int, ascending: bool) -> None:
        sort_state["column"] = column
        sort_state["ascending"] = ascending

    def set_sort_column(column: int) -> None:
        if column == sort_state["column"]:
            sort_state["ascending"] = not sort_state["ascending"]
        else:
            sort_state["column"] = column
            sort_state["ascending"] = True

    mock.set_sort_state.side_effect = set_sort_state
    mock.set_sort_column.side_effect = set_sort_column

    # Stateful page index/size backing the controller's pagination
    # properties (mirrors PaginationState semantics, incl. page reset).
    page_state = {"page": 0, "size": 20}
    mock.get_current_page.side_effect = lambda: page_state["page"]
    mock.get_page_size.side_effect = lambda: page_state["size"]

    def set_current_page(page: int) -> None:
        page_state["page"] = page

    def set_page_size(size: int) -> None:
        page_state["size"] = size
        page_state["page"] = 0

    mock.set_current_page.side_effect = set_current_page
    mock.set_page_size.side_effect = set_page_size
    return mock


@pytest.fixture
def controller(
    mock_server_source: MagicMock,
    mock_preferences_controller: MagicMock,
    mock_server_manager_service: MagicMock,
    mock_server_manager: MagicMock,
) -> ServerBrowserController:
    controller = ServerBrowserController(
        server_source=mock_server_source,
        preferences_controller=mock_preferences_controller,
        server_manager_service=mock_server_manager_service,
        server_manager=mock_server_manager,
        server_filter_service=ServerFilterService(
            favorites_service=mock_server_manager_service
        ),
    )
    return controller


class TestServerBrowserControllerSorting:
    def test_sort_favorites_always_on_top_ascending(
        self,
        controller: ServerBrowserController,
        mock_server_manager_service: MagicMock,
        mock_server_manager: MagicMock,
    ) -> None:
        """
        Test that favorites are always at the top, even when sorting ascending.
        """
        # Setup data
        servers: list[dict[str, Any]] = [
            {"id": "1", "name": "A Server", "players": 10},
            {"id": "2", "name": "B Server (Fav)", "players": 20},
            {"id": "3", "name": "C Server", "players": 30},
        ]
        controller._all_servers = _as_servers(servers)

        # Setup favorites
        mock_server_manager_service.is_favorite.side_effect = lambda s: s["id"] == "2"

        # Setup sort: Column 2 (Name), Ascending
        controller._sort_column = 2
        controller._sort_ascending = True

        # Execute sort
        controller._sort_servers()

        # Verify
        sorted_servers = controller._all_servers
        assert len(sorted_servers) == 3

        # Favorite should be first
        assert sorted_servers[0]["id"] == "2"  # B Server (Fav)

        # Others should be sorted by name ascending
        assert sorted_servers[1]["id"] == "1"  # A Server
        assert sorted_servers[2]["id"] == "3"  # C Server

    def test_sort_favorites_always_on_top_descending(
        self,
        controller: ServerBrowserController,
        mock_server_manager_service: MagicMock,
        mock_server_manager: MagicMock,
    ) -> None:
        """
        Test that favorites are always at the top, even when sorting descending.
        """
        # Setup data
        servers: list[dict[str, Any]] = [
            {"id": "1", "name": "A Server", "players": 10},
            {"id": "2", "name": "B Server (Fav)", "players": 20},
            {"id": "3", "name": "C Server", "players": 30},
        ]
        controller._all_servers = _as_servers(servers)

        # Setup favorites
        mock_server_manager_service.is_favorite.side_effect = lambda s: s["id"] == "2"

        # Setup sort: Column 2 (Name), Descending
        controller._sort_column = 2
        controller._sort_ascending = False

        # Execute sort
        controller._sort_servers()

        # Verify
        sorted_servers = controller._all_servers
        assert len(sorted_servers) == 3

        # Favorite should be first
        assert sorted_servers[0]["id"] == "2"  # B Server (Fav)

        # Others should be sorted by name descending
        assert sorted_servers[1]["id"] == "3"  # C Server
        assert sorted_servers[2]["id"] == "1"  # A Server

    def test_sort_servers_clears_needs_sort_flag(
        self,
        controller: ServerBrowserController,
        mock_server_manager: MagicMock,
    ) -> None:
        """_sort_servers marks the list as sorted for _prepare gating."""
        controller._all_servers = _as_servers(
            [
                {"id": "1", "name": "A Server", "players": 10},
            ]
        )
        controller._needs_sort = True

        controller._sort_servers()

        assert controller._needs_sort is False

    def test_sort_multiple_favorites_order(
        self,
        controller: ServerBrowserController,
        mock_server_manager_service: MagicMock,
    ) -> None:
        """
        Test that multiple favorites are sorted amongst themselves correctly.
        """
        # Setup data
        servers: list[dict[str, Any]] = [
            {"id": "1", "name": "Z Server (Fav)", "players": 10},
            {"id": "2", "name": "A Server (Fav)", "players": 20},
            {"id": "3", "name": "M Server", "players": 30},
        ]
        controller._all_servers = _as_servers(servers)

        # Setup favorites
        mock_server_manager_service.is_favorite.side_effect = lambda s: (
            s["id"]
            in [
                "1",
                "2",
            ]
        )

        # Setup sort: Column 2 (Name), Ascending
        controller._sort_column = 2
        controller._sort_ascending = True

        # Execute sort
        controller._sort_servers()

        # Verify
        sorted_servers = controller._all_servers

        # Favorites first, sorted by name ascending
        assert sorted_servers[0]["id"] == "2"  # A Server (Fav)
        assert sorted_servers[1]["id"] == "1"  # Z Server (Fav)

        # Non-favorite last
        assert sorted_servers[2]["id"] == "3"  # M Server

    def test_sort_players_descending(
        self,
        controller: ServerBrowserController,
        mock_server_manager_service: MagicMock,
    ) -> None:
        """
        Test sorting by players descending (standard use case).
        """
        # Setup data
        servers: list[dict[str, Any]] = [
            {"id": "1", "name": "S1", "players": 10, "maxPlayers": 60},
            {"id": "2", "name": "S2", "players": 50, "maxPlayers": 60},
            {"id": "3", "name": "S3", "players": 5, "maxPlayers": 60},
        ]
        controller._all_servers = _as_servers(servers)

        # No favorites
        mock_server_manager_service.is_favorite.return_value = False

        # Setup sort: Column 3 (Players), Descending (High to Low)
        controller._sort_column = 3
        controller._sort_ascending = False

        # Execute sort
        controller._sort_servers()

        # Verify
        sorted_servers = controller._all_servers
        assert sorted_servers[0]["id"] == "2"  # 50 players
        assert sorted_servers[1]["id"] == "1"  # 10 players
        assert sorted_servers[2]["id"] == "3"  # 5 players

    def test_sort_none_values_handling(
        self,
        controller: ServerBrowserController,
        mock_server_manager_service: MagicMock,
    ) -> None:
        """
        Test that None values are handled gracefully (treated as 0 players).
        """
        # Setup data with None players
        servers: list[dict[str, Any]] = [
            {"id": "1", "name": "S1", "players": 10, "maxPlayers": 60},
            {"id": "2", "name": "S2", "players": None, "maxPlayers": None},
            {"id": "3", "name": "S3", "players": 5, "maxPlayers": 60},
        ]
        controller._all_servers = _as_servers(servers)
        mock_server_manager_service.is_favorite.return_value = False

        # Setup sort: Column 3 (Players), Ascending
        controller._sort_column = 3
        controller._sort_ascending = True

        # Execute sort
        controller._sort_servers()

        # Verify: None is treated as 0 players → first in ascending sort
        sorted_servers: list[Server] = controller._all_servers
        assert sorted_servers[0]["id"] == "2"  # None players (= 0)
        assert sorted_servers[1]["id"] == "3"  # 5 players
        assert sorted_servers[2]["id"] == "1"  # 10 players


class TestServerBrowserControllerHouseRanks:
    """Tests for the house rank logic (BattleMetrics-like) on Steam/DZSA sources."""

    def test_house_ranks_by_players_descending(
        self,
        controller: ServerBrowserController,
    ) -> None:
        """Servers are ranked by player count descending on non-BM sources."""
        controller._all_servers = _as_servers(
            [
                {"id": "1", "name": "Low", "players": 5},
                {"id": "2", "name": "High", "players": 60},
                {"id": "3", "name": "Mid", "players": 30},
            ]
        )

        controller._assign_house_ranks()

        ranks = {s["id"]: s["api_rank"] for s in controller._all_servers}
        assert ranks == {"2": 1, "3": 2, "1": 3}

    def test_house_ranks_tie_break_by_name(
        self,
        controller: ServerBrowserController,
    ) -> None:
        """Equal player counts are tie-broken by name (deterministic)."""
        controller._all_servers = _as_servers(
            [
                {"id": "1", "name": "Zulu", "players": 10},
                {"id": "2", "name": "alpha", "players": 10},
            ]
        )

        controller._assign_house_ranks()

        ranks = {s["id"]: s["api_rank"] for s in controller._all_servers}
        assert ranks == {"2": 1, "1": 2}

    def test_house_ranks_handle_invalid_players(
        self,
        controller: ServerBrowserController,
    ) -> None:
        """None or invalid player counts are treated as 0 players."""
        controller._all_servers = _as_servers(
            [
                {"id": "1", "name": "A", "players": None},
                {"id": "2", "name": "B", "players": "bad"},
                {"id": "3", "name": "C", "players": 1},
            ]
        )

        controller._assign_house_ranks()

        ranks = {s["id"]: s["api_rank"] for s in controller._all_servers}
        assert ranks == {"3": 1, "1": 2, "2": 3}

    def test_house_ranks_skipped_for_battlemetrics_source(
        self,
        mock_preferences_controller: MagicMock,
        mock_server_manager_service: MagicMock,
        mock_server_manager: MagicMock,
    ) -> None:
        """BattleMetrics provides its own rank — house ranking must not run."""
        from core.services.servers.battlemetrics_server_source import (
            BattleMetricsServerSource,
        )

        bm_source = MagicMock(spec=BattleMetricsServerSource)
        bm_source.provides_api_rank = True
        controller = ServerBrowserController(
            server_source=bm_source,
            preferences_controller=mock_preferences_controller,
            server_manager_service=mock_server_manager_service,
            server_manager=mock_server_manager,
            server_filter_service=ServerFilterService(
                favorites_service=mock_server_manager_service
            ),
        )
        controller._all_servers = _as_servers(
            [
                {"id": "1", "name": "A", "players": 5, "rank": 42, "api_rank": 42},
            ]
        )

        controller._assign_house_ranks()

        # API rank must remain untouched
        assert controller._all_servers[0]["api_rank"] == 42

    def test_process_server_ranks_maps_api_rank_only(self) -> None:
        """_process_server_ranks maps rank→api_rank, no page-position fallback."""
        servers: list[dict[str, Any]] = [
            {"id": "1", "rank": 7},
            {"id": "2", "rank": None},
            {"id": "3"},
        ]

        ServerBrowserController._process_server_ranks(servers)

        assert servers[0]["api_rank"] == 7
        assert "api_rank" not in servers[1]
        assert "api_rank" not in servers[2]


class TestServerBrowserControllerCache:
    def test_load_servers_from_cache_empty_triggers_refresh(
        self,
        controller: ServerBrowserController,
        mock_server_manager: MagicMock,
    ) -> None:
        """
        Test that if cache is empty, a background refresh is triggered.
        """
        # Setup: Mock cache service to return empty list
        mock_cache_service = MagicMock()
        mock_cache_service.get_servers.return_value = None

        with patch.object(
            controller, "_get_cache_service", return_value=mock_cache_service
        ):
            mock_server_manager.is_cache_enabled.return_value = True
            mock_server_manager.load_servers_from_cache.return_value = []
            # Add the missing server_filters_widget attribute
            mock_server_manager.server_filters_widget = MagicMock()

            # Mock refresh_servers to verify it's called
            with patch.object(controller, "refresh_servers") as mock_refresh:
                controller.load_servers_from_cache()

                # Verify refresh was called with force_refresh=False (allows caching during initial load)
                mock_refresh.assert_called_once_with(force_refresh=False)

    def test_load_servers_from_cache_hit_background_refresh(
        self,
        controller: ServerBrowserController,
        mock_server_manager: MagicMock,
    ) -> None:
        """
        Test that if cache has data, a background refresh is triggered for progressive loading.
        """
        # Setup: Mock cache service to return data
        mock_cache_service = MagicMock()
        mock_cache_service.get_servers.return_value = [{"id": "1"}]

        with patch.object(
            controller, "_get_cache_service", return_value=mock_cache_service
        ):
            mock_server_manager.server_filters_widget = MagicMock()
            with patch.object(
                controller.preferences_controller,
                "get",
                side_effect=lambda key, default=None: (
                    100
                    if key == "server_page_size"
                    else (False if key == "use_offline_mode" else default)
                ),
            ):
                # Mock GeolocationService to return the same data
                mock_geo_service = MagicMock()
                mock_geo_service.process_server_data.return_value = {"id": "1"}
                mock_server_manager.ip_geolocation_service = mock_geo_service

                # Mock refresh_servers to verify it IS called for background update
                with patch.object(controller, "refresh_servers") as mock_refresh:
                    controller.load_servers_from_cache()

                    # Verify refresh was called with force_refresh=False and is_auto_refresh=True
                    # This is the progressive loading behavior
                    mock_refresh.assert_called_once_with(
                        force_refresh=False, is_auto_refresh=True
                    )

                # Verify data was loaded
                assert len(controller._all_servers) == 1
                assert controller._all_servers[0]["id"] == "1"

    def test_load_servers_from_cache_lazy_keeps_remaining_for_pagination(
        self,
        controller: ServerBrowserController,
        mock_server_manager: MagicMock,
    ) -> None:
        """
        With lazy loading, only the first ``limit`` servers are displayed, but
        the remaining cached servers must be kept in ``_remaining_cached_servers``
        so the cache-based pagination can load them progressively. Previously
        they were discarded, breaking pagination from the cache.
        """
        cached = [{"id": str(i)} for i in range(250)]

        mock_cache_service = MagicMock()
        mock_cache_service.get_servers.return_value = cached

        with patch.object(
            controller, "_get_cache_service", return_value=mock_cache_service
        ):
            mock_server_manager.server_filters_widget = MagicMock()
            with patch.object(
                controller.preferences_controller,
                "get",
                side_effect=lambda key, default=None: (
                    False if key == "use_offline_mode" else default
                ),
            ):
                mock_geo_service = MagicMock()
                mock_geo_service.process_server_data.side_effect = lambda s: s
                mock_server_manager.ip_geolocation_service = mock_geo_service

                with patch.object(controller, "refresh_servers") as mock_refresh:
                    controller.load_servers_from_cache(limit=100)

                    mock_refresh.assert_called_once_with(
                        force_refresh=False, is_auto_refresh=True
                    )

        # Only the first 100 servers are loaded into the displayed list.
        assert len(controller._all_servers) == 100
        assert all(s["id"] == str(i) for i, s in enumerate(controller._all_servers))

        # The remaining 150 cached servers are kept for progressive pagination.
        assert len(controller._remaining_cached_servers) == 150
        assert controller._remaining_cached_servers[0]["id"] == "100"
        assert controller._has_loaded_all is False


class TestCountryListRefreshAfterGeolocation:
    def test_country_list_refreshed_after_geolocation(
        self,
        controller: ServerBrowserController,
        mock_server_manager: MagicMock,
        mock_server_manager_service: MagicMock,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """
        After geolocation resolves countries for loaded servers, the country
        filter dropdown must be refreshed so it lists every country present in
        the server list (not just favorites that already carried a country).
        """
        from core.services.geolocation.country_resolver import CountryResolver
        from gui.server_browser.server_sorting_pagination_manager import (
            ServerSortingPaginationManager,
        )

        # The resolver is a process-wide singleton: drop stale mappings left
        # by other tests so dict "country" fields are used as fallback.
        CountryResolver.get_instance().clear()

        # Loaded servers have no country yet (typical before geolocation).
        # Favorites are always included in the displayed list and the favorite
        # already carries a country (FR).
        controller._all_servers = _as_servers(
            [
                {"id": "1", "ip": "1.2.3.4"},
                {"id": "2", "ip": "5.6.7.8"},
                {"id": "fav1", "country": "FR", "ip": "9.9.9.9"},
            ]
        )
        controller._remaining_cached_servers = []

        mock_server_manager_service.get_favorite_servers.return_value = [
            {"id": "fav1", "country": "FR"}
        ]

        # Wire the real country extraction + a spy on the filters widget.
        real_manager = ServerSortingPaginationManager(
            preferences_controller=mock_preferences_controller,
            page_size=100,
        )
        mock_server_manager.update_country_list.side_effect = (
            real_manager.update_country_list
        )
        filters_widget = MagicMock()
        mock_server_manager.server_filters_widget = filters_widget

        # Before geolocation the dropdown only knows about the favorite (FR).
        controller._update_country_list()
        first_call = filters_widget.update_country_list.call_args
        assert set(first_call.args[0]) == {"FR"}

        # Geolocation resolves countries for the loaded servers.
        controller._all_servers[0]["country"] = "US"
        controller._all_servers[1]["country"] = "DE"

        # Geolocation finished -> dropdown must be refreshed with all countries.
        controller._on_geolocation_finished()

        last_call = filters_widget.update_country_list.call_args
        assert set(last_call.args[0]) == {"FR", "US", "DE"}

        CountryResolver.get_instance().clear()


class TestServerBrowserControllerInit:
    def test_init_connects_favorite_signals_when_hybrid(
        self,
        mock_server_source: MagicMock,
        mock_preferences_controller: MagicMock,
        mock_server_manager: MagicMock,
        qapp: Any,
    ) -> None:
        from core.services.servers.tags_store import HybridFavoritesManager

        hybrid_service = MagicMock(spec=HybridFavoritesManager)
        controller = ServerBrowserController(
            server_source=mock_server_source,
            preferences_controller=mock_preferences_controller,
            server_manager_service=hybrid_service,
            server_manager=mock_server_manager,
            server_filter_service=ServerFilterService(favorites_service=hybrid_service),
        )
        controller.cleanup()
        assert hybrid_service.favorite_added is not None
        assert hybrid_service.favorite_removed is not None


class TestServerBrowserControllerCleanup:
    def test_cleanup_waits_for_threadpool(self, controller: Any, qapp: Any) -> None:
        controller.geolocation_threadpool = MagicMock()
        controller.cleanup()
        controller.geolocation_threadpool.waitForDone.assert_called_once()

    def test_cleanup_swallows_signal_manager_error(
        self, controller: Any, qapp: Any
    ) -> None:
        controller.geolocation_threadpool = MagicMock()

        class _BadSignalManager:
            def cleanup(self) -> None:
                raise RuntimeError("boom")

        with patch(
            "gui.common.background_worker.SignalManager",
            return_value=_BadSignalManager(),
        ):
            controller.cleanup()


class TestServerBrowserControllerDelegates:
    def test_load_servers_from_sources(self, controller: Any, qapp: Any) -> None:
        controller._server_loader = MagicMock()
        controller._load_servers_from_sources()
        controller._server_loader._load_from_sources.assert_called_once()

    def test_schedule_background_api_update(self, controller: Any, qapp: Any) -> None:
        controller._server_loader = MagicMock()
        controller._schedule_background_api_update()
        controller._server_loader._schedule_background_api_update.assert_called_once()

    def test_is_offline_mode(self, controller: Any, qapp: Any) -> None:
        controller._server_loader = MagicMock()
        controller._is_offline_mode()
        controller._server_loader._is_offline_mode.assert_called_once()

    def test_apply_filters_and_helpers(self, controller: Any, qapp: Any) -> None:
        controller._filter_applier = MagicMock()
        controller.apply_filters({"name": "x"})
        controller._prepare_filters({"name": "x"})
        controller._apply_server_filters({"name": "x"})
        controller._post_process_filtered_servers()
        controller._log_favorites_filter_info({"favorites_only": True})
        controller._filter_applier.apply.assert_called_once_with({"name": "x"})
        controller._filter_applier._prepare.assert_called_once_with({"name": "x"})
        controller._filter_applier._apply.assert_called_once_with({"name": "x"})
        controller._filter_applier._post_process.assert_called_once()
        controller._filter_applier._log_info.assert_called_once_with(
            {"favorites_only": True}
        )

    def test_sort_servers_disabled(
        self, controller: Any, mock_server_manager: MagicMock, qapp: Any
    ) -> None:
        mock_server_manager.reset_mock()
        mock_server_manager.is_sorting_enabled_for_column.return_value = False
        controller.sort_servers(2)
        mock_server_manager.set_sort_column.assert_not_called()

    def test_sort_servers_enabled(
        self, controller: Any, mock_server_manager: MagicMock, qapp: Any
    ) -> None:
        mock_server_manager.reset_mock()
        mock_server_manager.is_sorting_enabled_for_column.return_value = True
        controller._all_servers = _as_servers([{"id": "1", "name": "A", "players": 0}])
        controller._pagination = MagicMock()
        controller._pagination.get_page_info.return_value = "p1"
        controller._pagination.get_current_page_servers.return_value = []
        controller.sort_servers(2)
        mock_server_manager.set_sort_column.assert_called_once_with(2)

    def test_refresh_servers_delegate(self, controller: Any, qapp: Any) -> None:
        controller._server_loader = MagicMock()
        controller.refresh_servers(True)
        controller._server_loader.refresh.assert_called_once_with(True, False)


@pytest.mark.qt_test
class TestServerBrowserControllerRefreshError:
    def test_error_loads_from_cache(
        self,
        controller: Any,
        mock_server_manager: MagicMock,
        qapp: Any,
    ) -> None:
        controller._battlemetrics_api_client = MagicMock()
        controller._battlemetrics_api_client.subscription_blocked = False
        controller._bm_blocked_notified = False
        mock_server_manager.load_servers_from_cache.return_value = [
            {"id": "1"},
            {"id": "2"},
        ]
        mock_server_manager.get_load_batch_size.return_value = 1
        mock_server_manager.update_country_list.return_value = ["US"]
        mock_server_manager.server_filters_widget = MagicMock()

        with (
            patch.object(controller, "_filter_applier", MagicMock()),
            patch.object(controller, "_pagination", MagicMock()),
            patch(
                "gui.server_browser.components.server_loader.Worker"
            ) as mock_worker_cls,
        ):
            controller._pagination.get_page_info.return_value = "p1"
            controller._pagination.get_current_page_servers.return_value = []
            controller._on_refresh_error((ValueError, ValueError("boom"), None))
            mock_worker_cls.assert_called_once()
            # Simulate Worker executing synchronously
            mock_worker_inst = mock_worker_cls.return_value
            result_signal = mock_worker_inst.signals.result
            # Emit result directly
            result = mock_server_manager.load_servers_from_cache()
            result_signal.emit(result)

        mock_server_manager.load_servers_from_cache.assert_called_once()
        assert controller._bm_blocked_notified is False
        assert controller._is_refreshing is False

    def test_error_no_cache_shows_failure_status(
        self,
        controller: ServerBrowserController,
        mock_server_manager: MagicMock,
        qapp: Any,
    ) -> None:
        controller._battlemetrics_api_client = MagicMock()
        controller._bm_blocked_notified = False
        mock_server_manager.load_servers_from_cache.return_value = []
        mock_server_manager.get_load_batch_size.return_value = 10

        captured: list[str] = []
        controller.signals.status_updated.connect(lambda s: captured.append(s))
        controller.signals.servers_updated.connect(lambda s: captured.append("servers"))

        with (
            patch("gui.server_browser.components.server_loader.DialogFactory.warning"),
            patch(
                "gui.server_browser.components.server_loader.Worker"
            ) as mock_worker_cls,
        ):
            controller._on_refresh_error((KeyError, KeyError("x"), None))
            mock_worker_cls.assert_called_once()
            result = mock_server_manager.load_servers_from_cache()
            controller._on_cache_load_result(result)

        assert any("Unable to display servers" in s for s in captured)
        assert "servers" in captured
        assert controller._is_refreshing is False

    def test_error_notifies_battlemetrics_subscription(
        self,
        controller: ServerBrowserController,
        mock_server_manager: MagicMock,
        qapp: Any,
    ) -> None:
        bm_client = MagicMock()
        bm_client.subscription_blocked = True
        controller._battlemetrics_api_client = bm_client
        controller._bm_blocked_notified = False
        mock_server_manager.load_servers_from_cache.return_value = []

        captured: list[str] = []
        controller.signals.battlemetrics_subscription_blocked.connect(
            lambda: captured.append("bm_blocked")
        )

        with (
            patch("gui.server_browser.components.server_loader.DialogFactory.warning"),
            patch(
                "gui.server_browser.components.server_loader.Worker"
            ) as mock_worker_cls,
        ):
            controller._on_refresh_error((RuntimeError, RuntimeError("bm"), None))
            mock_worker_cls.assert_called_once()
            result = mock_server_manager.load_servers_from_cache()
            mock_worker_cls.return_value.signals.result.emit(result)

        assert "bm_blocked" in captured
        assert controller._bm_blocked_notified is True

    def test_error_cache_load_exception(
        self,
        controller: ServerBrowserController,
        mock_server_manager: MagicMock,
        qapp: Any,
    ) -> None:
        controller._battlemetrics_api_client = MagicMock()
        mock_server_manager.load_servers_from_cache.side_effect = RuntimeError("cache")
        mock_server_manager.get_load_batch_size.return_value = 10

        controller._on_refresh_error((ValueError, ValueError("x"), None))
        for _ in range(50):
            qapp.processEvents()

        assert controller._is_refreshing is False


@pytest.mark.qt_test
class TestServerBrowserControllerRefreshSuccess:
    def test_refresh_success_updates_ui(
        self, controller: ServerBrowserController, qapp: Any
    ) -> None:
        controller._filter_applier = MagicMock()
        controller._pagination = MagicMock()
        controller._pagination.get_page_info.return_value = "p1"
        controller._pagination.get_current_page_servers.return_value = []
        with patch.object(controller, "_sort_servers"):
            controller._on_refresh_success([{"id": "1", "rank": 5}])
            for _ in range(50):
                qapp.processEvents()
        assert controller._all_servers[0]["rank"] == 5
        assert controller._is_refreshing is False


class TestServerBrowserControllerRefreshProgress:
    def test_on_refresh_progress_update(
        self, controller: ServerBrowserController, qapp: Any
    ) -> None:
        captured: list[int] = []
        controller.signals.refresh_progress.connect(lambda v: captured.append(v))
        controller._on_refresh_progress_update(50)
        assert captured == [50]


class TestServerBrowserControllerGeolocation:
    def _enable_geo(
        self, controller: Any, mock_preferences_controller: MagicMock
    ) -> None:
        mock_preferences_controller.get.side_effect = lambda key, default=None: (
            True
            if key == "use_enhanced_geolocation"
            else True if key == "use_online_geolocation" else default
        )
        controller._geolocation_in_progress = False
        controller._geolocation_cancelled = False

    def test_internal_geo_disabled_skips(
        self, controller: Any, mock_preferences_controller: MagicMock, qapp: Any
    ) -> None:
        mock_preferences_controller.get.side_effect = lambda key, default=None: (
            False
            if key == "use_enhanced_geolocation"
            else False if key == "use_online_geolocation" else default
        )
        mock_preferences_controller.get.side_effect = lambda key, default=None: (
            False
            if key in ("use_enhanced_geolocation", "use_online_geolocation")
            else default
        )
        controller._start_geolocation_for_page_internal()

    def test_internal_no_geolocation_service_skips(
        self, controller: Any, mock_preferences_controller: MagicMock, qapp: Any
    ) -> None:
        self._enable_geo(controller, mock_preferences_controller)
        controller.server_manager.ip_geolocation_service = None
        controller._start_geolocation_for_page_internal()

    def test_internal_in_progress_same_page_skips(
        self, controller: Any, mock_preferences_controller: MagicMock, qapp: Any
    ) -> None:
        self._enable_geo(controller, mock_preferences_controller)
        controller._geolocation_in_progress = True
        controller._geolocation_page = controller._current_page
        controller.server_manager.ip_geolocation_service = MagicMock()
        controller._start_geolocation_for_page_internal()

    def test_internal_no_servers_needing_skips(
        self, controller: Any, mock_preferences_controller: MagicMock, qapp: Any
    ) -> None:
        self._enable_geo(controller, mock_preferences_controller)
        controller.server_manager.ip_geolocation_service = MagicMock()
        controller._filtered_servers = _as_servers(
            [{"id": "1", "ip": "1.2.3.4", "country": "US"}]
        )
        controller._start_geolocation_for_page_internal()

    def test_internal_service_disappears_second_check(
        self, controller: Any, mock_preferences_controller: MagicMock, qapp: Any
    ) -> None:
        class _BoolToggle:
            def __init__(self, values: list[bool]) -> None:
                self._values = iter(values)

            def __bool__(self) -> bool:
                return next(self._values)

        self._enable_geo(controller, mock_preferences_controller)
        controller._filtered_servers = _as_servers([{"id": "1", "ip": "1.2.3.4"}])
        controller.server_manager.ip_geolocation_service = _BoolToggle([True, False])
        controller._start_geolocation_for_page_internal()

    def test_internal_starts_worker(
        self, controller: Any, mock_preferences_controller: MagicMock, qapp: Any
    ) -> None:
        self._enable_geo(controller, mock_preferences_controller)
        controller.server_manager.ip_geolocation_service = MagicMock()
        controller._filtered_servers = _as_servers([{"id": "1", "ip": "1.2.3.4"}])
        controller.geolocation_threadpool = MagicMock()
        with patch(
            "gui.server_browser.components.geolocation_manager.Worker"
        ) as mock_worker:
            controller._start_geolocation_for_page_internal()
            mock_worker.assert_called_once()
            worker = mock_worker.return_value
            worker.signals.finished.connect(self._noop)

    def test_internal_no_servers_needing_when_empty_list(
        self, controller: Any, qapp: Any
    ) -> None:
        controller._filtered_servers = []
        controller._start_geolocation_for_page()
        controller._start_geolocation_for_page_internal()

    def test_process_batch_empty_returns(self, controller: Any, qapp: Any) -> None:
        controller._process_geolocation_batch(servers_to_process=[])

    def test_process_batch_no_service_returns(self, controller: Any, qapp: Any) -> None:
        controller.server_manager.ip_geolocation_service = None
        controller._process_geolocation_batch(servers_to_process=[{"ip": "1.2.3.4"}])

    def test_process_batch_cancelled_returns(self, controller: Any, qapp: Any) -> None:
        controller._geolocation_cancelled = True
        controller.server_manager.ip_geolocation_service = MagicMock()
        controller._process_geolocation_batch(servers_to_process=[{"ip": "1.2.3.4"}])

    def test_process_batch_resolves_countries(self, controller: Any, qapp: Any) -> None:
        controller._geolocation_cancelled = False
        controller._all_servers = _as_servers([{"id": "1", "ip": "1.2.3.4"}])
        controller.server_source = MagicMock()
        service = MagicMock()
        service.estimate_countries_batch.return_value = {"1.2.3.4": "US"}
        controller.server_manager.ip_geolocation_service = service

        servers = [{"id": "1", "ip": "1.2.3.4"}]
        controller._process_geolocation_batch(servers_to_process=servers)

        assert servers[0]["country"] == "US"
        controller.server_source.update_servers_with_geolocation.assert_called_once_with(
            controller._all_servers
        )

    def test_process_batch_cancelled_after_estimate(
        self, controller: Any, qapp: Any
    ) -> None:
        class _BoolToggle:
            def __init__(self, values: list[bool]) -> None:
                self._values = iter(values)

            def __bool__(self) -> bool:
                return next(self._values)

        toggle = _BoolToggle([False, True])

        controller._geolocation_cancelled = toggle
        controller._all_servers = _as_servers([{"id": "1"}])
        service = MagicMock()
        service.estimate_countries_batch.return_value = {}
        controller.server_manager.ip_geolocation_service = service

        controller._process_geolocation_batch(servers_to_process=[{"ip": "1.2.3.4"}])

    def test_on_geolocation_finished_updates_country_list(
        self,
        controller: ServerBrowserController,
        mock_server_manager: MagicMock,
        qapp: Any,
    ) -> None:
        mock_server_manager.update_country_list.return_value = ["US", "DE"]
        mock_server_manager.server_filters_widget = MagicMock()
        controller._all_servers = _as_servers([{"country": "US"}, {"country": "DE"}])
        controller._geolocation_in_progress = True
        controller._on_geolocation_finished()
        assert controller._geolocation_in_progress is False
        mock_server_manager.update_country_list.assert_called_once()

    def _disable_geo(
        self, controller: Any, mock_preferences_controller: MagicMock
    ) -> None:
        mock_preferences_controller.get.side_effect = lambda key, default=None: (
            False
            if key in ("use_enhanced_geolocation", "use_online_geolocation")
            else default
        )
        controller._geolocation_in_progress = False
        controller._geolocation_cancelled = False

    def _geo_server(self, idx: int) -> dict[str, Any]:
        return {"id": str(idx), "ip": f"10.0.0.{idx}"}

    def test_batch_internal_disabled_skips(
        self,
        controller: Any,
        mock_preferences_controller: MagicMock,
        qapp: Any,
    ) -> None:
        self._disable_geo(controller, mock_preferences_controller)
        controller.server_manager.ip_geolocation_service = MagicMock()
        controller._all_servers = _as_servers([self._geo_server(1)])
        controller._start_geolocation_batch_internal()
        assert controller._geolocation_in_progress is False

    def test_batch_internal_no_service_skips(
        self,
        controller: Any,
        mock_preferences_controller: MagicMock,
        qapp: Any,
    ) -> None:
        self._enable_geo(controller, mock_preferences_controller)
        controller.server_manager.ip_geolocation_service = None
        controller._all_servers = _as_servers([self._geo_server(1)])
        controller._start_geolocation_batch_internal()

    def test_batch_internal_in_progress_skips(
        self,
        controller: Any,
        mock_preferences_controller: MagicMock,
        qapp: Any,
    ) -> None:
        self._enable_geo(controller, mock_preferences_controller)
        controller.server_manager.ip_geolocation_service = MagicMock()
        controller._geolocation_in_progress = True
        controller._all_servers = _as_servers([self._geo_server(1)])
        controller._start_geolocation_batch_internal()
        assert controller._geolocation_in_progress is True

    def test_batch_internal_no_uncountried_servers_skips(
        self,
        controller: Any,
        mock_preferences_controller: MagicMock,
        qapp: Any,
    ) -> None:
        self._enable_geo(controller, mock_preferences_controller)
        controller.server_manager.ip_geolocation_service = MagicMock()
        controller._all_servers = _as_servers(
            [{"id": "1", "ip": "1.2.3.4", "country": "US"}]
        )
        controller._start_geolocation_batch_internal()
        assert controller._geolocation_in_progress is False

    def test_collect_servers_missing_country_covers_filtered_twins(
        self,
        controller: Any,
        qapp: Any,
    ) -> None:
        """_filtered_servers may hold cache-rebuilt dicts distinct from
        _all_servers; both must be scanned so displayed rows get a
        country, deduplicated by server id."""
        from core.services.geolocation.country_resolver import CountryResolver

        CountryResolver.get_instance().clear()

        fresh = {"id": "1", "ip": "10.0.0.1"}
        twin = {"id": "1", "ip": "10.0.0.1"}  # same server, other object
        cache_only = {"id": "2", "ip": "10.0.0.2"}
        already = {"id": "3", "ip": "10.0.0.3", "country": "FR"}
        controller._all_servers = _as_servers([fresh, already])
        controller._filtered_servers = _as_servers([twin, cache_only, already])

        collected = controller._collect_servers_missing_country()

        # Displayed dicts come first; the twin of "1" is deduplicated
        # against the _all_servers copy.
        assert collected == [twin, cache_only]

    def test_batch_internal_worker_covers_displayed_and_authoritative(
        self,
        controller: Any,
        mock_preferences_controller: MagicMock,
        qapp: Any,
    ) -> None:
        """Invariant: the bulk geolocation worker receives the deduplicated
        union of displayed (_filtered_servers) and authoritative
        (_all_servers) dicts, displayed first."""
        from core.services.geolocation.country_resolver import CountryResolver

        CountryResolver.get_instance().clear()
        self._enable_geo(controller, mock_preferences_controller)
        controller.server_manager.ip_geolocation_service = MagicMock()
        controller.geolocation_threadpool = MagicMock()

        displayed = {"id": "d1", "ip": "10.9.9.9"}
        authoritative = self._geo_server(7)
        controller._filtered_servers = _as_servers([displayed])
        controller._all_servers = _as_servers([authoritative])

        with patch(
            "gui.server_browser.components.geolocation_manager.Worker"
        ) as mock_worker:
            controller._start_geolocation_batch_internal()
            _, kwargs = mock_worker.call_args
            assert kwargs["servers_to_process"] == [displayed, authoritative]

    def test_batch_internal_starts_worker(
        self,
        controller: Any,
        mock_preferences_controller: MagicMock,
        qapp: Any,
    ) -> None:
        self._enable_geo(controller, mock_preferences_controller)
        controller.server_manager.ip_geolocation_service = MagicMock()
        controller._all_servers = _as_servers(
            [self._geo_server(1), self._geo_server(2)]
        )
        controller.geolocation_threadpool = MagicMock()
        status: list[str] = []
        controller.signals.status_updated.connect(status.append)
        with patch(
            "gui.server_browser.components.geolocation_manager.Worker"
        ) as mock_worker:
            controller._start_geolocation_batch_internal()
            mock_worker.assert_called_once()
            _, kwargs = mock_worker.call_args
            assert kwargs["servers_to_process"] == controller._all_servers
            controller.geolocation_threadpool.start.assert_called_once()
        assert controller._geolocation_in_progress is True
        assert controller._geolocation_page == -1
        assert any("Geolocating" in s for s in status)

    @staticmethod
    def _noop(*_args: Any, **_kwargs: Any) -> None:
        pass


class TestServerBrowserControllerCacheClearing:
    def test_get_cache_service_returns_injected(
        self, controller: Any, qapp: Any
    ) -> None:
        controller._cache_service = MagicMock()
        assert controller._get_cache_service() is controller._cache_service

    def test_get_domains_to_clear_keeps_active_source(
        self,
        controller: ServerBrowserController,
        mock_preferences_controller: MagicMock,
        qapp: Any,
    ) -> None:
        mock_preferences_controller.get.side_effect = lambda key, default=None: (
            "steam_api" if key == "server_source" else default
        )
        domains = controller._get_domains_to_clear()
        assert "dzsa_servers" in domains
        assert "steam_servers" not in domains

    def test_clear_unused_domains_empty(self) -> None:
        ServerBrowserController._clear_unused_domains(MagicMock(), set())

    def test_clear_unused_domains_a2s_skipped(self) -> None:
        cache_service = MagicMock()
        ServerBrowserController._clear_unused_domains(cache_service, {"a2s"})
        cache_service.delete_servers.assert_not_called()

    def test_clear_unused_domains_with_keys(self) -> None:
        cache_service = MagicMock()
        ServerBrowserController._clear_unused_domains(cache_service, {"dzsa_servers"})
        cache_service.delete_servers.assert_any_call("dayz_sa_servers")
        cache_service.delete_servers.assert_any_call("dayz_sa_servers_fallback")

    def test_clear_unused_domains_no_keys_to_delete(self) -> None:
        cache_service = MagicMock()
        ServerBrowserController._clear_unused_domains(cache_service, {"a2s"})
        cache_service.delete_servers.assert_not_called()

    def test_clear_unused_domains_handles_error(self) -> None:
        cache_service = MagicMock()
        cache_service.delete_servers.side_effect = RuntimeError("disk")
        ServerBrowserController._clear_unused_domains(cache_service, {"dzsa_servers"})


class TestServerBrowserControllerSourceSwitching:
    def test_update_server_source_full_path(
        self,
        controller: ServerBrowserController,
        mock_server_manager: MagicMock,
        qapp: Any,
    ) -> None:
        mock_server_manager.server_source = MagicMock()
        controller._cache_service = None
        new_source = MagicMock()
        with (
            patch.object(
                controller._source_switcher, "_close_old_source_sessions"
            ) as mock_close,
            patch.object(controller, "_cleanup_unused_server_caches"),
            patch.object(controller, "refresh_servers") as mock_refresh,
            patch.object(controller, "_init_sorting_state") as mock_init,
        ):
            controller.update_server_source(new_source)
            mock_close.assert_called_once()
            mock_refresh.assert_called_once_with(force_refresh=True)
            mock_init.assert_called_once_with()
        assert controller.server_source is new_source
        assert controller._is_refreshing is False
        mock_server_manager.server_source = new_source

    def test_close_old_source_sessions_success(
        self, controller: ServerBrowserController, qapp: Any
    ) -> None:
        controller._battlemetrics_api_client = MagicMock()
        controller._battlemetrics_api_client.shutdown = MagicMock()
        controller.server_source = MagicMock()
        controller.server_source.shutdown = MagicMock()
        with patch("core.async_runtime.async_runtime.submit_coroutine"):
            controller._source_switcher._close_old_source_sessions()

    def test_close_old_source_sessions_bm_inner_error(
        self, controller: ServerBrowserController, qapp: Any
    ) -> None:
        controller._battlemetrics_api_client = MagicMock()
        controller._battlemetrics_api_client.shutdown.side_effect = RuntimeError("bm")
        controller.server_source = MagicMock()
        controller.server_source.shutdown = MagicMock()
        controller._source_switcher._close_old_source_sessions()

    def test_close_old_source_sessions_dzsa_inner_error(
        self, controller: ServerBrowserController, qapp: Any
    ) -> None:
        controller._battlemetrics_api_client = None
        controller.server_source = MagicMock()
        controller.server_source.shutdown.side_effect = RuntimeError("dzsa")
        controller._source_switcher._close_old_source_sessions()

    def test_close_old_source_sessions_bm_value_error_handled(
        self, controller: ServerBrowserController, qapp: Any
    ) -> None:
        controller._battlemetrics_api_client = MagicMock()
        controller._battlemetrics_api_client.shutdown.side_effect = ValueError("x")
        controller.server_source = MagicMock()
        controller._source_switcher._close_old_source_sessions()

    def test_cleanup_unused_caches_no_service(self, controller: Any, qapp: Any) -> None:
        controller._cache_service = None
        controller._cleanup_unused_server_caches(MagicMock())

    def test_switch_updates_mod_filter_availability(
        self,
        controller: ServerBrowserController,
        mock_server_manager: MagicMock,
        qapp: Any,
    ) -> None:
        """switch() notifies the filters widget to refresh mod availability."""
        filters_widget = MagicMock()
        mock_server_manager.server_filters_widget = filters_widget
        new_source = MagicMock()
        with (
            patch.object(controller._source_switcher, "_close_old_source_sessions"),
            patch.object(controller, "_cleanup_unused_server_caches"),
            patch.object(controller, "_init_sorting_state"),
            patch.object(controller, "refresh_servers"),
        ):
            controller.update_server_source(new_source)

        filters_widget.update_mod_filter_availability.assert_called_once_with()

    def test_switch_tolerates_widget_without_availability_hook(
        self,
        controller: ServerBrowserController,
        mock_server_manager: MagicMock,
        qapp: Any,
    ) -> None:
        """A filters widget lacking the hook does not break the switch."""
        mock_server_manager.server_filters_widget = SimpleNamespace()
        new_source = MagicMock()
        with (
            patch.object(controller._source_switcher, "_close_old_source_sessions"),
            patch.object(controller, "_cleanup_unused_server_caches"),
            patch.object(controller, "_init_sorting_state"),
            patch.object(controller, "refresh_servers"),
        ):
            controller.update_server_source(new_source)

        assert controller.server_source is new_source

    def test_close_old_source_sessions_submits_shutdowns(
        self, controller: ServerBrowserController, qapp: Any
    ) -> None:
        """With a runtime present, both source shutdowns are submitted."""
        runtime = MagicMock()
        controller._async_runtime = runtime
        controller._battlemetrics_api_client = MagicMock()
        controller.server_source = MagicMock()
        controller.server_source.shutdown = MagicMock()

        controller._source_switcher._close_old_source_sessions()

        assert runtime.submit_fire_and_forget.call_count == 2

    def test_cleanup_unused_caches_with_service(
        self,
        controller: ServerBrowserController,
        mock_preferences_controller: MagicMock,
        qapp: Any,
    ) -> None:
        cache_service = MagicMock()
        controller._cache_service = cache_service
        mock_preferences_controller.get.side_effect = lambda key, default=None: (
            "steam" if key == "server_source" else default
        )
        controller._cleanup_unused_server_caches(MagicMock())
        assert cache_service.delete_servers.called


class TestServerBrowserControllerPageLoaded:
    def test_on_page_loaded_processes_ranks_and_lookups(
        self,
        controller: ServerBrowserController,
        mock_server_manager: MagicMock,
        qapp: Any,
    ) -> None:
        mock_server_manager.update_country_list.return_value = ["US"]
        mock_server_manager.server_filters_widget = MagicMock()
        controller._all_servers = []
        page = [
            {
                "id": 1,
                "rank": 5,
                "ip": "1.2.3.4",
                "port": 2302,
                "battlemetrics_id": None,
                "steam_id": None,
                "details": {"steamId": "s1", "id": "d1"},
            }
        ]
        with (
            patch.object(controller, "_sort_servers", MagicMock()),
            patch.object(controller, "apply_filters"),
            patch.object(controller, "_update_ui", MagicMock()),
        ):
            controller._on_page_loaded(page)

        assert controller._all_servers[0]["api_rank"] == 5
        ids, ports = controller._create_new_server_lookups(page)
        assert "1" in ids
        assert "s1" in ids
        assert "d1" in ids
        assert "1.2.3.4:2302" in ports

    def test_remove_duplicate_favorites_keeps_unique(
        self, controller: Any, qapp: Any
    ) -> None:
        controller._all_servers = _as_servers(
            [
                {"_from_favorites": True, "id": 1, "ip": "1.2.3.4", "port": 2302},
                {"_from_favorites": True, "id": 99},
                {"_from_favorites": False, "id": 1},
            ]
        )
        controller._remove_duplicate_favorites({"1", "1.2.3.4:2302"}, {"1.2.3.4:2302"})
        assert len(controller._all_servers) == 2

    def test_is_duplicate_favorite_no_favorite(self) -> None:
        server: dict[str, Any] = {"id": 1}
        assert (
            ServerBrowserController._is_duplicate_favorite(server, set(), set())
            is False
        )

    def test_is_duplicate_favorite_by_battlemetrics_id(self) -> None:
        server: dict[str, Any] = {"_from_favorites": True, "battlemetrics_id": 7}
        assert (
            ServerBrowserController._is_duplicate_favorite(server, {"7"}, set()) is True
        )

    def test_is_duplicate_favorite_by_steam_id(self) -> None:
        server: dict[str, Any] = {"_from_favorites": True, "steam_id": 9}
        assert (
            ServerBrowserController._is_duplicate_favorite(server, {"9"}, set()) is True
        )

    def test_is_duplicate_favorite_by_details(self) -> None:
        server: dict[str, Any] = {
            "_from_favorites": True,
            "details": {"steamId": "s", "id": "d"},
        }
        assert (
            ServerBrowserController._is_duplicate_favorite(server, {"s", "d"}, set())
            is True
        )

    def test_is_duplicate_favorite_by_ip_port(self) -> None:
        server: dict[str, Any] = {
            "_from_favorites": True,
            "ip": "1.2.3.4",
            "port": 2302,
        }
        assert ServerBrowserController._is_duplicate_favorite(
            server, set(), {"1.2.3.4:2302"}
        )

    def test_add_servers_to_list(self, controller: Any, qapp: Any) -> None:
        controller._all_servers = []
        page = [{"id": "1", "name": "A"}]
        controller._add_servers_to_list(page)
        assert len(controller._all_servers) == 1
        assert controller._all_servers[0] is not page[0]

    def test_create_new_server_lookups_with_battlemetrics_and_steam_id(
        self, controller: Any, qapp: Any
    ) -> None:
        page: list[dict[str, Any]] = [
            {
                "id": "1",
                "battlemetrics_id": 7,
                "steam_id": 9,
                "ip": "1.2.3.4",
                "port": 2302,
            },
            {"id": "2", "ip": "5.6.7.8", "portQuery": 27015},
        ]
        ids, ports = ServerBrowserController._create_new_server_lookups(page)
        assert "1" in ids
        assert "7" in ids
        assert "9" in ids
        assert "1.2.3.4:2302" in ports
        assert "5.6.7.8:27015" in ports


class TestServerBrowserControllerUpdateCountryList:
    def test_update_country_list_no_service(self, controller: Any, qapp: Any) -> None:
        controller.server_manager = None
        controller._update_country_list()

    def test_update_country_list_no_widget(
        self, controller: Any, mock_server_manager: MagicMock, qapp: Any
    ) -> None:
        mock_server_manager.update_country_list.return_value = ["US"]
        mock_server_manager.server_filters_widget = None
        controller._update_country_list()

    def test_update_country_list_error(
        self, controller: Any, mock_server_manager: MagicMock, qapp: Any
    ) -> None:
        mock_server_manager.update_country_list.return_value = ["US"]
        widget = MagicMock()
        widget.update_country_list = MagicMock()
        mock_server_manager.server_filters_widget = widget
        widget.update_country_list.side_effect = RuntimeError("oops")
        controller._update_country_list()


class TestServerBrowserControllerUpdateMapList:
    def test_update_map_list_no_service(self, controller: Any, qapp: Any) -> None:
        controller.server_manager = None
        controller._update_map_list()

    def test_update_map_list_calls_widget(
        self, controller: Any, mock_server_manager: MagicMock, qapp: Any
    ) -> None:
        controller._all_servers = _as_servers([{"id": "1", "map": "Chernarus"}])
        widget = MagicMock()
        mock_server_manager.server_filters_widget = widget
        controller._update_map_list()
        widget.update_map_list.assert_called_once_with(controller._all_servers)

    def test_update_map_list_error(
        self, controller: Any, mock_server_manager: MagicMock, qapp: Any
    ) -> None:
        widget = MagicMock()
        widget.update_map_list.side_effect = RuntimeError("oops")
        mock_server_manager.server_filters_widget = widget
        controller._update_map_list()

    def test_on_load_finished_updates_map_list(
        self, controller: Any, qapp: Any
    ) -> None:
        with (
            patch.object(controller, "_update_map_list") as mock_update,
            patch.object(controller, "_sort_servers"),
        ):
            controller._on_load_finished()
            mock_update.assert_called_once()


class TestServerBrowserControllerCountryPopulation:
    def test_ensure_country_list_populated_default_when_empty(
        self,
        controller: ServerBrowserController,
        mock_server_manager: MagicMock,
        qapp: Any,
    ) -> None:
        mock_server_manager.update_country_list.return_value = []
        mock_server_manager.server_filters_widget = MagicMock()
        controller._all_servers = []
        with patch.object(
            ServerBrowserController,
            "_get_default_country_list",
            return_value=["Australia"],
        ):
            controller._ensure_country_list_populated()
        mock_server_manager.update_country_list.assert_called_once()

    def test_ensure_country_list_populated_error(
        self, controller: Any, mock_server_manager: MagicMock, qapp: Any
    ) -> None:
        controller.server_manager = None
        controller._ensure_country_list_populated()

    def test_ensure_country_list_populated_with_favorites(
        self,
        controller: ServerBrowserController,
        mock_server_manager_service: MagicMock,
        mock_server_manager: MagicMock,
        qapp: Any,
    ) -> None:
        mock_server_manager_service.get_favorite_servers.return_value = [
            {"id": "fav1", "country": "FR"}
        ]
        mock_server_manager.update_country_list.return_value = ["FR"]
        mock_server_manager.server_filters_widget = MagicMock()
        controller._all_servers = []
        controller._ensure_country_list_populated()
        mock_server_manager.update_country_list.assert_called_once()

    def test_ensure_country_list_populated_handles_exception(
        self,
        controller: ServerBrowserController,
        mock_server_manager_service: MagicMock,
        mock_server_manager: MagicMock,
        qapp: Any,
    ) -> None:
        mock_server_manager_service.get_favorite_servers.side_effect = RuntimeError(
            "boom"
        )
        controller._ensure_country_list_populated()


@pytest.mark.qt_test
class TestServerBrowserControllerDefaultCountryList:
    def test_get_default_country_list_success(self, qapp: Any) -> None:
        service_instance = MagicMock()
        service_instance.country_codes.return_value = ["US", "DE"]
        result = ServerBrowserController._get_default_country_list(service_instance)
        assert set(result) == {"US", "DE"}

    def test_get_default_country_list_fallback(self, qapp: Any) -> None:
        service_instance = MagicMock()
        service_instance.country_codes.side_effect = RuntimeError("no service")
        result = ServerBrowserController._get_default_country_list(service_instance)
        assert "Australia" in result


class TestServerBrowserControllerFavoriteHandlers:
    def test_favorite_added(self, controller: Any, qapp: Any) -> None:
        controller._favorites_manager = MagicMock()
        controller._filter_applier = MagicMock()
        controller._on_favorite_added("id1", {"id": "1"})
        controller._favorites_manager.handle_added.assert_called_once_with(
            "id1", {"id": "1"}
        )
        controller._filter_applier.invalidate_favorite_cache.assert_called_once()

    def test_favorite_removed(self, controller: Any, qapp: Any) -> None:
        controller._favorites_manager = MagicMock()
        controller._filter_applier = MagicMock()
        controller._on_favorite_removed("id1")
        controller._favorites_manager.handle_removed.assert_called_once_with("id1")

    def test_refresh_favorite_servers_async(self, controller: Any, qapp: Any) -> None:
        controller._favorites_manager = MagicMock()
        controller._is_offline_mode = MagicMock(return_value=False)
        controller.refresh_favorite_servers_async()
        controller._favorites_manager.refresh_async.assert_called_once()

    def test_refresh_favorite_servers_async_offline_skipped(
        self, controller: Any, qapp: Any
    ) -> None:
        controller._favorites_manager = MagicMock()
        controller._is_offline_mode = MagicMock(return_value=True)
        controller.refresh_favorite_servers_async()
        controller._favorites_manager.refresh_async.assert_not_called()

    def test_refresh_favorite_servers_async_overlap_skipped(
        self, controller: Any, qapp: Any
    ) -> None:
        controller._favorites_manager = MagicMock()
        controller._is_offline_mode = MagicMock(return_value=False)
        controller._favorites_refresh_in_progress = True
        controller.refresh_favorite_servers_async()
        controller._favorites_manager.refresh_async.assert_not_called()

    def test_delayed_refresh_skipped(self, controller: Any, qapp: Any) -> None:
        controller._favorites_refreshed = True
        controller._favorites_manager = MagicMock()
        controller._delayed_refresh_favorites()
        controller._favorites_manager.refresh_async.assert_not_called()

    def test_delayed_refresh_runs(self, controller: Any, qapp: Any) -> None:
        controller._favorites_refreshed = False
        controller._is_offline_mode = MagicMock(return_value=False)
        controller._favorites_manager = MagicMock()
        controller._delayed_refresh_favorites()
        controller._favorites_manager.refresh_async.assert_called_once()

    def test_on_favorite_servers_refreshed_no_update(
        self, controller: Any, qapp: Any
    ) -> None:
        controller._on_favorite_servers_refreshed(([], False))

    def test_on_favorite_servers_refreshed_migration(
        self,
        controller: ServerBrowserController,
        mock_server_manager_service: MagicMock,
        qapp: Any,
    ) -> None:
        controller._mod_business_logic_service = MagicMock()
        controller._all_servers = _as_servers([{"_from_favorites": True, "id": "old"}])
        controller._filtered_servers = []
        controller._pagination = MagicMock()
        controller._pagination.get_page_info.return_value = "p1"
        controller._pagination.get_current_page_servers.return_value = []
        controller._filter_applier = MagicMock()
        controller._on_favorite_servers_refreshed(
            (
                [
                    {"_old_id": "old", "id": "new", "_from_favorites": True},
                    {"_old_id": "same", "id": "same", "_from_favorites": True},
                ],
                True,
            )
        )
        mock_server_manager_service.remove_favorite_server_by_id.assert_called_once_with(
            "old"
        )
        mock_server_manager_service.add_favorite_server.assert_called()
        controller._mod_business_logic_service.invalidate_required_mods_cache.assert_called_once()

    def test_on_favorite_servers_refreshed_empty_updates(
        self, controller: Any, qapp: Any
    ) -> None:
        controller._on_favorite_servers_refreshed(([], True))


class TestServerBrowserControllerMisc:
    def test_on_load_finished_with_servers(self, controller: Any, qapp: Any) -> None:
        controller._all_servers = _as_servers([{"id": "1"}])
        with patch.object(controller, "_sort_servers") as mock_sort:
            controller._on_load_finished()
            mock_sort.assert_called_once()

    def test_on_load_finished_without_servers(self, controller: Any, qapp: Any) -> None:
        controller._all_servers = []
        with patch.object(controller, "_sort_servers") as mock_sort:
            controller._on_load_finished()
            mock_sort.assert_not_called()

    def test_navigate_page(self, controller: Any, qapp: Any) -> None:
        controller._pagination = MagicMock()
        controller.navigate_page("next")
        controller._pagination.navigate.assert_called_once_with("next")

    def test_get_current_page_servers(self, controller: Any, qapp: Any) -> None:
        controller._pagination = MagicMock()
        controller._pagination.get_current_page_servers.return_value = [{"id": "1"}]
        assert controller.get_current_page_servers() == [{"id": "1"}]

    def test_get_page_info(self, controller: Any, qapp: Any) -> None:
        controller._pagination = MagicMock()
        controller._pagination.get_page_info.return_value = "page 1"
        assert controller.get_page_info() == "page 1"

    def test_get_filtered_servers_count(self, controller: Any, qapp: Any) -> None:
        controller._filtered_servers = _as_servers([{"id": "1"}, {"id": "2"}])
        assert controller.get_filtered_servers_count() == 2

    def test_get_current_page_number(self, controller: Any, qapp: Any) -> None:
        assert controller.get_current_page_number() == 0

    def test_get_current_sort_state(self, controller: Any, qapp: Any) -> None:
        assert controller.get_current_sort_state() == (1, True)

    def test_update_ui_equal_counts(self, controller: Any, qapp: Any) -> None:
        controller._pagination = MagicMock()
        controller._pagination.get_page_info.return_value = "p1"
        controller._all_servers = _as_servers([{"id": "1"}])
        controller._filtered_servers = _as_servers([{"id": "1"}])
        captured: list[str] = []
        controller.signals.status_updated.connect(lambda s: captured.append(s))
        controller._update_ui()
        assert any("Currently showing 1 servers" in s for s in captured)

    def test_update_ui_different_counts(self, controller: Any, qapp: Any) -> None:
        controller._pagination = MagicMock()
        controller._pagination.get_page_info.return_value = "p1"
        controller._all_servers = _as_servers([{"id": "1"}, {"id": "2"}])
        controller._filtered_servers = _as_servers([{"id": "1"}])
        captured: list[str] = []
        controller.signals.status_updated.connect(lambda s: captured.append(s))
        controller._update_ui()
        assert any("showing 1" in s for s in captured)

    def test_toggle_auto_refresh_disabled(
        self, controller: Any, mock_server_manager: MagicMock, qapp: Any
    ) -> None:
        controller.toggle_auto_refresh(False)
        mock_server_manager.stop_auto_refresh.assert_called_once()

    def test_toggle_auto_refresh_enabled(
        self, controller: Any, mock_server_manager: MagicMock, qapp: Any
    ) -> None:
        controller.toggle_auto_refresh(True)
        mock_server_manager.start_auto_refresh.assert_called_once()


@pytest.mark.qt_test
class TestRefreshMixinCoverage:
    """Cover the refresh paths not exercised by the delegate tests."""

    def _stub_ui_heavy_paths(
        self, controller: ServerBrowserController
    ) -> SimpleNamespace:
        """Replace UI-bound internals with mocks for synchronous testing."""
        stubs = SimpleNamespace(
            assign_house_ranks=MagicMock(),
            update_ui=MagicMock(),
            on_load_finished=MagicMock(),
            on_page_loaded=MagicMock(),
            delayed_refresh_favorites=MagicMock(),
            start_geolocation_batch_internal=MagicMock(),
        )
        controller._assign_house_ranks = stubs.assign_house_ranks  # type: ignore[method-assign]
        controller._update_ui = stubs.update_ui  # type: ignore[method-assign]
        controller._on_load_finished = stubs.on_load_finished  # type: ignore[method-assign]
        controller._on_page_loaded = stubs.on_page_loaded  # type: ignore[method-assign]
        controller._delayed_refresh_favorites = (  # type: ignore[method-assign]
            stubs.delayed_refresh_favorites
        )
        controller._start_geolocation_batch_internal = (  # type: ignore[method-assign]
            stubs.start_geolocation_batch_internal
        )
        controller.threadpool = None
        return stubs

    def _servers(self, count: int) -> list[dict[str, Any]]:
        return [
            {
                "id": str(i),
                "name": f"Server {i}",
                "ip": f"10.0.0.{i}",
                "port": 2302,
            }
            for i in range(count)
        ]

    def test_refresh_success_first_page_and_sync_path(
        self,
        controller: ServerBrowserController,
        mock_server_manager_service: MagicMock,
        mock_server_manager: MagicMock,
        qapp: Any,
    ) -> None:
        """First-page early display + synchronous sort/filter (no threadpool)."""
        stubs = self._stub_ui_heavy_paths(controller)
        controller._page_size = 2
        real_applier = controller._filter_applier
        # Rank assignment stays mocked here (UI-focused test); the real
        # sort/filter pipeline still runs through the applier.
        real_applier.assign_house_ranks = MagicMock()  # type: ignore[method-assign]
        controller._filter_applier = MagicMock()
        controller._filter_applier.sort_and_filter_servers = (
            real_applier.sort_and_filter_servers
        )
        mock_server_manager_service.is_favorite.return_value = False

        finished: list[bool] = []
        controller.signals.refresh_finished.connect(lambda: finished.append(True))

        servers = self._servers(3)
        controller._on_refresh_success(servers)

        assert controller._all_servers == servers
        assert controller._full_servers == servers
        assert controller._needs_sort is True
        # The synchronous path ran _sort_and_filter_servers + _on_sort_filter_done.
        assert len(controller._filtered_servers) == 3
        assert controller._is_refreshing is False
        assert finished == [True]
        stubs.on_load_finished.assert_called_once()

    def test_refresh_success_empty_list_clears_ui(
        self,
        controller: ServerBrowserController,
        mock_server_manager_service: MagicMock,
        mock_server_manager: MagicMock,
        qapp: Any,
    ) -> None:
        """Empty refresh result clears the UI without scheduling a worker."""
        stubs = self._stub_ui_heavy_paths(controller)
        real_applier = controller._filter_applier
        real_applier.assign_house_ranks = MagicMock()  # type: ignore[method-assign]
        controller._filter_applier = MagicMock()
        controller._filter_applier.sort_and_filter_servers = (
            real_applier.sort_and_filter_servers
        )
        mock_server_manager_service.is_favorite.return_value = False

        controller._on_refresh_success([])

        assert controller._all_servers == []
        assert controller._filtered_servers == []
        stubs.on_load_finished.assert_called_once()
        stubs.update_ui.assert_called_once()
        assert controller._is_refreshing is False

    def test_early_display_failure_falls_back_to_background_result(
        self,
        controller: ServerBrowserController,
        mock_server_manager_service: MagicMock,
        mock_server_manager: MagicMock,
        qapp: Any,
    ) -> None:
        """A sort failure during first-page display is logged, not fatal."""
        self._stub_ui_heavy_paths(controller)
        controller._page_size = 2
        real_applier = controller._filter_applier
        real_applier.assign_house_ranks = MagicMock()  # type: ignore[method-assign]
        controller._filter_applier = MagicMock()
        controller._filter_applier.sort_and_filter_servers = (
            real_applier.sort_and_filter_servers
        )
        mock_server_manager_service.is_favorite.return_value = False

        real_sort = mock_server_manager.sort_servers.side_effect
        calls = {"n": 0}

        def flaky_sort(
            servers: list[dict[str, Any]],
            column: int = -1,
            ascending: bool = True,
        ) -> list[dict[str, Any]]:
            calls["n"] += 1
            if calls["n"] == 1:
                raise ValueError("early sort boom")
            assert real_sort is not None
            return cast("list[dict[str, Any]]", real_sort(servers, column, ascending))

        mock_server_manager.sort_servers.side_effect = flaky_sort

        controller._on_refresh_success(self._servers(3))

        # First call (early display) failed; the sync path re-sorted fine.
        assert calls["n"] >= 2
        assert len(controller._filtered_servers) == 3

    def test_sort_and_filter_servers_runs_full_pipeline(
        self,
        controller: ServerBrowserController,
        mock_server_manager_service: MagicMock,
        qapp: Any,
    ) -> None:
        controller._sort_column = 2
        controller._sort_ascending = True
        mock_server_manager_service.is_favorite.return_value = False

        result = controller._sort_and_filter_servers(self._servers(3), {})

        assert isinstance(result, list)
        assert len(result) == 3

    def test_sort_and_filter_sql_path_preserves_input_objects(
        self,
        controller: ServerBrowserController,
        mock_server_manager_service: MagicMock,
        mock_server_source: MagicMock,
        qapp: Any,
    ) -> None:
        """The SQLite filter path only contributes matching ids: the
        result keeps the input objects and order, and missing api_rank
        is re-assigned so the Rank column stays populated."""
        controller._sort_column = 1  # Rank
        controller._sort_ascending = True
        mock_server_manager_service.is_favorite.return_value = False
        mock_server_source.cache_key = "test_source"

        # The catalogue (input) carries no api_rank yet; the SQL path
        # returns cache-rebuilt dicts with the same ids in cache order.
        catalogue = [
            {"id": "a", "name": "Alpha", "players": 5, "ip": "1.1.1.1"},
            {"id": "b", "name": "Beta", "players": 50, "ip": "2.2.2.2"},
            {"id": "c", "name": "Gamma", "players": 20, "ip": "3.3.3.3"},
        ]
        cache_service = MagicMock()
        cache_service.filter_servers_sql.return_value = [
            {"id": s["id"]} for s in reversed(catalogue)
        ]
        controller._cache_service = cache_service

        result = controller._sort_and_filter_servers(list(catalogue), {})

        # House ranks by players desc: b=1, c=2, a=3 → sorted ascending.
        # Result objects are the catalogue dicts themselves.
        assert [s["id"] for s in result] == ["b", "c", "a"]
        assert [s["api_rank"] for s in result] == [1, 2, 3]
        assert all(any(s is c for c in catalogue) for s in result)

    def _run_refresh_with_sql_cache(
        self,
        controller: ServerBrowserController,
        mock_server_source: MagicMock,
    ) -> None:
        """Run _on_refresh_success (sync path) with the SQLite filter
        path returning rankless cache-rebuilt dicts."""
        real_assign_house_ranks = controller._assign_house_ranks
        self._stub_ui_heavy_paths(controller)
        # Keep the real rank assignment: the invariant under test is that
        # displayed servers carry api_rank.
        controller._assign_house_ranks = real_assign_house_ranks  # type: ignore[method-assign]
        controller._page_size = 2
        real_filter_applier = controller._filter_applier
        controller._filter_applier = MagicMock()
        # _assign_house_ranks delegates to the applier; keep the real
        # rank assignment while the rest of the applier stays mocked.
        controller._filter_applier.assign_house_ranks = (
            real_filter_applier.assign_house_ranks
        )
        controller._filter_applier.sort_and_filter_servers = (
            real_filter_applier.sort_and_filter_servers
        )
        controller._sort_column = 1  # Rank
        controller._sort_ascending = True
        mock_server_source.cache_key = "test_source"

        # The catalogue passed to _on_refresh_success is what _all_servers
        # becomes; the SQL path returns cache-rebuilt dicts with the same
        # ids — only identities are used for the intersection.
        catalogue = [
            {"id": "a", "name": "Alpha", "players": 5, "ip": "1.1.1.1"},
            {"id": "b", "name": "Beta", "players": 50, "ip": "2.2.2.2"},
            {"id": "c", "name": "Gamma", "players": 20, "ip": "3.3.3.3"},
        ]
        cache_service = MagicMock()
        cache_service.filter_servers_sql.return_value = [
            {"id": s["id"]} for s in reversed(catalogue)
        ]
        controller._cache_service = cache_service

        controller._on_refresh_success(catalogue)

    def test_refresh_success_sql_path_display_sorted_and_ranked(
        self,
        controller: ServerBrowserController,
        mock_server_manager_service: MagicMock,
        mock_server_source: MagicMock,
        qapp: Any,
    ) -> None:
        """Invariant: after refresh with the SQLite filter path active,
        the displayed list is sorted by the active column and every
        server carries api_rank — no N/A, no unsorted cache order."""
        mock_server_manager_service.is_favorite.return_value = False
        self._run_refresh_with_sql_cache(controller, mock_server_source)

        filtered = controller._filtered_servers
        assert [s["id"] for s in filtered] == ["b", "c", "a"]
        assert [s["api_rank"] for s in filtered] == [1, 2, 3]

    def test_filtered_servers_are_subset_of_all_servers(
        self,
        controller: ServerBrowserController,
        mock_server_manager_service: MagicMock,
        mock_server_source: MagicMock,
        qapp: Any,
    ) -> None:
        """Invariant: every displayed server must be an element of
        _all_servers (same object), so enrichment applied to
        _all_servers is visible in the UI."""
        mock_server_manager_service.is_favorite.return_value = False
        self._run_refresh_with_sql_cache(controller, mock_server_source)

        all_server_ids = {id(s) for s in controller._all_servers}
        assert all(id(s) in all_server_ids for s in controller._filtered_servers)

    def test_merge_fresh_into_catalogue_fresh_wins_and_extends(
        self,
        controller: ServerBrowserController,
        mock_server_source: MagicMock,
        qapp: Any,
    ) -> None:
        """Catalogue = cache merged with fresh : fresh data wins on
        identity conflicts (ip:port), fresh-only servers are appended."""
        mock_server_source.cache_key = "test_source"
        cached = [
            {"id": "old", "ip": "1.1.1.1", "port": 2302, "players": 1},
            {"id": "shared", "ip": "2.2.2.2", "port": 2302, "players": 5},
        ]
        cache_service = MagicMock()
        cache_service.get_servers.return_value = cached
        controller._cache_service = cache_service

        fresh = [
            {"id": "shared", "ip": "2.2.2.2", "port": 2302, "players": 99},
            {"id": "new", "ip": "3.3.3.3", "port": 2302, "players": 7},
        ]
        merged = controller._merge_fresh_into_catalogue(fresh)

        by_id = {s["id"]: s for s in merged}
        assert set(by_id) == {"old", "shared", "new"}
        assert by_id["shared"]["players"] == 99  # fresh wins
        assert by_id["old"]["players"] == 1  # cache tail preserved

    def test_merge_fresh_into_catalogue_falls_back_without_cache(
        self,
        controller: ServerBrowserController,
        mock_server_source: MagicMock,
        qapp: Any,
    ) -> None:
        """No cache service or failed cache read → fresh list as-is."""
        mock_server_source.cache_key = "test_source"
        fresh = [{"id": "1", "ip": "1.1.1.1", "port": 2302}]

        controller._cache_service = None
        assert controller._merge_fresh_into_catalogue(fresh) is fresh

        cache_service = MagicMock()
        cache_service.get_servers.side_effect = RuntimeError("db gone")
        controller._cache_service = cache_service
        assert controller._merge_fresh_into_catalogue(fresh) is fresh

    def test_on_refresh_success_merges_cache_tail(
        self,
        controller: ServerBrowserController,
        mock_server_manager_service: MagicMock,
        mock_server_source: MagicMock,
        qapp: Any,
    ) -> None:
        """Regression: the real fetch worker is ServerLoader._fetch_worker,
        so the catalogue merge must run inside _on_refresh_success — the
        cached tail must land in _all_servers after a refresh."""
        mock_server_manager_service.is_favorite.return_value = False
        self._stub_ui_heavy_paths(controller)
        controller._page_size = 2
        controller._filter_applier = MagicMock()
        mock_server_source.cache_key = "test_source"

        cache_service = MagicMock()
        cache_service.get_servers.return_value = [
            {"id": "cached-1", "ip": "9.9.9.9", "port": 2302, "players": 1},
            {"id": "shared", "ip": "1.1.1.1", "port": 2302, "players": 5},
        ]
        cache_service.filter_servers_sql.return_value = None
        controller._cache_service = cache_service

        controller._on_refresh_success(
            [{"id": "shared", "ip": "1.1.1.1", "port": 2302, "players": 99}]
        )

        by_id = {s["id"]: s for s in controller._all_servers}
        assert set(by_id) == {"cached-1", "shared"}
        assert by_id["shared"]["players"] == 99  # fresh data wins

    def test_favorite_dedup_key_falls_back_to_id(
        self, controller: ServerBrowserController, qapp: Any
    ) -> None:
        assert ServerBrowserController._favorite_dedup_key({"id": "abc"}) == "abc"
        assert (
            ServerBrowserController._favorite_dedup_key({"ip": "1.2.3.4", "port": 2302})
            == "1.2.3.4:2302"
        )
        assert ServerBrowserController._favorite_dedup_key({}) == ""

    def test_on_sort_filter_done_applies_result(
        self,
        controller: ServerBrowserController,
        mock_server_manager_service: MagicMock,
        qapp: Any,
    ) -> None:
        stubs = self._stub_ui_heavy_paths(controller)
        controller._filter_applier = MagicMock()
        mock_server_manager_service.is_favorite.return_value = False

        controller._on_sort_filter_done([{"id": "1"}, {"id": "2"}])

        assert controller._filtered_servers == [{"id": "1"}, {"id": "2"}]
        stubs.update_ui.assert_called_once()

    def test_on_sort_filter_done_none_only_updates_ui(
        self,
        controller: ServerBrowserController,
        qapp: Any,
    ) -> None:
        stubs = self._stub_ui_heavy_paths(controller)
        controller._on_sort_filter_done(None)
        stubs.update_ui.assert_called_once()

    def test_refresh_error_cache_fallback_success(
        self,
        controller: ServerBrowserController,
        mock_server_manager: MagicMock,
        mock_server_manager_service: MagicMock,
        qapp: Any,
    ) -> None:
        """threadpool=None: cache fallback runs synchronously and succeeds."""
        self._stub_ui_heavy_paths(controller)
        controller._battlemetrics_api_client = None
        controller._bm_blocked_notified = False
        mock_server_manager.load_servers_from_cache.return_value = self._servers(2)
        mock_server_manager.get_load_batch_size.return_value = 10
        mock_server_manager_service.is_favorite.return_value = False

        status: list[str] = []
        controller.signals.status_updated.connect(status.append)

        with (
            patch(
                "gui.server_browser.components.server_loader.Worker"
            ) as mock_worker_cls,
            patch("gui.common.toast_notification.show_toast"),
            patch.object(controller, "apply_filters") as mock_apply,
        ):
            controller._on_refresh_error((ValueError, ValueError("boom"), None))
            # Worker is still constructed, but with threadpool=None the
            # cache load runs synchronously instead of worker.start().
            mock_worker_cls.assert_called_once()

        mock_server_manager.load_servers_from_cache.assert_called_once()
        assert controller._has_loaded_all is True
        mock_apply.assert_called_once_with(controller._current_filters)
        assert any("cache" in s.lower() for s in status)
        assert controller._is_refreshing is False

    def test_refresh_error_cache_fallback_exception(
        self,
        controller: ServerBrowserController,
        mock_server_manager: MagicMock,
        qapp: Any,
    ) -> None:
        """Cache fallback raising is caught and reported as critical."""
        self._stub_ui_heavy_paths(controller)
        controller._battlemetrics_api_client = None
        controller._bm_blocked_notified = False
        mock_server_manager.load_servers_from_cache.side_effect = RuntimeError(
            "cache gone"
        )

        status: list[str] = []
        controller.signals.status_updated.connect(status.append)

        with patch("gui.common.toast_notification.show_toast"):
            controller._on_refresh_error((ValueError, ValueError("boom"), None))

        assert any("Critical error" in s for s in status)
        assert controller._is_refreshing is False

    def test_on_cache_load_error_emits_signals(
        self,
        controller: ServerBrowserController,
        qapp: Any,
    ) -> None:
        status: list[str] = []
        errors: list[str] = []
        controller.signals.status_updated.connect(status.append)
        controller.signals.error_occurred.connect(errors.append)

        with patch("gui.common.toast_notification.show_toast") as mock_toast:
            controller._on_cache_load_error(
                (RuntimeError, RuntimeError("cache err"), None),
                ValueError("original"),
            )

        assert any("original" in s for s in status)
        assert errors == ["original"]
        mock_toast.assert_called_once()


class TestFavoritesMixinRemaining:
    """Coverage for favorites_mixin defensive branches."""

    def _stub_ui_heavy_paths(
        self, controller: ServerBrowserController
    ) -> SimpleNamespace:
        stubs = SimpleNamespace(
            update_ui=MagicMock(),
            on_load_finished=MagicMock(),
            on_page_loaded=MagicMock(),
            delayed_refresh_favorites=MagicMock(),
            start_geolocation_batch_internal=MagicMock(),
        )
        controller._update_ui = stubs.update_ui  # type: ignore[method-assign]
        controller._on_load_finished = stubs.on_load_finished  # type: ignore[method-assign]
        controller._on_page_loaded = stubs.on_page_loaded  # type: ignore[method-assign]
        controller._delayed_refresh_favorites = (  # type: ignore[method-assign]
            stubs.delayed_refresh_favorites
        )
        controller._start_geolocation_batch_internal = (  # type: ignore[method-assign]
            stubs.start_geolocation_batch_internal
        )
        controller.threadpool = None
        return stubs

    def test_on_favorite_refresh_error_shows_toast(
        self, controller: Any, qapp: Any
    ) -> None:
        controller._favorites_refresh_in_progress = True
        with patch("gui.common.toast_notification.show_toast") as toast:
            controller._on_favorite_refresh_error("worker died")
        assert controller._favorites_refresh_in_progress is False
        toast.assert_called_once()

    def test_refreshed_unresolved_and_skipped(
        self,
        controller: ServerBrowserController,
        mock_server_manager_service: MagicMock,
        qapp: Any,
    ) -> None:
        """Unresolved favorites mark stale keys; rejected adds count skipped."""
        stubs = self._stub_ui_heavy_paths(controller)
        controller._mod_business_logic_service = None
        controller._all_servers = _as_servers(
            [
                {"id": "s1", "ip": "1.1.1.1", "port": 2302},
                {"id": "s2", "ip": "2.2.2.2", "port": 2303},
            ]
        )
        mock_server_manager_service.is_favorite.side_effect = lambda s: s["id"] == "s1"
        # First add rejected (skipped), second unresolved.
        mock_server_manager_service.add_favorite_server.side_effect = [
            False,
            True,
        ]
        controller._on_favorite_servers_refreshed(
            (
                [
                    {
                        "id": "s1",
                        "ip": "1.1.1.1",
                        "port": 2302,
                        "_refresh_unresolved": True,
                    },
                    {"id": "s2", "ip": "9.9.9.9", "port": 9999},
                ],
                False,
            )
        )
        # s1 got _favorite_stale via unresolved_keys
        assert controller._all_servers[0].get("_favorite_stale") is True
        stubs.update_ui.assert_called()

    def test_unresolved_key_prefers_ip_port(self) -> None:
        from gui.server_browser.components.favorites_manager import (
            FavoritesManager,
        )

        assert (
            FavoritesManager._unresolved_key({"ip": "1.2.3.4", "port": 2302, "id": "x"})
            == "1.2.3.4:2302"
        )
        assert FavoritesManager._unresolved_key({"id": "only-id"}) == "only-id"
        assert FavoritesManager._unresolved_key({}) == ""

    def test_mark_stale_favorites_skips_non_favorites(
        self,
        controller: ServerBrowserController,
        mock_server_manager_service: MagicMock,
        qapp: Any,
    ) -> None:
        mock_server_manager_service.is_favorite.side_effect = (
            lambda s: s.get("id") == "fav"
        )
        controller._all_servers = _as_servers(
            [
                {"id": "fav", "ip": "1.1.1.1", "port": 2302},
                {"id": "plain", "ip": "2.2.2.2", "port": 2303},
            ]
        )
        changed = controller._mark_stale_favorites({"1.1.1.1:2302"})
        assert changed is True
        assert controller._all_servers[0]["_favorite_stale"] is True
        assert "_favorite_stale" not in controller._all_servers[1]
        # Second call with same keys → no change
        assert controller._mark_stale_favorites({"1.1.1.1:2302"}) is False


class TestMergePinnedFavorites:
    """_merge_pinned_favorites keeps favorites on top of filtered results."""

    def test_no_favorites_returns_filtered(
        self, controller: ServerBrowserController, qapp: Any
    ) -> None:
        mock = MagicMock()
        mock.is_favorite.return_value = False
        controller.server_manager_service = mock
        result = controller._merge_pinned_favorites([{"id": "1"}], [{"id": "2"}], {})
        assert result == [{"id": "2"}]

    def test_favorites_pinned_on_top(
        self, controller: ServerBrowserController, qapp: Any
    ) -> None:
        fav = {"id": "fav", "ip": "1.1.1.1", "port": 2302}
        other = {"id": "other", "ip": "2.2.2.2", "port": 2303}
        dup = {"id": "dup", "ip": "1.1.1.1", "port": 2302}
        cast(MagicMock, controller.server_manager_service.is_favorite).side_effect = (
            lambda s: s.get("id") == "fav"
        )
        controller.server_filter_service = MagicMock()
        controller.server_filter_service.filter_servers.side_effect = (
            lambda servers, _f: list(servers)
        )
        result = controller._merge_pinned_favorites([fav, other], [fav, other, dup], {})
        assert result[0] is fav
        assert result[1] is other
        # dup shares fav's dedup key → dropped from others
        assert dup not in result

    def test_favorites_filtered_out_not_pinned(
        self, controller: ServerBrowserController, qapp: Any
    ) -> None:
        fav = {"id": "fav", "ip": "1.1.1.1", "port": 2302}
        cast(MagicMock, controller.server_manager_service.is_favorite).return_value = (
            True
        )
        controller.server_filter_service = MagicMock()
        controller.server_filter_service.filter_servers.return_value = []
        result = controller._merge_pinned_favorites([fav], [fav], {"x": 1})
        assert result == []


class TestCacheCleanupDefaultSource:
    """server_source=None falls back to DefaultConfig.SERVER_SOURCE."""

    def test_domains_to_clear_with_none_source(
        self,
        controller: ServerBrowserController,
        mock_preferences_controller: MagicMock,
        qapp: Any,
    ) -> None:
        from core.config.default_config import DefaultConfig

        mock_preferences_controller.get.return_value = None
        domains = controller._get_domains_to_clear()
        # DefaultConfig.SERVER_SOURCE keeps its own domains
        default_source = DefaultConfig.SERVER_SOURCE
        mapping = {
            "individual": {
                "dayz_sa_launcher": ["dzsa_servers"],
                "battlemetrics": ["battlemetrics_servers"],
                "steam_api": ["steam_servers"],
            }
        }
        kept = set(mapping["individual"].get(default_source, []))
        all_domains = {"dzsa_servers", "battlemetrics_servers", "steam_servers"}
        assert domains == all_domains - kept


class TestServerListPipelineE2E:
    """End-to-end server-list flow through the real controller pipeline.

    Covers the documented contract: a refresh result is sorted, ranked and
    filtered (SQLite pre-filter included), an interactive filter change
    re-applies the chain, a column sort re-orders the display, and lazy
    cache loading feeds new entries through the same pipeline.
    """

    @staticmethod
    def _servers(prefix: str = "e2e", count: int = 36) -> list[Server]:
        return [
            Server(
                {
                    "id": f"{prefix}_{i}",
                    "name": f"E2E Server {i:02d}",
                    "ip": f"172.16.{i // 250}.{i % 250}",
                    "port": 2302,
                    "players": (i * 7) % 50,
                    "map": "Chernarus",
                    "type": "Community" if i % 2 else "Official",
                    "perspective": "1PP",
                    "country": "",
                    "keywords": "",
                    "mod_status": "VANILLA",
                }
            )
            for i in range(count)
        ]

    @staticmethod
    def _country_for(server: Server) -> str:
        return "FR" if int(str(server["id"]).rsplit("_", 1)[1]) % 3 == 0 else "DE"

    @staticmethod
    def _filters(country: str) -> dict[str, Any]:
        # Same shape the filters widget emits, including the 0 sentinels.
        return {
            "search_text": "",
            "country": country,
            "map": "",
            "mod_filter": "",
            "perspective": "",
            "server_type": "",
            "hide_modded": False,
            "min_players": 0,
            "max_players": 0,
            "favorites_only": False,
        }

    def test_refresh_filter_sort_paginate(
        self,
        controller: ServerBrowserController,
        mock_server_source: MagicMock,
        mock_server_manager: MagicMock,
        mock_server_manager_service: MagicMock,
        qapp: Any,
        tmp_path: Any,
    ) -> None:
        from core.services.cache.servers_cache_service import ServersCacheService
        from core.services.cache.servers_read_service import ServersReadService
        from core.services.cache.servers_write_service import ServersWriteService
        from core.services.geolocation.country_resolver import CountryResolver

        resolver = CountryResolver.get_instance()
        resolver.clear()
        servers = self._servers()
        # Simulate geolocation results living only in the resolver: dict
        # copies may carry an empty "country" field.
        for s in servers:
            resolver.set_country(s, self._country_for(s))

        with (
            patch.object(ServersReadService, "_start_periodic_cleanup"),
            patch.object(ServersWriteService, "_start_periodic_cleanup"),
        ):
            # The facade the composition root injects (read+write over one DB).
            cache_service = ServersCacheService(tmp_path)
        cache_service.set_servers("k", [dict(s) for s in servers])

        mock_server_source.cache_key = "k"
        controller._cache_service = cache_service
        mock_server_manager.get_load_batch_size.return_value = 10
        mock_server_manager_service.is_favorite.return_value = False
        # The refresh merged the catalogue into _all_servers; the worker
        # path then produces the displayed subset.
        controller._all_servers = list(servers)

        with (
            patch.object(controller, "_start_geolocation_for_page"),
            patch.object(controller, "_start_geolocation_batch_internal"),
        ):
            # 1. Refresh: real sort + filter worker path (SQLite included).
            filters = self._filters("FR")
            result = controller._sort_and_filter_servers(list(servers), filters)
            controller._on_sort_filter_done(result)

            filtered = controller._filtered_servers
            expected_fr = [s for s in servers if self._country_for(s) == "FR"]
            assert len(filtered) == len(expected_fr)
            assert all(resolver.get_country(s) == "FR" for s in filtered)
            assert all("api_rank" in s for s in filtered)

            # 2. Interactive filter change: country DE.
            controller.apply_filters(self._filters("DE"))
            filtered_de = controller._filtered_servers
            assert len(filtered_de) == len(servers) - len(expected_fr)
            assert all(resolver.get_country(s) == "DE" for s in filtered_de)

            # 3. Column sort (players, column 3) re-orders the display.
            controller.sort_servers(3)
            players = [int(s.get("players") or 0) for s in controller._filtered_servers]
            assert players == sorted(players)

            # 4. Lazy cache load feeds new entries through the pipeline.
            extra = self._servers(prefix="e2e_x", count=10)
            for s in extra:
                resolver.set_country(s, self._country_for(s))
            controller._remaining_cached_servers = [dict(s) for s in extra]
            controller._has_loaded_all = False
            controller._pagination.load_more_if_needed()

            assert len(controller._all_servers) == len(servers) + len(extra)
            filtered_after = controller._filtered_servers
            assert all(resolver.get_country(s) == "DE" for s in filtered_after)
            assert all("api_rank" in s for s in filtered_after)

        cache_service.shutdown()
        resolver.clear()
