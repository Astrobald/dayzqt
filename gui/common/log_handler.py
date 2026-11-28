"""Qt Log Handler - Bridge Between Python Logging and Qt Interface.

Custom logging handler that emits PyQt signals for each log record.
Allows routing Python's logging output to Qt widgets for real-time display.
"""

import contextlib
import logging

from PyQt6.QtCore import QObject, pyqtSignal

from .log_buffer import LogBuffer


class QtLogHandler(logging.Handler, QObject):
    """A custom logging handler that emits a PyQt signal for each log record.

    This allows routing Python's logging output to a Qt widget.
    """

    # Signal to emit log records: emits the formatted log message
    new_record = pyqtSignal(str)

    def __init__(
        self, log_buffer: LogBuffer | None = None, parent: QObject | None = None
    ) -> None:
        """Initialize the handler.

        Args:
            log_buffer: An existing LogBuffer to use. If None, a new one is created.
            parent: Qt parent object.

        """
        logging.Handler.__init__(self)
        QObject.__init__(self, parent)
        # Indicate to logging system that we don't need shutdown cleanup
        self._cleanup_needed = False
        # Prevent logging shutdown from trying to flush/close this handler
        self.flushOnClose = False

        self.log_buffer = log_buffer if log_buffer else LogBuffer()

    def emit(self, record: logging.LogRecord) -> None:
        """Format the log record and emits it through the new_record signal.

        Also buffers it if buffering is active.

        Args:
            record (logging.LogRecord): The log record to process.

        """
        # Buffer the raw record
        self.log_buffer.emit(record)

        # Format and emit signal
        try:
            msg = self.format(record)
            if hasattr(self, "new_record") and self.new_record:
                self.new_record.emit(msg)
        except (RuntimeError, AttributeError):
            # Qt object has been deleted or signal doesn't exist, silently ignore
            pass

    def consume_buffer_formatted(self) -> list[str]:
        """Return the buffered log messages formatted as strings, clears the buffer, and disables further buffering."""
        records = self.log_buffer.consume_records()
        formatted_messages = []
        for record in records:
            formatted_messages.append(self.format(record))
        return formatted_messages

    def flush(self) -> None:
        """Flush any buffered output. For Qt handler, this is a no-op since.

        Qt signals handle delivery asynchronously.
        """

    def close(self) -> None:
        """Close the handler and clean up resources."""
        try:
            if hasattr(self, "new_record"):
                with contextlib.suppress(RuntimeError, TypeError):
                    self.new_record.disconnect()
        except RuntimeError:
            pass
