"""Tests for the simple server browser panels (left, table, selected)."""

from __future__ import annotations

from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtCore import pyqtSignal as Signal
from PyQt6.QtWidgets import QApplication, QWidget

from gui.server_browser.server_browser_panels import (
    SelectedServerPanel,
    ServerBrowserLeftPanel,
    ServerBrowserTablePanel,
)


class _FakeSearchWidget(QWidget):
    """Minimal ServerSearchWidget stand-in."""

    server_selected = Signal(dict)
    direct_connect_requested = Signal()

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(kwargs.get("parent"))
        self.update_server_id_field = MagicMock()
        self.update_server_ip_field = MagicMock()


class _FakeFiltersWidget(QWidget):
    """Minimal ServerFiltersWidget stand-in."""

    filters_changed = Signal(dict)
    clear_filters_requested = Signal()

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(kwargs.get("parent"))


class _FakeTableWidget(QWidget):
    """Minimal ServerTableWidget stand-in."""

    load_requested = Signal(dict, object)
    load_cached_requested = Signal(dict, object)
    header_clicked = Signal(int)
    favorites_changed = Signal()
    double_clicked = Signal(dict)
    clear_filters_requested = Signal()

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(kwargs.get("parent"))
        self.set_servers = MagicMock()
        self.update_server_row = MagicMock()
        self.update_server_country = MagicMock()


