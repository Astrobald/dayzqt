"""System menu for frameless main windows.

Builds the Alt+Space system menu (Restore, Move, Size, Minimize, Maximize,
Close) and enters the platform's interactive move/resize modes. Extracted
from ``MainWindow`` to keep the window class focused on wiring.
"""

import contextlib

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QMainWindow, QMenu

from core.i18n import _


class SystemMenuController:
    """Shows the system menu and drives interactive move/resize modes."""

    def __init__(self, window: QMainWindow) -> None:
        """Initialize with the window the menu acts upon."""
        self._window = window

    def show(self) -> None:
        """Show the system menu for frameless windows."""
        window = self._window
        menu = QMenu(window)
        restore_action = QAction(_("Restore"), window)
        restore_action.triggered.connect(window.showNormal)
        menu.addAction(restore_action)

        move_action = QAction(_("Move"), window)
        move_action.triggered.connect(self.start_move)
        menu.addAction(move_action)

        size_action = QAction(_("Size"), window)
        size_action.triggered.connect(self.start_resize)
        menu.addAction(size_action)

        menu.addSeparator()

        minimize_action = QAction(_("Minimize"), window)
        minimize_action.triggered.connect(window.showMinimized)
        menu.addAction(minimize_action)

        if window.isMaximized():
            maximize_action = QAction(_("Maximize"), window)
            maximize_action.setEnabled(False)
            menu.addAction(maximize_action)
        else:
            maximize_action = QAction(_("Maximize"), window)
            maximize_action.triggered.connect(window.showMaximized)
            menu.addAction(maximize_action)

        menu.addSeparator()

        close_action = QAction(_("Close"), window)
        close_action.triggered.connect(window.close)
        menu.addAction(close_action)

        # Position the menu at the top-left of the window
        menu.exec(window.mapToGlobal(QPoint(0, 0)))

    def start_move(self) -> None:
        """Enter the platform's interactive move mode (Alt+Space > Move)."""
        handle = self._window.windowHandle()
        if handle is not None:
            with contextlib.suppress(AttributeError, RuntimeError):
                handle.startSystemMove()

    def start_resize(self) -> None:
        """Enter interactive resize from the bottom-right corner."""
        handle = self._window.windowHandle()
        if handle is not None:
            with contextlib.suppress(AttributeError, RuntimeError):
                handle.startSystemResize(Qt.Edge.RightEdge | Qt.Edge.BottomEdge)
