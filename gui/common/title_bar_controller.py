"""Title Bar Controller - Window Title Bar Management.

This module provides the controller that manages title bar behavior for
top-level windows and dialogs, supporting both native and custom title
bars. It applies frameless window flags, restores geometry, centers the
window, and wires the custom title bar widget signals.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, cast

from PyQt6.QtCore import QByteArray, Qt
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QApplication, QDialog, QWidget

from core.utils.safe_logging import get_safe_logger

from . import custom_title_bar
from .custom_title_bar import ITitleBarController

if TYPE_CHECKING:
    from PyQt6.QtWidgets import QMainWindow

    from ..theming.theme_manager import IThemeManager
    from .custom_title_bar import CustomTitleBar

logger = get_safe_logger(__name__)


class TitleBarController(ITitleBarController):
    """Controller for managing title bar behavior.

    Provides a unified interface for title bar management,
    supporting both native and custom title bars.
    """

    def __init__(
        self,
        main_window: QWidget,
        theme_manager: IThemeManager,
        use_custom_title_bar: bool = False,
        for_dialog: bool = False,
    ) -> None:
        """Initialize the title bar controller.

        Args:
            main_window: Main window instance
            theme_manager: Theme manager instance
            use_custom_title_bar: Whether to use custom title bar
            for_dialog: Whether this is for a dialog (skips centering and
                geometry restore; FramelessWindowHint is still applied)

        """
        self.main_window = main_window
        self.theme_manager = theme_manager
        self._use_custom = use_custom_title_bar
        self._for_dialog = for_dialog
        self._custom_title_bar: CustomTitleBar | None = None

        if use_custom_title_bar:
            self._setup_custom_title_bar()

    def _setup_custom_title_bar(self) -> None:
        """Set up custom title bar for the main window.

        Orchestrates the small private helpers below; each handles a single
        concern (icon resolution, widget construction, window flag
        manipulation, centering) so this method stays short and readable.
        """
        try:
            self._custom_title_bar = self._build_custom_title_bar()
            if self._custom_title_bar is None:
                return

            self._install_event_filter_on_title_bar()
            self._connect_title_bar_signals()

            if self._for_dialog:
                self._apply_frameless_flags_for_dialog()
            else:
                self._apply_frameless_flags_for_window()

        except (
            AttributeError,
            RuntimeError,
            ValueError,
            OSError,
        ) as e:
            logger.error("Failed to setup custom title bar: %s", e)
            self._use_custom = False

    def _build_custom_title_bar(self) -> CustomTitleBar | None:
        """Create and configure the CustomTitleBar widget."""
        icon_path = self._resolve_icon_path()
        # Resolved via the module so tests patching
        # gui.common.custom_title_bar.CustomTitleBar still apply.
        return custom_title_bar.CustomTitleBar(
            parent=self.main_window,
            theme_manager=self.theme_manager,
            title=self.main_window.windowTitle(),
            icon_path=icon_path,
            show_maximize_button=not self._for_dialog,
            show_minimize_button=not self._for_dialog,
            show_platform_indicator=not self._for_dialog,
        )

    def _resolve_icon_path(self) -> str | None:
        """Locate the embedded dayzqt_512.png icon, or return None."""
        embedded_icon_path = (
            Path(__file__).parent.parent / "resources" / "images" / "dayzqt_512.png"
        )
        if embedded_icon_path.exists():
            return str(embedded_icon_path)
        return None

    def _install_event_filter_on_title_bar(self) -> None:
        """Install MainWindow as event filter on the custom title bar.

        When the title bar ignores a mouse press (e.g. in the top resize
        zone), MainWindow's eventFilter() intercepts it for resize handling.
        """
        if self._custom_title_bar is None:
            return
        self._custom_title_bar.set_main_window(self.main_window)
        self._custom_title_bar.installEventFilter(self.main_window)

    def _connect_title_bar_signals(self) -> None:
        """Wire title bar button signals to main window actions."""
        if self._custom_title_bar is None:
            return
        self._custom_title_bar.close_clicked.connect(self.main_window.close)
        self._custom_title_bar.minimize_clicked.connect(self.main_window.showMinimized)
        self._custom_title_bar.maximize_clicked.connect(self._toggle_maximize)

    def _apply_frameless_flags_for_dialog(self) -> None:
        """Apply FramelessWindowHint for a dialog (no centering/geometry).

        Re-applies window modality after changing flags: ``setWindowFlags``
        recreates the native handle and can drop the modality on some
        compositors (notably KDE Plasma), which would let the user interact
        with the parent window while the dialog is open.
        """
        current_flags = self.main_window.windowFlags()
        new_flags = (
            current_flags | Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog
        )
        self.main_window.setWindowFlags(new_flags)
        # Re-apply modality that setWindowFlags may have dropped.
        if isinstance(self.main_window, QDialog):
            self.main_window.setWindowModality(Qt.WindowModality.ApplicationModal)

    def _apply_frameless_flags_for_window(self) -> None:
        """Apply FramelessWindowHint for a top-level window.

        Saves geometry before changing window flags (setWindowFlags
        recreates the native handle, which would discard unsaved geometry),
        restores it afterwards, then centers the window if no saved
        geometry was applied.
        """
        current_flags = self.main_window.windowFlags()
        new_flags = current_flags | Qt.WindowType.FramelessWindowHint

        main_wnd = cast("QMainWindow", self.main_window)
        saved_geometry = main_wnd.saveGeometry()
        saved_state = self._safe_save_state(main_wnd)

        self.main_window.setWindowFlags(new_flags)

        self._restore_geometry_if_needed(main_wnd, saved_geometry, saved_state)
        self._ensure_mouse_tracking()
        self._center_window_if_no_geometry()
        self.main_window.show()

    def _safe_save_state(self, main_wnd: QMainWindow) -> QByteArray:
        """Return saveState() result.

        Available on QMainWindow in PyQt6.6+; the try/except is kept
        as a forward-compat guard for older PyQt6 builds where the
        method may be missing.
        """
        try:
            return main_wnd.saveState()
        except AttributeError:
            return QByteArray()

    def _restore_geometry_if_needed(
        self,
        main_wnd: QMainWindow,
        saved_geometry: QByteArray,
        saved_state: QByteArray,
    ) -> None:
        """Restore geometry after setWindowFlags only if not already restored."""
        if not saved_geometry:
            return
        if getattr(self.main_window, "_geometry_restored", False):
            return
        # Preserve the geometry saved just before setWindowFlags. This must
        # not set _geometry_restored: that flag means "prefs geometry was
        # applied" (see WindowGeometryManager.restore) and gates the
        # first-run centering fallback below. A window never positioned by
        # the user sits at (0, 0); flagging it here would skip centering.
        main_wnd.restoreGeometry(saved_geometry)
        if not saved_state.isEmpty():
            main_wnd.restoreState(saved_state)

    def _ensure_mouse_tracking(self) -> None:
        """Enable mouse tracking on the main window."""
        self.main_window.setAttribute(Qt.WidgetAttribute.WA_MouseTracking, True)

    def _center_window_if_no_geometry(self) -> None:
        """Center the window on the primary screen if no saved geometry exists."""
        if getattr(self.main_window, "_geometry_restored", False):
            return
        current_pos = self.main_window.pos()
        if current_pos.x() or current_pos.y():
            return
        centered = self._try_center_on_primary_screen()
        if not centered:
            self._fallback_position()

    def _try_center_on_primary_screen(self) -> bool:
        """Center on primary screen; return True if a position was applied."""
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return False
        screen_geometry = screen.availableGeometry()
        x = (
            screen_geometry.x()
            + (screen_geometry.width() - self.main_window.width()) // 2
        )
        y = (
            screen_geometry.y()
            + (screen_geometry.height() - self.main_window.height()) // 2
        )
        self.main_window.move(x, y)
        logger.info("Window centered at: (%s, %s)", x, y)
        final_pos = self.main_window.pos()
        return not (not final_pos.x() and not final_pos.y())

    def _fallback_position(self) -> None:
        """Move the window to a default fallback position."""
        fallback_x, fallback_y = 100, 100
        self.main_window.move(fallback_x, fallback_y)
        logger.warning(
            "Fallback: Window positioned at (%s, %s)", fallback_x, fallback_y
        )

    def update_maximize_state(self, state: Qt.WindowState) -> None:
        """Synchronize maximize button with the actual window state.

        Called by MainWindow.changeEvent() (WindowStateChange), replacing
        the previous dead code that attempted to connect to a non-existent
        `windowStateChanged` signal on QMainWindow (PyQt6).

        Args:
            state: New window state.

        """
        if self._custom_title_bar is None:
            return
        is_maximized = bool(state & Qt.WindowState.WindowMaximized)
        if self._custom_title_bar.is_maximized != is_maximized:
            self._custom_title_bar.set_maximized(is_maximized)

    def cleanup(self) -> None:
        """Clean up resources and disconnect signals."""
        if self._custom_title_bar is not None:
            try:
                # Clear focus first: the clicked close button still holds
                # focus, and destroying a focused widget corrupts the
                # focus chain (segfault in removeFromFocusChain).
                focus_widget = QApplication.focusWidget()
                if focus_widget is not None and self._custom_title_bar.isAncestorOf(
                    focus_widget
                ):
                    focus_widget.clearFocus()
                # Undo the filter installed in
                # _install_event_filter_on_title_bar: the window filters
                # events destined to the title bar.
                self._custom_title_bar.removeEventFilter(self.main_window)
                self._custom_title_bar.disconnect_signals()
                # No deleteLater(): the title bar is a child widget and is
                # destroyed with its window. A deferred delete races with
                # the parent's destruction and crashes in QWidget's
                # destructor when the posted event arrives too late.
            except (RuntimeError, AttributeError) as e:
                logger.debug("Title bar cleanup skipped: %s", e)
            self._custom_title_bar = None

    def _toggle_maximize(self) -> None:
        """Toggle window maximize state."""
        if self.main_window.isMaximized():
            self.main_window.showNormal()
            if self._custom_title_bar:
                self._custom_title_bar.set_maximized(False)
        else:
            self.main_window.showMaximized()
            if self._custom_title_bar:
                self._custom_title_bar.set_maximized(True)

    def set_title(self, title: str) -> None:
        """Set the window title.

        Args:
            title: New window title

        """
        self.main_window.setWindowTitle(title)
        if self._custom_title_bar:
            self._custom_title_bar.set_title(title)

    def update_theme(self, theme_mode: str) -> None:
        """Update title bar appearance based on theme.

        Args:
            theme_mode: Theme mode

        """
        if self._custom_title_bar:
            self._custom_title_bar.update_theme(theme_mode)

    def set_maximized(self, maximized: bool) -> None:
        """Update maximize button state.

        Args:
            maximized: True if window is maximized

        """
        if self._custom_title_bar:
            self._custom_title_bar.set_maximized(maximized)

    def is_custom(self) -> bool:
        """Check if using custom title bar."""
        return self._use_custom

    def get_custom_title_bar(self) -> CustomTitleBar | None:
        """Get the custom title bar instance."""
        return self._custom_title_bar
