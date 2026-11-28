"""Tests for TabCoordinator and ITabCoordinator interface.

Covers setup_tabs, create_server_browser_tab, get_server_browser_tab,
setup_console_tab, toggle_console_tab_visibility, and _update_selected_server.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from gui.main.main_window_components.tab_coordinator import (
    ITabCoordinator,
    TabCoordinator,
)


@pytest.fixture
def tab_coordinator(mocker: Any) -> Any:
    """Create a TabCoordinator with mocked dependencies.

    Returns `Any` so mock-attribute access (assert_called, return_value, etc.)
    is not flagged by mypy strict on typed interface members.
    """
    return TabCoordinator(
        server_source=MagicMock(),
        preferences_controller=MagicMock(),
        launcher_controller=MagicMock(),
        server_manager_service=MagicMock(),
        a2s_query_service=MagicMock(),
        mod_metadata_provider=MagicMock(),
        steam_integration_service=MagicMock(),
        theme_manager=MagicMock(),
        log_display_service=MagicMock(),
        ctx=MagicMock(),
    )


class TestITabCoordinator:
    """Tests for the ITabCoordinator interface."""

    def test_setup_tabs_raises_not_implemented(self) -> None:
        coord = ITabCoordinator.__new__(ITabCoordinator)
        with pytest.raises(NotImplementedError):
            coord.setup_tabs(MagicMock())

    def test_create_server_browser_tab_raises_not_implemented(self) -> None:
        coord = ITabCoordinator.__new__(ITabCoordinator)
        with pytest.raises(NotImplementedError):
            coord.create_server_browser_tab()

    def test_get_server_browser_tab_raises_not_implemented(self) -> None:
        coord = ITabCoordinator.__new__(ITabCoordinator)
        with pytest.raises(NotImplementedError):
            coord.get_server_browser_tab()

    def test_setup_console_tab_raises_not_implemented(self) -> None:
        coord = ITabCoordinator.__new__(ITabCoordinator)
        with pytest.raises(NotImplementedError):
            coord.setup_console_tab(MagicMock(), MagicMock())

    def test_toggle_console_tab_visibility_raises_not_implemented(self) -> None:
        coord = ITabCoordinator.__new__(ITabCoordinator)
        with pytest.raises(NotImplementedError):
            coord.toggle_console_tab_visibility(MagicMock(), True)


class TestSetupTabs:
    """Tests for TabCoordinator.setup_tabs()."""

    def test_setup_creates_server_browser_tab(self, tab_coordinator: Any) -> None:
        tab_widget = MagicMock()
        with (
            patch(
                "gui.main.main_window_components.tab_coordinator.ServerBrowserTab"
            ) as mock_tab_class,
            patch("gui.main.main_window_components.tab_coordinator.ConsoleWidget"),
        ):
            tab_coordinator.setup_tabs(tab_widget)
            mock_tab_class.assert_called_once()
            tab_widget.addTab.assert_any_call(
                mock_tab_class.return_value, "\U0001f310 Server Browser"
            )

    def test_setup_stores_server_browser_tab(self, tab_coordinator: Any) -> None:
        tab_widget = MagicMock()
        with (
            patch(
                "gui.main.main_window_components.tab_coordinator.ServerBrowserTab"
            ) as mock_tab_class,
            patch("gui.main.main_window_components.tab_coordinator.ConsoleWidget"),
        ):
            tab_coordinator.setup_tabs(tab_widget)
            assert tab_coordinator.server_browser_tab == (mock_tab_class.return_value)

    def test_setup_connects_server_selected_signal(self, tab_coordinator: Any) -> None:
        tab_widget = MagicMock()
        with (
            patch(
                "gui.main.main_window_components.tab_coordinator.ServerBrowserTab"
            ) as mock_tab,
            patch("gui.main.main_window_components.tab_coordinator.ConsoleWidget"),
        ):
            tab_coordinator.setup_tabs(tab_widget)
            mock_tab.return_value.server_selected.connect.assert_called_once_with(
                tab_coordinator._update_selected_server
            )

    def test_setup_registers_themeable_widgets(self, tab_coordinator: Any) -> None:
        tab_widget = MagicMock()
        with (
            patch(
                "gui.main.main_window_components.tab_coordinator.ServerBrowserTab"
            ) as mock_tab_class,
            patch(
                "gui.main.main_window_components.tab_coordinator.ConsoleWidget"
            ) as mock_console_class,
        ):
            tab_coordinator.setup_tabs(tab_widget)
            tab_coordinator.theme_manager.register_themeable_widget.assert_any_call(
                mock_tab_class.return_value
            )
            tab_coordinator.theme_manager.register_themeable_widget.assert_any_call(
                mock_console_class.return_value
            )

    def test_setup_creates_console_widget(self, tab_coordinator: Any) -> None:
        tab_widget = MagicMock()
        with (
            patch("gui.main.main_window_components.tab_coordinator.ServerBrowserTab"),
            patch(
                "gui.main.main_window_components.tab_coordinator.ConsoleWidget"
            ) as mock_console_class,
        ):
            tab_coordinator.setup_tabs(tab_widget)
            assert tab_coordinator.console_widget == (mock_console_class.return_value)

    def test_setup_console_tab_added_when_show_console_true(
        self, tab_coordinator: Any
    ) -> None:
        tab_widget = MagicMock()
        tab_coordinator.preferences_controller.get.return_value = True
        with (
            patch("gui.main.main_window_components.tab_coordinator.ServerBrowserTab"),
            patch("gui.main.main_window_components.tab_coordinator.ConsoleWidget"),
        ):
            tab_coordinator.setup_tabs(tab_widget)
            add_tab_calls = tab_widget.addTab.call_args_list
            console_added = any(
                call.args[1] == "\U0001f5a5\ufe0f Console" for call in add_tab_calls
            )
            assert console_added

    def test_setup_console_tab_not_added_when_show_console_false(
        self, tab_coordinator: Any
    ) -> None:
        tab_widget = MagicMock()
        tab_coordinator.preferences_controller.get.return_value = False
        with (
            patch("gui.main.main_window_components.tab_coordinator.ServerBrowserTab"),
            patch("gui.main.main_window_components.tab_coordinator.ConsoleWidget"),
        ):
            tab_coordinator.setup_tabs(tab_widget)
            add_tab_calls = tab_widget.addTab.call_args_list
            console_added = any(
                call.args[1] == "\U0001f5a5\ufe0f Console" for call in add_tab_calls
            )
            assert not console_added


class TestCreateServerBrowserTab:
    """Tests for TabCoordinator.create_server_browser_tab()."""

    def test_creates_with_all_services(self, tab_coordinator: Any) -> None:
        with patch(
            "gui.main.main_window_components.tab_coordinator.ServerBrowserTab"
        ) as mock_tab_class:
            tab_coordinator.create_server_browser_tab()
            mock_tab_class.assert_called_once()
            _, kwargs = mock_tab_class.call_args
            assert kwargs["server_source"] == tab_coordinator.server_source
            assert kwargs["preferences_controller"] == (
                tab_coordinator.preferences_controller
            )
            assert kwargs["launcher_controller"] == (
                tab_coordinator.launcher_controller
            )
            assert kwargs["server_manager_service"] == (
                tab_coordinator.server_manager_service
            )
            assert kwargs["a2s_query_service"] == tab_coordinator.a2s_query_service
            assert kwargs["mod_metadata_provider"] == (
                tab_coordinator.mod_metadata_provider
            )
            assert kwargs["steam_integration_service"] == (
                tab_coordinator.steam_integration_service
            )
            assert kwargs["theme_manager"] == tab_coordinator.theme_manager

    def test_creates_with_ctx_passed(self, tab_coordinator: Any) -> None:
        with patch(
            "gui.main.main_window_components.tab_coordinator.ServerBrowserTab"
        ) as mock_tab_class:
            tab_coordinator.create_server_browser_tab(ctx="test_ctx")
            _, kwargs = mock_tab_class.call_args
            assert kwargs["ctx"] == "test_ctx"

    def test_creates_without_ctx_uses_none(self, tab_coordinator: Any) -> None:
        with patch(
            "gui.main.main_window_components.tab_coordinator.ServerBrowserTab"
        ) as mock_tab_class:
            tab_coordinator.create_server_browser_tab()
            _, kwargs = mock_tab_class.call_args
            assert kwargs["ctx"] is None


class TestGetServerBrowserTab:
    """Tests for TabCoordinator.get_server_browser_tab()."""

    def test_returns_none_before_setup(self, tab_coordinator: Any) -> None:
        assert tab_coordinator.get_server_browser_tab() is None

    def test_returns_tab_after_setup(self, tab_coordinator: Any) -> None:
        tab_widget = MagicMock()
        with (
            patch(
                "gui.main.main_window_components.tab_coordinator.ServerBrowserTab"
            ) as mock_tab_class,
            patch("gui.main.main_window_components.tab_coordinator.ConsoleWidget"),
        ):
            tab_coordinator.setup_tabs(tab_widget)
            assert tab_coordinator.get_server_browser_tab() == (
                mock_tab_class.return_value
            )


class TestSetupConsoleTab:
    """Tests for TabCoordinator.setup_console_tab()."""

    def test_adds_console_tab_when_show_true(self, tab_coordinator: Any) -> None:
        tab_widget = MagicMock()
        tab_coordinator.preferences_controller.get.return_value = True

        console_widget = MagicMock()
        tab_coordinator.setup_console_tab(console_widget, tab_widget)

        tab_widget.addTab.assert_any_call(console_widget, "\U0001f5a5\ufe0f Console")


class TestToggleConsoleTabVisibility:
    """Tests for TabCoordinator.toggle_console_tab_visibility()."""

    def test_show_when_console_widget_none_creates_one(
        self, tab_coordinator: Any
    ) -> None:
        tab_widget = MagicMock()
        tab_widget.indexOf.return_value = -1
        tab_coordinator.console_widget = None

        with patch(
            "gui.main.main_window_components.tab_coordinator.ConsoleWidget"
        ) as mock_console_class:
            tab_coordinator.toggle_console_tab_visibility(tab_widget, True)
            mock_console_class.assert_called_once()
            tab_widget.addTab.assert_called_once()

    def test_show_when_console_widget_none_registers_themeable(
        self, tab_coordinator: Any
    ) -> None:
        tab_widget = MagicMock()
        tab_widget.indexOf.return_value = -1
        tab_coordinator.console_widget = None

        with patch(
            "gui.main.main_window_components.tab_coordinator.ConsoleWidget"
        ) as mock_console_class:
            tab_coordinator.toggle_console_tab_visibility(tab_widget, True)
            tab_coordinator.theme_manager.register_themeable_widget.assert_called_with(
                mock_console_class.return_value
            )

    def test_show_when_already_visible_noop(self, tab_coordinator: Any) -> None:
        console_widget = MagicMock()
        tab_widget = MagicMock()
        tab_widget.indexOf.return_value = 0
        tab_coordinator.console_widget = console_widget

        tab_coordinator.toggle_console_tab_visibility(tab_widget, True)
        tab_widget.addTab.assert_not_called()

    def test_show_moves_tab_to_last_position(self, tab_coordinator: Any) -> None:
        console_widget = MagicMock()
        tab_widget = MagicMock()
        tab_widget.indexOf.side_effect = [-1, 0]
        tab_widget.count.return_value = 5
        tab_coordinator.console_widget = console_widget

        tab_coordinator.toggle_console_tab_visibility(tab_widget, True)
        tab_bar = tab_widget.tabBar()
        tab_bar.moveTab.assert_called_once_with(0, 4)

    def test_show_without_tab_bar_skips_move(self, tab_coordinator: Any) -> None:
        console_widget = MagicMock()
        tab_widget = MagicMock()
        tab_widget.indexOf.return_value = 1
        tab_widget.tabBar.return_value = None
        tab_coordinator.console_widget = console_widget

        tab_coordinator.toggle_console_tab_visibility(tab_widget, True)
        tab_widget.addTab.assert_not_called()

    def test_hide_when_not_visible_noop(self, tab_coordinator: Any) -> None:
        console_widget = MagicMock()
        tab_widget = MagicMock()
        tab_widget.indexOf.return_value = -1
        tab_coordinator.console_widget = console_widget

        tab_coordinator.toggle_console_tab_visibility(tab_widget, False)
        tab_widget.removeTab.assert_not_called()

    def test_hide_when_visible_removes_tab(self, tab_coordinator: Any) -> None:
        console_widget = MagicMock()
        tab_widget = MagicMock()
        tab_widget.indexOf.return_value = 2
        tab_coordinator.console_widget = console_widget

        tab_coordinator.toggle_console_tab_visibility(tab_widget, False)
        tab_widget.removeTab.assert_called_once_with(2)


class TestUpdateSelectedServer:
    """Tests for TabCoordinator._update_selected_server()."""

    def test_updates_all_preferences(self, tab_coordinator: Any) -> None:
        server = {
            "name": "Test Server",
            "id": "12345",
            "ip": "192.168.1.1",
            "port": 2302,
        }
        tab_coordinator._update_selected_server(server)

        tab_coordinator.preferences_controller.set.assert_any_call("server_id", "12345")
        tab_coordinator.preferences_controller.set.assert_any_call(
            "server_name", "Test Server"
        )
        tab_coordinator.preferences_controller.set.assert_any_call(
            "server_ip", "192.168.1.1"
        )
        tab_coordinator.preferences_controller.set.assert_any_call("server_port", 2302)

    def test_handles_missing_fields(self, tab_coordinator: Any) -> None:
        server: dict[str, Any] = {}
        tab_coordinator._update_selected_server(server)

        tab_coordinator.preferences_controller.set.assert_any_call("server_id", None)
        tab_coordinator.preferences_controller.set.assert_any_call(
            "server_name", "Unknown"
        )
        tab_coordinator.preferences_controller.set.assert_any_call("server_ip", None)
        tab_coordinator.preferences_controller.set.assert_any_call("server_port", None)

    def test_handles_partial_server_data(self, tab_coordinator: Any) -> None:
        server = {"name": "Test", "id": "99", "ip": "1.2.3.4"}
        tab_coordinator._update_selected_server(server)

        tab_coordinator.preferences_controller.set.assert_any_call("server_id", "99")
        tab_coordinator.preferences_controller.set.assert_any_call(
            "server_name", "Test"
        )
        tab_coordinator.preferences_controller.set.assert_any_call(
            "server_ip", "1.2.3.4"
        )
        tab_coordinator.preferences_controller.set.assert_any_call("server_port", None)
