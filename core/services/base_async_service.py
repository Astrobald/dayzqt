"""Base Async Service Module.

This module provides a base class for async services with common patterns,
centralizing timeout management, retry logic, and sync-to-async conversion
to eliminate code duplication across the codebase.

Classes:
    BaseAsyncService: Base class providing common async patterns.

Note:
    The base class provides timeout management, automatic retry with
    exponential backoff, sync-to-async conversion helpers, and runtime
    submission for GUI compatibility.

"""

import asyncio
import threading
from collections.abc import Callable, Coroutine, Generator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from typing import Any, TypeVar

from core.services.network.async_udp_client import FATAL_NETWORK_ERRNOS
from core.utils.safe_logging import get_safe_logger

T = TypeVar("T")
logger = get_safe_logger(__name__)


class BaseAsyncService:
    """Base class providing common async patterns.

    Centralizes:
    - Timeout management with configurable defaults
    - Automatic retry logic with exponential backoff
    - Sync-to-async conversion helpers
    - Callback management for progress tracking

    Example:
        class MyAsyncService(BaseAsyncService):
            async def fetch_data(self, url: str) -> str:
                return await self.run_in_thread(self._sync_fetch, url)

            def _sync_fetch(self, url: str) -> str:
                # Synchronous operation
                return requests.get(url).text

    """

    def __init__(
        self,
        default_timeout: float = 30.0,
        max_retries: int = 3,
        retry_delay_base: float = 0.5,
        max_workers: int | None = None,
    ):
        """Initialize the base async service.

        Args:
            default_timeout: Default timeout in seconds for async operations.
            max_retries: Maximum number of retry attempts for failed operations.
            retry_delay_base: Base delay in seconds for exponential backoff.
            max_workers: Maximum number of thread pool workers.

        """
        self.default_timeout = default_timeout
        self.max_retries = max_retries
        self.retry_delay_base = retry_delay_base
        self._status_callback: Callable[[str], None] | None = None
        self._progress_callback: Callable[[str, int], None] | None = None
        self._thread_pool = ThreadPoolExecutor(
            max_workers=max_workers or (threading.active_count() * 2),
            thread_name_prefix="async_service",
        )
        self._thread_pool_lock = threading.Lock()

    def _set_callbacks(
        self,
        status: Callable[[str], None] | None = None,
        progress: Callable[[str, int], None] | None = None,
    ) -> None:
        """Set callbacks for the duration of the operation.

        Args:
            status: Optional status callback (message: str).
            progress: Optional progress callback (message: str, percent: int).

        """
        self._clear_callbacks()
        self._status_callback = status
        self._progress_callback = progress

    def _status(self, message: str) -> None:
        """Send status message if callback available.

        Args:
            message: Status message

        """
        if self._status_callback:
            self._status_callback(message)

    def _progress(self, message: str, percent: int) -> None:
        """Send progress update if callback available.

        Args:
            message: Progress message
            percent: Progress percentage (0-100)

        """
        if self._progress_callback:
            self._progress_callback(message, percent)

    def _clear_callbacks(self) -> None:
        """Clean up callbacks after the operation."""
        self._status_callback = None
        self._progress_callback = None

    @contextmanager
    def _with_lock(self, lock_name: str) -> Generator[None, None, None]:
        """Context manager to simplify lock management.

        Args:
            lock_name: Name of the lock attribute

        Yields:
            None

        """
        lock = getattr(self, lock_name)
        with lock:
            yield

    async def run_in_thread(
        self,
        func: Callable[..., T],
        *args: Any,
        executor: ThreadPoolExecutor | None = None,
        timeout: float | None = None,
        **kwargs: Any,
    ) -> T:
        """Run synchronous function in thread pool with limited concurrency.

        Uses a bounded ThreadPoolExecutor to prevent thread explosion.

        Args:
            func: Synchronous function to execute.
            *args: Positional arguments for the function.
            executor: Optional custom executor (uses self._thread_pool if None).
            timeout: Optional timeout in seconds.
            **kwargs: Keyword arguments for the function.

        Returns:
            Result of the function execution.

        Raises:
            Exception: If the function execution fails.
            asyncio.TimeoutError: If execution exceeds timeout.

        """
        future: Future[T] | None = None
        try:
            target_executor = executor or self._thread_pool

            with self._thread_pool_lock:
                future = target_executor.submit(func, *args, **kwargs)

            # wrap_future awaits the concurrent future directly on this loop;
            # run_in_executor(None, future.result) would needlessly hop
            # through the default executor as well.
            wrapped = asyncio.wrap_future(future)
            if timeout is not None:
                return await asyncio.wait_for(wrapped, timeout=timeout)
            return await wrapped
        except TimeoutError:
            if future is not None and not future.done():
                future.cancel()
                future.add_done_callback(lambda f: f.exception())
            logger.error(
                "Thread execution timed out for %s after %ss", func.__name__, timeout
            )
            raise
        except (OSError, RuntimeError, ValueError) as e:
            logger.error("Thread execution failed for %s: %s", func.__name__, e)
            raise

    async def run_with_timeout(
        self,
        coro: Coroutine[Any, Any, T],
        timeout: float | None = None,
        quiet: bool = False,
    ) -> T:
        """Execute coroutine with configurable timeout.

        Args:
            coro: Coroutine to execute.
            timeout: Timeout in seconds (uses default_timeout if None).
            quiet: When True, suppress timeout logging (batch callers emit
                their own aggregate log instead).

        Returns:
            Result of the coroutine execution.

        Raises:
            asyncio.TimeoutError: If execution exceeds timeout.
            asyncio.CancelledError: If the operation is cancelled.

        """
        effective_timeout = timeout if timeout is not None else self.default_timeout
        try:
            result = await asyncio.wait_for(coro, timeout=effective_timeout)
            return result
        except asyncio.CancelledError:
            logger.info("Operation cancelled in run_with_timeout")
            raise
        except TimeoutError:
            if not quiet:
                logger.warning("Operation timed out after %ss", effective_timeout)
            raise
        finally:
            self._clear_callbacks()

    async def run_with_retry(
        self,
        coro_factory: Callable[[], Coroutine[Any, Any, T]],
        timeout: float | None = None,
        max_retries: int | None = None,
        jitter: bool = True,
        quiet: bool = False,
    ) -> T:
        """Execute coroutine with automatic retry on failure.

        Uses exponential backoff for retry delays with optional random jitter.

        Args:
            coro_factory: Callable that creates a new coroutine for each attempt.
            timeout: Timeout in seconds for each attempt (uses default_timeout if None).
            max_retries: Maximum retry attempts (uses self.max_retries if None).
            jitter: Whether to add random jitter to delay (prevents thundering herd).
            quiet: When True, suppress per-attempt failure logging (batch callers
                emit their own aggregate log instead).

        Returns:
            Result of the successful coroutine execution.

        Raises:
            Exception: Last error if all retries fail.

        """
        import random

        retries = max_retries if max_retries is not None else self.max_retries
        last_error: Exception | None = None
        # run_with_timeout clears the service callbacks in its finally block;
        # snapshot them so every retry attempt keeps reporting progress.
        status_cb = self._status_callback
        progress_cb = self._progress_callback

        try:
            for attempt in range(retries + 1):
                try:
                    result = await self.run_with_timeout(
                        coro_factory(), timeout, quiet=quiet
                    )
                except TimeoutError as e:
                    last_error = e
                    if attempt < retries:
                        base_delay = self.retry_delay_base * (attempt + 1)
                        if jitter:
                            jitter_amount = base_delay * 0.1
                            delay = base_delay + random.uniform(
                                -jitter_amount, jitter_amount
                            )
                        else:
                            delay = base_delay
                        if not quiet:
                            logger.warning(
                                "Timeout on attempt %d/%d, retrying in %.1fs...",
                                attempt + 1,
                                retries + 1,
                                delay,
                            )
                        await asyncio.sleep(delay)
                except asyncio.CancelledError:
                    logger.info("Operation cancelled")
                    raise
                except (OSError, RuntimeError, ValueError) as e:
                    if isinstance(e, OSError) and e.errno in FATAL_NETWORK_ERRNOS:
                        # No network route: retrying cannot succeed, fail fast.
                        raise
                    last_error = e
                    if attempt < retries:
                        base_delay = self.retry_delay_base * (attempt + 1)
                        if jitter:
                            jitter_amount = base_delay * 0.1
                            delay = base_delay + random.uniform(
                                -jitter_amount, jitter_amount
                            )
                        else:
                            delay = base_delay
                        if not quiet:
                            logger.warning(
                                "Error on attempt %d/%d: %s, retrying in %.1fs...",
                                attempt + 1,
                                retries + 1,
                                e,
                                delay,
                            )
                        await asyncio.sleep(delay)
                else:
                    return result
                finally:
                    self._status_callback = status_cb
                    self._progress_callback = progress_cb

            if not quiet:
                logger.error("All %d attempts failed", retries + 1)
            if last_error is not None:
                raise last_error
            raise RuntimeError("All attempts failed but no error was captured")
        finally:
            self._clear_callbacks()

    async def close(self) -> None:
        """Close resources (thread pool)."""
        self._thread_pool.shutdown(wait=True)
        logger.debug("BaseAsyncService thread pool closed")
