"""Tests for WindowResizeHandler.

Covers:
- ResizeZone enum mapping to cursors and edges
- Cursor caching (no redundant setCursor calls)
- Leave event resets cursor
- Disabled custom title bar is a no-op
- Maximized window blocks system resize
- _start_system_resize handles missing windowHandle gracefully
"""

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QWidget

from gui.main.window_resize_handler import ResizeZone, WindowResizeHandler


@pytest.fixture
def parent(qtbot: Any) -> QWidget:
    """Create a real QWidget for the handler."""
    w = QWidget()
    w.resize(400, 300)
    qtbot.addWidget(w)
    return w


class TestResizeZoneDetection:
    """Tests for get_resize_zone."""

    @pytest.mark.parametrize(
        "pos, expected",
        [
            (QPoint(2, 2), ResizeZone.TOP_LEFT),
            (QPoint(2, 298), ResizeZone.BOTTOM_LEFT),
            (QPoint(398, 2), ResizeZone.TOP_RIGHT),
            (QPoint(398, 298), ResizeZone.BOTTOM_RIGHT),
            (QPoint(2, 150), ResizeZone.LEFT),
            (QPoint(398, 150), ResizeZone.RIGHT),
            (QPoint(200, 2), ResizeZone.TOP),
            (QPoint(200, 298), ResizeZone.BOTTOM),
            (QPoint(200, 150), ResizeZone.NONE),
        ],
    )
    def test_get_resize_zone(
        self, parent: QWidget, pos: QPoint, expected: ResizeZone
    ) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        assert handler.get_resize_zone(pos) == expected


