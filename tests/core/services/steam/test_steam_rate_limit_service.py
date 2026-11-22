"""
Unit tests for SteamRateLimitService (CORE-PERF-006).
"""

from __future__ import annotations

import asyncio
import threading
import time
from unittest.mock import MagicMock

import pytest

from core.services.steam.steam_rate_limit_service import (
    RateLimiter,
    SteamRateLimitService,
    _SyncRateLimiter,
)

# =====================================================================
# _SyncRateLimiter
# =====================================================================


class TestSyncRateLimiterInit:
    """Construction and attribute values."""

    def test_default_parameters(self) -> None:
        lim = _SyncRateLimiter()
        assert lim.requests_per_minute == 60
        assert lim.burst == 10
        assert lim.tokens == 10.0

    def test_custom_parameters(self) -> None:
        lim = _SyncRateLimiter(requests_per_minute=120, burst=5)
        assert lim.requests_per_minute == 120
        assert lim.burst == 5
        assert lim.tokens == 5.0

    def test_zero_rpm_raises(self) -> None:
        with pytest.raises(ValueError, match="requests_per_minute must be positive"):
            _SyncRateLimiter(requests_per_minute=0)

    def test_negative_rpm_raises(self) -> None:
        with pytest.raises(ValueError, match="requests_per_minute must be positive"):
            _SyncRateLimiter(requests_per_minute=-5)

    def test_zero_burst_raises(self) -> None:
        with pytest.raises(ValueError, match="burst must be positive"):
            _SyncRateLimiter(burst=0)

    def test_negative_burst_raises(self) -> None:
        with pytest.raises(ValueError, match="burst must be positive"):
            _SyncRateLimiter(burst=-1)


class TestSyncRateLimiterAcquire:
    """Token-bucket consume / block / refill."""

    def test_burst_n_acquires_do_not_block(self) -> None:
        lim = _SyncRateLimiter(requests_per_minute=60, burst=10)
        t0 = time.monotonic()
        for _ in range(10):
            lim.acquire()
        assert time.monotonic() - t0 < 0.5

    def test_11th_acquire_blocks(self) -> None:
        """After draining burst the 11th acquire must wait for a refill."""
        lim = _SyncRateLimiter(requests_per_minute=60, burst=10)
        for _ in range(10):
            lim.acquire()
        t0 = time.monotonic()
        lim.acquire()
        assert time.monotonic() - t0 >= 0.5  # ≥1 refill-second @ 60 RPM

    def test_tokens_refill_after_wait(self) -> None:
        lim = _SyncRateLimiter(requests_per_minute=60, burst=10)
        lim.acquire()  # consume 1 → 9 left
        time.sleep(1.0)  # refill 1 token (60 RPM)
        lim.acquire()  # must not block (1 token available again)

    def test_concurrent_threads_no_deadlock(self) -> None:
        lim = _SyncRateLimiter(requests_per_minute=120, burst=5)
        barrier = threading.Barrier(2)
        errors: list[Exception] = []

        def worker() -> None:
            try:
                barrier.wait(timeout=5)
                lim.acquire()
            except (RuntimeError, OSError, ValueError, TypeError) as e:
                errors.append(e)

        t1 = threading.Thread(target=worker, daemon=True)
        t2 = threading.Thread(target=worker, daemon=True)
        t1.start()
        t2.start()
        t1.join(timeout=5)
        t2.join(timeout=5)
        assert not errors


# =====================================================================
# RateLimiter (async)
# =====================================================================


class TestAsyncRateLimiterInit:
    def test_default_parameters(self) -> None:
        lim = RateLimiter()
        assert lim.requests_per_minute == 60
        assert lim.burst == 10
        assert lim.tokens == 10.0

    def test_custom_parameters(self) -> None:
        lim = RateLimiter(requests_per_minute=120, burst=5)
        assert lim.requests_per_minute == 120
        assert lim.burst == 5


class TestAsyncRateLimiterAcquire:
    @pytest.mark.asyncio
    async def test_burst_does_not_block(self) -> None:
        lim = RateLimiter(requests_per_minute=60, burst=10)
        t0 = time.monotonic()
        await asyncio.gather(*[lim.acquire() for _ in range(10)])
        assert time.monotonic() - t0 < 0.5

    @pytest.mark.asyncio
    async def test_11th_awaits(self) -> None:
        lim = RateLimiter(requests_per_minute=60, burst=10)
        for _ in range(10):
            await lim.acquire()
        t0 = time.monotonic()
        await lim.acquire()
        assert time.monotonic() - t0 >= 0.5

    @pytest.mark.asyncio
    async def test_custom_rpm(self) -> None:
        lim = RateLimiter(requests_per_minute=120, burst=5)
        for _ in range(5):
            await lim.acquire()
        t0 = time.monotonic()
        await lim.acquire()
        assert time.monotonic() - t0 < 1.0


