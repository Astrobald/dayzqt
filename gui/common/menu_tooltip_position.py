"""Menu tooltip position adjustment for QMenu popups on Wayland."""

from __future__ import annotations

from PyQt6.QtCore import QEvent, QObject, QPoint
from PyQt6.QtGui import QHelpEvent
from PyQt6.QtWidgets import QMenu, QToolTip

# Height of the Wayland control geometry strip set by QTipLabel::placeTip
# (qtbase qtooltip.cpp: QRect(p.x() - 4, p.y() - 24, 4, 24)).
CONTROL_GEOMETRY_HEIGHT = 24


class MenuTooltipPositionFilter(QObject):
    """Keeps QMenu tooltip positions inside the menu surface."""

    def eventFilter(  # pyright: ignore[reportIncompatibleMethodOverride]
        self, obj: QObject | None, ev: QEvent | None
    ) -> bool:
        """Handle ToolTip events whose natural position falls outside the menu.

        Qt 6.11 anchors QMenu tooltips on Wayland with a control geometry
        that must stay inside the QMenu popup surface. For the last item
        of a menu the natural tooltip position lies below the surface, so
        the compositor rejects the tooltip window: the QTipLabel is
        created with the correct text but never becomes visible. The
        position is shifted up to the closest value that keeps the
        anchor inside the menu surface.
        """
        if not isinstance(obj, QMenu):
            return False
        if not isinstance(ev, QHelpEvent) or ev.type() != QEvent.Type.ToolTip:
            return False
        menu: QMenu = obj
        action = menu.actionAt(ev.pos())
        if action is None:
            return False
        tooltip = action.toolTip()
        if not tooltip:
            return False
        global_pos = ev.globalPos()
        menu_bottom = self._menu_bottom(menu)
        max_y = menu_bottom - CONTROL_GEOMETRY_HEIGHT
        if global_pos.y() <= max_y:
            return False
        adjusted = QPoint(global_pos.x(), max_y)
        local = menu.mapFromGlobal(adjusted)
        if not menu.actionGeometry(action).contains(local):
            return False
        QToolTip.showText(adjusted, tooltip, menu)
        return True

    def _menu_bottom(self, menu: QMenu) -> int:
        """Return the bottom edge of the menu surface in global coordinates."""
        geo = menu.geometry()
        origin = menu.mapToGlobal(QPoint(0, 0))
        return origin.y() + geo.height()


_FILTER = MenuTooltipPositionFilter()


def install_menu_tooltip_position_filter(menu: QMenu) -> None:
    """Install the tooltip position filter on the given menu."""
    menu.installEventFilter(_FILTER)
