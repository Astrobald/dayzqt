"""Tests for gui.common.workers."""

from __future__ import annotations

from typing import Any

from PyQt6.QtWidgets import QApplication

from gui.common.workers import GenericWorker, WorkerSignals


class TestWorkerSignals:
    """Tests for WorkerSignals."""

    def test_signals_exist(self, qapp: QApplication) -> None:
        signals = WorkerSignals()
        assert hasattr(signals, "finished")
        assert hasattr(signals, "error")
        assert hasattr(signals, "result")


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
