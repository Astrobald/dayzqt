"""Tests for ServerSortingPaginationManager."""

from typing import Any
from unittest.mock import Mock, patch

import pytest

from gui.server_browser.server_sorting_pagination_manager import (
    ServerSortingPaginationManager,
)


class _FakePrefs:
    """Minimal IPreferencesController for tests."""

    def __init__(self, overrides: dict[str, Any] | None = None) -> None:
        self._overrides = overrides or {}
        self.config_saved = Mock()

    def get(self, key: str, default: Any = None) -> Any:
        return self._overrides.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._overrides[key] = value

    def save_config(self) -> None:
        pass

    def get_config(self) -> dict[str, Any]:
        return dict(self._overrides)


@pytest.fixture
def prefs() -> _FakePrefs:
    return _FakePrefs()


@pytest.fixture
def manager(prefs: _FakePrefs) -> ServerSortingPaginationManager:
    return ServerSortingPaginationManager(
        preferences_controller=prefs,  # type: ignore[arg-type]
        sortable_columns=[1, 2, 3, 4, 5, 6],
        page_size=20,
        lazy_load_batch_size=10,
    )


class TestInit:
    """Tests for __init__."""

    def test_init_loads_config(self, prefs: _FakePrefs) -> None:
        prefs._overrides["server_page_size"] = 50
        prefs._overrides["server_max_pages"] = 100
        m = ServerSortingPaginationManager(
            preferences_controller=prefs,  # type: ignore[arg-type]
            sortable_columns=[1, 2, 3],
        )
        assert m.pagination_state.page_size == 50
        assert m._max_pages == 100

    def test_init_connects_signal(self, prefs: _FakePrefs) -> None:
        m = ServerSortingPaginationManager(
            preferences_controller=prefs,  # type: ignore[arg-type]
            sortable_columns=[1, 2, 3],
        )
        prefs.config_saved.connect.assert_called_once_with(m._on_config_changed)


class TestConfigChanged:
    """Tests for _on_config_changed (lines 91-103)."""

    def test_reloads_max_pages(
        self, manager: ServerSortingPaginationManager, prefs: _FakePrefs
    ) -> None:
        """Trigger _on_config_changed and verify max_pages reloads."""
        prefs._overrides["server_max_pages"] = 500
        manager._on_config_changed()
        assert manager._max_pages == 500

    def test_reloads_page_size(
        self, manager: ServerSortingPaginationManager, prefs: _FakePrefs
    ) -> None:
        """Trigger _on_config_changed and verify page_size reloads."""
        prefs._overrides["server_page_size"] = 30
        manager._on_config_changed()
        assert manager.pagination_state.page_size == 30

    def test_preserves_server_sorter(
        self, manager: ServerSortingPaginationManager
    ) -> None:
        """_on_config_changed must not wipe the session sort state: the
        sorter holds the user's column/direction, not config values."""
        manager.set_sort_column(2)
        old_sorter = manager.server_sorter
        manager._on_config_changed()
        assert manager.server_sorter is old_sorter
        assert manager.get_current_sort_state() == (2, True)

    def test_keeps_pagination_state_when_page_size_unchanged(
        self, manager: ServerSortingPaginationManager, prefs: _FakePrefs
    ) -> None:
        """Unrelated config saves must not reset the mirrored page."""
        prefs._overrides["server_max_pages"] = 500
        old_state = manager.pagination_state
        manager._on_config_changed()
        assert manager.pagination_state is old_state


class TestSorting:
    """Tests for sort_servers, sort column, sort state."""

    def test_sort_servers_with_column(
        self, manager: ServerSortingPaginationManager
    ) -> None:
        servers = [{"id": "1", "players": 1}, {"id": "2", "players": 5}]
        result = manager.sort_servers(servers, column=3, ascending=False)
        assert len(result) == 2
        assert result[0]["id"] == "2"

    def test_sort_servers_default_column(
        self, manager: ServerSortingPaginationManager
    ) -> None:
        servers = [{"id": "1", "players": 1}, {"id": "2", "players": 5}]
        result = manager.sort_servers(servers)
        assert len(result) == 2

    def test_sort_servers_empty_list(
        self, manager: ServerSortingPaginationManager
    ) -> None:
        result: list[dict[str, Any]] = manager.sort_servers([], column=3)
        assert result == []

    def test_sort_servers_always_recomputes(
        self, manager: ServerSortingPaginationManager
    ) -> None:
        """Sort must recompute on every call: a length-only cache key
        could return a stale ordering for a different server list."""
        servers = [{"id": "1", "players": 1}]
        manager.sort_servers(servers, column=3, ascending=True)
        with patch.object(
            manager.server_sorter, "sort", wraps=manager.server_sorter.sort
        ) as mock_sort:
            manager.sort_servers(servers, column=3, ascending=True)
            mock_sort.assert_called_once()


