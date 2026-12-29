"""Async Dialog - Asynchronous Operations with UI Feedback.

Reusable dialog components for handling asynchronous operations that require
user feedback and waiting, such as launching external processes or long-running checks.

Encapsulates QTimer, QProgressDialog, and event loop management into
clean, reusable classes.

Uses BaseAsyncService for consistent async patterns.
"""

import time
from typing import Any

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QProgressDialog, QWidget

from core.async_runtime import AsyncRuntime
from core.i18n import _
from core.utils.safe_logging import get_safe_logger
from gui.theming.theme_manager import IThemeManager

logger = get_safe_logger(__name__)


class AsyncOperationDialog(QProgressDialog):
    """Base class for asynchronous operation dialogs.

    Encapsulates the logic for waiting, polling, and timeout management.
    """

    def __init__(
        self,
        title: str,
        label_text: str,
        cancel_button_text: str = "Cancel",
        timeout: int = 30,
        check_interval: int = 500,
        parent: QWidget | None = None,
    ):
        """Initialize the AsyncOperationDialog."""
        if cancel_button_text == "Cancel":
            cancel_button_text = _("Cancel")
        super().__init__(label_text, cancel_button_text, 0, 0, parent)
        self.setWindowTitle(title)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setMinimumDuration(0)
        self.setValue(0)

        self.timeout = timeout
        self.check_interval = check_interval
        self._result: bool | None = None
        self._start_time = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._check_condition)

    def run_and_wait(self) -> bool:
        """Start the operation and blocks until completion, timeout, or cancellation.

        Uses QProgressDialog's native modal event loop (``self.exec()``)
        instead of a nested ``QEventLoop``, keeping the integration with
        Qt's modal dialog system clean and avoiding reentrancy issues.

        Returns:
            bool: True if the operation completed successfully, False otherwise.

        """
        self._start_time = time.time()
        self.show()
        self._timer.start(self.check_interval)

        # Quit the modal loop when canceled
        self.canceled.connect(self._quit_modal_loop)

        # Initial check (may set _result and quit immediately)
        self._quit_modal_loop()

        # Run native modal event loop until done() is called
        if self._result is None:
            self.exec()

        self.close()
        # Ensure we return a boolean, defaulting to False if something went wrong
        return self._result if self._result is not None else False

    def _quit_modal_loop(self) -> None:
        """Quit the modal event loop when a result is available or canceled."""
        if self._result is not None or self.wasCanceled():
            if self.wasCanceled() and self._result is None:
                self._timer.stop()
                self._result = False
            self.done(0)

    def _check_condition(self) -> None:
        """Periodic check called by the timer.

        Should be overridden or configured to check the specific condition.
        """
        # Update progress label with countdown
        elapsed = time.time() - self._start_time
        remaining = max(0.0, self.timeout - elapsed)
        self.setLabelText(
            _("{} ({}s remaining)").format(
                self.labelText().split("(")[0].strip(), int(remaining)
            )
        )

        # Check timeout
        if int(elapsed) >= self.timeout:
            self._timer.stop()
            self._on_timeout()
            self._result = False
            self._quit_modal_loop()
            return

        # Check specific condition
        if self.check_success_condition():
            self._timer.stop()
            self._result = True
            self._quit_modal_loop()
            return

    def check_success_condition(self) -> bool:
        """Override this method to define the success condition.

        Returns:
            bool: True if the condition is met, False otherwise.

        """
        return False

    def _on_timeout(self) -> None:
        """Handle when the operation times out."""


class SteamRunnerDialog(AsyncOperationDialog):
    """Specialized dialog for waiting for Steam to start."""

    def __init__(
        self,
        steam_service: Any,
        parent: QWidget | None = None,
        preferences_controller: object | None = None,
        theme_manager: IThemeManager | None = None,
    ):
        """Initialize the SteamRunnerDialog."""
        super().__init__(
            title=_("Waiting for Steam"),
            label_text=_("Waiting for Steam to start..."),
            timeout=30,
            parent=parent,
        )
        self.steam_service = steam_service
        self._preferences_controller = preferences_controller
        self._theme_manager = theme_manager
        self._steam_future: Any = None
        self._steam_future_since = 0.0

    def check_success_condition(self) -> bool:
        """Return True when the Steam process is detected as running.

        ``is_steam_running`` is async on the real service: the coroutine is
        submitted once to the shared runtime and polled across timer ticks.
        The check must never block — ``future.result()`` on the GUI thread
        would freeze the dialog's own event loop.
        """
        try:
            if self._steam_future is None:
                result = self.steam_service.is_steam_running()
                if not hasattr(result, "__await__"):
                    return bool(result)
                try:
                    self._steam_future = AsyncRuntime().submit_coroutine(result)
                except Exception:
                    result.close()
                    raise
                self._steam_future_since = time.time()
                return False

            future = self._steam_future
            if not future.done():
                if time.time() - self._steam_future_since > 10:
                    future.cancel()
                    self._steam_future = None
                return False

            self._steam_future = None
            if future.cancelled():
                return False
            try:
                return bool(future.result())
            except Exception as e:  # pylint: disable=broad-exception-caught
                # A failed Steam probe must not kill the dialog timer.
                logger.warning("Steam probe failed: %s", e)
                return False
        except (
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
            ConnectionError,
            TimeoutError,
        ):
            self._steam_future = None
            return False

    def _on_timeout(self) -> None:
        """Warn the user when Steam fails to start in time."""
        from gui.common.dialog_factory import DialogFactory

        parent_widget = self.parent()
        if not isinstance(parent_widget, QWidget):
            return
        DialogFactory.warning(
            parent_widget,
            self._theme_manager,
            self._preferences_controller,
            _("Timeout"),
            _("Steam did not start in time."),
        )
