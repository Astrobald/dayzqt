"""Shared async retry helper with exponential backoff.

Provides ``retry_with_backoff`` for the common "try N times, sleep
delay * 2**attempt between attempts" pattern, so services do not each
reimplement the loop. Callers keep full control over which exceptions
are retryable and how failures are reported.
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

T = TypeVar("T")


async def retry_with_backoff[T](
    operation: Callable[[int], Awaitable[T]],
    *,
    max_attempts: int,
    base_delay: float = 1.0,
    retryable: tuple[type[BaseException], ...] = (Exception,),
    sleep: Callable[[float], Awaitable[None]] | None = None,
    on_retry: Callable[[int, BaseException, float], None] | None = None,
    delay_fn: Callable[[int, BaseException], float] | None = None,
) -> T:
    """Run ``operation`` with exponential backoff between attempts.

    Args:
        operation: Async callable invoked once per attempt; receives the
            0-based attempt index and must return the result or raise.
        max_attempts: Total number of attempts (including the first).
        base_delay: Base delay in seconds; attempt ``i`` waits
            ``base_delay * 2**i`` before the next try. Ignored when
            ``delay_fn`` is provided.
        retryable: Exception types that trigger a retry; any other
            exception propagates immediately.
        sleep: Awaitable used for the backoff delay (defaults to
            ``asyncio.sleep``, resolved at call time; injectable for
            cancellation-aware waits).
        on_retry: Optional callback invoked before each backoff sleep
            with ``(attempt_number, error, delay_seconds)`` where
            ``attempt_number`` is 1-based.
        delay_fn: Optional callable ``(attempt, error) -> seconds``
            replacing the default ``base_delay * 2**attempt`` computation,
            for policies needing per-error delays (Retry-After, jitter,
            zero-delay retries).

    Returns:
        The result of the first successful attempt.

    Raises:
        ValueError: If ``max_attempts`` is less than 1.
        The last retryable exception when all attempts fail, or the
        first non-retryable exception immediately.

    """
    if max_attempts < 1:
        raise ValueError(f"max_attempts must be >= 1, got {max_attempts}")
    last_error: BaseException | None = None
    for attempt in range(max_attempts):
        try:
            return await operation(attempt)
        except retryable as e:
            last_error = e
            if attempt < max_attempts - 1:
                delay = (
                    delay_fn(attempt, e)
                    if delay_fn is not None
                    else base_delay * (2**attempt)
                )
                if on_retry is not None:
                    on_retry(attempt + 1, e, delay)
                await (sleep or asyncio.sleep)(delay)

    assert last_error is not None  # loop always sets it before exhausting
    raise last_error