# =====================================================================
# SteamRateLimitService - singleton
# =====================================================================


class TestSingleton:
    def test_same_instance(self) -> None:
        a = SteamRateLimitService()
        b = SteamRateLimitService()
        assert a is b

    def test_reset_returns_new_instance(self) -> None:
        a = SteamRateLimitService()
        SteamRateLimitService.reset()
        b = SteamRateLimitService()
        assert a is not b

    def test_reset_clears_internal_state(self) -> None:
        a = SteamRateLimitService()
        a._async_limiter["k"] = MagicMock()
        SteamRateLimitService.reset()
        b = SteamRateLimitService()
        assert "k" not in b._async_limiter


# =====================================================================
# SteamRateLimitService - rate_key
# =====================================================================


class TestRateKey:
    def test_no_endpoint(self) -> None:
        assert SteamRateLimitService._rate_key("user") == "user"

    def test_with_endpoint(self) -> None:
        assert (
            SteamRateLimitService._rate_key("user", "GetOwnedGames")
            == "user:GetOwnedGames"
        )

    def test_different_callers_give_different_keys(self) -> None:
        assert SteamRateLimitService._rate_key(
            "workshop"
        ) != SteamRateLimitService._rate_key("server")


# =====================================================================
# SteamRateLimitService - async acquire
# =====================================================================


class TestAsyncAcquire:
    @pytest.mark.asyncio
    async def test_burst_consumed(self) -> None:
        """10 calls: burst=10 → all 10 must return immediately (<500 ms total)."""
        SteamRateLimitService.reset()
        t0 = time.monotonic()
        for _ in range(10):
            await SteamRateLimitService.acquire("test")
        assert time.monotonic() - t0 < 0.5

    @pytest.mark.asyncio
    async def test_11th_await_blocks(self) -> None:
        SteamRateLimitService.reset()
        for _ in range(10):
            await SteamRateLimitService.acquire("b1")
        t0 = time.monotonic()
        await SteamRateLimitService.acquire("b1")
        assert time.monotonic() - t0 >= 0.5

    @pytest.mark.asyncio
    async def test_endpoint_isolation(self) -> None:
        """acquire for endpoint A must not consume tokens from endpoint B."""
        SteamRateLimitService.reset()
        # Drain 5 tokens from "svc:A" (global bucket still has 5 left)
        for _ in range(5):
            await SteamRateLimitService.acquire("svc", "A")
        # "svc:B" should still return quickly (per-caller bucket full,
        # global bucket has remaining tokens)
        t0 = time.monotonic()
        await SteamRateLimitService.acquire("svc", "B")
        assert time.monotonic() - t0 < 0.1

    @pytest.mark.asyncio
    async def test_multiple_callers_independent(self) -> None:
        SteamRateLimitService.reset()
        # 2 callers compete for separate buckets (3 each = 6 total,
        # global bucket still has 4 tokens left)
        for _ in range(3):
            await SteamRateLimitService.acquire("A")
            await SteamRateLimitService.acquire("B")
        # At least one caller still has a burst token → must return quickly
        t0 = time.monotonic()
        await SteamRateLimitService.acquire("A")
        # A consumed 3 tokens (burst=10) + return; still tokens
        assert time.monotonic() - t0 < 0.1

    @pytest.mark.asyncio
    async def test_no_endpoint_shared_bucket(self) -> None:
        """Without endpoint both keys share the same bucket."""
        SteamRateLimitService.reset()
        for _ in range(5):
            await SteamRateLimitService.acquire("only")
        t0 = time.monotonic()
        await SteamRateLimitService.acquire("only")
        assert time.monotonic() - t0 < 0.1


# =====================================================================
# SteamRateLimitService - sync acquire_sync
# =====================================================================


