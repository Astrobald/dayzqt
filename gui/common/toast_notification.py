"""Non-blocking toast notifications.

A lightweight, native-PyQt6 implementation of toast messages. Toasts are
short-lived, auto-dismissing, non-modal notifications that appear at the
top-center of the parent widget (or the active window). Use them for **non-destructive**
feedback (success, info, warning) to avoid freezing the UI for trivial
confirmations.

For destructive or decision-required actions, keep using
:class:`QMessageBox` / :func:`gui.common.message_box_utils`.

Public surface:
    * :class:`ToastLevel` — INFO / SUCCESS / WARNING / ERROR
    * :class:`ToastManager` — singleton that queues and shows toasts
    * :func:`show_toast` — convenience one-shot
"""

from __future__ import annotations

from collections.abc import Callable
from enum import Enum
from typing import Any

from PyQt6.QtCore import QCoreApplication, QPoint, Qt, QThread, QTimer
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)

from core.utils.safe_logging import get_safe_logger
from gui.common.constants import UIConstants
from gui.common.gui_thread_safe import marshal_to_gui_thread
from gui.theme.colors import current_palette

logger = get_safe_logger(__name__)


class ToastLevel(Enum):
    """Visual severity for a toast notification."""

    INFO = "info"
    SUCCESS = "success"
    WARNING = "warning"
    ERROR = "error"


TOAST_ICONS: dict[ToastLevel, str] = {
    ToastLevel.INFO: "[i]",
    ToastLevel.SUCCESS: "\u2713",
    ToastLevel.WARNING: "\u26a0",
    ToastLevel.ERROR: "\u2715",
}

_DEFAULT_DURATION_MS = 3000
_STACK_OFFSET_PX = 8
_TOAST_MIN_WIDTH_PX = 140
_TOAST_MAX_WIDTH_PX = 320


def _readable_foreground(bg: str) -> str:
    """Return a readable foreground for the given background colour.

    Chooses white or black from the background luminance so the toast
    text stays visible on it.
    """
    from gui.theme.palette_engine import PaletteEngine

    hex_value = bg.lstrip("#")
    red = int(hex_value[0:2], 16)
    green = int(hex_value[2:4], 16)
    blue = int(hex_value[4:6], 16)
    if PaletteEngine.relative_luminance(red, green, blue) < 0.5:
        return "#ffffff"
    return "#000000"


