"""Workers - Background Task Management.

Provides a generic QRunnable-based worker with Qt signals for running
arbitrary functions in the background.
"""

import contextlib
import inspect
import threading
from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import QObject, QRunnable, pyqtSignal

from core.i18n import _
from core.utils.safe_logging import (
    get_safe_logger,
    log_exception_safely,
    sanitize_error_message,
)
from gui.common.worker_cancellation import (
    is_cancel_requested,
    is_cancellable,
    request_cancel,
)

# Create a module-level logger
logger = get_safe_logger(__name__)


def _worker_error_message(exc: BaseException, fallback: str) -> str:
    """Return a sanitized error message safe to display in the UI."""
    message = str(exc)
    if not message:
        return fallback
    return sanitize_error_message(message)


class WorkerSignals(QObject):
    """Defines signals available from a running worker thread."""

    finished = pyqtSignal(object)
    error = pyqtSignal(str)
    result = pyqtSignal(object)


class GenericWorker(QRunnable):
    """A generic worker to run any function in the background."""

    def __init__(self, fn: Callable[..., Any], *args: Any, **kwargs: Any):
        """Initialize the GenericWorker."""
        super().__init__()
        self.fn = fn
        self.args = args
        # Pop the 'name' argument so it's not passed to the target function
        kwargs.pop("name", None)
        self._timeout = kwargs.pop("timeout", 300)
        # Cooperative cancellation: a caller-provided event or token wins,
        # otherwise the worker owns one; the timeout timer sets it as a
        # safety net.
        self._cancel_event = kwargs.pop(
            "cancel_event",
            kwargs.pop("cancellation_token", kwargs.pop("cancelled", None)),
        )
        if not is_cancellable(self._cancel_event):
            self._cancel_event = threading.Event()
        self._inject_cancel_event(kwargs)
        self.kwargs = kwargs
        self.signals = WorkerSignals()

    def _inject_cancel_event(self, kwargs: dict[str, Any]) -> None:
        """Pass the cancel event to ``fn`` when its signature accepts one."""
        try:
            params = inspect.signature(self.fn).parameters
        except (TypeError, ValueError):
            return
        for name in ("cancel_event", "cancellation_token", "cancelled"):
            if name in params:
                kwargs.setdefault(name, self._cancel_event)
                return
        if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
            kwargs.setdefault("cancel_event", self._cancel_event)

    def cancel(self) -> None:
        """Request cooperative cancellation of the worker."""
        request_cancel(self._cancel_event)
        logger.warning("GenericWorker cancellation requested")

    def is_cancelled(self) -> bool:
        """Return True if cancellation has been requested."""
        return is_cancel_requested(self._cancel_event)

    def run(self) -> None:
        """Execute the function with its arguments and emit the result."""
        timer = threading.Timer(self._timeout, self._on_timeout)
        timer.start()
        result: Any = None
        try:
            if not self.is_cancelled():
                result = self.fn(*self.args, **self.kwargs)
                if not self.is_cancelled():
                    self.signals.result.emit(result)
                else:
                    logger.debug("GenericWorker cancelled, discarding result")
        except (
            Exception
        ) as e:  # pylint: disable=broad-exception-caught  # Worker boundary
            if not self.is_cancelled():
                log_exception_safely(logger, "GenericWorker.run", e)
                error_msg = _worker_error_message(e, _("Unknown error"))
                self.signals.error.emit(error_msg)
        finally:
            timer.cancel()
            with contextlib.suppress(RuntimeError):
                self.signals.finished.emit(result)

    def _on_timeout(self) -> None:
        """Cancel the worker when the timeout elapses (safety net)."""
        logger.warning("GenericWorker timed out after %ss", self._timeout)
        self.cancel()


__all__ = [
    "GenericWorker",
]
