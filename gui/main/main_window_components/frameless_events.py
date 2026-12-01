"""Frameless window event handling mixed into MainWindow.

Owns the QMainWindow event overrides used by borderless windows with a
custom title bar: border resizing, drag cursors, the Alt+Space system menu
and cursor cleanup on window-state changes. The host widget must provide
``_resize_handler``, ``_system_menu_controller``, ``_use_custom_title_bar``
and ``_title_bar_controller``.
"""

from typing import Any

from PyQt6.QtCore import QChildEvent, QEvent, QObject, Qt
from PyQt6.QtGui import QKeyEvent, QMouseEvent
from PyQt6.QtWidgets import QWidget

from gui.main.system_menu import SystemMenuController
from gui.main.window_resize_handler import WindowResizeHandler


class FramelessEventsMixin:
    """Event overrides for frameless windows with custom title bars.

    Mixed into :class:`~gui.main.main_window.MainWindow` ahead of
    ``QMainWindow`` in the MRO so these overrides take precedence while
    ``super()`` calls still reach the base widget implementations.
    """

    _resize_handler: WindowResizeHandler
    _system_menu_controller: SystemMenuController
    _use_custom_title_bar: bool
    _title_bar_controller: Any

    def mousePressEvent(  # pyright: ignore[reportIncompatibleMethodOverride]
        self, event: QMouseEvent | None
    ) -> None:
        """Forward mouse press events to the resize handler."""
        if event is None:
            return
        if self._resize_handler.handle_mouse_press(event):
            return
        super().mousePressEvent(event)  # type: ignore[misc]

    def mouseMoveEvent(  # pyright: ignore[reportIncompatibleMethodOverride]
        self, event: QMouseEvent | None
    ) -> None:
        """Forward mouse move events to the resize handler."""
        if event is None:
            return
        if self._resize_handler.handle_mouse_move(event):
            return
        super().mouseMoveEvent(event)  # type: ignore[misc]

    def leaveEvent(  # pyright: ignore[reportIncompatibleMethodOverride]
        self, event: QEvent | None
    ) -> None:
        """Forward leave events to the resize handler."""
        if event is None:
            return
        self._resize_handler.handle_leave(event)
        super().leaveEvent(event)  # type: ignore[misc]

    def mouseReleaseEvent(  # pyright: ignore[reportIncompatibleMethodOverride]
        self, event: QMouseEvent | None
    ) -> None:
        """Forward mouse release events to the resize handler."""
        if event is None:
            return
        self._resize_handler.handle_mouse_release(event)
        super().mouseReleaseEvent(event)  # type: ignore[misc]

    def eventFilter(  # pyright: ignore[reportIncompatibleMethodOverride]
        self, obj: QObject | None, event: QEvent | None
    ) -> bool:
        """Filter child events through the resize handler first."""
        if event is None:
            return False
        if self._resize_handler.event_filter(obj, event):
            return True
        return bool(super().eventFilter(obj, event))  # type: ignore[misc]

    def childEvent(  # pyright: ignore[reportIncompatibleMethodOverride]
        self, event: QChildEvent | None
    ) -> None:
        """Install resize event filter on newly added children.

        This avoids the expensive recursive traversal of
        ``install_event_filter_on_children`` for every child at startup.
        Instead, the filter is installed incrementally as children are
        added by Qt's layout system.

        Args:
            event: Child event.

        """
        super().childEvent(event)  # type: ignore[misc]
        if (
            event is not None
            and event.type() == QEvent.Type.ChildAdded
            and self._use_custom_title_bar
        ):
            child = event.child()
            if isinstance(child, QWidget):
                child.installEventFilter(self)  # type: ignore[arg-type]
                child.setAttribute(Qt.WidgetAttribute.WA_MouseTracking, True)

    def keyPressEvent(  # pyright: ignore[reportIncompatibleMethodOverride]
        self, event: QKeyEvent | None
    ) -> None:
        """Handle key presses, including Alt+Space for system menu.

        Args:
            event: Key event.

        """
        if event is None:
            return
        # Alt+Space opens the system menu (restore, move, size, minimize,
        # maximize, close) — standard on Windows, useful for accessibility.
        if (
            event.key() == Qt.Key.Key_Space
            and event.modifiers() == Qt.KeyboardModifier.AltModifier
            and self._use_custom_title_bar
        ):
            self._show_system_menu()
            event.accept()
            return
        super().keyPressEvent(event)  # type: ignore[misc]

    def _show_system_menu(self) -> None:
        """Show the system menu for frameless windows."""
        self._system_menu_controller.show()

    def _start_system_move(self) -> None:
        """Enter the platform's interactive move mode (Alt+Space > Move)."""
        self._system_menu_controller.start_move()

    def _start_system_resize(self) -> None:
        """Enter interactive resize from the bottom-right corner."""
        self._system_menu_controller.start_resize()

    def changeEvent(  # pyright: ignore[reportIncompatibleMethodOverride]
        self, event: QEvent | None
    ) -> None:
        """Forward window-state changes to clear stale resize cursors.

        and synchronize the maximize button glyph.

        Without this, after maximize/restore the cursor can remain stuck on
        a resize shape (e.g. SizeFDiagCursor) because the resize zone
        disappears but no MouseMove event triggers _restore_default_cursor.
        """
        if event is None:
            return
        if event.type() == QEvent.Type.WindowStateChange:
            new_state = self.windowState()  # type: ignore[attr-defined]
            self._resize_handler.on_window_state_changed(new_state)
            title_bar_controller = getattr(self, "_title_bar_controller", None)
            if title_bar_controller is not None and hasattr(
                title_bar_controller, "update_maximize_state"
            ):
                title_bar_controller.update_maximize_state(new_state)
        super().changeEvent(event)  # type: ignore[misc]
