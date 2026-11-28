"""
Tests for the centralized ProgressManager.
"""

from typing import Any
from unittest.mock import MagicMock

import pytest
from PyQt6.QtWidgets import QProgressBar, QPushButton

from gui.common.progress_manager import ProgressManager


class AsyncMock(MagicMock):
    async def __call__(self, *args: Any, **kwargs: Any) -> Any:
        return super().__call__(*args, **kwargs)


class TestProgressManager:
    """Test cases for the ProgressManager."""

    @pytest.fixture
    def progress_manager(self) -> ProgressManager:
        """Create a ProgressManager instance for testing."""
        return ProgressManager()

    @pytest.fixture
    def mock_progress_bar(self) -> MagicMock:
        """Create a mock progress bar."""
        progress_bar = MagicMock(spec=QProgressBar)
        progress_bar.setVisible = MagicMock()
        progress_bar.setRange = MagicMock()
        progress_bar.setValue = MagicMock()
        progress_bar.setFormat = MagicMock()
        return progress_bar

    @pytest.fixture
    def mock_button(self) -> MagicMock:
        """Create a mock button."""
        button = MagicMock(spec=QPushButton)
        button.text.return_value = "Test Button"
        button.setEnabled = MagicMock()
        button.setText = MagicMock()
        return button

    def test_init(self, progress_manager: ProgressManager) -> None:
        """Test ProgressManager initialization."""
        assert progress_manager._progress_bar is None
        assert progress_manager._button is None
        assert progress_manager._cancel_button is None
        assert progress_manager._original_button_text == ""

    def test_setup_download_progress(
        self,
        progress_manager: ProgressManager,
        mock_progress_bar: MagicMock,
        mock_button: MagicMock,
    ) -> None:
        """Test setting up download progress UI."""
        progress_manager.setup_download_progress(
            progress_bar=mock_progress_bar,
            button=mock_button,
            initial_message="Test message",
        )

        # Verify UI setup
        mock_progress_bar.setVisible.assert_called_once_with(True)
        mock_progress_bar.setRange.assert_called_once_with(0, 0)
        mock_progress_bar.setFormat.assert_called_once_with("Test message")

        mock_button.setEnabled.assert_called_once_with(False)
        assert progress_manager._progress_bar == mock_progress_bar
        assert progress_manager._button == mock_button
        assert progress_manager._original_button_text == "Test Button"

    def test_setup_download_progress_without_button(
        self,
        progress_manager: ProgressManager,
        mock_progress_bar: MagicMock,
    ) -> None:
        """Test setting up download progress UI without button."""
        progress_manager.setup_download_progress(
            progress_bar=mock_progress_bar, button=None, initial_message="Test message"
        )

        # Verify UI setup
        mock_progress_bar.setVisible.assert_called_once_with(True)
        assert progress_manager._button is None

    def test_reset_ui(
        self,
        progress_manager: ProgressManager,
        mock_progress_bar: MagicMock,
        mock_button: MagicMock,
    ) -> None:
        """Test resetting UI components."""
        # Setup first
        progress_manager.setup_download_progress(
            progress_bar=mock_progress_bar, button=mock_button
        )

        progress_manager.reset_ui()

        # Verify reset
        mock_progress_bar.setVisible.assert_called_with(False)
        mock_progress_bar.setRange.assert_called_with(0, 100)
        mock_progress_bar.setFormat.assert_called_with("")

        mock_button.setEnabled.assert_called_with(True)
        mock_button.setText.assert_called_with("Test Button")

    def test_setup_download_progress_with_cancel_button(
        self,
        progress_manager: ProgressManager,
        mock_progress_bar: MagicMock,
        mock_button: MagicMock,
    ) -> None:
        """Cancel button is enabled and wired to cancel_download."""
        cancel_button = MagicMock(spec=QPushButton)
        progress_manager.setup_download_progress(
            progress_bar=mock_progress_bar,
            button=mock_button,
            cancel_button=cancel_button,
            initial_message="msg",
        )
        cancel_button.setEnabled.assert_called_once_with(True)
        cancel_button.clicked.connect.assert_called_once_with(
            progress_manager.cancel_download
        )

    def test_cancel_download_with_token(
        self, progress_manager: ProgressManager
    ) -> None:
        """Cancellation token is cancelled when set."""
        token = MagicMock()
        progress_manager.setup_download_progress(
            progress_bar=MagicMock(spec=QProgressBar),
            cancellation_token=token,
        )
        progress_manager.cancel_download()
        token.cancel.assert_called_once()

    def test_cancel_download_without_token(
        self, progress_manager: ProgressManager
    ) -> None:
        """Cancel without token logs a warning and does not raise."""
        progress_manager.cancel_download()

    def test_del_is_noop(self, progress_manager: ProgressManager) -> None:
        progress_manager.__del__()

    def test_reset_ui_disables_cancel_button(
        self,
        progress_manager: ProgressManager,
        mock_progress_bar: MagicMock,
        mock_button: MagicMock,
    ) -> None:
        """reset_ui disables the cancel button after a download."""
        cancel_button = MagicMock(spec=QPushButton)
        progress_manager.setup_download_progress(
            progress_bar=mock_progress_bar,
            button=mock_button,
            cancel_button=cancel_button,
            initial_message="msg",
        )
        progress_manager.reset_ui()
        cancel_button.setEnabled.assert_called_with(False)
