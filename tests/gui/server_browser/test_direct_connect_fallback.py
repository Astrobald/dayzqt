"""Tests for the direct-connect fallback server entry.

When ``find_server_by_ip_port`` returns nothing, the browser tab builds a
minimal server dict so the regular selection pipeline queries the address
via A2S and fills in name, map, players and mods.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest
from PyQt6.QtWidgets import QApplication

from gui.server_browser.direct_connect_dialog import DirectConnectDialog
from gui.server_browser.direct_connect_handler import DirectConnectHandler
from gui.server_browser.direct_connect_utils import build_direct_connect_server
from gui.server_browser.server_browser_tab import ServerBrowserTab


@pytest.mark.qt_test
class TestBuildDirectConnectServer:
    """The synthetic entry carries everything the update pipeline needs."""

    def test_required_fields_for_a2s_pipeline(self, qapp: QApplication) -> None:
        """ip, port, id and portQuery drive the A2S mod/info query."""
        server = build_direct_connect_server("1.2.3.4", 2302)

        assert server["ip"] == "1.2.3.4"
        assert server["port"] == 2302
        assert server["portQuery"] == 2302
        assert server["id"]

    def test_id_does_not_trigger_source_lookups(self, qapp: QApplication) -> None:
        """A colon or steam_/dzsa_ prefix would re-trigger API lookups."""
        server = build_direct_connect_server("10.0.0.1", 2305)

        assert ":" not in server["id"]
        assert not server["id"].startswith(("steam_", "dzsa_"))

    def test_favorites_canonical_id_is_ip_port(self, qapp: QApplication) -> None:
        """Favorites match on the ip:port pair, not the synthetic id."""
        server = build_direct_connect_server("5.6.7.8", 2302)

        assert f"{server['ip']}:{server['port']}" == "5.6.7.8:2302"

    def test_minimal_display_fields(self, qapp: QApplication) -> None:
        """Placeholders are overwritten once the A2S query completes."""
        server = build_direct_connect_server("1.2.3.4", 2302)

        assert server["name"] == "1.2.3.4:2302"
        assert server["status"] == "online"
        assert server["mod_status"] == "UNKNOWN"


@pytest.mark.qt_test
class TestDirectConnectFallback:
    """The handler selects a synthetic entry when sources find nothing."""

    def _make_tab(self) -> Any:
        tab: Any = ServerBrowserTab.__new__(ServerBrowserTab)
        tab.launcher_controller = MagicMock()
        tab.select_server_programmatically = MagicMock()
        tab.theme_manager = MagicMock()
        tab.preferences_controller = MagicMock()
        tab._direct_connect_handler = DirectConnectHandler(
            theme_manager=tab.theme_manager,
            preferences_controller=tab.preferences_controller,
            launcher_controller=tab.launcher_controller,
            select_server=tab.select_server_programmatically,
            parent=tab,
        )
        return tab

    @staticmethod
    def _patch_dialog(
        monkeypatch: pytest.MonkeyPatch, address: str, query_port: int | None = None
    ) -> None:
        """Patch DirectConnectDialog with an accepted dialog returning address."""
        dialog = MagicMock()
        dialog.exec.return_value = DirectConnectDialog.DialogCode.Accepted
        dialog.get_address.return_value = address
        dialog.get_query_port.return_value = query_port
        fake_cls = MagicMock(return_value=dialog)
        fake_cls.DialogCode = DirectConnectDialog.DialogCode
        monkeypatch.setattr(
            "gui.server_browser.direct_connect_handler.DirectConnectDialog", fake_cls
        )

    def test_unknown_address_selects_direct_entry(
        self, qapp: QApplication, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """No 'not found' dialog: the A2S pipeline handles unknown servers."""
        tab = self._make_tab()
        tab.launcher_controller.find_server_by_ip_port.return_value = None
        self._patch_dialog(monkeypatch, "9.9.9.9:2302")

        tab._on_direct_connect_requested()

        tab.launcher_controller.find_server_by_ip_port.assert_called_once_with(
            "9.9.9.9", 2302
        )
        selected = tab.select_server_programmatically.call_args[0][0]
        assert selected["ip"] == "9.9.9.9"
        assert selected["port"] == 2302
        assert selected["id"].startswith("direct_")

    def test_known_address_selects_source_data(
        self, qapp: QApplication, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A source hit still wins over the synthetic fallback."""
        tab = self._make_tab()
        source_server = {"id": "steam_1.2.3.4_2302", "name": "Listed", "ip": "1.2.3.4"}
        tab.launcher_controller.find_server_by_ip_port.return_value = source_server
        self._patch_dialog(monkeypatch, "1.2.3.4:2302")

        tab._on_direct_connect_requested()

        tab.select_server_programmatically.assert_called_once_with(source_server)

    def test_query_port_propagates_to_fallback(
        self, qapp: QApplication, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An explicit query port becomes portQuery on the synthetic entry."""
        tab = self._make_tab()
        tab.launcher_controller.find_server_by_ip_port.return_value = None
        self._patch_dialog(monkeypatch, "9.9.9.9:2302", query_port=2303)

        tab._on_direct_connect_requested()

        selected = tab.select_server_programmatically.call_args[0][0]
        assert selected["port"] == 2302
        assert selected["portQuery"] == 2303

    def test_query_port_fills_missing_source_portquery(
        self, qapp: QApplication, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A source hit without portQuery gets the user-provided one."""
        tab = self._make_tab()
        source_server = {"id": "steam_1.2.3.4_2302", "name": "Listed", "ip": "1.2.3.4"}
        tab.launcher_controller.find_server_by_ip_port.return_value = source_server
        self._patch_dialog(monkeypatch, "1.2.3.4:2302", query_port=2303)

        tab._on_direct_connect_requested()

        selected = tab.select_server_programmatically.call_args[0][0]
        assert selected["portQuery"] == 2303
        # The cached source dict must not be mutated.
        assert "portQuery" not in source_server

    def test_source_portquery_wins_over_user_input(
        self, qapp: QApplication, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A source-provided portQuery is authoritative."""
        tab = self._make_tab()
        source_server = {
            "id": "steam_1.2.3.4_2302",
            "name": "Listed",
            "ip": "1.2.3.4",
            "portQuery": 7777,
        }
        tab.launcher_controller.find_server_by_ip_port.return_value = source_server
        self._patch_dialog(monkeypatch, "1.2.3.4:2302", query_port=2303)

        tab._on_direct_connect_requested()

        selected = tab.select_server_programmatically.call_args[0][0]
        assert selected["portQuery"] == 7777
