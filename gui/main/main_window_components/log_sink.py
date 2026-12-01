"""Log sink for MainWindow.

Owns the pre-console message queue: log lines arriving before the console
tab exists are buffered and flushed once it does. The host widget provides
a ``tabs`` getter returning its ``QTabWidget`` (or ``None``).
"""

from collections.abc import Callable

from PyQt6.QtWidgets import QTabWidget

from gui.common.console_widget import ConsoleWidget


class LogSink:
    """Buffers log messages until a ConsoleWidget tab is available.

    Attributes:
        queue: Buffered messages; exposed so hosts/tests can inspect or
            seed it directly.

    """

    def __init__(self, get_tabs: Callable[[], QTabWidget | None]) -> None:
        """Initialize the sink.

        Args:
            get_tabs: Callable returning the host's tab widget, or ``None``
                before the UI shell exists.

        """
        self._get_tabs = get_tabs
        self.queue: list[str] = []

    def _find_console(self) -> ConsoleWidget | None:
        """Return the first ConsoleWidget among the tabs, if any."""
        tabs = self._get_tabs()
        if tabs is None:
            return None
        for i in range(tabs.count()):
            widget = tabs.widget(i)
            if isinstance(widget, ConsoleWidget):
                return widget
        return None

    def append(self, msg: str) -> None:
        """Append ``msg`` to the console, buffering it when none exists."""
        console = self._find_console()
        if console is not None:
            console.append_log(msg)
        else:
            self.queue.append(msg)

    def flush(self) -> None:
        """Deliver buffered messages to the console, keeping them if absent."""
        if not self.queue:
            return
        console = self._find_console()
        if console is None:
            return
        for msg in self.queue:
            console.append_log(msg)
        self.queue.clear()
