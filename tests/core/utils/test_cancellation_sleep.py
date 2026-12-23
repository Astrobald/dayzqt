"""Tests for the shared sleep helper used across the download subsystem."""

import asyncio
import time

import pytest

from core.utils.cancellation import CancellationToken, sleep_with_cancellation


class TestSleepWithCancellation:
    """Tests for sleep_with_cancellation()."""

    @pytest.mark.asyncio
    async def test_zero_seconds_returns_true(self) -> None:
        """A zero delay returns immediately without sleeping."""
        start = time.monotonic()
        assert await sleep_with_cancellation(0) is True
        assert time.monotonic() - start < 0.5

    @pytest.mark.asyncio
    async def test_negative_seconds_returns_true(self) -> None:
        """A negative delay returns immediately without sleeping."""
        assert await sleep_with_cancellation(-1) is True

    @pytest.mark.asyncio
    async def test_completes_normally(self) -> None:
        """The full delay elapses and the call reports completion."""
        start = time.monotonic()
        assert await sleep_with_cancellation(0.2) is True
        assert time.monotonic() - start >= 0.2

    @pytest.mark.asyncio
    async def test_cancelled_token_returns_false(self) -> None:
        """An already cancelled token aborts the sleep immediately."""
        token = CancellationToken()
        token.cancel()

        start = time.monotonic()
        assert await sleep_with_cancellation(5.0, token) is False
        assert time.monotonic() - start < 0.5

    @pytest.mark.asyncio
    async def test_cancellation_during_sleep_returns_false(self) -> None:
        """Cancelling the token while sleeping aborts the wait."""
        token = CancellationToken()

        async def cancel_soon() -> None:
            await asyncio.sleep(0.05)
            token.cancel()

        canceller = asyncio.create_task(cancel_soon())
        assert await sleep_with_cancellation(5.0, token) is False
        await canceller

    @pytest.mark.asyncio
    async def test_without_token_sleeps_full_duration(self) -> None:
        """Without a token the whole delay is awaited."""
        start = time.monotonic()
        assert await sleep_with_cancellation(0.3, None) is True
        assert time.monotonic() - start >= 0.3


class TestSleepWithCancellationFinalCheck:
    """A cancellation arriving during the last chunk is still reported."""

    @pytest.mark.asyncio
    async def test_cancel_during_last_chunk_returns_false(self) -> None:
        token = CancellationToken()

        async def cancel_at() -> None:
            await asyncio.sleep(0.12)
            token.cancel()

        canceller = asyncio.create_task(cancel_at())
        assert await sleep_with_cancellation(0.15, token) is False
        await canceller
