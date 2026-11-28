"""Progress Manager - Download Progress Monitoring.

This module provides a centralized manager for handling download progress,
managing UI updates and providing standardized progress feedback for mod operations.

Note: Per-mod progress is reported through the download progress callbacks
and rendered by the per-mod progress cells; this manager only owns the
global progress bar, the operation button state and the cancel button.
"""

import contextlib

from PyQt6.QtCore import QObject
from PyQt6.QtWidgets import QProgressBar, QPushButton

from core.i18n import _
from core.types.mod_download_status import ModDownloadStatus
from core.utils.cancellation import CancellationToken
from core.utils.safe_logging import get_safe_logger


def translate_download_status(status: str) -> str:
    """Translate a canonical mod download status for display.

    ``ModDownloadStatus`` labels are English msgids defined in core for
    logic matching; this maps them to the active locale. Custom progress
    messages (free-form ``ModProgress.message`` text) pass through
    unchanged.

    Args:
        status: Status string emitted by the download subsystem.

    Returns:
        The translated label, or ``status`` itself when it is not a
        canonical download status.

    """
    translations = {
        ModDownloadStatus.PENDING: _("Pending"),
        ModDownloadStatus.INITIALIZING: _("Initializing Steam download..."),
        ModDownloadStatus.WAITING_FOR_STEAM: _("Waiting for Steam..."),
        ModDownloadStatus.VERIFYING_FILES: _("Steam is verifying installed files..."),
        ModDownloadStatus.DOWNLOADING: _("Downloading"),
        ModDownloadStatus.INSTALLING: _("Installing..."),
        ModDownloadStatus.COMPLETED: _("Completed"),
        ModDownloadStatus.FAILED: _("Download failed"),
        ModDownloadStatus.INTEGRITY_ERROR: _("Integrity Error"),
        ModDownloadStatus.STRUCTURE_WARNING: _("Structure issues"),
    }
    return translations.get(status, status)


class ProgressManager(QObject):
    """Centralized manager for handling download progress.

    This class manages progress bar updates and button state changes.
    The global progress bar is indeterminate; per-mod progress is handled
    by LaunchCoordinator which is the authoritative source.
    """

    def __init__(self, parent: QObject | None = None):
        """Initialize the ProgressManager."""
        super().__init__(parent)
        self.logger = get_safe_logger(__name__)
        self._progress_bar: QProgressBar | None = None
        self._button: QPushButton | None = None
        self._cancel_button: QPushButton | None = None
        self._original_button_text: str = ""
        self._cancellation_token: CancellationToken | None = None

    def setup_download_progress(
        self,
        progress_bar: QProgressBar,
        button: QPushButton | None = None,
        initial_message: str | None = None,
        cancel_button: QPushButton | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> None:
        """Set up UI components for progress tracking.

        Args:
            progress_bar: The progress bar to update
            button: Optional main button to disable during operation
            initial_message: Initial progress message
            cancel_button: Optional cancel button for aborting downloads
            cancellation_token: Optional token to cancel the current download

        """
        self._progress_bar = progress_bar
        self._button = button
        self._cancel_button = cancel_button
        self._cancellation_token = cancellation_token

        if button:
            self._original_button_text = button.text()
            button.setEnabled(False)

        if cancel_button:
            cancel_button.setEnabled(True)
            with contextlib.suppress(TypeError):
                cancel_button.clicked.disconnect(self.cancel_download)
            cancel_button.clicked.connect(self.cancel_download)

        progress_bar.setVisible(True)
        progress_bar.setRange(0, 0)
        if initial_message is None:
            initial_message = _("Starting download...")
        progress_bar.setFormat(initial_message)

        self.logger.info(f"Progress manager setup with message: {initial_message}")

    def cancel_download(self) -> None:
        """Cancel the current download operation."""
        if self._cancellation_token is not None:
            self._cancellation_token.cancel()
            self.logger.info("Download cancellation requested")
        else:
            self.logger.warning("Cancel requested but no cancellation token is set")

    def reset_ui(self) -> None:
        """Reset UI components to initial state."""
        if self._progress_bar:
            self._progress_bar.setVisible(False)
            self._progress_bar.setRange(0, 100)
            self._progress_bar.setFormat("")

        if self._button:
            self._button.setEnabled(True)
            self._button.setText(self._original_button_text)

        if self._cancel_button:
            self._cancel_button.setEnabled(False)

        self.logger.info("Reset UI components")

    def __del__(self) -> None:
        """Cleanup when manager is destroyed."""
        pass
