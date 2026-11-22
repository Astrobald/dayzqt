"""Tests for gui.server_browser.components.pagination_manager.PaginationManager."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from gui.server_browser.components.pagination_manager import PaginationManager


def _make_controller() -> MagicMock:
    controller = MagicMock()
    controller._all_servers = []
    controller._filtered_servers = []
    controller._page_size = 10
    controller._current_page = 0
    controller._has_loaded_all = True
    controller._remaining_cached_servers = []
    controller._current_filters = []
    controller.server_manager = MagicMock()
    controller.server_manager.can_go_next.return_value = True
    controller.server_manager.can_go_previous.return_value = True
    controller.server_manager.get_load_batch_size.return_value = 10
    controller._needs_sort = False
    # Mirror the real pipeline: _process_and_load_servers appends the
    # processed servers to _all_servers.
    controller._server_loader = MagicMock()

    def _process_and_load(servers: list[dict[str, Any]], cache_type: str) -> None:
        controller._all_servers.extend(s.copy() for s in servers)

    controller._server_loader._process_and_load_servers.side_effect = _process_and_load
    return controller


class TestNavigateNext:
    """Tests for navigate with 'next' direction."""

    def test_next_increments_page_when_allowed(self) -> None:
        controller = _make_controller()
        controller._filtered_servers = [{"id": str(i)} for i in range(25)]
        pm = PaginationManager(controller=controller)
        pm.navigate("next")
        assert controller._current_page == 1
        controller.server_manager.go_to_page.assert_called_once()

    def test_next_stays_same_when_not_allowed(self) -> None:
        controller = _make_controller()
        controller._filtered_servers = [{"id": str(i)} for i in range(10)]
        pm = PaginationManager(controller=controller)
        pm.navigate("next")
        assert controller._current_page == 0
        controller.server_manager.go_to_page.assert_called_once()

    def test_next_ignores_stale_mirror_state(self) -> None:
        """can_go_next reflects PaginationState, which refresh/filter/config
        paths leave stale; _current_page must stay authoritative."""
        controller = _make_controller()
        controller.server_manager.can_go_next.return_value = False
        controller._filtered_servers = [{"id": str(i)} for i in range(25)]
        pm = PaginationManager(controller=controller)
        pm.navigate("next")
        assert controller._current_page == 1

    def test_next_calls_side_effects(self) -> None:
        controller = _make_controller()
        controller._filtered_servers = [{"id": str(i)} for i in range(25)]
        pm = PaginationManager(controller=controller)
        pm.navigate("next")
        controller._start_geolocation_for_page.assert_called_once()
        controller._update_ui.assert_called_once()


class TestNavigatePrevious:
    """Tests for navigate with 'previous' direction."""

    def test_previous_decrements_page_when_allowed(self) -> None:
        controller = _make_controller()
        controller._current_page = 2
        controller._filtered_servers = [{"id": str(i)} for i in range(25)]
        pm = PaginationManager(controller=controller)
        pm.navigate("previous")
        assert controller._current_page == 1
        controller.server_manager.go_to_page.assert_called_once()

    def test_previous_stays_same_when_not_allowed(self) -> None:
        controller = _make_controller()
        controller._filtered_servers = [{"id": str(i)} for i in range(10)]
        pm = PaginationManager(controller=controller)
        pm.navigate("previous")
        assert controller._current_page == 0
        controller.server_manager.go_to_page.assert_called_once()


class TestNavigateEdgeCases:
    """Tests for navigate edge cases."""

    def test_invalid_direction_does_nothing(self) -> None:
        controller = _make_controller()
        controller._filtered_servers = [{"id": str(i)} for i in range(25)]
        pm = PaginationManager(controller=controller)
        pm.navigate("invalid")
        assert controller._current_page == 0
        controller.server_manager.go_to_page.assert_called_once()

    def test_next_with_empty_filtered_servers(self) -> None:
        controller = _make_controller()
        pm = PaginationManager(controller=controller)
        pm.navigate("next")
        assert controller._current_page == 0


class TestGetCurrentPageServers:
    """Tests for get_current_page_servers."""

    def test_returns_slice(self) -> None:
        controller = _make_controller()
        controller._filtered_servers = [{"id": str(i)} for i in range(25)]
        controller._page_size = 10
        controller._current_page = 1
        pm = PaginationManager(controller=controller)
        result = pm.get_current_page_servers()
        assert len(result) == 10
        assert result[0]["id"] == "10"
        assert result[-1]["id"] == "19"

    def test_returns_empty_when_no_servers(self) -> None:
        controller = _make_controller()
        pm = PaginationManager(controller=controller)
        result = pm.get_current_page_servers()
        assert result == []

    def test_page_beyond_range_returns_partial(self) -> None:
        controller = _make_controller()
        controller._filtered_servers = [{"id": str(i)} for i in range(5)]
        controller._page_size = 10
        controller._current_page = 0
        pm = PaginationManager(controller=controller)
        result = pm.get_current_page_servers()
        assert len(result) == 5


class TestGetPageInfo:
    """Tests for get_page_info."""

    def test_normal_page_info(self) -> None:
        controller = _make_controller()
        controller._filtered_servers = [{"id": str(i)} for i in range(25)]
        controller._page_size = 10
        controller._current_page = 1
        pm = PaginationManager(controller=controller)
        assert pm.get_page_info() == "Page 2 of 3"

    def test_empty_servers_shows_page_1_of_1(self) -> None:
        controller = _make_controller()
        pm = PaginationManager(controller=controller)
        assert pm.get_page_info() == "Page 1 of 1"

    def test_first_page(self) -> None:
        controller = _make_controller()
        controller._filtered_servers = [{"id": str(i)} for i in range(20)]
        controller._page_size = 10
        pm = PaginationManager(controller=controller)
        assert pm.get_page_info() == "Page 1 of 2"


class TestLoadMoreIfNeeded:
    """Tests for load_more_if_needed."""

    def test_no_load_when_has_loaded_all(self) -> None:
        controller = _make_controller()
        controller._has_loaded_all = True
        controller._remaining_cached_servers = [{"id": "1"}]
        pm = PaginationManager(controller=controller)
        pm.load_more_if_needed()
        controller.apply_filters.assert_not_called()

    def test_no_load_when_no_remaining_cached(self) -> None:
        controller = _make_controller()
        controller._has_loaded_all = False
        controller._remaining_cached_servers = []
        pm = PaginationManager(controller=controller)
        pm.load_more_if_needed()
        controller.apply_filters.assert_not_called()

    def test_loads_when_needed(self) -> None:
        controller = _make_controller()
        controller._has_loaded_all = False
        controller._remaining_cached_servers = [{"id": str(i)} for i in range(15)]
        controller._all_servers = [{"id": "0"}]
        controller._current_page = 1
        controller._page_size = 10
        pm = PaginationManager(controller=controller)
        pm.load_more_if_needed()
        assert len(controller._all_servers) == 11
        assert len(controller._remaining_cached_servers) == 5
        assert controller._has_loaded_all is False
        controller.apply_filters.assert_called_once()

    def test_load_more_flags_list_for_resort(self) -> None:
        """Cached servers carry no api_rank: the list must be re-sorted
        so house ranks are re-assigned before filtering."""
        controller = _make_controller()
        controller._has_loaded_all = False
        controller._remaining_cached_servers = [{"id": str(i)} for i in range(15)]
        controller._all_servers = [{"id": "0"}]
        controller._current_page = 1
        controller._page_size = 10
        pm = PaginationManager(controller=controller)
        pm.load_more_if_needed()
        controller._server_loader._process_and_load_servers.assert_called_once_with(
            [{"id": str(i)} for i in range(10)], "cache"
        )
        assert controller._needs_sort is True

    def test_loads_all_when_last_batch(self) -> None:
        controller = _make_controller()
        controller._has_loaded_all = False
        controller._remaining_cached_servers = [{"id": str(i)} for i in range(5)]
        controller._all_servers = []
        controller._current_page = 0
        controller._page_size = 10
        pm = PaginationManager(controller=controller)
        pm.load_more_if_needed()
        assert len(controller._all_servers) == 5
        assert len(controller._remaining_cached_servers) == 0
        assert controller._has_loaded_all is True
        controller.apply_filters.assert_called_once()

    def test_no_load_when_current_loaded_exceeds_needed(self) -> None:
        controller = _make_controller()
        controller._has_loaded_all = False
        controller._remaining_cached_servers = [{"id": "extra"}]
        controller._all_servers = [{"id": str(i)} for i in range(30)]
        controller._current_page = 0
        controller._page_size = 10
        pm = PaginationManager(controller=controller)
        pm.load_more_if_needed()
        controller.apply_filters.assert_not_called()
