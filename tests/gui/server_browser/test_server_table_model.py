"""Unit tests for ServerTableModel.

Covers data/role resolution, headerData, incremental server updates,
server retrieval, and display/tooltip formatting for each column.
"""

from __future__ import annotations

from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtCore import QModelIndex, Qt

from core.interfaces.infrastructure_interfaces import (
    IPreferencesController,
    IServerManagerService,
)
from gui.server_browser.selected_server_cache import ISelectedServerCache
from gui.server_browser.server_table_model import ServerTableModel
from gui.theme.colors import install_favorite_colors


@pytest.fixture
def mock_server_manager() -> MagicMock:
    mgr = MagicMock(spec=IServerManagerService)
    mgr.is_favorite.return_value = False
    return mgr


@pytest.fixture
def mock_prefs() -> MagicMock:
    return MagicMock(spec=IPreferencesController)


@pytest.fixture
def mock_mods_cache() -> MagicMock:
    cache = MagicMock(spec=ISelectedServerCache)
    cache.get_mods_cache.return_value = None
    return cache


@pytest.fixture
def mock_country_resolver() -> MagicMock:
    resolver = MagicMock()
    resolver.get_country.return_value = None
    return resolver


@pytest.fixture
def model(
    mock_server_manager: MagicMock,
    mock_mods_cache: MagicMock,
    mock_country_resolver: MagicMock,
    qapp: Any,
) -> ServerTableModel:
    return ServerTableModel(
        server_manager_service=mock_server_manager,
        mods_cache=mock_mods_cache,
        country_resolver=mock_country_resolver,
    )


def _make_index(model: ServerTableModel, row: int, col: int) -> QModelIndex:
    return model.index(row, col)


class TestRowCountColumnCount:
    def test_empty_model_row_count(self, model: ServerTableModel) -> None:
        assert model.rowCount() == 0

    def test_row_count_after_set_servers(self, model: ServerTableModel) -> None:
        model.set_servers([{"id": "1"}, {"id": "2"}])
        assert model.rowCount() == 2

    def test_column_count(self, model: ServerTableModel) -> None:
        assert model.columnCount() == 7  # default headers

    def test_custom_headers(self, mock_server_manager: MagicMock, qapp: Any) -> None:
        m = ServerTableModel(
            server_manager_service=mock_server_manager,
            headers=["A", "B", "C"],
        )
        assert m.columnCount() == 3


class TestHeaderData:
    def test_horizontal_display(self, model: ServerTableModel) -> None:
        assert model.headerData(0, Qt.Orientation.Horizontal) == "Fav"
        assert model.headerData(2, Qt.Orientation.Horizontal) == "Name"

    def test_vertical_returns_none(self, model: ServerTableModel) -> None:
        assert model.headerData(0, Qt.Orientation.Vertical) is None

    def test_non_display_role_returns_none(self, model: ServerTableModel) -> None:
        assert (
            model.headerData(0, Qt.Orientation.Horizontal, Qt.ItemDataRole.DisplayRole)
            == "Fav"
        )
        assert (
            model.headerData(
                0, Qt.Orientation.Horizontal, Qt.ItemDataRole.TextAlignmentRole
            )
            is None
        )

    def test_section_out_of_range(self, model: ServerTableModel) -> None:
        assert model.headerData(99, Qt.Orientation.Horizontal) is None


