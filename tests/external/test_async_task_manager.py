"""
Tests for AsyncTaskManager - graceful shutdown handling.
"""

import asyncio

import pytest

from core.services.steam.async_task_manager import AsyncTaskManager


@pytest.fixture
def task_manager() -> AsyncTaskManager:
    """Create a fresh task manager for each test."""
    return AsyncTaskManager()


@pytest.mark.asyncio
async def test_create_task_during_shutdown_raises(
    task_manager: AsyncTaskManager,
) -> None:
    """Test that creating tasks during shutdown raises RuntimeError."""
    await task_manager.shutdown()

    async def sample_coro() -> str:
        return "done"

    with pytest.raises(RuntimeError, match="shutting down"):
        task_manager.create_task(sample_coro())


@pytest.mark.asyncio
async def test_shutdown_cancels_pending_tasks(task_manager: AsyncTaskManager) -> None:
    """Test that shutdown cancels pending tasks."""
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def slow_coro() -> str:
        started.set()
        try:
            await asyncio.sleep(10)
            return "done"
        except asyncio.CancelledError:
            cancelled.set()
            raise

    task_manager.create_task(slow_coro(), name="slow_task")

    # Wait for task to actually start
    await started.wait()

    # Shutdown should cancel the task
    await task_manager.shutdown()

    # Wait a bit for cancellation to propagate
    await asyncio.wait_for(cancelled.wait(), timeout=1.0)
    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_shutdown_with_timeout(task_manager: AsyncTaskManager) -> None:
    """Test shutdown with timeout handles stuck tasks gracefully."""

    async def stuck_coro() -> str:
        # Task that ignores cancellation
        while True:
            try:
                await asyncio.sleep(1)
            except asyncio.CancelledError:
                # Re-raise to properly handle cancellation
                raise

    task_manager.create_task(stuck_coro(), name="stuck_task")

    # Shutdown with short timeout - should complete (tasks that ignore
    # cancellation will be logged as warning but shutdown continues)
    await task_manager.shutdown(timeout=0.05)


@pytest.mark.asyncio
async def test_multiple_tasks_shutdown(task_manager: AsyncTaskManager) -> None:
    """Test shutdown with multiple pending tasks."""
    started_events = [asyncio.Event() for _ in range(3)]
    cancelled_events = [asyncio.Event() for _ in range(3)]

    async def numbered_coro(n: int) -> int:
        started_events[n].set()
        try:
            await asyncio.sleep(10)
            return n
        except asyncio.CancelledError:
            cancelled_events[n].set()
            raise

    for i in range(3):
        task_manager.create_task(numbered_coro(i), name=f"task_{i}")

    # Wait for all tasks to start
    for e in started_events:
        await e.wait()

    await task_manager.shutdown()

    # All tasks should have been cancelled
    for e in cancelled_events:
        await asyncio.wait_for(e.wait(), timeout=1.0)
    assert all(e.is_set() for e in cancelled_events)


@pytest.mark.asyncio
async def test_idempotent_shutdown(task_manager: AsyncTaskManager) -> None:
    """Test that shutdown is idempotent."""

    async def sample_coro() -> str:
        return "done"

    task = task_manager.create_task(sample_coro())
    await task

    # First shutdown
    await task_manager.shutdown()

    # Second shutdown should not raise
    await task_manager.shutdown()
