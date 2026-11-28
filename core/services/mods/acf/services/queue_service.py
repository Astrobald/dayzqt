"""ACF Queue Service Module.

This module provides a service for managing serialized ACF file operations.
It maintains a queue-based operation system to prevent concurrent ACF
writes, ensuring data integrity when multiple operations may be requested
simultaneously.

Classes:
    ACFQueueService: Service for managing serialized ACF file operations.

Note:
    The service uses a single worker thread processing operations sequentially
    with graceful shutdown support and error isolation.

"""

import sys
import threading
import time
from collections.abc import Callable
from queue import Empty, Queue
from typing import Any

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

# Type alias for operation tuple
ACFOperation = tuple[str, Callable[..., Any], tuple[Any, ...], dict[str, Any]]


class ACFQueueService:
    """Service for managing serialized ACF file operations.

    Maintains a queue-based operation system to prevent concurrent ACF
    writes, ensuring data integrity when multiple operations may be requested
    simultaneously. Uses a single worker thread with graceful shutdown and
    error isolation.

    Attributes:
        _operation_queue: Queue holding pending operations.
        _worker_thread: Background thread processing operations.
        _worker_active: Flag controlling worker loop.
        _lock: Thread lock for state synchronization.

    """

    def __init__(self, disable_threading: bool = False) -> None:
        """Initialize queue service.

        Args:
            disable_threading: If True, operations run synchronously without threads.
                              Useful for testing to avoid PyQt6 thread cleanup issues.

        """
        self._operation_queue: Queue[ACFOperation] = Queue()
        self._worker_thread: threading.Thread | None = None
        self._worker_active: bool = False
        self._lock = threading.Lock()
        self._shutdown_event = threading.Event()
        self._disable_threading: bool = disable_threading
        self._force_threading: bool = False  # For testing: override pytest detection

    def ensure_worker(self) -> None:
        """Ensure the worker thread for processing ACF operations is running.

        Creates and starts the worker thread if it's not already running.
        Thread-safe - can be called from any thread.
        Never starts worker in test environment (pytest detected) unless explicitly enabled.
        """
        # Auto-detect test environment - don't start worker in tests unless explicitly enabled
        import os

        is_test_env = "pytest" in sys.modules or os.getenv("PYTEST_CURRENT_TEST")
        if self._disable_threading or (is_test_env and not self._force_threading):
            logger.debug(
                "Threading disabled or test environment detected, skipping worker start"
            )
            return

        with self._lock:
            if not self._worker_active and (
                self._worker_thread is None or not self._worker_thread.is_alive()
            ):
                self._worker_active = True
                self._shutdown_event.clear()  # Reset shutdown event for restart
                self._worker_thread = threading.Thread(
                    target=self._worker_loop,
                    daemon=True,
                    name="ACF-Worker",
                )
                self._worker_thread.start()
                logger.debug("Started ACF worker thread for serialized operations")

    def stop_worker(self, timeout: float = 5.0) -> bool:
        """Stop the worker thread gracefully.

        Signals the worker to stop and waits for it to finish.
        Any pending operations in the queue will be processed before stopping.

        Args:
            timeout: Maximum time to wait for worker to stop (seconds)

        Returns:
            True if worker stopped cleanly, False if timeout occurred

        """
        with self._lock:
            if not self._worker_active:
                return True  # Already stopped

            self._worker_active = False
            self._shutdown_event.set()  # Signal shutdown

            if self._worker_thread is None:
                return True

            if not self._worker_thread.is_alive():
                return True

        # Wait outside the lock to allow worker to access state
        try:
            self._worker_thread.join(timeout=timeout)
            if self._worker_thread.is_alive():
                logger.warning(
                    "ACF worker thread did not stop within %s seconds", timeout
                )
                return False
            logger.debug("ACF worker thread stopped successfully")
            return True
        except RuntimeError as e:
            logger.error("Error stopping ACF worker thread: %s", e)
            return False

    def _worker_loop(self) -> None:
        """Run the main worker loop that processes ACF operations from the queue.

        Runs in background thread until stop_worker() is called.
        Handles errors gracefully - one failed operation doesn't stop processing.
        """
        logger.debug("ACF worker loop started")

        try:
            while True:
                try:
                    # Non-blocking get to avoid hanging during shutdown
                    operation = self._operation_queue.get(block=False)
                    operation_id, operation_func, args, kwargs = operation

                    logger.debug("Processing ACF operation: %s", operation_id)
                    try:
                        operation_func(*args, **kwargs)
                        logger.debug(
                            "ACF operation %s completed successfully", operation_id
                        )
                    except (
                        Exception
                    ) as e:  # pylint: disable=broad-exception-caught  # Worker boundary: any operation error must not kill the loop
                        logger.error("ACF operation %s failed: %s", operation_id, e)
                    finally:
                        # task_done() must run even when the operation raised,
                        # otherwise unfinished_tasks leaks and
                        # wait_for_completion() can never succeed.
                        self._operation_queue.task_done()

                except Empty:
                    # Queue drained: exit once stopped or shutting down.
                    # Pending operations are processed before the worker
                    # stops, as documented on stop_worker().
                    if self._shutdown_event.is_set() or not self._worker_active:
                        logger.debug("ACF worker received shutdown signal via event")
                        break
                    # Small sleep to avoid busy-waiting
                    import time

                    time.sleep(0.01)
                    continue
                except (RuntimeError, OSError) as e:
                    logger.error("ACF worker loop error: %s", e)
                    break
        finally:
            # Whether the loop ended by shutdown or by an unexpected crash,
            # the thread is gone: allow ensure_worker() to restart it.
            self._worker_active = False

        logger.debug("ACF worker loop stopped")

    def queue_operation(
        self,
        operation_id: str,
        operation_func: Callable[..., Any],
        *args: Any,
        **kwargs: Any,
    ) -> None:
        """Queue an ACF operation for serialized processing.

        Operations are processed sequentially by the worker thread,
        ensuring no concurrent ACF file modifications.

        Args:
            operation_id: Unique identifier for the operation (for logging)
            operation_func: The function to execute
            *args: Positional arguments for the function
            **kwargs: Keyword arguments for the function

        """
        if self._disable_threading:
            # Run synchronously when threading is disabled (testing mode)
            logger.debug("Running ACF operation synchronously: %s", operation_id)
            try:
                operation_func(*args, **kwargs)
                logger.debug("ACF operation %s completed successfully", operation_id)
            except (OSError, RuntimeError) as e:
                logger.error("ACF operation %s failed: %s", operation_id, e)
            return

        # Ensure worker is running before queuing
        self.ensure_worker()

        operation: ACFOperation = (operation_id, operation_func, args, kwargs)
        self._operation_queue.put(operation)
        logger.debug("Queued ACF operation: %s", operation_id)

    def is_running(self) -> bool:
        """Check if the worker thread is currently running.

        Returns:
            True if worker is active and thread is alive

        """
        with self._lock:
            return self._worker_active and (
                self._worker_thread is not None and self._worker_thread.is_alive()
            )

    def get_pending_count(self) -> int:
        """Get the number of pending operations in the queue.

        Returns:
            Approximate number of operations waiting to be processed

        """
        return self._operation_queue.qsize()

    def wait_for_completion(self, timeout: float | None = None) -> bool:
        """Wait for all queued operations to complete.

        Args:
            timeout: Maximum time to wait (None = wait forever)

        Returns:
            True if all operations completed, False if timeout

        """
        # Queue.join() has no timeout parameter: poll unfinished_tasks
        # against a deadline so a stalled worker cannot block forever.
        deadline = None if timeout is None else time.monotonic() + timeout
        try:
            while self._operation_queue.unfinished_tasks:
                if deadline is not None and time.monotonic() >= deadline:
                    return False
                time.sleep(0.01)
            return True
        except RuntimeError:
            # Queue might be in inconsistent state
            return False