class TestDataRoles:
    """data() method for various roles and indices."""

    def test_invalid_index_returns_none(self, model: ServerTableModel) -> None:
        assert model.data(QModelIndex(), Qt.ItemDataRole.DisplayRole) is None

    def test_row_out_of_range(self, model: ServerTableModel) -> None:
        model.set_servers([{"id": "1", "name": "srv"}])
        invalid_row = model.index(5, 0)
        assert model.data(invalid_row, Qt.ItemDataRole.DisplayRole) is None

    def test_col_out_of_range(self, model: ServerTableModel) -> None:
        model.set_servers([{"id": "1", "name": "srv"}])
        invalid_col = model.index(0, 99)
        assert model.data(invalid_col, Qt.ItemDataRole.DisplayRole) is None

    def test_display_role_name(self, model: ServerTableModel) -> None:
        model.set_servers([{"name": "MyServer"}])
        idx = _make_index(model, 0, 2)  # "Name" column
        assert model.data(idx, Qt.ItemDataRole.DisplayRole) == "MyServer"

    def test_display_role_missing_name(self, model: ServerTableModel) -> None:
        model.set_servers([{}])
        idx = _make_index(model, 0, 2)
        assert model.data(idx, Qt.ItemDataRole.DisplayRole) == "N/A"

    def test_display_role_name_passworded(self, model: ServerTableModel) -> None:
        model.set_servers([{"name": "Locked", "password": True}])
        idx = _make_index(model, 0, 2)
        assert model.data(idx, Qt.ItemDataRole.DisplayRole) == "Locked \U0001f512"

    def test_display_role_name_not_passworded(self, model: ServerTableModel) -> None:
        model.set_servers([{"name": "Open", "password": False}])
        idx = _make_index(model, 0, 2)
        assert model.data(idx, Qt.ItemDataRole.DisplayRole) == "Open"

    def test_display_role_players(self, model: ServerTableModel) -> None:
        model.set_servers([{"players": 10, "maxPlayers": 50}])
        idx = _make_index(model, 0, 3)  # "Players" column
        assert model.data(idx, Qt.ItemDataRole.DisplayRole) == "10/50"

    def test_display_role_offline_ping(self, model: ServerTableModel) -> None:
        model.set_servers([{"ping": 9999}])
        # Find Ping column index
        ping_col = model._headers.index("Ping") if "Ping" in model._headers else None
        if ping_col is not None:
            idx = _make_index(model, 0, ping_col)
            assert model.data(idx, Qt.ItemDataRole.DisplayRole) == "Offline"

    def test_display_role_fav_star(self, model: ServerTableModel) -> None:
        cast(Any, model._server_manager_service).is_favorite.return_value = True
        model.set_servers([{"id": "1"}])
        idx = _make_index(model, 0, 0)  # "Fav" column
        assert model.data(idx, Qt.ItemDataRole.DisplayRole) == "\u2b50"

    def test_display_role_fav_no_star(self, model: ServerTableModel) -> None:
        cast(Any, model._server_manager_service).is_favorite.return_value = False
        model.set_servers([{"id": "1"}])
        idx = _make_index(model, 0, 0)
        assert model.data(idx, Qt.ItemDataRole.DisplayRole) == "\u25cb"

    def test_display_role_rank(self, model: ServerTableModel) -> None:
        model.set_servers([{"rank": 42}])
        rank_col = model._headers.index("Rank")
        idx = _make_index(model, 0, rank_col)
        assert model.data(idx, Qt.ItemDataRole.DisplayRole) == "42"

    def test_display_role_rank_api_rank(self, model: ServerTableModel) -> None:
        model.set_servers([{"api_rank": 10}])
        rank_col = model._headers.index("Rank")
        idx = _make_index(model, 0, rank_col)
        assert model.data(idx, Qt.ItemDataRole.DisplayRole) == "10"

    def test_display_role_rank_from_favorites(self, model: ServerTableModel) -> None:
        model.set_servers([{"_from_favorites": True}])
        rank_col = model._headers.index("Rank")
        idx = _make_index(model, 0, rank_col)
        assert model.data(idx, Qt.ItemDataRole.DisplayRole) == "N/A"

    def test_display_role_address(self, model: ServerTableModel) -> None:
        model.set_servers([{"ip": "1.2.3.4", "port": 27015}])
        addr_col = model._headers.index("Address")
        idx = _make_index(model, 0, addr_col)
        assert model.data(idx, Qt.ItemDataRole.DisplayRole) == "1.2.3.4:27015"

    def test_display_role_address_missing(self, model: ServerTableModel) -> None:
        model.set_servers([{}])
        addr_col = model._headers.index("Address")
        idx = _make_index(model, 0, addr_col)
        assert model.data(idx, Qt.ItemDataRole.DisplayRole) == "N/A"

    def test_display_role_country(self, model: ServerTableModel) -> None:
        cast(Any, model._country_resolver).get_country.return_value = "FR"
        model.set_servers([{"id": "1"}])
        country_col = model._headers.index("Country")
        idx = _make_index(model, 0, country_col)
        assert model.data(idx, Qt.ItemDataRole.DisplayRole) == "FR"

    def test_display_role_country_none(self, model: ServerTableModel) -> None:
        cast(Any, model._country_resolver).get_country.return_value = None
        model.set_servers([{"id": "1"}])
        country_col = model._headers.index("Country")
        idx = _make_index(model, 0, country_col)
        assert model.data(idx, Qt.ItemDataRole.DisplayRole) == "..."

    def test_display_role_mods_unknown(self, model: ServerTableModel) -> None:
        model.set_servers([{"mod_status": "UNKNOWN"}])
        mods_col = model._headers.index("Mods")
        idx = _make_index(model, 0, mods_col)
        assert model.data(idx, Qt.ItemDataRole.DisplayRole) == "..."

    def test_display_role_mods_from_cache(
        self,
        model: ServerTableModel,
        mock_mods_cache: MagicMock,
    ) -> None:
        mock_mods_cache.get_mods_cache.return_value = [{"id": "1"}, {"id": "2"}]
        model.set_servers([{"id": "srv1"}])
        mods_col = model._headers.index("Mods")
        idx = _make_index(model, 0, mods_col)
        assert model.data(idx, Qt.ItemDataRole.DisplayRole) == "2"

    def test_display_role_map(self, model: ServerTableModel) -> None:
        model.set_servers([{"map": "Chernarus"}])
        # Map not in default headers
        for i, h in enumerate(model._headers):
            if h == "Map":
                idx = _make_index(model, 0, i)
                assert model.data(idx, Qt.ItemDataRole.DisplayRole) == "Chernarus"
                return
        # If Map column doesn't exist in default headers, skip
        pytest.skip("Map column not in default headers")

    def test_text_alignment_centered(self, model: ServerTableModel) -> None:
        model.set_servers([{"id": "1"}])
        # "Fav" should be centered
        idx = _make_index(model, 0, 0)
        align = model.data(idx, Qt.ItemDataRole.TextAlignmentRole)
        assert align == Qt.AlignmentFlag.AlignCenter

    def test_text_alignment_left(self, model: ServerTableModel) -> None:
        model.set_servers([{"name": "srv"}])
        idx = _make_index(model, 0, 2)  # Name
        align = model.data(idx, Qt.ItemDataRole.TextAlignmentRole)
        assert align == Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

    def test_background_role_favorited(self, model: ServerTableModel) -> None:
        cast(Any, model._server_manager_service).is_favorite.return_value = True
        model.set_servers([{"id": "1"}])
        idx = _make_index(model, 0, 0)
        bg = model.data(idx, Qt.ItemDataRole.BackgroundRole)
        assert bg is not None

    def test_background_role_not_favorited(self, model: ServerTableModel) -> None:
        cast(Any, model._server_manager_service).is_favorite.return_value = False
        model.set_servers([{"id": "1"}])
        idx = _make_index(model, 0, 0)
        bg = model.data(idx, Qt.ItemDataRole.BackgroundRole)
        assert bg is None

    def test_foreground_role_not_favorited(self, model: ServerTableModel) -> None:
        cast(Any, model._server_manager_service).is_favorite.return_value = False
        model.set_servers([{"id": "1"}])
        idx = _make_index(model, 0, 0)
        fg = model.data(idx, Qt.ItemDataRole.ForegroundRole)
        assert fg is None

    def test_foreground_role_favorited_non_fav_col(
        self, model: ServerTableModel
    ) -> None:
        cast(Any, model._server_manager_service).is_favorite.return_value = True
        model.set_servers([{"id": "1", "name": "srv"}])
        idx = _make_index(model, 0, 2)  # Name column, not Fav
        fg = model.data(idx, Qt.ItemDataRole.ForegroundRole)
        assert fg is not None

    def test_foreground_role_favorited_fav_col_gold(
        self, model: ServerTableModel
    ) -> None:
        cast(Any, model._server_manager_service).is_favorite.return_value = True
        model.set_servers([{"id": "1"}])
        idx = _make_index(model, 0, 0)  # Fav column
        fg = model.data(idx, Qt.ItemDataRole.ForegroundRole)
        assert fg is not None

    def test_tooltip_role_fav_not_favorite(self, model: ServerTableModel) -> None:
        cast(Any, model._server_manager_service).is_favorite.return_value = False
        model.set_servers([{"id": "1"}])
        idx = _make_index(model, 0, 0)
        tooltip = model.data(idx, Qt.ItemDataRole.ToolTipRole)
        assert tooltip is not None
        assert "Not a favorite" in tooltip

    def test_tooltip_role_fav_is_favorite(self, model: ServerTableModel) -> None:
        cast(Any, model._server_manager_service).is_favorite.return_value = True
        model.set_servers([{"id": "1"}])
        idx = _make_index(model, 0, 0)
        tooltip = model.data(idx, Qt.ItemDataRole.ToolTipRole)
        assert tooltip is not None
        assert "Favorite" in tooltip

    def test_tooltip_role_non_fav_header(self, model: ServerTableModel) -> None:
        model.set_servers([{"id": "1", "name": "srv", "ip": "1.2.3.4", "port": 2302}])
        idx = _make_index(model, 0, 2)  # Name column
        tooltip = model.data(idx, Qt.ItemDataRole.ToolTipRole)
        assert tooltip is not None
        assert "<b>srv</b>" in tooltip
        assert "1.2.3.4:2302" in tooltip

    def test_unknown_role_returns_none(self, model: ServerTableModel) -> None:
        model.set_servers([{"id": "1"}])
        idx = _make_index(model, 0, 0)
        assert model.data(idx, 9999) is None


