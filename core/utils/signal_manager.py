"""Signal manager for background worker coordination.

Provides a singleton registry for worker signals to prevent premature
deletion and ensure proper thread-safe communication.
"""

from __future__ import annotations

from typing import Any, ClassVar

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class SignalManager:
    """Manages worker signal instances to prevent premature deletion.

    This ensures signals remain alive until all connections are properly
    handled.

    This is an intentional process-wide singleton: the worker registry and
    shutdown flag must be reachable from every layer (workers, GUI status
    bar, shutdown service) without constructor plumbing, and shutdown must
    reach workers regardless of which object created them.
    """

    _instance: SignalManager | None = None
    _signals_registry: ClassVar[dict[str, Any]] = {}
    _shutdown_requested: bool = False
    _MAX_CONCURRENT_WORKERS: int = 8

    def __new__(cls) -> SignalManager:
        """Return the shared singleton instance of the signal manager."""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._signals_registry = {}
            cls._instance._shutdown_requested = False
        return cls._instance

    def __init__(self) -> None:
        """Initialize the SignalManager instance."""
        # Ensure _shutdown_requested is an instance attribute (not class-level)
        # so it can be reset independently per instance in tests.
        if not hasattr(self, "_shutdown_requested"):
            self._shutdown_requested = False

    @classmethod
    def reset(cls) -> None:
        """Reset the singleton instance (useful for tests)."""
        cls._instance = None
        cls._signals_registry = {}

    def register_signals(self, worker_id: str, signals: Any) -> bool:
        """Register a worker signals instance with a unique ID.

        Args:
            worker_id: Unique identifier for the worker.
            signals: WorkerSignals instance to register.

        Returns:
            True if registration succeeded, False if worker limit reached.
        """
        if self.active_worker_count() >= self._MAX_CONCURRENT_WORKERS:
            logger.warning(
                f"Worker limit reached ({self._MAX_CONCURRENT_WORKERS}), "
                f"rejecting: {worker_id}"
            )
            return False
        self._signals_registry[worker_id] = signals
        logger.debug(f"Starting background task: {worker_id}")
        return True

    def get_signals(self, worker_id: str) -> Any | None:
        """Get a worker signals instance by worker ID."""
        return self._signals_registry.get(worker_id)

    def unregister_signals(self, worker_id: str) -> None:
        """Unregister a worker signals instance."""
        if worker_id in self._signals_registry:
            del self._signals_registry[worker_id]
            logger.debug(f"Finished background task: {worker_id}")

    def active_worker_count(self) -> int:
        """Return the number of currently registered (active) workers."""
        return len(self._signals_registry)

    def list_active_workers(self) -> list[str]:
        """Return the IDs of all currently registered workers."""
        return list(self._signals_registry.keys())

    def request_shutdown(self) -> None:
        """Request all workers to shutdown gracefully."""
        self._shutdown_requested = True
        logger.info("Requested shutdown of all background workers")

    def is_shutdown_requested(self) -> bool:
        """Check if shutdown has been requested."""
        return self._shutdown_requested

    def cleanup(self) -> None:
        """Clean up all registered signals."""
        self._shutdown_requested = True
        self._signals_registry.clear()
        logger.debug("Cleaned up all background task signals")

    @classmethod
    def set_max_concurrent_workers(cls, max_workers: int) -> None:
        """Set the maximum number of concurrent workers.

        Args:
            max_workers: Maximum number of workers (must be >= 1).
        """
        if max_workers < 1:
            raise ValueError("max_workers must be >= 1")
        cls._MAX_CONCURRENT_WORKERS = max_workers
        logger.info(f"Max concurrent workers set to: {max_workers}")

    @classmethod
    def get_max_concurrent_workers(cls) -> int:
        """Get the current maximum number of concurrent workers."""
        return cls._MAX_CONCURRENT_WORKERS
