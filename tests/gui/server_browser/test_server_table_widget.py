"""Unit tests for ServerTableWidget.

Covers the widget-level API that the model tests do not reach: empty/error
state handling, incremental updates, row/cell interaction signals, sorting
indicator, favorite toggling, theme style resolution, and the context menu.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QCloseEvent, QColor
from PyQt6.QtTest import QSignalSpy
from PyQt6.QtWidgets import QApplication

from core.interfaces.infrastructure_interfaces import (
    IPreferencesController,
    IServerManagerService,
)
from gui.server_browser.server_table_widget import ServerTableWidget
from gui.theme.colors import ThemePalette
from tests.mock_factories import make_service_mock


@pytest.fixture
def mock_server_manager() -> MagicMock:
    return make_service_mock(IServerManagerService, is_favorite=False)


@pytest.fixture
def mock_prefs() -> MagicMock:
    return make_service_mock(IPreferencesController)


@pytest.fixture
def mock_theme_manager() -> MagicMock:
    tm = MagicMock()
    tm.get_primary_color.return_value = QColor(255, 0, 0)
    return tm


def _make_widget(
    mock_server_manager: MagicMock,
    mock_prefs: MagicMock,
    mock_theme_manager: MagicMock,
    **kwargs: Any,
) -> ServerTableWidget:
    return ServerTableWidget(
        preferences_controller=mock_prefs,
        server_manager_service=mock_server_manager,
        theme_manager=mock_theme_manager,
        **kwargs,
    )


@pytest.fixture
def widget(
    mock_server_manager: MagicMock,
    mock_prefs: MagicMock,
    mock_theme_manager: MagicMock,
    qapp: QApplication,
) -> ServerTableWidget:
    return _make_widget(mock_server_manager, mock_prefs, mock_theme_manager)


def _server(server_id: str = "1", **extra: Any) -> dict[str, Any]:
    return {"id": server_id, "name": f"Server {server_id}", **extra}


class TestInitialization:
    def test_default_headers(
        self,
        mock_server_manager: MagicMock,
        mock_prefs: MagicMock,
        mock_theme_manager: MagicMock,
        qapp: QApplication,
    ) -> None:
        w = _make_widget(mock_server_manager, mock_prefs, mock_theme_manager)
        assert w._headers == [
            "Fav",
            "Rank",
            "Name",
            "Players",
            "Country",
            "Address",
            "Mods",
        ]

    def test_custom_headers_unknown_column_gets_default_width(
        self,
        mock_server_manager: MagicMock,
        mock_prefs: MagicMock,
        mock_theme_manager: MagicMock,
        qapp: QApplication,
    ) -> None:
        w = _make_widget(
            mock_server_manager,
            mock_prefs,
            mock_theme_manager,
            headers=["Custom"],
        )
        assert w.server_table.columnWidth(0) == 100

    def test_theme_manager_resolved_from_preferences_when_not_given(
        self,
        mock_server_manager: MagicMock,
        mock_prefs: MagicMock,
        qapp: QApplication,
    ) -> None:
        with patch("gui.common.theme_manager.ThemeManager") as tm_cls:
            tm_cls.return_value = MagicMock()
            w = ServerTableWidget(
                preferences_controller=mock_prefs,
                server_manager_service=mock_server_manager,
            )
        assert tm_cls.called
        assert w._theme_manager is tm_cls.return_value

    def test_favorite_brush_uses_theme_primary_color(
        self,
        mock_server_manager: MagicMock,
        mock_prefs: MagicMock,
        mock_theme_manager: MagicMock,
        qapp: QApplication,
    ) -> None:
        w = _make_widget(mock_server_manager, mock_prefs, mock_theme_manager)
        assert w._fav_fg_brush is None
        assert w._fav_bg_brush is not None

    def test_favorite_brush_uses_palette_colors_when_no_primary(
        self,
        mock_server_manager: MagicMock,
        mock_prefs: MagicMock,
        mock_theme_manager: MagicMock,
        qapp: QApplication,
    ) -> None:
        mock_theme_manager.get_primary_color.return_value = None
        palette = ThemePalette(
            SERVER_LIST_FAVORITE_BG=(10, 20, 30, 40),
            SERVER_LIST_FAVORITE_FG=(200, 201, 202),
        )
        w = _make_widget(
            mock_server_manager,
            mock_prefs,
            mock_theme_manager,
            palette=palette,
        )
        assert w._fav_bg_brush is not None
        assert w._fav_fg_brush is not None

    def test_favorite_brush_falls_back_to_system_highlight(
        self,
        mock_server_manager: MagicMock,
        mock_prefs: MagicMock,
        mock_theme_manager: MagicMock,
        qapp: QApplication,
    ) -> None:
        mock_theme_manager.get_primary_color.return_value = None
        w = _make_widget(
            mock_server_manager,
            mock_prefs,
            mock_theme_manager,
            palette=ThemePalette(),
        )
        assert w._fav_bg_brush is not None
        assert w._fav_fg_brush is not None

    def test_close_event_unregisters_theme_callback(
        self,
        mock_server_manager: MagicMock,
        mock_prefs: MagicMock,
        mock_theme_manager: MagicMock,
        qapp: QApplication,
    ) -> None:
        w = _make_widget(mock_server_manager, mock_prefs, mock_theme_manager)
        w.closeEvent(QCloseEvent())
        mock_theme_manager.unregister_theme_change_callback.assert_called_once_with(
            w.refresh_styles
        )

    def test_refresh_styles_rebuilds_brushes(
        self,
        mock_server_manager: MagicMock,
        mock_prefs: MagicMock,
        mock_theme_manager: MagicMock,
        qapp: QApplication,
    ) -> None:
        w = _make_widget(mock_server_manager, mock_prefs, mock_theme_manager)
        w.server_model.refresh_theme_colors = MagicMock()  # type: ignore[method-assign]
        w.refresh_styles()
        w.server_model.refresh_theme_colors.assert_called_once()


class TestServerListManagement:
    def test_set_servers_populates_model(self, widget: ServerTableWidget) -> None:
        servers = [_server("1"), _server("2")]
        widget.set_servers(servers)
        assert widget.server_model.rowCount() == 2
        assert widget._servers == servers

    def test_update_servers_incremental_replaces_list(
        self, widget: ServerTableWidget
    ) -> None:
        widget.set_servers([_server("1")])
        widget.update_servers_incremental([_server("2"), _server("3")])
        assert widget.server_model.rowCount() == 2
        assert [s["id"] for s in widget._servers] == ["2", "3"]

    def test_clear_servers_empties_model(self, widget: ServerTableWidget) -> None:
        widget.set_servers([_server("1")])
        widget.clear_servers()
        assert widget.server_model.rowCount() == 0
        assert widget._servers == []


class TestEmptyAndErrorStates:
    def test_empty_state_shown_when_no_servers(self, widget: ServerTableWidget) -> None:
        widget.set_servers([])
        assert widget._empty_state_widget.isHidden() is False
        assert widget.server_table.isHidden() is True

    def test_table_shown_when_servers_present(self, widget: ServerTableWidget) -> None:
        widget.set_servers([_server("1")])
        assert widget._empty_state_widget.isHidden() is True
        assert widget.server_table.isHidden() is False

    def test_source_empty_state_shows_guidance_and_retry(
        self, widget: ServerTableWidget
    ) -> None:
        widget.set_servers([])
        widget.set_empty_state_kind("source")
        assert "API key" in widget._empty_state_label.text()
        assert widget._clear_filters_button.isHidden() is True
        assert widget._empty_retry_button.isHidden() is False

    def test_filters_empty_state_keeps_reset_button(
        self, widget: ServerTableWidget
    ) -> None:
        widget.set_servers([])
        widget.set_empty_state_kind("filters")
        assert "filters" in widget._empty_state_label.text()
        assert widget._clear_filters_button.isHidden() is False
        assert widget._empty_retry_button.isHidden() is True

    def test_unknown_empty_state_kind_falls_back_to_filters(
        self, widget: ServerTableWidget
    ) -> None:
        widget.set_servers([])
        widget.set_empty_state_kind("bogus")
        assert widget._empty_state_kind == "filters"
        assert "filters" in widget._empty_state_label.text()

    def test_empty_retry_button_emits_retry_requested(
        self,
        widget: ServerTableWidget,
        qapp: QApplication,
    ) -> None:
        spy = QSignalSpy(widget.retry_requested)
        widget.set_servers([])
        widget.set_empty_state_kind("source")
        widget._empty_retry_button.click()
        assert len(spy) == 1

    def test_show_error_state_displays_error_widget(
        self, widget: ServerTableWidget
    ) -> None:
        widget.show_error_state("Network down")
        assert widget._has_error is True
        assert widget._error_state_label.text() == "Network down"
        assert widget._error_state_widget.isHidden() is False
        assert widget.server_table.isHidden() is True

    def test_show_error_state_default_message(self, widget: ServerTableWidget) -> None:
        widget.show_error_state()
        assert widget._error_state_label.text() == ("Error loading servers.")

    def test_hide_error_state_restores_default_label(
        self, widget: ServerTableWidget
    ) -> None:
        widget.show_error_state("custom")
        widget.hide_error_state()
        assert widget._has_error is False
        assert widget._error_state_label.text() == ("Error loading servers.")
        assert widget._error_state_widget.isHidden() is True

    def test_retry_button_emits_retry_requested(
        self,
        widget: ServerTableWidget,
        qapp: QApplication,
    ) -> None:
        spy = QSignalSpy(widget.retry_requested)
        widget.show_error_state()
        widget._retry_button.click()
        assert len(spy) == 1
        assert widget._has_error is False

    def test_clear_filters_button_emits_signal(
        self,
        widget: ServerTableWidget,
        qapp: QApplication,
    ) -> None:
        spy = QSignalSpy(widget.clear_filters_requested)
        widget._clear_filters_button.click()
        assert len(spy) == 1


class TestRowUpdates:
    def test_update_server_row_merges_data(self, widget: ServerTableWidget) -> None:
        widget.set_servers([_server("1", name="Old")])
        widget.update_server_row({"id": "1", "name": "New", "ping": 42})
        assert widget._servers[0]["name"] == "New"
        assert widget._servers[0]["ping"] == 42

    def test_update_server_row_ignores_missing_id(
        self, widget: ServerTableWidget
    ) -> None:
        widget.set_servers([_server("1")])
        widget.update_server_row({"name": "No id"})
        assert widget._servers[0]["name"] == "Server 1"

    def test_update_server_row_ignores_unknown_id(
        self, widget: ServerTableWidget
    ) -> None:
        widget.set_servers([_server("1")])
        widget.update_server_row({"id": "999", "name": "Ghost"})
        assert len(widget._servers) == 1
        assert widget._servers[0]["name"] == "Server 1"

    def test_update_server_country_updates_data_and_resolver(
        self, widget: ServerTableWidget
    ) -> None:
        widget.set_servers([_server("1")])
        widget.update_server_country("1", "FR")
        assert widget._servers[0]["country"] == "FR"

    def test_update_server_country_ignores_unknown_id(
        self, widget: ServerTableWidget
    ) -> None:
        widget.set_servers([_server("1")])
        widget.update_server_country("999", "FR")
        assert "country" not in widget._servers[0]

    def test_update_server_country_without_country_header(
        self,
        mock_server_manager: MagicMock,
        mock_prefs: MagicMock,
        mock_theme_manager: MagicMock,
        qapp: QApplication,
    ) -> None:
        w = _make_widget(
            mock_server_manager,
            mock_prefs,
            mock_theme_manager,
            headers=["Name"],
        )
        w.set_servers([_server("1")])
        w.update_server_country("1", "FR")
        # 'Country' header absent: nothing is updated, no crash
        assert "country" not in w._servers[0]


class TestInteractions:
    def test_on_load_clicked_emits_normalized_rank(
        self, widget: ServerTableWidget, qapp: QApplication
    ) -> None:
        spy = QSignalSpy(widget.load_requested)
        server = _server("1", api_rank=7)
        widget.on_load_clicked(server, 0)
        assert len(spy) == 1
        emitted_server, rank = spy[0]
        assert emitted_server == server
        assert rank == 7

    def test_on_header_clicked_emits_column(
        self, widget: ServerTableWidget, qapp: QApplication
    ) -> None:
        spy = QSignalSpy(widget.header_clicked)
        widget._on_header_clicked(3)
        assert len(spy) == 1
        assert spy[0] == [3]

    def test_update_sort_indicator_sets_column_and_order(
        self, widget: ServerTableWidget
    ) -> None:
        widget.update_sort_indicator(2, True)
        header = widget.server_table.horizontalHeader()
        assert header is not None
        assert header.sortIndicatorSection() == 2
        assert header.sortIndicatorOrder() == Qt.SortOrder.AscendingOrder

        widget.update_sort_indicator(4, False)
        assert header.sortIndicatorSection() == 4
        assert header.sortIndicatorOrder() == Qt.SortOrder.DescendingOrder

    def test_update_sort_indicator_hides_indicator_for_negative_column(
        self, widget: ServerTableWidget
    ) -> None:
        widget.update_sort_indicator(2, True)
        widget.update_sort_indicator(-1, True)
        header = widget.server_table.horizontalHeader()
        assert header is not None
        assert header.sortIndicatorSection() == -1

    def test_on_cell_clicked_emits_cached_request(
        self, widget: ServerTableWidget, qapp: QApplication
    ) -> None:
        widget.set_servers([_server("1", rank=3)])
        spy = QSignalSpy(widget.load_cached_requested)
        index = widget.server_model.index(0, 0)
        widget.on_cell_clicked(index)
        assert len(spy) == 1
        emitted_server, rank = spy[0]
        assert emitted_server["id"] == "1"
        assert rank == 3

    def test_on_cell_clicked_ignores_invalid_index(
        self, widget: ServerTableWidget
    ) -> None:
        from PyQt6.QtCore import QModelIndex

        spy = QSignalSpy(widget.load_cached_requested)
        widget.on_cell_clicked(QModelIndex())
        assert len(spy) == 0

    def test_on_cell_double_clicked_emits_server(
        self, widget: ServerTableWidget, qapp: QApplication
    ) -> None:
        widget.set_servers([_server("1")])
        spy = QSignalSpy(widget.double_clicked)
        index = widget.server_model.index(0, 0)
        widget.on_cell_double_clicked(index)
        assert len(spy) == 1
        assert spy[0] == [widget._servers[0]]

    def test_on_cell_double_clicked_ignores_invalid_index(
        self, widget: ServerTableWidget
    ) -> None:
        from PyQt6.QtCore import QModelIndex

        spy = QSignalSpy(widget.double_clicked)
        widget.on_cell_double_clicked(QModelIndex())
        assert len(spy) == 0


class _FakeMenu:
    """Minimal QMenu stand-in that records actions without exec'ing."""

    def __init__(self, parent: Any = None) -> None:
        self.parent = parent
        self.actions: list[MagicMock] = []

    def addAction(self, text: str) -> MagicMock:
        action = MagicMock()
        action.text.return_value = text
        self.actions.append(action)
        return action

    def exec(self, pos: Any = None) -> None:
        return None