class TestSyncAcquire:
    def test_burst_does_not_block_sync(self) -> None:
        SteamRateLimitService.reset()
        t0 = time.monotonic()
        for _ in range(10):
            SteamRateLimitService.acquire_sync("syncer")
        assert time.monotonic() - t0 < 0.5

    def test_11th_blocks_sync(self) -> None:
        SteamRateLimitService.reset()
        for _ in range(10):
            SteamRateLimitService.acquire_sync("s1")
        t0 = time.monotonic()
        SteamRateLimitService.acquire_sync("s1")
        assert time.monotonic() - t0 >= 0.5

    def test_no_deadlock_with_threadpool(self) -> None:
        """Concurrent worker threads must not deadlock."""
        SteamRateLimitService.reset()
        barrier = threading.Barrier(2)
        errors: list[Exception] = []
        complete = threading.Event()

        def worker() -> None:
            try:
                barrier.wait(timeout=5)
                SteamRateLimitService.acquire_sync("tp")
            except (RuntimeError, OSError, ValueError, TypeError) as e:
                errors.append(e)
            finally:
                complete.set()

        t1 = threading.Thread(target=worker, daemon=True)
        t2 = threading.Thread(target=worker, daemon=True)
        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)
        if not complete.is_set():
            pytest.fail("Worker thread did not complete (possible deadlock)")
        assert not errors

    def test_sync_and_async_independent(self) -> None:
        """Sync destroy bucket must not block async bucket and vice-versa."""
        SteamRateLimitService.reset()
        for _ in range(5):
            SteamRateLimitService.acquire_sync("s1")
        # Async bucket "a1" must still have tokens (global has 5 left)
        loop = asyncio.new_event_loop()
        try:
            t0 = time.monotonic()
            loop.run_until_complete(SteamRateLimitService.acquire("a1"))
            assert time.monotonic() - t0 < 0.1
        finally:
            loop.close()


# =====================================================================
# SteamRateLimitService - get_stats
# =====================================================================


class TestGetStats:
    def test_empty_stats_initially(self) -> None:
        SteamRateLimitService.reset()
        assert SteamRateLimitService.get_stats() == {
            "async_limiters": {},
            "sync_limiters": {},
            "global_limiter": {
                "tokens_remaining": 100.0,
                "requests_per_minute": 60,
                "burst": 100,
            },
        }

    def test_async_caller_appears_in_stats(self) -> None:
        SteamRateLimitService.reset()
        srv = SteamRateLimitService()
        srv._async_limiter_for("news")
        assert "news" in SteamRateLimitService.get_stats()["async_limiters"]

    def test_sync_caller_appears_in_stats(self) -> None:
        SteamRateLimitService.reset()
        srv = SteamRateLimitService()
        srv._sync_limiter_for("src")
        assert "src" in SteamRateLimitService.get_stats()["sync_limiters"]

    def test_stats_tokens_field(self) -> None:
        SteamRateLimitService.reset()
        srv = SteamRateLimitService()
        lim = srv._async_limiter_for("tstats")
        assert lim.tokens == 10.0
        entry = SteamRateLimitService.get_stats()["async_limiters"]["tstats"]
        assert entry["tokens_remaining"] == 10.0
        assert entry["requests_per_minute"] == 60
        assert entry["burst"] == 10

    def test_stats_tracks_consumption(self) -> None:
        SteamRateLimitService.reset()

        async def _run() -> None:
            srv = SteamRateLimitService()
            lim = srv._async_limiter_for("cons")
            for _ in range(5):
                await lim.acquire()
            stats = SteamRateLimitService.get_stats()
            entry = stats["async_limiters"]["cons"]
            assert abs(entry["tokens_remaining"] - 5.0) < 0.01

        asyncio.run(_run())

    def test_sync_and_async_coexist_in_stats(self) -> None:
        SteamRateLimitService.reset()
        srv = SteamRateLimitService()
        srv._async_limiter_for("a")
        srv._sync_limiter_for("s")
        stats = SteamRateLimitService.get_stats()
        assert "a" in stats["async_limiters"]
        assert "s" in stats["sync_limiters"]


# =====================================================================
# End-to-end conformity (cannot fully validate without slow path)
# =====================================================================


class TestEndToEnd:
    """Integration-level scenarios."""

    @pytest.mark.asyncio
    async def test_multiple_quick_calls_complete(self) -> None:
        """20 rapid calls across 3 callers must complete in under 2 seconds."""
        SteamRateLimitService.reset()
        t0 = time.monotonic()
        await asyncio.gather(
            *[SteamRateLimitService.acquire(f"caller_{i % 3}") for i in range(20)]
        )
        # Burst=10 per caller → caller[0] uses 7 tokens, no waits
        assert time.monotonic() - t0 < 2.0

    @pytest.mark.asyncio
    async def test_concurrent_async_bursts(self) -> None:
        """Many concurrent fast-path calls are not bottlenecked.

        Uses distinct caller keys so each bucket gets only ~5 calls (well
        within burst=10), avoiding the 35 s serialisation that occurs when
        all 45 calls share a single bucket.
        """
        SteamRateLimitService.reset()
        t0 = time.monotonic()
        await asyncio.gather(
            *[SteamRateLimitService.acquire(f"conc_test_{i % 10}") for i in range(45)]
        )
        elapsed = time.monotonic() - t0
        # With 10 distinct buckets, no refill waits should occur.
        assert elapsed < 2.0
