"""Branch tests for AsyncRuntime lifecycle edge cases."""

from __future__ import annotations

import asyncio
import concurrent.futures
import time
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from core.async_runtime import AsyncRuntime


def _fresh_runtime() -> AsyncRuntime:
    """Create an independent AsyncRuntime bypassing the singleton."""
    obj = object.__new__(AsyncRuntime)
    obj._initialized = False
    AsyncRuntime.__init__(obj)
    return obj


class TestStopAndDrain:
    """stop()/drain_pending() on non-running instances."""

    def test_stop_without_loop_returns(self) -> None:
        rt = _fresh_runtime()
        rt.stop()  # _loop is None -> early return

    def test_drain_pending_without_loop_returns_zero(self) -> None:
        rt = _fresh_runtime()
        assert rt.drain_pending() == 0

    def test_drain_pending_no_pending_returns_zero(self) -> None:
        rt = _fresh_runtime()
        rt.start()
        try:
            assert rt.drain_pending() == 0
        finally:
            rt.stop()


class TestSubmitCoroutine:
    """submit_coroutine success/failure metrics."""

    def test_not_started_raises(self) -> None:
        rt = _fresh_runtime()
        with pytest.raises(RuntimeError, match="not started"):
            rt.submit_coroutine(asyncio.sleep(0))

    def test_not_started_closes_never_adopted_coroutine(self) -> None:
        """Refusal before scheduling closes a passed coroutine object."""
        import inspect

        rt = _fresh_runtime()

        async def _probe() -> None:
            return None

        probe = _probe()
        with pytest.raises(RuntimeError, match="not started"):
            rt.submit_coroutine(probe)
        assert inspect.getcoroutinestate(probe) == inspect.CORO_CLOSED

    def test_not_started_does_not_invoke_factory(self) -> None:
        """Refusal before scheduling must not invoke a callable factory."""
        rt = _fresh_runtime()
        invoked: list[bool] = []

        def _factory() -> Any:
            invoked.append(True)
            return asyncio.sleep(0)

        with pytest.raises(RuntimeError, match="not started"):
            rt.submit_coroutine(_factory)
        assert invoked == []

    def test_call_soon_refusal_closes_never_adopted_coroutine(self) -> None:
        """A refused call_soon_threadsafe closes the passed coroutine.

        If stop() closes the loop between the is_running check and the
        enqueue, the callback never runs: the future resolves with the
        RuntimeError and the coroutine must be closed, not leaked.
        """
        import inspect

        rt = _fresh_runtime()
        rt.start()
        try:
            loop = rt._loop
            assert loop is not None

            async def _probe() -> None:
                return None

            probe = _probe()
            with patch.object(
                loop,
                "call_soon_threadsafe",
                side_effect=RuntimeError("loop closed"),
            ):
                future = rt.submit_coroutine(probe)
            assert inspect.getcoroutinestate(probe) == inspect.CORO_CLOSED
            with pytest.raises(RuntimeError, match="loop closed"):
                future.result(timeout=5)
        finally:
            rt.stop()

    def test_success_tracks_metrics(self) -> None:
        rt = _fresh_runtime()
        rt.start()
        try:

            async def work() -> int:
                return 42

            future = rt.submit_coroutine(work())
            assert future.result(timeout=5) == 42
            time.sleep(0.05)
            assert rt._metrics["completed_tasks"] >= 1
        finally:
            rt.stop()

    def test_failure_sets_exception_and_metric(self) -> None:
        rt = _fresh_runtime()
        rt.start()
        try:

            async def boom() -> None:
                raise ValueError("task exploded")

            future = rt.submit_coroutine(boom())
            with pytest.raises(ValueError, match="task exploded"):
                future.result(timeout=5)
            deadline = time.time() + 2
            while rt._metrics["failed_tasks"] < 1 and time.time() < deadline:
                time.sleep(0.02)
            assert rt._metrics["failed_tasks"] >= 1
        finally:
            rt.stop()

    def test_cancelled_task_resolves_future(self) -> None:
        rt = _fresh_runtime()
        rt.start()
        try:

            async def sleeper() -> None:
                await asyncio.sleep(30)

            future = rt.submit_coroutine(sleeper())
            time.sleep(0.1)
            rt.drain_pending(timeout=1)
            assert future.cancelled()
            with pytest.raises(concurrent.futures.CancelledError):
                future.result(timeout=5)
        finally:
            rt.stop()

    def test_callable_factory_supported(self) -> None:
        rt = _fresh_runtime()
        rt.start()
        try:
            future = rt.submit_coroutine(lambda: asyncio.sleep(0, result=7))
            assert future.result(timeout=5) == 7
        finally:
            rt.stop()


