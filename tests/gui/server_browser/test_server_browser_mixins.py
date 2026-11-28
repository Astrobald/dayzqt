"""Unit tests for the ServerBrowser pagination and window mixins.

These methods were extracted from ``ServerBrowserTab`` into composition
mixins.  Tests use lightweight host objects with stubbed attributes,
mirroring the existing pagination test style.
"""

from typing import Any
from unittest.mock import Mock

from core.config.default_config import DefaultConfig
from gui.server_browser.server_browser_pagination_mixin import (
    ServerBrowserPaginationMixin,
)
from gui.server_browser.server_browser_window_mixin import ServerBrowserWindowMixin


def _pagination_host() -> Any:
    """Create a bare object with the pagination mixin."""
    host: Any = ServerBrowserPaginationMixin.__new__(ServerBrowserPaginationMixin)
    host.preferences_controller = Mock()
    host.preferences_controller.get = Mock(return_value=50)
    host.controller = Mock()
    host.page_label = Mock()
    host.previous_page_button = Mock()
    host.next_page_button = Mock()
    host.server_count_changed = Mock()
    host.server_list_tab = Mock()
    host.server_list_tab.server_model = Mock()
    host.server_list_tab.server_model.columnCount = Mock(return_value=10)
    return host


def _window_host() -> Any:
    """Create a bare object with the window mixin."""
    host: Any = ServerBrowserWindowMixin.__new__(ServerBrowserWindowMixin)
    host.left_widget = Mock()
    host.right_widget = Mock()
    host.right_widget.minimumWidth = Mock(return_value=250)
    host.left_widget = Mock()
    host.left_widget.minimumWidth = Mock(return_value=250)
    host.table_panel = Mock()
    host.mods_panel = Mock()
    host.preferences_controller = Mock()
    host._left_panel_visible = False
    host._mods_list_visible = False
    host.layout = Mock()
    host.layout().spacing = Mock(return_value=0)
    return host


class TestServerBrowserPaginationMixin:
    """Tests for pagination methods extracted to ServerBrowserPaginationMixin."""

    def test_server_page_size_returns_configured_value(self) -> None:
        host = _pagination_host()
        host.preferences_controller.get = Mock(return_value=75)
        assert host._server_page_size() == 75

    def test_server_page_size_falls_back_for_bool(self) -> None:
        host = _pagination_host()
        host.preferences_controller.get = Mock(return_value=True)
        assert host._server_page_size() == DefaultConfig.SERVER_PAGE_SIZE

    def test_server_page_size_falls_back_for_negative(self) -> None:
        host = _pagination_host()
        host.preferences_controller.get = Mock(return_value=-5)
        assert host._server_page_size() == DefaultConfig.SERVER_PAGE_SIZE

    def test_server_page_size_falls_back_for_string(self) -> None:
        host = _pagination_host()
        host.preferences_controller.get = Mock(return_value="abc")
        assert host._server_page_size() == DefaultConfig.SERVER_PAGE_SIZE

    def test_update_page_label(self) -> None:
        host = _pagination_host()
        host._update_page_label("Page 1 of 5")
        host.page_label.setText.assert_called_once_with("Page 1 of 5")

    def test_update_pagination_buttons(self) -> None:
        host = _pagination_host()
        host.controller.get_filtered_servers_count = Mock(return_value=100)
        host.controller.get_total_servers_count = Mock(return_value=200)
        host.controller.get_current_page_number = Mock(return_value=2)
        host.controller.get_page_size = Mock(return_value=50)
        host._update_pagination_buttons()
        host.previous_page_button.setEnabled.assert_called_once_with(True)
        host.next_page_button.setEnabled.assert_called_once_with(False)
        host.server_count_changed.emit.assert_called_once_with(100, 200)

    def test_previous_page_calls_controller(self) -> None:
        host = _pagination_host()
        host._previous_page()
        host.controller.navigate_page.assert_called_once_with("previous")

    def test_next_page_calls_controller(self) -> None:
        host = _pagination_host()
        host._next_page()
        host.controller.navigate_page.assert_called_once_with("next")

    def test_on_header_clicked_sorts(self) -> None:
        host = _pagination_host()
        host.controller.get_current_sort_state = Mock(return_value=(2, True))
        host._on_header_clicked(2)
        host.controller.sort_servers.assert_called_once_with(2)
        host.controller.get_current_sort_state.assert_called_once()

    def test_on_header_clicked_invalid_column_skips_sort(self) -> None:
        host = _pagination_host()
        host.server_list_tab.server_model.columnCount = Mock(return_value=5)
        host._on_header_clicked(10)
        host.controller.sort_servers.assert_not_called()


