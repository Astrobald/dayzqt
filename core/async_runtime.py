"""Async Runtime Module.

This module provides async runtime management for executing async tasks in
a Qt application context. It implements the Sidecar pattern to isolate
asynchronous operations from existing synchronous code.

Execution model:
- `AsyncRuntime` owns a dedicated event loop running in a worker thread.
- Qt/signal code submits coroutines to that sidecar loop.
- There is no qasync/Qt-event-loop fusion here; the Qt main loop and the
  async loop run in parallel, coordinated through thread-safe submission.

Classes:
    AsyncRuntime: Manages an asynchronous event loop in a separate thread.

Note:
    The AsyncRuntime uses a singleton pattern to prevent multiple event loops.
    It provides task submission and metrics tracking.

"""

import asyncio
import contextlib
import threading
import time
from collections.abc import Callable, Coroutine
from concurrent.futures import Future
from typing import Any, Optional, TypeVar

from core.interfaces.infrastructure_interfaces import IAsyncRuntime
from core.utils.async_signals import set_background_scheduler
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

T = TypeVar("T")


async def _gather_all(tasks: list[asyncio.Task[Any]]) -> None:
    """Await every task, swallowing individual failures."""
    await asyncio.gather(*tasks, return_exceptions=True)


class AsyncRuntime(IAsyncRuntime):
    """Manages an asynchronous event loop in a separate thread.

    This service implements the Sidecar pattern to isolate asynchronous operations
    from existing synchronous code, allowing for a gradual transition.
    """

    _instance: Optional["AsyncRuntime"] = None
    _lock = threading.Lock()
    _initialized: bool = False

    def __new__(cls) -> "AsyncRuntime":
        """Singleton pattern to prevent multiple event loops."""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._initialized = False
        return cls._instance

    def __init__(self) -> None:
        """Initialize the AsyncRuntime."""
        if self._initialized:
            return

        self._initialized = True
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._shutdown_event = threading.Event()
        self._pending_tasks: set[asyncio.Task[Any]] = set()
        # Guards _pending_tasks: mutated on the loop thread but also
        # snapshotted from caller threads in stop()/drain_pending().
        self._tasks_lock = threading.Lock()
        self._task_semaphore: asyncio.Semaphore | None = None
        self._max_concurrent_tasks = 1000
        self._metrics: dict[str, int | float] = {
            "active_tasks": 0,
            "completed_tasks": 0,
            "failed_tasks": 0,
            "total_execution_time": 0.0,
        }
        self._metrics_lock = threading.Lock()

        logger.info("AsyncRuntime initialized (singleton)")

    def start(self) -> None:
        """Start the event loop in a separate thread.

        Safe to call multiple times - will only start if not already running.
        """
        with type(self)._lock:
            if (self._loop is not None and not self._loop.is_closed()) or (
                self._thread is not None and self._thread.is_alive()
            ):
                return

            self._shutdown_event.clear()
            self._thread = threading.Thread(target=self._run_event_loop, daemon=True)
            self._thread.start()

        # Wait for the loop to be ready with timeout; a stale closed loop
        # may still be registered (previous loop crashed).
        timeout_seconds = 5.0
        start_wait = time.time()
        while self._loop is None or self._loop.is_closed():
            if time.time() - start_wait > timeout_seconds:
                logger.error("AsyncRuntime failed to start event loop within timeout")
                raise RuntimeError("AsyncRuntime event loop startup timeout")
            time.sleep(0.01)

        logger.info("AsyncRuntime event loop started in background thread")

    def stop(self) -> None:
        """Gracefully stops the event loop."""
        if self._loop is None or self._loop.is_closed():
            return

        logger.info("Shutting down AsyncRuntime...")

        if self._loop:
            # Flush queued submissions so tasks scheduled just before shutdown
            # are visible to the cancellation pass below.
            self._flush_submissions(1.0)
            with self._tasks_lock:
                pending_count = len([t for t in self._pending_tasks if not t.done()])
            logger.debug(f"Cancelling {pending_count} pending tasks")

            with self._tasks_lock:
                tasks_snapshot = list(self._pending_tasks)
            for task in tasks_snapshot:
                if not task.done():
                    try:
                        self._loop.call_soon_threadsafe(task.cancel)
                    except RuntimeError:
                        # Loop closed concurrently; nothing left to cancel on.
                        logger.debug("Loop closed while cancelling pending tasks")

            if tasks_snapshot:
                try:

                    async def wait_for_tasks() -> None:
                        with self._tasks_lock:
                            tasks = list(self._pending_tasks)
                        await asyncio.gather(*tasks, return_exceptions=True)

                    future = asyncio.run_coroutine_threadsafe(
                        wait_for_tasks(), self._loop
                    )
                    future.result(timeout=2.0)
                except TimeoutError:
                    logger.warning(
                        "Timeout waiting for tasks to cancel during shutdown, "
                        "some tasks may not have completed gracefully"
                    )
                except (OSError, RuntimeError, ValueError, TypeError) as e:
                    logger.error(f"Error while waiting for tasks cancellation: {e}")

            logger.debug("Stopping event loop...")
            if not self._loop.is_closed():
                try:
                    self._loop.call_soon_threadsafe(self._loop.stop)
                except RuntimeError:
                    logger.debug("Loop already closed while stopping it")

        self._shutdown_event.set()

        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5.0)
            if self._thread.is_alive():
                # Keep _loop/_thread pointing at the still-running loop:
                # resetting them here would let a restart spawn a second
                # loop thread while this one still owns the attributes
                # (its finally would then close the *new* loop).
                logger.warning(
                    "Event loop thread did not stop within 5s; keeping "
                    "the running loop registered instead of resetting"
                )
                return

        self._loop = None
        self._thread = None
        with self._tasks_lock:
            self._pending_tasks.clear()
        self._task_semaphore = None
        self._shutdown_event.clear()
        with self._metrics_lock:
            self._metrics["active_tasks"] = 0
            self._metrics["completed_tasks"] = 0
            self._metrics["failed_tasks"] = 0
            self._metrics["total_execution_time"] = 0.0

        logger.info("AsyncRuntime stopped and reset (ready for restart)")

    def _flush_submissions(self, timeout: float) -> bool:
        """Wait until queued ``_run_coroutine`` callbacks have run.

        ``submit_coroutine`` only schedules task creation via
        ``call_soon_threadsafe``; until the loop runs that callback the task
        is absent from ``_pending_tasks``. A marker scheduled afterwards can
        only run once every earlier submission has been turned into a task
        (FIFO ordering), so snapshots taken after this returns are complete.

        Args:
            timeout: Maximum seconds to wait for the marker.

        Returns:
            True if the marker ran, False on timeout or closed loop.

        """
        if self._loop is None or self._loop.is_closed():
            return False
        marker = threading.Event()
        try:
            self._loop.call_soon_threadsafe(marker.set)
        except RuntimeError:
            return False
        return marker.wait(timeout=timeout)

    def drain_pending(self, timeout: float = 2.0) -> int:
        """Cancel pending tasks while keeping the event loop alive.

        Unlike `stop()`, the loop keeps running, so the singleton stays usable
        for subsequent callers. Intended for cleanup between operations that
        must not leave coroutines pending.

        Args:
            timeout: Maximum seconds to wait for the cancellations to settle.

        Returns:
            Number of tasks that were still pending and got cancelled.

        """
        if self._loop is None or self._loop.is_closed():
            return 0

        deadline = time.monotonic() + timeout
        drained = 0
        while True:
            # Flush queued submissions first: a coroutine submitted just
            # before this call has no task in _pending_tasks yet, and missing
            # it would let it start after the caller's teardown.
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not self._flush_submissions(remaining):
                break

            with self._tasks_lock:
                pending = [task for task in self._pending_tasks if not task.done()]
            if not pending:
                break
            drained += len(pending)

            for task in pending:
                try:
                    self._loop.call_soon_threadsafe(task.cancel)
                except RuntimeError:
                    # Loop closed concurrently; nothing left to cancel on.
                    logger.debug("Loop closed while cancelling pending tasks")

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                future = asyncio.run_coroutine_threadsafe(
                    _gather_all(pending), self._loop
                )
                future.result(timeout=remaining)
            except TimeoutError:
                logger.warning(
                    "Timeout waiting for tasks to cancel, some may still be running"
                )
                break
            except (OSError, RuntimeError, ValueError) as e:
                logger.error(f"Error while draining pending tasks: {e}")
                break
            # Done callbacks may have submitted follow-up tasks; loop again
            # so the snapshot above stays complete within the time budget.

        # Drop finished tasks but keep unfinished ones tracked so stop() can
        # still cancel them during session teardown.
        with self._tasks_lock:
            for task in list(self._pending_tasks):
                if task.done():
                    self._pending_tasks.discard(task)
        return drained

    def _run_event_loop(self) -> None:
        """Run the event loop in the separate thread."""
        # Keep the loop in a local: this thread's finally block must drain
        # and close *its own* loop even if a restart has since replaced
        # ``self._loop`` with a new one.
        loop: asyncio.AbstractEventLoop | None = None
        try:
            try:
                existing_loop = asyncio.get_running_loop()
                logger.warning(
                    f"\u26a0\ufe0f  Event loop already exists in thread {threading.current_thread().name}"
                )
                loop = existing_loop
            except RuntimeError:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                logger.debug(
                    f"\u2705 Created new event loop {id(loop)} in thread {threading.current_thread().name}"
                )

            self._loop = loop
            self._task_semaphore = asyncio.Semaphore(self._max_concurrent_tasks)
            logger.debug(f"\u2705 Created semaphore attached to loop {id(loop)}")

            logger.debug("Event loop running in background thread")
            loop.run_forever()

        except (OSError, RuntimeError) as e:
            logger.critical(f"CRITICAL: Event loop crash: {e}", exc_info=True)
        finally:
            if loop is not None and not loop.is_closed():
                self._drain_loop_tasks(loop)
                loop.close()
            logger.debug("Event loop closed")

    def _drain_loop_tasks(self, loop: asyncio.AbstractEventLoop | None = None) -> None:
        """Cancel and await leftover tasks before the loop is closed.

        ``stop()`` already cancels tracked tasks, but tasks created inside
        coroutines or still finishing their cancellation are untracked.
        Closing the loop with pending tasks triggers "Task was destroyed
        but it is pending" warnings, so give them a bounded grace period.
        """
        if loop is None:
            loop = self._loop
        if loop is None or loop.is_closed():
            return

        async def _cancel_and_gather() -> None:
            current = asyncio.current_task()
            pending = [
                task
                for task in asyncio.all_tasks()
                if task is not current and not task.done()
            ]
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)

        try:
            loop.run_until_complete(asyncio.wait_for(_cancel_and_gather(), timeout=2.0))
        except (TimeoutError, RuntimeError, OSError) as e:
            logger.debug(f"Leftover tasks not fully drained before close: {e}")

    def is_running(self) -> bool:
        """Check if the event loop is active."""
        return (
            self._loop is not None
            and not self._loop.is_closed()
            and self._thread is not None
            and self._thread.is_alive()
        )

    def submit_coroutine(
        self,
        coro_or_factory: Coroutine[Any, Any, T] | Callable[[], Coroutine[Any, Any, T]],
    ) -> Future[T]:
        """Submit a coroutine to the event loop.

        Args:
            coro_or_factory: Coroutine or nullary callable returning a coroutine.
                When a callable is provided, the coroutine is created inside the
                runtime loop to avoid 'loop is not the running loop' errors.

        Returns:
            A Future to track the execution.

        """

        def _close_never_adopted() -> None:
            # A coroutine passed as an object is never adopted when the
            # submission is refused below; close it here instead of
            # leaking it until garbage collection. Callable factories
            # have no close() and are unaffected (not yet invoked).
            close = getattr(coro_or_factory, "close", None)
            if callable(close):
                close()

        if not self.is_running():
            _close_never_adopted()
            raise RuntimeError("AsyncRuntime not started")

        future: Future[T] = Future()

        # Capture the loop now: ``self._loop`` may be nulled by a concurrent
        # stop() before the queued callback runs, and the returned future
        # must resolve (with an exception) instead of hanging forever.
        loop = self._loop
        if loop is None:
            _close_never_adopted()
            future.set_exception(RuntimeError("Event loop not available"))
            return future

        def _run_coroutine() -> None:

            async def _safe_wrapper() -> None:
                with self._metrics_lock:
                    self._metrics["active_tasks"] += 1
                start_time = time.perf_counter()
                try:
                    if self._task_semaphore is None:
                        logger.warning("Semaphore not initialized, creating it now")
                        self._task_semaphore = asyncio.Semaphore(
                            self._max_concurrent_tasks
                        )

                    async with self._task_semaphore:
                        try:
                            coro = (
                                coro_or_factory()
                                if callable(coro_or_factory)
                                else coro_or_factory
                            )
                            result = await coro
                            future.set_result(result)
                            with self._metrics_lock:
                                self._metrics["completed_tasks"] += 1
                        except (
                            AttributeError,
                            RuntimeError,
                            OSError,
                            ValueError,
                            TypeError,
                        ) as e:
                            future.set_exception(e)
                            with self._metrics_lock:
                                self._metrics["failed_tasks"] += 1
                            logger.error(
                                f"Task failed with exception: {e}", exc_info=True
                            )
                        except (
                            Exception
                        ) as e:  # pylint: disable=broad-exception-caught  # Catch-all for task executor — logs with exc_info
                            future.set_exception(e)
                            with self._metrics_lock:
                                self._metrics["failed_tasks"] += 1
                            logger.error(
                                f"Task failed with unexpected exception: {e}",
                                exc_info=True,
                            )
                finally:
                    execution_time = time.perf_counter() - start_time
                    with self._metrics_lock:
                        self._metrics["total_execution_time"] += execution_time
                        self._metrics["active_tasks"] -= 1
                    # CancelledError is a BaseException: it bypasses the
                    # except clauses above. Resolve the caller-facing future
                    # here or result() would wait forever. cancel() is a
                    # no-op when the future already completed.
                    future.cancel()

            wrapper_coro = _safe_wrapper()
            try:
                task = loop.create_task(wrapper_coro)
            except Exception as e:  # pylint: disable=broad-exception-caught
                # Scheduling failed (e.g. loop stopped): resolve the caller
                # future instead of leaving it pending forever. Neither the
                # wrapper nor a passed coroutine object was adopted.
                wrapper_coro.close()
                _close_never_adopted()
                if not future.done():
                    future.set_exception(e)
                return
            with self._tasks_lock:
                self._pending_tasks.add(task)

            def _cancel_future(_task: asyncio.Task[Any]) -> None:
                # A task cancelled before its first step never enters the
                # wrapper's try/finally; resolve the caller future here.
                if not future.done():
                    future.cancel()

            task.add_done_callback(_cancel_future)
            task.add_done_callback(self._discard_pending_task)

        try:
            loop.call_soon_threadsafe(_run_coroutine)
        except RuntimeError as e:
            # The callback was never enqueued (loop closing concurrently):
            # the coroutine was never adopted, close it like the other
            # refusal paths above instead of leaking it until GC.
            _close_never_adopted()
            if not future.done():
                future.set_exception(e)
        return future

    def _discard_pending_task(self, task: asyncio.Task[Any]) -> None:
        """Remove a finished task from tracking (thread-safe)."""
        with self._tasks_lock:
            self._pending_tasks.discard(task)

    def submit_fire_and_forget(
        self,
        coro_or_factory: (
            Coroutine[Any, Any, Any] | Callable[[], Coroutine[Any, Any, Any]]
        ),
        error_signal: Any | None = None,
    ) -> None:
        """Submit a coroutine without returning its result.

        The returned future is observed internally: any exception is logged
        and, when provided, emitted through ``error_signal``.

        Args:
            coro_or_factory: Coroutine or nullary callable returning a
                coroutine.
            error_signal: Optional Qt signal with a ``str`` argument to
                emit when the task fails.

        """
        future = self.submit_coroutine(coro_or_factory)

        def _on_done(task: Future[Any]) -> None:
            if task.cancelled():
                return
            exc = task.exception()
            if exc is None or isinstance(exc, asyncio.CancelledError):
                return
            logger.error("Fire-and-forget task failed: %s", exc, exc_info=True)
            if error_signal is not None:
                with contextlib.suppress(
                    AttributeError, RuntimeError, OSError, ValueError, TypeError
                ):
                    error_signal.emit(str(exc))

        future.add_done_callback(_on_done)


# Lazy singleton initialization
_async_runtime_instance: AsyncRuntime | None = None


def _get_async_runtime() -> AsyncRuntime:
    """Return the shared AsyncRuntime, creating it on first use."""
    global _async_runtime_instance
    if _async_runtime_instance is None:
        _async_runtime_instance = AsyncRuntime()
    return _async_runtime_instance


def __getattr__(name: str) -> Any:
    """Lazy initialization of the async_runtime singleton.

    Defers AsyncRuntime instantiation until first access, avoiding issues
    in test environments where the event loop may not be available at
    module import time.
    """
    if name == "async_runtime":
        return _get_async_runtime()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _schedule_on_async_runtime(
    factory: Callable[[], Coroutine[Any, Any, Any]],
) -> None:
    """Submit ``factory`` to the shared AsyncRuntime.

    Registered with ``core.utils.async_signals`` so coroutine-returning
    signal slots emitted outside a running loop still execute.
    """
    _get_async_runtime().submit_fire_and_forget(factory)


set_background_scheduler(_schedule_on_async_runtime)
