"""Qt message handler installation for the Qt frontend."""

from __future__ import annotations

import sys


def install_qt_message_handler() -> None:
    """Install a custom Qt message handler to filter noisy debug messages.

    Suppresses qt.qpa.* debug messages while allowing warnings and errors through.
    This must be called before creating QApplication.
    """
    from PyQt6.QtCore import QMessageLogContext, QtMsgType, qInstallMessageHandler

    # Store the original handler so we can delegate to it
    original_handler = qInstallMessageHandler(None)

    def qt_message_handler(
        msg_type: QtMsgType, log_context: QMessageLogContext, message: str | None
    ) -> None:
        """Filter Qt debug messages to reduce log pollution.

        Args:
            msg_type: Type of Qt message (Debug, Warning, Critical, Fatal)
            log_context: Context information (category, file, line, etc.)
            message: The actual message text (can be None)

        """
        category = log_context.category if log_context.category else ""
        message_text = message or ""

        # Only filter debug messages from qt.qpa category
        if msg_type == QtMsgType.QtDebugMsg and category.startswith("qt.qpa"):
            # Silently drop noisy QPA debug messages
            return

        # Drop harmless QtWayland IME focus notices: upstream noise emitted
        # when a text-input surface loses focus (no functional impact).
        if msg_type in (QtMsgType.QtInfoMsg, QtMsgType.QtWarningMsg) and (
            (category == "qt.qpa.wayland.textinput" and "is focused" in message_text)
            or "QWaylandTextInput" in message_text
            or "leave event for surface" in message_text
        ):
            return

        # Delegate to the original handler for all other messages. When no
        # custom handler was installed previously (original_handler is None),
        # fall back to Qt's default behavior of writing to stderr so warnings
        # and errors are not silently dropped.
        if original_handler is not None:
            original_handler(msg_type, log_context, message)
        elif message and sys.stderr is not None:
            try:
                sys.stderr.write(f"{message}\n")
                sys.stderr.flush()
            except OSError:
                # stderr may be a closed pipe (e.g. piped output whose
                # reader exited); dropping the message beats crashing
                # the application from a Qt message callback.
                pass

    qInstallMessageHandler(qt_message_handler)
