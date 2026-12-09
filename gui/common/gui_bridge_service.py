"""GUI Bridge Service Module.

This module provides a bridge between core services and GUI operations,
ensuring thread-safe communication between worker threads and the GUI thread.

Classes:
    GUIBridgeService: Thread-safe bridge for GUI operations.

Note:
    This service ensures that all GUI operations are executed in the main GUI thread
    to prevent crashes when called from worker threads.

"""

from __future__ import annotations

import concurrent.futures
import contextlib
import threading
from typing import Any

from PyQt6.QtCore import QCoreApplication, QObject, pyqtSignal
from PyQt6.QtWidgets import QApplication, QMessageBox, QWidget

from core.utils.safe_logging import get_safe_logger
from gui.common.gui_thread_safe import DeletedReceiverError

logger = get_safe_logger(__name__)


class GUIBridgeService(QObject):
    """Thread-safe bridge for GUI operations from core services.

    Provides methods to safely execute GUI operations from worker threads
    by queuing them to the main GUI thread.
    """

    _call_ready = pyqtSignal(object)

    def __init__(
        self,
        parent: QObject | None = None,
        theme_manager: Any = None,
        preferences_controller: Any = None,
    ) -> None:
        """Initialize the GUI bridge service.

        Args:
            parent: Optional Qt parent object.
            theme_manager: Theme manager used to style dialogs.
            preferences_controller: Preferences controller used to select
                between system and custom dialogs.

        """
        super().__init__(parent)
        self._logger = get_safe_logger(__name__)
        self._theme_manager = theme_manager
        self._preferences_controller = preferences_controller
        self._pending_futures: set[concurrent.futures.Future[Any]] = set()
        self._pending_lock = threading.Lock()
        # Affinity guarantee: with the receiver on the GUI thread,
        # AutoConnection queues cross-thread emissions and delivers
        # same-thread ones directly — no explicit QueuedConnection
        # needed, and no dependence on where the bridge was created.
        app = QCoreApplication.instance()
        if app is not None:
            if self.thread() is not app.thread():
                self.moveToThread(app.thread())
            app.aboutToQuit.connect(self._cancel_pending_futures)
        self._call_ready.connect(self._run_queued_call)

    def _forget_future(self, future: concurrent.futures.Future[Any]) -> None:
        """Drop a settled future from the pending registry."""
        with self._pending_lock:
            self._pending_futures.discard(future)

    def _cancel_pending_futures(self) -> None:
        """Cancel queued calls still waiting when the application quits.

        Worker threads blocked in ``future.result()`` then wake with
        ``CancelledError`` instead of hanging past application exit.
        A call already running on the GUI thread is not interrupted;
        its settle attempt finds the future cancelled and is ignored.
        """
        with self._pending_lock:
            pending = list(self._pending_futures)
        for future in pending:
            future.cancel()

    def _log_future_failure(self, future: concurrent.futures.Future[Any]) -> None:
        """Log a fire-and-forget failure instead of losing it silently."""
        if future.cancelled():
            return
        try:
            exc = future.exception()
        except concurrent.futures.CancelledError:
            return
        if exc is not None:
            self._logger.error(f"Queued GUI call failed: {exc}")

    def _run_queued_call(self, payload: Any) -> None:
        """Execute a queued callable and settle its future (GUI thread)."""
        func, future = payload
        if future.cancelled():
            return
        try:
            result = func()
        except (
            Exception
        ) as e:  # pylint: disable=broad-exception-caught  # Callable boundary: any error must reach the waiting caller
            with contextlib.suppress(concurrent.futures.InvalidStateError):
                future.set_exception(e)
        else:
            with contextlib.suppress(concurrent.futures.InvalidStateError):
                future.set_result(result)

    def show_confirmation(
        self, title: str, message: str, parent: QWidget | None = None
    ) -> bool:
        """Show confirmation dialog in a thread-safe manner.

        Args:
            title: Dialog title.
            message: Confirmation message.
            parent: Parent widget, or None for default parent.

        Returns:
            True if user confirms, False otherwise.

        """
        if self._is_gui_thread():
            # Already in GUI thread, show directly
            return self._show_confirmation_impl(title, message, parent)
        else:
            # Queue for GUI thread execution
            result = self._queue_gui_call(
                lambda: self._show_confirmation_impl(title, message, parent)
            )
            return bool(result)  # Ensure boolean return

    def show_warning(
        self, title: str, message: str, parent: QWidget | None = None
    ) -> None:
        """Show warning dialog in a thread-safe manner.

        Args:
            title: Dialog title.
            message: Warning message.
            parent: Parent widget, or None for default parent.

        """
        if self._is_gui_thread():
            self._show_warning_impl(title, message, parent)
        else:
            self._queue_gui_call(
                lambda: self._show_warning_impl(title, message, parent), wait=False
            )

    def show_error(
        self, title: str, message: str, parent: QWidget | None = None
    ) -> None:
        """Show error dialog in a thread-safe manner.

        Args:
            title: Dialog title.
            message: Error message.
            parent: Parent widget, or None for default parent.

        """
        if self._is_gui_thread():
            self._show_error_impl(title, message, parent)
        else:
            self._queue_gui_call(
                lambda: self._show_error_impl(title, message, parent), wait=False
            )

    def show_information(
        self, title: str, message: str, parent: QWidget | None = None
    ) -> None:
        """Show information dialog in a thread-safe manner.

        Args:
            title: Dialog title.
            message: Information message.
            parent: Parent widget, or None for default parent.

        """
        if self._is_gui_thread():
            # Already in GUI thread, show directly
            self._show_information_impl(title, message, parent)
        else:
            # Queue for GUI thread execution
            self._queue_gui_call(
                lambda: self._show_information_impl(title, message, parent),
                wait=False,
            )

    def show_critical(
        self, title: str, message: str, parent: QWidget | None = None
    ) -> None:
        """Show critical error dialog in a thread-safe manner.

        Args:
            title: Dialog title.
            message: Critical error message.
            parent: Parent widget, or None for default parent.

        """
        if self._is_gui_thread():
            # Already in GUI thread, show directly
            self._show_critical_impl(title, message, parent)
        else:
            # Queue for GUI thread execution
            self._queue_gui_call(
                lambda: self._show_critical_impl(title, message, parent),
                wait=False,
            )

    def _is_gui_thread(self) -> bool:
        """Check if current thread is the GUI thread."""
        try:
            app: QCoreApplication | None = QApplication.instance()
            if not app:
                return False

            from PyQt6.QtCore import QThread

            current_thread: QThread | None = QThread.currentThread()
            gui_thread = app.thread()
            return current_thread == gui_thread
        except (AttributeError, RuntimeError, OSError, ValueError, TypeError) as e:
            self._logger.error(f"Error checking GUI thread: {e}")
            return False

    def _show_confirmation_impl(
        self, title: str, message: str, parent: QWidget | None
    ) -> bool:
        """Show a confirmation dialog (GUI thread only)."""
        try:
            from gui.common.dialog_factory import DialogFactory

            reply = DialogFactory.question(
                parent,
                self._theme_manager,
                self._preferences_controller,
                title,
                message,
            )
            return reply == QMessageBox.StandardButton.Yes
        except (AttributeError, RuntimeError, OSError, ValueError, TypeError) as e:
            self._logger.error(f"Confirmation dialog failed: {e}")
            return False

    def _show_information_impl(
        self, title: str, message: str, parent: QWidget | None
    ) -> None:
        """Show an information dialog (GUI thread only)."""
        try:
            from gui.common.dialog_factory import DialogFactory

            DialogFactory.information(
                parent,
                self._theme_manager,
                self._preferences_controller,
                title,
                message,
            )
        except (AttributeError, RuntimeError, OSError, ValueError, TypeError) as e:
            self._logger.error(f"Information dialog failed: {e}")

    def _show_warning_impl(
        self, title: str, message: str, parent: QWidget | None
    ) -> None:
        """Show a warning dialog (GUI thread only)."""
        try:
            from gui.common.dialog_factory import DialogFactory

            DialogFactory.warning(
                parent,
                self._theme_manager,
                self._preferences_controller,
                title,
                message,
            )
        except (AttributeError, RuntimeError, OSError, ValueError, TypeError) as e:
            self._logger.error(f"Warning dialog failed: {e}")

    def _show_error_impl(
        self, title: str, message: str, parent: QWidget | None
    ) -> None:
        """Show an error dialog (GUI thread only)."""
        self._show_critical_impl(title, message, parent)

    def _show_critical_impl(
        self, title: str, message: str, parent: QWidget | None
    ) -> None:
        """Show a critical dialog (GUI thread only)."""
        try:
            from gui.common.dialog_factory import DialogFactory

            DialogFactory.critical(
                parent,
                self._theme_manager,
                self._preferences_controller,
                title,
                message,
            )
        except (AttributeError, RuntimeError, OSError, ValueError, TypeError) as e:
            self._logger.error(f"Critical dialog failed: {e}")

    def _queue_gui_call(self, func: Any, *, wait: bool = True) -> Any:
        """Queue a function call to the GUI thread.

        Args:
            func: Callable to run on the GUI thread.
            wait: When False, the call is queued fire-and-forget and this
                returns immediately — for callers that ignore the result.
                When True, blocks until the GUI thread settles the call;
                there is no timeout because modal dialogs legitimately stay
                open longer than any fixed bound.

        """
        # Direct execution in GUI thread for simplicity
        if self._is_gui_thread():
            return func()
        else:
            # Queue for execution in GUI thread through a queued signal:
            # works from threads that have no Qt event loop of their own
            # (AsyncRuntime, QThreadPool workers), unlike QTimer.singleShot.
            from gui.common.gui_thread_safe import guard_deleted_qobjects

            future: concurrent.futures.Future[Any] = concurrent.futures.Future()
            with self._pending_lock:
                self._pending_futures.add(future)
            future.add_done_callback(self._forget_future)
            self._call_ready.emit((guard_deleted_qobjects(func), future))
            if not wait:
                future.add_done_callback(self._log_future_failure)
                return None
            try:
                return future.result()
            except (
                DeletedReceiverError,
                concurrent.futures.CancelledError,
            ) as e:
                # Deleted receiver, or application quit while waiting:
                # same "dialog unavailable" outcome as the direct path.
                # A genuine RuntimeError from the callable itself is NOT
                # converted: it propagates to the waiting worker.
                self._logger.warning(f"Queued GUI call did not complete: {e}")
                return False
