"""Safe async task creation utilities.

Provides helper functions for creating asyncio tasks that handle
event loop changes and closure gracefully. Useful in Qt applications
where the event loop may change during modal dialog operations.

Execution model reminder:
- DayZQt uses a sidecar-thread async runtime, not qasync/Qt-loop fusion.
- These helpers are defensive utilities for that model; they do not
  imply that Qt code should await directly on the main loop.

Functions:
    safe_create_task: Safely create an asyncio task with error handling.
    close_aiohttp_session: Close an aiohttp session on its owning event loop.
    is_session_bound_loop_changed: Detect loop changes for aiohttp sessions.
    unwrap_future_result: Unwrap a concurrent future, distinguishing
        cancellation from failure.
    wait_on_loop_timer: Suspend until the loop timer fires, independently
        of ``asyncio.sleep``.
"""

import asyncio
from collections.abc import Coroutine
from concurrent.futures import Future
from typing import Any, TypeVar

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

T = TypeVar("T")


class FutureCancelledError(Exception):
    """Raised when a concurrent future completed as cancelled."""


def unwrap_future_result[T](future: Future[T]) -> T:
    """Return the result of a completed :class:`concurrent.futures.Future`.

    Centralizes the ``cancelled()``/``exception()``/``result()`` sequence
    used by ``add_done_callback`` handlers so cancellation is never
    mistaken for a task failure: ``Future.cancelled()`` must be checked
    before ``exception()``, which itself raises on cancelled futures.

    Args:
        future: A done ``concurrent.futures.Future``.

    Returns:
        The future's result.

    Raises:
        FutureCancelledError: If the future was cancelled.
        Exception: The task's own exception, re-raised unchanged.

    """
    if future.cancelled():
        raise FutureCancelledError("task was cancelled")
    exc = future.exception()
    if exc is not None:
        raise exc
    return future.result()


def safe_create_task(
    coro: Coroutine[Any, Any, Any],
    loop: asyncio.AbstractEventLoop | None = None,
    fallback_on_error: bool = True,
) -> asyncio.Task[Any] | None:
    """Safely create an asyncio task, handling event loop issues.

    This function wraps asyncio.create_task() with error handling for:
    - No running event loop
    - Event loop is closed
    - Event loop has changed (common with Qt modal dialogs)

    Args:
        coro: The coroutine to schedule as a task.
        loop: Optional event loop to use. If None, uses the running loop.
        fallback_on_error: If True, logs warning and returns None on error.
            If False, raises the exception.

    Returns:
        The created asyncio.Task, or None if creation failed and
        fallback_on_error is True.

    Raises:
        RuntimeError: If task creation fails and fallback_on_error is False.

    """
    try:
        if loop is None:
            # Use get_running_loop() for qasync compatibility
            # This ensures we always use the currently running loop
            loop = asyncio.get_running_loop()

        # For qasync compatibility: check if the loop is actually running
        # If not, we might need to wait for it to start
        if hasattr(loop, "is_running") and not loop.is_running():
            # Loop is set but not running yet (qasync scenario)
            # Try to create task anyway - qasync handles this
            pass

        task = loop.create_task(coro)
        return task

    except RuntimeError as e:
        # The coroutine will never run: close it so it does not leak with a
        # "coroutine was never awaited" warning.
        coro.close()
        error_msg = str(e)
        error_msg_lower = error_msg.lower()
        if "no running event loop" in error_msg_lower:
            logger.debug(
                f"No running event loop, task will be created when loop starts: {error_msg}"
            )
        elif "event loop is closed" in error_msg_lower:
            logger.debug(f"Event loop is closed, skipping task creation: {error_msg}")
        elif "not the running loop" in error_msg_lower:
            # qasync specific: loop exists but not running yet
            logger.debug(f"Loop not ready yet, task will be created later: {error_msg}")
        else:
            logger.debug(f"Failed to create task: {error_msg}")

        if not fallback_on_error:
            raise

        return None


async def wait_on_loop_timer(delay: float) -> None:
    """Suspend the current task until *delay* seconds have elapsed.

    The wakeup is scheduled through the running loop's timer wheel and a
    future rather than :func:`asyncio.sleep`. A ``while True`` loop built on
    :func:`asyncio.sleep` busy-spins forever when ``asyncio.sleep`` is
    replaced by a mock that returns without suspending; this helper keeps
    yielding to the loop regardless. Intended for periodic background
    tasks that must never starve the event loop.

    Args:
        delay: Seconds to wait before completing.

    Raises:
        asyncio.CancelledError: If the surrounding task is cancelled; the
            pending timer handle is released.

    """
    loop = asyncio.get_running_loop()
    done = loop.create_future()
    handle = loop.call_later(delay, done.set_result, None)
    try:
        await done
    finally:
        handle.cancel()


async def close_aiohttp_session(session: Any) -> None:
    """Close an aiohttp session on the event loop that owns it.

    A ClientSession is bound to the loop that created it. Awaiting its
    close() from a different running loop raises RuntimeError and leaves
    the connector's close-wait task pending on the owner loop. When the
    calling loop differs from the session loop, the close is forwarded
    to the owner loop with run_coroutine_threadsafe().

    Args:
        session: The aiohttp session to close, or None.

    Raises:
        TimeoutError: If the owner loop does not finish closing the
            session within 5 seconds.

    """
    if session is None or session.closed:
        return

    owner_loop = getattr(session, "_loop", None)
    current_loop = asyncio.get_running_loop()

    # Sessions without a bound loop (mocks, detached sessions) close
    # directly on the running loop.
    if owner_loop is current_loop or not isinstance(
        owner_loop, asyncio.AbstractEventLoop
    ):
        await session.close()
        return

    if owner_loop.is_closed():
        logger.debug("Session owner loop already closed; skipping session close")
        return

    try:
        close_future = asyncio.run_coroutine_threadsafe(session.close(), owner_loop)
    except RuntimeError:
        logger.debug("Owner loop rejected the session close", exc_info=True)
        return

    await asyncio.wait_for(asyncio.wrap_future(close_future), timeout=5.0)


def is_session_bound_loop_changed(bound_loop: Any, session: Any) -> tuple[bool, Any]:
    """Detect whether an aiohttp session is bound to a different loop.

    Args:
        bound_loop: The loop stored at session creation time.
        session: The aiohttp session to inspect.

    Returns:
        A tuple ``(changed, current_loop)`` where ``changed`` is ``True``
        when the current running loop differs from ``bound_loop``, or when
        ``bound_loop`` is closed. ``current_loop`` is the currently running
        loop, or ``None`` when there is none.

    """
    current_loop = asyncio.get_running_loop()
    if bound_loop is None or not isinstance(bound_loop, asyncio.AbstractEventLoop):
        return False, current_loop
    if bound_loop is not current_loop:
        return True, current_loop
    if bound_loop.is_closed():
        return True, current_loop
    return False, current_loop
