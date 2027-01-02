"""Tests for the main window StatusBarController."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QTabWidget, QWidget

from gui.main.main_window_components.status_bar_controller import (
    StatusBarController,
)

pytestmark = pytest.mark.qt_test


class _FakeSignal:
    """Minimal signal recording slots and invoking them on emit."""

    def __init__(self) -> None:
        self._slots: list[Any] = []

    def connect(self, slot: Any) -> None:
        self._slots.append(slot)

    def emit(self, *args: Any) -> None:
        for slot in list(self._slots):
            slot(*args)


class _FakeSignals:
    def __init__(self) -> None:
        self.refresh_started = _FakeSignal()
        self.refresh_finished = _FakeSignal()


class _FakeModsWidget:
    def __init__(self, mods: list[Any] | None = None) -> None:
        self.mod_count_updated = _FakeSignal()
        self.mods_status_changed = _FakeSignal()
        self.summary_message_changed = _FakeSignal()
        self.has_current_mods = True
        self._mods = mods if mods is not None else []
        self.get_mods_needing_update = MagicMock(return_value=self._mods)


class _FakeBrowserController:
    def __init__(self, cache_key: str | None = "servers") -> None:
        self.signals = _FakeSignals()
        self.server_source = (
            MagicMock(cache_key=cache_key) if cache_key is not None else None
        )
        self.get_total_servers_count = MagicMock(return_value=10)
        self.get_filtered_servers_count = MagicMock(return_value=4)


class _FakeServerBrowserTab:
    def __init__(self, mods_widget: _FakeModsWidget | None = None) -> None:
        self.controller = _FakeBrowserController()
        self.mods_panel: Any = MagicMock(widget=mods_widget)
        self.server_selected = _FakeSignal()
        self.server_count_changed = _FakeSignal()
        self.table_panel = MagicMock()
        self.table_panel.hide_mods_requested = _FakeSignal()
        self.set_services_available = MagicMock()


class _Env:
    def __init__(self, qapp: Any) -> None:
        self.manager = MagicMock()
        self.manager.servers_cache_service = None
        self.tabs = QTabWidget()
        self.tabs.addTab(QWidget(), "Server Browser")
        self.tab: _FakeServerBrowserTab | None = None
        self.services_available: bool | None = None
        self.cache_updates: list[bool] = []
        self.mod_refreshes: list[Any] = []
        self.summary_messages: list[str] = []
        self.tab_changes: list[int] = []
        self.controller = StatusBarController(
            self.manager,
            get_server_browser_tab=lambda: self.tab,
            get_tabs=lambda: self.tabs,
            get_services_available=lambda: self.services_available,
            update_cache_freshness=lambda: self.cache_updates.append(True),
            refresh_mod_update_count=lambda tab: self.mod_refreshes.append(tab),
            on_summary_message_changed=lambda msg: self.summary_messages.append(msg),
            on_tab_changed_summary_visibility=lambda idx: self.tab_changes.append(idx),
        )


@pytest.fixture
def env(qapp: Any) -> _Env:
    return _Env(qapp)


def _wire(env: _Env, mods_widget: _FakeModsWidget | None = None) -> _Env:
    env.tab = _FakeServerBrowserTab(mods_widget or _FakeModsWidget())
    env.controller._wire_status_bar_to_server_browser()
    return env


def test_wire_no_server_browser_tab_is_noop(env: _Env) -> None:
    env.controller._wire_status_bar_to_server_browser()
    assert env.controller.summary_corner_label is None
    assert env.tabs.cornerWidget(Qt.Corner.TopRightCorner) is None
    env.manager.begin_busy.assert_not_called()


def test_wire_replays_services_availability(env: _Env) -> None:
    env.services_available = False
    env = _wire(env)
    assert env.tab is not None
    env.tab.set_services_available.assert_called_once_with(False)


def test_wire_connects_refresh_signals(env: _Env) -> None:
    env = _wire(env)
    assert env.tab is not None
    signals = env.tab.controller.signals

    signals.refresh_started.emit()
    env.manager.begin_busy.assert_called_once_with("Refreshing servers...")

    signals.refresh_finished.emit()
    env.manager.end_busy.assert_called_once_with()
    assert env.cache_updates == [True]


def test_wire_connects_mods_widget_signals(env: _Env) -> None:
    mods_widget = _FakeModsWidget(mods=[1, 2, 3])
    env = _wire(env, mods_widget)
    assert env.tab is not None

    mods_widget.mod_count_updated.emit(5)
    env.manager.update_mod_count.assert_called_once_with(5)

    mods_widget.mods_status_changed.emit()
    assert env.mod_refreshes == [env.tab]

    mods_widget.summary_message_changed.emit("summary")
    assert env.summary_messages == ["summary"]


def test_wire_connects_server_selected_and_counts(env: _Env) -> None:
    env = _wire(env)
    assert env.tab is not None

    env.tab.server_selected.emit({"ip": "1.2.3.4", "port": 2302})
    env.manager.update_server_address.assert_called_once_with("1.2.3.4", 2302)
    env.manager.update_server_count.assert_called_once_with(4, 10)
    assert env.cache_updates == [True]
    assert env.mod_refreshes == [env.tab]

    env.tab.server_count_changed.emit(7)
    assert env.manager.update_server_count.call_args_list[-1].args == (7,)


def test_wire_clears_indicators_when_mods_hidden(env: _Env) -> None:
    env = _wire(env)
    assert env.tab is not None
    env.tab.table_panel.hide_mods_requested.emit()
    env.manager.clear_server_address.assert_called_once_with()
    env.manager.clear_mod_count.assert_called_once_with()
    env.manager.clear_mod_update_count.assert_called_once_with()


def test_wire_creates_hidden_corner_label(env: _Env) -> None:
    env = _wire(env)
    label = env.tabs.cornerWidget(Qt.Corner.TopRightCorner)
    assert label is not None
    assert env.controller.summary_corner_label is not None
    assert label.isHidden() is True
    assert env.controller.summary_message == ""


def test_summary_message_visibility_on_tab_change(env: _Env) -> None:
    env = _wire(env)
    label = env.controller.summary_corner_label
    assert label is not None

    env.controller._on_mods_summary_message("Need 2 mods")
    assert label.text() == "Need 2 mods"
    assert label.toolTip() == "Need 2 mods"
    assert label.isHidden() is False

    env.controller._on_tab_changed_summary_visibility(1)
    assert label.isHidden() is True

    env.controller._on_tab_changed_summary_visibility(0)
    assert label.isHidden() is False

    env.controller._on_mods_summary_message("")
    assert label.isHidden() is True


def test_wire_connects_tab_change_and_summary_callbacks(env: _Env) -> None:
    env = _wire(env)
    env.tabs.setCurrentIndex(0)
    env.tabs.currentChanged.emit(1)
    assert env.tab_changes == [1]
    assert env.summary_messages == []


def test_cache_freshness_with_cache_key(env: _Env) -> None:
    env = _wire(env)
    cache_service = MagicMock()
    cache_service.get_cache_age.return_value = 42.0
    env.manager.servers_cache_service = cache_service
    env.controller._update_status_bar_cache_freshness()
    env.manager.set_cache_key.assert_called_once_with("servers")
    env.manager.update_cache_freshness.assert_called_once_with(42.0)


def test_cache_freshness_without_cache_key_refreshes(env: _Env) -> None:
    env = _wire(env)
    assert env.tab is not None
    env.tab.controller.server_source = None
    env.manager.servers_cache_service = None
    env.controller._update_status_bar_cache_freshness()
    env.manager.refresh_cache_freshness.assert_called_once_with()
    env.manager.set_cache_key.assert_not_called()


def test_cache_freshness_error_clears(env: _Env) -> None:
    env = _wire(env)
    env.manager.set_cache_key.side_effect = RuntimeError("boom")
    env.controller._update_status_bar_cache_freshness()
    env.manager.clear_cache_freshness.assert_called_once_with()


def test_refresh_mod_update_count_updates_count(env: _Env) -> None:
    mods_widget = _FakeModsWidget(mods=[1, 2])
    env.tab = _FakeServerBrowserTab(mods_widget)
    env.controller._refresh_mod_update_count(env.tab)
    env.manager.update_mod_update_count.assert_called_once_with(2)
    env.manager.clear_mod_update_count.assert_not_called()


def test_refresh_mod_update_count_clears_without_mods(env: _Env) -> None:
    env.tab = _FakeServerBrowserTab()
    env.tab.mods_panel = None
    env.controller._refresh_mod_update_count(env.tab)
    env.manager.clear_mod_update_count.assert_called_once_with()


def test_refresh_mod_update_count_clears_without_current_mods(env: _Env) -> None:
    mods_widget = _FakeModsWidget()
    mods_widget.has_current_mods = False
    env.tab = _FakeServerBrowserTab(mods_widget)
    env.controller._refresh_mod_update_count(env.tab)
    env.manager.clear_mod_update_count.assert_called_once_with()


def test_refresh_mod_update_count_error_clears(env: _Env) -> None:
    mods_widget = _FakeModsWidget()
    mods_widget.get_mods_needing_update.side_effect = AttributeError("boom")
    env.tab = _FakeServerBrowserTab(mods_widget)
    env.controller._refresh_mod_update_count(env.tab)
    env.manager.clear_mod_update_count.assert_called_once_with()


def test_summary_properties_round_trip(env: _Env) -> None:
    label = QLabel("x")
    env.controller.summary_corner_label = label
    env.controller.summary_message = "hello"
    assert env.controller.summary_corner_label is label
    assert env.controller.summary_message == "hello"
