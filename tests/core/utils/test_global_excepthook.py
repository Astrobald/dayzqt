"""Tests for core.utils.global_excepthook."""

from __future__ import annotations

import asyncio
import logging
import sys
import threading
from typing import Any
from unittest import mock

import pytest

from core.utils.global_excepthook import (
    _asyncio_exception_handler,
    _format_traceback,
    _handle_exception,
    _HookState,
    _is_main_thread,
    _show_user_dialog,
    _sys_excepthook,
    _threading_excepthook,
    install_global_excepthooks,
    uninstall_global_excepthooks,
)


@pytest.fixture(autouse=True)
def reset_hook_state() -> Any:
    """Reset hook state before and after each test."""
    prev = {
        "prev_sys_hook": _HookState.prev_sys_hook,
        "prev_thread_hook": _HookState.prev_thread_hook,
        "prev_loop_handler": _HookState.prev_loop_handler,
        "prev_loop": _HookState.prev_loop,
        "installed": _HookState.installed,
    }
    _HookState.prev_sys_hook = None
    _HookState.prev_thread_hook = None
    _HookState.prev_loop_handler = None
    _HookState.prev_loop = None
    _HookState.installed = False
    yield
    _HookState.prev_sys_hook = prev["prev_sys_hook"]  # type: ignore[assignment]
    _HookState.prev_thread_hook = prev["prev_thread_hook"]  # type: ignore[assignment]
    _HookState.prev_loop_handler = prev["prev_loop_handler"]  # type: ignore[assignment]
    _HookState.prev_loop = prev["prev_loop"]  # type: ignore[assignment]
    _HookState.installed = prev["installed"]  # type: ignore[assignment]


def _make_exc_info() -> tuple[type[Exception], Exception, Any]:
    """Create a real exception with traceback for testing."""
    try:
        raise ValueError("test exception")
    except ValueError as e:
        return type(e), e, e.__traceback__


def _make_excepthook_args() -> threading.ExceptHookArgs:
    """Create a threading.ExceptHookArgs for testing."""
    exc = ValueError("thread error")
    return threading.ExceptHookArgs(
        (type(exc), exc, exc.__traceback__, threading.current_thread())
    )


class TestFormatTraceback:
    """Tests for _format_traceback."""

    def test_format_traceback_returns_string(self) -> None:
        """Test that _format_traceback returns a string."""
        exc_type, exc_value, exc_tb = _make_exc_info()
        result = _format_traceback(exc_type, exc_value, exc_tb)
        assert isinstance(result, str)
        assert "ValueError" in result
        assert "test exception" in result

    def test_format_traceback_with_none_tb(self) -> None:
        """Test _format_traceback with None traceback."""
        try:
            raise ValueError("test")
        except ValueError as e:
            result = _format_traceback(type(e), e, None)
        assert "ValueError" in result

    def test_format_traceback_sanitized_on_failure(self) -> None:
        """Test that _format_traceback falls back on exception in formatting."""
        exc_type, exc_value, exc_tb = _make_exc_info()

        with mock.patch(
            "traceback.format_exception",
            side_effect=RuntimeError("format error"),
        ):
            result = _format_traceback(exc_type, exc_value, exc_tb)

        assert "ValueError" in result
        assert "test exception" in result


class TestIsMainThread:
    """Tests for _is_main_thread."""

    def test_returns_true_on_main_thread(self) -> None:
        """Test that _is_main_thread returns True when on main thread."""
        assert _is_main_thread() is True


class TestShowUserDialog:
    """Tests for _show_user_dialog."""

    def test_show_dialog_with_qt_app(self, qapp: Any) -> None:
        """Test showing dialog when QApplication is available."""
        _show_user_dialog("Error Title", "Error Message", "details")

    def test_show_dialog_logs_when_not_qapp(self) -> None:
        """Test that dialog logs when QCoreApplication is not QApplication."""
        from PyQt6.QtCore import QCoreApplication
        from PyQt6.QtWidgets import QApplication

        real_instance = QCoreApplication.instance()

        # Replace with a non-QApplication object
        fake_instance = mock.MagicMock(spec=QCoreApplication)

        with (
            mock.patch.object(QCoreApplication, "instance", return_value=fake_instance),
            mock.patch.object(
                type(real_instance) if real_instance else QApplication,
                "__instance__",
                create=True,
            ),
        ):
            import core.utils.global_excepthook as ghmod

            with (
                mock.patch.object(ghmod, "_logger") as mock_logger,
                mock.patch("PyQt6.QtWidgets.QMessageBox") as mock_msgbox,
            ):
                _show_user_dialog("Title", "Message", "Details")
                mock_msgbox.assert_not_called()

            mock_logger.error.assert_called_once()

    def test_show_dialog_logs_when_no_qt(self) -> None:
        """Test that dialog falls back to logging when Qt is missing."""
        import core.utils.global_excepthook as ghmod

        with mock.patch.dict(
            sys.modules,
            {
                "PyQt6": None,
                "PyQt6.QtCore": None,
                "PyQt6.QtWidgets": None,
            },
        ):
            with mock.patch.object(ghmod, "_logger") as mock_logger:
                _show_user_dialog("Title", "Message", "Details")

            mock_logger.error.assert_called_once()


