"""Lightweight asynchronous signal/slot system for thread-safe event handling."""

import asyncio
import inspect
import threading
from collections.abc import Callable
from typing import Any

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

# Fallback scheduler invoked when a coroutine-returning slot is emitted
# outside a running event loop. Registered by the services layer
# (AsyncRuntime) so this module never imports upward into services.
_background_scheduler: Callable[[Callable[[], Any]], None] | None = None

# Strong references to scheduled slot tasks so they are not garbage
# collected before completion.
_slot_tasks: set[asyncio.Task[Any]] = set()


def set_background_scheduler(
    scheduler: Callable[[Callable[[], Any]], None] | None,
) -> None:
    """Register the fallback scheduler for coroutine slots.

    Args:
        scheduler: Callable receiving a nullary factory returning a
            coroutine, or ``None`` to clear the registration.

    """
    global _background_scheduler
    _background_scheduler = scheduler


async def _run_slot_coro(coro: Any) -> None:
    """Await a slot coroutine, logging failures instead of losing them."""
    try:
        await coro
    except (
        Exception
    ) as e:  # pylint: disable=broad-exception-caught  # Slot boundary: isolate slot failures
        logger.error("AsyncSignal slot failed: %s", e, exc_info=True)


class AsyncSignal:
    """Asynchronous signal/slot system.

    Provides a lightweight signal/slot pattern for async event handling,
    built on BaseAsyncService for consistent async patterns.

    Coroutine-returning slots are scheduled on the running event loop when
    one exists (e.g. the AsyncRuntime sidecar loop), or submitted to the
    AsyncRuntime otherwise, so they are never silently dropped.

    Attributes:
        _slots: List of connected callback functions.
        _lock: Lock for thread-safe access to _slots.

    """

    def __init__(self) -> None:
        """Initialize the AsyncSignal."""
        super().__init__()
        self._slots: list[Callable[..., Any]] = []
        # Use threading.Lock for connect/disconnect (sync)
        # and asyncio.Lock for emit (async)
        self._lock = threading.Lock()

    def connect(self, slot: Callable[..., Any]) -> None:
        """Connect a slot to the signal (sync with threading lock)."""
        with self._lock:
            if slot not in self._slots:
                self._slots.append(slot)

    def disconnect(self, slot: Callable[..., Any]) -> None:
        """Disconnect a slot from the signal (sync with threading lock)."""
        with self._lock:
            if slot in self._slots:
                self._slots.remove(slot)

    def emit(self, *args: Any, **kwargs: Any) -> None:
        """Emit the signal to all connected slots (sync)."""
        with self._lock:
            slots_copy = list(self._slots)  # Copy for safe iteration

        for slot in slots_copy:
            try:
                result = slot(*args, **kwargs)
            except (
                Exception
            ) as e:  # pylint: disable=broad-exception-caught  # Slot boundary: isolate slot failures
                # Isolate faulty slots to prevent cascade failures, but keep
                # the failure visible for debugging.
                logger.warning("AsyncSignal slot %r failed: %s", slot, e, exc_info=True)
                continue
            if inspect.iscoroutine(result):
                self._schedule_slot_coro(result)

    @staticmethod
    def _schedule_slot_coro(coro: Any) -> None:
        """Schedule a slot coroutine on the best available event loop.

        Prefers the running loop of the emitting thread (covers emits from
        inside AsyncRuntime coroutines); otherwise submits to the shared
        AsyncRuntime sidecar so GUI-thread emits still reach async slots.
        """
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop is not None and loop.is_running():
            task = loop.create_task(_run_slot_coro(coro))
            _slot_tasks.add(task)
            task.add_done_callback(_slot_tasks.discard)
            return

        scheduler = _background_scheduler
        if scheduler is not None:
            try:
                scheduler(lambda: _run_slot_coro(coro))
                return
            except (
                Exception
            ) as e:  # pylint: disable=broad-exception-caught  # Slot boundary: isolate scheduler failures
                logger.debug("Background scheduler failed: %s", e)

        coro.close()
        logger.debug("No event loop available; async slot was not scheduled")

    emit_sync = emit

    def __call__(self, *args: Any, **kwargs: Any) -> None:
        """Alias for emit (sync)."""
        self.emit(*args, **kwargs)
