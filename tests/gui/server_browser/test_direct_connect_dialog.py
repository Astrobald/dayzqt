"""Tests for gui.server_browser.direct_connect_dialog.DirectConnectDialog."""

from __future__ import annotations

from collections.abc import Generator
from unittest.mock import MagicMock

import pytest
from PyQt6.QtWidgets import QApplication

from gui.server_browser.direct_connect_dialog import DirectConnectDialog


class TestDirectConnectDialogInit:
    """Tests for DirectConnectDialog.__init__."""

    def test_uses_provided_theme_manager(self, qapp: QApplication) -> None:
        theme_manager = MagicMock()
        dialog = DirectConnectDialog(theme_manager=theme_manager)
        assert dialog.theme_manager is theme_manager
        dialog.deleteLater()

    def test_raises_without_theme_manager(self, qapp: QApplication) -> None:
        with pytest.raises(RuntimeError, match="theme_manager"):
            DirectConnectDialog()


class TestDirectConnectDialogContent:
    """Tests for DirectConnectDialog content setup."""

    @pytest.fixture
    def dialog(self, qapp: QApplication) -> Generator[DirectConnectDialog, None, None]:
        d = DirectConnectDialog(theme_manager=MagicMock())
        yield d
        d.deleteLater()

    def test_address_input_exists(self, dialog: DirectConnectDialog) -> None:
        assert dialog.address_input is not None

    def test_address_input_placeholder(self, dialog: DirectConnectDialog) -> None:
        assert dialog.address_input.placeholderText() == "IP:Port"

    def test_get_address_returns_stripped_text(
        self, dialog: DirectConnectDialog
    ) -> None:
        dialog.address_input.setText("  127.0.0.1:2302  ")
        assert dialog.get_address() == "127.0.0.1:2302"

    def test_get_address_empty(self, dialog: DirectConnectDialog) -> None:
        dialog.address_input.setText("")
        assert dialog.get_address() == ""

    def test_minimum_width_set(self, dialog: DirectConnectDialog) -> None:
        from core.config.default_config import DefaultConfig

        assert dialog.minimumWidth() == DefaultConfig.DIALOG_DIRECT_CONNECT_MIN_WIDTH

    def test_query_port_input_exists(self, dialog: DirectConnectDialog) -> None:
        assert dialog.query_port_input is not None

    def test_get_query_port_empty_returns_none(
        self, dialog: DirectConnectDialog
    ) -> None:
        dialog.query_port_input.setText("")
        assert dialog.get_query_port() is None

    def test_get_query_port_returns_int(self, dialog: DirectConnectDialog) -> None:
        dialog.query_port_input.setText(" 2303 ")
        assert dialog.get_query_port() == 2303

    def test_get_query_port_invalid_raises(self, dialog: DirectConnectDialog) -> None:
        dialog.query_port_input.setText("abc")
        with pytest.raises(ValueError):
            dialog.get_query_port()
