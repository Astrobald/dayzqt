import logging
from collections.abc import Generator
from typing import cast
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtWidgets import QApplication

from gui.common import QtLogHandler


# Fixture to ensure QApplication exists
@pytest.fixture(scope="session")
def qapp() -> Generator[QApplication, None, None]:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield cast(QApplication, app)


def test_log_handler_buffering(qapp: QApplication) -> None:
    """Test that the log handler buffers messages until consumed."""
    handler = QtLogHandler()

    # Create a dummy record
    record1 = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname="test.py",
        lineno=1,
        msg="Log message 1",
        args=(),
        exc_info=None,
    )
    record2 = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname="test.py",
        lineno=2,
        msg="Log message 2",
        args=(),
        exc_info=None,
    )

    # Emit records
    handler.emit(record1)
    handler.emit(record2)

    # Check buffer content indirectly via consume_buffer_formatted
    buffered_logs = handler.consume_buffer_formatted()
    assert len(buffered_logs) == 2
    assert "Log message 1" in buffered_logs[0]
    assert "Log message 2" in buffered_logs[1]

    # Verify buffering is disabled after consumption
    assert handler.log_buffer._buffering is False

    # Emit another record
    record3 = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname="test.py",
        lineno=3,
        msg="Log message 3",
        args=(),
        exc_info=None,
    )
    handler.emit(record3)

    # Check that buffer is empty (since buffering is disabled)
    assert len(handler.log_buffer._buffer) == 0

    # Verify consume_buffer_formatted returns empty list now
    assert handler.consume_buffer_formatted() == []


def test_log_handler_signal_emission(qapp: QApplication) -> None:
    """Test that the log handler emits signals correctly."""
    handler = QtLogHandler()

    # Mock the signal
    mock_slot = MagicMock()
    handler.new_record.connect(mock_slot)

    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname="test.py",
        lineno=1,
        msg="Signal test",
        args=(),
        exc_info=None,
    )

    handler.emit(record)

    # Verify signal was emitted
    mock_slot.assert_called_once()
    args = mock_slot.call_args[0]
    assert "Signal test" in args[0]


def test_log_handler_emit_format_error_runtime_error(qapp: QApplication) -> None:
    """RuntimeError during formatting is silently caught."""
    handler = QtLogHandler()
    mock_slot = MagicMock()
    handler.new_record.connect(mock_slot)

    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname="test.py",
        lineno=1,
        msg="Error test",
        args=(),
        exc_info=None,
    )

    with patch.object(handler, "format", side_effect=RuntimeError("qt deleted")):
        handler.emit(record)
    # Slot should not be called since format failed before emit
    mock_slot.assert_not_called()


def test_log_handler_emit_format_error_attribute_error(qapp: QApplication) -> None:
    """AttributeError during formatting is silently caught."""
    handler = QtLogHandler()

    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname="test.py",
        lineno=1,
        msg="Error test",
        args=(),
        exc_info=None,
    )

    with patch.object(handler, "format", side_effect=AttributeError("no format")):
        handler.emit(record)  # Should not raise


def test_log_handler_close_disconnects_signal(qapp: QApplication) -> None:
    """close() disconnects the new_record signal."""
    handler = QtLogHandler()
    mock_slot = MagicMock()
    handler.new_record.connect(mock_slot)

    handler.close()

    # After close, emitting should not call the slot (signal disconnected)
    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname="test.py",
        lineno=1,
        msg="After close",
        args=(),
        exc_info=None,
    )
    handler.emit(record)
    mock_slot.assert_not_called()


def test_log_handler_close_handles_runtime_error(qapp: QApplication) -> None:
    """close() suppresses RuntimeError from disconnect."""
    handler = QtLogHandler()
    passthrough_cm = MagicMock()
    passthrough_cm.__enter__ = MagicMock(return_value=None)
    passthrough_cm.__exit__ = MagicMock(return_value=False)

    with patch(
        "gui.common.log_handler.contextlib.suppress", return_value=passthrough_cm
    ):
        mock_signal = MagicMock()
        mock_signal.disconnect.side_effect = RuntimeError("outer catch")
        handler.new_record = mock_signal
        handler.close()  # Should not raise — outer except RuntimeError catches it


def test_log_handler_close_handles_type_error(qapp: QApplication) -> None:
    """close() suppresses TypeError from disconnect via contextlib.suppress."""
    handler = QtLogHandler()
    mock_signal = MagicMock()
    mock_signal.disconnect.side_effect = TypeError("type error")
    handler.new_record = mock_signal
    handler.close()  # Should not raise — contextlib.suppress catches TypeError


def test_log_handler_close_without_new_record_attr(qapp: QApplication) -> None:
    """close() handles missing new_record attribute gracefully."""
    handler = QtLogHandler()
    handler_new_record = type(handler).new_record
    del type(handler).new_record
    try:
        handler.close()  # Should not raise
    finally:
        type(handler).new_record = handler_new_record


def test_log_handler_flush_is_noop(qapp: QApplication) -> None:
    """flush() is a no-op and does not raise."""
    handler = QtLogHandler()
    handler.flush()
