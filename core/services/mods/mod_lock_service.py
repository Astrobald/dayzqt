"""Mod lock service module for preventing conflicts in mod operations.

This module provides a lock service for mod operations to prevent conflicts
between simultaneous mod operations across the application. It manages
operation locks. Automatic timeout recovery is only available on
``acquire_operation_lock_with_timeout()``.

Classes:
    ModLockService: Lock service for mod operations.

Note:
    This service uses thread-safe locks and tracks operation start times.
    Stuck-operation recovery must be requested explicitly via the timed
    acquire method; ``acquire_operation_lock()`` does not recover on its own.

"""

from __future__ import annotations

import threading
import time
from typing import Any

from core.interfaces.mod_interfaces import IModLockService
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class ModLockService(IModLockService):
    """Lock service for mod operations.

    Manages locks to prevent conflicts between simultaneous mod operations
    across the application. Provides automatic timeout recovery for stuck
    operations and detailed lock status tracking.

    Args:
        None (singleton-style service with no constructor arguments)

    """

    def __init__(self) -> None:
        """Initialize the mod lock service with thread-safe lock."""
        self._lock = threading.Lock()
        self._operations_in_progress: set[str] = set()
        self._operation_start_times: dict[str, float] = {}
        self._logger = get_safe_logger(__name__)

    def acquire_operation_lock(self, operation_type: str) -> bool:
        """Acquire a lock for an operation.

        Args:
            operation_type: Type of operation (e.g., "force_update", "clean_unavailable")

        Returns:
            True if lock acquired successfully, False if operation already in progress

        """
        with self._lock:
            if operation_type in self._operations_in_progress:
                self._logger.debug(
                    "Lock denied for %s: already in progress", operation_type
                )
                return False
            self._operations_in_progress.add(operation_type)
            self._operation_start_times[operation_type] = time.time()
            self._logger.debug("Lock acquired for: %s", operation_type)
            return True

    def release_operation_lock(self, operation_type: str) -> None:
        """Release an operation lock.

        Args:
            operation_type: Type of operation to release

        """
        with self._lock:
            self._operations_in_progress.discard(operation_type)
            self._operation_start_times.pop(operation_type, None)
            self._logger.debug("Lock released for: %s", operation_type)

    def is_operation_in_progress(self, operation_type: str | None = None) -> bool:
        """Check if an operation is in progress.

        Args:
            operation_type: Specific operation type to check, None for any operation

        Returns:
            True if operation is in progress, False otherwise

        """
        with self._lock:
            if operation_type:
                return operation_type in self._operations_in_progress
            return len(self._operations_in_progress) > 0

    def get_locked_operations(self) -> set[str]:
        """Get list of currently locked operations.

        Returns:
            Set of operation types currently locked

        """
        with self._lock:
            return self._operations_in_progress.copy()

    def force_release_all(self) -> None:
        """Force release all locks.

        Use only in emergency situations (e.g., application shutdown).
        """
        with self._lock:
            operations = list(self._operations_in_progress)
            self._operations_in_progress.clear()
            if operations:
                self._logger.warning("Force released locks for: %s", operations)

    def get_lock_status(self) -> dict[str, Any]:
        """Get detailed lock status.

        Returns:
            Dictionary with lock status information including operations in
            progress, count, and start times

        """
        with self._lock:
            return {
                "operations_in_progress": list(self._operations_in_progress),
                "total_locked_operations": len(self._operations_in_progress),
                "is_any_operation_locked": len(self._operations_in_progress) > 0,
                "operation_start_times": self._operation_start_times.copy(),
            }

    def acquire_operation_lock_with_timeout(
        self, operation_type: str, timeout_seconds: int = 300
    ) -> bool:
        """Acquire a lock with automatic timeout recovery for stuck operations.

        Args:
            operation_type: Type of operation to lock
            timeout_seconds: Maximum time before considering operation stuck (default: 5 minutes)

        Returns:
            True if lock acquired successfully, False if operation already in progress

        """
        with self._lock:
            # Check if operation is stuck
            if self._is_operation_stuck(operation_type, timeout_seconds):
                self._logger.warning(
                    "Force releasing stuck operation: %s (running for %s+ seconds)",
                    operation_type,
                    timeout_seconds,
                )
                # Force release the stuck operation
                self._operations_in_progress.discard(operation_type)
                self._operation_start_times.pop(operation_type, None)

            # Try to acquire normally
            if operation_type in self._operations_in_progress:
                self._logger.debug(
                    "Lock denied for %s: already in progress", operation_type
                )
                return False

            self._operations_in_progress.add(operation_type)
            self._operation_start_times[operation_type] = time.time()
            self._logger.debug("Lock acquired for: %s", operation_type)
            return True

    def _is_operation_stuck(self, operation_type: str, timeout_seconds: int) -> bool:
        """Check if an operation has been running too long.

        Args:
            operation_type: Operation type to check
            timeout_seconds: Maximum allowed duration in seconds

        Returns:
            True if operation is stuck, False otherwise

        """
        start_time = self._operation_start_times.get(operation_type)
        if start_time is None:
            return False

        return (time.time() - start_time) > timeout_seconds

    def get_stuck_operations(self, timeout_seconds: int = 300) -> dict[str, float]:
        """Get operations that have been running too long.

        Args:
            timeout_seconds: Maximum allowed duration in seconds

        Returns:
            Dictionary mapping operation types to their elapsed time

        """
        stuck_ops = {}
        current_time = time.time()

        with self._lock:
            for operation_type, start_time in self._operation_start_times.items():
                elapsed = current_time - start_time
                if elapsed > timeout_seconds:
                    stuck_ops[operation_type] = elapsed

        return stuck_ops