class TestResizeCursorCaching:
    """Tests for cursor caching (W-09)."""

    def test_zone_change_calls_set_cursor(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        with patch.object(handler, "set_resize_cursor") as mock_set:
            handler._update_resize_cursor(ResizeZone.TOP_LEFT)
            handler._update_resize_cursor(ResizeZone.RIGHT)
            assert mock_set.call_count == 2

    def test_same_zone_does_not_call_set_cursor(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        with patch.object(handler, "set_resize_cursor") as mock_set:
            handler._update_resize_cursor(ResizeZone.TOP_LEFT)
            handler._update_resize_cursor(ResizeZone.TOP_LEFT)
            assert mock_set.call_count == 1

    def test_restore_default_cursor_when_zone_is_none(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        handler._last_zone = ResizeZone.TOP_LEFT
        parent.setCursor(Qt.CursorShape.SizeFDiagCursor)
        handler._restore_default_cursor()
        assert handler._last_zone == ResizeZone.NONE
        assert parent.cursor().shape() == Qt.CursorShape.ArrowCursor


class TestLeaveEvent:
    """Regression tests for Leave handling in event_filter."""

    def test_leave_resets_cursor_after_resize_zone(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        handler._last_zone = ResizeZone.BOTTOM_RIGHT
        parent.setCursor(Qt.CursorShape.SizeBDiagCursor)
        leave = QEvent(QEvent.Type.Leave)
        assert handler.event_filter(parent, leave) is False
        assert handler._last_zone == ResizeZone.NONE

    def test_leave_is_noop_when_disabled(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler._last_zone = ResizeZone.NONE
        leave = QEvent(QEvent.Type.Leave)
        result = handler.event_filter(parent, leave)
        assert result is False
        assert handler._last_zone == ResizeZone.NONE


class TestSystemResizeGuards:
    """Tests for maximization guard and windowHandle handling."""

    def test_resize_skipped_when_maximized(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        with (
            patch.object(parent, "isMaximized", return_value=True),
            patch.object(parent, "windowHandle", return_value=None) as mock_h,
        ):
            handler._start_system_resize(ResizeZone.TOP)
            # startSystemResize not called because we are maximized
            assert mock_h.call_count == 0

    def test_resize_called_when_not_maximized(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        fake_handle = MagicMock()
        with (
            patch.object(parent, "isMaximized", return_value=False),
            patch.object(parent, "windowHandle", return_value=fake_handle),
        ):
            handler._start_system_resize(ResizeZone.TOP)
            fake_handle.startSystemResize.assert_called_once_with(Qt.Edge.TopEdge)

    def test_resize_swallows_attribute_error(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        # windowHandle returns an object lacking startSystemResize ->
        # AttributeError must be caught, no crash.
        fake_handle = object()
        with (
            patch.object(parent, "isMaximized", return_value=False),
            patch.object(parent, "windowHandle", return_value=fake_handle),
        ):
            handler._start_system_resize(ResizeZone.TOP)
            # If we reach here the AttributeError was swallowed.


class TestHandleMousePress:
    """Tests for handle_mouse_press."""

    def test_top_zone_press_consumed(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(200.0, 3.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        with patch.object(handler, "_start_system_resize") as mock_start:
            assert handler.handle_mouse_press(press) is True
            assert mock_start.call_count == 1

    def test_center_press_not_consumed(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(200.0, 150.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        assert handler.handle_mouse_press(press) is False

    def test_press_when_disabled_not_consumed(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(2.0, 2.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        assert handler.handle_mouse_press(press) is False

    def test_none_event_safe(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        assert handler.handle_mouse_press(None) is False


class TestWindowStateHandler:
    """Tests for on_window_state_changed."""

    def test_resets_last_zone(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler._last_zone = ResizeZone.BOTTOM_LEFT
        handler.on_window_state_changed(Qt.WindowState.WindowMaximized)
        assert handler._last_zone == ResizeZone.NONE


class TestSetResizeCursor:
    """Tests for set_resize_cursor (lines 121-138)."""

    @pytest.mark.parametrize(
        "zone, expected_cursor",
        [
            (ResizeZone.LEFT, Qt.CursorShape.SizeHorCursor),
            (ResizeZone.RIGHT, Qt.CursorShape.SizeHorCursor),
            (ResizeZone.BOTTOM, Qt.CursorShape.SizeVerCursor),
            (ResizeZone.TOP, Qt.CursorShape.SizeVerCursor),
            (ResizeZone.BOTTOM_LEFT, Qt.CursorShape.SizeBDiagCursor),
            (ResizeZone.BOTTOM_RIGHT, Qt.CursorShape.SizeFDiagCursor),
            (ResizeZone.TOP_LEFT, Qt.CursorShape.SizeFDiagCursor),
            (ResizeZone.TOP_RIGHT, Qt.CursorShape.SizeBDiagCursor),
        ],
    )
    def test_cursor_set_for_each_zone(
        self, parent: QWidget, zone: ResizeZone, expected_cursor: Qt.CursorShape
    ) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_resize_cursor(zone)
        assert parent.cursor().shape() == expected_cursor

    def test_unknown_zone_sets_default_cursor(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_resize_cursor(ResizeZone.NONE)
        assert parent.cursor().shape() == Qt.CursorShape.ArrowCursor


class TestStartSystemResizeNullHandle:
    """Test _start_system_resize when windowHandle() returns None."""

    def test_resize_returns_when_window_handle_is_none(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        with (
            patch.object(parent, "isMaximized", return_value=False),
            patch.object(parent, "windowHandle", return_value=None) as mock_h,
        ):
            handler._start_system_resize(ResizeZone.TOP)
            mock_h.assert_called_once()


class TestHandleMouseRelease:
    """Tests for handle_mouse_release (lines 220-229)."""

    def test_none_event_is_noop(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        handler.handle_mouse_release(None)

    def test_event_is_noop(self, parent: QWidget) -> None:
        """Non-None event still does nothing (only None guard)."""
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        release = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            QPointF(2.0, 2.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        handler.handle_mouse_release(release)


class TestHandleLeave:
    """Tests for handle_leave (lines 231-240)."""

    def test_none_event_noop(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        handler.handle_leave(None)

    def test_resets_cursor_when_enabled(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        handler._last_zone = ResizeZone.LEFT
        parent.setCursor(Qt.CursorShape.SizeHorCursor)
        leave = QEvent(QEvent.Type.Leave)
        handler.handle_leave(leave)
        assert handler._last_zone == ResizeZone.NONE

    def test_disabled_does_not_reset(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler._last_zone = ResizeZone.LEFT
        leave = QEvent(QEvent.Type.Leave)
        handler.handle_leave(leave)
        assert handler._last_zone == ResizeZone.LEFT


class TestHandleMouseMove:
    """Tests for handle_mouse_move (lines 195-218)."""

    def test_none_event_returns_false(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        assert handler.handle_mouse_move(None) is False

    def test_disabled_returns_false(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        move = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(200.0, 2.0),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        assert handler.handle_mouse_move(move) is False

    def test_in_resize_zone_returns_true(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        move = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(2.0, 2.0),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        with patch.object(handler, "_update_resize_cursor") as mock_update:
            assert handler.handle_mouse_move(move) is True
            mock_update.assert_called_once()

    def test_not_in_resize_zone_returns_false(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        move = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(200.0, 150.0),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        with patch.object(handler, "_restore_default_cursor") as mock_restore:
            assert handler.handle_mouse_move(move) is False
            mock_restore.assert_called_once()


class TestEventFilter:
    """Tests for event_filter (lines 255-294)."""

    def test_none_obj_or_event_returns_false(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        assert handler.event_filter(None, None) is False

    def test_disabled_returns_false(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        move = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(2.0, 2.0),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        assert handler.event_filter(parent, move) is False

    def test_non_mouse_event_returns_false(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        timer_event = QEvent(QEvent.Type.Timer)
        assert handler.event_filter(parent, timer_event) is False

    def test_mouse_move_in_zone_consumed(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        move = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(10.0, 10.0),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        with (
            patch.object(handler, "get_resize_zone", return_value=ResizeZone.TOP_LEFT),
            patch.object(handler, "_update_resize_cursor"),
        ):
            assert handler.event_filter(parent, move) is False

    def test_mouse_move_outside_zone_restores_cursor(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        move = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(10.0, 10.0),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        with (
            patch.object(handler, "get_resize_zone", return_value=ResizeZone.NONE),
            patch.object(handler, "_restore_default_cursor"),
        ):
            assert handler.event_filter(parent, move) is False

    def test_mouse_press_in_zone_consumed(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(10.0, 10.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        with (
            patch.object(handler, "get_resize_zone", return_value=ResizeZone.TOP_LEFT),
            patch.object(handler, "_start_system_resize") as mock_start,
        ):
            assert handler.event_filter(parent, press) is True
            mock_start.assert_called_once_with(ResizeZone.TOP_LEFT)

    def test_mouse_press_outside_zone_not_consumed(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(10.0, 10.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        with (
            patch.object(handler, "get_resize_zone", return_value=ResizeZone.NONE),
            patch.object(handler, "_start_system_resize"),
        ):
            assert handler.event_filter(parent, press) is False

    def test_mouse_press_right_button_not_consumed(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(10.0, 10.0),
            Qt.MouseButton.RightButton,
            Qt.MouseButton.RightButton,
            Qt.KeyboardModifier.NoModifier,
        )
        with patch.object(handler, "_start_system_resize") as mock_start:
            assert handler.event_filter(parent, press) is False
            mock_start.assert_not_called()

    def test_non_leave_non_mouse_returns_false(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        key_event = QEvent(QEvent.Type.KeyPress)
        assert handler.event_filter(parent, key_event) is False


class TestInstallEventFilterOnChildren:
    """Tests for install_event_filter_on_children (lines 296-305)."""

    def test_installs_filter_on_widget_and_children(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        child1 = QWidget(parent)
        QWidget(child1)
        with patch.object(parent, "installEventFilter") as mock_install:
            handler.install_event_filter_on_children(parent)
            mock_install.assert_called()

    def test_widget_without_children(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        with patch.object(parent, "installEventFilter"):
            handler.install_event_filter_on_children(parent)


def _mouse_event(
    event_type: QEvent.Type,
    local: tuple[float, float],
    glob: tuple[float, float],
    button: Qt.MouseButton = Qt.MouseButton.NoButton,
) -> QMouseEvent:
    return QMouseEvent(
        event_type,
        QPointF(*local),
        QPointF(*glob),
        button,
        button,
        Qt.KeyboardModifier.NoModifier,
    )


class TestManualResize:
    """Cover the manual-resize fallback when system resize is refused."""

    def _start_manual(self, handler: WindowResizeHandler, zone: ResizeZone) -> None:
        handler._manual_resize_zone = zone
        handler._manual_resize_start_geom = handler.main_window.geometry()
        handler._manual_resize_start_pos = QPoint(100, 100)

    @pytest.mark.parametrize(
        "zone, dx, dy, attr",
        [
            (ResizeZone.RIGHT, 30, 0, "width"),
            (ResizeZone.LEFT, -30, 0, "x"),
            (ResizeZone.BOTTOM, 0, 30, "height"),
            (ResizeZone.TOP, 0, -30, "y"),
            (ResizeZone.BOTTOM_RIGHT, 30, 30, "width"),
            (ResizeZone.TOP_LEFT, -30, -30, "x"),
        ],
    )
    def test_perform_manual_resize_moves_geometry(
        self,
        parent: QWidget,
        zone: ResizeZone,
        dx: int,
        dy: int,
        attr: str,
    ) -> None:
        handler = WindowResizeHandler(parent)
        parent.setGeometry(50, 50, 400, 300)
        self._start_manual(handler, zone)
        before = parent.geometry()
        handler._perform_manual_resize(QPoint(100 + dx, 100 + dy))
        after = parent.geometry()
        if attr == "width":
            assert after.width() != before.width()
        elif attr == "height":
            assert after.height() != before.height()
        elif attr == "x":
            assert after.x() != before.x()
        else:
            assert after.y() != before.y()

    def test_perform_manual_resize_noop_without_state(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler._perform_manual_resize(QPoint(10, 10))  # must not raise

    def test_perform_manual_resize_enforces_minimum(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        parent.setMinimumSize(200, 150)
        parent.setGeometry(50, 50, 400, 300)
        self._start_manual(handler, ResizeZone.RIGHT)
        handler._perform_manual_resize(QPoint(-5000, 100))
        assert parent.width() >= 200

    def test_perform_manual_resize_enforces_min_height_top(
        self, parent: QWidget
    ) -> None:
        handler = WindowResizeHandler(parent)
        parent.setMinimumSize(200, 150)
        parent.setGeometry(50, 50, 400, 300)
        self._start_manual(handler, ResizeZone.TOP)
        handler._perform_manual_resize(QPoint(100, 5000))
        assert parent.height() == 150
        assert parent.y() == 50 + 300 - 150

    def test_perform_manual_resize_enforces_min_width_left(
        self, parent: QWidget
    ) -> None:
        handler = WindowResizeHandler(parent)
        parent.setMinimumSize(200, 150)
        parent.setGeometry(50, 50, 400, 300)
        self._start_manual(handler, ResizeZone.LEFT)
        handler._perform_manual_resize(QPoint(5000, 100))
        assert parent.width() == 200
        assert parent.x() == 50 + 400 - 200

    def test_end_manual_resize_resets_state(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        self._start_manual(handler, ResizeZone.RIGHT)
        handler._end_manual_resize()
        assert handler._manual_resize_zone == ResizeZone.NONE
        assert handler._manual_resize_start_geom is None
        assert handler._manual_resize_start_pos is None

    def test_start_pos_fallback_in_handle_mouse_move(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        parent.setGeometry(50, 50, 400, 300)
        handler._manual_resize_zone = ResizeZone.RIGHT
        handler._manual_resize_start_geom = parent.geometry()
        handler._manual_resize_start_pos = None
        move = _mouse_event(QEvent.Type.MouseMove, (10.0, 10.0), (60.0, 60.0))
        assert handler.handle_mouse_move(move) is True
        assert handler._manual_resize_start_pos is not None

    def test_handle_mouse_release_ends_manual_resize(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        self._start_manual(handler, ResizeZone.RIGHT)
        release = _mouse_event(
            QEvent.Type.MouseButtonRelease,
            (10.0, 10.0),
            (60.0, 60.0),
            Qt.MouseButton.LeftButton,
        )
        handler.handle_mouse_release(release)
        assert handler._manual_resize_zone == ResizeZone.NONE

    def test_press_captures_manual_start_pos(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        # windowHandle() is None for an unshown widget -> manual fallback.
        press = _mouse_event(
            QEvent.Type.MouseButtonPress,
            (2.0, 2.0),
            (52.0, 52.0),
            Qt.MouseButton.LeftButton,
        )
        assert handler.handle_mouse_press(press) is True
        assert handler._manual_resize_zone != ResizeZone.NONE
        assert handler._manual_resize_start_pos is not None

    def test_system_resize_refused_falls_back_to_manual(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        fake_handle = MagicMock()
        fake_handle.startSystemResize.return_value = False
        with patch.object(parent, "windowHandle", return_value=fake_handle):
            press = _mouse_event(
                QEvent.Type.MouseButtonPress,
                (2.0, 2.0),
                (52.0, 52.0),
                Qt.MouseButton.LeftButton,
            )
            assert handler.handle_mouse_press(press) is True
        assert handler._manual_resize_zone != ResizeZone.NONE


class TestEventFilterCoverage:
    """Cover event_filter manual-resize, move, press and double-click paths."""

    def test_event_filter_none_and_disabled(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        assert handler.event_filter(None, None) is False
        assert handler.event_filter(parent, None) is False
        handler.set_custom_title_bar_enabled(False)
        move = _mouse_event(QEvent.Type.MouseMove, (2.0, 2.0), (52.0, 52.0))
        assert handler.event_filter(parent, move) is False

    def test_event_filter_manual_resize_move_and_release(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        parent.setGeometry(50, 50, 400, 300)
        handler._manual_resize_zone = ResizeZone.RIGHT
        handler._manual_resize_start_geom = parent.geometry()
        handler._manual_resize_start_pos = QPoint(60, 60)

        move = _mouse_event(QEvent.Type.MouseMove, (10.0, 10.0), (70.0, 70.0))
        assert handler.event_filter(parent, move) is True
        assert parent.width() == 410

        release = _mouse_event(
            QEvent.Type.MouseButtonRelease,
            (10.0, 10.0),
            (70.0, 70.0),
            Qt.MouseButton.LeftButton,
        )
        assert handler.event_filter(parent, release) is True
        assert handler._manual_resize_zone == ResizeZone.NONE

    def test_event_filter_mouse_move_in_zone_updates_cursor(
        self, parent: QWidget
    ) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        parent.setGeometry(50, 50, 400, 300)
        parent.move(0, 0)
        # Local (2,2) -> global (2,2) when widget at origin.
        move = _mouse_event(QEvent.Type.MouseMove, (2.0, 2.0), (2.0, 2.0))
        with patch.object(handler, "_update_resize_cursor") as mock_update:
            handler.event_filter(parent, move)
        mock_update.assert_called()

    def test_event_filter_press_in_zone_starts_resize(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        parent.move(0, 0)
        press = _mouse_event(
            QEvent.Type.MouseButtonPress,
            (2.0, 2.0),
            (2.0, 2.0),
            Qt.MouseButton.LeftButton,
        )
        with patch.object(handler, "_start_system_resize") as mock_start:
            assert handler.event_filter(parent, press) is True
        mock_start.assert_called_once()

    def test_event_filter_dblclick_top_toggles_maximize(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        parent.move(0, 0)
        dbl = _mouse_event(
            QEvent.Type.MouseButtonDblClick,
            (200.0, 2.0),
            (200.0, 2.0),
            Qt.MouseButton.LeftButton,
        )
        with (
            patch.object(parent, "isMaximized", return_value=False),
            patch.object(parent, "showMaximized") as show_max,
        ):
            assert handler.event_filter(parent, dbl) is True
        show_max.assert_called_once()

    def test_event_filter_dblclick_top_restores_when_maximized(
        self, parent: QWidget
    ) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        parent.move(0, 0)
        dbl = _mouse_event(
            QEvent.Type.MouseButtonDblClick,
            (200.0, 2.0),
            (200.0, 2.0),
            Qt.MouseButton.LeftButton,
        )
        with (
            patch.object(parent, "isMaximized", return_value=True),
            patch.object(parent, "showNormal") as show_normal,
        ):
            assert handler.event_filter(parent, dbl) is True
        show_normal.assert_called_once()

    def test_event_filter_non_mouse_event_returns_false(self, parent: QWidget) -> None:
        handler = WindowResizeHandler(parent)
        handler.set_custom_title_bar_enabled(True)
        leave = QEvent(QEvent.Type.Leave)
        assert handler.event_filter(parent, leave) is False