def _read_time_ms(message: str) -> int:
    """Estimate reading time: ~1.2s base plus ~0.3s per 55 characters."""
    return 1200 + 300 * (len(message) // 55 + 1)


class _ToastWidget(QFrame):
    """A single toast widget (one line of text + an icon)."""

    def __init__(
        self,
        message: str,
        level: ToastLevel,
        duration_ms: int,
        action_text: str | None = None,
        action_callback: Callable[[], Any] | None = None,
    ) -> None:
        """Initialize the _ToastWidget.

        Args:
            message: Text to display.
            level: Visual severity.
            duration_ms: Auto-dismiss delay in ms.
            action_text: Optional text for action button (e.g., "Retry").
            action_callback: Optional callback when action button is clicked.
        """
        super().__init__()
        self.setObjectName("dayzqt-toast")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        # Width adapts to the message: narrow for a short confirmation, capped
        # so a long message wraps instead of becoming a huge opaque block over
        # the UI. The exact width is set at the end of __init__ (after layout).
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        # Auto-dismiss timer: deleteLater (not close) so the widget is
        # destroyed and the manager stack entry is released — close() would
        # only hide it and leak one widget per toast. The requested duration
        # is a minimum: long wrapped messages stay visible longer so they can
        # actually be read.
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(max(500, duration_ms, _read_time_ms(message)))
        self._timer.timeout.connect(self.deleteLater)

        palette = current_palette()
        bg = {
            ToastLevel.INFO: palette.BASE,
            ToastLevel.SUCCESS: palette.TEXT_COLOR_GREEN,
            ToastLevel.WARNING: palette.TEXT_COLOR_ORANGE,
            ToastLevel.ERROR: palette.TEXT_COLOR_RED,
        }[level]
        fg = _readable_foreground(bg)
        self.setStyleSheet(
            f"QFrame#dayzqt-toast {{"
            f"  background-color: {bg};"
            f"  color: {fg};"
            f"  border-radius: 6px;"
            f"  padding: 8px 12px;"
            f"}}"
            f"QLabel {{ color: {fg}; }}"
            f"QPushButton {{"
            f"  background-color: transparent;"
            f"  color: {fg};"
            f"  border: 1px solid {fg};"
            f"  border-radius: 4px;"
            f"  padding: 2px 8px;"
            f"  font-size: 12px;"
            f"}}"
            f"QPushButton:hover {{ background-color: {fg}; color: {bg}; }}"
        )

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(8)

        icon_label = QLabel(TOAST_ICONS[level])
        icon_label.setStyleSheet("font-size: 16px; font-weight: bold;")
        layout.addWidget(icon_label)
        layout.setAlignment(icon_label, Qt.AlignmentFlag.AlignTop)

        text_label = QLabel(message)
        # PlainText: a message containing '<', '&' or stray markup must render
        # literally — Qt's AutoText would swallow it as rich text.
        text_label.setTextFormat(Qt.TextFormat.PlainText)
        text_label.setWordWrap(True)
        text_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(text_label, 1)

        if action_text and action_callback:
            action_btn = QPushButton(action_text)
            action_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            action_btn.clicked.connect(action_callback)
            action_btn.clicked.connect(self.stop)
            layout.addWidget(action_btn)

        # Adaptive width: fit the content, but never smaller than MIN nor
        # wider than MAX (a wider message wraps and grows vertically).
        self.adjustSize()
        self.setFixedWidth(
            max(_TOAST_MIN_WIDTH_PX, min(self.width(), _TOAST_MAX_WIDTH_PX))
        )

    def start(self) -> None:
        """Show the toast and start the auto-dismiss timer."""
        self.show()
        self._timer.start()

    def stop(self) -> None:
        """Cancel the auto-dismiss and destroy the toast immediately."""
        self._timer.stop()
        self.deleteLater()


class ToastManager:
    """Stacks and shows non-blocking toast notifications.

    The manager is a process-wide singleton: every call to :meth:`show`
    enqueues a toast; the manager positions each new toast below the previous
    one. If no parent is given, the toast attaches itself to the active
    window; if no active window exists, the toast is shown at the top-center
    of the primary screen.
    """

    _instance: ToastManager | None = None

    def __init__(self) -> None:
        """Initialize the ToastManager."""
        self._stack: list[_ToastWidget] = []

    @classmethod
    def instance(cls) -> ToastManager:
        """Return the shared singleton instance of the toast manager."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def reset(cls) -> None:
        """Drop the singleton (used by tests)."""
        cls._instance = None

    def show(
        self,
        message: str,
        level: ToastLevel = ToastLevel.INFO,
        duration_ms: int = _DEFAULT_DURATION_MS,
        parent: QWidget | None = None,
        action_text: str | None = None,
        action_callback: Callable[[], Any] | None = None,
    ) -> _ToastWidget | None:
        """Show a toast notification.

        Args:
            message: Text to display.
            level: One of :class:`ToastLevel` (changes color + icon).
            duration_ms: Auto-dismiss delay in ms (min 500); longer messages
                stay visible longer so they remain readable.
            parent: Widget to attach the toast to. If None, the active window
                is used; if no active window, the toast is positioned at the
                top-center of the primary screen.
            action_text: Optional text for action button (e.g., "Retry").
            action_callback: Optional callback when action button is clicked.

        Returns:
            The :class:`_ToastWidget` instance (kept alive by Qt parent chain),
            or ``None`` when the call arrived off the GUI thread and was
            marshalled there instead (the widget is created asynchronously).

        """
        application = QApplication.instance()
        if application is not None and QThread.currentThread() != application.thread():
            # Widgets must be created on the GUI thread; marshal the whole
            # show instead of aborting the process from a worker thread.
            def _show_on_gui_thread() -> None:
                self.show(
                    message, level, duration_ms, parent, action_text, action_callback
                )

            marshal_to_gui_thread(_show_on_gui_thread)
            return None
        toast = _ToastWidget(message, level, duration_ms, action_text, action_callback)
        # Determine the target widget. A toast is a top-level Tool window, so it
        # must be anchored to the target's *window*, never to an inner widget:
        # parenting it to a child widget makes it float over that widget's own
        # area (an opaque block stuck at the bottom of the mods panel). Wayland
        # also ignores manual positions of transient child windows, so the
        # anchor has to be the real top-level window.
        target = parent
        if target is None:
            app: QCoreApplication | None = QApplication.instance()
            if isinstance(app, QApplication):
                active = app.activeWindow()
                if active is not None:
                    target = active
        toast.setParent(target)
        # Track
        self._stack.append(toast)
        # Default-argument capture: ensures the slot keeps strong references
        # to both ``self`` and ``toast`` even if the surrounding frame is
        # torn down. Without this, late ``destroyed`` signals (e.g. when
        # the manager is GC'd first) raise ``NameError`` in the slot.
        manager = self
        toast.destroyed.connect(
            lambda _obj, _manager=manager, _toast=toast: _manager._on_destroyed(_toast)
        )
        toast.start()
        # Position only after show(): sizeHint() is undefined until the widget
        # is laid out, and a Tool window moved before being shown gets its
        # geometry reset by the window manager.
        self._position_toast(toast, target)
        return toast

    def _on_destroyed(self, toast: _ToastWidget) -> None:
        """Remove the destroyed toast from the display stack."""
        stack = getattr(self, "_stack", None)
        if stack is not None and toast in stack:
            stack.remove(toast)

    def _position_toast(self, toast: _ToastWidget, target: QWidget | None) -> None:
        """Anchor the toast at the top-center of the target window (or screen).

        The toast is a top-level Tool window, so it must be placed in global
        (screen) coordinates: ``move()`` on a window interprets its argument as
        a global position, and using a widget's local geometry here is what
        pinned the toast over the mods panel instead of over the main window.
        """
        anchor = target.window() if target is not None else None
        if anchor is not None and anchor.isVisible():
            frame = anchor.frameGeometry()
            x = frame.center().x() - toast.width() // 2
            x = max(frame.left() + 16, min(x, frame.right() - toast.width() - 16))
            # Position the toast 18px above the custom title bar bottom.
            y = frame.top() + UIConstants.TITLE_BAR_HEIGHT - 18
            for sibling in self._stack:
                if (
                    sibling is not toast
                    and sibling.isVisible()
                    and sibling.window() is anchor
                ):
                    y = sibling.y() + sibling.height() + _STACK_OFFSET_PX
            toast.move(QPoint(x, y))
            return

        # Fall back to primary screen
        app: QCoreApplication | None = QApplication.instance()
        if isinstance(app, QApplication):
            screen = app.primaryScreen()
            if screen is not None:
                avail = screen.availableGeometry()
                x = avail.center().x() - toast.width() // 2
                x = max(avail.left() + 16, min(x, avail.right() - toast.width() - 16))
                y = avail.top() + 48
                for sibling in self._stack:
                    if sibling is not toast and sibling.isVisible():
                        y = sibling.y() + sibling.height() + _STACK_OFFSET_PX
                toast.move(QPoint(x, y))


def show_toast(
    message: str,
    level: ToastLevel = ToastLevel.INFO,
    duration_ms: int = _DEFAULT_DURATION_MS,
    parent: QWidget | None = None,
    action_text: str | None = None,
    action_callback: Callable[[], Any] | None = None,
) -> _ToastWidget | None:
    """Show a toast notification via :meth:`ToastManager.show`."""
    return ToastManager.instance().show(
        message, level, duration_ms, parent, action_text, action_callback
    )


__all__ = ["ToastLevel", "ToastManager", "show_toast"]
