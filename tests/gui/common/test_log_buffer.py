"""Tests for LogBuffer."""

from __future__ import annotations

import logging
import threading

from gui.common.log_buffer import LogBuffer


def _make_record(msg: str = "test") -> logging.LogRecord:
    return logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname="test.py",
        lineno=1,
        msg=msg,
        args=(),
        exc_info=None,
    )


class TestLogBuffer:
    """Tests for LogBuffer."""

    def test_buffering_enabled_by_default(self) -> None:
        """Buffering is enabled on init."""
        buf = LogBuffer()
        assert buf._buffering is True
        assert len(buf._buffer) == 0

    def test_custom_capacity(self) -> None:
        """Custom capacity is stored."""
        buf = LogBuffer(capacity=10)
        assert buf.capacity == 10

    def test_emit_stores_record(self) -> None:
        """Emitted records are stored in the buffer."""
        buf = LogBuffer()
        record = _make_record("hello")
        buf.emit(record)
        assert len(buf._buffer) == 1
        assert buf._buffer[0] is record

    def test_emit_multiple_records(self) -> None:
        """Multiple records are stored in order."""
        buf = LogBuffer()
        buf.emit(_make_record("first"))
        buf.emit(_make_record("second"))
        buf.emit(_make_record("third"))
        assert len(buf._buffer) == 3
        assert buf._buffer[0].msg == "first"
        assert buf._buffer[2].msg == "third"

    def test_capacity_overflow_removes_oldest(self) -> None:
        """Buffer at capacity pops the oldest record."""
        buf = LogBuffer(capacity=2)
        buf.emit(_make_record("first"))
        buf.emit(_make_record("second"))
        buf.emit(_make_record("third"))
        assert len(buf._buffer) == 2
        assert buf._buffer[0].msg == "second"
        assert buf._buffer[1].msg == "third"

    def test_consume_records_returns_and_clears(self) -> None:
        """consume_records returns all records and clears buffer."""
        buf = LogBuffer()
        record1 = _make_record("first")
        record2 = _make_record("second")
        buf.emit(record1)
        buf.emit(record2)

        records = buf.consume_records()

        assert len(records) == 2
        assert records[0] is record1
        assert records[1] is record2
        assert len(buf._buffer) == 0
        assert buf._buffering is False

    def test_consume_after_buffering_disabled_stores_nothing(self) -> None:
        """After consume, new emits don't store records."""
        buf = LogBuffer()
        buf.emit(_make_record("first"))
        buf.consume_records()

        buf.emit(_make_record("second"))

        assert len(buf._buffer) == 0
        assert buf._buffering is False

    def test_consume_empty_buffer(self) -> None:
        """Consuming an empty buffer returns empty list."""
        buf = LogBuffer()
        records = buf.consume_records()
        assert records == []
        assert buf._buffering is False

    def test_concurrent_emit_loses_nothing(self) -> None:
        """Records emitted from several threads all survive consume."""
        buf = LogBuffer(capacity=1000)

        def emit_many(prefix: str) -> None:
            for i in range(100):
                buf.emit(_make_record(f"{prefix}-{i}"))

        threads = [
            threading.Thread(target=emit_many, args=(f"t{n}",)) for n in range(4)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)

        records = buf.consume_records()
        assert len(records) == 400
