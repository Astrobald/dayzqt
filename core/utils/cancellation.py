"""Cancellation token utilities for async operations.

This module provides a thread-safe cancellation mechanism for async tasks,
compatible with both asyncio and threading patterns.

Classes:
    CancellationToken: Standard mechanism for task cancellation.

Functions:
    sleep_with_cancellation: Sleep while polling a cancellation token.
"""

import asyncio
import contextlib
import threading
from collections.abc import Callable, Coroutine
from typing import Any, TypeVar

T = TypeVar("T")


class CancellationToken:
    """Standard mechanism for task cancellation with child task propagation.

    Thread-safe and Asyncio-compatible.

    Child tasks created via create_task() are automatically cancelled
    when this token is cancelled, ensuring structured concurrency.
    """

    def __init__(self) -> None:
        """Initialize the CancellationToken."""
        self._is_cancelled = False
        self._is_soft_cancelled = False
        self._lock = threading.Lock()
        self._callbacks: list[Callable[[], Any]] = []
        # Event for async waiting
        self._async_event: asyncio.Event | None = None
        # Loop to ensure the event is created on the correct loop
        self._loop: asyncio.AbstractEventLoop | None = None
        # Track child tasks for cancellation propagation
        self._child_tasks: list[asyncio.Task[Any]] = []
        self._child_tasks_lock = threading.Lock()

    def cancel(self) -> None:
        """Request cancellation. Can be called from any thread.

        Also cancels all child tasks created via create_task().
        """
        with self._lock:
            if self._is_cancelled:
                return
            self._is_cancelled = True

        # Cancel all child tasks first. Task.cancel() is not
        # thread-safe: marshal it onto each task's own loop.
        self._cancel_all_child_tasks()

        # Trigger callbacks
        for callback in self._callbacks:
            with contextlib.suppress(RuntimeError, TypeError, ValueError):
                callback()

        # Set async event if initialized. The loop may already be closed
        # (e.g. cancellation during shutdown): a RuntimeError here must not
        # escape cancel(), which callers invoke unconditionally.
        if self._loop and self._async_event and not self._loop.is_closed():
            with contextlib.suppress(RuntimeError):
                self._loop.call_soon_threadsafe(self._async_event.set)

    def _cancel_all_child_tasks(self) -> None:
        """Cancel all registered child tasks."""
        with self._child_tasks_lock:
            for task in self._child_tasks:
                if not task.done():
                    task_loop = task.get_loop()
                    try:
                        task_loop.call_soon_threadsafe(task.cancel)
                    except RuntimeError:
                        # Loop already closed: no callbacks will run, cancel
                        # inline (same fallback as wrap_task).
                        task.cancel()
            # Clear the list (tasks are done or cancelled)
            self._child_tasks.clear()

    def request_soft_cancel(self) -> None:
        """Request graceful cancellation at the next cooperative checkpoint.

        Unlike ``cancel()``, child tasks and callbacks are untouched and
        the current operation finishes cleanly (e.g. the mod currently
        downloading completes and is validated) before callers stop.
        Can be called from any thread.
        """
        with self._lock:
            self._is_soft_cancelled = True

    @property
    def is_soft_cancelled(self) -> bool:
        """Checks if graceful cancellation has been requested."""
        with self._lock:
            return self._is_soft_cancelled

    @property
    def is_cancelled(self) -> bool:
        """Checks if cancellation has been requested."""
        with self._lock:
            return self._is_cancelled

    def create_task(self, coro: Coroutine[Any, Any, T]) -> asyncio.Task[T]:
        """Create an asyncio task that will be automatically cancelled when.

        this token is cancelled. Ensures structured concurrency.

        Args:
            coro: Coroutine to execute as a task.

        Returns:
            The created asyncio.Task.

        """
        from core.utils.async_helpers import safe_create_task

        task = safe_create_task(coro)
        if task is None:
            raise RuntimeError("safe_create_task returned no task (no running loop)")
        self.wrap_task(task)
        return task

    def wrap_task(self, task: asyncio.Task[T]) -> asyncio.Task[T]:
        """Register an existing task to be cancelled when this token is cancelled.

        Args:
            task: The asyncio.Task to track.

        Returns:
            The same task (for chaining).

        """
        with self._child_tasks_lock:
            if task not in self._child_tasks:
                self._child_tasks.append(task)
        # Ensure task is cancelled if token is already cancelled.
        # Task.cancel() is not thread-safe: cancel inline on the task's
        # own loop, marshal via call_soon_threadsafe from other threads
        # (same approach as _cancel_all_child_tasks).
        if self.is_cancelled and not task.done():
            task_loop = task.get_loop()
            try:
                running_loop = asyncio.get_running_loop()
            except RuntimeError:
                running_loop = None
            if running_loop is task_loop:
                task.cancel()
            else:
                try:
                    task_loop.call_soon_threadsafe(task.cancel)
                except RuntimeError:
                    # Loop already closed: no callbacks will run, cancel inline.
                    task.cancel()
        return task

    def raise_if_cancelled(self) -> None:
        """Raise asyncio.CancelledError if cancelled."""
        if self.is_cancelled:
            raise asyncio.CancelledError("Operation cancelled via CancellationToken")

    def register_callback(self, callback: Callable[[], Any]) -> None:
        """Register a callback to be called upon cancellation."""
        with self._lock:
            already_cancelled = self._is_cancelled
            if not already_cancelled:
                self._callbacks.append(callback)
        if already_cancelled:
            # Already cancelled, call immediately (outside the lock so the
            # callback may safely query the token).
            callback()

    async def wait(self) -> None:
        """Asynchronously waits until cancellation is requested.

        Useful for select/race operations.
        """
        if self.is_cancelled:
            return

        if self._async_event is None:
            self._loop = asyncio.get_running_loop()
            self._async_event = asyncio.Event()

        # Double check after initialization
        if self.is_cancelled:
            return

        await self._async_event.wait()


async def sleep_with_cancellation(
    seconds: float,
    cancellation_token: CancellationToken | None = None,
) -> bool:
    """Sleep for a given duration while polling a cancellation token.

    The token is checked every 100 ms so a cancellation request is honoured
    quickly instead of at the end of the full sleep.

    Args:
        seconds: Total duration of the sleep.  Values below or equal to zero
            return immediately.
        cancellation_token: Optional token polled during the sleep.

    Returns:
        True when the full duration elapsed, False when the token was
        cancelled.

    """
    if seconds <= 0:
        return True

    check_interval = 0.1
    elapsed = 0.0
    while elapsed < seconds:
        if cancellation_token and cancellation_token.is_cancelled:
            return False
        sleep_duration = min(check_interval, seconds - elapsed)
        await asyncio.sleep(sleep_duration)
        elapsed += sleep_duration

    if cancellation_token is None:
        return True
    return not cancellation_token.is_cancelled
