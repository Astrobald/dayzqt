"""Window resize handler module for custom title bar functionality.

This module provides the WindowResizeHandler class that manages custom window
resizing behavior for frameless windows with custom title bars.
"""

from enum import IntEnum

from PyQt6.QtCore import QEvent, QObject, QPoint, QRect, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QWidget

from core.utils.safe_logging import get_safe_logger
from gui.common.custom_title_bar import RESIZE_BORDER_THICKNESS

logger = get_safe_logger(__name__)


class ResizeZone(IntEnum):
    """Resize zone identifiers for a frameless window border.

    Integer-valued (IntEnum) so it can be compared cheaply in the hot path
    of MouseMoveEvent handling, while still being self-documenting and
    preventing typos versus bare integers.
    """

    NONE = -1
    LEFT = 0
    RIGHT = 1
    BOTTOM = 2
    TOP = 3
    BOTTOM_LEFT = 4
    BOTTOM_RIGHT = 5
    TOP_LEFT = 6
    TOP_RIGHT = 7


# Cursor used when not in a resize zone (default arrow)
_DEFAULT_CURSOR = Qt.CursorShape.ArrowCursor


class WindowResizeHandler:
    """Handler for custom window resizing with frameless windows.

    Manages mouse-based window resizing for custom title bar implementations,
    supporting corner and edge resize zones with proper cursor feedback.

    Args:
        main_window: The main window instance to handle resizing for.

    """

    def __init__(self, main_window: QWidget) -> None:
        """Initialize the resize handler.

        Args:
            main_window: The main window instance.

        """
        self.main_window = main_window
        self._use_custom_title_bar: bool = False
        # Cache of the last resize zone to avoid resetting the cursor on
        # every mouse move; reduces flicker and redundant calls.
        self._last_zone: ResizeZone = ResizeZone.NONE
        # Manual resize fallback state (used when startSystemResize is unavailable)
        self._manual_resize_zone: ResizeZone = ResizeZone.NONE
        self._manual_resize_start_geom: QRect | None = None
        self._manual_resize_start_pos: QPoint | None = None

    def set_custom_title_bar_enabled(self, enabled: bool) -> None:
        """Enable or disable custom title bar functionality.

        Args:
            enabled: Whether custom title bar is enabled.

        """
        self._use_custom_title_bar = enabled

    def get_resize_zone(self, pos: QPoint) -> ResizeZone:
        """Determine the resize zone based on cursor position.

        Args:
            pos: Local position in the window.

        Returns:
            Resize zone identifier or ResizeZone.NONE if not in a resize zone.

        """
        w, h = self.main_window.width(), self.main_window.height()
        x, y = pos.x(), pos.y()

        if x < RESIZE_BORDER_THICKNESS:
            if y < RESIZE_BORDER_THICKNESS:
                return ResizeZone.TOP_LEFT
            if y > h - RESIZE_BORDER_THICKNESS:
                return ResizeZone.BOTTOM_LEFT
            return ResizeZone.LEFT
        if x > w - RESIZE_BORDER_THICKNESS:
            if y < RESIZE_BORDER_THICKNESS:
                return ResizeZone.TOP_RIGHT
            if y > h - RESIZE_BORDER_THICKNESS:
                return ResizeZone.BOTTOM_RIGHT
            return ResizeZone.RIGHT
        if y < RESIZE_BORDER_THICKNESS:
            return ResizeZone.TOP
        if y > h - RESIZE_BORDER_THICKNESS:
            return ResizeZone.BOTTOM
        return ResizeZone.NONE

    def get_wayland_resize_edge(self, zone: ResizeZone) -> Qt.Edge | None:
        """Convert the resize zone to Wayland edge.

        Args:
            zone: Resize zone identifier.

        Returns:
            Wayland edge or None if not applicable.

        """
        edge_map = {
            ResizeZone.LEFT: Qt.Edge.LeftEdge,
            ResizeZone.RIGHT: Qt.Edge.RightEdge,
            ResizeZone.BOTTOM: Qt.Edge.BottomEdge,
            ResizeZone.TOP: Qt.Edge.TopEdge,
            ResizeZone.BOTTOM_LEFT: Qt.Edge.LeftEdge | Qt.Edge.BottomEdge,
            ResizeZone.BOTTOM_RIGHT: Qt.Edge.RightEdge | Qt.Edge.BottomEdge,
            ResizeZone.TOP_LEFT: Qt.Edge.LeftEdge | Qt.Edge.TopEdge,
            ResizeZone.TOP_RIGHT: Qt.Edge.RightEdge | Qt.Edge.TopEdge,
        }
        return edge_map.get(zone)

    def set_resize_cursor(self, zone: ResizeZone) -> None:
        """Set the appropriate cursor shape for the resize zone.

        Args:
            zone: Resize zone identifier.

        """
        cursor_map = {
            ResizeZone.LEFT: Qt.CursorShape.SizeHorCursor,
            ResizeZone.RIGHT: Qt.CursorShape.SizeHorCursor,
            ResizeZone.BOTTOM: Qt.CursorShape.SizeVerCursor,
            ResizeZone.TOP: Qt.CursorShape.SizeVerCursor,
            ResizeZone.BOTTOM_LEFT: Qt.CursorShape.SizeBDiagCursor,
            ResizeZone.BOTTOM_RIGHT: Qt.CursorShape.SizeFDiagCursor,
            ResizeZone.TOP_LEFT: Qt.CursorShape.SizeFDiagCursor,
            ResizeZone.TOP_RIGHT: Qt.CursorShape.SizeBDiagCursor,
        }
        cursor = Qt.CursorShape(cursor_map.get(zone, _DEFAULT_CURSOR))
        self.main_window.setCursor(cursor)

    def _restore_default_cursor(self) -> None:
        """Restore the default cursor if it is not already active."""
        if self._last_zone != ResizeZone.NONE:
            self.main_window.unsetCursor()
            self._last_zone = ResizeZone.NONE

    def _update_resize_cursor(self, zone: ResizeZone) -> None:
        """Set the resize cursor only when the zone actually changes.

        Args:
            zone: Resize zone identifier.

        """
        if zone != self._last_zone:
            self.set_resize_cursor(zone)
            self._last_zone = zone

    def _start_system_resize(self, zone: ResizeZone) -> None:
        """Begin a system-driven resize for the given zone.

        Does nothing when the window is maximized: resizing a
        maximized window has undefined behavior on some window managers.

        Args:
            zone: Resize zone identifier.

        """
        if self.main_window.isMaximized():
            return
        window_handle = self.main_window.windowHandle()
        if window_handle is not None:
            try:
                edge = self.get_wayland_resize_edge(zone)
                if edge is not None:
                    # startSystemResize returns False when the compositor
                    # refuses (e.g. surface not yet committed); fall
                    # through to the manual resize instead of dropping
                    # the press.
                    if window_handle.startSystemResize(edge):
                        return
                    logger.debug(
                        "startSystemResize refused for zone %s, using manual resize",
                        zone,
                    )
            except (AttributeError, RuntimeError) as exc:
                logger.debug(
                    "startSystemResize failed for zone %s: %s, falling back to manual resize",
                    zone,
                    exc,
                )
        # Fallback: manual resize via geometry tracking
        self._manual_resize_zone = zone
        self._manual_resize_start_geom = self.main_window.geometry()
        self._manual_resize_start_pos = None

    def _perform_manual_resize(self, global_pos: QPoint) -> None:
        """Perform manual window resize based on the resize zone.

        Args:
            global_pos: Current global mouse position.

        """
        if (
            self._manual_resize_start_geom is None
            or self._manual_resize_start_pos is None
        ):
            return
        start_geom = self._manual_resize_start_geom
        delta = global_pos - self._manual_resize_start_pos
        min_w = self.main_window.minimumWidth()
        min_h = self.main_window.minimumHeight()

        new_x, new_y = start_geom.x(), start_geom.y()
        new_w, new_h = start_geom.width(), start_geom.height()

        zone = self._manual_resize_zone
        if zone in (ResizeZone.LEFT, ResizeZone.TOP_LEFT, ResizeZone.BOTTOM_LEFT):
            new_x = start_geom.x() + delta.x()
            new_w = start_geom.width() - delta.x()
        if zone in (ResizeZone.RIGHT, ResizeZone.TOP_RIGHT, ResizeZone.BOTTOM_RIGHT):
            new_w = start_geom.width() + delta.x()
        if zone in (ResizeZone.TOP, ResizeZone.TOP_LEFT, ResizeZone.TOP_RIGHT):
            new_y = start_geom.y() + delta.y()
            new_h = start_geom.height() - delta.y()
        if zone in (ResizeZone.BOTTOM, ResizeZone.BOTTOM_LEFT, ResizeZone.BOTTOM_RIGHT):
            new_h = start_geom.height() + delta.y()

        # Enforce minimum size
        if new_w < min_w:
            if zone in (ResizeZone.LEFT, ResizeZone.TOP_LEFT, ResizeZone.BOTTOM_LEFT):
                new_x = start_geom.x() + start_geom.width() - min_w
            new_w = min_w
        if new_h < min_h:
            if zone in (ResizeZone.TOP, ResizeZone.TOP_LEFT, ResizeZone.TOP_RIGHT):
                new_y = start_geom.y() + start_geom.height() - min_h
            new_h = min_h

        self.main_window.setGeometry(new_x, new_y, new_w, new_h)

    def _end_manual_resize(self) -> None:
        """End manual resize operation."""
        self._manual_resize_zone = ResizeZone.NONE
        self._manual_resize_start_geom = None
        self._manual_resize_start_pos = None

    def handle_mouse_press(self, event: QMouseEvent | None) -> bool:
        """Handle mouse press for window resizing.

        Args:
            event: Mouse event.

        Returns:
            True if event was handled, False otherwise.

        """
        if event is None:
            return False
        if event.button() == Qt.MouseButton.LeftButton and self._use_custom_title_bar:
            zone = self.get_resize_zone(event.pos())
            if zone != ResizeZone.NONE:
                self._start_system_resize(zone)
                # Capture start position for manual resize fallback
                if self._manual_resize_zone != ResizeZone.NONE:
                    self._manual_resize_start_pos = event.globalPosition().toPoint()
                return True
        return False

    def handle_mouse_move(self, event: QMouseEvent | None) -> bool:
        """Handle mouse move for cursor feedback and manual resize.

        Args:
            event: Mouse event.

        Returns:
            True if the event was handled (resize zone), False otherwise.

        """
        if event is None:
            return False
        # Manual resize in progress
        if (
            self._manual_resize_zone != ResizeZone.NONE
            and self._manual_resize_start_geom is not None
        ):
            global_pos = event.globalPosition().toPoint()
            if self._manual_resize_start_pos is None:
                # Fallback: use current pos as start (shouldn't happen normally)
                self._manual_resize_start_pos = global_pos
            self._perform_manual_resize(global_pos)
            return True
        if self._use_custom_title_bar:
            zone = self.get_resize_zone(event.pos())
            if zone != ResizeZone.NONE:
                self._update_resize_cursor(zone)
                # Event consumed: we are in a resize zone, no standard
                # mouse-move handling should occur.
                return True
            # Not in a resize zone: restore the default cursor, but let the
            # standard mouse-move handling proceed (e.g. child widget drag,
            # hover effects). Returning False avoids blocking
            # QMainWindow.mouseMoveEvent and clobbering child cursors.
            self._restore_default_cursor()
        return False

    def handle_mouse_release(self, event: QMouseEvent | None) -> None:
        """Handle mouse release to end resize operation.

        Args:
            event: Mouse event.

        """
        if event is None:
            return  # pylint: disable=useless-return
        if self._manual_resize_zone != ResizeZone.NONE:
            self._end_manual_resize()

    def handle_leave(self, event: QEvent | None) -> None:
        """Handle mouse leaving window to reset cursor.

        Args:
            event: Leave event.

        """
        if event is None:
            return
        if self._use_custom_title_bar:
            self._restore_default_cursor()

    def on_window_state_changed(self, state: Qt.WindowState) -> None:
        """Reset cursor when window state changes (maximize/restore).

        Without this, a resize cursor (e.g. SizeFDiagCursor) can remain
        stuck after maximize/restore because the resize zone disappears
        but no MouseMove event triggers _restore_default_cursor.

        Args:
            state: New window state.

        """
        del state  # Unused; we only care that state changed.
        self._restore_default_cursor()

    def event_filter(self, obj: QObject | None, event: QEvent | None) -> bool:
        """Event filter to intercept mouse events from child widgets.

        Args:
            obj: Object that received the event.
            event: Event object.

        Returns:
            True if event was handled, False otherwise.

        """
        if obj is None or event is None:
            return False
        if not self._use_custom_title_bar:
            return False
        if event.type() == QEvent.Type.Leave:
            # Cursor left a child widget: drop the resize cursor so it
            # does not remain stuck on a SizeFDiagCursor shape.
            self._restore_default_cursor()
            return False
        if not isinstance(event, QMouseEvent):
            return False
        if (
            self._manual_resize_zone != ResizeZone.NONE
            and self._manual_resize_start_geom is not None
        ):
            if event.type() == QEvent.Type.MouseMove:
                global_pos = event.globalPosition().toPoint()
                self._perform_manual_resize(global_pos)
                return True
            if event.type() == QEvent.Type.MouseButtonRelease:
                self._end_manual_resize()
                return True
        if event.type() == QEvent.Type.MouseMove:
            global_pos = event.globalPosition().toPoint()
            window_pos = self.main_window.mapFromGlobal(global_pos)
            zone = self.get_resize_zone(window_pos)
            if zone != ResizeZone.NONE:
                self._update_resize_cursor(zone)
            else:
                self._restore_default_cursor()
        elif event.type() == QEvent.Type.MouseButtonPress:
            if event.button() == Qt.MouseButton.LeftButton:
                global_pos = event.globalPosition().toPoint()
                window_pos = self.main_window.mapFromGlobal(global_pos)
                zone = self.get_resize_zone(window_pos)
                if zone != ResizeZone.NONE:
                    # Don't propagate to child widget: the window itself
                    # handles the resize to keep a single source of truth.
                    self._start_system_resize(zone)
                    if self._manual_resize_zone != ResizeZone.NONE:
                        self._manual_resize_start_pos = global_pos
                    return True
        elif event.type() == QEvent.Type.MouseButtonDblClick:
            if event.button() == Qt.MouseButton.LeftButton:
                global_pos = event.globalPosition().toPoint()
                window_pos = self.main_window.mapFromGlobal(global_pos)
                zone = self.get_resize_zone(window_pos)
                # Double-click on top edge maximizes/restores the window
                if zone in (ResizeZone.TOP, ResizeZone.TOP_LEFT, ResizeZone.TOP_RIGHT):
                    if self.main_window.isMaximized():
                        self.main_window.showNormal()
                    else:
                        self.main_window.showMaximized()
                    return True
        return False

    def install_event_filter_on_children(self, widget: QWidget) -> None:
        """Install event filter on widget and all its children.

        Args:
            widget: Widget to install filter on.

        """
        widget.installEventFilter(self.main_window)
        widget.setAttribute(Qt.WidgetAttribute.WA_MouseTracking, True)
        for child in widget.findChildren(QWidget):
            self.install_event_filter_on_children(child)
