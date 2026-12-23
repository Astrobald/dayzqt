from __future__ import annotations

import time

from core.services.servers.circuit_breaker import CircuitBreaker


class TestCircuitBreakerEdgeCases:
    """Tests for edge cases in CircuitBreaker.can_execute()."""

    def test_open_state_with_none_failure_time(self) -> None:
        """Open state with last_failure_time=None returns True (line 41)."""
        cb = CircuitBreaker(failure_threshold=3, reset_timeout=60)
        cb.state = "open"
        cb.last_failure_time = None
        assert cb.can_execute() is True

    def test_open_state_transitions_to_half_open(self) -> None:
        """Open state with expired timeout transitions to half-open (lines 43-44)."""
        cb = CircuitBreaker(failure_threshold=3, reset_timeout=60)
        cb.state = "open"
        cb.last_failure_time = time.time() - 61  # More than reset_timeout ago
        assert cb.can_execute() is True
        assert cb.state == "half-open"

    def test_open_state_within_timeout_returns_false(self) -> None:
        """Open state within timeout window returns False."""
        cb = CircuitBreaker(failure_threshold=3, reset_timeout=60)
        cb.state = "open"
        cb.last_failure_time = time.time()  # Just now
        assert cb.can_execute() is False
        assert cb.state == "open"

    def test_half_open_state_returns_true(self) -> None:
        """Half-open state returns True (line 47)."""
        cb = CircuitBreaker(failure_threshold=3, reset_timeout=60)
        cb.state = "half-open"
        assert cb.can_execute() is True

    def test_closed_state_returns_true(self) -> None:
        """Closed state returns True (line 38)."""
        cb = CircuitBreaker(failure_threshold=3, reset_timeout=60)
        assert cb.state == "closed"
        assert cb.can_execute() is True
        """record_success resets failure count and closes circuit."""
        cb = CircuitBreaker(failure_threshold=3, reset_timeout=60)
        cb.record_failure()
        cb.record_failure()
        cb.record_failure()
        assert cb.state == "open"
        cb.record_success()
        assert cb.state == "closed"
        assert cb.failure_count == 0

    def test_record_failure_opens_after_threshold(self) -> None:
        """record_failure opens circuit after threshold reached."""
        cb = CircuitBreaker(failure_threshold=3, reset_timeout=60)
        cb.record_failure()
        cb.record_failure()
        assert cb.state == "closed"
        cb.record_failure()
        assert cb.state == "open"


class TestCircuitBreakerHalfOpen:
    """Half-open state allows a single probe."""

    def test_half_open_allows_only_one_probe(self) -> None:
        cb = CircuitBreaker(failure_threshold=3, reset_timeout=60)
        cb.state = "half-open"
        assert cb.can_execute() is True
        assert cb.can_execute() is False

    def test_half_open_probe_failure_reopens_circuit(self) -> None:
        cb = CircuitBreaker(failure_threshold=3, reset_timeout=60)
        cb.state = "half-open"
        cb.can_execute()
        cb.record_failure()
        assert cb.state == "open"

    def test_half_open_probe_success_closes_circuit(self) -> None:
        cb = CircuitBreaker(failure_threshold=3, reset_timeout=60)
        cb.state = "half-open"
        cb.can_execute()
        cb.record_success()
        assert cb.state == "closed"


class TestCircuitBreakerTransitionProbe:
    """The open-to-half-open transition claims the single probe slot."""

    def test_transition_claims_single_probe(self) -> None:
        cb = CircuitBreaker(failure_threshold=1, reset_timeout=60)
        cb.record_failure()
        assert cb.state == "open"
        cb.last_failure_time = time.time() - 61
        assert cb.can_execute() is True
        assert cb.can_execute() is False