class TestSetServers:
    def test_set_servers_replaces_list(self, model: ServerTableModel) -> None:
        model.set_servers([{"id": "1"}, {"id": "2"}])
        assert model.rowCount() == 2
        model.set_servers([{"id": "3"}])
        assert model.rowCount() == 1


class TestUpdateServersIncremental:
    """update_servers_incremental: identity matching, in-place, reset."""

    def test_same_list_no_change(self, model: ServerTableModel) -> None:
        servers = [{"id": "1", "name": "a"}, {"id": "2", "name": "b"}]
        model.set_servers(servers)
        model._servers = list(servers)  # same content
        model.update_servers_incremental(servers)
        assert model.rowCount() == 2

    def test_same_identities_in_place(self, model: ServerTableModel) -> None:
        model.set_servers([{"id": "1", "name": "a"}])
        new_servers = [{"id": "1", "name": "a-updated"}]
        model.update_servers_incremental(new_servers)
        assert model.rowCount() == 1
        assert model._servers[0]["name"] == "a-updated"

    def test_different_ids_resets(self, model: ServerTableModel) -> None:
        model.set_servers([{"id": "1", "name": "a"}])
        model.update_servers_incremental([{"id": "2", "name": "b"}])
        assert model._servers[0]["id"] == "2"

    def test_empty_to_populated(self, model: ServerTableModel) -> None:
        model.set_servers([])
        model.update_servers_incremental([{"id": "1", "name": "a"}])
        assert model.rowCount() == 1

    def test_populated_to_empty(self, model: ServerTableModel) -> None:
        model.set_servers([{"id": "1", "name": "a"}])
        model.update_servers_incremental([])
        assert model.rowCount() == 0

    def test_ip_port_fallback_key(self, model: ServerTableModel) -> None:
        model.set_servers([{"ip": "1.2.3.4", "port": 27015, "name": "a"}])
        new_servers = [{"ip": "1.2.3.4", "port": 27015, "name": "a-updated"}]
        model.update_servers_incremental(new_servers)
        assert model._servers[0]["name"] == "a-updated"

    def test_order_change_resets(self, model: ServerTableModel) -> None:
        model.set_servers([{"id": "1"}, {"id": "2"}])
        model.update_servers_incremental([{"id": "2"}, {"id": "1"}])
        assert model._servers[0]["id"] == "2"


