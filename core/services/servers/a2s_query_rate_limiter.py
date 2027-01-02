"""A2S Query Rate Limiter Module.

Collaborator of :class:`A2SQueryOrchestrator` handling per-server rate
limiting and the A2S-rules blacklist: counting failures, blacklisting a
server once the failure threshold is reached and expiring blacklist entries
after their TTL.

Classes:
    RateLimiterProtocol: Protocol of the injected token bucket limiter.
    QueryRateLimiter: Rate-limit and blacklist state for A2S queries.

Note:
    The limiter is pure logic with injected dependencies — no Qt — and the
    orchestrator delegates to it, so its decisions stay testable without a
    network query.

"""

import time
from collections.abc import Callable
from typing import Protocol

from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

__all__ = [
    "QueryRateLimiter",
    "RateLimiterProtocol",
]


class RateLimiterProtocol(Protocol):
    """Token bucket limiter interface consumed by the query rate limiter."""

    def consume(self, key: str, tokens: int = 1) -> bool:
        """Consume tokens from a key's bucket if available.

        Args:
            key: The rate limit key (e.g., server IP:port).
            tokens: Number of tokens to consume.

        Returns:
            True if tokens available (request allowed), False if limited.

        """
        ...


class QueryRateLimiter:
    """Track A2S query rate limits and the server blacklist.

    Attributes:
        rate_limiter: Token bucket limiter deciding whether a query is
            allowed.
        max_failures: Number of consecutive rules-query failures after which
            a server is blacklisted.
        blacklist_ttl_seconds: Time in seconds after which a blacklist entry
            expires and the server is retried.
        blacklist: Mapping of server key to consecutive failure count.
        blacklist_timestamps: Mapping of server key to last failure time.

    """

    def __init__(
        self,
        rate_limiter: RateLimiterProtocol,
        stats: dict[str, int],
        max_failures: int = 3,
        blacklist_ttl_seconds: float = 600.0,
        clock: Callable[[], float] | None = None,
    ) -> None:
        """Initialize the rate limiter with its injected dependencies.

        Args:
            rate_limiter: Token bucket limiter deciding whether a query is
                allowed.
            stats: Shared query statistics dictionary; the ``rate_limited``
                counter is incremented when a query is denied.
            max_failures: Number of failures after which a server is
                blacklisted.
            blacklist_ttl_seconds: Time in seconds before a blacklist entry
                expires.
            clock: Callable returning the current wall-clock timestamp;
                defaults to ``time.time``.

        """
        self.rate_limiter = rate_limiter
        self.stats = stats
        self.max_failures = max_failures
        self.blacklist_ttl_seconds = blacklist_ttl_seconds
        self.blacklist: dict[str, int] = {}
        self.blacklist_timestamps: dict[str, float] = {}
        # Resolve time.time at call time (unless an explicit clock is given)
        # so a patched time.time is honoured instead of the captured one.
        self._clock = clock if clock is not None else lambda: time.time()

    def check_rate_limit(self, server_key: str) -> bool:
        """Check whether a server query is allowed by the rate limiter.

        Increments the shared ``rate_limited`` counter when the token bucket
        denies the request or raises an expected error.

        Args:
            server_key: Server identifier.

        Returns:
            True if the request is allowed, False if rate limited.

        """
        try:
            if self.rate_limiter.consume(server_key, 1):
                return True
        except EXPECTED_ERRORS:
            pass
        self.stats["rate_limited"] += 1
        return False

    def record_failure(self, server_key: str) -> None:
        """Record an A2S rules-query failure for a server.

        Increments the failure count, refreshes the failure timestamp and
        logs an error once the server reaches the blacklist threshold.

        Args:
            server_key: Server identifier.

        """
        self.blacklist[server_key] = self.blacklist.get(server_key, 0) + 1
        self.blacklist_timestamps[server_key] = self._clock()
        if self.blacklist[server_key] >= self.max_failures:
            logger.error(
                "Blacklisting server %s after %d failures",
                server_key,
                self.max_failures,
            )

    def is_blacklisted(self, server_key: str) -> bool:
        """Tell whether a server is currently blacklisted.

        Entries older than ``blacklist_ttl_seconds`` are ignored and dropped
        so the server is retried on the next query. An entry without a
        failure timestamp is treated as expired so a server can never stay
        blacklisted forever.

        Args:
            server_key: Server identifier.

        Returns:
            True if the server is blacklisted and within its TTL.

        """
        if self.blacklist.get(server_key, 0) < self.max_failures:
            return False
        last_failure = self.blacklist_timestamps.get(server_key)
        if last_failure is None or (
            self._clock() - last_failure > self.blacklist_ttl_seconds
        ):
            self.blacklist.pop(server_key, None)
            self.blacklist_timestamps.pop(server_key, None)
            return False
        return True

    def clear_blacklist(self) -> None:
        """Clear all blacklist entries and their timestamps."""
        self.blacklist.clear()
        self.blacklist_timestamps.clear()