class TestHandleException:
    """Tests for _handle_exception."""

    def test_handle_exception_logs_error(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Test that _handle_exception logs the error."""
        exc_type, exc_value, exc_tb = _make_exc_info()

        with caplog.at_level(logging.ERROR, logger="DayZQt.global_excepthook"):
            _handle_exception(exc_type, exc_value, exc_tb, source="main")

        assert "Uncaught exception in main" in caplog.text

    def test_handle_exception_no_dialog_when_show_dialog_false(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Test that no dialog is shown when show_dialog is False."""
        exc_type, exc_value, exc_tb = _make_exc_info()

        with mock.patch(
            "core.utils.global_excepthook._show_user_dialog"
        ) as mock_dialog:
            _handle_exception(
                exc_type,
                exc_value,
                exc_tb,
                source="thread",
                show_dialog=False,
            )

        mock_dialog.assert_not_called()

    def test_handle_exception_no_dialog_when_not_main_thread(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Test that no dialog is shown when not on main thread."""
        exc_type, exc_value, exc_tb = _make_exc_info()

        with (
            mock.patch("core.utils.global_excepthook._show_user_dialog") as mock_dialog,
            mock.patch(
                "core.utils.global_excepthook._is_main_thread",
                return_value=False,
            ),
        ):
            _handle_exception(
                exc_type,
                exc_value,
                exc_tb,
                source="thread",
                show_dialog=True,
            )

        mock_dialog.assert_not_called()


class TestSysExcepthook:
    """Tests for _sys_excepthook."""

    def test_calls_handle_exception(self) -> None:
        """Test that _sys_excepthook calls _handle_exception."""
        exc_type, exc_value, exc_tb = _make_exc_info()

        with (
            mock.patch("core.utils.global_excepthook._handle_exception") as mock_handle,
            mock.patch.object(_HookState, "prev_sys_hook", None),
        ):
            _sys_excepthook(exc_type, exc_value, exc_tb)

        mock_handle.assert_called_once_with(exc_type, exc_value, exc_tb, source="main")

    def test_calls_prev_hook_when_set(self) -> None:
        """Test that the previous sys hook is called if set."""
        exc_type, exc_value, exc_tb = _make_exc_info()

        prev_hook = mock.Mock()
        with (
            mock.patch.object(_HookState, "prev_sys_hook", prev_hook),
            mock.patch("core.utils.global_excepthook._handle_exception"),
        ):
            _sys_excepthook(exc_type, exc_value, exc_tb)

        prev_hook.assert_called_once_with(exc_type, exc_value, exc_tb)

    def test_prev_hook_exception_suppressed(self) -> None:
        """Test that exceptions from prev hook are suppressed."""
        exc_type, exc_value, exc_tb = _make_exc_info()

        prev_hook = mock.Mock(side_effect=ValueError("prev hook error"))
        with (
            mock.patch.object(_HookState, "prev_sys_hook", prev_hook),
            mock.patch("core.utils.global_excepthook._handle_exception"),
        ):
            _sys_excepthook(exc_type, exc_value, exc_tb)


class TestThreadingExcepthook:
    """Tests for _threading_excepthook."""

    def test_calls_handle_exception(self) -> None:
        """Test that _threading_excepthook calls _handle_exception."""
        args = _make_excepthook_args()

        with mock.patch(
            "core.utils.global_excepthook._handle_exception"
        ) as mock_handle:
            _threading_excepthook(args)

        mock_handle.assert_called_once()
        call_kwargs = mock_handle.call_args
        assert call_kwargs.kwargs.get("show_dialog") is False

    def test_thread_name_in_source(self) -> None:
        """Test that thread name appears in the source string."""
        args = _make_excepthook_args()

        with mock.patch(
            "core.utils.global_excepthook._handle_exception"
        ) as mock_handle:
            _threading_excepthook(args)

        call_kwargs = mock_handle.call_args
        source = call_kwargs.kwargs["source"]
        assert "thread" in source

    def test_handles_none_exc_value(self) -> None:
        """Test that None exc_value is handled."""
        args = threading.ExceptHookArgs(
            (ValueError, None, None, threading.current_thread())
        )

        with mock.patch(
            "core.utils.global_excepthook._handle_exception"
        ) as mock_handle:
            _threading_excepthook(args)

        mock_handle.assert_called_once()
        call_args = mock_handle.call_args
        passed_value = call_args.args[1]
        assert isinstance(passed_value, RuntimeError)

    def test_calls_prev_hook_when_set(self) -> None:
        """Test that the previous threading hook is called if set."""
        args = _make_excepthook_args()

        prev_hook = mock.Mock()
        with (
            mock.patch.object(_HookState, "prev_thread_hook", prev_hook),
            mock.patch("core.utils.global_excepthook._handle_exception"),
        ):
            _threading_excepthook(args)

        prev_hook.assert_called_once_with(args)

    def test_prev_hook_exception_suppressed(self) -> None:
        """Test that exceptions from prev thread hook are suppressed."""
        args = _make_excepthook_args()

        prev_hook = mock.Mock(side_effect=ValueError("hook error"))
        with (
            mock.patch.object(_HookState, "prev_thread_hook", prev_hook),
            mock.patch("core.utils.global_excepthook._handle_exception"),
        ):
            _threading_excepthook(args)


class TestAsyncioExceptionHandler:
    """Tests for _asyncio_exception_handler."""

    def test_handles_exception_context(self) -> None:
        """Test handling context with an exception."""
        exc = ValueError("async error")
        context = {"exception": exc, "message": "async task failed"}

        with mock.patch(
            "core.utils.global_excepthook._handle_exception"
        ) as mock_handle:
            _asyncio_exception_handler(mock.MagicMock(), context)

        mock_handle.assert_called_once()
        call_kwargs = mock_handle.call_args
        assert call_kwargs.kwargs.get("show_dialog") is False
        assert "asyncio" in call_kwargs.kwargs["source"]

    def test_handles_no_exception(self) -> None:
        """Test handling context without an exception."""
        context = {"message": "async warning"}

        with (
            mock.patch("core.utils.global_excepthook._logger") as mock_logger,
            mock.patch("core.utils.global_excepthook.safe_error_log"),
        ):
            _asyncio_exception_handler(mock.MagicMock(), context)

        mock_logger.error.assert_not_called()

    def test_handles_none_message(self) -> None:
        """Test handling context with no message."""
        context: dict[str, Any] = {}

        with (
            mock.patch("core.utils.global_excepthook._logger") as mock_logger,
            mock.patch("core.utils.global_excepthook.safe_error_log"),
        ):
            _asyncio_exception_handler(mock.MagicMock(), context)

        mock_logger.error.assert_not_called()

    def test_calls_prev_handler(self) -> None:
        """Test that previous loop handler is called."""
        exc = ValueError("async error")
        context = {"exception": exc}

        loop = mock.MagicMock()
        prev_handler = mock.Mock()
        with (
            mock.patch.object(_HookState, "prev_loop", loop),
            mock.patch.object(_HookState, "prev_loop_handler", prev_handler),
            mock.patch("core.utils.global_excepthook._handle_exception"),
        ):
            _asyncio_exception_handler(loop, context)

        prev_handler.assert_called_once_with(loop, context)

    def test_does_not_call_prev_handler_wrong_loop(self) -> None:
        """Test that prev handler is not called for a different loop."""
        exc = ValueError("async error")
        context = {"exception": exc}

        loop = mock.MagicMock()
        wrong_loop = mock.MagicMock()
        prev_handler = mock.Mock()
        with (
            mock.patch.object(_HookState, "prev_loop", wrong_loop),
            mock.patch.object(_HookState, "prev_loop_handler", prev_handler),
            mock.patch("core.utils.global_excepthook._handle_exception"),
        ):
            _asyncio_exception_handler(loop, context)

        prev_handler.assert_not_called()


class TestInstallUninstall:
    """Tests for install_global_excepthooks and uninstall_global_excepthooks."""

    def test_install_sets_hooks(self) -> None:
        """Test that install sets the sys and threading hooks."""
        install_global_excepthooks()

        assert _HookState.installed is True
        assert sys.excepthook is _sys_excepthook
        assert threading.excepthook is _threading_excepthook

    def test_install_is_idempotent(self) -> None:
        """Test that calling install twice is a no-op."""
        install_global_excepthooks()
        first_sys_hook = sys.excepthook
        first_thread_hook = threading.excepthook

        install_global_excepthooks()

        assert sys.excepthook is first_sys_hook
        assert threading.excepthook is first_thread_hook

    def test_install_saves_prev_hooks(self) -> None:
        """Test that previous hooks are saved."""
        original_sys = sys.excepthook
        original_thread = threading.excepthook

        install_global_excepthooks()

        assert _HookState.prev_sys_hook is original_sys
        assert _HookState.prev_thread_hook is original_thread

    def test_uninstall_restores_hooks(self) -> None:
        """Test that uninstall restores previous hooks."""
        original_sys = sys.excepthook
        original_thread = threading.excepthook

        install_global_excepthooks()
        uninstall_global_excepthooks()

        assert sys.excepthook is original_sys
        assert threading.excepthook is original_thread
        assert _HookState.installed is False

    def test_uninstall_noop_when_not_installed(self) -> None:
        """Test that uninstall is a no-op when not installed."""
        assert _HookState.installed is False

        original_sys = sys.excepthook
        original_thread = threading.excepthook

        uninstall_global_excepthooks()

        assert sys.excepthook is original_sys
        assert threading.excepthook is original_thread

    def test_uninstall_clears_state(self) -> None:
        """Test that uninstall clears all state."""
        install_global_excepthooks()

        assert _HookState.prev_sys_hook is not None
        assert _HookState.prev_thread_hook is not None

        uninstall_global_excepthooks()

        assert _HookState.prev_sys_hook is None
        assert _HookState.prev_thread_hook is None
        assert _HookState.prev_loop is None
        assert _HookState.prev_loop_handler is None

    def test_install_with_running_loop(self) -> None:
        """Test that loop handler is set when an event loop is running."""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        prev_handler = mock.Mock()
        loop.set_exception_handler(prev_handler)

        task_done = asyncio.Event()

        async def _check_loop() -> None:
            _HookState.prev_loop = None
            _HookState.prev_loop_handler = None
            _HookState.installed = False
            install_global_excepthooks()
            assert _HookState.prev_loop is loop
            assert _HookState.prev_loop_handler is prev_handler
            task_done.set()

        try:
            asyncio.set_event_loop(loop)
            loop.run_until_complete(_check_loop())
            loop.run_until_complete(task_done.wait())
        finally:
            asyncio.set_event_loop(None)
            loop.close()

    def test_install_no_loop_available(self) -> None:
        """Test install when no event loop exists."""
        with mock.patch("asyncio.get_event_loop", side_effect=RuntimeError("no loop")):
            install_global_excepthooks()

        assert _HookState.installed is True

    def test_uninstall_restores_loop_handler(self) -> None:
        """Test that uninstall restores the loop exception handler."""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        prev_handler = mock.Mock()
        loop.set_exception_handler(prev_handler)

        task_done = asyncio.Event()

        async def _check_loop() -> None:
            _HookState.prev_loop = None
            _HookState.prev_loop_handler = None
            _HookState.installed = False
            install_global_excepthooks()
            assert _HookState.prev_loop is loop
            task_done.set()

        try:
            asyncio.set_event_loop(loop)
            loop.run_until_complete(_check_loop())
            loop.run_until_complete(asyncio.sleep(0))

            prev_loop_handler = _HookState.prev_loop_handler
            uninstall_global_excepthooks()

            assert loop.get_exception_handler() is prev_loop_handler
        finally:
            asyncio.set_event_loop(None)
            loop.close()

    def test_reinstall_wires_late_created_loop(self) -> None:
        """Second install (after a loop appears) must wire the asyncio handler.

        Production sequence: main.py installs before any loop exists, then
        gui/__init__.py installs again once qasync has created its loop. The
        second call used to be a no-op, leaving asyncio exceptions unwired.
        """
        loop = asyncio.new_event_loop()
        try:
            # First install with no current loop -> asyncio wiring skipped.
            asyncio.set_event_loop(None)
            _HookState.prev_loop = None
            _HookState.prev_loop_handler = None
            _HookState.installed = False
            install_global_excepthooks()
            assert _HookState.prev_loop is None

            # GUI creates its loop and reinstalls -> handler must be wired
            # even though the loop has not started running yet.
            asyncio.set_event_loop(loop)
            install_global_excepthooks()

            assert _HookState.prev_loop is loop
            assert loop.get_exception_handler() is _asyncio_exception_handler
        finally:
            uninstall_global_excepthooks()
            asyncio.set_event_loop(None)
            loop.close()
