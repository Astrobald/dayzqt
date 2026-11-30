"""
Tests unitaires pour TokenBucketRateLimiter.

Teste l'algorithme token bucket : consommation, refill, burst, et
comportement adaptatif.
"""

import time

import pytest

from core.services.mods.download.rate_limiter import TokenBucket, TokenBucketRateLimiter


class TestTokenBucketRateLimiter:
    """Tests for the token bucket rate limiter."""

    def test_initial_state(self) -> None:
        """Test newly created limiter has full burst capacity."""
        limiter = TokenBucketRateLimiter(default_rate=1.0, default_burst=5)
        assert limiter.get_remaining_tokens("key1") == 5.0

    def test_consume_tokens(self) -> None:
        """Test consuming tokens reduces count."""
        limiter = TokenBucketRateLimiter(default_rate=10.0, default_burst=10)
        assert limiter.consume("key1", 1)
        remaining = limiter.get_remaining_tokens("key1")
        assert remaining == pytest.approx(9.0, abs=0.1)
        assert limiter.consume("key1", 9)
        remaining = limiter.get_remaining_tokens("key1")
        assert remaining == pytest.approx(0.0, abs=0.1)

    def test_consume_insufficient_tokens(self) -> None:
        """Test consume fails when insufficient tokens."""
        limiter = TokenBucketRateLimiter(default_rate=10.0, default_burst=5)
        assert limiter.consume("key1", 5)  # Use all
        assert not limiter.consume("key1", 1)  # Should fail

    def test_tokens_refill_over_time(self) -> None:
        """Test tokens refill as time passes."""
        limiter = TokenBucketRateLimiter(default_rate=2.0, default_burst=10)
        limiter.consume("key1", 10)  # Empty the bucket
        remaining = limiter.get_remaining_tokens("key1")
        assert remaining == pytest.approx(0.0, abs=0.1)

        # Wait for ~0.5 seconds => should add ~1 token
        time.sleep(0.55)
        remaining = limiter.get_remaining_tokens("key1")
        assert remaining == pytest.approx(1.0, abs=0.2)

    def test_burst_capacity_limit(self) -> None:
        """Test bucket does not exceed burst capacity."""
        limiter = TokenBucketRateLimiter(default_rate=100.0, default_burst=10)
        limiter.consume("key1", 5)
        time.sleep(2)  # More than enough time to refill beyond burst
        remaining = limiter.get_remaining_tokens("key1")
        assert remaining == pytest.approx(10.0, abs=0.5)

    def test_different_keys_independent(self) -> None:
        """Test separate keys have independent token counts."""
        limiter = TokenBucketRateLimiter(default_rate=1.0, default_burst=5)
        assert limiter.consume("key1", 3)
        assert limiter.consume("key2", 3)
        r1 = limiter.get_remaining_tokens("key1")
        r2 = limiter.get_remaining_tokens("key2")
        assert r1 == pytest.approx(2.0, abs=0.1)
        assert r2 == pytest.approx(2.0, abs=0.1)

    def test_get_wait_time(self) -> None:
        """Test wait time calculation is correct."""
        limiter = TokenBucketRateLimiter(default_rate=2.0, default_burst=10)
        limiter.consume("key1", 10)
        # Bucket empty, rate=2/s => 1 token requires ~0.5s
        wait = limiter.get_wait_time("key1", 1)
        assert wait == pytest.approx(0.5, abs=0.1)

        # After ~0.6s, about 1.2 tokens added, need 2 total -> need ~0.8 more tokens => ~0.4s wait
        time.sleep(0.6)
        wait_two = limiter.get_wait_time("key1", 2)
        assert wait_two == pytest.approx(0.4, abs=0.2)

    def test_reset_single_key(self) -> None:
        """Test resetting a single key."""
        limiter = TokenBucketRateLimiter()
        limiter.consume("key1", 5)
        limiter.reset("key1")
        assert limiter.get_remaining_tokens("key1") == 10.0  # Full reset

    def test_reset_all_keys(self) -> None:
        """Test resetting all keys."""
        limiter = TokenBucketRateLimiter()
        limiter.consume("key1", 5)
        limiter.consume("key2", 5)
        limiter.reset()
        assert limiter.get_remaining_tokens("key1") == 10.0
        assert limiter.get_remaining_tokens("key2") == 10.0

    def test_adaptive_rate_adjustment_on_error(self) -> None:
        """Test adaptive rate decreases on errors."""
        limiter = TokenBucketRateLimiter(
            default_rate=1.0, default_burst=10, adaptive=True
        )
        initial_rate = limiter.default_rate
        # Create bucket and simulate some activity
        limiter.consume("key1", 1)
        # Simulate error
        limiter.adjust_rate("key1", success=False, error=Exception("fail"))
        adjusted_rate = limiter.buckets["key1"].rate
        assert adjusted_rate is not None
        assert adjusted_rate < initial_rate
        assert adjusted_rate == pytest.approx(initial_rate * 0.75, abs=0.01)

    def test_adaptive_rate_increases_on_high_burst_usage(self) -> None:
        """Test adaptive rate increases when burst capacity frequently used."""
        limiter = TokenBucketRateLimiter(
            default_rate=1.0, default_burst=10, adaptive=True
        )
        # Simulate high burst usage
        bucket = limiter.buckets.setdefault("key1", TokenBucket(tokens=0.0))
        bucket.burst_count = 9  # 90% of burst used
        bucket.rate = limiter.default_rate
        initial_rate = bucket.rate
        assert initial_rate is not None
        limiter.adjust_rate("key1", success=True)
        # Should increase by 10%
        adjusted_rate = limiter.buckets["key1"].rate
        assert adjusted_rate is not None
        assert adjusted_rate == pytest.approx(initial_rate * 1.1, abs=0.01)

    def test_consume_multiple_tokens(self) -> None:
        """Test consuming multiple tokens at once."""
        limiter = TokenBucketRateLimiter(default_rate=10.0, default_burst=20)
        assert limiter.consume("key1", 5)
        remaining = limiter.get_remaining_tokens("key1")
        assert remaining == pytest.approx(15.0, abs=0.2)
        assert limiter.consume("key1", 10)
        remaining = limiter.get_remaining_tokens("key1")
        assert remaining == pytest.approx(5.0, abs=0.2)

    def test_refill_with_custom_rate(self) -> None:
        """Test _refill uses provided rate and updates tokens."""
        limiter = TokenBucketRateLimiter(default_rate=1.0, default_burst=10)
        bucket = TokenBucket(tokens=0.0)
        # Simulate 1 second elapsed by setting last_refill in past
        bucket.last_refill = time.time() - 1.0
        limiter._refill(bucket, rate=5.0)
        # Should have added 5 tokens
        assert bucket.tokens == pytest.approx(5.0, abs=0.1)

    def test_concurrent_access_not_thread_safe(self) -> None:
        """Test that concurrent modifications may cause race conditions (by design)."""
        limiter = TokenBucketRateLimiter()
        # Not testing thread-safety; document that external sync may be needed
        assert limiter.consume("key1", 1)

    def test_try_acquire_async_alias_consumes(self) -> None:
        """try_acquire_async delegates to consume with the same result."""
        limiter = TokenBucketRateLimiter(default_rate=1.0, default_burst=2)
        assert limiter.try_acquire_async("key1", 2) is True
        assert limiter.try_acquire_async("key1", 1) is False

    def test_get_wait_time_unknown_key_is_zero(self) -> None:
        """Wait time for an unknown key is 0 (bucket created on demand)."""
        limiter = TokenBucketRateLimiter()
        assert limiter.get_wait_time("missing") == 0.0

    def test_get_wait_time_with_full_bucket_is_zero(self) -> None:
        """A bucket with enough tokens reports no wait."""
        limiter = TokenBucketRateLimiter(default_rate=1.0, default_burst=10)
        limiter.consume("key1", 1)
        assert limiter.get_wait_time("key1", 1) == 0.0

    def test_adjust_rate_noop_when_not_adaptive(self) -> None:
        """adjust_rate is a no-op unless adaptive mode is enabled."""
        limiter = TokenBucketRateLimiter(adaptive=False)
        limiter.consume("key1", 1)
        rate_before = limiter.buckets["key1"].rate
        limiter.adjust_rate("key1", success=False)
        assert limiter.buckets["key1"].rate == rate_before

    def test_adjust_rate_unknown_key_is_noop(self) -> None:
        """adjust_rate on a key with no bucket does nothing."""
        limiter = TokenBucketRateLimiter(adaptive=True)
        limiter.adjust_rate("missing", success=False)
        assert "missing" not in limiter.buckets

    def test_adjust_rate_initializes_missing_bucket_rate(self) -> None:
        """A bucket without a rate gets default_rate before adjusting."""
        limiter = TokenBucketRateLimiter(
            default_rate=1.0, default_burst=10, adaptive=True
        )
        bucket = TokenBucket(tokens=0.0, rate=None)
        limiter.buckets["key1"] = bucket

        limiter.adjust_rate("key1", success=False)

        assert bucket.rate == pytest.approx(1.0 * 0.75, abs=0.01)
        assert bucket.burst_count == 0

    def test_adjust_rate_reduces_on_high_latency(self) -> None:
        """Successful calls slower than 2s reduce the rate by 10%."""
        limiter = TokenBucketRateLimiter(
            default_rate=1.0, default_burst=10, adaptive=True
        )
        limiter.consume("key1", 1)
        initial = limiter.buckets["key1"].rate
        assert initial is not None

        limiter.adjust_rate("key1", success=True, latency=3.0)

        assert limiter.buckets["key1"].rate == pytest.approx(initial * 0.9, abs=0.01)


if __name__ == "__main__":
    pytest.main([__file__, "-xvs"])
