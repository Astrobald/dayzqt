"""Tests for the File > Recent submenu of the menu bar manager."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

from PyQt6.QtWidgets import QApplication, QMenu, QMenuBar, QMessageBox

from gui.main.main_window_components.menu_bar import MenuBarManager


class _FakeStore:
    """Minimal recent-visits store stand-in."""

    def __init__(
        self,
        ids: list[str],
        records: dict[str, dict[str, Any]] | None = None,
        list_error: Exception | None = None,
    ) -> None:
        self._ids = ids
        self._records = records or {}
        self._list_error = list_error

    def list_recent_ids(self) -> list[str]:
        """Return the stored identifiers or raise the configured error."""
        if self._list_error is not None:
            raise self._list_error
        return list(self._ids)

    def get_record(self, server_id: str) -> dict[str, Any] | None:
        """Return the stored record for a server identity."""
        return self._records.get(server_id)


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


class TestRecentEntriesFromStore:
    def test_limit_order_and_fallback_labels(self, qapp: QApplication) -> None:
        """Entries keep store order, cap at 8 and fall back to ip:port."""
        ids = [f"steam_1.0.0.{i}_2302" for i in range(10)]
        records = {sid: {"name": f"Name {i}"} for i, sid in enumerate(ids)}
        records[ids[0]] = {"name": "   "}
        manager = MenuBarManager()
        manager.connect_recent_store_accessor(lambda: _FakeStore(ids, records))

        entries = manager.get_recent_server_entries()

        assert len(entries) == 8
        assert entries[0] == (ids[0], "1.0.0.0:2302")
        assert entries[1] == (ids[1], "Name 1")
        assert [sid for sid, _ in entries] == ids[:8]

    def test_missing_records_and_dzsa_ids(self, qapp: QApplication) -> None:
        """Missing records and dzsa_ ids fall back to readable labels."""
        store = _FakeStore(["dzsa_10.0.0.1_2402", "bm_123", "opaque"], {})
        manager = MenuBarManager()
        manager.connect_recent_store_accessor(lambda: store)

        assert manager.get_recent_server_entries() == [
            ("dzsa_10.0.0.1_2402", "10.0.0.1:2402"),
            ("bm_123", "bm_123"),
            ("opaque", "opaque"),
        ]

    def test_missing_accessor_or_store_returns_empty(self, qapp: QApplication) -> None:
        """No accessor or a None store yields no entries."""
        manager = MenuBarManager()
        assert manager.get_recent_server_entries() == []

        manager.connect_recent_store_accessor(lambda: None)
        assert manager.get_recent_server_entries() == []

    def test_oserror_returns_empty(self, qapp: QApplication) -> None:
        """An OSError while listing ids yields no entries."""
        store = _FakeStore([], {}, list_error=OSError("boom"))
        manager = MenuBarManager()
        manager.connect_recent_store_accessor(lambda: store)

        assert manager.get_recent_server_entries() == []

    def test_populate_menu_uses_store_entries(self, qapp: QApplication) -> None:
        """The Recent submenu populates from the store accessor."""
        _, manager, menu = _make_bar()
        store = _FakeStore(
            ["steam_1.2.3.4_2302"], {"steam_1.2.3.4_2302": {"name": "Alpha"}}
        )
        manager.connect_recent_store_accessor(lambda: store)

        manager._populate_recent_menu()

        texts = [a.text() for a in menu.actions()]
        assert texts == ["Alpha", "", "Clear Recent History"]

    def test_provider_takes_precedence_over_store(self, qapp: QApplication) -> None:
        """An explicit provider overrides the store accessor."""
        store = _FakeStore(["store-id"], {"store-id": {"name": "From store"}})
        manager = MenuBarManager()
        manager.connect_recent_store_accessor(lambda: store)
        manager.connect_recent_servers_provider(lambda: [("p-id", "From provider")])

        assert manager._resolve_recent_entries() == [("p-id", "From provider")]


class TestRecentActions:
    def test_reconnect_switches_to_browser_tab(self, qapp: QApplication) -> None:
        """Reconnect brings the browser tab forward and forwards the id."""
        tab: Any = MagicMock()
        coordinator: Any = MagicMock()
        coordinator.get_server_browser_tab.return_value = tab
        tabs: Any = MagicMock()
        tabs.indexOf.return_value = 2
        manager = MenuBarManager()
        manager.connect_recent_tab_accessors(lambda: coordinator, lambda: tabs)

        manager.reconnect_to_recent_server("srv-1")

        tab.reconnect_to_server.assert_called_once_with("srv-1")
        tabs.setCurrentIndex.assert_called_once_with(2)

    def test_reconnect_without_coordinator_is_noop(self, qapp: QApplication) -> None:
        """No tab coordinator accessor means nothing happens."""
        manager = MenuBarManager()
        manager.reconnect_to_recent_server("srv-1")  # must not raise

        manager.connect_recent_tab_accessors(lambda: None, lambda: None)
        manager.reconnect_to_recent_server("srv-1")  # must not raise

    def test_clear_recent_history_calls_browser_tab(self, qapp: QApplication) -> None:
        """Clearing history forwards to the server browser tab."""
        tab: Any = MagicMock()
        coordinator: Any = MagicMock()
        coordinator.get_server_browser_tab.return_value = tab
        manager = MenuBarManager()
        manager.connect_recent_tab_accessors(lambda: coordinator, lambda: None)

        with (
            patch(
                "gui.main.main_window_components.menu_bar.DialogFactory.question",
                return_value=QMessageBox.StandardButton.Yes,
            ),
            patch("gui.main.main_window_components.menu_bar.show_toast") as toast_mock,
        ):
            manager.clear_recent_history()

        tab.clear_recent_history.assert_called_once_with()
        toast_mock.assert_called_once()

    def test_clear_recent_history_declined_keeps_history(
        self, qapp: QApplication
    ) -> None:
        """Declining the confirmation leaves the history untouched."""
        tab: Any = MagicMock()
        coordinator: Any = MagicMock()
        coordinator.get_server_browser_tab.return_value = tab
        manager = MenuBarManager()
        manager.connect_recent_tab_accessors(lambda: coordinator, lambda: None)

        with (
            patch(
                "gui.main.main_window_components.menu_bar.DialogFactory.question",
                return_value=QMessageBox.StandardButton.No,
            ),
            patch("gui.main.main_window_components.menu_bar.show_toast") as toast_mock,
        ):
            manager.clear_recent_history()

        toast_mock.assert_not_called()

        tab.clear_recent_history.assert_not_called()

    def test_clear_recent_history_without_coordinator_is_noop(
        self, qapp: QApplication
    ) -> None:
        """No tab coordinator means clearing history is a no-op."""
        manager = MenuBarManager()
        manager.clear_recent_history()  # must not raise