class TestContextMenu:
    def _show_with_server(self, widget: ServerTableWidget, qapp: QApplication) -> None:
        widget.set_servers([_server("1", ip="1.2.3.4", port="2302")])
        widget.resize(600, 400)
        widget.show()
        qapp.processEvents()

    def _event_at_first_cell(self, widget: ServerTableWidget) -> Any:
        index = widget.server_model.index(0, 0)
        viewport_pos = widget.server_table.visualRect(index).center()
        viewport = widget.server_table.viewport()
        assert viewport is not None
        widget_pos = viewport.mapTo(widget, viewport_pos)
        return SimpleNamespace(
            pos=lambda: widget_pos,
            globalPos=lambda: widget_pos,
        )

    def test_context_menu_offers_copy_and_launch(
        self,
        widget: ServerTableWidget,
        qapp: QApplication,
    ) -> None:
        self._show_with_server(widget, qapp)
        menus: list[_FakeMenu] = []

        def _menu_factory(parent: Any = None) -> _FakeMenu:
            menu = _FakeMenu(parent)
            menus.append(menu)
            return menu

        with patch("gui.server_browser.server_table_widget.QMenu", _menu_factory):
            widget.contextMenuEvent(self._event_at_first_cell(widget))

        assert len(menus) == 1
        texts = [a.text.return_value for a in menus[0].actions]
        assert texts == ["Copy Address", "Launch Server"]

    def test_copy_address_action_copies_ip_port(
        self,
        widget: ServerTableWidget,
        qapp: QApplication,
    ) -> None:
        self._show_with_server(widget, qapp)
        captured: dict[str, Any] = {}

        class _Menu(_FakeMenu):
            def addAction(self, text: str) -> MagicMock:
                action = super().addAction(text)
                if text == "Copy Address":
                    captured["connect"] = action.triggered.connect
                return action

        menus: list[_Menu] = []

        def _menu_factory(parent: Any = None) -> _Menu:
            menu = _Menu(parent)
            menus.append(menu)
            return menu

        with patch("gui.server_browser.server_table_widget.QMenu", _menu_factory):
            widget.contextMenuEvent(self._event_at_first_cell(widget))
            # Trigger the connected lambda manually
            connect_mock = captured["connect"]
            lambda_fn = connect_mock.call_args[0][0]
            lambda_fn()

        clipboard = QApplication.clipboard()
        assert clipboard is not None
        assert clipboard.text() == "1.2.3.4:2302"

    def test_launch_action_emits_double_clicked(
        self,
        widget: ServerTableWidget,
        qapp: QApplication,
    ) -> None:
        self._show_with_server(widget, qapp)
        captured: dict[str, Any] = {}

        class _Menu(_FakeMenu):
            def addAction(self, text: str) -> MagicMock:
                action = super().addAction(text)
                if text == "Launch Server":
                    captured["connect"] = action.triggered.connect
                return action

        def _menu_factory(parent: Any = None) -> _Menu:
            return _Menu(parent)

        spy = QSignalSpy(widget.double_clicked)
        with patch("gui.server_browser.server_table_widget.QMenu", _menu_factory):
            widget.contextMenuEvent(self._event_at_first_cell(widget))
            lambda_fn = captured["connect"].call_args[0][0]
            lambda_fn()

        assert len(spy) == 1
        assert spy[0][0]["id"] == "1"

    def test_context_menu_ignores_none_event(self, widget: ServerTableWidget) -> None:
        widget.contextMenuEvent(None)

    def test_context_menu_ignores_click_outside_cells(
        self, widget: ServerTableWidget, qapp: QApplication
    ) -> None:
        self._show_with_server(widget, qapp)
        far_pos = QPoint(5, widget.height() - 5)
        event = SimpleNamespace(pos=lambda: far_pos, globalPos=lambda: far_pos)
        with patch("gui.server_browser.server_table_widget.QMenu") as menu_cls:
            widget.contextMenuEvent(event)
        menu_cls.assert_not_called()

    def test_copy_server_address_without_port(
        self, widget: ServerTableWidget, qapp: QApplication
    ) -> None:
        widget._copy_server_address({"ip": "5.6.7.8"})
        clipboard = QApplication.clipboard()
        assert clipboard is not None
        assert clipboard.text() == "5.6.7.8"

    def test_copy_server_address_empty_fields(
        self, widget: ServerTableWidget, qapp: QApplication
    ) -> None:
        widget._copy_server_address({})
        clipboard = QApplication.clipboard()
        assert clipboard is not None
        assert clipboard.text() == ""


