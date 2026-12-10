"""Unit tests for gui.common.background_worker (Worker, TaskExecutor, etc.)."""

from __future__ import annotations

import threading
from collections.abc import Generator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from core.utils.signal_manager import SignalManager
from gui.common.background_worker import (
    TaskExecutor,
    ThreadMonitor,
    Worker,
    WorkerSignals,
    managed_worker,
)


@pytest.fixture(autouse=True)
def reset_signal_manager() -> Generator[None, None, None]:
    """Reset the SignalManager singleton around each test."""
    SignalManager.reset()
    yield
    SignalManager.reset()


def _simple_fn(x: int = 0) -> int:
    return x + 1


@pytest.mark.qt_test
class TestManagedWorker:
    """Tests for the managed_worker context manager."""

    def test_registers_and_unregisters(self, qapp: Any) -> None:
        signals = WorkerSignals()
        with managed_worker("w1", signals):
            assert SignalManager().get_signals("w1") is signals
        assert SignalManager().get_signals("w1") is None

    def test_reregisters_when_signals_differ(self, qapp: Any) -> None:
        """Signals already registered under the id are replaced."""
        old = WorkerSignals()
        SignalManager().register_signals("w2", old)
        new = WorkerSignals()
        with managed_worker("w2", new):
            assert SignalManager().get_signals("w2") is new
        assert SignalManager().get_signals("w2") is None

    def test_unregisters_on_exception(self, qapp: Any) -> None:
        signals = WorkerSignals()
        with pytest.raises(RuntimeError), managed_worker("w3", signals):
            raise RuntimeError("boom")
        assert SignalManager().get_signals("w3") is None


@pytest.mark.qt_test
class TestWorkerInit:
    """Worker.__init__ argument handling and signal registration."""

    def test_default_name_from_fn(self, qapp: Any) -> None:
        worker = Worker(_simple_fn)
        assert "Simple Fn" in worker._worker_id

    def test_explicit_name_kwarg(self, qapp: Any) -> None:
        worker = Worker(_simple_fn, name="My Task")
        assert "My Task" in worker._worker_id

    def test_timeout_kwarg(self, qapp: Any) -> None:
        worker = Worker(_simple_fn, timeout=5)
        assert worker._timeout == 5

    def test_cancel_event_passthrough(self, qapp: Any) -> None:
        event = threading.Event()
        worker = Worker(_simple_fn, cancel_event=event)
        assert worker._cancel_event is event

    def test_cancellation_token_alias(self, qapp: Any) -> None:
        event = threading.Event()
        worker = Worker(_simple_fn, cancellation_token=event)
        assert worker._cancel_event is event

    def test_cancelled_alias(self, qapp: Any) -> None:
        event = threading.Event()
        worker = Worker(_simple_fn, cancelled=event)
        assert worker._cancel_event is event

    def test_non_event_cancel_creates_new(self, qapp: Any) -> None:
        worker = Worker(_simple_fn, cancel_event="not-an-event")
        assert isinstance(worker._cancel_event, threading.Event)

    def test_progress_callback_injected(self, qapp: Any) -> None:
        def fn_with_progress(progress_callback: Any = None) -> None:
            pass

        worker = Worker(fn_with_progress)
        assert worker.kwargs["progress_callback"] == worker.signals.progress

    def test_cancel_event_injected_for_named_param(self, qapp: Any) -> None:
        def fn_with_cancel(cancel_event: Any = None) -> None:
            pass

        worker = Worker(fn_with_cancel)
        assert worker.kwargs["cancel_event"] is worker._cancel_event

    def test_cancel_param_prefers_cancel_event(self, qapp: Any) -> None:
        def fn_multi(
            cancel_event: Any = None,
            cancellation_token: Any = None,
            cancelled: Any = None,
        ) -> None:
            pass

        worker = Worker(fn_multi)
        assert "cancel_event" in worker.kwargs
        assert "cancellation_token" not in worker.kwargs

    def test_cancellation_token_param(self, qapp: Any) -> None:
        def fn_token(cancellation_token: Any = None) -> None:
            pass

        worker = Worker(fn_token)
        assert worker.kwargs["cancellation_token"] is worker._cancel_event
        assert "cancel_event" not in worker.kwargs

    def test_cancelled_param(self, qapp: Any) -> None:
        def fn_cancelled(cancelled: Any = None) -> None:
            pass

        worker = Worker(fn_cancelled)
        assert worker.kwargs["cancelled"] is worker._cancel_event

    def test_var_keyword_gets_cancel_event(self, qapp: Any) -> None:
        def fn_kwargs(**kwargs: Any) -> None:
            pass

        worker = Worker(fn_kwargs)
        assert worker.kwargs["cancel_event"] is worker._cancel_event
        assert worker.kwargs["progress_callback"] == worker.signals.progress

    def test_no_injection_without_matching_params(self, qapp: Any) -> None:
        def fn_plain(x: int) -> int:
            return x

        worker = Worker(fn_plain)
        assert "progress_callback" not in worker.kwargs
        assert "cancel_event" not in worker.kwargs

    def test_signature_failure_defaults(self, qapp: Any) -> None:
        """Builtins without signatures get both injections (except branch)."""
        worker = Worker(vars)
        assert worker.kwargs["progress_callback"] == worker.signals.progress
        assert "cancel_event" in worker.kwargs

    def test_all_workers_register(self, qapp: Any) -> None:
        """Registration is unbounded: every worker lands in the registry."""
        workers = [Worker(_simple_fn, name=f"W{i}") for i in range(10)]
        assert SignalManager().active_worker_count() == 10
        for worker in workers:
            assert SignalManager().get_signals(worker._worker_id) is worker.signals