class TestGetServer:
    def test_valid_row(self, model: ServerTableModel) -> None:
        server = {"id": "1", "name": "srv"}
        model.set_servers([server])
        assert model.get_server(0) is server

    def test_invalid_row_negative(self, model: ServerTableModel) -> None:
        model.set_servers([{"id": "1"}])
        assert model.get_server(-1) is None

    def test_invalid_row_out_of_range(self, model: ServerTableModel) -> None:
        model.set_servers([{"id": "1"}])
        assert model.get_server(5) is None

    def test_empty_model(self, model: ServerTableModel) -> None:
        assert model.get_server(0) is None


class TestRefreshThemeColors:
    def test_emits_layout_changed(self, model: ServerTableModel) -> None:
        emitted = []
        model.layoutChanged.connect(lambda: emitted.append(True))
        model.refresh_theme_colors()
        assert len(emitted) == 1


class TestThemeColors:
    """Cover the _init_theme_colors fallback paths."""

    def test_theme_manager_returns_color(
        self,
        mock_server_manager: MagicMock,
        mock_prefs: MagicMock,
        qapp: Any,
    ) -> None:
        """ThemeManager path: get_primary_color returns a QColor (early return)."""
        from PyQt6.QtGui import QColor

        from gui.common.theme_manager import ThemeManager

        fake_primary = QColor(255, 0, 0)

        with patch.object(ThemeManager, "get_primary_color", return_value=fake_primary):
            m = ServerTableModel(
                server_manager_service=mock_server_manager,
                preferences_controller=mock_prefs,
            )
            assert m._theme_colors["fav_bg"] is not None

    def test_theme_manager_raises_exception(
        self,
        mock_server_manager: MagicMock,
        mock_prefs: MagicMock,
        qapp: Any,
    ) -> None:
        """ThemeManager path: exception caught, falls back to the injected palette."""
        from gui.common.theme_manager import ThemeManager

        with patch.object(
            ThemeManager,
            "get_primary_color",
            side_effect=ValueError("theme error"),
        ):
            m = ServerTableModel(
                server_manager_service=mock_server_manager,
                preferences_controller=mock_prefs,
            )
            # Should have fallen back to the injected palette
            assert m._theme_colors["fav_bg"] is not None

    def test_theme_colors_fallback_tuple_uses_rgba(
        self,
        mock_server_manager: MagicMock,
        qapp: Any,
    ) -> None:
        """SERVER_LIST_FAVORITE_BG tuple drives the brush RGBA (contract).

        Historically a defensive string branch existed here; the attribute
        is typed ``tuple[int, int, int, int] | None`` so the tuple path is
        the only semantic fallback branch.
        """
        from PyQt6.QtGui import QColor

        from gui.common.theme_manager import ThemeManager

        install_favorite_colors((10, 20, 30, 50), (255, 255, 255))
        with patch.object(ThemeManager, "get_primary_color", return_value=None):
            m = ServerTableModel(
                server_manager_service=mock_server_manager,
            )
            bg = m._theme_colors["fav_bg"]
            fg = m._theme_colors["fav_fg"]
            assert bg is not None
            assert fg is not None
            assert bg.color() == QColor(10, 20, 30, 50)
            assert fg.color() == QColor(255, 255, 255)

    def test_no_qapplication_fallback(
        self,
        mock_server_manager: MagicMock,
        qapp: Any,
    ) -> None:
        """QApplication.instance() returns None -> QColor('#6cabcd66') (line 120)."""
        from PyQt6.QtWidgets import QApplication

        install_favorite_colors(None, None)
        with patch.object(QApplication, "instance", return_value=None):
            m = ServerTableModel(
                server_manager_service=mock_server_manager,
            )
            assert m._theme_colors["fav_bg"] is not None


