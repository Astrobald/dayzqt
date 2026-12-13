"""Unit tests for core.utils.retry.retry_with_backoff."""

import pytest

from core.utils.retry import retry_with_backoff


class TestRetryWithBackoff:
    """Tests for the shared exponential-backoff retry helper."""

    @pytest.mark.asyncio
    async def test_success_first_attempt(self) -> None:
        """Returns the operation result without sleeping."""
        calls: list[int] = []

        async def operation(attempt: int) -> str:
            calls.append(attempt)
            return "ok"

        result = await retry_with_backoff(operation, max_attempts=3)

        assert result == "ok"
        assert calls == [0]

    @pytest.mark.asyncio
    async def test_retries_then_succeeds(self) -> None:
        """Retries on retryable errors and returns the eventual result."""
        calls: list[int] = []
        sleeps: list[float] = []

        async def sleep(delay: float) -> None:
            sleeps.append(delay)

        async def operation(attempt: int) -> str:
            calls.append(attempt)
            if attempt < 2:
                raise RuntimeError(f"fail {attempt}")
            return "ok"

        result = await retry_with_backoff(
            operation,
            max_attempts=3,
            base_delay=2.0,
            retryable=(RuntimeError,),
            sleep=sleep,
        )

        assert result == "ok"
        assert calls == [0, 1, 2]
        assert sleeps == [2.0, 4.0]

    @pytest.mark.asyncio
    async def test_exhaustion_raises_last_error(self) -> None:
        """Raises the last retryable exception after all attempts."""
        attempts = 0

        async def operation(attempt: int) -> None:
            nonlocal attempts
            attempts += 1
            raise ValueError(f"error {attempt}")

        async def sleep(delay: float) -> None:
            return None

        with pytest.raises(ValueError, match="error 2"):
            await retry_with_backoff(
                operation,
                max_attempts=3,
                retryable=(ValueError,),
                sleep=sleep,
            )
        assert attempts == 3

    @pytest.mark.asyncio
    async def test_non_retryable_propagates_immediately(self) -> None:
        """Non-retryable exceptions are not retried."""
        attempts = 0

        async def operation(attempt: int) -> None:
            nonlocal attempts
            attempts += 1
            raise KeyError("fatal")

        async def sleep(delay: float) -> None:
            return None

        with pytest.raises(KeyError):
            await retry_with_backoff(
                operation,
                max_attempts=3,
                retryable=(RuntimeError,),
                sleep=sleep,
            )
        assert attempts == 1

    @pytest.mark.asyncio
    async def test_on_retry_callback(self) -> None:
        """on_retry receives attempt number, error and delay."""
        events: list[tuple[int, BaseException, float]] = []

        async def sleep(delay: float) -> None:
            return None

        async def operation(attempt: int) -> None:
            raise OSError("net down")

        with pytest.raises(OSError):
            await retry_with_backoff(
                operation,
                max_attempts=3,
                base_delay=1.0,
                retryable=(OSError,),
                sleep=sleep,
                on_retry=lambda a, e, d: events.append((a, e, d)),
            )

        assert [e[0] for e in events] == [1, 2]
        assert [e[2] for e in events] == [1.0, 2.0]
        assert all(isinstance(e[1], OSError) for e in events)

    @pytest.mark.asyncio
    async def test_default_sleep_uses_asyncio_sleep(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Without an explicit sleep, asyncio.sleep is resolved at call time."""
        delays: list[float] = []

        async def fake_sleep(delay: float) -> None:
            delays.append(delay)

        monkeypatch.setattr("asyncio.sleep", fake_sleep)

        async def operation(attempt: int) -> None:
            raise RuntimeError("retry me")

        with pytest.raises(RuntimeError):
            await retry_with_backoff(
                operation, max_attempts=2, base_delay=0.5, retryable=(RuntimeError,)
            )

        assert delays == [0.5]

    @pytest.mark.asyncio
    async def test_max_attempts_below_one_raises_value_error(self) -> None:
        """max_attempts < 1 is rejected with ValueError, not the internal assert."""

        async def operation(attempt: int) -> None:
            return None

        with pytest.raises(ValueError, match="max_attempts"):
            await retry_with_backoff(operation, max_attempts=0)
