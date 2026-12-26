"""Tests for the server-password prompt in LaunchManager."""

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from gui.server_browser.selected_server_components.launch import LaunchManager


@pytest.fixture
def launch_manager() -> LaunchManager:
    """LaunchManager with mocked services and a stub progress view."""
    manager = LaunchManager(
        steam_integration_service=MagicMock(),
        launcher_controller=MagicMock(),
        preferences_controller=MagicMock(),
    )
    manager._progress_view = MagicMock()
    return manager


@pytest.fixture
def server_data() -> dict[str, Any]:
    return {
        "name": "Test Server",
        "ip": "1.2.3.4",
        "port": 2302,
        "password": True,
    }


class TestLaunchManagerPasswordPrompt:
    """launch_dayz_preparation prompts for the password when flagged."""

    def test_passworded_server_prompts_and_stores(
        self, launch_manager: LaunchManager, server_data: dict[str, Any]
    ) -> None:
        with (
            patch(
                "gui.server_browser.selected_server_components.launch."
                "QInputDialog.getText",
                return_value=("s3cret", True),
            ),
            patch(
                "gui.server_browser.selected_server_components.launch."
                "LaunchCoordinator"
            ) as coordinator_cls,
        ):
            assert launch_manager.launch_dayz_preparation(server_data, False) is True

        assert server_data["server_password"] == "s3cret"
        coordinator_cls.assert_called_once()
        coordinator_cls.return_value.prepare_launch.assert_called_once()

    def test_cancel_aborts_preparation(
        self, launch_manager: LaunchManager, server_data: dict[str, Any]
    ) -> None:
        with (
            patch(
                "gui.server_browser.selected_server_components.launch."
                "QInputDialog.getText",
                return_value=("", False),
            ),
            patch(
                "gui.server_browser.selected_server_components.launch."
                "LaunchCoordinator"
            ) as coordinator_cls,
        ):
            assert launch_manager.launch_dayz_preparation(server_data, False) is False

        assert "server_password" not in server_data
        coordinator_cls.assert_not_called()
        # Terminal failure reaches the panel instead of leaving it in PREPARING.
        launch_manager._progress_view.show_error.assert_called_once_with(  # type: ignore[union-attr]
            "Launch stopped by user."
        )

    def test_empty_password_confirm_aborts_preparation(
        self, launch_manager: LaunchManager, server_data: dict[str, Any]
    ) -> None:
        with (
            patch(
                "gui.server_browser.selected_server_components.launch."
                "QInputDialog.getText",
                return_value=("", True),
            ),
            patch(
                "gui.server_browser.selected_server_components.launch."
                "LaunchCoordinator"
            ) as coordinator_cls,
        ):
            assert launch_manager.launch_dayz_preparation(server_data, False) is False

        assert "server_password" not in server_data
        coordinator_cls.assert_not_called()

    def test_unprotected_server_skips_prompt(
        self, launch_manager: LaunchManager
    ) -> None:
        server_data = {"name": "Open", "ip": "1.2.3.4", "port": 2302}
        with (
            patch(
                "gui.server_browser.selected_server_components.launch."
                "QInputDialog.getText"
            ) as get_text,
            patch(
                "gui.server_browser.selected_server_components.launch."
                "LaunchCoordinator"
            ),
        ):
            assert launch_manager.launch_dayz_preparation(server_data, False) is True

        get_text.assert_not_called()
        assert "server_password" not in server_data

    def test_existing_password_skips_prompt(
        self, launch_manager: LaunchManager, server_data: dict[str, Any]
    ) -> None:
        """A previously entered password is reused without re-prompting."""
        server_data["server_password"] = "already"
        with (
            patch(
                "gui.server_browser.selected_server_components.launch."
                "QInputDialog.getText"
            ) as get_text,
            patch(
                "gui.server_browser.selected_server_components.launch."
                "LaunchCoordinator"
            ),
        ):
            assert launch_manager.launch_dayz_preparation(server_data, False) is True

        get_text.assert_not_called()
        assert server_data["server_password"] == "already"
