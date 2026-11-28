"""Progress tracking utilities.

Provides stepped and parallel progress tracking helpers.

Functions:
    create_stepped_progress: Create a stepped progress tracker.
    create_parallel_progress: Create a parallel task progress tracker.
"""

from collections.abc import Callable
from typing import Any


def create_stepped_progress(
    callback: Callable[[int], None] | None,
    total_steps: int,
    final_progress: int = 95,
    logger: Any = None,
) -> Callable[[], None]:
    """Quick creation of stepped progress tracker.

    Creates a function that tracks progress through a series of steps,
    calling the callback with the calculated progress percentage.

    Args:
        callback: Optional callback function receiving progress percentage.
        total_steps: Total number of steps to track.
        final_progress: Final progress percentage to reach (default 95).
        logger: Optional logger for logging (currently unused).

    Returns:
        Function that should be called for each completed step.

    """
    completed_steps = 0

    def step_completed() -> None:
        nonlocal completed_steps
        completed_steps += 1
        if callback and total_steps > 0:
            progress = int((completed_steps / total_steps) * final_progress)
            callback(progress)

    return step_completed


def create_parallel_progress(
    callback: Callable[[int], None] | None,
    total_tasks: int,
    final_progress: int = 95,
    logger: Any = None,
) -> Callable[[], None]:
    """Quick creation of parallel task progress tracker.

    Creates a function that tracks progress through parallel tasks,
    calling the callback with the calculated progress percentage.

    Args:
        callback: Optional callback function receiving progress percentage.
        total_tasks: Total number of parallel tasks to track.
        final_progress: Final progress percentage to reach (default 95).
        logger: Optional logger for logging (currently unused).

    Returns:
        Function that should be called for each completed task.

    """
    return create_stepped_progress(callback, total_tasks, final_progress, logger)
