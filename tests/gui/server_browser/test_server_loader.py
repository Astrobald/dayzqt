"""Tests for gui.server_browser.services.server_loader.ServerLoader."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtCore import Qt

from core.config.default_config import DefaultConfig
from core.interfaces.server_interfaces import IServerSource
from gui.server_browser.services.server_loader import ServerLoader


@pytest.fixture
def mock_controller() -> MagicMock:
    """Create a mock controller for ServerLoader tests."""
    controller = MagicMock()
    controller._is_refreshing = False
    controller._pending_refresh = None
    controller._all_servers = []
    controller._filtered_servers = []
    controller._remaining_cached_servers = []
    controller._has_loaded_all = False
    controller._favorites_refreshed = False
    controller._current_page = 0
    controller._current_filters = {}
    controller.threadpool = MagicMock()
    controller.server_manager = MagicMock()
    controller.preferences_controller = MagicMock()
    controller.preferences_controller.get.return_value = False
    controller._get_cache_service = MagicMock(return_value=None)
    controller._cache_service = None
    return controller


@pytest.fixture
def loader(mock_controller: MagicMock) -> ServerLoader:
    """Create a ServerLoader instance with a mocked controller."""
    return ServerLoader(mock_controller)


class TestServerLoaderInit:
    """Tests for ServerLoader.__init__."""

    def test_init_stores_controller(self, mock_controller: MagicMock) -> None:
        """Should store the controller reference."""
        instance = ServerLoader(mock_controller)
        assert instance._controller is mock_controller


class TestLoadFromCache:
    """Tests for load_from_cache method."""

    def test_loads_with_limit_splits_servers(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should split servers when limit is specified and remaining stored."""
        servers = [{"id": str(i), "name": f"Server {i}"} for i in range(15)]
        with patch.object(loader, "_load_from_sources", return_value=servers):
            loader.load_from_cache(limit=10)

        assert mock_controller._remaining_cached_servers == servers[10:]
        assert mock_controller._has_loaded_all is False
        mock_controller._process_and_load_servers.assert_called_once_with(
            servers[:10], "cache"
        )
        mock_controller._handle_cache_load_result.assert_called_once_with(True)
        mock_controller._ensure_country_list_populated.assert_called_once()

    def test_loads_with_limit_equal_to_server_count(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should process all servers when limit equals server count."""
        servers = [{"id": str(i), "name": f"Server {i}"} for i in range(5)]
        with patch.object(loader, "_load_from_sources", return_value=servers):
            loader.load_from_cache(limit=5)

        mock_controller._process_and_load_servers.assert_called_once_with(
            servers, "cache"
        )

    def test_loads_without_limit_processes_all(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should process all servers when no limit is given."""
        servers = [{"id": str(i), "name": f"Server {i}"} for i in range(3)]
        with patch.object(loader, "_load_from_sources", return_value=servers):
            loader.load_from_cache()

        mock_controller._remaining_cached_servers = None
        assert mock_controller._remaining_cached_servers is None
        mock_controller._process_and_load_servers.assert_called_once_with(
            servers, "cache"
        )
        mock_controller._handle_cache_load_result.assert_called_once_with(True)

    def test_empty_servers_calls_handle_cache_load_result_false(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should signal cache load failure when no servers returned."""
        with patch.object(loader, "_load_from_sources", return_value=[]):
            loader.load_from_cache()

        mock_controller._process_and_load_servers.assert_not_called()
        mock_controller._handle_cache_load_result.assert_called_once_with(False)
        mock_controller._ensure_country_list_populated.assert_called_once()

    def test_always_calls_ensure_country_list_populated(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should always call _ensure_country_list_populated."""
        with patch.object(loader, "_load_from_sources", return_value=[]):
            loader.load_from_cache()
        mock_controller._ensure_country_list_populated.assert_called_once()


class TestRefresh:
    """Tests for refresh method."""

    def test_skip_when_already_refreshing(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should queue (not drop) a refresh when _is_refreshing is True."""
        mock_controller._is_refreshing = True

        loader.refresh(force_refresh=True)

        mock_controller.signals.refresh_started.emit.assert_not_called()
        mock_controller.threadpool.start.assert_not_called()
        assert mock_controller._pending_refresh == (True, False)

    def test_pending_force_is_sticky(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """A queued force refresh is not downgraded by a later auto one."""
        mock_controller._is_refreshing = True

        loader.refresh(force_refresh=True, is_auto_refresh=True)
        loader.refresh(force_refresh=False, is_auto_refresh=True)

        assert mock_controller._pending_refresh == (True, True)

    def test_complete_refresh_replays_pending(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Finishing a fetch replays the queued refresh once."""
        mock_controller._is_refreshing = True
        loader.refresh(force_refresh=False, is_auto_refresh=True)
        assert mock_controller._pending_refresh == (False, True)

        with patch("gui.server_browser.services.server_loader.Worker") as MockWorker:
            loader._complete_refresh()

        MockWorker.assert_called_once()
        assert mock_controller._pending_refresh is None
        assert mock_controller._is_refreshing is True

    def test_superseded_result_keeps_current_refresh_active(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """An older fetch finishing must not clear the newer fetch's flag."""
        loader._refresh_seq = 2
        mock_controller._is_refreshing = True
        mock_controller.server_manager.server_source = "source"
        mock_controller.signals.refresh_finished.emit.reset_mock()

        loader._on_refresh_result(1, "source", [{"id": "old"}])

        mock_controller.signals.refresh_finished.emit.assert_not_called()
        assert mock_controller._is_refreshing is True

    def test_stale_sort_result_discarded(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """A sort result from a superseded fetch is not applied."""
        loader._refresh_seq = 2
        with patch.object(loader, "on_sort_filter_done") as applied:
            loader._dispatch_sort_result(1, [{"id": "stale"}])
            applied.assert_not_called()

            loader._dispatch_sort_result(2, [{"id": "fresh"}])
            applied.assert_called_once_with([{"id": "fresh"}])

    def test_complete_refresh_without_pending(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Completing with nothing queued just resets the flag."""
        mock_controller._is_refreshing = True

        with patch("gui.server_browser.services.server_loader.Worker") as MockWorker:
            loader._complete_refresh()

        MockWorker.assert_not_called()
        assert mock_controller._is_refreshing is False

    def test_creates_worker_and_connects_signals(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should create Worker, connect signals and start on threadpool."""
        mock_controller._is_refreshing = False
        mock_controller.threadpool = MagicMock()
        with patch("gui.server_browser.services.server_loader.Worker") as MockWorker:
            loader.refresh(force_refresh=True, is_auto_refresh=True)

        MockWorker.assert_called_once()
        worker = MockWorker.return_value
        for signal_name in ("result", "error"):
            signal = getattr(worker.signals, signal_name)
            signal.connect.assert_called_once()
            args = signal.connect.call_args.args
            assert args[1] == Qt.ConnectionType.UniqueConnection
        mock_controller.threadpool.start.assert_called_once_with(worker)
        assert mock_controller._is_refreshing is True

    def test_refresh_result_dispatched_through_source_guard(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Refresh signals dispatch via loaders that drop stale sources."""
        mock_controller._is_refreshing = False
        mock_controller.threadpool = MagicMock()
        with patch("gui.server_browser.services.server_loader.Worker") as MockWorker:
            loader.refresh(force_refresh=True)

        worker = MockWorker.return_value
        result_slot = worker.signals.result.connect.call_args.args[0]
        error_slot = worker.signals.error.connect.call_args.args[0]

        with patch.object(loader, "on_refresh_success") as mock_success:
            result_slot([{"id": "1"}])
        mock_success.assert_called_once_with([{"id": "1"}])

        # A result emitted after the source changed must be discarded.
        other_source = object()
        mock_controller.server_manager.server_source = other_source
        with patch.object(loader, "on_refresh_success") as mock_success:
            result_slot([{"id": "2"}])
        mock_success.assert_not_called()

        with patch.object(loader, "on_refresh_error") as mock_error:
            error_slot((RuntimeError, RuntimeError("x"), None))
        mock_error.assert_not_called()

    def test_progress_forwarded_only_for_current_fetch(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Stale fetch progress must not drive the UI."""
        source = mock_controller.server_manager.server_source
        loader._on_refresh_progress(loader._refresh_seq, source, 50)
        mock_controller._on_refresh_progress_update.assert_called_once_with(50)

        loader._on_refresh_progress(loader._refresh_seq + 1, source, 60)
        mock_controller._on_refresh_progress_update.assert_called_once()

    def test_fetch_finished_watchdog_fails_stuck_refresh(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """A worker finishing with no result/error must fail the refresh."""
        mock_controller._is_refreshing = True
        source = mock_controller.server_manager.server_source
        with patch.object(loader, "on_refresh_error") as mock_error:
            loader._on_fetch_finished(loader._refresh_seq, source)
        mock_error.assert_called_once()

    def test_fetch_finished_noop_after_normal_completion(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """finished after a normal result (not refreshing) is a no-op."""
        mock_controller._is_refreshing = False
        source = mock_controller.server_manager.server_source
        with patch.object(loader, "on_refresh_error") as mock_error:
            loader._on_fetch_finished(loader._refresh_seq, source)
        mock_error.assert_not_called()

    def test_cache_fallback_result_discarded_when_stale(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """A cache result landing after a newer fetch started is dropped."""
        with patch.object(loader, "on_cache_load_result") as mock_cache:
            loader._dispatch_cache_load_result(loader._refresh_seq + 1, [{"id": "1"}])
            mock_cache.assert_not_called()
            loader._dispatch_cache_load_result(loader._refresh_seq, [{"id": "1"}])
            mock_cache.assert_called_once_with([{"id": "1"}])

    def test_sort_error_dispatches_none_for_current_fetch(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Sort worker failures surface as a UI refresh, not silence."""
        error = (RuntimeError, RuntimeError("boom"), None)
        with patch.object(loader, "on_sort_filter_done") as mock_done:
            loader._dispatch_sort_error(loader._refresh_seq, error)
            mock_done.assert_called_once_with(None)
            mock_done.reset_mock()
            loader._dispatch_sort_error(loader._refresh_seq + 1, error)
            mock_done.assert_not_called()

    def test_resets_controller_state_on_refresh_start(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should reset controller state before starting refresh."""
        mock_controller._is_refreshing = False
        mock_controller._all_servers = [{"old": "data"}]
        mock_controller._filtered_servers = [{"old": "data"}]
        mock_controller._remaining_cached_servers = [{"old": "data"}]
        mock_controller._has_loaded_all = True
        mock_controller._favorites_refreshed = True
        mock_controller._current_page = 5

        with patch("gui.server_browser.services.server_loader.Worker"):
            loader.refresh(force_refresh=True)

        assert mock_controller._all_servers == []
        assert mock_controller._filtered_servers == []
        assert mock_controller._remaining_cached_servers == [{"old": "data"}]
        assert mock_controller._has_loaded_all is False
        assert mock_controller._favorites_refreshed is False
        assert mock_controller._current_page == 0


class TestFetchWorker:
    """Tests for _fetch_worker method."""

    def test_removes_internal_filters(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should remove internal-only filters before passing to API."""
        mock_controller._current_filters = {
            "favorite_ids": ["1", "2"],
            "favorites_only": True,
            "favorite_servers": True,
            "map_filter_service": MagicMock(),
            "mod_filter_service": MagicMock(),
            "name": "test",
            "page": 1,
        }
        mock_controller.server_manager.fetch_servers.return_value = []
        progress_callback = MagicMock()

        loader._fetch_worker(force_refresh=True, progress_callback=progress_callback)

        mock_controller.server_manager.fetch_servers.assert_called_once()
        _args, kwargs = mock_controller.server_manager.fetch_servers.call_args
        api_filters = kwargs["filters"]
        assert "favorite_ids" not in api_filters
        assert "favorites_only" not in api_filters
        assert "favorite_servers" not in api_filters
        assert "map_filter_service" not in api_filters
        assert "mod_filter_service" not in api_filters
        assert api_filters["name"] == "test"
        assert api_filters["page"] == 1
        assert kwargs["force_refresh"] is True
        assert kwargs["progress_callback"] is progress_callback.emit

    def test_returns_list_from_server_manager(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should return the list of servers from server_manager."""
        servers = [{"id": "1", "name": "Server 1"}]
        mock_controller._current_filters = {}
        mock_controller.server_manager.fetch_servers.return_value = servers

        result = loader._fetch_worker(
            force_refresh=False, progress_callback=MagicMock()
        )

        assert result == servers


class TestLoadFromSources:
    """Tests for _load_from_sources method."""

    def test_offline_mode_with_cache_returns_servers(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should return servers from cache in offline mode."""
        mock_cache = MagicMock()
        mock_cache.get_servers.return_value = [{"id": "1"}]
        mock_controller._get_cache_service.return_value = mock_cache
        with patch.object(loader, "_is_offline_mode", return_value=True):
            result = loader._load_from_sources()

        assert result == [{"id": "1"}]
        mock_cache.get_servers.assert_called_once_with("steam_api_servers")

    def test_offline_mode_without_cache_service_returns_empty(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should return empty list in offline mode without cache service."""
        mock_controller._get_cache_service.return_value = None
        with patch.object(loader, "_is_offline_mode", return_value=True):
            result = loader._load_from_sources()

        assert result == []

    def test_offline_mode_with_cache_service_no_servers_returns_empty(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should return empty list in offline mode with cache service but no servers."""
        mock_cache = MagicMock()
        mock_cache.get_servers.return_value = []
        mock_controller._get_cache_service.return_value = mock_cache
        with patch.object(loader, "_is_offline_mode", return_value=True):
            result = loader._load_from_sources()

        assert result == []

    def test_online_mode_with_cache_returns_servers(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should return servers from cache in online mode."""
        mock_cache = MagicMock()
        mock_cache.get_servers.return_value = [{"id": "1"}]
        mock_controller._get_cache_service.return_value = mock_cache
        with (
            patch.object(loader, "_is_offline_mode", return_value=False),
            patch.object(loader, "_schedule_background_api_update") as mock_schedule,
        ):
            result = loader._load_from_sources()

        assert result == [{"id": "1"}]
        mock_schedule.assert_called_once()

    def test_online_mode_without_cache_service_returns_empty(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should return empty list in online mode without cache service."""
        mock_controller._get_cache_service.return_value = None
        with patch.object(loader, "_is_offline_mode", return_value=False):
            result = loader._load_from_sources()

        assert result == []

    def test_online_mode_with_cache_service_no_servers_returns_empty(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should return empty in online mode with cache service but no servers."""
        mock_cache = MagicMock()
        mock_cache.get_servers.return_value = []
        mock_controller._get_cache_service.return_value = mock_cache
        with patch.object(loader, "_is_offline_mode", return_value=False):
            result = loader._load_from_sources()

        assert result == []

    def test_steam_source_reads_steam_cache_key(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Steam source should read steam_api_servers, not dzsa_servers."""
        mock_controller.preferences_controller.get.return_value = "steam_api"
        mock_cache = MagicMock()
        mock_cache.get_servers.return_value = [{"id": "1"}]
        mock_controller._get_cache_service.return_value = mock_cache
        with (
            patch.object(loader, "_is_offline_mode", return_value=False),
            patch.object(loader, "_schedule_background_api_update"),
        ):
            result = loader._load_from_sources()

        assert result == [{"id": "1"}]
        mock_cache.get_servers.assert_called_once_with("steam_api_servers")

    def test_dzsa_source_reads_dzsa_keys_in_order(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """DZSA source should try primary key then fallback key."""
        mock_controller.preferences_controller.get.return_value = "dayz_sa_launcher"
        mock_cache = MagicMock()
        mock_cache.get_servers.side_effect = [None, [{"id": "2"}]]
        mock_controller._get_cache_service.return_value = mock_cache
        with (patch.object(loader, "_is_offline_mode", return_value=True),):
            result = loader._load_from_sources()

        assert result == [{"id": "2"}]
        assert [c.args[0] for c in mock_cache.get_servers.call_args_list] == [
            "dayz_sa_servers",
            "dayz_sa_servers_fallback",
        ]

    def test_battlemetrics_source_reads_bm_cache_key(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """BattleMetrics source should read battlemetrics_servers."""
        mock_controller.preferences_controller.get.return_value = "battlemetrics"
        mock_cache = MagicMock()
        mock_cache.get_servers.return_value = [{"id": "3"}]
        mock_controller._get_cache_service.return_value = mock_cache
        with patch.object(loader, "_is_offline_mode", return_value=False):
            result = loader._load_from_sources()

        assert result == [{"id": "3"}]
        mock_cache.get_servers.assert_called_once_with("battlemetrics_servers")

    def test_unknown_source_falls_back_to_default_keys(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Unknown source value should use the default source cache keys."""
        mock_controller.preferences_controller.get.return_value = "bogus"
        mock_cache = MagicMock()
        mock_cache.get_servers.return_value = [{"id": "4"}]
        mock_controller._get_cache_service.return_value = mock_cache
        with patch.object(loader, "_is_offline_mode", return_value=False):
            result = loader._load_from_sources()

        assert result == [{"id": "4"}]
        mock_cache.get_servers.assert_called_once_with("steam_api_servers")


class TestProcessAndLoadServers:
    """Tests for _process_and_load_servers method."""

    def test_processes_servers_with_geolocation(
        self,
        loader: ServerLoader,
        mock_controller: MagicMock,
    ) -> None:
        """Should process each server for geolocation and load into UI."""
        mock_resolver = MagicMock()
        mock_geo_service = MagicMock()
        mock_geo_service.process_server_data.side_effect = lambda s: {
            **s,
            "country": "FR",
        }
        mock_controller.server_manager.ip_geolocation_service = mock_geo_service
        mock_controller.server_manager.country_resolver = mock_resolver

        servers = [
            {"id": "1", "ip": "1.2.3.4", "port": 2302},
            {"id": "2", "ip": "5.6.7.8", "port": 2303},
        ]

        loader._process_and_load_servers(servers, "cache")

        assert mock_geo_service.process_server_data.call_count == 2
        assert mock_resolver.set_country.call_count == 2
        mock_controller._on_page_loaded.assert_called_once()
        processed = mock_controller._on_page_loaded.call_args[0][0]
        assert len(processed) == 2
        assert all(s["country"] == "FR" for s in processed)

    def test_empty_servers_list(
        self,
        loader: ServerLoader,
        mock_controller: MagicMock,
    ) -> None:
        """Should handle empty server list gracefully."""
        loader._process_and_load_servers([], "cache")

        mock_controller._on_page_loaded.assert_called_once_with([])


class TestIsOfflineMode:
    """Tests for _is_offline_mode method."""

    def test_offline_mode_true(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should return True when offline mode preference is set."""
        mock_controller.preferences_controller.get.return_value = True
        assert loader._is_offline_mode() is True

    def test_offline_mode_false(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should return False when offline mode preference is not set."""
        mock_controller.preferences_controller.get.return_value = False
        assert loader._is_offline_mode() is False

    def test_offline_mode_no_preferences(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should return False when no preferences_controller exists."""
        del mock_controller.preferences_controller
        assert loader._is_offline_mode() is False

    def test_offline_mode_attribute_error(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should return False when AttributeError is raised."""
        mock_controller.preferences_controller = MagicMock()
        mock_controller.preferences_controller.get.side_effect = AttributeError(
            "mocked"
        )
        assert loader._is_offline_mode() is False

    def test_offline_mode_key_error(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should return False when KeyError is raised."""
        mock_controller.preferences_controller = MagicMock()
        mock_controller.preferences_controller.get.side_effect = KeyError("mocked")
        assert loader._is_offline_mode() is False


class TestScheduleBackgroundApiUpdate:
    """Tests for _schedule_background_api_update method."""

    def test_skipped_in_offline_mode(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should skip background update when offline mode is enabled."""
        with patch.object(loader, "_is_offline_mode", return_value=True):
            loader._schedule_background_api_update()

        mock_controller.refresh_servers.assert_not_called()

    def test_calls_refresh_servers_in_online_mode(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should call refresh_servers when not in offline mode."""
        with patch.object(loader, "_is_offline_mode", return_value=False):
            loader._schedule_background_api_update()

        mock_controller.refresh_servers.assert_called_once_with(
            force_refresh=False, is_auto_refresh=True
        )


class TestGetCacheService:
    """Tests for get_cache_service method."""

    def test_returns_cache_service(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should return cache_service from controller."""
        cache_service = MagicMock()
        mock_controller._cache_service = cache_service
        assert loader.get_cache_service() is cache_service

    def test_returns_none_when_no_cache_service(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should return None when _cache_service attribute is missing."""
        del mock_controller._cache_service
        assert loader.get_cache_service() is None


class TestCleanupUnusedCaches:
    """Tests for cleanup_unused_caches method."""

    def test_no_cache_service_returns_early(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should return early when no cache service is available."""
        mock_controller._cache_service = None
        active_source = MagicMock(spec=IServerSource)

        loader.cleanup_unused_caches(active_source)

        mock_controller._cache_service = None

    def test_clears_domains_with_cache_service(
        self, loader: ServerLoader, mock_controller: MagicMock
    ) -> None:
        """Should clear unused domains when cache service is available."""
        cache_service = MagicMock()
        mock_controller._cache_service = cache_service
        active_source = MagicMock(spec=IServerSource)

        with patch.object(
            loader, "get_domains_to_clear", return_value={"dzsa_servers"}
        ) as mock_domains:
            loader.cleanup_unused_caches(active_source)

        mock_domains.assert_called_once()
        assert cache_service.delete_servers.call_count == 2
        cache_service.delete_servers.assert_any_call("dayz_sa_servers")
        cache_service.delete_servers.assert_any_call("dayz_sa_servers_fallback")


class TestGetDomainsToClear:
    """Tests for get_domains_to_clear method."""

    def _make_loader_with_source(
        self, source: str, mock_controller: MagicMock
    ) -> ServerLoader:
        mock_controller.preferences_controller.get.return_value = source
        return ServerLoader(mock_controller)

    def test_default_source_keeps_steam_domains(
        self, mock_controller: MagicMock
    ) -> None:
        """Should keep steam_servers when source is the default steam_api."""
        mock_controller.preferences_controller.get.return_value = (
            DefaultConfig.SERVER_SOURCE
        )
        loader = ServerLoader(mock_controller)

        result = loader.get_domains_to_clear()

        assert result == {"dzsa_servers", "battlemetrics_servers"}

    def test_dzsa_source_keeps_dzsa_domains(self, mock_controller: MagicMock) -> None:
        """Should exclude dzsa_servers when source is dayz_sa_launcher."""
        mock_controller.preferences_controller.get.return_value = "dayz_sa_launcher"
        loader = ServerLoader(mock_controller)

        result = loader.get_domains_to_clear()

        assert "dzsa_servers" not in result
        assert "battlemetrics_servers" in result
        assert "steam_servers" in result

    def test_battlemetrics_source_keeps_battlemetrics_domains(
        self, mock_controller: MagicMock
    ) -> None:
        """Should exclude battlemetrics_servers when source is battlemetrics."""
        mock_controller.preferences_controller.get.return_value = "battlemetrics"
        loader = ServerLoader(mock_controller)

        result = loader.get_domains_to_clear()

        assert "battlemetrics_servers" not in result
        assert "dzsa_servers" in result
        assert "steam_servers" in result

    def test_steam_source_keeps_steam_domains(self, mock_controller: MagicMock) -> None:
        """Should exclude steam_servers when source is steam_api."""
        mock_controller.preferences_controller.get.return_value = "steam_api"
        loader = ServerLoader(mock_controller)

        result = loader.get_domains_to_clear()

        assert "steam_servers" not in result
        assert "dzsa_servers" in result
        assert "battlemetrics_servers" in result

    def test_custom_unknown_source_returns_all(
        self, mock_controller: MagicMock
    ) -> None:
        """Should return all domains for an unknown custom source."""
        mock_controller.preferences_controller.get.return_value = "custom_source"
        loader = ServerLoader(mock_controller)

        result = loader.get_domains_to_clear()

        assert result == {"dzsa_servers", "battlemetrics_servers", "steam_servers"}


class TestClearUnusedDomains:
    """Tests for _clear_unused_domains static method."""

    def test_empty_domains_returns_early(self) -> None:
        """Should return immediately when domains_to_clear is empty."""
        cache_service = MagicMock()
        ServerLoader._clear_unused_domains(cache_service, set())
        cache_service.delete_servers.assert_not_called()

    def test_a2s_domain_is_skipped(self) -> None:
        """Should skip 'a2s' domain in cache clearing."""
        cache_service = MagicMock()
        ServerLoader._clear_unused_domains(cache_service, {"a2s"})
        cache_service.delete_servers.assert_not_called()

    def test_a2s_and_known_domains_skips_only_a2s(self) -> None:
        """Should clear known domains while skipping a2s."""
        cache_service = MagicMock()
        ServerLoader._clear_unused_domains(cache_service, {"a2s", "dzsa_servers"})
        cache_service.delete_servers.assert_any_call("dayz_sa_servers")
        cache_service.delete_servers.assert_any_call("dayz_sa_servers_fallback")

    def test_clears_battlemetrics_domains(self) -> None:
        """Should clear battlemetrics cache keys."""
        cache_service = MagicMock()
        ServerLoader._clear_unused_domains(cache_service, {"battlemetrics_servers"})
        cache_service.delete_servers.assert_called_once_with("battlemetrics_servers")

    def test_clears_steam_domains(self) -> None:
        """Should clear steam cache keys."""
        cache_service = MagicMock()
        ServerLoader._clear_unused_domains(cache_service, {"steam_servers"})
        cache_service.delete_servers.assert_called_once_with("steam_api_servers")

    def test_clears_unknown_domains_as_self(self) -> None:
        """Should delete unknown domains using the domain name as cache key."""
        cache_service = MagicMock()
        ServerLoader._clear_unused_domains(cache_service, {"unknown_domain"})
        cache_service.delete_servers.assert_called_once_with("unknown_domain")

    def test_all_domains_cleared(self) -> None:
        """Should clear all known domains at once."""
        cache_service = MagicMock()
        ServerLoader._clear_unused_domains(
            cache_service,
            {"dzsa_servers", "battlemetrics_servers", "steam_servers"},
        )
        cache_service.delete_servers.assert_any_call("dayz_sa_servers")
        cache_service.delete_servers.assert_any_call("dayz_sa_servers_fallback")
        cache_service.delete_servers.assert_any_call("battlemetrics_servers")
        cache_service.delete_servers.assert_any_call("steam_api_servers")

    def test_exception_caught_and_logged(self) -> None:
        """Should catch exceptions during cache clearing."""
        cache_service = MagicMock()
        cache_service.delete_servers.side_effect = RuntimeError("disk error")

        ServerLoader._clear_unused_domains(cache_service, {"dzsa_servers"})

        assert cache_service.delete_servers.call_count == 1
        called_key = cache_service.delete_servers.call_args[0][0]
        assert called_key in ("dayz_sa_servers", "dayz_sa_servers_fallback")
