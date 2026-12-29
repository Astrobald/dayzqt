"""Base Dialog - Foundation for Custom Title Bar Integration.

This module provides a base dialog class that automatically integrates
the custom title bar when enabled in preferences. All dialogs in the
application should inherit from this class to ensure consistent title bar
behavior across the application.

Features:
- Automatic custom title bar integration based on preferences
- Theme manager integration
- Consistent dialog styling
- Centralized title bar management
"""

import contextlib
from typing import TYPE_CHECKING, Optional

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QCloseEvent, QColor, QPalette
from PyQt6.QtWidgets import QApplication, QDialog, QVBoxLayout, QWidget

if TYPE_CHECKING:
    from core.interfaces.infrastructure_interfaces import IPreferencesController

    from ..theming.theme_manager import IThemeManager

from core.config.default_config import DefaultConfig
from core.i18n import _
from core.utils.safe_logging import get_safe_logger

from ..theme.colors import current_palette
from .constants import UIConstants
from .custom_title_bar import TitleBarController

logger = get_safe_logger(__name__)


class BaseDialog(QDialog):
    """Base dialog class with automatic custom title bar integration.

    This class provides a foundation for all dialogs in the application,
    automatically integrating the custom title bar when enabled in preferences.
    Subclasses should implement _setup_content() to define their specific UI.

    Usage:
        class MyDialog(BaseDialog):
            def _setup_content(self, main_layout: QVBoxLayout) -> None:
                # Add dialog-specific content here
                label = QLabel("Hello")
                main_layout.addWidget(label)
    """

    def __init__(
        self,
        theme_manager: Optional["IThemeManager"],
        preferences_controller: Optional["IPreferencesController"] = None,
        title: str | None = None,
        parent: QWidget | None = None,
        force_custom_title_bar: bool = False,
    ) -> None:
        """Initialize the base dialog.

        Args:
            theme_manager: Theme manager for styling
            preferences_controller: Preferences controller for settings (optional)
            title: Dialog title (defaults to the translated "Dialog")
            parent: Parent widget
            force_custom_title_bar: Force custom title bar regardless of preferences

        """
        super().__init__(parent)
        self.theme_manager = theme_manager
        self.preferences_controller = preferences_controller
        self._dialog_title = title if title is not None else _("Dialog")
        self._title_bar_controller: TitleBarController | None = None
        self._force_custom_title_bar = force_custom_title_bar

        self._setup_dialog()
        self._setup_title_bar()
        self._setup_ui()
        self._apply_surface_color()

        # The theme hook lives for the whole dialog lifetime; the default
        # implementation updates the custom title bar, subclasses that paint
        # theme-dependent surfaces extend it.
        if self.theme_manager is not None:
            self.theme_manager.register_theme_change_callback(self._on_theme_changed)

    def _setup_dialog(self) -> None:
        """Set up basic dialog properties."""
        self.setWindowTitle(self._dialog_title)
        self.setModal(True)
        # ApplicationModal blocks input on the whole application, which makes
        # window managers treat the dialog as part of the parent window group.
        # This gives consistent behavior across desktop environments: moving
        # the dialog also moves the parent window (Gnome), and the dialog
        # cannot be hidden behind the main window (KDE Plasma).
        self.setWindowModality(Qt.WindowModality.ApplicationModal)

    def _setup_title_bar(self) -> None:
        """Set up custom title bar if enabled in preferences.

        `force_custom_title_bar` short-circuits the preference lookup, so it
        also applies when no preferences controller was injected.
        """
        if self.theme_manager is None:
            return
        use_custom_title_bar = self._force_custom_title_bar
        if not use_custom_title_bar and self.preferences_controller is not None:
            use_custom_title_bar = bool(
                self.preferences_controller.get(
                    "USE_CUSTOM_TITLE_BAR", DefaultConfig.USE_CUSTOM_TITLE_BAR
                )
            )

        if use_custom_title_bar:
            # Create custom title bar for dialogs; the controller applies
            # FramelessWindowHint when the build succeeds.
            self._title_bar_controller = TitleBarController(
                main_window=self,
                theme_manager=self.theme_manager,
                use_custom_title_bar=True,
                for_dialog=True,
            )

    def _on_theme_changed(self) -> None:
        """Update theme-dependent state.

        The default implementation updates the custom title bar and re-applies
        the surface background color. Subclasses with their own
        theme-dependent painting extend it and call super().
        """
        self._update_title_bar_theme()
        self._apply_surface_color()

    def _apply_surface_color(self) -> None:
        """Paint the dialog and its auto-fill children from ``SETTINGS_SURFACE``.

        This gives every secondary dialog the same background as the Settings
        window for visual consistency. Only the ``Window`` palette role is
        touched, so inputs, buttons and text keep their themed values.
        """
        palette = current_palette()
        surface = QColor(palette.SETTINGS_SURFACE)
        targets: list[QWidget] = [self]
        for child in self.findChildren(QWidget):
            if child.autoFillBackground():
                targets.append(child)
        for widget in targets:
            widget_palette = widget.palette()
            widget_palette.setColor(QPalette.ColorRole.Window, surface)
            widget_palette.setColor(
                QPalette.ColorGroup.Disabled, QPalette.ColorRole.Window, surface
            )
            widget.setPalette(widget_palette)
            widget.setAutoFillBackground(True)

    def _update_title_bar_theme(self) -> None:
        """Update title bar theme when theme changes."""
        if self._title_bar_controller:
            theme_mode = (
                self.preferences_controller.get("theme_mode", "Dark")
                if self.preferences_controller is not None
                else "Dark"
            )
            self._title_bar_controller.update_theme(theme_mode)

    def _setup_ui(self) -> None:
        """Set up the dialog UI with title bar integration."""
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Frame container: _apply_frame_style decides whether common.qss
        # draws the dialog-frame border (frameless dialogs only) and sets
        # the matching inset, mirroring the main window's app-frame.
        frame_container = QWidget()
        frame_layout = QVBoxLayout(frame_container)
        frame_layout.setSpacing(0)
        self._frame_container = frame_container
        self._apply_frame_style()

        # Add custom title bar at the top
        if self._title_bar_controller:
            custom_title_bar = self._title_bar_controller.get_custom_title_bar()
            if custom_title_bar:
                custom_title_bar.setObjectName("custom_title_bar")
                frame_layout.addWidget(custom_title_bar)

        # Create content container
        content_container = QWidget()
        content_container.setObjectName("content_container")
        content_layout = QVBoxLayout(content_container)
        margin = UIConstants.DIALOG_CONTENT_MARGIN
        content_layout.setContentsMargins(margin, margin, margin, margin)
        content_layout.setSpacing(UIConstants.DIALOG_CONTENT_SPACING)

        # Call subclass implementation
        self._setup_content(content_layout)

        frame_layout.addWidget(content_container)
        main_layout.addWidget(frame_container)

    def _apply_frame_style(self) -> None:
        """Draw the frame only when the dialog has no OS frame (custom title bar)."""
        frame = getattr(self, "_frame_container", None)
        if frame is None:
            return
        # Key on the actual window flag: TitleBarController sets
        # FramelessWindowHint only when the title bar is built successfully,
        # so the frame stays in sync even on a degraded build.
        framed = bool(self.windowFlags() & Qt.WindowType.FramelessWindowHint)
        frame.setObjectName(UIConstants.DIALOG_FRAME_OBJECT_NAME if framed else "")
        margin = UIConstants.APP_FRAME_INSET if framed else 0
        layout = frame.layout()
        if layout is not None:
            layout.setContentsMargins(margin, margin, margin, margin)
        # objectName changed after the widget was polished (title bar
        # recreation) → refresh the style so the outline is redrawn.
        style = frame.style()
        if style is not None:
            style.unpolish(frame)
            style.polish(frame)

    def _setup_content(self, main_layout: QVBoxLayout) -> None:
        """Set up dialog-specific content.

        Subclasses must implement this method to add their specific UI elements.

        Args:
            main_layout: Main layout for dialog content

        """
        raise NotImplementedError("Subclasses must implement _setup_content() method")

    def set_title(self, title: str) -> None:
        """Set the dialog title.

        Args:
            title: New dialog title

        """
        self._dialog_title = title
        self.setWindowTitle(self._dialog_title)
        if self._title_bar_controller:
            self._title_bar_controller.set_title(self._dialog_title)

    def force_title_bar_recreation(self) -> None:
        """Force recreation of custom title bar if enabled.

        This method is useful when a dialog is reused and title bar
        needs to be properly reinitialized to ensure correct display.
        """
        # Clean up existing title bar if it exists. The theme hook stays
        # registered for the dialog lifetime; _update_title_bar_theme is a
        # no-op while no controller is set.
        if hasattr(self, "_title_bar_controller") and self._title_bar_controller:
            self._title_bar_controller = None

        # Recreate title bar
        self._setup_title_bar()

        # Update UI layout to show the new title bar
        self._update_ui_layout_for_title_bar()

        # The title bar mode changed → refresh the frame style.
        self._apply_frame_style()

    def _update_ui_layout_for_title_bar(self) -> None:
        """Update the UI layout to properly display the title bar.

        This ensures the title bar is correctly inserted into the dialog
        frame layout, ahead of the content container.
        """
        if self._title_bar_controller:
            custom_title_bar = self._title_bar_controller.get_custom_title_bar()
            if custom_title_bar:
                frame_container = getattr(self, "_frame_container", None)
                target_layout = (
                    frame_container.layout()
                    if frame_container is not None
                    else self.layout()
                )
                if target_layout and target_layout.count() > 0:
                    # Check if title bar already exists at position 0
                    item = target_layout.itemAt(0)
                    if item and item.widget():
                        existing_widget = item.widget()
                        if (
                            existing_widget
                            and existing_widget.objectName() == "custom_title_bar"
                        ):
                            # Replace existing title bar; clear focus first so
                            # deleting a focused button cannot corrupt the
                            # focus chain (segfault in removeFromFocusChain).
                            focus_widget = QApplication.focusWidget()
                            if (
                                focus_widget is not None
                                and existing_widget.isAncestorOf(focus_widget)
                            ):
                                focus_widget.clearFocus()
                            target_layout.removeWidget(existing_widget)
                            existing_widget.deleteLater()

                    # Insert new title bar at the beginning
                    custom_title_bar.setObjectName("custom_title_bar")
                    if isinstance(target_layout, QVBoxLayout):
                        target_layout.insertWidget(0, custom_title_bar)

    def _teardown(self) -> None:
        """Unregister the theme hook and clean up title bar resources."""
        if self.theme_manager is not None:
            with contextlib.suppress(AttributeError, RuntimeError):
                self.theme_manager.unregister_theme_change_callback(
                    self._on_theme_changed
                )

        if self._title_bar_controller:
            self._title_bar_controller.cleanup()
            self._title_bar_controller = None

    def closeEvent(self, a0: QCloseEvent | None) -> None:
        """Handle dialog close event.

        Unregisters the theme hook and cleans up title bar resources to
        prevent memory leaks and dangling signal connections.
        """
        self._teardown()

        # QDialog.closeEvent dereferences the event in C++; skip it when
        # called with None (test-driven cleanup).
        if a0 is not None:
            super().closeEvent(a0)

    def accept(self) -> None:
        """Handle accept by unregistering the theme hook and title bar."""
        self._teardown()
        super().accept()

    def reject(self) -> None:
        """Handle reject by unregistering the theme hook and title bar."""
        self._teardown()
        super().reject()

    def done(self, a0: int) -> None:
        """Handle done by unregistering the theme hook and title bar."""
        self._teardown()
        super().done(a0)
