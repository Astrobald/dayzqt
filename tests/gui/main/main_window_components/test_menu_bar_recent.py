"""Tests for the File > Recent submenu of the menu bar manager."""

from __future__ import annotations

from PyQt6.QtWidgets import QApplication, QMenu, QMenuBar

from gui.main.main_window_components.menu_bar import MenuBarManager


def _make_bar() -> tuple[QMenuBar, MenuBarManager, QMenu]:
    """Build a menubar with the app menus and return its Recent submenu."""
    bar = QMenuBar()
    manager = MenuBarManager()
    manager._setup_menus_on_bar(bar)
    file_menu = bar.actions()[0].menu()
    assert file_menu is not None
    recent_menu = next(a.menu() for a in file_menu.actions() if a.menu() is not None)
    assert recent_menu is not None
    return bar, manager, recent_menu


class TestRecentSubmenu:
    def test_entries_and_pick_forward_server_id(self, qapp: QApplication) -> None:
        """Each recent entry triggers the reconnect handler with its id."""
        _, manager, menu = _make_bar()
        picked: list[str] = []
        manager.connect_recent_servers_provider(
            lambda: [("srv1", "Alpha"), ("srv2", "Beta")]
        )
        manager.connect_reconnect_handler(picked.append)
        manager.connect_clear_recent_handler(lambda: None)

        manager._populate_recent_menu()

        texts = [a.text() for a in menu.actions()]
        assert texts == ["Alpha", "Beta", "", "Clear Recent History"]

        menu.actions()[0].trigger()
        assert picked == ["srv1"]

    def test_empty_store_shows_disabled_placeholder(self, qapp: QApplication) -> None:
        """With no recents, a disabled placeholder and disabled clear show."""
        _, manager, menu = _make_bar()
        manager.connect_recent_servers_provider(lambda: [])

        manager._populate_recent_menu()

        actions = menu.actions()
        assert actions[0].text() == "No recent servers"
        assert not actions[0].isEnabled()
        assert actions[-1].text() == "Clear Recent History"
        assert not actions[-1].isEnabled()

    def test_clear_action_enabled_only_with_entries(self, qapp: QApplication) -> None:
        """Clear Recent History is enabled only when entries exist."""
        _, manager, menu = _make_bar()
        cleared: list[bool] = []
        manager.connect_recent_servers_provider(lambda: [("srv1", "Alpha")])
        manager.connect_clear_recent_handler(lambda: cleared.append(True))

        manager._populate_recent_menu()

        clear_action = menu.actions()[-1]
        assert clear_action.isEnabled()
        clear_action.trigger()
        assert cleared == [True]
