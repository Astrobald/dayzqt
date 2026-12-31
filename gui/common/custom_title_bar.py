"""Custom Title Bar - Application Title Bar Management.

This module provides custom title bar support for the DayZQt application,
enabling seamless integration with application themes (Dark, Light, Native).
The custom title bar replaces the native window title bar when enabled.

Features:
- Custom buttons (close, minimize, maximize)
- Drag functionality for window movement
- Double-click to maximize/restore
- Theme integration via ThemeManager
- Platform-specific behavior handling
"""

import contextlib
import os
import traceback
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from PyQt6.QtCore import QEvent, QPoint, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QMouseEvent
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)

from core.i18n import _
from core.utils.safe_logging import get_safe_logger
from gui.theme import theme_registry
from gui.theme.colors import ThemePalette, current_palette
from gui.theme.palette_engine import PaletteEngine

from ..theming.font_utils import get_font_manager
from .constants import UIConstants

if TYPE_CHECKING:
    from ..theming.theme_manager import IThemeManager
    from .title_bar_controller import TitleBarController

__all__ = [
    "RESIZE_BORDER_THICKNESS",
    "CustomTitleBar",
    "ITitleBarController",
    "TitleBarController",
]

# Create a module-level logger
logger = get_safe_logger(__name__)

# Resize zone measured from the window edges: the frameless frame outline
# (1px) plus the app-frame inset, with 1px of slack so the whole padded
# edge stays grabbable. Derived from APP_FRAME_INSET so both cannot drift
# apart if the inset changes.
RESIZE_BORDER_THICKNESS = UIConstants.APP_FRAME_INSET + 6


class ITitleBarController:
    """Interface for Title Bar Management.

    Defines the contract for title bar operations including:
    - Title updates
    - Theme integration
    - Window state management
    """

    def set_title(self, title: str) -> None:
        """Set the window title."""

    def update_theme(self, theme_mode: str) -> None:
        """Update title bar appearance based on theme."""

    def set_maximized(self, maximized: bool) -> None:
        """Update maximize button state."""