class TestRemainingBranches:
    """Coverage for defensive branches in styles/sort/context menu."""

    def test_fav_bg_fallback_brush_without_app(
        self,
        mock_server_manager: MagicMock,
        mock_prefs: MagicMock,
        qapp: QApplication,
    ) -> None:
        """No primary color, no palette color, no QApplication → fallback."""
        tm = MagicMock()
        tm.get_primary_color.return_value = None
        fake_palette = MagicMock()
        fake_palette.SERVER_LIST_FAVORITE_BG = None
        fake_palette.SERVER_LIST_FAVORITE_FG = None
        with (
            patch(
                "gui.server_browser.server_table_widget.current_palette",
                return_value=fake_palette,
            ),
            patch(
                "gui.server_browser.server_table_widget.QApplication.instance",
                return_value=None,
            ),
        ):
            w = _make_widget(mock_server_manager, mock_prefs, tm)
        assert w._fav_bg_brush is not None
        assert w._fav_bg_brush.color() == QColor("#6cabcd66")

    def test_update_sort_indicator_null_header(self, widget: ServerTableWidget) -> None:
        """horizontalHeader() returning None is a no-op (line 412)."""
        widget.server_table = MagicMock()
        widget.server_table.horizontalHeader.return_value = None
        widget.update_sort_indicator(2, True)  # must not raise

    def test_context_menu_null_viewport(self, widget: ServerTableWidget) -> None:
        """viewport() returning None aborts the menu (line 458)."""
        widget.server_table = MagicMock()
        widget.server_table.viewport.return_value = None
        event = SimpleNamespace(pos=lambda: QPoint(1, 1))
        widget.contextMenuEvent(event)  # must not raise

    def test_context_menu_row_out_of_bounds(self, widget: ServerTableWidget) -> None:
        """A valid index beyond _servers is ignored (line 466)."""
        widget.server_table = MagicMock()
        widget.server_table.viewport.return_value = MagicMock()
        fake_index = MagicMock()
        fake_index.isValid.return_value = True
        fake_index.row.return_value = 99
        widget.server_table.indexAt.return_value = fake_index
        widget._servers = [{"id": "1"}]
        event = SimpleNamespace(pos=lambda: QPoint(1, 1))
        with patch("gui.server_browser.server_table_widget.QMenu") as menu_cls:
            widget.contextMenuEvent(event)
        menu_cls.assert_not_called()
