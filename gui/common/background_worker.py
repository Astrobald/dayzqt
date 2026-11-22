"""Background Worker - Threading Support for UI Operations.

Provides QRunnable-based workers with Qt signals for non-blocking operations.
Includes signal management to prevent premature deletion and ensure
proper thread-safe communication between background tasks and UI.
"""

from __future__ import annotations

import contextlib
import inspect
import threading
from collections.abc import Callable, Generator
from typing import Any

from PyQt6.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal, pyqtSlot

from core.utils.safe_logging import get_safe_logger, log_exception_safely
from core.utils.signal_manager import SignalManager

logger = get_safe_logger(__name__)

__all__ = [
    "SignalManager",
    "TaskExecutor",
    "ThreadMonitor",
    "Worker",
    "WorkerSignals",
    "managed_worker",
]


@contextlib.contextmanager
def managed_worker(
    worker_id: str, signals: WorkerSignals
) -> Generator[WorkerSignals, None, None]:
    """Context manager that guarantees signal cleanup.

    Args:
        worker_id: Unique identifier for the worker.
        signals: WorkerSignals instance to manage.

    Yields:
        WorkerSignals: The signals instance for use in the worker.

    This ensures that signals are always registered and unregistered properly,
    even if an exception occurs during worker execution.
    """
    signal_manager = SignalManager()
    try:
        # Worker.__init__ already registered these signals; re-registering
        # would only duplicate the bookkeeping and the log line.
        if signal_manager.get_signals(worker_id) is not signals:
            signal_manager.register_signals(worker_id, signals)
        logger.debug(f"Managed worker started: {worker_id}")
        yield signals
    finally:
        with contextlib.suppress(RuntimeError, AttributeError):
            signals.finished.emit()
        signal_manager.unregister_signals(worker_id)
        logger.debug(f"Managed worker finished: {worker_id}")


class WorkerSignals(QObject):
    """Defines the signals available from a running worker thread.

    Supported signals are:
    - finished: No data
    - error: tuple (exctype, value, traceback.format_exc())
    - result: object data returned from processing
    - progress: int indicating % progress
    """

    finished = pyqtSignal()
    error = pyqtSignal(tuple)
    result = pyqtSignal(object)
    progress = pyqtSignal(int)


