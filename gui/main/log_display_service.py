"""Log display service for MainWindow.

Provides an interface for appending log messages to the main window's
console widget.
"""

from typing import Any

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class LogDisplayService:
    """Simple log display service for MainWindow.

    Provides an interface for appending log messages to the main window's
    console widget.

    Args:
        main_window: The main window instance to display logs in.

    """

    def __init__(self, main_window: Any) -> None:
        """Initialize the log display service.

        Args:
            main_window: The main window instance to display logs in.

        """
        self.main_window = main_window

    def append_log(self, msg: str) -> None:
        """Append a log message to the console widget.

        Args:
            msg: The log message to append.

        """
        self.main_window.append_log(msg)

    def set_text_browser(self, text_browser: Any) -> None:
        """Not needed for MainWindow implementation.

        Args:
            text_browser: Text browser widget (unused).

        """
