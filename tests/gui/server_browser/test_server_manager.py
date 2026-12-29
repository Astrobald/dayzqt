"""Unit tests for ServerManager facade.

Covers all delegation methods to the sub-managers, the ``server_source``
property getter/setter, ``__str__``, and configuration constants.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, Mock

import pytest

from core.interfaces.infrastructure_interfaces import (
    IServerManagerService,
)
from core.interfaces.mod_interfaces import IModMetadataProvider
from core.interfaces.server_interfaces import IServerSource
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.services.geolocation.geolocation_service.main import (
    GeolocationService as IPGeolocationService,
)
from core.services.servers.async_a2s_query_service import (
    AsyncA2SQueryService as A2SQueryService,
)
from gui.server_browser.model.server_manager import ServerManager
from gui.server_browser.services.server_sorting_pagination_manager import (
    ServerSortingPaginationManager,
)
from tests.mock_factories import make_service_mock


class _FakePrefs:
    """Minimal IPreferencesController stub for ServerManager tests.

    Uses a Mock for ``config_saved`` so ``ServerSortingPaginationManager``
    can call ``.connect()`` during construction without a real Qt signal.
    """

    def __init__(self, overrides: dict[str, Any] | None = None) -> None:
        self._overrides: dict[str, Any] = overrides or {}
        self.config_saved = Mock()

    def get(self, key: str, default: Any = None) -> Any:
        return self._overrides.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._overrides[key] = value

    def save_config(self) -> None:
        pass

    def get_config(self) -> dict[str, Any]:
        return dict(self._overrides)


def _make_prefs() -> _FakePrefs:
    return _FakePrefs({"server_page_size": 20, "server_max_pages": 200})


@pytest.fixture
def mock_server_source() -> MagicMock:
    return make_service_mock(IServerSource)


@pytest.fixture
def mock_prefs() -> _FakePrefs:
    return _make_prefs()


@pytest.fixture
def mock_launcher() -> MagicMock:
    return make_service_mock()


@pytest.fixture
def mock_a2s() -> MagicMock:
    return make_service_mock(A2SQueryService)


@pytest.fixture
def mock_mod_metadata() -> MagicMock:
    return make_service_mock(IModMetadataProvider)


@pytest.fixture
def mock_steam() -> MagicMock:
    return make_service_mock(ISteamIntegrationService)


@pytest.fixture
def mock_server_mgr_svc() -> MagicMock:
    return make_service_mock(IServerManagerService, is_favorite=False)


@pytest.fixture
def mock_geo_service() -> MagicMock | None:
    return make_service_mock(IPGeolocationService)


@pytest.fixture
def manager(
    mock_server_source: MagicMock,
    mock_prefs: _FakePrefs,
    mock_launcher: MagicMock,
    mock_a2s: MagicMock,
    mock_mod_metadata: MagicMock,
    mock_steam: MagicMock,
    mock_server_mgr_svc: MagicMock,
    mock_geo_service: MagicMock | None,
) -> ServerManager:
    m = ServerManager(
        server_source=mock_server_source,
        preferences_controller=mock_prefs,  # type: ignore[arg-type]
        launcher_controller=mock_launcher,
        a2s_query_service=mock_a2s,
        mod_metadata_provider=mock_mod_metadata,
        steam_integration_service=mock_steam,
        server_manager_service=mock_server_mgr_svc,
        ip_geolocation_service=mock_geo_service,
        sortable_columns=[1, 2, 3, 4, 5, 6],
        page_size=20,
    )
    # Replace sub-managers with mocks for delegation verification
    m._data = MagicMock(name="_data")
    m._sorting_pagination = MagicMock(name="_sorting_pagination")
    m._sorting_pagination._max_pages = 200
    m._sorting_pagination.pagination_state = MagicMock(page_size=20)
    m._sorting_pagination.refresh_requested = Mock(name="refresh_requested")
    return m


class TestInit:
    """__init__ and attribute wiring."""

    def test_sub_managers_constructed(
        self,
        mock_server_source: MagicMock,
        mock_prefs: _FakePrefs,
        mock_launcher: MagicMock,
        mock_a2s: MagicMock,
        mock_mod_metadata: MagicMock,
        mock_steam: MagicMock,
        mock_server_mgr_svc: MagicMock,
        mock_geo_service: MagicMock | None,
    ) -> None:
        """ServerManager wires sub-managers from its constructor args."""
        from gui.server_browser.model.server_data_manager import ServerDataManager

        m = ServerManager(
            server_source=mock_server_source,
            preferences_controller=mock_prefs,  # type: ignore[arg-type]
            launcher_controller=mock_launcher,
            a2s_query_service=mock_a2s,
            mod_metadata_provider=mock_mod_metadata,
            steam_integration_service=mock_steam,
            server_manager_service=mock_server_mgr_svc,
            ip_geolocation_service=mock_geo_service,
            sortable_columns=[1, 2, 3, 4, 5, 6],
            page_size=20,
        )
        assert isinstance(m._data, ServerDataManager)
        assert isinstance(m._sorting_pagination, ServerSortingPaginationManager)
        assert m.ip_geolocation_service is mock_geo_service
        assert m.mod_metadata_provider is mock_mod_metadata
        assert m.steam_integration_service is mock_steam
        assert m.server_manager_service is mock_server_mgr_svc
        assert m.server_filters_widget is None

    def test_str_representation(self, manager: ServerManager) -> None:
        result = str(manager)
        assert "<ServerManager" in result
        assert "page_size=" in result
        assert "max_pages=" in result

    def test_refresh_requested_property(self, manager: ServerManager) -> None:
        """refresh_requested forwards to sub-manager (line 312)."""
        result = manager.refresh_requested
        assert result is manager._sorting_pagination.refresh_requested


class TestServerSourceProperty:
    """server_source getter and setter."""

    def test_server_source_getter(self, manager: ServerManager) -> None:
        """Getter returns from sub-manager (line 146)."""
        manager._data.server_source = MagicMock(spec=IServerSource)
        assert manager.server_source is manager._data.server_source

    def test_server_source_setter(self, manager: ServerManager) -> None:
        """Setter propagates to sub-manager (lines 148-157)."""
        new_source = MagicMock(spec=IServerSource)
        manager.server_source = new_source
        assert manager._data.server_source is new_source


class TestDataManagement:
    """Data management delegation methods."""

    def test_load_servers_from_cache(self, manager: ServerManager) -> None:
        """load_servers_from_cache delegates to _data (line 198)."""
        expected = [{"id": "1", "name": "A"}]
        manager._data.load_servers_from_cache.return_value = expected  # type: ignore[attr-defined]
        result = manager.load_servers_from_cache()
        assert result is expected
        manager._data.load_servers_from_cache.assert_called_once()  # type: ignore[attr-defined]

    def test_fetch_servers(self, manager: ServerManager) -> None:
        """fetch_servers delegates to _data with pagination params (lines 200-214)."""
        filters: dict[str, Any] = {"map": "chernarus"}
        progress = Mock()
        manager._data.fetch_servers.return_value = [{"id": "1"}]  # type: ignore[attr-defined]
        result = manager.fetch_servers(
            force_refresh=True,
            filters=filters,
            progress_callback=progress,
        )
        assert result == [{"id": "1"}]
        manager._data.fetch_servers.assert_called_once_with(  # type: ignore[attr-defined]
            force_refresh=True,
            filters=filters,
            max_pages=manager._sorting_pagination._max_pages,
            page_size=manager._sorting_pagination.pagination_state.page_size,
            progress_callback=progress,
        )

    def test_fetch_servers_no_callback(self, manager: ServerManager) -> None:
        """fetch_servers with progress_callback=None (line 204)."""
        manager._data.fetch_servers.return_value = []  # type: ignore[attr-defined]
        manager.fetch_servers(force_refresh=False, filters={})

    def test_refresh_server_data_if_needed(self, manager: ServerManager) -> None:
        """refresh_server_data_if_needed delegates to _data (line 218)."""
        server = {"id": "1", "name": "Test"}
        manager._data.refresh_server_data_if_needed.return_value = server  # type: ignore[attr-defined]
        result = manager.refresh_server_data_if_needed(server)
        assert result is server
        manager._data.refresh_server_data_if_needed.assert_called_once_with(server)  # type: ignore[attr-defined]


class TestSorting:
    """Sorting delegation methods."""

    def test_sort_servers(self, manager: ServerManager) -> None:
        """sort_servers delegates to _sorting_pagination (line 235)."""
        servers = [{"id": "1"}, {"id": "2"}]
        manager._sorting_pagination.sort_servers.return_value = servers  # type: ignore[attr-defined]
        result = manager.sort_servers(servers, column=2, ascending=True)
        assert result is servers
        manager._sorting_pagination.sort_servers.assert_called_once_with(  # type: ignore[attr-defined]
            servers, 2, True
        )

    def test_set_sort_column(self, manager: ServerManager) -> None:
        """set_sort_column delegates (line 239)."""
        manager.set_sort_column(2)
        manager._sorting_pagination.set_sort_column.assert_called_once_with(2)  # type: ignore[attr-defined]

    def test_get_current_sort_state(self, manager: ServerManager) -> None:
        """get_current_sort_state delegates (line 243)."""
        expected = (2, True)
        manager._sorting_pagination.get_current_sort_state.return_value = expected  # type: ignore[attr-defined]
        assert manager.get_current_sort_state() == expected

    def test_is_sorting_enabled_for_column(self, manager: ServerManager) -> None:
        """is_sorting_enabled_for_column delegates (line 247)."""
        manager._sorting_pagination.is_sorting_enabled_for_column.return_value = True  # type: ignore[attr-defined]
        assert manager.is_sorting_enabled_for_column(2) is True


class TestPagination:
    """Pagination delegation methods."""

    def test_get_current_page(self, manager: ServerManager) -> None:
        manager._sorting_pagination.get_current_page.return_value = 1  # type: ignore[attr-defined]
        assert manager.get_current_page() == 1

    def test_get_total_pages(self, manager: ServerManager) -> None:
        manager._sorting_pagination.get_total_pages.return_value = 5  # type: ignore[attr-defined]
        assert manager.get_total_pages(100) == 5

    def test_can_go_previous(self, manager: ServerManager) -> None:
        manager._sorting_pagination.can_go_previous.return_value = True  # type: ignore[attr-defined]
        assert manager.can_go_previous() is True

    def test_can_go_next(self, manager: ServerManager) -> None:
        manager._sorting_pagination.can_go_next.return_value = False  # type: ignore[attr-defined]
        assert manager.can_go_next(3) is False

    def test_go_to_page(self, manager: ServerManager) -> None:
        manager.go_to_page(1, 5)
        manager._sorting_pagination.go_to_page.assert_called_once_with(1, 5)  # type: ignore[attr-defined]

    def test_get_page_servers(self, manager: ServerManager) -> None:
        servers = [{"id": "1"}]
        manager._sorting_pagination.get_page_servers.return_value = servers  # type: ignore[attr-defined]
        result = manager.get_page_servers(servers)
        assert result is servers

    def test_get_page_info(self, manager: ServerManager) -> None:
        manager._sorting_pagination.get_page_info.return_value = "Page 1 of 5"  # type: ignore[attr-defined]
        assert manager.get_page_info(5) == "Page 1 of 5"


class TestCaching:
    """Cache delegation methods."""

    def test_is_cache_enabled(self, manager: ServerManager) -> None:
        manager._sorting_pagination.is_cache_enabled.return_value = True  # type: ignore[attr-defined]
        assert manager.is_cache_enabled() is True

    def test_get_cache_ttl(self, manager: ServerManager) -> None:
        manager._sorting_pagination.get_cache_ttl.return_value = 180  # type: ignore[attr-defined]
        assert manager.get_cache_ttl() == 180


class TestAutoRefresh:
    """Auto-refresh delegation methods."""

    def test_start_auto_refresh(self, manager: ServerManager) -> None:
        manager.start_auto_refresh(30)
        manager._sorting_pagination.start_auto_refresh.assert_called_once_with(30)  # type: ignore[attr-defined]

    def test_stop_auto_refresh(self, manager: ServerManager) -> None:
        manager.stop_auto_refresh()
        manager._sorting_pagination.stop_auto_refresh.assert_called_once()  # type: ignore[attr-defined]

    def test_is_auto_refresh_enabled(self, manager: ServerManager) -> None:
        manager._sorting_pagination.is_auto_refresh_enabled.return_value = True  # type: ignore[attr-defined]
        assert manager.is_auto_refresh_enabled() is True


class TestDataProcessing:
    """Data processing delegation methods."""

    def test_update_country_list(self, manager: ServerManager) -> None:
        countries = ["FR", "US", "DE"]
        manager._sorting_pagination.update_country_list.return_value = countries  # type: ignore[attr-defined]
        assert manager.update_country_list([]) == countries

    def test_get_load_batch_size(self, manager: ServerManager) -> None:
        manager._sorting_pagination.get_load_batch_size.return_value = 20  # type: ignore[attr-defined]
        assert manager.get_load_batch_size() == 20


class TestLazyLoading:
    """Lazy loading delegation methods."""

    def test_should_load_more_static_true(self) -> None:
        """should_load_more delegates to static method (lines 326-331)."""
        assert ServerManager.should_load_more(5, 10) is True

    def test_should_load_more_static_false(self) -> None:
        assert ServerManager.should_load_more(10, 10) is False


class TestPreferenceConstants:
    """Verify preference key constants are accessible."""

    def test_constants(self, manager: ServerManager) -> None:
        assert ServerManager.PREF_SERVER_PAGE_SIZE == "server_page_size"
        assert ServerManager.PREF_SERVER_MAX_PAGES == "server_max_pages"
        assert ServerManager.PREF_SERVER_CACHE_ENABLED == "server_cache_enabled"
        assert ServerManager.PREF_SERVER_CACHE_TTL == "server_cache_ttl"
        assert ServerManager.PREF_USER_LATITUDE == "user_latitude"
        assert ServerManager.PREF_USER_LONGITUDE == "user_longitude"
