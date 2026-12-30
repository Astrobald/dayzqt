"""Tests for selected_server_components.FavoritesManager.

Covers favorite toggling, button state updates, and dialog feedback
for the selected-server favorites component.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtWidgets import QApplication, QMessageBox, QPushButton

from core.interfaces.infrastructure_interfaces import IServerManagerService
from gui.server_browser.selected_server_components.favorites import (
    FavoritesManager,
)

DIALOG_MODULE = "gui.server_browser.selected_server_components.favorites.DialogFactory"


@pytest.fixture
def mock_server_manager_service() -> MagicMock:
    service = MagicMock(spec=IServerManagerService)
    service.is_favorite.return_value = False
    return service


@pytest.fixture
def manager(
    mock_server_manager_service: MagicMock, qapp: QApplication
) -> FavoritesManager:
    return FavoritesManager(
        server_manager_service=mock_server_manager_service,
        launcher_controller=MagicMock(),
    )


def _server() -> dict[str, Any]:
    return {"id": "srv1", "name": "Test Server", "ip": "1.2.3.4", "port": 2302}


class TestToggleFavorite:
    def test_no_server_shows_warning(
        self, manager: FavoritesManager, qapp: QApplication
    ) -> None:
        with patch(DIALOG_MODULE) as dialog:
            manager.toggle_favorite(None)
        dialog.warning.assert_called_once()
        assert "No Server" in dialog.warning.call_args[0]

    def test_add_favorite_shows_confirmation(
        self,
        manager: FavoritesManager,
        mock_server_manager_service: MagicMock,
        qapp: QApplication,
    ) -> None:
        server = _server()
        with patch(DIALOG_MODULE) as dialog:
            manager.toggle_favorite(server)
        mock_server_manager_service.add_favorite_server.assert_called_once_with(server)
        mock_server_manager_service.remove_favorite_server.assert_not_called()
        dialog.information.assert_called_once()
        assert "Favorite Added" in dialog.information.call_args[0]
        assert "Test Server" in dialog.information.call_args[0][-1]

    def test_remove_favorite_shows_confirmation(
        self,
        manager: FavoritesManager,
        mock_server_manager_service: MagicMock,
        qapp: QApplication,
    ) -> None:
        mock_server_manager_service.is_favorite.return_value = True
        server = _server()
        with patch(DIALOG_MODULE) as dialog:
            dialog.information_with_checkbox.return_value = (
                int(QMessageBox.StandardButton.Ok),
                False,
            )
            manager.toggle_favorite(server)
        mock_server_manager_service.remove_favorite_server.assert_called_once_with(
            server
        )
        mock_server_manager_service.add_favorite_server.assert_not_called()
        dialog.information_with_checkbox.assert_called_once()
        assert "Favorite Removed" in dialog.information_with_checkbox.call_args[0]

    def test_remove_favorite_cleanup_offer_triggers_callback(
        self,
        mock_server_manager_service: MagicMock,
        qapp: QApplication,
    ) -> None:
        mock_server_manager_service.is_favorite.return_value = True
        callback = MagicMock()
        manager = FavoritesManager(
            server_manager_service=mock_server_manager_service,
            launcher_controller=MagicMock(),
            on_cleanup_requested=callback,
        )
        with patch(DIALOG_MODULE) as dialog:
            dialog.information_with_checkbox.return_value = (
                int(QMessageBox.StandardButton.Ok),
                True,
            )
            manager.toggle_favorite(_server())
        callback.assert_called_once()

    def test_remove_favorite_cleanup_offer_respects_unchecked(
        self,
        mock_server_manager_service: MagicMock,
        qapp: QApplication,
    ) -> None:
        mock_server_manager_service.is_favorite.return_value = True
        callback = MagicMock()
        manager = FavoritesManager(
            server_manager_service=mock_server_manager_service,
            launcher_controller=MagicMock(),
            on_cleanup_requested=callback,
        )
        with patch(DIALOG_MODULE) as dialog:
            dialog.information_with_checkbox.return_value = (
                int(QMessageBox.StandardButton.Ok),
                False,
            )
            manager.toggle_favorite(_server())
        callback.assert_not_called()

    def test_service_error_shows_critical_dialog(
        self,
        manager: FavoritesManager,
        mock_server_manager_service: MagicMock,
        qapp: QApplication,
    ) -> None:
        mock_server_manager_service.add_favorite_server.side_effect = RuntimeError(
            "disk full"
        )
        with patch(DIALOG_MODULE) as dialog:
            manager.toggle_favorite(_server())
        dialog.critical.assert_called_once()
        assert "Operation Failed" in dialog.critical.call_args[0]
        dialog.information.assert_not_called()


class TestIsServerFavorited:
    def test_none_server_returns_false(
        self, manager: FavoritesManager, mock_server_manager_service: MagicMock
    ) -> None:
        assert manager.is_server_favorited(None) is False  # type: ignore[arg-type]
        mock_server_manager_service.is_favorite.assert_not_called()

    def test_delegates_to_service(
        self,
        manager: FavoritesManager,
        mock_server_manager_service: MagicMock,
    ) -> None:
        mock_server_manager_service.is_favorite.return_value = True
        assert manager.is_server_favorited(_server()) is True
        mock_server_manager_service.is_favorite.assert_called_once()


class TestUpdateFavoriteButtonState:
    def test_no_server_shows_add_state(
        self, manager: FavoritesManager, qapp: QApplication
    ) -> None:
        button = QPushButton()
        manager.update_favorite_button_state(button, None)
        assert "Add to Favorite" in button.text()
        assert "favorites" in button.toolTip()
        assert not button.isEnabled()

    def test_server_enables_button(
        self,
        manager: FavoritesManager,
        mock_server_manager_service: MagicMock,
        qapp: QApplication,
    ) -> None:
        mock_server_manager_service.is_favorite.return_value = False
        button = QPushButton()
        button.setEnabled(False)
        manager.update_favorite_button_state(button, _server())
        assert button.isEnabled()

    def test_favorited_server_shows_remove_state(
        self,
        manager: FavoritesManager,
        mock_server_manager_service: MagicMock,
        qapp: QApplication,
    ) -> None:
        mock_server_manager_service.is_favorite.return_value = True
        button = QPushButton()
        manager.update_favorite_button_state(button, _server())
        assert "Remove Favorite" in button.text()
        assert "Remove from favorites" in button.toolTip()

    def test_not_favorited_server_shows_add_state(
        self, manager: FavoritesManager, qapp: QApplication
    ) -> None:
        button = QPushButton()
        manager.update_favorite_button_state(button, _server())
        assert "Add to Favorite" in button.text()
        assert "favorites" in button.toolTip()