@pytest.mark.qt_test
class TestWorkerCancel:
    """cancel() / is_cancelled()."""

    def test_cancel_sets_event(self, qapp: Any) -> None:
        worker = Worker(_simple_fn)
        assert worker.is_cancelled() is False
        worker.cancel()
        assert worker.is_cancelled() is True

    def test_external_event_reflects(self, qapp: Any) -> None:
        event = threading.Event()
        worker = Worker(_simple_fn, cancel_event=event)
        event.set()
        assert worker.is_cancelled() is True


@pytest.mark.qt_test
class TestWorkerRun:
    """Worker.run() execution paths."""

    def _collect(self, worker: Worker) -> dict[str, list[Any]]:
        out: dict[str, list[Any]] = {"result": [], "error": [], "progress": []}
        worker.signals.result.connect(out["result"].append)
        worker.signals.error.connect(out["error"].append)
        worker.signals.progress.connect(out["progress"].append)
        return out

    def test_run_emits_result(self, qapp: Any) -> None:
        worker = Worker(_simple_fn, 41)
        out = self._collect(worker)
        worker.run()
        assert out["result"] == [42]
        assert out["error"] == []

    def test_run_emits_error_on_exception(self, qapp: Any) -> None:
        def boom() -> None:
            raise ValueError("kaput")

        worker = Worker(boom)
        out = self._collect(worker)
        worker.run()
        assert out["result"] == []
        assert len(out["error"]) == 1
        exctype, _value, tb_str = out["error"][0]
        assert exctype is ValueError
        assert "kaput" in tb_str

    def test_run_cancelled_before_execution(self, qapp: Any) -> None:
        event = threading.Event()
        event.set()
        called = []

        def fn() -> None:
            called.append(True)

        worker = Worker(fn, cancel_event=event)
        out = self._collect(worker)
        worker.run()
        # fn still runs (cooperative cancellation) but result is discarded.
        assert out["result"] == []

    def test_run_fn_sets_cancel_discards_result(self, qapp: Any) -> None:
        def fn(cancel_event: threading.Event) -> int:
            cancel_event.set()
            return 99

        worker = Worker(fn)
        out = self._collect(worker)
        worker.run()
        assert out["result"] == []

    def test_run_fn_raises_while_cancelled_no_error(self, qapp: Any) -> None:
        def fn(cancel_event: threading.Event) -> None:
            cancel_event.set()
            raise RuntimeError("late failure")

        worker = Worker(fn)
        out = self._collect(worker)
        worker.run()
        assert out["error"] == []
        assert out["result"] == []

    def test_run_shutdown_before_start(self, qapp: Any) -> None:
        SignalManager().request_shutdown()
        called = []
        worker = Worker(lambda: called.append(True))
        worker.run()
        assert called == []

    def test_cancel_safety_net(self, qapp: Any) -> None:
        """_cancel() (timeout path) delegates to cancel()."""
        worker = Worker(_simple_fn)
        worker._cancel()
        assert worker.is_cancelled() is True

    def test_run_shutdown_between_checks(self, qapp: Any) -> None:
        """Shutdown requested after entry check but inside managed_worker."""
        worker = Worker(_simple_fn)
        out = self._collect(worker)
        # First in-context check -> False, pre-execution check -> True.
        with patch.object(
            SignalManager,
            "is_shutdown_requested",
            side_effect=[False, True],
        ):
            worker.run()
        assert out["result"] == []

    def test_run_shutdown_during_managed(self, qapp: Any) -> None:
        """Shutdown requested after start but before fn execution."""
        sm = SignalManager()

        def fn() -> int:
            sm.request_shutdown()
            return 1

        # First run: shutdown requested inside fn -> result still emitted
        # (cancel check only). Second worker sees shutdown at entry.
        worker1 = Worker(fn)
        out1 = self._collect(worker1)
        worker1.run()
        assert out1["result"] == [1]

        worker2 = Worker(_simple_fn)
        out2 = self._collect(worker2)
        worker2.run()
        assert out2["result"] == []

    def test_unregisters_after_run(self, qapp: Any) -> None:
        worker = Worker(_simple_fn)
        worker_id = worker._worker_id
        assert SignalManager().get_signals(worker_id) is worker.signals
        worker.run()
        assert SignalManager().get_signals(worker_id) is None

    def test_finished_signal_emitted(self, qapp: Any) -> None:
        worker = Worker(_simple_fn)
        finished: list[bool] = []
        worker.signals.finished.connect(lambda: finished.append(True))
        worker.run()
        assert finished == [True]

    def test_shutdown_before_start_still_finishes_and_unregisters(
        self, qapp: Any
    ) -> None:
        """Pre-start shutdown goes through managed_worker cleanup."""
        worker = Worker(_simple_fn)
        finished: list[bool] = []
        worker.signals.finished.connect(lambda: finished.append(True))
        SignalManager().request_shutdown()

        worker.run()

        assert finished == [True]
        assert SignalManager().get_signals(worker._worker_id) is None