class CustomTitleBar(QWidget, ITitleBarController):
    """Custom title bar that integrates with application themes.

    Provides a custom window title bar with buttons for window control
    and drag functionality for window movement. Integrates with the
    application's theme system for consistent appearance.
    """

    # Signals for window control
    close_clicked = pyqtSignal()
    minimize_clicked = pyqtSignal()
    maximize_clicked = pyqtSignal()

    def __init__(
        self,
        parent: QWidget,
        theme_manager: "IThemeManager",
        title: str = "DayZQt",
        icon_path: str | None = None,
        show_maximize_button: bool = True,
        show_minimize_button: bool = True,
        palette: ThemePalette | None = None,
        show_platform_indicator: bool = True,
    ) -> None:
        """Initialize the custom title bar.

        Args:
            parent: Parent widget (main window)
            theme_manager: Theme manager for color integration
            palette: Theme used for contrast fallbacks. Defaults to the
                installed one; refreshed by :meth:`update_theme`.
            title: Window title
            icon_path: Path to window icon (optional)
            show_maximize_button: Whether to show the maximize button
            show_minimize_button: Whether to show the minimize button
            show_platform_indicator: Whether to show the Qt backend
                indicator (xcb/Wayland). Only shown on the main window, not
                on dialogs.

        Raises:
            ValueError: If parent or theme_manager is None
            TypeError: If parent is not a QWidget or theme_manager is invalid

        """
        # Validate required parameters
        if parent is None:
            raise ValueError("parent cannot be None")
        if not isinstance(parent, QWidget):
            raise TypeError(f"parent must be a QWidget, got {type(parent).__name__}")
        if theme_manager is None:
            raise ValueError("theme_manager cannot be None")

        super().__init__(parent)
        self.theme_manager = theme_manager
        self._palette = palette if palette is not None else current_palette()
        self._is_maximized = False
        # Drag state - using Optional[...] instead of setattr/delattr to avoid
        # fragile attribute-based state management.
        self._drag_start_pos: QPoint | None = None
        self._window_start_pos: QPoint | None = None
        # Cache QSS content to avoid repeated file I/O
        self._qss_cache: dict[str, str] = {}
        # Store direct reference to main window for drag functionality
        self._main_window: QWidget | None = None
        # Enable mouse tracking for drag detection
        self.setAttribute(Qt.WidgetAttribute.WA_MouseTracking, True)
        self._show_maximize_button = show_maximize_button
        self._show_minimize_button = show_minimize_button
        self._show_platform_indicator = show_platform_indicator
        # Icon label is optional (may be None if icon loading fails)
        self.icon_label: QLabel | None = None

        self._setup_ui(title, icon_path)
        self._apply_theme()

    def disconnect_signals(self) -> None:
        """Disconnect all signals to prevent memory leaks.

        Side effects:
            - All connected slots will be disconnected
            - Subsequent signal emissions will have no effect until reconnected
        """
        signals = [
            self.close_clicked,
            self.minimize_clicked,
            self.maximize_clicked,
        ]
        for signal in signals:
            with contextlib.suppress(RuntimeError, TypeError):
                signal.disconnect()

    def set_main_window(self, main_window: QWidget) -> None:
        """Set the main window reference for drag functionality.

        Args:
            main_window: The main window instance

        Raises:
            TypeError: If main_window is not a QWidget

        Side effects:
            - Enables window dragging via title bar
            - Replaces any previously set main window reference

        """
        self._main_window = main_window

    def _setup_ui(self, title: str, icon_path: str | None) -> None:
        """Set up the title bar UI components.

        Args:
            title: Window title text
            icon_path: Optional path to window icon file

        Side effects:
            - Creates and adds widgets to layout
            - Sets initial styling based on theme
            - May log warnings if icon loading fails

        """
        # Get font manager for system font integration
        font_manager = get_font_manager()

        # Set fixed height
        self.setFixedHeight(UIConstants.TITLE_BAR_HEIGHT)

        # Main layout
        layout = QHBoxLayout(self)
        layout.setContentsMargins(UIConstants.TITLE_BAR_LAYOUT_MARGIN_LEFT, 0, 0, 0)
        layout.setSpacing(0)

        # Window icon
        if icon_path:
            icon_file = Path(icon_path)
            # Only attempt to load if file exists
            if icon_file.exists():
                self.icon_label = QLabel()
                icon_size = UIConstants.TITLE_BAR_ICON_SIZE
                self.icon_label.setFixedSize(icon_size, icon_size)
                self.icon_label.setScaledContents(True)
                # Load icon if path is provided
                try:
                    icon = QIcon(icon_path)
                    pixmap = icon.pixmap(16, 16)
                    # Check if pixmap is valid (not null)
                    if not pixmap.isNull():
                        self.icon_label.setPixmap(pixmap)
                        layout.addWidget(self.icon_label)
                        layout.addSpacing(UIConstants.TITLE_BAR_ICON_SPACING)
                    else:
                        logger.warning(
                            "Icon file exists but pixmap is null: %s", icon_path
                        )
                        self.icon_label = None
                except (
                    AttributeError,
                    RuntimeError,
                    ValueError,
                    OSError,
                ) as e:
                    logger.warning("Failed to load icon: %s", e)
                    self.icon_label = None
            else:
                logger.warning("Icon file does not exist: %s", icon_path)
                self.icon_label = None

        # Title label - use system font with title size
        self.title_label = QLabel(title)
        self.title_label.setToolTip(title)
        title_font = font_manager.create_scaled_font(
            base_size=font_manager.get_title_font_size(),
            bold=True,
            family=font_manager.get_system_font_family(),
        )
        self.title_label.setFont(title_font)
        self.title_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        layout.addWidget(self.title_label)

        # Qt Platform indicator — only shown on the main window, not on
        # dialogs, so the backend (xcb/Wayland) clutter is confined to the
        # application's primary window.
        if self._show_platform_indicator and os.environ.get(
            "DAYZQT_DEBUG_PLATFORM", ""
        ) not in ("", "0"):
            self.platform_label = QLabel("")
            platform_font = font_manager.create_scaled_font(
                base_size=font_manager.get_title_font_size() - 2,
                family=font_manager.get_system_font_family(),
            )
            self.platform_label.setFont(platform_font)
            self.platform_label.setAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
            self._update_platform_indicator()
            layout.addWidget(self.platform_label)
        else:
            self.platform_label = QLabel("")

        # Stretch to push buttons to the right
        layout.addStretch()

        button_size = UIConstants.TITLE_BAR_BUTTON_SIZE

        # Minimize button - use system font
        self.minimize_button = QPushButton("—")
        self.minimize_button.setFixedSize(button_size, button_size)
        button_font = font_manager.create_scaled_font(
            base_size=font_manager.get_system_font_size(),
            bold=True,
        )
        self.minimize_button.setFont(button_font)
        self.minimize_button.clicked.connect(self._on_minimize_clicked)
        self.minimize_button.setAccessibleName(_("Minimize"))
        self.minimize_button.setToolTip(_("Minimize"))
        layout.addWidget(self.minimize_button)

        if not self._show_minimize_button:
            self.minimize_button.hide()

        # Maximize button - use system font
        self.maximize_button = QPushButton("\u25a1")
        self.maximize_button.setFixedSize(button_size, button_size)
        self.maximize_button.setFont(button_font)
        self.maximize_button.clicked.connect(self._on_maximize_clicked)
        self.maximize_button.setAccessibleName(_("Maximize"))
        self.maximize_button.setToolTip(_("Maximize"))
        layout.addWidget(self.maximize_button)

        if not self._show_maximize_button:
            self.maximize_button.hide()

        # Close button - use system font
        self.close_button = QPushButton("\u2715")
        self.close_button.setFixedSize(button_size, button_size)
        self.close_button.setFont(button_font)
        self.close_button.clicked.connect(self._on_close_clicked)
        self.close_button.setAccessibleName(_("Close"))
        self.close_button.setToolTip(_("Close"))
        layout.addWidget(self.close_button)

    def _apply_theme(self) -> None:
        """Apply current theme to title bar components.

        Edge cases handled:
            - Theme manager None: Falls back to default colors
            - Invalid color type: Falls back to default colors
            - Missing get_primary_color: Logs error and uses fallback
            - Invalid color value: Catches ValueError and uses fallback
            - Unexpected errors: Catches generic Exception with traceback
        """
        # Default fallback colors (always applied first for safety)
        palette = current_palette()
        default_bg = palette.BASE
        default_text = palette.TEXT

        try:
            # Validate theme_manager has required method
            if not hasattr(self.theme_manager, "get_primary_color"):
                logger.warning(
                    "theme_manager does not have get_primary_color method, "
                    "using default colors"
                )
                self._apply_fallback_styles(default_bg, default_text)
                return

            # Get primary color from theme
            primary_color = self.theme_manager.get_primary_color()

            if primary_color and isinstance(primary_color, QColor):
                # Use theme's primary color for title bar background
                bg_color = primary_color.name()
                # Use theme's text color for title bar text
                text_color_obj = self.theme_manager.get_text_color()
                if text_color_obj and isinstance(text_color_obj, QColor):
                    text_color = text_color_obj.name()
                else:
                    # Fallback to WCAG 2.1 contrast calculation if text color not available
                    text_color = PaletteEngine.get_contrasting_text_color(primary_color)
            else:
                # Fallback colors from the active palette
                bg_color = palette.BASE
                # Take it from the theme for consistency
                text_color = palette.TEXT

            # Apply styles
            self._apply_styles(bg_color, text_color)

        except (
            AttributeError,
            ValueError,
            RuntimeError,
            OSError,
        ) as e:
            if isinstance(e, AttributeError):
                logger.error("Attribute error in theme_manager: %s", e)
            elif isinstance(e, ValueError):
                logger.error("Invalid color value from theme: %s", e)
            else:
                logger.error(
                    "Unexpected error applying title bar theme: %s\n%s",
                    e,
                    traceback.format_exc(),
                )
            self._apply_fallback_styles(default_bg, default_text)

    def _apply_styles(self, bg_color: str, text_color: str) -> None:
        """Apply styles to title bar components from external QSS file.

        Args:
            bg_color: Background color for the title bar
            text_color: Text color for labels and buttons

        """
        try:
            # Load QSS template from file
            qss_path = (
                Path(__file__).parent.parent / "resources" / "styles" / "title_bar.qss"
            )
            if qss_path.exists():
                # Use cached QSS content to avoid repeated file I/O
                qss_file_key = str(qss_path)
                if qss_file_key not in self._qss_cache:
                    with open(qss_path, encoding="utf-8") as f:
                        self._qss_cache[qss_file_key] = f.read()

                # Replace placeholders with actual colors
                qss_template = self._qss_cache[qss_file_key]
                stylesheet = qss_template.format(
                    bg_color=bg_color, text_color=text_color
                )
                self.setStyleSheet(stylesheet)
                # Set object name for close button to apply specific styling
                self.close_button.setObjectName("closeButton")
            else:
                # Fallback to inline styles if file not found
                logger.warning("QSS file not found: %s, using inline styles", qss_path)
                self._apply_inline_styles()
        except (
            AttributeError,
            KeyError,
            ValueError,
            OSError,
            RuntimeError,
        ) as e:
            logger.warning("Failed to load QSS file: %s, using inline styles", e)
            self._apply_inline_styles()

    def _apply_inline_styles(self) -> None:
        """Apply inline styles via CSS classes as a QSS-file fallback.

        The exact colors are taken from the QSS file when available; this
        method only sets the dynamic properties and forces a re-polish so
        the new classes are picked up.
        """
        self.setProperty("class", "title-bar")
        self.title_label.setProperty("class", "title-bar-label")
        self.minimize_button.setProperty("class", "title-bar-button")
        self.maximize_button.setProperty("class", "title-bar-button")
        self.close_button.setProperty("class", "title-bar-close-button")

        for widget in (
            self,
            self.title_label,
            self.minimize_button,
            self.maximize_button,
            self.close_button,
        ):
            style = widget.style()
            if style is not None:
                style.unpolish(widget)
                style.polish(widget)

    def _apply_fallback_styles(self, bg_color: str, text_color: str) -> None:
        """Apply fallback styles when theme application fails.

        The QSS file's color placeholders are already pre-fallback, so
        re-running _apply_styles is enough; the underlying failure is
        already logged by the caller at WARNING/ERROR level.
        """
        logger.debug("Applying fallback styles to title bar")
        self._apply_styles(bg_color, text_color)

    def _is_dark_theme(self) -> bool:
        """Check if current theme is dark."""
        try:
            prefs = getattr(self.theme_manager, "preferences_controller", None)
            theme_mode = prefs.get("theme_mode", "Dark") if prefs is not None else None
            if theme_mode == "Native":
                app = cast(QApplication, QApplication.instance())
                if app is not None:
                    style_hints = app.styleHints()
                    if style_hints is not None:
                        return style_hints.colorScheme() == Qt.ColorScheme.Dark
                return True
            definition = theme_registry.resolve_theme(theme_mode or "Dark")
            if definition is not None:
                return definition.is_dark
            return (theme_mode or "Dark").lower() in {"dark", "brume"}
        except (AttributeError, KeyError, TypeError) as e:
            logger.debug("Error determining dark theme in _is_dark_theme: %s", e)
            return True

    def _update_platform_indicator(self) -> None:
        """Update the Qt platform indicator label with current backend."""
        platform = os.environ.get("QT_QPA_PLATFORM", "auto")
        display = os.environ.get("DISPLAY")
        wayland_display = os.environ.get("WAYLAND_DISPLAY")

        # Determine actual running platform
        if platform == "wayland" or (wayland_display and not display):
            actual_platform = "WAYLAND"
        elif platform == "xcb":
            actual_platform = "XCB"
        else:
            # Auto-detection result
            actual_platform = "WAYLAND" if wayland_display else "XCB"

        self.platform_label.setText(f" ({actual_platform})")

    def set_title(self, title: str) -> None:
        """Set the window title.

        Args:
            title: New window title

        Side effects:
            - Updates the title label text immediately
            - Does not affect the window's actual title (use window.setWindowTitle)

        """
        self.title_label.setText(title)
        self.title_label.setToolTip(title)

    def update_theme(self, theme_mode: str) -> None:
        """Update title bar appearance based on theme.

        Args:
            theme_mode: Theme mode (Dark, Light, Native)

        Side effects:
            - Recalculates color contrast based on new theme
            - Applies new stylesheet to title bar
            - Falls back to default colors if theme manager fails

        """
        self._palette = current_palette()
        self._apply_theme()

    @property
    def is_maximized(self) -> bool:
        """Return whether the window is currently maximized."""
        return self._is_maximized

    def set_maximized(self, maximized: bool) -> None:
        """Update maximize button state.

        Args:
            maximized: True if window is maximized

        Side effects:
            - Updates maximize button text (\u25a1 vs \u2750)
            - Stores state for future reference

        """
        self._is_maximized = maximized
        # Update button text
        self.maximize_button.setText("\u2750" if maximized else "\u25a1")
        label = _("Restore") if maximized else _("Maximize")
        self.maximize_button.setToolTip(label)
        self.maximize_button.setAccessibleName(label)

    def _on_close_clicked(self) -> None:
        """Handle close button click."""
        self.close_clicked.emit()

    def _on_minimize_clicked(self) -> None:
        """Handle minimize button click."""
        self.minimize_clicked.emit()

    def _on_maximize_clicked(self) -> None:
        """Handle maximize button click."""
        self.maximize_clicked.emit()

    def mouseDoubleClickEvent(self, event: QMouseEvent | None) -> None:
        """Handle double-click to maximize/restore.

        Args:
            event: Mouse event

        """
        if event is None:
            return

        if event.button() == Qt.MouseButton.LeftButton and self._is_draggable_area(
            event.pos()
        ):
            self.maximize_clicked.emit()
        super().mouseDoubleClickEvent(event)

    def _is_draggable_area(self, pos: QPoint) -> bool:
        """Check if the position is in a draggable area (not on buttons)."""
        if self.close_button.geometry().contains(pos):
            return False
        if self.minimize_button.geometry().contains(pos):
            return False
        return not self.maximize_button.geometry().contains(pos)

    def _get_main_window(self) -> QWidget | None:
        """Get the main window reference with fallback to parent."""
        return (
            self._main_window
            if self._main_window is not None
            else cast(QWidget, self.parent())
        )

    def mousePressEvent(self, event: QMouseEvent | None) -> None:
        """Handle mouse press for window dragging.

        Args:
            event: Mouse event

        Edge cases handled:
            - None event: Early return to prevent crash
            - Right/middle button: Ignored, only left button triggers drag
            - Button area: Drag disabled when clicking on window controls
            - Wayland compatibility: Uses startSystemMove() with fallback
            - Multi-screen: startSystemMove() handles screen transitions
            - Resize zone: Clicks in the top RESIZE_BORDER_THICKNESS pixels are
              handled by MainWindow's event filter to keep a single source
              of truth for resize behavior.

        """
        if event is None:
            return

        if event.button() == Qt.MouseButton.LeftButton and self._is_draggable_area(
            event.pos()
        ):
            # Resize-zone presses never reach this method on the main
            # window: the window's event filter consumes them first
            # (startSystemResize). No local guard needed — duplicating
            # the zone math here would create a dead strip.
            window = self._get_main_window()
            if window is not None:
                window_handle = window.windowHandle()
                if window_handle is not None:
                    try:
                        # startSystemMove returns False when the compositor
                        # refuses (e.g. surface not yet committed); fall
                        # through to the manual drag instead of swallowing
                        # the press.
                        system_move_ok = window_handle.startSystemMove()
                        if system_move_ok:
                            event.accept()
                            return
                        logger.debug("startSystemMove refused, using fallback")
                    except (AttributeError, RuntimeError) as e:
                        logger.warning("startSystemMove failed, using fallback: %s", e)
                # Atomic state: assign both or neither to keep the
                # invariant that mouseMoveEvent expects. Also reached when
                # the window has no handle yet (early presses).
                # Limitation: this manual move() path does not
                # trigger the compositor's window snapping (only
                # startSystemMove does); acceptable as a degraded
                # fallback when the platform lacks system move.
                start = event.globalPosition().toPoint()
                self._drag_start_pos = start
                self._window_start_pos = window.pos()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent | None) -> None:
        """Handle mouse move for window dragging.

        Args:
            event: Mouse event

        """
        if event is None:
            return

        if self._drag_start_pos is not None and self._window_start_pos is not None:
            window = self._get_main_window()
            if window is not None:
                delta = event.globalPosition().toPoint() - self._drag_start_pos
                new_pos = self._window_start_pos + delta
                window.move(new_pos)
                event.accept()
                return

        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent | None) -> None:
        """Handle mouse release.

        Args:
            event: Mouse event

        """
        if event is None:
            return

        self._drag_start_pos = None
        self._window_start_pos = None
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event: QEvent | None) -> None:
        """Reset drag state only when the button is already released.

        The press-accepting widget keeps the implicit mouse grab, so
        mouseReleaseEvent is always delivered and clears the state itself.
        Resetting here while the left button is still held would kill an
        in-progress manual drag the moment the cursor leaves the 32px
        title bar — which is every real drag. The reset only remains
        useful for the pathological case where the release was missed.
        """
        buttons = QApplication.mouseButtons()
        left_held = bool(buttons & Qt.MouseButton.LeftButton)
        if self._drag_start_pos is not None and not left_held:
            self._drag_start_pos = None
            self._window_start_pos = None
        super().leaveEvent(event)


def __getattr__(name: str) -> Any:
    """Re-export TitleBarController without a circular import.

    ``title_bar_controller`` imports ``CustomTitleBar`` from this module,
    so the controller is resolved lazily on first attribute access.
    """
    if name == "TitleBarController":
        from . import title_bar_controller

        return title_bar_controller.TitleBarController
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
