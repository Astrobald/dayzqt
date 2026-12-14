"""Tests for the gui_thread_safe decorator."""

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from gui.common.gui_thread_safe import gui_thread_safe


def _emit_immediately(payload: Any) -> None:
    """Simulate the invoker delivering a payload synchronously."""
    func, future = payload
    try:
        future.set_result(func())
    except Exception as e:
        future.set_exception(e)


def _mock_invoker() -> MagicMock:
    """Return a mock invoker whose signal executes payloads at once."""
    invoker = MagicMock()
    invoker.call_ready.emit.side_effect = _emit_immediately
    return invoker


class TestGuiThreadSafe:
    """Tests for the gui_thread_safe decorator."""

    def test_no_qapp_executes_directly(self) -> None:
        """When QApplication.instance() returns None, method runs directly."""

        @gui_thread_safe
        def dummy(self: Any) -> str:
            return "direct"

        with patch(
            "gui.common.gui_thread_safe.QApplication.instance",
            return_value=None,
        ):
            assert dummy(None) == "direct"

    def test_already_in_gui_thread_executes_directly(self) -> None:
        """When already in the GUI thread, method runs directly."""

        @gui_thread_safe
        def dummy(self: Any, x: int) -> int:
            return x * 2

        mock_app = MagicMock()
        gui_thread = MagicMock()
        mock_app.thread.return_value = gui_thread

        with (
            patch(
                "gui.common.gui_thread_safe.QApplication.instance",
                return_value=mock_app,
            ),
            patch(
                "PyQt6.QtCore.QThread.currentThread",
                return_value=gui_thread,
            ),
        ):
            assert dummy(None, 21) == 42

    def test_queues_to_gui_thread_executes_via_invoker(self) -> None:
        """When not in GUI thread, method is queued via the invoker signal."""

        @gui_thread_safe
        def dummy(self: Any, x: int) -> int:
            return x * 2

        mock_app = MagicMock()
        gui_thread = MagicMock()
        mock_app.thread.return_value = gui_thread

        with (
            patch(
                "gui.common.gui_thread_safe.QApplication.instance",
                return_value=mock_app,
            ),
            patch(
                "PyQt6.QtCore.QThread.currentThread",
                return_value=MagicMock(),
            ),
            patch(
                "gui.common.gui_thread_safe.get_invoker",
                return_value=_mock_invoker(),
            ),
        ):
            assert dummy(None, 21) == 42

    def test_queues_future_exception_propagates(self) -> None:
        """Exception in execute_in_gui is set on the future and re-raised."""

        @gui_thread_safe
        def dummy(self: Any) -> str:
            raise ValueError("from gui thread")

        mock_app = MagicMock()
        gui_thread = MagicMock()
        mock_app.thread.return_value = gui_thread

        with (
            patch(
                "gui.common.gui_thread_safe.QApplication.instance",
                return_value=mock_app,
            ),
            patch(
                "PyQt6.QtCore.QThread.currentThread",
                return_value=MagicMock(),
            ),
            patch(
                "gui.common.gui_thread_safe.get_invoker",
                return_value=_mock_invoker(),
            ),
            pytest.raises(ValueError, match="from gui thread"),
        ):
            dummy(None)

    def test_fallback_on_attribute_error(self) -> None:
        """AttributeError in the try block triggers fallback to direct execution."""

        @gui_thread_safe
        def dummy(self: Any) -> str:
            return "fallback"

        with patch(
            "gui.common.gui_thread_safe.QApplication.instance",
            side_effect=AttributeError("no qapp"),
        ):
            assert dummy(None) == "fallback"

    def test_fallback_on_runtime_error(self) -> None:
        """RuntimeError in the try block triggers fallback to direct execution."""

        @gui_thread_safe
        def dummy(self: Any) -> str:
            return "fallback"

        with patch(
            "gui.common.gui_thread_safe.QApplication.instance",
            side_effect=RuntimeError("runtime issue"),
        ):
            assert dummy(None) == "fallback"

    def test_fallback_on_os_error(self) -> None:
        """OSError in the try block triggers fallback to direct execution."""

        @gui_thread_safe
        def dummy(self: Any) -> str:
            return "fallback"

        with patch(
            "gui.common.gui_thread_safe.QApplication.instance",
            side_effect=OSError("os issue"),
        ):
            assert dummy(None) == "fallback"

    def test_fallback_on_value_error(self) -> None:
        """ValueError in the try block triggers fallback to direct execution."""

        @gui_thread_safe
        def dummy(self: Any) -> str:
            return "fallback"

        with patch(
            "gui.common.gui_thread_safe.QApplication.instance",
            side_effect=ValueError("value issue"),
        ):
            assert dummy(None) == "fallback"

    def test_fallback_on_type_error(self) -> None:
        """TypeError in the try block triggers fallback to direct execution."""

        @gui_thread_safe
        def dummy(self: Any) -> str:
            return "fallback"

        with patch(
            "gui.common.gui_thread_safe.QApplication.instance",
            side_effect=TypeError("type issue"),
        ):
            assert dummy(None) == "fallback"

    def test_preserves_function_metadata(self) -> None:
        """The decorator preserves the wrapped function's name and docstring."""

        @gui_thread_safe
        def dummy(self: Any) -> str:
            """My docstring."""
            return "result"

        assert dummy.__name__ == "dummy"
        assert dummy.__doc__ == "My docstring."

    def test_passes_args_and_kwargs(self) -> None:
        """Args and kwargs are forwarded to the wrapped method."""

        @gui_thread_safe
        def dummy(self: Any, a: int, b: int, *, multiplier: int = 1) -> int:
            return (a + b) * multiplier

        with patch(
            "gui.common.gui_thread_safe.QApplication.instance",
            return_value=None,
        ):
            assert dummy(None, 3, 4, multiplier=10) == 70

    def test_future_exception_caught_by_catch_block(self) -> None:
        """Exceptions other than the listed ones in execute_in_gui propagate."""

        @gui_thread_safe
        def dummy(self: Any) -> str:
            raise KeyError("unexpected")

        mock_app = MagicMock()
        gui_thread = MagicMock()
        mock_app.thread.return_value = gui_thread

        with (
            patch(
                "gui.common.gui_thread_safe.QApplication.instance",
                return_value=mock_app,
            ),
            patch(
                "PyQt6.QtCore.QThread.currentThread",
                return_value=MagicMock(),
            ),
            patch(
                "gui.common.gui_thread_safe.get_invoker",
                return_value=_mock_invoker(),
            ),
            pytest.raises(KeyError),
        ):
            # KeyError is caught by the invoker's broad boundary and set on
            # the future, which re-raises it for the caller.
            dummy(None)