class TestSortColumnAndState:
    """Tests for get_current_sort_state, is_sorting_enabled_for_column."""

    def test_get_current_sort_state(
        self, manager: ServerSortingPaginationManager
    ) -> None:
        manager.set_sort_column(2)
        state = manager.get_current_sort_state()
        assert state == (2, True)

    def test_is_sorting_enabled_for_column(
        self, manager: ServerSortingPaginationManager
    ) -> None:
        assert manager.is_sorting_enabled_for_column(2) is True
        assert manager.is_sorting_enabled_for_column(99) is False

    def test_set_sort_column(self, manager: ServerSortingPaginationManager) -> None:
        manager.set_sort_column(1)
        assert manager.server_sorter._sort_column == 1


class TestPagination:
    """Tests for pagination methods."""

    def test_current_page(self, manager: ServerSortingPaginationManager) -> None:
        assert manager.get_current_page() == 0

    def test_total_pages(self, manager: ServerSortingPaginationManager) -> None:
        assert manager.get_total_pages(100) == 5  # 100/20 = 5

    def test_can_go_previous_at_page_0(
        self, manager: ServerSortingPaginationManager
    ) -> None:
        assert manager.can_go_previous() is False

    def test_can_go_previous_after_page_change(
        self, manager: ServerSortingPaginationManager
    ) -> None:
        manager.go_to_page(1, 100)
        assert manager.can_go_previous() is True

    def test_can_go_next(self, manager: ServerSortingPaginationManager) -> None:
        assert manager.can_go_next(5) is True

    def test_can_go_next_at_last_page(
        self, manager: ServerSortingPaginationManager
    ) -> None:
        manager.go_to_page(4, 100)
        assert manager.can_go_next(5) is False

    def test_go_to_page(self, manager: ServerSortingPaginationManager) -> None:
        manager.go_to_page(2, 100)
        assert manager.get_current_page() == 2

    def test_get_page_servers(self, manager: ServerSortingPaginationManager) -> None:
        all_servers = [{"id": str(i)} for i in range(50)]
        page = manager.get_page_servers(all_servers)
        assert len(page) == 20

    def test_get_page_info_with_pages(
        self, manager: ServerSortingPaginationManager
    ) -> None:
        info = manager.get_page_info(5)
        assert "Page 1 of 5" in info

    def test_get_page_info_zero_pages(
        self, manager: ServerSortingPaginationManager
    ) -> None:
        info = manager.get_page_info(0)
        assert info == "Page 1 of 1"


class TestCaching:
    """Tests for cache config methods."""

    def test_is_cache_enabled_default(
        self, manager: ServerSortingPaginationManager, prefs: _FakePrefs
    ) -> None:
        prefs._overrides["server_cache_enabled"] = True
        assert manager.is_cache_enabled() is True

    def test_is_cache_enabled_disabled(
        self, manager: ServerSortingPaginationManager, prefs: _FakePrefs
    ) -> None:
        prefs._overrides["server_cache_enabled"] = False
        assert manager.is_cache_enabled() is False

    def test_get_cache_ttl_default(
        self, manager: ServerSortingPaginationManager, prefs: _FakePrefs
    ) -> None:
        prefs._overrides["server_cache_ttl"] = 300
        assert manager.get_cache_ttl() == 300


