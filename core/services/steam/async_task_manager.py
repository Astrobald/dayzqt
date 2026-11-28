"""Async Task Manager Module.

This module provides a centralized way to track and cancel pending async tasks
when the application shuts down, preventing "Task was destroyed but it is pending"
warnings and ensuring clean resource cleanup.

Classes:
    AsyncTaskManager: Async task manager with automatic tracking and graceful shutdown.

Note:
    The manager supports both manual task creation and context manager-based
    automatic cleanup for resource management.

"""

import asyncio
from collections.abc import Coroutine
from typing import Any

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class AsyncTaskManager:
    """Async task manager with automatic tracking and graceful shutdown.

    Tracks asyncio tasks and ensures clean cancellation during application
    shutdown. Supports both manual task creation and context manager-based
    automatic cleanup.

    Attributes:
        _pending_tasks: Set of tracked asyncio tasks.
        _is_shutting_down: Flag indicating shutdown state.

    Usage:
        task_manager = AsyncTaskManager()

        # Track a task
        task = task_manager.create_task(some_coroutine())

        # On shutdown
        await task_manager.shutdown(timeout=5.0)

    """

    def __init__(self) -> None:
        """Initialize the task manager with empty task set."""
        self._pending_tasks: set[asyncio.Task[Any]] = set()
        self._is_shutting_down: bool = False

    def create_task(
        self, coro: Coroutine[Any, Any, Any], name: str | None = None
    ) -> asyncio.Task[Any]:
        """Create an asyncio task and track it for cleanup.

        Args:
            coro: The coroutine to execute.
            name: Optional name for the task.

        Returns:
            The created asyncio Task.

        Raises:
            RuntimeError: If the task manager is shutting down.

        """
        if self._is_shutting_down:
            raise RuntimeError("Cannot create task: TaskManager is shutting down")

        from core.utils.async_helpers import safe_create_task

        task = safe_create_task(coro)
        if task is None:
            raise RuntimeError("safe_create_task returned no task (no running loop)")
        if name is not None:
            task.set_name(name)
        self._pending_tasks.add(task)
        task.add_done_callback(self._remove_task)
        return task

    def _remove_task(self, task: asyncio.Task[Any]) -> None:
        """Remove a completed task from tracking."""
        self._pending_tasks.discard(task)

    async def shutdown(self, timeout: float = 5.0) -> None:
        """Gracefully shutdown all pending tasks.

        Args:
            timeout: Maximum time to wait for tasks to complete (seconds).

        Raises:
            asyncio.TimeoutError: If tasks don't complete within timeout.

        """
        if self._is_shutting_down:
            logger.warning("TaskManager shutdown already in progress")
            return

        self._is_shutting_down = True
        pending_count = len(self._pending_tasks)

        if not pending_count:
            logger.debug("No pending tasks to cancel")
            return

        logger.info(f"Shutting down {pending_count} pending task(s)...")

        # Cancel all pending tasks
        for task in self._pending_tasks:
            if not task.done():
                task.cancel()
                logger.debug(f"Cancelled task: {task.get_name()}")

        # Wait for tasks to complete or timeout
        if self._pending_tasks:
            try:
                await asyncio.wait_for(
                    asyncio.gather(*self._pending_tasks, return_exceptions=True),
                    timeout=timeout,
                )
                logger.info("All tasks completed or cancelled successfully")
            except TimeoutError:
                remaining = [t for t in self._pending_tasks if not t.done()]
                logger.warning(f"Timeout waiting for {len(remaining)} task(s)")
                # Force cleanup of remaining tasks
                for task in remaining:
                    logger.warning(f"Forcefully discarding task: {task.get_name()}")

        self._pending_tasks.clear()