class TestSingleShot:
    """Tests for the single_shot helper."""

    def test_schedules_callback_with_delay(self) -> None:
        """single_shot forwards the delay and a callable to QTimer.singleShot."""
        from gui.common.gui_thread_safe import single_shot

        def callback() -> None:
            pass

        with patch("PyQt6.QtCore.QTimer.singleShot") as mock_single_shot:
            single_shot(250, callback)

        mock_single_shot.assert_called_once()
        delay, func = mock_single_shot.call_args.args
        assert delay == 250
        func()

    def test_callable_without_qobject_is_not_wrapped(self) -> None:
        """Callbacks reaching no QObject are passed through unchanged."""
        from gui.common.gui_thread_safe import single_shot

        def callback() -> None:
            pass

        with patch("PyQt6.QtCore.QTimer.singleShot") as mock_single_shot:
            single_shot(0, callback)

        assert mock_single_shot.call_args.args[1] is callback

    def test_guard_raises_deleted_receiver_error(self, qapp: Any) -> None:
        """guard_deleted_qobjects raises the dedicated sentinel type."""
        from PyQt6.QtCore import QEvent
        from PyQt6.QtWidgets import QWidget

        from gui.common.gui_thread_safe import (
            DeletedReceiverError,
            guard_deleted_qobjects,
        )

        receiver = QWidget()

        def callback() -> None:
            receiver.isVisible()

        guarded = guard_deleted_qobjects(callback)
        receiver.deleteLater()
        qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qapp.processEvents()

        with pytest.raises(DeletedReceiverError):
            guarded()
        # Backward compatible: catchable as a plain RuntimeError too.
        assert issubclass(DeletedReceiverError, RuntimeError)

    def test_skips_callback_when_receiver_deleted(self, qapp: Any) -> None:
        """A callback capturing a destroyed QObject is skipped, not invoked."""
        from PyQt6.QtCore import QEvent
        from PyQt6.QtWidgets import QWidget
        from PyQt6.sip import isdeleted

        from gui.common.gui_thread_safe import single_shot

        receiver = QWidget()
        called: list[bool] = []

        def callback() -> None:
            called.append(True)

        def wrapper() -> None:
            # receiver is reachable through this closure cell
            receiver.isVisible()
            callback()

        with patch("PyQt6.QtCore.QTimer.singleShot") as mock_single_shot:
            single_shot(0, wrapper)

        func = mock_single_shot.call_args.args[1]
        receiver.deleteLater()
        qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qapp.processEvents()
        assert isdeleted(receiver)

        func()
        assert called == []

    def test_invokes_callback_when_receiver_alive(self, qapp: Any) -> None:
        """A callback capturing a live QObject runs normally."""
        from PyQt6.QtWidgets import QWidget

        from gui.common.gui_thread_safe import single_shot

        receiver = QWidget()
        called: list[bool] = []

        def wrapper() -> None:
            receiver.isVisible()
            called.append(True)

        with patch("PyQt6.QtCore.QTimer.singleShot") as mock_single_shot:
            single_shot(0, wrapper)

        mock_single_shot.call_args.args[1]()
        assert called == [True]
        receiver.deleteLater()


class TestInvokerWorkerFirstCreation:
    """Regression: an invoker first created on a worker thread must deliver."""

    def test_marshal_from_worker_delivers(self, qapp: Any, qtbot: Any) -> None:
        """Marshal from a worker thread reaches the GUI thread.

        Creating the shared invoker on the worker thread and moving it to
        the GUI thread used to break queued delivery entirely (the
        pre-move connection never fired); get_invoker reconnects after
        the move.
        """
        import threading

        import gui.common.gui_thread_safe as gts

        previous = gts._invoker
        gts._invoker = None
        delivered: list[bool] = []
        try:

            def _call() -> None:
                gts.marshal_to_gui_thread(lambda: delivered.append(True))

            thread = threading.Thread(target=_call)
            thread.start()
            thread.join(timeout=10)
            qtbot.waitUntil(lambda: delivered == [True], timeout=5000)
        finally:
            gts._invoker = previous
