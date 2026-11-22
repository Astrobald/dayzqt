"""Tests for fire-and-forget background task registry."""

from __future__ import annotations

from asyncio import Task

import pytest

from gui.common._background_tasks import background_tasks, schedule_and_track


class TestScheduleAndTrack:
    """Tests for schedule_and_track."""

    @pytest.mark.asyncio
    async def test_task_is_created_and_returns_task(self) -> None:
        """schedule_and_track returns the created Task."""

        async def noop() -> None:
            pass

        task = schedule_and_track(noop(), name="test_task")
        assert isinstance(task, Task)
        assert task.get_name() == "test_task"
        await task

    @pytest.mark.asyncio
    async def test_task_is_tracked_in_background_tasks(self) -> None:
        """Scheduled task is added to the background_tasks set."""

        async def noop() -> None:
            pass

        background_tasks.clear()
        task = schedule_and_track(noop(), name="tracked_task")
        assert task in background_tasks
        await task

    @pytest.mark.asyncio
    async def test_task_removed_after_completion(self) -> None:
        """Task is removed from background_tasks after completion."""

        async def noop() -> None:
            pass

        background_tasks.clear()
        task = schedule_and_track(noop(), name="completing_task")
        await task
        assert task not in background_tasks

    @pytest.mark.asyncio
    async def test_task_executes_coroutine(self) -> None:
        """The scheduled coroutine actually runs to completion."""
        result: list[str] = []

        async def set_value() -> None:
            result.append("done")

        task = schedule_and_track(set_value(), name="exec_task")
        await task
        assert result == ["done"]
