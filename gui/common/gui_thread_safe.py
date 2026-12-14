"""GUI thread-safe decorators.

This module provides decorators that ensure GUI operations are executed in
the main GUI thread, preventing crashes when called from worker threads.

Decorators:
    gui_thread_safe: Ensures method execution in the GUI thread.
"""

from __future__ import annotations

import concurrent.futures
import contextlib
import threading
from collections.abc import Callable
from functools import wraps
from typing import Any, TypeVar, cast

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QApplication

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)
T = TypeVar("T")


def qobject_references(func: Callable[..., Any]) -> list[QObject]:
    """Collect the QObject instances a callable can reach.

    Covers bound methods (``__self__``), closure cells, and
    ``functools.partial`` targets/arguments — the usual shapes of deferred
    GUI callbacks.
    """
    refs: list[QObject] = []
    candidates: list[Any] = [func]
    partial_func = getattr(func, "func", None)
    if partial_func is not None:
        candidates.append(partial_func)
        candidates.extend(getattr(func, "args", ()))
    for candidate in candidates:
        if isinstance(candidate, QObject):
            refs.append(candidate)
            continue
        bound_self = getattr(candidate, "__self__", None)
        if isinstance(bound_self, QObject):
            refs.append(bound_self)
        for cell in getattr(candidate, "__closure__", None) or ():
            try:
                value = cell.cell_contents
            except ValueError:
                continue
            if isinstance(value, QObject):
                refs.append(value)
    return refs


class DeletedReceiverError(RuntimeError):
    """A deferred call's captured QObject was destroyed before it ran.

    Subclasses ``RuntimeError`` so existing ``except RuntimeError``
    handlers keep working, while callers that distinguish "receiver
    gone" from a genuine ``RuntimeError`` bug in the callable can
    catch this type specifically.
    """


def guard_deleted_qobjects[T](func: Callable[[], T]) -> Callable[[], T]:
    """Return a wrapper raising DeletedReceiverError if a captured QObject died.

    Deferred GUI calls (queued signals, timers) can fire after the widget
    they belong to was destroyed; invoking the callable then segfaults the
    process inside Qt delivery. The wrapper turns that into a catchable
    error instead.
    """
    refs = qobject_references(func)
    if not refs:
        return func

    @wraps(func)
    def _guarded() -> T:
        if any(sip.isdeleted(ref) for ref in refs):
            raise DeletedReceiverError(
                "QObject receiver was destroyed before the call ran"
            )
        return func()

    return _guarded


def single_shot(delay_ms: int, func: Callable[[], Any]) -> None:
    """Schedule ``func`` via ``QTimer.singleShot``, skipping dead receivers.

    The functor form of ``QTimer.singleShot`` has no context object in
    PyQt6, so the timer still fires after the widget the callback belongs
    to was destroyed — invoking it then raises ``RuntimeError`` (or worse,
    segfaults inside Qt delivery). The wrapper collected here skips the
    call when any QObject reachable from ``func`` is gone.
    """
    refs = qobject_references(func)
    if refs:
        original = func

        @wraps(original)
        def _guarded() -> Any:
            if any(sip.isdeleted(ref) for ref in refs):
                logger.debug("singleShot callback skipped: receiver was destroyed")
                return None
            return original()

        func = _guarded
    QTimer.singleShot(delay_ms, func)


class _GuiCallInvoker(QObject):
    """Delivers callables to the GUI thread through a queued signal.

    ``pyqtSignal`` emission is thread-safe: a signal emitted from a worker
    thread is queued automatically when the receiver lives on the GUI
    thread. This works from threads that have no Qt event loop of their
    own (AsyncRuntime, QThreadPool workers), unlike ``QTimer.singleShot``.
    """

    call_ready = pyqtSignal(object)

    def __init__(self) -> None:
        """Initialize the invoker and connect its delivery slot."""
        super().__init__()
        self.call_ready.connect(
            self._run_call,
            Qt.ConnectionType.QueuedConnection,  # type: ignore[call-arg]
        )

    def _run_call(self, payload: Any) -> None:
        """Execute the callable and settle its future (GUI thread)."""
        func, future = payload
        try:
            future.set_result(func())
        except Exception as e:  # pylint: disable=broad-exception-caught
            future.set_exception(e)


