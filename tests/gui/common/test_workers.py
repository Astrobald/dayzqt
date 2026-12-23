"""Tests for gui.common.workers."""

from __future__ import annotations

from typing import Any

from PyQt6.QtWidgets import QApplication

from gui.common.workers import GenericWorker


class TestGenericWorker:
    """Tests for GenericWorker."""

    def test_run_success_emits_result(self, qapp: QApplication) -> None:
        captured: list[Any] = []

        def fn() -> int:
            return 42

        worker = GenericWorker(fn, name="test")
        worker.signals.result.connect(lambda r: captured.append(r))
        worker.run()
        assert captured == [42]

    def test_run_emits_error_on_attribute_error(self, qapp: QApplication) -> None:
        captured: list[str] = []

        def fn() -> None:
            raise AttributeError("bad attr")

        worker = GenericWorker(fn)
        worker.signals.error.connect(lambda e: captured.append(e))
        worker.run()
        assert len(captured) == 1
        assert "bad attr" in captured[0]

    def test_run_emits_error_on_value_error(self, qapp: QApplication) -> None:
        captured: list[str] = []

        def fn() -> None:
            raise ValueError("bad value")

        worker = GenericWorker(fn)
        worker.signals.error.connect(lambda e: captured.append(e))
        worker.run()
        assert len(captured) == 1
        assert "bad value" in captured[0]

    def test_run_emits_error_on_oserror(self, qapp: QApplication) -> None:
        captured: list[str] = []

        def fn() -> None:
            raise OSError("disk full")

        worker = GenericWorker(fn)
        worker.signals.error.connect(lambda e: captured.append(e))
        worker.run()
        assert len(captured) == 1

    def test_run_pops_name_kwarg(self, qapp: QApplication) -> None:
        captured: list[Any] = []
        worker = GenericWorker(lambda **kw: captured.append(kw), name="worker1")
        worker.run()
        assert len(captured) == 1
        assert "name" not in captured[0]

    def test_run_unexpected_exception_emits_error(self, qapp: QApplication) -> None:
        captured: list[str] = []

        def fn() -> None:
            raise RuntimeError("unexpected")

        worker = GenericWorker(fn)
        worker.signals.error.connect(lambda e: captured.append(e))
        worker.run()
        assert len(captured) == 1
        assert "unexpected" in captured[0]


class TestGenericWorkerCancellation:
    """Cancellation handling for GenericWorker."""

    def test_run_cancelled_before_start_emits_finished(
        self, qapp: QApplication
    ) -> None:
        import threading

        from gui.common.workers import GenericWorker

        cancel_event = threading.Event()
        cancel_event.set()
        worker = GenericWorker(lambda: None, cancel_event=cancel_event, name="t")
        finished: list[Any] = []
        worker.signals.finished.connect(lambda _r: finished.append(_r))
        worker.run()
        assert finished == [None]

    def test_cancelled_during_run_emits_finished(self, qapp: QApplication) -> None:
        import threading

        cancel_event = threading.Event()

        def fn() -> None:
            cancel_event.set()

        worker = GenericWorker(fn, cancel_event=cancel_event, name="t")
        finished: list[Any] = []
        worker.signals.finished.connect(lambda _r: finished.append(_r))
        worker.run()
        assert finished == [None]
