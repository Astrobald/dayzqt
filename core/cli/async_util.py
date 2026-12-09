"""Helpers to run coroutines from the synchronous CLI.

Submits the coroutine to the core :class:`AsyncRuntime` sidecar loop and
blocks the calling thread until it completes.

"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from typing import Any, cast

from core.async_runtime import async_runtime


def run[T](coro_factory: Callable[[], Coroutine[Any, Any, T]]) -> T:
    """Run a coroutine to completion and return its result.

    Args:
        coro_factory: Nullary callable creating the coroutine inside the
            runtime loop.

    Returns:
        The coroutine result.

    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        pass
    else:
        # Blocking on a future that only this loop can complete would
        # deadlock permanently; fail fast instead.
        raise RuntimeError(
            "run_async() cannot be called from an event loop thread; "
            "await the coroutine instead"
        )
    if not async_runtime.is_running():
        async_runtime.start()
    future = async_runtime.submit_coroutine(coro_factory)
    return cast(T, future.result())
