"""Tests for the menu tooltip position filter."""

from __future__ import annotations

from unittest.mock import patch

from PyQt6.QtCore import QEvent, QPoint
from PyQt6.QtGui import QHelpEvent
from PyQt6.QtWidgets import QApplication, QMenu, QToolTip, QWidget

from gui.common.menu_tooltip_position import (
    CONTROL_GEOMETRY_HEIGHT,
    MenuTooltipPositionFilter,
    install_menu_tooltip_position_filter,
)


def _menu_bottom_y(menu: QMenu) -> int:
    """Return the menu surface bottom edge in global coordinates."""
    origin = menu.mapToGlobal(QPoint(0, 0))
    return origin.y() + menu.geometry().height()


def _build_menu(height: int) -> QMenu:
    """Create a menu with one action carrying a tooltip."""
    menu = QMenu()
    action = menu.addAction("Only")
    assert action is not None
    action.setToolTip("Tooltip only")
    menu.resize(200, height)
    return menu


def _tooltip_event(menu: QMenu) -> QHelpEvent:
    """Build a ToolTip help event over the only action of the menu."""
    action = menu.actions()[0]
    rect = menu.actionGeometry(action)
    pos = QPoint(rect.x() + rect.width() // 2, rect.y() + rect.height() // 2)
    global_pos = menu.mapToGlobal(pos)
    return QHelpEvent(QEvent.Type.ToolTip, pos, global_pos)


def test_event_filter_ignores_non_menu_object(qapp: QApplication) -> None:
    """A ToolTip event for a non-QMenu object is left to the default handling."""
    filter_ = MenuTooltipPositionFilter()
    menu = _build_menu(120)
    event = _tooltip_event(menu)
    result = filter_.eventFilter(QWidget(), event)
    assert result is False


def test_event_filter_ignores_non_tooltip_event(qapp: QApplication) -> None:
    """A non-ToolTip event is left to the default handling."""
    filter_ = MenuTooltipPositionFilter()
    menu = _build_menu(120)
    event = QHelpEvent(QEvent.Type.MouseMove, QPoint(1, 1), QPoint(1, 1))
    result = filter_.eventFilter(menu, event)
    assert result is False


def test_event_filter_passes_through_position_inside_menu(
    qapp: QApplication,
) -> None:
    """A ToolTip event whose position stays inside the menu surface is untouched."""
    filter_ = MenuTooltipPositionFilter()
    menu = _build_menu(120)
    event = _tooltip_event(menu)
    with patch.object(QToolTip, "showText") as show_text:
        result = filter_.eventFilter(menu, event)
    assert result is False
    show_text.assert_not_called()


def test_event_filter_adjusts_position_below_menu_surface(qapp: QApplication) -> None:
    """A ToolTip event below the surface is shifted up to the surface edge."""
    filter_ = MenuTooltipPositionFilter()
    menu = _build_menu(30)
    event = _tooltip_event(menu)
    expected_y = _menu_bottom_y(menu) - CONTROL_GEOMETRY_HEIGHT
    with patch.object(QToolTip, "showText") as show_text:
        result = filter_.eventFilter(menu, event)
    assert result is True
    show_text.assert_called_once()
    adjusted_pos = show_text.call_args[0][0]
    assert adjusted_pos.y() == expected_y
    assert adjusted_pos.x() == event.pos().x()


def test_event_filter_keeps_position_when_action_outside_adjusted_area(
    qapp: QApplication,
) -> None:
    """The adjustment is skipped when the shifted position leaves the action."""
    filter_ = MenuTooltipPositionFilter()
    menu = _build_menu(10)
    event = _tooltip_event(menu)
    with patch.object(QToolTip, "showText") as show_text:
        result = filter_.eventFilter(menu, event)
    assert result is False
    show_text.assert_not_called()


def test_event_filter_ignores_action_without_tooltip(qapp: QApplication) -> None:
    """An action without a tooltip is left to the default handling."""
    filter_ = MenuTooltipPositionFilter()
    menu = QMenu()
    action = menu.addAction("No tooltip")
    menu.resize(200, 120)
    rect = menu.actionGeometry(action)
    pos = QPoint(rect.x() + rect.width() // 2, rect.y() + rect.height() // 2)
    event = QHelpEvent(QEvent.Type.ToolTip, pos, menu.mapToGlobal(pos))
    result = filter_.eventFilter(menu, event)
    assert result is False


def test_install_menu_tooltip_position_filter_sends_adjusted_tooltip(
    qapp: QApplication,
) -> None:
    """After installation, a ToolTip event below the surface shows the
    tooltip at the adjusted position."""
    menu = _build_menu(30)
    install_menu_tooltip_position_filter(menu)
    event = _tooltip_event(menu)
    expected_y = _menu_bottom_y(menu) - CONTROL_GEOMETRY_HEIGHT
    with patch.object(QToolTip, "showText") as show_text:
        qapp.sendEvent(menu, event)
    show_text.assert_called_once()
    adjusted_pos = show_text.call_args[0][0]
    assert adjusted_pos.y() == expected_y