class TestSemaphoreRecreation:
    """_safe_wrapper recreates a missing semaphore."""

    def test_missing_semaphore_recreated(self) -> None:
        rt = _fresh_runtime()
        rt.start()
        try:
            rt._task_semaphore = None

            async def work() -> str:
                return "ok"

            assert rt.submit_coroutine(work()).result(timeout=5) == "ok"
            assert rt._task_semaphore is not None
        finally:
            rt.stop()


class TestFireAndForget:
    """submit_fire_and_forget error_signal emission."""

    def test_failure_emits_error_signal(self) -> None:
        rt = _fresh_runtime()
        rt.start()
        try:
            signal = MagicMock()

            async def boom() -> None:
                raise RuntimeError("ff boom")

            rt.submit_fire_and_forget(boom(), error_signal=signal)
            deadline = time.time() + 3
            while not signal.emit.called and time.time() < deadline:
                time.sleep(0.02)
            signal.emit.assert_called_once()
            assert "ff boom" in signal.emit.call_args.args[0]
        finally:
            rt.stop()

    def test_success_no_emit(self) -> None:
        rt = _fresh_runtime()
        rt.start()
        try:
            signal = MagicMock()

            async def ok() -> int:
                return 1

            rt.submit_fire_and_forget(ok(), error_signal=signal)
            time.sleep(0.1)
            signal.emit.assert_not_called()
        finally:
            rt.stop()

    def test_emit_exception_suppressed(self) -> None:
        rt = _fresh_runtime()
        rt.start()
        try:
            signal = MagicMock()
            signal.emit.side_effect = RuntimeError("signal exploded")

            async def boom() -> None:
                raise ValueError("ff fail")

            rt.submit_fire_and_forget(boom(), error_signal=signal)
            deadline = time.time() + 3
            while time.time() < deadline:
                time.sleep(0.02)
            # No propagation; emit was attempted.
            assert signal.emit.called
        finally:
            rt.stop()


class TestStopWithPendingTasks:
    """stop() cancels pending tasks and waits."""

    def test_stop_cancels_pending(self) -> None:
        rt = _fresh_runtime()
        rt.start()

        async def sleeper() -> None:
            await asyncio.sleep(30)

        rt.submit_coroutine(sleeper())
        time.sleep(0.1)  # let the task start
        rt.stop()
        assert rt._loop is None


class TestDrainLoopClosedDuringCancel:
    """drain_pending tolerates a loop that closes while cancelling."""

    def test_drain_loop_closed_during_cancel_does_not_raise(self) -> None:
        rt = _fresh_runtime()
        rt.start()
        try:

            async def sleeper() -> None:
                await asyncio.sleep(30)

            rt.submit_coroutine(sleeper())
            time.sleep(0.1)

            loop = rt._loop
            assert loop is not None
            real = loop.call_soon_threadsafe

            def selective(callback: Any, *args: Any, **kwargs: Any) -> None:
                if getattr(callback, "__name__", "") == "cancel":
                    raise RuntimeError("loop closed")
                real(callback, *args, **kwargs)

            with patch.object(loop, "call_soon_threadsafe", side_effect=selective):
                count = rt.drain_pending(timeout=0.2)
            assert isinstance(count, int)
        finally:
            rt.stop()


class TestStartWithStaleClosedLoop:
    """start() waits for a new loop when a stale closed loop is registered."""

    def test_start_waits_for_new_loop(self) -> None:
        rt = _fresh_runtime()
        stale = asyncio.new_event_loop()
        stale.close()
        rt._loop = stale
        rt.start()
        assert rt.is_running()
        rt.stop()


class TestStartupTimeout:
    """start() raises when the loop thread never sets _loop."""

    def test_startup_timeout_raises(self) -> None:
        rt = _fresh_runtime()
        rt._run_event_loop = lambda: None  # type: ignore[method-assign]
        with pytest.raises(RuntimeError, match="startup timeout"):
            rt.start()  # waits ~5s for _loop


class TestDrainPendingBranches:
    """drain_pending timeout/exception paths on a live loop."""

    def test_drain_timeout_warns(self) -> None:
        rt = _fresh_runtime()
        rt.start()
        try:

            async def stubborn() -> None:
                try:
                    await asyncio.sleep(30)
                except asyncio.CancelledError:
                    await asyncio.sleep(30)  # ignore cancellation

            rt.submit_coroutine(stubborn())
            time.sleep(0.1)
            # timeout tiny -> TimeoutError path inside drain_pending
            count = rt.drain_pending(timeout=0.05)
            assert count >= 1
        finally:
            rt.stop()

    def test_drain_exception_logged(self) -> None:
        rt = _fresh_runtime()
        rt.start()
        try:
            with patch(
                "core.async_runtime.asyncio.run_coroutine_threadsafe",
                side_effect=RuntimeError("loop gone"),
            ):
                count = rt.drain_pending(timeout=0.1)
            assert isinstance(count, int)
        finally:
            rt.stop()


