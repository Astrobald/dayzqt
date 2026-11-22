"""Token Bucket Rate Limiter.

Implements a token bucket algorithm for rate limiting A2S queries per server.
Allows burst up to burst_capacity, then refills at a steady rate.

Classes:
    TokenBucketRateLimiter: Token bucket rate limiter with per-key limits.

Note:
    This is used by AsyncA2SQueryService but can be reused for other rate-limited APIs.
    The algorithm follows RFC 6585 recommendations.

"""

import threading
import time
from dataclasses import dataclass, field

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


@dataclass
class TokenBucket:
    """Token bucket state for a single key (e.g., server IP:port)."""

    tokens: float
    rate: float | None = None
    last_refill: float = field(default_factory=time.time)
    burst_count: int = 0  # Number of tokens consumed in current burst period


class TokenBucketRateLimiter:
    """Distributed-friendly rate limiter using token bucket algorithm.

    Limits requests per key (e.g., per server IP:port) with configurable
    rate (requests per second) and burst capacity. Supports adaptive
    rate adjustments based on latency or error rates.

    Attributes:
        default_rate: Default refill rate (tokens/second)
        default_burst: Default burst capacity (max tokens)
        buckets: Dict mapping key -> TokenBucket state
        adaptive: Whether to enable adaptive rate adjustments

    """

    def __init__(
        self,
        default_rate: float = 0.5,  # 0.5 RPS = 30 RPM (Steam A2S typical limit)
        default_burst: int = 10,  # Allow bursts up to 10 requests
        adaptive: bool = False,
    ):
        """Initialize the rate limiter.

        Args:
            default_rate: Tokens added per second (rate limit)
            default_burst: Maximum tokens that can accumulate (burst capacity)
            adaptive: If True, rate auto-adjusts based on errors/latency

        """
        self.default_rate = default_rate
        self.default_burst = default_burst
        self.adaptive = adaptive
        self.buckets: dict[str, TokenBucket] = {}
        self._lock = threading.Lock()

    def _refill(self, bucket: TokenBucket, rate: float | None = None) -> None:
        """Refill tokens based on elapsed time.

        Args:
            bucket: The token bucket to refill
            rate: Optional override rate (tokens/second)

        """
        if rate is None:
            rate = bucket.rate if bucket.rate is not None else self.default_rate

        now = time.time()
        elapsed = now - bucket.last_refill
        tokens_to_add = elapsed * rate
        bucket.tokens = min(bucket.tokens + tokens_to_add, self.default_burst)
        bucket.last_refill = now

    def consume(self, key: str, tokens: int = 1) -> bool:
        """Consume tokens from a key's bucket if available.

        Args:
            key: The rate limit key (e.g., server IP:port)
            tokens: Number of tokens to consume (default 1 per request)

        Returns:
            True if tokens available (request allowed), False if rate limited

        """
        with self._lock:
            if key not in self.buckets:
                self.buckets[key] = TokenBucket(
                    tokens=self.default_burst, rate=self.default_rate
                )

            bucket = self.buckets[key]
            self._refill(bucket)

            if bucket.tokens >= tokens:
                bucket.tokens -= tokens
                bucket.burst_count += 1
                return True
            else:
                logger.debug(
                    f"Rate limited key {key}: {bucket.tokens:.2f} tokens remaining"
                )
                return False

    def try_acquire_async(self, key: str, tokens: int = 1) -> bool:
        """Alias for consume for async context."""
        return self.consume(key, tokens)

    def get_remaining_tokens(self, key: str) -> float:
        """Get remaining tokens for a key (for monitoring).

        Args:
            key: The rate limit key

        Returns:
            Number of tokens available (0.0 if none)

        """
        if key not in self.buckets:
            return self.default_burst
        bucket = self.buckets[key]
        self._refill(bucket)
        return bucket.tokens

    def get_wait_time(self, key: str, tokens: int = 1) -> float:
        """Calculate wait time until enough tokens are available.

        Args:
            key: The rate limit key
            tokens: Number of tokens needed

        Returns:
            Seconds to wait (0.0 if already available)

        """
        if key not in self.buckets:
            return 0.0
        bucket = self.buckets[key]
        self._refill(bucket)
        if bucket.tokens >= tokens:
            return 0.0
        deficit = tokens - bucket.tokens
        rate = bucket.rate if bucket.rate is not None else self.default_rate
        return deficit / rate

    def reset(self, key: str | None = None) -> None:
        """Reset rate limit state for a key or all keys.

        Args:
            key: Optional specific key to reset; if None, resets all

        """
        with self._lock:
            if key is None:
                self.buckets.clear()
            elif key in self.buckets:
                del self.buckets[key]

    def adjust_rate(
        self,
        key: str,
        success: bool,
        latency: float | None = None,
        error: Exception | None = None,
    ) -> None:
        """Adaptively adjust rate based on success/latency (if adaptive mode enabled).

        Args:
            key: The rate limit key
            success: Whether the last request succeeded
            latency: Optional latency in seconds
            error: Optional exception if failed

        """
        if not self.adaptive:
            return

        bucket = self.buckets.get(key)
        if bucket is None:
            return
        if bucket.rate is None:
            bucket.rate = self.default_rate

        if not success:
            # On error, reduce rate by 25% (minimum 0.1)
            bucket.rate = max(0.1, bucket.rate * 0.75)
            logger.warning("Rate reduced to %.2f req/s due to error", bucket.rate)
        elif latency and latency > 2.0:
            # High latency, reduce rate by 10%
            bucket.rate = max(0.1, bucket.rate * 0.9)
            logger.warning(
                "High latency (%ss), rate reduced to %.2f req/s", latency, bucket.rate
            )
        elif bucket.burst_count > self.default_burst * 0.8:
            # Near burst capacity often, increase rate slightly
            bucket.rate = min(2.0, bucket.rate * 1.1)
            logger.info("Burst usage high, rate increased to %.2f req/s", bucket.rate)

        bucket.burst_count = 0  # Reset burst counter after adjustment


__all__ = [
    "TokenBucket",
    "TokenBucketRateLimiter",
]
