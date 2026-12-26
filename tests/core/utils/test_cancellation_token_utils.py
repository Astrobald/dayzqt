"""Tests for the CancellationToken internal behaviour.

Focuses on the token's own machinery (callbacks, child tasks, async wait)
rather than its propagation through the launch chain (covered elsewhere).
"""

import asyncio
from unittest.mock import patch

import pytest

from core.utils.cancellation import CancellationToken


class TestCancellationTokenBasics:
    """Tests for the basic cancellation state."""

    def test_starts_not_cancelled(self) -> None:
        """A fresh token is not cancelled."""
        token = CancellationToken()
        assert not token.is_cancelled

    def test_cancel_sets_state(self) -> None:
        """Calling cancel flips the cancelled flag."""
        token = CancellationToken()
        token.cancel()
        assert token.is_cancelled

    def test_cancel_is_idempotent(self) -> None:
        """A second cancel is a no-op."""
        token = CancellationToken()
        token.cancel()
        token.cancel()  # must not raise
        assert token.is_cancelled

    def test_raise_if_cancelled_raises(self) -> None:
        """raise_if_cancelled raises once cancelled."""
        token = CancellationToken()
        token.cancel()
        with pytest.raises(asyncio.CancelledError):
            token.raise_if_cancelled()

    def test_raise_if_cancelled_noop_when_active(self) -> None:
        """raise_if_cancelled is a no-op while the token is active."""
        token = CancellationToken()
        token.raise_if_cancelled()  # must not raise


class TestCancellationTokenCallbacks:
    """Tests for the callback mechanism."""

    def test_callback_is_called_on_cancel(self) -> None:
        """Registered callbacks run when the token is cancelled."""
        token = CancellationToken()
        calls: list[str] = []

        token.register_callback(lambda: calls.append("a"))
        token.cancel()

        assert calls == ["a"]

    def test_register_after_cancel_calls_immediately(self) -> None:
        """A callback registered after cancellation fires right away."""
        token = CancellationToken()
        token.cancel()
        calls: list[str] = []

        token.register_callback(lambda: calls.append("late"))
        assert calls == ["late"]

    def test_callback_error_is_suppressed(self) -> None:
        """A raising callback does not break cancellation."""
        token = CancellationToken()

        def boom() -> None:
            raise RuntimeError("callback failed")

        token.register_callback(boom)
        token.register_callback(lambda: None)
        token.cancel()  # must not raise

    def test_all_callbacks_run(self) -> None:
        """Multiple callbacks all run on cancellation."""
        token = CancellationToken()
        calls: list[str] = []
        token.register_callback(lambda: calls.append("1"))
        token.register_callback(lambda: calls.append("2"))
        token.cancel()


class TestCancellationTokenChildTasks:
    """Tests for child task tracking and cancellation."""

    @pytest.mark.asyncio
    async def test_wrap_task_registers_and_cancels(self) -> None:
        """A wrapped running task is cancelled when the token is cancelled."""
        token = CancellationToken()
        started = asyncio.Event()
        cancelled = asyncio.Event()

        async def sleeper() -> None:
            started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancelled.set()
                raise

        task = asyncio.create_task(sleeper())
        assert token.wrap_task(task) is task
        await started.wait()

        token.cancel()
        await asyncio.wait_for(cancelled.wait(), timeout=1)
        assert cancelled.is_set()

    @pytest.mark.asyncio
    async def test_wrap_task_when_already_cancelled(self) -> None:
        """Wrapping a task into an already-cancelled token cancels it at once."""
        token = CancellationToken()
        token.cancel()

        async def noop() -> None:
            await asyncio.sleep(0)

        task = asyncio.create_task(noop())
        token.wrap_task(task)
        await asyncio.sleep(0)
        assert task.cancelled()

    @pytest.mark.asyncio
    async def test_create_task_cancels_child(self) -> None:
        """create_task registers the child and cancels it with the token."""
        token = CancellationToken()
        started = asyncio.Event()
        cancelled = asyncio.Event()

        async def child() -> None:
            started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancelled.set()
                raise

        task = token.create_task(child())
        assert task is not None
        await started.wait()
        token.cancel()
        await asyncio.gather(task, return_exceptions=True)
        assert cancelled.is_set()

    @pytest.mark.asyncio
    async def test_create_task_respects_already_cancelled(self) -> None:
        """Creating a task on a cancelled token still registers the child."""
        token = CancellationToken()
        token.cancel()

        async def child() -> None:
            await asyncio.sleep(0)

        task = token.create_task(child())
        assert task is not None
        # The child task is cancelled because the token is already cancelled
        await asyncio.sleep(0)
        assert task.cancelled()

    @pytest.mark.asyncio
    async def test_create_task_no_running_loop_raises(self) -> None:
        """Without a running loop, create_task raises RuntimeError."""
        token = CancellationToken()

        async def child() -> None:
            await asyncio.sleep(0)

        with (
            patch("core.utils.async_helpers.safe_create_task", return_value=None),
            pytest.raises(RuntimeError),
        ):
            token.create_task(child())


class TestCancellationTokenAsyncWait:
    """Tests for the async wait() mechanism."""

    @pytest.mark.asyncio
    async def test_wait_returns_when_already_cancelled(self) -> None:
        """wait() returns immediately if the token is already cancelled."""
        token = CancellationToken()
        token.cancel()
        await token.wait()  # must return promptly

    @pytest.mark.asyncio
    async def test_wait_releases_on_cancel(self) -> None:
        """wait() resumes when the token is cancelled."""
        token = CancellationToken()
        wait_task = asyncio.create_task(token.wait())

        await asyncio.sleep(0)
        token.cancel()

        await asyncio.wait_for(wait_task, timeout=1.0)

    @pytest.mark.asyncio
    async def test_wait_initialises_async_event(self) -> None:
        """The internal async event is initialised on first wait."""
        token = CancellationToken()

        async def waiter() -> None:
            await token.wait()
            assert token._async_event is not None

        wait_task = asyncio.create_task(waiter())
        await asyncio.sleep(0)
        token.cancel()
        await asyncio.wait_for(wait_task, timeout=1.0)

    @pytest.mark.asyncio
    async def test_wait_double_check_after_initialisation(self) -> None:
        """A cancellation racing the event initialisation is still handled.

        If the token is cancelled between the initial not-cancelled check
        and the event creation, the second internal check returns early.
        """
        token = CancellationToken()
        real_event_class = asyncio.Event

        def make_event() -> asyncio.Event:
            ev = real_event_class()
            token.cancel()
            return ev

        with patch("core.utils.cancellation.asyncio.Event", side_effect=make_event):
            await token.wait()

        assert token.is_cancelled


async def _pending_coro() -> None:
    """Await forever; used for child tasks on a loop that is never run."""
    await asyncio.sleep(3600)


class TestCancellationTokenClosedLoopChild:
    """cancel() must tolerate child tasks whose loop is already closed."""

    def test_cancel_with_child_task_on_closed_loop(self) -> None:
        """cancel() does not raise when a child task loop is closed."""
        loop = asyncio.new_event_loop()
        task = loop.create_task(_pending_coro())
        loop.close()
        token = CancellationToken()
        token.wrap_task(task)
        token.cancel()  # must not raise
        assert token.is_cancelled