_invoker: _GuiCallInvoker | None = None
_invoker_lock = threading.Lock()


def get_invoker() -> _GuiCallInvoker:
    """Return the shared GUI-thread invoker, creating it on first use.

    The invoker may be created from a worker thread, so it is explicitly
    moved to the QApplication thread to guarantee queued delivery. An
    invoker created before the QApplication existed keeps worker thread
    affinity; it is then replaced (not moved — moving an object with
    pending queued signals is unsafe) so delivery stays queued.
    """
    global _invoker
    with _invoker_lock:
        app: QCoreApplication | None = QApplication.instance()
        if _invoker is None or (app is not None and _invoker.thread() != app.thread()):
            invoker = _GuiCallInvoker()
            if app is not None:
                invoker.moveToThread(app.thread())
                # Connections established before the move do not deliver
                # queued calls when the invoker was first created on a
                # worker thread (verified on PyQt6: deliveries silently
                # never fire). Reconnecting after the move restores it.
                with contextlib.suppress(TypeError, RuntimeError):
                    invoker.call_ready.disconnect(invoker._run_call)
                invoker.call_ready.connect(
                    invoker._run_call,
                    Qt.ConnectionType.QueuedConnection,  # type: ignore[call-arg]
                )
            _invoker = invoker
        return _invoker


def marshal_to_gui_thread(func: Callable[[], None]) -> None:
    """Schedule ``func`` on the GUI thread (fire-and-forget).

    Runs ``func`` inline when already on the GUI thread or when no
    QApplication exists; otherwise queues it through the shared invoker,
    matching Qt queued-signal delivery. Exceptions raised by ``func`` are
    logged rather than stored in a future.
    """
    try:
        app: QCoreApplication | None = QApplication.instance()
        if app is None:
            func()
            return

        from PyQt6.QtCore import QThread

        if QThread.currentThread() == app.thread():
            func()
            return
    except (AttributeError, RuntimeError, OSError, ValueError, TypeError) as e:
        logger.error("Error in marshal_to_gui_thread: %s", e)
        func()
        return

    future: concurrent.futures.Future[Any] = concurrent.futures.Future()
    future.add_done_callback(_log_future_exception)
    inv = get_invoker()
    inv.call_ready.emit((guard_deleted_qobjects(func), future))


def _log_future_exception(future: concurrent.futures.Future[Any]) -> None:
    """Log an exception captured by the GUI-thread invoker future."""
    if future.cancelled():
        return
    error = future.exception()
    if error is not None:
        logger.error("GUI-thread callback failed: %s", error)


def gui_thread_safe[T](method: Callable[..., T]) -> Callable[..., T]:
    """Ensure GUI operations execute in the main GUI thread.

    This decorator checks if the current thread is the GUI thread.
    If not, it queues the method execution to the GUI thread.

    Args:
        method: The method to make thread-safe

    Returns:
        Wrapped method that executes safely in GUI thread

    """

    @wraps(method)
    def wrapper(self: Any, *args: Any, **kwargs: Any) -> T:
        try:
            app: QCoreApplication | None = QApplication.instance()
            if not app:
                # No QApplication instance, execute directly
                return method(self, *args, **kwargs)

            # Check if already in GUI thread
            from PyQt6.QtCore import QThread

            in_gui_thread: bool = QThread.currentThread() == app.thread()
        except (AttributeError, RuntimeError, OSError, ValueError, TypeError) as e:
            logger.error(f"Error in gui_thread_safe decorator: {e}")
            # Fallback to direct execution
            return method(self, *args, **kwargs)

        if in_gui_thread:
            return method(self, *args, **kwargs)

        # Queue for execution in GUI thread through the shared invoker.
        future: concurrent.futures.Future[Any] = concurrent.futures.Future()
        get_invoker().call_ready.emit(
            (guard_deleted_qobjects(lambda: method(self, *args, **kwargs)), future)
        )
        return cast(T, future.result(timeout=10))

    return wrapper