class TestServerBrowserWindowMixin:
    """Tests for window-management methods extracted to ServerBrowserWindowMixin."""

    def test_panel_toggle_delta_with_spacing(self) -> None:
        host = _window_host()
        host.layout = Mock()
        host.layout().spacing = Mock(return_value=10)
        assert host._panel_toggle_delta(200) == 210

    def test_panel_toggle_delta_zero_spacing(self) -> None:
        host = _window_host()
        host.layout = Mock()
        host.layout().spacing = Mock(return_value=0)
        assert host._panel_toggle_delta(200) == 200

    def test_panel_toggle_delta_none_layout(self) -> None:
        host = _window_host()
        host.layout = Mock(return_value=None)
        assert host._panel_toggle_delta(200) == 200

    def test_adjust_window_width_skips_maximized(self) -> None:
        host = _window_host()
        window = Mock()
        window.isMaximized = Mock(return_value=True)
        host.window = Mock(return_value=window)
        host._adjust_window_width(50)
        window.resize.assert_not_called()

    def test_adjust_window_width_resizes(self) -> None:
        host = _window_host()
        window = Mock()
        window.isMaximized = Mock(return_value=False)
        window.isFullScreen = Mock(return_value=False)
        window.minimumWidth = Mock(return_value=800)
        window.width = Mock(return_value=1000)
        window.height = Mock(return_value=600)
        host.window = Mock(return_value=window)
        host._adjust_window_width(50)
        window.resize.assert_called_once_with(1050, 600)

    def test_adjust_window_width_skips_when_window_is_self(self) -> None:
        host = _window_host()
        host.window = Mock(return_value=host)
        host._adjust_window_width(50)

    def test_hide_left_panel(self) -> None:
        host = _window_host()
        host._adjust_window_width = Mock()
        host._hide_left_panel()
        assert host._left_panel_visible is False
        host.left_widget.setVisible.assert_called_once_with(False)

    def test_show_left_panel(self) -> None:
        host = _window_host()
        host._adjust_window_width = Mock()
        host._show_left_panel()
        assert host._left_panel_visible is True
        host.left_widget.setVisible.assert_called_once_with(True)

    def test_hide_mods_list(self) -> None:
        host = _window_host()
        host._adjust_window_width = Mock()
        host._hide_mods_list()
        assert host._mods_list_visible is False
        host.right_widget.setVisible.assert_called_once_with(False)

    def test_show_mods_list(self) -> None:
        host = _window_host()
        host._adjust_window_width = Mock()
        host._show_mods_list()
        assert host._mods_list_visible is True
        host.right_widget.setVisible.assert_called_once_with(True)


class TestWindowMixinToggles:
    """_toggle_left_panel / _toggle_mods_list dispatch."""

    def test_toggle_left_panel_shows_when_hidden(self) -> None:
        host = _window_host()
        host._show_left_panel = Mock()
        host._hide_left_panel = Mock()
        host._toggle_left_panel()
        host._show_left_panel.assert_called_once()
        host._hide_left_panel.assert_not_called()

    def test_toggle_left_panel_hides_when_visible(self) -> None:
        host = _window_host()
        host._left_panel_visible = True
        host._show_left_panel = Mock()
        host._hide_left_panel = Mock()
        host._toggle_left_panel()
        host._hide_left_panel.assert_called_once()
        host._show_left_panel.assert_not_called()

    def test_toggle_mods_list_shows_when_hidden(self) -> None:
        host = _window_host()
        host._show_mods_list = Mock()
        host._hide_mods_list = Mock()
        host._toggle_mods_list()
        host._show_mods_list.assert_called_once()
        host._hide_mods_list.assert_not_called()

    def test_toggle_mods_list_hides_when_visible(self) -> None:
        host = _window_host()
        host._mods_list_visible = True
        host._show_mods_list = Mock()
        host._hide_mods_list = Mock()
        host._toggle_mods_list()
        host._hide_mods_list.assert_called_once()
        host._show_mods_list.assert_not_called()
