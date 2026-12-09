"""Log Buffer - Startup Log Capture Handler.

A logging handler that buffers log records in memory before the GUI console
is ready. Captures startup logs for later display in the console widget,
ensuring no log messages are lost during application initialization.

This is particularly useful during Qt application startup where the console
widget may not be available immediately, allowing logs to be captured and
displayed once the GUI is fully initialized.
"""

import logging
import threading


class LogBuffer(logging.Handler):
    """A logging handler that buffers log records in memory.

    Used to capture logs before the GUI console is ready.
    """

    def __init__(self, capacity: int = 1000):
        """Initialize the LogBuffer."""
        super().__init__()
        self.capacity = capacity
        self._buffer: list[logging.LogRecord] = []
        self._buffering = True
        # emit() runs on logging threads while consume_records() runs on
        # the startup thread; without a lock a record appended between
        # the copy and the clear in consume_records() would be lost.
        self._lock = threading.Lock()

    def emit(self, record: logging.LogRecord) -> None:
        """Store the log record in the buffer."""
        with self._lock:
            if self._buffering:
                if len(self._buffer) >= self.capacity:
                    self._buffer.pop(0)  # Remove oldest if full
                self._buffer.append(record)

    def consume_records(self) -> list[logging.LogRecord]:
        """Return all buffered records, clear the buffer, and stop buffering."""
        with self._lock:
            records = list(self._buffer)
            self._buffer.clear()
            self._buffering = False
            return records
