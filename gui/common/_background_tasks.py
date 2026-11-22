"""Module-level registry of fire-and-forget asyncio tasks.

Used by GUI call sites that need to schedule a coroutine without awaiting
it (e.g. periodic log flushes, status updates) and need a strong reference
to keep the task alive until completion — otherwise the ``asyncio`` runtime
may garbage-collect a task whose ``create_task()`` return value is discarded
(silently cancelling the work in flight, see CPython issue 31465 / RUF006).

The pattern is the one recommended by the official ``asyncio`` documentation:
a module-level set, ``add_done_callback(discard)`` for automatic cleanup.
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any

background_tasks: set[asyncio.Task[Any]] = set()


def schedule_and_track(
    coro: Coroutine[Any, Any, Any],
    *,
    name: str,
) -> asyncio.Task[Any]:
    """Schedule ``coro`` on the running loop and keep a strong reference.

    Args:
        coro: Coroutine to schedule. Must be a true coroutine object (the
            result of calling an ``async def`` function), not an
            ``asyncio.Future`` or already-running task.
        name: Task name (visible in ``asyncio.all_tasks()`` and debug output).

    Returns:
        The created :class:`asyncio.Task`.

    """
    loop = asyncio.get_running_loop()
    task: asyncio.Task[Any] = loop.create_task(coro, name=name)
    background_tasks.add(task)
    task.add_done_callback(background_tasks.discard)
    return task


__all__ = ["background_tasks", "schedule_and_track"]
