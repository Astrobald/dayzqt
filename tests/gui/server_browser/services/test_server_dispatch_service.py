"""Tests for gui.server_browser.services.server_dispatch_service.ServerDispatchService."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtCore import QObject

from core.types.server import Server
from gui.server_browser.services.server_dispatch_service import ServerDispatchService


class _Signals(QObject):
    """QObject-backed signal bundle so QTimer accepts it as a parent."""

    def __init__(self) -> None:
        """Create mock signals with ``emit`` attributes."""
        super().__init__()
        self.refresh_finished = MagicMock()
        self.error_occurred = MagicMock()
        self.status_updated = MagicMock()
        self.servers_updated = MagicMock()
        self.battlemetrics_subscription_blocked = MagicMock()


@pytest.fixture
def controller() -> MagicMock:
    """Create a mock controller exposing the surface used by the dispatcher."""
    ctrl = MagicMock()
    ctrl.signals = _Signals()
    ctrl._all_servers = []
    ctrl._full_servers = []
    ctrl._filtered_servers = []
    ctrl._remaining_cached_servers = []
    ctrl._current_filters = {}
    ctrl._page_size = 2
    ctrl._sort_column = 0
    ctrl._sort_ascending = True
    ctrl._needs_sort = False
    ctrl._has_loaded_all = False
    ctrl._bm_blocked_notified = False
    ctrl._battlemetrics_api_client = None
    ctrl._cache_service = None
    ctrl.threadpool = MagicMock()
    ctrl.server_manager.get_load_batch_size.return_value = 10
    ctrl.server_manager.sort_servers.side_effect = lambda servers, *_: servers
    ctrl.server_manager_service.is_favorite.return_value = False
    ctrl.server_manager_service.get_favorite_server_ids.return_value = []
    ctrl.server_filter_service.filter_servers.side_effect = (
        lambda servers, _filters: servers
    )
    ctrl._filter_applier.merge_pinned_favorites.side_effect = (
        lambda _sorted, first_page, _filters: first_page
    )
    ctrl.server_source.cache_key = "key"
    return ctrl


@pytest.fixture
def callbacks() -> dict[str, Any]:
    """Build the injected loader callbacks."""
    return {
        "get_refresh_seq": MagicMock(return_value=1),
        "complete_refresh": MagicMock(),
        "create_worker": MagicMock(),
        "load_page": MagicMock(),
        "apply_sort_result": MagicMock(),
        "apply_cache_result": MagicMock(),
    }


@pytest.fixture
def service(controller: MagicMock, callbacks: dict[str, Any]) -> ServerDispatchService:
    """Create a dispatcher wired to the mock controller and callbacks."""
    return ServerDispatchService(controller=controller, **callbacks)


def _worker() -> MagicMock:
    worker = MagicMock()
    worker.signals.result.connect = MagicMock()
    worker.signals.error.connect = MagicMock()
    return worker


class TestPageLoading:
    """Tests for on_page_loaded and its page helpers."""

    def test_on_page_loaded_appends_servers(
        self, service: ServerDispatchService, controller: MagicMock, qapp: Any
    ) -> None:
        """Loading a page copies servers into the list and invalidates cache."""
        page = [{"id": "1", "ip": "1.2.3.4", "port": 2302}]

        service.on_page_loaded(page)

        assert len(controller._all_servers) == 1
        assert isinstance(controller._all_servers[0], Server)
        controller.server_filter_service.invalidate_cache.assert_called_once()

    def test_on_page_loaded_removes_duplicate_favorites(
        self, service: ServerDispatchService, controller: MagicMock, qapp: Any
    ) -> None:
        """A favorite matching a new server is removed from the list."""
        favorite = Server(
            {"id": "fav", "ip": "1.2.3.4", "port": 2302, "_from_favorites": True}
        )
        controller._all_servers = [favorite]
        controller.server_manager_service.get_favorite_server_ids.return_value = ["fav"]

        service.on_page_loaded([{"id": "new", "ip": "1.2.3.4", "port": 2302}])

        assert all(s["id"] != "fav" for s in controller._all_servers)

    def test_schedule_filter_list_refresh_uses_single_timer(
        self, service: ServerDispatchService, controller: MagicMock, qapp: Any
    ) -> None:
        """Repeated page loads share one debounce timer."""
        service._schedule_filter_list_refresh()
        first = service._filter_list_timer
        service._schedule_filter_list_refresh()

        assert first is not None
        assert service._filter_list_timer is first
        assert first.isSingleShot()

    def test_refresh_filter_lists_updates_both_dropdowns(
        self, service: ServerDispatchService, controller: MagicMock
    ) -> None:
        """Refreshing filter lists delegates country and map rebuilds."""
        service._refresh_filter_lists()

        controller._update_country_list.assert_called_once()
        controller._update_map_list.assert_called_once()


class TestRefreshSuccess:
    """Tests for on_refresh_success."""

    def test_dispatches_sort_worker_and_emits_finished(
        self,
        service: ServerDispatchService,
        controller: MagicMock,
        callbacks: dict[str, Any],
        qapp: Any,
    ) -> None:
        """A successful refresh updates state, starts sort, and emits."""
        worker = _worker()
        callbacks["create_worker"].return_value = worker

        with patch("gui.server_browser.services.server_dispatch_service.single_shot"):
            service.on_refresh_success([{"id": "1", "ip": "1.2.3.4", "port": 2302}])

        worker.signals.result.connect.assert_called_once()
        worker.signals.error.connect.assert_called_once()
        controller.threadpool.start.assert_called_once_with(worker)
        controller._on_load_finished.assert_called_once()
        controller.signals.refresh_finished.emit.assert_called_once()
        callbacks["complete_refresh"].assert_called_once()
        assert controller._needs_sort is True
        assert controller._filtered_servers

    def test_empty_refresh_clears_ui(
        self,
        service: ServerDispatchService,
        controller: MagicMock,
        callbacks: dict[str, Any],
    ) -> None:
        """Zero servers clears the UI without starting a sort worker."""
        service.on_refresh_success([])

        callbacks["create_worker"].assert_not_called()
        controller._update_ui.assert_called_once()
        controller.signals.refresh_finished.emit.assert_called_once()
        callbacks["complete_refresh"].assert_called_once()

    def test_large_catalogue_displays_first_page(
        self,
        service: ServerDispatchService,
        controller: MagicMock,
        callbacks: dict[str, Any],
        qapp: Any,
    ) -> None:
        """A catalogue larger than page size shows the first page early."""
        controller._page_size = 1
        callbacks["create_worker"].return_value = _worker()
        servers = [{"id": str(i), "ip": f"10.0.0.{i}", "port": 2302} for i in range(3)]

        with patch("gui.server_browser.services.server_dispatch_service.single_shot"):
            service.on_refresh_success(servers)

        controller._assign_house_ranks.assert_called_once()
        assert len(controller._filtered_servers) == 1
        controller._update_ui.assert_called_once()

    def test_missing_threadpool_reports_sort_error(
        self,
        service: ServerDispatchService,
        controller: MagicMock,
        callbacks: dict[str, Any],
        qapp: Any,
    ) -> None:
        """Without a threadpool the sort error path still dispatches."""
        controller.threadpool = None
        callbacks["create_worker"].return_value = _worker()

        with patch("gui.server_browser.services.server_dispatch_service.single_shot"):
            service.on_refresh_success([{"id": "1"}])

        callbacks["apply_sort_result"].assert_called_once_with(None)

    def test_finishes_even_when_merge_raises(
        self,
        service: ServerDispatchService,
        controller: MagicMock,
        callbacks: dict[str, Any],
    ) -> None:
        """The finally block always emits finished and completes the refresh."""
        controller.server_source.cache_key = "key"
        controller._cache_service = MagicMock()
        controller._cache_service.get_servers.side_effect = ValueError("boom")

        service.on_refresh_success([{"id": "1"}])

        controller.signals.refresh_finished.emit.assert_called_once()
        callbacks["complete_refresh"].assert_called_once()


class TestSortDispatch:
    """Tests for sort/filter result dispatch."""

    def test_current_seq_applies_sort_result(
        self,
        service: ServerDispatchService,
        callbacks: dict[str, Any],
    ) -> None:
        """The current fetch sequence forwards the sort result."""
        callbacks["get_refresh_seq"].return_value = 4

        service._dispatch_sort_result(4, [{"id": "1"}])

        callbacks["apply_sort_result"].assert_called_once_with([{"id": "1"}])

    def test_stale_seq_discards_sort_result(
        self,
        service: ServerDispatchService,
        callbacks: dict[str, Any],
    ) -> None:
        """A result from an older fetch is discarded."""
        callbacks["get_refresh_seq"].return_value = 4

        service._dispatch_sort_result(3, [{"id": "stale"}])

        callbacks["apply_sort_result"].assert_not_called()

    def test_sort_error_dispatches_none(
        self,
        service: ServerDispatchService,
        callbacks: dict[str, Any],
    ) -> None:
        """A sort failure refreshes the UI via a None result."""
        callbacks["get_refresh_seq"].return_value = 2

        service._dispatch_sort_error(2, (RuntimeError, RuntimeError("boom"), None))

        callbacks["apply_sort_result"].assert_called_once_with(None)

    def test_on_sort_filter_done_applies_result(
        self, service: ServerDispatchService, controller: MagicMock
    ) -> None:
        """A non-None result updates filtered servers and post-processes."""
        service.on_sort_filter_done([{"id": "1"}, {"id": "2"}])

        assert len(controller._filtered_servers) == 2
        controller._filter_applier._post_process.assert_called_once()
        controller._start_geolocation_batch_internal.assert_called_once()
        controller._update_ui.assert_called_once()

    def test_on_sort_filter_done_none_only_updates_ui(
        self, service: ServerDispatchService, controller: MagicMock
    ) -> None:
        """A None result leaves filtered servers untouched."""
        service.on_sort_filter_done(None)

        controller._filter_applier._post_process.assert_not_called()
        controller._update_ui.assert_called_once()


class TestCacheDispatch:
    """Tests for cache-fallback dispatch."""

    def test_current_seq_applies_cache_result(
        self,
        service: ServerDispatchService,
        callbacks: dict[str, Any],
    ) -> None:
        """The current fetch sequence forwards the cache result."""
        callbacks["get_refresh_seq"].return_value = 3

        service._dispatch_cache_load_result(3, [{"id": "1"}])

        callbacks["apply_cache_result"].assert_called_once_with([{"id": "1"}])

    def test_stale_cache_result_discarded(
        self,
        service: ServerDispatchService,
        callbacks: dict[str, Any],
    ) -> None:
        """A cache result from an older fetch is discarded."""
        callbacks["get_refresh_seq"].return_value = 3

        service._dispatch_cache_load_result(2, [{"id": "1"}])

        callbacks["apply_cache_result"].assert_not_called()

    def test_cache_error_forwarded_for_current_seq(
        self,
        service: ServerDispatchService,
        controller: MagicMock,
        callbacks: dict[str, Any],
    ) -> None:
        """The current fetch forwards cache errors to the controller."""
        callbacks["get_refresh_seq"].return_value = 5
        error = (RuntimeError, RuntimeError("boom"), None)
        value = RuntimeError("original")

        service._dispatch_cache_load_error(5, error, value)

        controller._on_cache_load_error.assert_called_once_with(error, value)

    def test_stale_cache_error_discarded(
        self,
        service: ServerDispatchService,
        controller: MagicMock,
        callbacks: dict[str, Any],
    ) -> None:
        """A cache error from an older fetch is discarded."""
        callbacks["get_refresh_seq"].return_value = 5

        service._dispatch_cache_load_error(
            4, (RuntimeError, RuntimeError("boom"), None), RuntimeError("original")
        )

        controller._on_cache_load_error.assert_not_called()

    def test_cache_load_result_splits_batches(
        self,
        service: ServerDispatchService,
        controller: MagicMock,
        callbacks: dict[str, Any],
    ) -> None:
        """A non-empty cache result loads the first batch and queues the rest."""
        controller.server_manager.get_load_batch_size.return_value = 1
        cached = [{"id": "1"}, {"id": "2"}]

        with patch("gui.common.toast_notification.show_toast"):
            service.on_cache_load_result(cached)

        callbacks["load_page"].assert_called_once_with([{"id": "1"}])
        assert controller._remaining_cached_servers == [{"id": "2"}]
        assert controller._has_loaded_all is False
        controller.apply_filters.assert_called_once_with(controller._current_filters)
        controller._update_ui.assert_called_once()
        controller.signals.status_updated.emit.assert_called_once()

    def test_cache_load_result_empty_shows_warning(
        self,
        service: ServerDispatchService,
        controller: MagicMock,
    ) -> None:
        """An empty cache result warns and reports no cache available."""
        with (
            patch(
                "gui.server_browser.services.server_dispatch_service."
                "DialogFactory.warning"
            ) as warning,
            patch("gui.common.toast_notification.show_toast"),
        ):
            service.on_cache_load_result([])

        controller.signals.servers_updated.emit.assert_called_once_with([])
        controller.signals.error_occurred.emit.assert_called_once_with(
            "No cache available"
        )
        warning.assert_called_once()

    def test_cache_load_error_updates_status(
        self, service: ServerDispatchService, controller: MagicMock
    ) -> None:
        """A cache load error emits status and error signals."""
        with patch("gui.common.toast_notification.show_toast"):
            service.on_cache_load_error(
                (RuntimeError, RuntimeError("inner"), None),
                RuntimeError("original"),
            )

        controller.signals.status_updated.emit.assert_called_once()
        controller.signals.error_occurred.emit.assert_called_once()


class TestRefreshError:
    """Tests for on_refresh_error."""

    def test_starts_cache_fallback_worker(
        self,
        service: ServerDispatchService,
        controller: MagicMock,
        callbacks: dict[str, Any],
    ) -> None:
        """A refresh error logs, toasts, and starts a cache fallback worker."""
        worker = _worker()
        callbacks["create_worker"].return_value = worker

        with patch("gui.common.toast_notification.show_toast") as toast:
            service.on_refresh_error((ValueError, ValueError("boom"), None))

        toast.assert_called_once()
        controller.signals.error_occurred.emit.assert_called_once()
        worker.signals.result.connect.assert_called_once()
        worker.signals.error.connect.assert_called_once()
        controller.threadpool.start.assert_called_once_with(worker)
        controller.signals.refresh_finished.emit.assert_called_once()
        callbacks["complete_refresh"].assert_called_once()

    def test_notifies_blocked_battlemetrics_once(
        self,
        service: ServerDispatchService,
        controller: MagicMock,
        callbacks: dict[str, Any],
    ) -> None:
        """A blocked BattleMetrics subscription is notified once."""
        controller._battlemetrics_api_client = MagicMock(subscription_blocked=True)
        callbacks["create_worker"].return_value = _worker()

        with patch("gui.common.toast_notification.show_toast"):
            service.on_refresh_error((RuntimeError, RuntimeError("bm"), None))

        assert controller._bm_blocked_notified is True
        controller.signals.battlemetrics_subscription_blocked.emit.assert_called()

    def test_worker_creation_failure_reports_critical_error(
        self,
        service: ServerDispatchService,
        controller: MagicMock,
        callbacks: dict[str, Any],
    ) -> None:
        """A failure while scheduling the fallback emits a critical status."""
        callbacks["create_worker"].side_effect = RuntimeError("cannot create")

        with patch("gui.common.toast_notification.show_toast"):
            service.on_refresh_error((ValueError, ValueError("boom"), None))

        controller.signals.status_updated.emit.assert_called_once_with(
            "Critical error loading servers."
        )
        controller.signals.refresh_finished.emit.assert_called_once()


class TestCatalogueMerge:
    """Tests for merge_fresh_into_catalogue."""

    def test_falls_back_to_fresh_without_cache(
        self, service: ServerDispatchService, controller: MagicMock
    ) -> None:
        """Without a cache service the fresh list is returned unchanged."""
        controller._cache_service = None
        fresh = [{"id": "1"}]

        assert service.merge_fresh_into_catalogue(fresh) is fresh

    def test_merges_cache_tail(
        self, service: ServerDispatchService, controller: MagicMock
    ) -> None:
        """Cached entries extend the fresh list."""
        controller._cache_service = MagicMock()
        controller._cache_service.get_servers.return_value = [
            {"id": "cached", "ip": "9.9.9.9", "port": 2302}
        ]

        merged = service.merge_fresh_into_catalogue(
            [{"id": "fresh", "ip": "1.1.1.1", "port": 2302}]
        )

        assert [s["id"] for s in merged] == ["cached", "fresh"]