class Worker(QRunnable):
    """Worker thread.

    Inherits from QRunnable to handler worker thread setup, signals and wrap-up.
    :param callback: The function callback to run on this worker thread. Supplied args and
                     kwargs will be passed through to the runner.
    :type callback: function
    :param args: Arguments to pass to the callback function
    :param kwargs: Keywords to pass to the callback function
    """

    _counter = 0
    _counter_lock = threading.Lock()

    def __init__(self, fn: Callable[..., Any], *args: Any, **kwargs: Any):
        """Initialize the Worker."""
        super().__init__()
        # Store constructor arguments (re-used for processing)
        self.fn = fn
        self.args = args

        # Extract 'name' from kwargs for a descriptive worker name
        worker_name = kwargs.pop("name", None)
        if not worker_name:
            worker_name = (
                getattr(fn, "__name__", "unnamed_task").replace("_", " ").title()
            )

        self.kwargs = kwargs

        # Extract timeout (default 300s = 5 minutes)
        self._timeout = kwargs.pop("timeout", 300)

        # Cancellation support: a real, cooperative cancellation token.
        # Prefer a caller-provided event so external code can cancel the
        # worker; otherwise create our own. The timeout below acts as a
        # safety net and sets this same event.
        self._cancel_event = kwargs.pop(
            "cancel_event",
            kwargs.pop("cancellation_token", kwargs.pop("cancelled", None)),
        )
        if not isinstance(self._cancel_event, threading.Event):
            self._cancel_event = threading.Event()
        self._timeout_event = self._cancel_event

        # Generate a unique, readable ID for this worker
        with Worker._counter_lock:
            Worker._counter += 1
            instance_id = Worker._counter

        self._worker_id = f"{worker_name} (ID: {instance_id})"

        # Get the signal manager and create/register signals
        self._signal_manager = SignalManager()
        self.signals = WorkerSignals()
        if not self._signal_manager.register_signals(self._worker_id, self.signals):
            logger.warning(f"Worker limit reached, rejecting: {self._worker_id}")

        # Add the callback to our kwargs only if the target accepts it
        params = None
        accepts_progress = True
        accepts_cancel = True
        cancel_param: str | None = None
        try:
            params = inspect.signature(self.fn).parameters
            accepts_progress = "progress_callback" in params or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
            )
            if "cancel_event" in params:
                cancel_param = "cancel_event"
            elif "cancellation_token" in params:
                cancel_param = "cancellation_token"
            elif "cancelled" in params:
                cancel_param = "cancelled"
            elif any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
                cancel_param = "cancel_event"
            accepts_cancel = cancel_param is not None
        except (TypeError, ValueError):
            accepts_progress = True
            accepts_cancel = True
            cancel_param = "cancel_event"
        if accepts_progress and "progress_callback" not in self.kwargs:
            self.kwargs["progress_callback"] = self.signals.progress
        if accepts_cancel:
            target = cancel_param or "cancel_event"
            self.kwargs.setdefault(target, self._cancel_event)

    def _cancel(self) -> None:
        """Cancel the worker due to timeout (safety net)."""
        self.cancel()

    def cancel(self) -> None:
        """Request cancellation of the worker.

        Sets the cancellation event so cooperative workers can stop early.
        The timeout timer also calls this method. Blocking I/O cannot be
        forcibly aborted from Python; callers should check the event inside
        long-running loops.
        """
        self._cancel_event.set()
        logger.warning(f"Worker {self._worker_id} cancellation requested")

    def is_cancelled(self) -> bool:
        """Return True if cancellation has been requested."""
        return bool(self._cancel_event.is_set())

    @pyqtSlot()
    def run(self) -> None:
        """Initialise the runner function with passed args, kwargs."""
        # Check if shutdown was requested before starting
        if self._signal_manager.is_shutdown_requested():
            logger.debug(f"Worker {self._worker_id} cancelled before start")
            return

        # Use managed context for guaranteed cleanup
        with managed_worker(self._worker_id, self.signals):
            # Check for shutdown during execution
            if self._signal_manager.is_shutdown_requested():
                logger.debug(f"Worker {self._worker_id} cancelled during execution")
                return

            # Execute with timeout using threading.Timer (safety net).
            import threading

            timer = threading.Timer(self._timeout, self._cancel)
            timer.start()

            result: Any = None
            try:
                if self._signal_manager.is_shutdown_requested() or self.is_cancelled():
                    logger.debug(f"Worker {self._worker_id} cancelled before execution")
                    return

                result = self.fn(*self.args, **self.kwargs)

                # Do not emit a result if cancellation was requested while running.
                if self.is_cancelled():
                    logger.debug(
                        f"Worker {self._worker_id} cancelled, discarding result"
                    )
                    return
            except (
                Exception
            ) as e:  # pylint: disable=broad-exception-caught  # Worker boundary: any callback failure must reach the error signal
                # Don't emit errors if shutdown or cancellation was requested
                if (
                    not self._signal_manager.is_shutdown_requested()
                    and not self.is_cancelled()
                ):
                    log_exception_safely(logger, "Worker.run", e)
                    exctype = type(e)
                    import traceback as tb

                    tb_str = tb.format_exc()
                    with contextlib.suppress(RuntimeError):
                        self.signals.error.emit((exctype, e, tb_str))
            else:
                if not self.is_cancelled():
                    with contextlib.suppress(RuntimeError):
                        self.signals.result.emit(result)
            finally:
                timer.cancel()


class TaskExecutor:
    """Unified executor for async and blocking tasks."""

    @staticmethod
    def submit(
        fn: Callable[..., Any],
        *args: Any,
        is_network_io: bool = False,
        **kwargs: Any,
    ) -> Any:
        """Submit a task, routing to asyncio or QThreadPool."""
        if is_network_io:
            from core.services.async_runtime import async_runtime

            coro = fn(*args, **kwargs)
            try:
                return async_runtime.submit_coroutine(coro)
            except RuntimeError:
                # Runtime stopped before submission: close the coroutine
                # so it does not linger unawaited.
                close = getattr(coro, "close", None)
                if callable(close):
                    close()
                raise
        worker = Worker(fn, *args, **kwargs)
        _pool = QThreadPool.globalInstance()
        if _pool is not None:
            _pool.start(worker)
        return worker

    @staticmethod
    def submit_task(
        fn: Callable[..., Any],
        *args: Any,
        is_network_io: bool = False,
        **kwargs: Any,
    ) -> Any:
        """Alias for submit()."""
        return TaskExecutor.submit(fn, *args, is_network_io=is_network_io, **kwargs)


class ThreadMonitor(QObject):
    """Monitor active workers and display in UI."""

    worker_count_changed = pyqtSignal(int)

    def update(self) -> None:
        """Emit the current active worker count."""
        count = SignalManager().active_worker_count()
        self.worker_count_changed.emit(count)
