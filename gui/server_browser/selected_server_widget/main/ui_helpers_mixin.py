"""UI helpers mixin for SelectedServerWidget."""

from __future__ import annotations

import contextlib

from PyQt6.QtWidgets import QPushButton

from .base_mixin import SelectedServerWidgetBase

__all__ = ["UIHelpersMixin"]


class UIHelpersMixin(SelectedServerWidgetBase):
    """Static UI helper methods extracted from SelectedServerWidget."""

    @staticmethod
    def _safe_set_enabled(widget: QPushButton, enabled: bool) -> None:
        """Safely set widget enabled state, handling RuntimeError."""
        with contextlib.suppress(RuntimeError):
            widget.setEnabled(enabled)

    @staticmethod
    def _safe_set_tooltip(widget: QPushButton, tooltip: str) -> None:
        """Safely set widget tooltip, handling RuntimeError."""
        with contextlib.suppress(RuntimeError):
            widget.setToolTip(tooltip)
