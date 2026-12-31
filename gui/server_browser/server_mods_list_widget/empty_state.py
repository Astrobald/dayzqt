"""Empty/loading state and spinner animation for ServerModsListWidget.

Extracted from ``main.py`` as a mixin: ``self`` is the widget itself, so
the state attributes (``empty_container``, ``mod_table``, ``_spinner_timer``…)
stay on the widget and every existing call site keeps working.
"""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QBoxLayout, QWidget

from core.i18n import _
from gui.theme.colors import ThemePalette
from gui.theming.font_utils import get_font_css


class EmptyStateMixin(QWidget):
    """Empty/loading container transitions and the loading spinner."""

    # Type-only attribute contracts provided by ServerModsListWidget.
    repair_button: Any
    refresh_button: Any
    empty_title: Any
    empty_description: Any
    empty_hint: Any
    empty_icon: Any
    empty_container: Any
    mod_table: Any
    top_stretch_index: int
    empty_stretch_index: int
    _text_color: str
    _hint_color: str
    _spinner_timer: QTimer | None
    _spinner_frame_index: int
    _SPINNER_FRAMES: tuple[str, ...]
    _SPINNER_INTERVAL_MS: int

    def _update_empty_state_colors(self) -> None:
        """Update empty state colors based on current theme."""
        self.empty_description.setStyleSheet(
            f"color: {self._text_color}; {get_font_css()}"
        )
        self.empty_hint.setStyleSheet(
            f"color: {self._hint_color}; {get_font_css(italic=True)}"
        )

    @staticmethod
    def _resolve_status_color(palette: ThemePalette, status: Any) -> str:
        """Resolve the status foreground color from the given theme palette.

        Args:
            palette: Theme to take the semantic colours from.
            status: Mod status key.

        Returns:
            Hex colour for that status, or the neutral one when unknown.

        """
        mapping = {
            "not_installed": palette.TEXT_COLOR_RED,
            "needs_update": palette.TEXT_COLOR_ORANGE,
            "version_warning": palette.TEXT_COLOR_ORANGE,
            "installed": palette.TEXT_COLOR_GREEN,
        }
        return mapping.get(status, palette.GRAY)

    def _show_empty_state(self, message: str, keep_buttons: bool = False) -> None:
        """Show empty state with message.

        Args:
            message: Message shown in the empty state title.
            keep_buttons: When True, keep the refresh and repair buttons
                enabled (used for search-filter empty states).
        """
        if not keep_buttons:
            self.repair_button.setEnabled(False)
            self.refresh_button.setEnabled(False)
        self.empty_title.setText(message)
        self._reset_empty_icon()
        self.empty_description.setText("")
        self.empty_hint.setText("")
        self.empty_container.setVisible(True)
        self.mod_table.setVisible(False)
        layout = self.layout()
        if layout and isinstance(layout, QBoxLayout):
            if hasattr(self, "empty_stretch_index"):
                layout.setStretch(self.empty_stretch_index, 1)
            if hasattr(self, "top_stretch_index"):
                layout.setStretch(self.top_stretch_index, 1)

    def _reset_empty_icon(self) -> None:
        """Reset the empty icon to the default empty state."""
        if hasattr(self, "empty_icon") and self.empty_icon:
            self.empty_icon.setText("\U0001f5a5\ufe0f")
            self._stop_spinner_timer()

    def _start_spinner_timer(self) -> None:
        """Start the spinner animation timer."""
        if self._spinner_timer is None:
            self._spinner_timer = QTimer(self)
            self._spinner_timer.timeout.connect(self._advance_spinner_frame)
        if not self._spinner_timer.isActive():
            self._spinner_frame_index = 0
            self._advance_spinner_frame()
            self._spinner_timer.start(self._SPINNER_INTERVAL_MS)

    def _stop_spinner_timer(self) -> None:
        """Stop the spinner animation timer."""
        if self._spinner_timer is not None and self._spinner_timer.isActive():
            self._spinner_timer.stop()

    def _advance_spinner_frame(self) -> None:
        """Advance to the next spinner frame."""
        if not hasattr(self, "empty_icon"):
            return
        self._spinner_frame_index = (self._spinner_frame_index + 1) % len(
            self._SPINNER_FRAMES
        )
        self.empty_icon.setText(self._SPINNER_FRAMES[self._spinner_frame_index])

    def _show_loading_state(self, message: str | None = None) -> None:
        """Show a transient "loading" state while mod data is being fetched.

        The visual is the same empty-state container, but the icon and
        copy change to make it obvious that the user hasn't been left with
        an empty table — the previous server's mod list is just being
        replaced by the new one.
        """
        self.repair_button.setEnabled(False)
        if hasattr(self, "empty_icon"):
            self.empty_icon.setText(self._SPINNER_FRAMES[0])
        self._start_spinner_timer()
        self.empty_title.setText(message if message is not None else _("Loading…"))
        # Clear description / hint so the user only sees the loading line.
        if hasattr(self, "empty_description"):
            self.empty_description.setText("")
        if hasattr(self, "empty_hint"):
            self.empty_hint.setText("")
        self.empty_container.setVisible(True)
        self.mod_table.setVisible(False)
        layout = self.layout()
        if layout and isinstance(layout, QBoxLayout):
            if hasattr(self, "empty_stretch_index"):
                layout.setStretch(self.empty_stretch_index, 1)
            if hasattr(self, "top_stretch_index"):
                layout.setStretch(self.top_stretch_index, 1)

    def _show_table_view(self) -> None:
        """Switch the widget from the empty / loading container to the table.

        Called once a refresh has populated rows so the user can see
        them. The previous code path inlined this transition inside
        ``update_mods``, which is why the table stayed empty for the
        whole time ``update_mods`` was asynchronously fetching the
        new server's mods.
        """
        self.empty_container.setVisible(False)
        self.mod_table.setVisible(True)
        layout = self.layout()
        if layout and isinstance(layout, QBoxLayout):
            if hasattr(self, "empty_stretch_index"):
                layout.setStretch(self.empty_stretch_index, 0)
            if hasattr(self, "top_stretch_index"):
                layout.setStretch(self.top_stretch_index, 0)