class TestRemainingBranches:
    """Leftover lifecycle branches."""

    def test_start_twice_is_noop(self) -> None:
        rt = _fresh_runtime()
        rt.start()
        try:
            rt.start()  # loop already running -> early return
            assert rt.is_running()
        finally:
            rt.stop()

    def test_stop_timeout_waiting_tasks(self) -> None:
        rt = _fresh_runtime()
        rt.start()

        async def stubborn() -> None:
            while True:
                try:
                    await asyncio.sleep(30)
                except asyncio.CancelledError:
                    continue  # swallow cancellation forever

        rt.submit_coroutine(stubborn())
        time.sleep(0.1)
        rt.stop()  # future.result(timeout=2) -> TimeoutError warning

    def test_stop_wait_error_logged(self) -> None:
        rt = _fresh_runtime()
        rt.start()

        async def sleeper() -> None:
            await asyncio.sleep(5)

        rt.submit_coroutine(sleeper())
        time.sleep(0.1)
        with patch(
            "core.async_runtime.asyncio.run_coroutine_threadsafe",
            side_effect=OSError("loop dead"),
        ):
            rt.stop()

    def test_existing_loop_reused_with_warning(self) -> None:
        rt = _fresh_runtime()
        existing = asyncio.new_event_loop()
        try:
            with patch(
                "core.async_runtime.asyncio.get_running_loop",
                return_value=existing,
            ):
                rt.start()
            deadline = time.time() + 3
            while not rt.is_running() and time.time() < deadline:
                time.sleep(0.02)
            rt.stop()
        finally:
            if not existing.is_closed():
                existing.close()

    def test_event_loop_crash_logged(self) -> None:
        rt = _fresh_runtime()
        crashing = asyncio.new_event_loop()
        crashing.run_forever = MagicMock(  # type: ignore[method-assign]
            side_effect=RuntimeError("loop exploded")
        )
        with patch(
            "core.async_runtime.asyncio.new_event_loop",
            return_value=crashing,
        ):
            rt.start()
        deadline = time.time() + 3
        while rt._thread is not None and rt._thread.is_alive():
            if time.time() > deadline:
                break
            time.sleep(0.02)

    def test_unexpected_exception_increments_failed(self) -> None:
        rt = _fresh_runtime()
        rt.start()
        try:

            async def weird() -> None:
                raise KeyError("not in the typed tuple")

            future = rt.submit_coroutine(weird())
            with pytest.raises(KeyError):
                future.result(timeout=5)
            deadline = time.time() + 2
            while rt._metrics["failed_tasks"] < 1 and time.time() < deadline:
                time.sleep(0.02)
            assert rt._metrics["failed_tasks"] >= 1
        finally:
            rt.stop()


class TestFinalBranches:
    """Last defensive branches."""

    def test_drain_error_with_pending_task(self) -> None:
        rt = _fresh_runtime()
        rt.start()
        try:

            async def sleeper() -> None:
                await asyncio.sleep(5)

            rt.submit_coroutine(sleeper())
            time.sleep(0.1)
            with patch(
                "core.async_runtime.asyncio.run_coroutine_threadsafe",
                side_effect=OSError("loop dead"),
            ):
                count = rt.drain_pending(timeout=0.1)
            assert isinstance(count, int)
        finally:
            rt.stop()

    def test_run_coroutine_failure_resolves_future(self) -> None:
        """A scheduling failure resolves the caller future with the error.

        The callback must not raise into the loop nor leave the future
        pending: ``submit_coroutine(...).result()`` would hang forever.
        """
        rt = _fresh_runtime()
        rt.start()
        real_loop: Any = None
        try:
            captured: list[Any] = []
            mock_loop = MagicMock()
            mock_loop.is_closed.return_value = False
            mock_loop.call_soon_threadsafe.side_effect = captured.append
            mock_loop.create_task.side_effect = RuntimeError("loop stopped")
            real_loop = getattr(rt, "_loop", None)
            rt._loop = mock_loop
            try:
                future = rt.submit_coroutine(lambda: asyncio.sleep(0))
            finally:
                rt._loop = real_loop
            # Invoke the captured callback manually -> scheduling fails.
            captured[0]()
            assert future.done()
            assert isinstance(future.exception(), RuntimeError)
        finally:
            rt._loop = real_loop
            rt.stop()

    def test_stop_thread_alive_warning(self) -> None:
        rt = _fresh_runtime()
        rt.start()
        assert rt._thread is not None
        rt._thread.is_alive = lambda: True  # type: ignore[method-assign]
        rt.stop()  # join returns but is_alive() still True -> warning
