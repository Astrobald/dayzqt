"""Tests for the server list page size.

The table and the pagination buttons must agree on the page size. Divergent
default literals disabled the "next page" button while pages remained.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest
from PyQt6.QtWidgets import QApplication

from core.config.default_config import DefaultConfig
from gui.server_browser.server_browser_tab import ServerBrowserTab


def _make_tab(page_size: Any = None, stored: Any = None) -> Any:
    """Build a ServerBrowserTab wired to a fake preferences controller."""
    preferences = MagicMock()

    def get(key: str, default: Any = None) -> Any:
        if key in ("SERVER_PAGE_SIZE", "server_page_size"):
            return stored if stored is not None else page_size
        return default

    preferences.get.side_effect = get
    tab = ServerBrowserTab.__new__(ServerBrowserTab)
    tab.preferences_controller = preferences
    return tab


@pytest.mark.qt_test
class TestServerPageSize:
    """A single accessor feeds both the table and the pagination buttons."""

    def test_defaults_to_configured_default(self, qapp: QApplication) -> None:
        """With no stored value, DefaultConfig.SERVER_PAGE_SIZE is used."""
        tab = _make_tab()
        assert tab._server_page_size() == DefaultConfig.SERVER_PAGE_SIZE

    def test_returns_stored_value(self, qapp: QApplication) -> None:
        tab = _make_tab(stored=150)
        assert tab._server_page_size() == 150

    def test_rejects_non_integer_values(self, qapp: QApplication) -> None:
        """A corrupted value must not disable the pagination buttons."""
        invalid_values: list[Any] = ["abc", None, [], {}, True]
        for invalid in invalid_values:
            tab = _make_tab(stored=invalid)
            assert tab._server_page_size() == DefaultConfig.SERVER_PAGE_SIZE

    def test_rejects_non_positive_values(self, qapp: QApplication) -> None:
        """A zero or negative page size would make the page count explode."""
        non_positive: list[int] = [0, -5]
        for invalid in non_positive:
            tab = _make_tab(stored=invalid)
            assert tab._server_page_size() == DefaultConfig.SERVER_PAGE_SIZE


@pytest.mark.qt_test
class TestPaginationButtonsUseTheSamePageSize:
    """The next button must stay enabled while pages remain."""

    @staticmethod
    def _wire(tab: Any, filtered: int, current_page: int) -> None:
        tab.controller = MagicMock()
        tab.controller.get_filtered_servers_count.return_value = filtered
        tab.controller.get_total_servers_count.return_value = filtered
        tab.controller.get_current_page_number.return_value = current_page
        tab.controller.get_page_size.return_value = tab._server_page_size()
        tab.table_panel = MagicMock()
        tab.server_count_changed = MagicMock()

    def test_next_enabled_while_pages_remain(self, qapp: QApplication) -> None:
        """300 servers with a page size of 50 means 6 pages, not 3."""
        tab = _make_tab(stored=50)
        self._wire(tab, filtered=300, current_page=0)

        tab._update_pagination_buttons()

        assert tab.table_panel.next_page_button.setEnabled.call_args[0][0] is True

    def test_next_disabled_on_last_page(self, qapp: QApplication) -> None:
        tab = _make_tab(stored=50)
        self._wire(tab, filtered=300, current_page=5)

        tab._update_pagination_buttons()

        assert tab.table_panel.next_page_button.setEnabled.call_args[0][0] is False

    def test_previous_enabled_after_first_page(self, qapp: QApplication) -> None:
        tab = _make_tab(stored=50)
        self._wire(tab, filtered=300, current_page=1)

        tab._update_pagination_buttons()

        assert tab.table_panel.previous_page_button.setEnabled.call_args[0][0] is True

    def test_empty_list_disables_both_buttons(self, qapp: QApplication) -> None:
        tab = _make_tab(stored=50)
        self._wire(tab, filtered=0, current_page=0)

        tab._update_pagination_buttons()

        assert tab.table_panel.next_page_button.setEnabled.call_args[0][0] is False
        assert tab.table_panel.previous_page_button.setEnabled.call_args[0][0] is False
