"""Qt-based GUI implementation for DayZQt.

The module stays a thin facade: the frontend registry lives in
:mod:`gui.bootstrap` and the Qt bootstrap helpers live in dedicated
modules (:mod:`gui.qt_app`, :mod:`gui.qt_display`, :mod:`gui.qt_messages`,
:mod:`gui.app_logging`).
"""

from .bootstrap import list_frontends, resolve
from .qt_app import main_qt
from .qt_display import detect_and_configure_display_server
from .qt_messages import install_qt_message_handler

__all__ = [
    "detect_and_configure_display_server",
    "install_qt_message_handler",
    "list_frontends",
    "main_qt",
    "resolve",
]
