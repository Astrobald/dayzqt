"""Window management mixin for ServerBrowserTab.

Contains panel-toggle logic (left panel and mods list visibility),
window-width adjustment, and spacing calculations, extracted from
``ServerBrowserTab`` for separation of concerns.
"""

from PyQt6.QtCore import pyqtSlot as Slot
from PyQt6.QtWidgets import QWidget

from core.utils.safe_logging import get_safe_logger

__all__ = ["ServerBrowserWindowMixin"]

logger = get_safe_logger(__name__)


class ServerBrowserWindowMixin:
    """Window-size and panel-visibility methods extracted from ``ServerBrowserTab``.

    Requires the host class to provide: ``left_widget``, ``right_widget``,
    ``table_panel``, ``mods_panel``, ``_left_panel_visible``,
    ``_mods_list_visible``, ``preferences_controller``, and ``_panel_toggle_delta``.
    """

    def _panel_toggle_delta(self, panel_width: int) -> int:
        """Compute the window width delta for a side panel toggle.

        Args:
            panel_width: Fixed width of the toggled panel.

        Returns:
            Panel width plus the horizontal layout spacing.
        """
        layout = self.layout()  # type: ignore[attr-defined]
        spacing = layout.spacing() if layout is not None else 0
        return panel_width + max(0, spacing)

    def _adjust_window_width(self, delta: int) -> None:
        """Resize the top-level window width when a side panel is toggled.

        Does nothing when the window is maximized or fullscreen. The new
        width is clamped to the window's minimum width.

        Args:
            delta: Width change in pixels (negative to shrink).
        """
        window: QWidget | None = self.window()  # type: ignore[attr-defined]
        if window is None or window is self:  # type: ignore[comparison-overlap]
            return
        if window.isMaximized() or window.isFullScreen():
            return
        new_width = max(window.minimumWidth(), window.width() + delta)
        window.resize(new_width, window.height())

    @Slot()
    def _toggle_left_panel(self) -> None:
        """Toggle the visibility of the left panel."""
        if self._left_panel_visible:
            self._hide_left_panel()
        else:
            self._show_left_panel()

    @Slot()
    def _toggle_mods_list(self) -> None:
        """Toggle the visibility of the mods list."""
        if self._mods_list_visible:
            self._hide_mods_list()
        else:
            self._show_mods_list()

    @Slot()
    def _hide_left_panel(self) -> None:
        """Hide the left panel (search and filters)."""
        self._left_panel_visible = False
        self.left_widget.setVisible(False)  # type: ignore[attr-defined]
        self.table_panel.show_left_panel_button.setVisible(True)  # type: ignore[attr-defined]
        self.table_panel.hide_panel_button.setVisible(False)  # type: ignore[attr-defined]
        self.preferences_controller.set("left_panel_visible", False)  # type: ignore[attr-defined]
        self.preferences_controller.save_config()  # type: ignore[attr-defined]

    @Slot()
    def _show_left_panel(self) -> None:
        """Show the left panel (search and filters)."""
        self._left_panel_visible = True
        self.left_widget.setVisible(True)  # type: ignore[attr-defined]
        self.table_panel.show_left_panel_button.setVisible(False)  # type: ignore[attr-defined]
        self.table_panel.hide_panel_button.setVisible(True)  # type: ignore[attr-defined]
        self.preferences_controller.set("left_panel_visible", True)  # type: ignore[attr-defined]
        self.preferences_controller.save_config()  # type: ignore[attr-defined]

    @Slot()
    def _hide_mods_list(self) -> None:
        """Hide the mods list."""
        self._mods_list_visible = False
        self.mods_panel.setVisible(False)  # type: ignore[attr-defined]
        self.table_panel.show_mods_button.setVisible(True)  # type: ignore[attr-defined]
        self.table_panel.hide_mods_button.setVisible(False)  # type: ignore[attr-defined]
        self.right_widget.setVisible(False)  # type: ignore[attr-defined]
        self.preferences_controller.set("mods_list_visible", False)  # type: ignore[attr-defined]
        self.preferences_controller.save_config()  # type: ignore[attr-defined]

    @Slot()
    def _show_mods_list(self) -> None:
        """Show the mods list."""
        self._mods_list_visible = True
        self.mods_panel.setVisible(True)  # type: ignore[attr-defined]
        self.table_panel.show_mods_button.setVisible(False)  # type: ignore[attr-defined]
        self.table_panel.hide_mods_button.setVisible(True)  # type: ignore[attr-defined]
        self.right_widget.setVisible(True)  # type: ignore[attr-defined]
        self.preferences_controller.set("mods_list_visible", True)  # type: ignore[attr-defined]
        self.preferences_controller.save_config()  # type: ignore[attr-defined]
