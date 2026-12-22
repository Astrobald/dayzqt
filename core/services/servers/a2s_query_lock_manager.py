"""A2S Query Lock Manager - Facade coordinating specialized components.

This class provides a unified interface while delegating to specialized
components following the Single Responsibility Principle.
"""

from typing import Optional

from core.interfaces.server_interfaces import IA2SQueryLockManager
from core.services.servers.a2s_query_lock import A2SQueryLock
from core.services.servers.dialog_cache_manager import DialogCacheManager
from core.utils.safe_logging import get_safe_logger

# Constants with clear explanations
DIALOG_CACHE_TTL_SECONDS = (
    300.0  # 5 minutes - reasonable UX delay before showing offline dialog again
)
QUERY_TIMEOUT_SECONDS = 30.0  # 30 seconds - A2S protocol standard timeout with buffer
DEFAULT_CACHE_SIZE = 10  # Maximum servers to remember for dialog suppression
CACHE_CLEANUP_THRESHOLD = 5  # Number of entries to remove when cache is full

logger = get_safe_logger(__name__)


class A2SQueryLockManager(IA2SQueryLockManager):
    """Facade that coordinates A2S query locking components.

    This class provides a unified interface while delegating to specialized
    components following the Single Responsibility Principle:
    - A2SQueryLock: Handles server query locking
    - DialogCacheManager: Handles dialog caching

    This class provides thread-safe locking mechanisms to prevent:
    1. Simultaneous A2S queries on the same server
    2. Multiple offline server dialogs
    3. Memory leaks from unbounded caches
    """

    _instance: Optional["A2SQueryLockManager"] = None
    _initialized: bool = False

    def __new__(
        cls,
        max_dialog_cache_size: int = DEFAULT_CACHE_SIZE,
        cache_cleanup_threshold: int = CACHE_CLEANUP_THRESHOLD,
    ) -> "A2SQueryLockManager":
        """Return the shared singleton instance of the lock manager.

        Constructor arguments are ignored once the singleton exists.
        """
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._initialized = False
        return cls._instance

    def __init__(
        self,
        max_dialog_cache_size: int = DEFAULT_CACHE_SIZE,
        cache_cleanup_threshold: int = CACHE_CLEANUP_THRESHOLD,
    ):
        """Initialize the lock manager facade.

        Args:
            max_dialog_cache_size: Maximum number of servers to track for dialogs
            cache_cleanup_threshold: Number of entries to remove when cache is full

        """
        if not self._initialized:
            # Initialize specialized components
            self._query_lock = A2SQueryLock(QUERY_TIMEOUT_SECONDS)
            self._dialog_cache = DialogCacheManager(
                max_dialog_cache_size, DIALOG_CACHE_TTL_SECONDS, cache_cleanup_threshold
            )

            self._initialized = True
            logger.debug("A2SQueryLockManager initialized with specialized components")

    def try_acquire_server_lock(self, server_id: str) -> bool:
        """Try to acquire lock for querying a specific server.

        Args:
            server_id: Unique identifier of the server

        Returns:
            True if lock acquired, False if server is already being queried

        """
        result = self._query_lock.try_acquire(server_id)
        return result

    def release_server_lock(self, server_id: str) -> None:
        """Release the query lock for a server.

        Args:
            server_id: Unique identifier of the server

        """
        self._query_lock.release(server_id)

    def can_show_dialog(self, server_id: str) -> bool:
        """Check if we can show an offline dialog for this server.

        Args:
            server_id: Unique identifier of the server

        Returns:
            True if dialog can be shown, False if already shown recently

        """
        result = self._dialog_cache.can_show_dialog(server_id)
        return result

    def clear_dialog_cache(self, server_id: str) -> None:
        """Clear dialog cache for a specific server (when it becomes online).

        Args:
            server_id: Unique identifier of the server

        """
        self._dialog_cache.clear_cache(server_id)

    def get_current_querying_server(self) -> str | None:
        """Get the currently querying server ID.

        Returns:
            Server ID being queried, or None if no query in progress

        """
        return self._query_lock.get_current_server()

    def get_dialog_cache_size(self) -> int:
        """Get the current size of the dialog cache.

        Returns:
            Number of servers in dialog cache

        """
        return self._dialog_cache.get_cache_size()

    def get_lock_metrics(self) -> dict[str, int]:
        """Get comprehensive lock and cache metrics.

        Returns:
            Dictionary with metric counts from all components

        """
        # Collect metrics from all components
        query_metrics = self._query_lock.get_metrics()
        cache_metrics = self._dialog_cache.get_metrics()

        # Merge all metrics
        combined_metrics = {}
        combined_metrics.update(query_metrics)
        combined_metrics.update(cache_metrics)

        return combined_metrics
