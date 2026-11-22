"""A2S Query Lock - Server Query Concurrency Management.

This module provides concurrency control for A2S (Source Server Query) protocol
requests to DayZ servers. It prevents duplicate queries and monitors query
performance to ensure efficient server data retrieval.

Key Features:
 - Thread-safe locking mechanism for concurrent query prevention
 - Query timeout monitoring and warning
 - Metrics collection for performance analysis
 - Single Responsibility: only handles query locking logic
"""

import threading
import time

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class A2SQueryLock:
    """Handles only server query locking with timeout monitoring.

    This class has a single responsibility: managing concurrent A2S queries
    to prevent duplicate requests and monitor query performance.
    """

    def __init__(self, query_timeout_seconds: float = 30.0):
        """Initialize the query lock.

        Args:
            query_timeout_seconds: Timeout for queries in seconds

        """
        self._lock = threading.Lock()
        self._current_server: str | None = None
        self._query_start_times: dict[str, float] = {}
        self._query_timeout = query_timeout_seconds

        # Metrics
        self._lock_acquire_count = 0
        self._lock_release_count = 0

    def try_acquire(self, server_id: str) -> bool:
        """Try to acquire lock for querying a specific server.

        Args:
            server_id: Unique identifier of the server

        Returns:
            True if lock acquired, False if server is already being queried

        """
        with self._lock:
            if self._is_different_server_locked(server_id):
                return False
            if self._is_same_server_locked(server_id):
                return False
            self._acquire_lock_internal(server_id)
            return True

    def release(self, server_id: str) -> None:
        """Release the query lock for a server.

        Args:
            server_id: Unique identifier of the server

        """
        with self._lock:
            if self._current_server != server_id:
                logger.debug(
                    f"Ignoring release request for server {server_id}: not holding lock"
                )
                return

            self._current_server = None
            if server_id in self._query_start_times:
                duration = time.time() - self._query_start_times[server_id]
                if duration > self._query_timeout:
                    logger.warning(
                        f"Query for server {server_id} took {duration:.1f}s, exceeded timeout {self._query_timeout}s"
                    )
                del self._query_start_times[server_id]
            self._lock_release_count += 1
            logger.debug(f"Released query lock for server {server_id}")

    def get_current_server(self) -> str | None:
        """Get the currently querying server ID.

        Returns:
            Server ID being queried, or None if no query in progress

        """
        with self._lock:
            return self._current_server

    def get_active_queries_count(self) -> int:
        """Get the number of active queries.

        Returns:
            Number of queries currently in progress

        """
        with self._lock:
            return len(self._query_start_times)

    def get_metrics(self) -> dict[str, int]:
        """Get lock metrics.

        Returns:
            Dictionary with lock-related metrics

        """
        with self._lock:
            return {
                "lock_acquires": self._lock_acquire_count,
                "lock_releases": self._lock_release_count,
                "active_queries": len(self._query_start_times),
            }

    # Private methods

    def _is_different_server_locked(self, server_id: str) -> bool:
        """Check if a different server is currently locked.

        Args:
            server_id: Server ID to check

        Returns:
            True if a different server is locked, False otherwise

        """
        if self._current_server is not None and self._current_server != server_id:
            logger.debug(
                f"Another server {self._current_server} is being queried, denying request for {server_id}"
            )
            return True
        return False

    def _is_same_server_locked(self, server_id: str) -> bool:
        """Check if this server is already locked.

        Args:
            server_id: Server ID to check

        Returns:
            True if this server is already locked, False otherwise

        """
        if self._current_server == server_id:
            logger.debug(
                f"Already querying server {server_id}, skipping duplicate request"
            )
            return True
        return False

    def _acquire_lock_internal(self, server_id: str) -> None:
        """Acquire the lock.

        Args:
            server_id: Server ID to lock

        """
        self._current_server = server_id
        self._query_start_times[server_id] = time.time()
        self._lock_acquire_count += 1
        logger.debug(f"Acquired query lock for server {server_id}")