class TestAutoRefresh:
    """Tests for auto-refresh methods."""

    def test_start_auto_refresh(
        self, manager: ServerSortingPaginationManager, qtbot: Any
    ) -> None:
        manager.start_auto_refresh(30)
        qtbot.wait(10)
        assert manager.is_auto_refresh_enabled() is True

    def test_stop_auto_refresh(
        self, manager: ServerSortingPaginationManager, qtbot: Any
    ) -> None:
        manager.start_auto_refresh(30)
        qtbot.wait(10)
        manager.stop_auto_refresh()
        assert manager.is_auto_refresh_enabled() is False

    def test_on_refresh_timeout_emits_signal(
        self, manager: ServerSortingPaginationManager
    ) -> None:
        captured: list[bool] = []
        manager.refresh_requested.connect(lambda: captured.append(True))
        manager._on_refresh_timeout()
        assert len(captured) == 1

    def test_refresh_requested_property(
        self, manager: ServerSortingPaginationManager
    ) -> None:
        sig = manager.refresh_requested
        assert sig is not None

    def test_config_change_applies_auto_refresh_interval(
        self, manager: ServerSortingPaginationManager, prefs: _FakePrefs, qtbot: Any
    ) -> None:
        """A settings save must retarget the running refresh timer."""
        prefs._overrides["auto_refresh_interval"] = 120
        manager._on_config_changed()
        assert manager._refresh_timer.interval() == 120_000
        assert manager.is_auto_refresh_enabled() is True

    def test_config_change_disables_auto_refresh(
        self, manager: ServerSortingPaginationManager, prefs: _FakePrefs, qtbot: Any
    ) -> None:
        manager.start_auto_refresh(30)
        prefs._overrides["auto_refresh_enabled"] = False
        manager._on_config_changed()
        assert manager.is_auto_refresh_enabled() is False

    def test_config_change_zero_interval_is_clamped(
        self, manager: ServerSortingPaginationManager, prefs: _FakePrefs, qtbot: Any
    ) -> None:
        """A zero/negative interval must not turn the timer into a busy loop."""
        prefs._overrides["auto_refresh_interval"] = 0
        manager._on_config_changed()
        assert manager._refresh_timer.interval() == 1000

    def test_unrelated_config_save_keeps_timer_state(
        self, manager: ServerSortingPaginationManager, prefs: _FakePrefs, qtbot: Any
    ) -> None:
        """Unrelated saves must not restart the refresh countdown."""
        prefs._overrides["auto_refresh_interval"] = 120
        manager._on_config_changed()
        state = manager._auto_refresh_state
        prefs._overrides["server_max_pages"] = 500
        manager._on_config_changed()
        assert manager._auto_refresh_state == state
        assert manager._refresh_timer.interval() == 120_000


class TestCountryList:
    """Tests for update_country_list (lines 224-235)."""

    def test_update_country_list(self, manager: ServerSortingPaginationManager) -> None:
        servers = [
            {"id": "1", "country": "US"},
            {"id": "2", "country": "DE"},
            {"id": "3", "country": "US"},
            {"id": "4", "country": ""},
        ]
        with patch(
            "core.services.geolocation.country_resolver.CountryResolver.get_instance"
        ) as mock_get_instance:
            mock_resolver = Mock()
            mock_resolver.get_country.side_effect = lambda s: s.get("country", "")
            mock_get_instance.return_value = mock_resolver
            result = manager.update_country_list(servers)
            assert sorted(result) == ["DE", "US"]

    def test_update_country_list_empty(
        self, manager: ServerSortingPaginationManager
    ) -> None:
        with patch(
            "core.services.geolocation.country_resolver.CountryResolver.get_instance"
        ) as mock_get_instance:
            mock_resolver = Mock()
            mock_resolver.get_country.return_value = None
            mock_get_instance.return_value = mock_resolver
            result = manager.update_country_list([])
            assert result == []


class TestLazyLoading:
    """Tests for should_load_more and get_load_batch_size."""

    def test_should_load_more_true(self) -> None:
        assert ServerSortingPaginationManager.should_load_more(5, 10) is True

    def test_should_load_more_false(self) -> None:
        assert ServerSortingPaginationManager.should_load_more(10, 10) is False

    def test_get_load_batch_size(self, manager: ServerSortingPaginationManager) -> None:
        assert manager.get_load_batch_size() == 10
