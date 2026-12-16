"""A2S Query Lock - Server Query Concurrency Management.

This module provides concurrency control for A2S (Source Server Query) protocol
requests to DayZ servers. It prevents duplicate queries for the same server,
recovers from stale locks left by crashed or abandoned queries, and monitors
query performance to ensure efficient server data retrieval.

Key Features:
 - Thread-safe per-server locking mechanism for concurrent query prevention
 - Automatic stale-lock recovery when a query outlives its timeout
 - Query timeout monitoring and warning
 - Metrics collection for performance analysis
 - Single Responsibility: only handles query locking logic
"""

import threading
import time

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class A2SQueryLock:
    """Handles server query locking with timeout monitoring and stale recovery.

    This class has a single responsibility: managing concurrent A2S queries
    to prevent duplicate requests per server and monitor query performance.

    Each server is tracked independently, so queries for different servers can
    proceed in parallel. Locks left behind by a query that never calls
    :meth:`release` are automatically reclaimed once they exceed the configured
    timeout, so a single failed query cannot permanently block the lock.
    """

    def __init__(self, query_timeout_seconds: float = 30.0):
        """Initialize the query lock.

        Args:
            query_timeout_seconds: Timeout for queries in seconds. A lock older
                than this is considered stale and is reclaimed automatically.

        """
        self._lock = threading.Lock()
        # server_id -> query start time (monotonic)
        self._server_locks: dict[str, float] = {}
        self._query_timeout = query_timeout_seconds

        # Metrics
        self._lock_acquire_count = 0
        self._lock_release_count = 0
        self._stale_recovery_count = 0

    def try_acquire(self, server_id: str) -> bool:
        """Try to acquire the lock for querying a specific server.

        Args:
            server_id: Unique identifier of the server.

        Returns:
            True if the lock was acquired, False if the server is already
            being queried (and its lock has not gone stale).

        """
        with self._lock:
            now = time.monotonic()
            self._reclaim_stale_locks(now)

            if server_id in self._server_locks:
                logger.debug(
                    "Already querying server %s, skipping duplicate request",
                    server_id,
                )
                return False

            self._server_locks[server_id] = now
            self._lock_acquire_count += 1
            logger.debug("Acquired query lock for server %s", server_id)
            return True

    def release(self, server_id: str) -> None:
        """Release the query lock for a server.

        Args:
            server_id: Unique identifier of the server.

        """
        with self._lock:
            if server_id not in self._server_locks:
                logger.debug(
                    "Ignoring release request for server %s: not holding lock",
                    server_id,
                )
                return

            start_time = self._server_locks.pop(server_id)
            duration = time.monotonic() - start_time
            if duration > self._query_timeout:
                logger.warning(
                    "Query for server %s took %.1fs, exceeded timeout %.1fs",
                    server_id,
                    duration,
                    self._query_timeout,
                )
            self._lock_release_count += 1
            logger.debug("Released query lock for server %s", server_id)

    def get_current_server(self) -> str | None:
        """Get one of the currently querying server IDs.

        Returns:
            A server ID being queried, or None if no query is in progress.
            When several servers are queried in parallel, the returned server
            is not deterministic.

        """
        with self._lock:
            if not self._server_locks:
                return None
            return next(iter(self._server_locks))

    def get_active_queries_count(self) -> int:
        """Get the number of active queries.

        Returns:
            Number of queries currently in progress.

        """
        with self._lock:
            return len(self._server_locks)

    def get_metrics(self) -> dict[str, int]:
        """Get lock metrics.

        Returns:
            Dictionary with lock-related metrics.

        """
        with self._lock:
            return {
                "lock_acquires": self._lock_acquire_count,
                "lock_releases": self._lock_release_count,
                "active_queries": len(self._server_locks),
                "stale_lock_recoveries": self._stale_recovery_count,
            }

    # Private methods

    def _reclaim_stale_locks(self, now: float) -> None:
        """Reclaim locks whose query has exceeded the configured timeout.

        Must be called with ``self._lock`` held.

        Args:
            now: Current monotonic time, in seconds.
        """
        stale = [
            server_id
            for server_id, start_time in self._server_locks.items()
            if now - start_time > self._query_timeout
        ]
        for server_id in stale:
            del self._server_locks[server_id]
            self._stale_recovery_count += 1
            logger.warning(
                "Reclaimed stale A2S lock for server %s (exceeded %.1fs timeout)",
                server_id,
                self._query_timeout,
            )
