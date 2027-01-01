"""Unit tests for QueryRateLimiter."""

from core.services.servers.a2s_query_rate_limiter import QueryRateLimiter


class FakeRateLimiter:
    """Token bucket double with controllable outcome."""

    def __init__(self, allow: bool = True, error: Exception | None = None) -> None:
        self.allow = allow
        self.error = error
        self.calls: list[tuple[str, int]] = []

    def consume(self, key: str, tokens: int = 1) -> bool:
        self.calls.append((key, tokens))
        if self.error is not None:
            raise self.error
        return self.allow


class FakeClock:
    """Controllable wall clock."""

    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def make_stats() -> dict[str, int]:
    """Build a stats dictionary with the rate-limit counter."""
    return {"rate_limited": 0}


def make_limiter(
    rate_limiter: FakeRateLimiter | None = None,
    clock: FakeClock | None = None,
    max_failures: int = 3,
    ttl: float = 600.0,
) -> tuple[QueryRateLimiter, FakeRateLimiter, FakeClock, dict[str, int]]:
    """Build a limiter with its fakes and shared stats."""
    bucket = rate_limiter if rate_limiter is not None else FakeRateLimiter()
    fake_clock = clock if clock is not None else FakeClock()
    stats = make_stats()
    limiter = QueryRateLimiter(
        bucket,
        stats=stats,
        max_failures=max_failures,
        blacklist_ttl_seconds=ttl,
        clock=fake_clock,
    )
    return limiter, bucket, fake_clock, stats


class TestQueryRateLimiterRateLimit:
    """Token bucket delegation and rate_limited counter."""

    def test_allows_when_token_bucket_allows(self) -> None:
        limiter, bucket, _clock, stats = make_limiter(FakeRateLimiter(allow=True))
        assert limiter.check_rate_limit("srv:27015") is True
        assert bucket.calls == [("srv:27015", 1)]
        assert stats["rate_limited"] == 0

    def test_denies_when_token_bucket_denies(self) -> None:
        limiter, _bucket, _clock, stats = make_limiter(FakeRateLimiter(allow=False))
        assert limiter.check_rate_limit("srv:27015") is False
        assert stats["rate_limited"] == 1

    def test_denial_increments_counter_each_time(self) -> None:
        limiter, _bucket, _clock, stats = make_limiter(FakeRateLimiter(allow=False))
        for _ in range(3):
            limiter.check_rate_limit("srv:27015")
        assert stats["rate_limited"] == 3

    def test_expected_error_is_treated_as_rate_limited(self) -> None:
        limiter, _bucket, _clock, stats = make_limiter(
            FakeRateLimiter(error=RuntimeError("boom"))
        )
        assert limiter.check_rate_limit("srv:27015") is False
        assert stats["rate_limited"] == 1

    def test_keys_are_passed_to_token_bucket(self) -> None:
        limiter, bucket, _clock, _stats = make_limiter(FakeRateLimiter(allow=True))
        limiter.check_rate_limit("a:27015")
        limiter.check_rate_limit("b:27015")
        assert bucket.calls == [("a:27015", 1), ("b:27015", 1)]


class TestQueryRateLimiterBlacklist:
    """Failure tracking, blacklist threshold and TTL expiry."""

    def test_not_blacklisted_below_threshold(self) -> None:
        limiter, _bucket, _clock, _stats = make_limiter()
        limiter.record_failure("srv:27015")
        limiter.record_failure("srv:27015")
        assert limiter.blacklist["srv:27015"] == 2
        assert limiter.is_blacklisted("srv:27015") is False

    def test_blacklisted_at_threshold(self) -> None:
        limiter, _bucket, _clock, _stats = make_limiter()
        for _ in range(3):
            limiter.record_failure("srv:27015")
        assert limiter.is_blacklisted("srv:27015") is True

    def test_custom_threshold(self) -> None:
        limiter, _bucket, _clock, _stats = make_limiter(max_failures=1)
        limiter.record_failure("srv:27015")
        assert limiter.is_blacklisted("srv:27015") is True

    def test_record_failure_stores_timestamp(self) -> None:
        limiter, _bucket, clock, _stats = make_limiter()
        clock.now = 1234.5
        limiter.record_failure("srv:27015")
        assert limiter.blacklist_timestamps["srv:27015"] == 1234.5

    def test_record_failure_refreshes_timestamp(self) -> None:
        limiter, _bucket, clock, _stats = make_limiter(max_failures=2)
        limiter.record_failure("srv:27015")
        clock.now = 1100.0
        limiter.record_failure("srv:27015")
        assert limiter.blacklist_timestamps["srv:27015"] == 1100.0

    def test_blacklist_true_within_ttl(self) -> None:
        limiter, _bucket, clock, _stats = make_limiter(ttl=600.0)
        for _ in range(3):
            limiter.record_failure("srv:27015")
        clock.now += 599.0
        assert limiter.is_blacklisted("srv:27015") is True
        assert "srv:27015" in limiter.blacklist

    def test_blacklist_false_after_ttl_expiry(self) -> None:
        limiter, _bucket, clock, _stats = make_limiter(ttl=600.0)
        for _ in range(3):
            limiter.record_failure("srv:27015")
        clock.now += 601.0
        assert limiter.is_blacklisted("srv:27015") is False
        assert "srv:27015" not in limiter.blacklist
        assert "srv:27015" not in limiter.blacklist_timestamps

    def test_blacklist_true_at_exact_ttl_boundary(self) -> None:
        limiter, _bucket, clock, _stats = make_limiter(ttl=600.0)
        for _ in range(3):
            limiter.record_failure("srv:27015")
        clock.now += 600.0
        assert limiter.is_blacklisted("srv:27015") is True

    def test_entry_without_timestamp_expires(self) -> None:
        limiter, _bucket, _clock, _stats = make_limiter()
        limiter.blacklist["srv:27015"] = 3
        assert limiter.is_blacklisted("srv:27015") is False
        assert "srv:27015" not in limiter.blacklist
        assert "srv:27015" not in limiter.blacklist_timestamps

    def test_clear_blacklist_resets_both_dicts(self) -> None:
        limiter, _bucket, _clock, _stats = make_limiter()
        for _ in range(3):
            limiter.record_failure("srv:27015")
        limiter.clear_blacklist()
        assert limiter.blacklist == {}
        assert limiter.blacklist_timestamps == {}

    def test_failure_count_is_per_server(self) -> None:
        limiter, _bucket, _clock, _stats = make_limiter()
        for _ in range(3):
            limiter.record_failure("a:27015")
        assert limiter.is_blacklisted("a:27015") is True
        assert limiter.is_blacklisted("b:27015") is False
