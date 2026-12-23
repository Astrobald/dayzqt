"""Circuit Breaker Pattern Implementation.

Provides a simple circuit breaker pattern to prevent cascading failures
by blocking operations after a threshold of failures is reached.
"""

import threading
import time


class CircuitBreaker:
    """Simple circuit breaker pattern implementation.

    Prevents cascading failures by blocking operations after a threshold
    of failures is reached, allowing the system to recover.

    Attributes:
        failure_threshold: Number of failures before opening the circuit.
        reset_timeout: Time in seconds before attempting to close the circuit.
        failure_count: Current number of consecutive failures.
        last_failure_time: Timestamp of the last failure.
        state: Circuit state (closed, open, half-open).

    """

    def __init__(self, failure_threshold: int = 5, reset_timeout: int = 60):
        """Initialize the CircuitBreaker."""
        self.failure_threshold = failure_threshold
        self.reset_timeout = reset_timeout
        self.failure_count = 0
        self.last_failure_time: float | None = None
        self.state = "closed"  # closed, open, half-open
        self._lock = threading.Lock()
        self._half_open_probe_in_flight = False

    def can_execute(self) -> bool:
        """Check if operation can be executed."""
        with self._lock:
            if self.state == "closed":
                return True
            if self.state == "open":
                if self.last_failure_time is None:
                    return True
                if time.time() - self.last_failure_time >= self.reset_timeout:
                    self.state = "half-open"
                    self._half_open_probe_in_flight = True
                    return True
                return False
            # half-open
            if self._half_open_probe_in_flight:
                return False
            self._half_open_probe_in_flight = True
            return True

    def record_success(self) -> None:
        """Record successful operation."""
        with self._lock:
            self.failure_count = 0
            self.state = "closed"
            self._half_open_probe_in_flight = False

    def record_failure(self) -> None:
        """Record failed operation."""
        with self._lock:
            self.failure_count += 1
            self.last_failure_time = time.time()
            if (
                self.state == "half-open"
                or self.failure_count >= self.failure_threshold
            ):
                self.state = "open"
            self._half_open_probe_in_flight = False