class TestTableDataRoles:
    """Additional data() role tests for edge cases."""

    def test_col_out_of_range_via_create_index(self, model: ServerTableModel) -> None:
        """Valid QModelIndex but col >= len(headers) returns None (line 151)."""
        model.set_servers([{"id": "1"}])
        # createIndex bypasses hasIndex bounds checking
        idx = model.createIndex(0, 99)
        assert model.data(idx, Qt.ItemDataRole.DisplayRole) is None

    def test_display_role_map(self, mock_server_manager: MagicMock) -> None:
        """Map column display data (line 302-303)."""
        from core.services.geolocation.country_resolver import CountryResolver
        from gui.server_browser.server_table_model import ServerTableModel

        CountryResolver._instance = None
        resolver = CountryResolver.get_instance()
        resolver.clear()
        m = ServerTableModel(
            server_manager_service=mock_server_manager,
            headers=["Name", "Map"],
            country_resolver=resolver,
        )
        m.set_servers([{"name": "Test", "map": "Chernarus"}])
        idx = m.index(0, 1)  # Map column
        assert m.data(idx, Qt.ItemDataRole.DisplayRole) == "Chernarus"

    def test_display_role_map_missing(self, mock_server_manager: MagicMock) -> None:
        """Map column with missing map returns N/A."""
        from core.services.geolocation.country_resolver import CountryResolver
        from gui.server_browser.server_table_model import ServerTableModel

        CountryResolver._instance = None
        resolver = CountryResolver.get_instance()
        resolver.clear()
        m = ServerTableModel(
            server_manager_service=mock_server_manager,
            headers=["Name", "Map"],
            country_resolver=resolver,
        )
        m.set_servers([{"name": "Test"}])
        idx = m.index(0, 1)  # Map column
        assert m.data(idx, Qt.ItemDataRole.DisplayRole) == "N/A"

    def test_display_role_ping_offline(self, mock_server_manager: MagicMock) -> None:
        """Ping column: 9999 displays 'Offline' (line 306-307)."""
        from core.services.geolocation.country_resolver import CountryResolver
        from gui.server_browser.server_table_model import ServerTableModel

        CountryResolver._instance = None
        resolver = CountryResolver.get_instance()
        resolver.clear()
        m = ServerTableModel(
            server_manager_service=mock_server_manager,
            headers=["Name", "Ping"],
            country_resolver=resolver,
        )
        m.set_servers([{"name": "Test", "ping": 9999}])
        idx = m.index(0, 1)  # Ping column
        assert m.data(idx, Qt.ItemDataRole.DisplayRole) == "Offline"

    def test_display_role_ping_normal(self, mock_server_manager: MagicMock) -> None:
        """Ping column: normal value displays as string (line 308)."""
        from core.services.geolocation.country_resolver import CountryResolver
        from gui.server_browser.server_table_model import ServerTableModel

        CountryResolver._instance = None
        resolver = CountryResolver.get_instance()
        resolver.clear()
        m = ServerTableModel(
            server_manager_service=mock_server_manager,
            headers=["Name", "Ping"],
            country_resolver=resolver,
        )
        m.set_servers([{"name": "Test", "ping": 42}])
        idx = m.index(0, 1)  # Ping column
        assert m.data(idx, Qt.ItemDataRole.DisplayRole) == "42"

    def test_display_role_ping_none(self, mock_server_manager: MagicMock) -> None:
        """Ping column: None displays 'N/A' (line 308)."""
        from core.services.geolocation.country_resolver import CountryResolver
        from gui.server_browser.server_table_model import ServerTableModel

        CountryResolver._instance = None
        resolver = CountryResolver.get_instance()
        resolver.clear()
        m = ServerTableModel(
            server_manager_service=mock_server_manager,
            headers=["Name", "Ping"],
            country_resolver=resolver,
        )
        m.set_servers([{"name": "Test", "ping": None}])
        idx = m.index(0, 1)  # Ping column
        assert m.data(idx, Qt.ItemDataRole.DisplayRole) == "N/A"

    def test_display_role_unknown_header(self, model: ServerTableModel) -> None:
        """Unknown header returns 'N/A' (line 309)."""
        model.set_servers([{"name": "Test"}])
        m2 = ServerTableModel(
            server_manager_service=MagicMock(spec=IServerManagerService),
            headers=["Foo"],
        )
        m2.set_servers([{"foo": "bar"}])
        idx2 = m2.index(0, 0)  # "Foo" column - unknown header
        assert m2.data(idx2, Qt.ItemDataRole.DisplayRole) == "N/A"


class TestFavoriteStaleIndicator:
    """_favorite_stale flag adds a warning marker and tooltip note."""

    def test_name_column_shows_stale_marker(self, model: ServerTableModel) -> None:
        cast(Any, model._server_manager_service).is_favorite.return_value = True
        model.set_servers([{"id": "1", "name": "srv", "_favorite_stale": True}])
        idx = _make_index(model, 0, 2)  # Name column
        text = model.data(idx, Qt.ItemDataRole.DisplayRole)
        assert "\u26a0" in str(text)

    def test_fav_tooltip_shows_stale_warning(self, model: ServerTableModel) -> None:
        cast(Any, model._server_manager_service).is_favorite.return_value = True
        model.set_servers([{"id": "1", "_favorite_stale": True}])
        idx = _make_index(model, 0, 0)  # Fav column
        tip = model.data(idx, Qt.ItemDataRole.ToolTipRole)
        assert "could not be found" in str(tip)