@pytest.mark.qt_test
class TestTaskExecutor:
    """TaskExecutor.submit / submit_task routing."""

    def test_submit_blocking_uses_threadpool(self, qapp: Any) -> None:
        with patch("gui.common.background_worker.QThreadPool.globalInstance") as pool:
            pool.return_value = MagicMock()
            worker = TaskExecutor.submit(_simple_fn, 1)
        assert isinstance(worker, Worker)
        pool.return_value.start.assert_called_once_with(worker)

    def test_submit_blocking_pool_none(self, qapp: Any) -> None:
        with patch(
            "gui.common.background_worker.QThreadPool.globalInstance",
            return_value=None,
        ):
            worker = TaskExecutor.submit(_simple_fn, 1)
        assert isinstance(worker, Worker)

    def test_submit_network_io_uses_async_runtime(self, qapp: Any) -> None:
        async def coro_fn() -> int:
            return 7

        with patch(
            "core.async_runtime.async_runtime.submit_coroutine",
            return_value="submitted",
        ) as submit:
            result = TaskExecutor.submit(coro_fn, is_network_io=True)
        assert result == "submitted"
        submit.assert_called_once()

    def test_submit_task_alias(self, qapp: Any) -> None:
        with patch("gui.common.background_worker.QThreadPool.globalInstance") as pool:
            pool.return_value = MagicMock()
            worker = TaskExecutor.submit_task(_simple_fn, 3)
        assert isinstance(worker, Worker)


@pytest.mark.qt_test
class TestThreadMonitor:
    """ThreadMonitor.update emits active worker count."""

    def test_update_emits_count(self, qapp: Any) -> None:
        monitor = ThreadMonitor()
        received: list[int] = []
        monitor.worker_count_changed.connect(received.append)
        monitor.update()
        assert received == [0]

    def test_update_emits_registered_count(self, qapp: Any) -> None:
        Worker(_simple_fn)
        monitor = ThreadMonitor()
        received: list[int] = []
        monitor.worker_count_changed.connect(received.append)
        monitor.update()
        assert received == [1]