class _FakeSelectedServerWidget(QWidget):
    """Minimal SelectedServerWidget stand-in."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(kwargs.get("parent"))
        self.update_selected_server = MagicMock()
        self.update_selected_server_cached_only = MagicMock()
        self.on_favorites_changed = MagicMock()


@pytest.fixture
def left_panel(qapp: QApplication) -> ServerBrowserLeftPanel:
    """Left panel with child widgets patched out."""
    with (
        patch(
            "gui.server_browser.server_browser_panels.left_panel.ServerSearchWidget",
            _FakeSearchWidget,
        ),
        patch(
            "gui.server_browser.server_browser_panels.left_panel.ServerFiltersWidget",
            _FakeFiltersWidget,
        ),
    ):
        return ServerBrowserLeftPanel(
            preferences_controller=MagicMock(),
            launcher_controller=MagicMock(),
            server_manager_service=MagicMock(),
        )


class TestServerBrowserLeftPanel:
    def test_init_wires_signals(self, left_panel: ServerBrowserLeftPanel) -> None:
        """Child widget signals are forwarded to panel signals."""
        search = left_panel.server_search_widget
        filters = left_panel.server_filters_widget
        received: dict[str, list[Any]] = {
            name: [] for name in ("sel", "dc", "fc", "cf")
        }
        left_panel.server_selected_from_search.connect(
            lambda s: received["sel"].append(s)
        )
        left_panel.direct_connect_requested.connect(lambda: received["dc"].append(1))
        left_panel.filters_changed.connect(lambda f: received["fc"].append(f))
        left_panel.clear_filters_requested.connect(lambda: received["cf"].append(1))
        search.server_selected.emit({"id": "1"})
        search.direct_connect_requested.emit()
        filters.filters_changed.emit({"country": "FR"})
        filters.clear_filters_requested.emit()
        assert received["sel"] == [{"id": "1"}]
        assert received["dc"] == [1]
        assert received["fc"] == [{"country": "FR"}]
        assert received["cf"] == [1]

    def test_update_server_id_field_delegates(
        self, left_panel: ServerBrowserLeftPanel
    ) -> None:
        left_panel.update_server_id_field("12345")
        search = cast(Any, left_panel.server_search_widget)
        search.update_server_id_field.assert_called_once_with("12345")

    def test_update_server_ip_field_delegates(
        self, left_panel: ServerBrowserLeftPanel
    ) -> None:
        left_panel.update_server_ip_field("1.2.3.4", 2302)
        search = cast(Any, left_panel.server_search_widget)
        search.update_server_ip_field.assert_called_once_with("1.2.3.4", 2302)


@pytest.fixture
def table_panel(qapp: QApplication) -> ServerBrowserTablePanel:
    """Table panel with the server table patched out."""
    with patch(
        "gui.server_browser.server_browser_panels.table_panel.ServerTableWidget",
        _FakeTableWidget,
    ):
        return ServerBrowserTablePanel(
            preferences_controller=MagicMock(),
            server_manager_service=MagicMock(),
            theme_manager=MagicMock(),
            headers=["H1"],
        )


class TestServerBrowserTablePanel:
    def test_init_connects_table_signals(
        self, table_panel: ServerBrowserTablePanel
    ) -> None:
        """All table signals are forwarded to panel signals."""
        table = table_panel.server_list_tab
        captured: dict[str, list[Any]] = {
            name: [] for name in ("sel", "selc", "hdr", "fav", "launch", "clear")
        }
        table_panel.server_selected_from_table.connect(
            lambda s, r: captured["sel"].append((s, r))
        )
        table_panel.server_selected_cached.connect(
            lambda s, r: captured["selc"].append((s, r))
        )
        table_panel.header_clicked.connect(captured["hdr"].append)
        table_panel.favorites_changed.connect(lambda: captured["fav"].append(1))
        table_panel.server_launch_requested.connect(captured["launch"].append)
        table_panel.clear_filters_requested.connect(lambda: captured["clear"].append(1))
        table.load_requested.emit({"id": "1"}, None)
        table.load_cached_requested.emit({"id": "2"}, 3)
        table.header_clicked.emit(2)
        table_panel.on_favorites_changed()
        table.double_clicked.emit({"id": "4"})
        table.clear_filters_requested.emit()
        assert captured["sel"] == [({"id": "1"}, None)]
        assert captured["selc"] == [({"id": "2"}, 3)]
        assert captured["hdr"] == [2]
        assert captured["fav"] == [1]
        assert captured["launch"] == [{"id": "4"}]
        assert captured["clear"] == [1]

    def test_pagination_buttons_emit_signals(
        self, table_panel: ServerBrowserTablePanel
    ) -> None:
        prev: list[Any] = []
        nxt: list[Any] = []
        table_panel.previous_page_requested.connect(lambda: prev.append(1))
        table_panel.next_page_requested.connect(lambda: nxt.append(1))
        table_panel.previous_page_button.setEnabled(True)
        table_panel.next_page_button.setEnabled(True)
        table_panel.previous_page_button.click()
        table_panel.next_page_button.click()
        assert prev == [1]
        assert nxt == [1]

    def test_refresh_button_emits_load_requested(
        self, table_panel: ServerBrowserTablePanel
    ) -> None:
        loaded: list[Any] = []
        table_panel.load_requested.connect(lambda: loaded.append(1))
        table_panel.refresh_button.click()
        assert loaded == [1]

    def test_hide_panel_button_emits(
        self, table_panel: ServerBrowserTablePanel
    ) -> None:
        hidden: list[Any] = []
        table_panel.hide_panel_requested.connect(lambda: hidden.append(1))
        table_panel.hide_panel_button.click()
        assert hidden == [1]

    def test_panel_toggle_buttons_exist(
        self, table_panel: ServerBrowserTablePanel
    ) -> None:
        """Buttons used by the tab to toggle panels are present."""
        assert table_panel.show_left_panel_button.text() == "<"
        assert table_panel.show_mods_button.text() == ">"
        assert table_panel.hide_mods_button.text() == "<"

    def test_set_servers_delegates(self, table_panel: ServerBrowserTablePanel) -> None:
        servers = [{"id": "1"}]
        table_panel.set_servers(servers)
        table = cast(Any, table_panel.server_list_tab)
        table.set_servers.assert_called_once_with(servers)

    def test_update_server_row_delegates(
        self, table_panel: ServerBrowserTablePanel
    ) -> None:
        server = {"id": "1"}
        table_panel.update_server_row(server)
        table = cast(Any, table_panel.server_list_tab)
        table.update_server_row.assert_called_once_with(server)

    def test_update_server_country_delegates(
        self, table_panel: ServerBrowserTablePanel
    ) -> None:
        table_panel.update_server_country("srv1", "FR")
        table = cast(Any, table_panel.server_list_tab)
        table.update_server_country.assert_called_once_with("srv1", "FR")

    def test_on_favorites_changed_emits(
        self, table_panel: ServerBrowserTablePanel
    ) -> None:
        changed: list[Any] = []
        table_panel.favorites_changed.connect(lambda: changed.append(1))
        table_panel.on_favorites_changed()
        assert changed == [1]

    def test_save_filters_persists_dict(
        self, table_panel: ServerBrowserTablePanel
    ) -> None:
        prefs = cast(Any, table_panel.preferences_controller)
        table_panel.save_filters({"country": "FR"})
        prefs.set.assert_called_once_with("server_filters", {"country": "FR"})

    def test_save_filters_suppresses_errors(
        self, table_panel: ServerBrowserTablePanel
    ) -> None:
        cast(Any, table_panel.preferences_controller).set.side_effect = ValueError("x")
        table_panel.save_filters({"a": 1})  # must not raise

    def test_load_filters_returns_dict(
        self, table_panel: ServerBrowserTablePanel
    ) -> None:
        cast(Any, table_panel.preferences_controller).get.return_value = {"k": "v"}
        assert table_panel.load_filters() == {"k": "v"}

    def test_load_filters_non_dict_returns_empty(
        self, table_panel: ServerBrowserTablePanel
    ) -> None:
        cast(Any, table_panel.preferences_controller).get.return_value = "junk"
        assert table_panel.load_filters() == {}

    def test_load_filters_error_returns_empty(
        self, table_panel: ServerBrowserTablePanel
    ) -> None:
        cast(Any, table_panel.preferences_controller).get.side_effect = ValueError("x")
        assert table_panel.load_filters() == {}


@pytest.fixture
def selected_panel(qapp: QApplication) -> SelectedServerPanel:
    """Selected server panel with the inner widget patched out."""
    with patch(
        "gui.server_browser.server_browser_panels.selected_server_panel.SelectedServerWidget",
        _FakeSelectedServerWidget,
    ):
        return SelectedServerPanel(
            preferences_controller=MagicMock(),
            launcher_controller=MagicMock(),
            a2s_query_service=MagicMock(),
            mod_metadata_provider=MagicMock(),
            steam_integration_service=MagicMock(),
            server_manager_service=MagicMock(),
            ip_geolocation_service=MagicMock(),
            theme_manager=MagicMock(),
            workshop_display_service=MagicMock(),
            mod_business_logic=MagicMock(),
            external_link_service=MagicMock(),
        )


class TestSelectedServerPanel:
    def test_update_selected_server_delegates(
        self, selected_panel: SelectedServerPanel
    ) -> None:
        server = {"id": "1"}
        selected_panel.update_selected_server(server, 5)
        widget = cast(Any, selected_panel.widget)
        widget.update_selected_server.assert_called_once_with(server, 5)

    def test_update_selected_server_cached_only_delegates(
        self, selected_panel: SelectedServerPanel
    ) -> None:
        server = {"id": "1"}
        selected_panel.update_selected_server_cached_only(server, 2)
        widget = cast(Any, selected_panel.widget)
        widget.update_selected_server_cached_only.assert_called_once_with(server, 2)

    def test_on_favorites_changed_delegates(
        self, selected_panel: SelectedServerPanel
    ) -> None:
        selected_panel.on_favorites_changed()
        widget = cast(Any, selected_panel.widget)
        widget.on_favorites_changed.assert_called_once()
