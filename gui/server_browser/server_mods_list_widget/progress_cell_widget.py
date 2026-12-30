"""Compact progress bar widget for table cells.

This module provides a lightweight progress bar widget that can be embedded
in table cells to show download progress for individual mods.
"""

from __future__ import annotations

from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import (
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from core.i18n import _
from gui.common.progress_bar_style import apply_primary_progress_colors
from gui.theme.colors import current_palette
from gui.theme.palette_engine import PaletteEngine


def format_size(size_bytes: int) -> str:
    """Format bytes to human-readable size string.

    Args:
        size_bytes: Size in bytes

    Returns:
        Formatted size string (e.g., "7.1 MB", "1.2 GB")

    """
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    if size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    return f"{size_bytes / (1024 * 1024 * 1024):.1f} GB"


class ProgressCellWidget(QWidget):
    """Compact progress bar widget for embedding in table cells."""

    def __init__(self, parent: QWidget | None = None) -> None:
        """Initialize the ProgressCellWidget."""
        super().__init__(parent)
        self._error_active = False
        self._setup_ui()

    def _setup_ui(self) -> None:
        """Build the compact progress bar layout."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(0)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFixedHeight(20)
        self.progress_bar.setFormat("0%")
        apply_primary_progress_colors(self.progress_bar)

        layout.addWidget(self.progress_bar)

    def _apply_error_colors(self) -> None:
        """Paint the chunk with the theme error color."""
        color = current_palette().TEXT_COLOR_RED
        palette = self.progress_bar.palette()
        palette.setColor(QPalette.ColorRole.Highlight, QColor(color))
        palette.setColor(
            QPalette.ColorRole.HighlightedText,
            QColor(PaletteEngine.contrast_text(color)),
        )
        self.progress_bar.setPalette(palette)

    def _restore_colors(self) -> None:
        """Restore the primary colors after an error state."""
        self._error_active = False
        apply_primary_progress_colors(self.progress_bar)

    def refresh_colors(self) -> None:
        """Re-apply the current theme colors, preserving the error state."""
        if self._error_active:
            self._apply_error_colors()
        else:
            apply_primary_progress_colors(self.progress_bar)

    def update_progress(
        self,
        percentage: int,
        message: str = "",
        current_size: int = 0,
        total_size: int = 0,
    ) -> None:
        """Update the progress bar value with percentage and optional size info.

        Args:
            percentage: Progress percentage (0-100). Negative values indicate errors.
            message: Optional message to display in the progress bar
            current_size: Current downloaded size in bytes
            total_size: Total size in bytes

        """
        # Clamp percentage to valid range (errors may pass negative values)
        clamped_percentage = max(0, min(100, percentage))
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(clamped_percentage)

        if percentage < 0:
            # Error state - show error indicator
            if not self._error_active:
                self._apply_error_colors()
                self._error_active = True
            self.progress_bar.setFormat(
                _("Error: {}").format(message) if message else _("Error")
            )
        else:
            if self._error_active:
                self._restore_colors()
            # Build display text with percentage and size info
            if message:
                self.progress_bar.setFormat(message)
            elif total_size > 0:
                current_str = format_size(current_size)
                total_str = format_size(total_size)
                parts = [f"{clamped_percentage}%", f"{current_str} / {total_str}"]
                self.progress_bar.setFormat(" | ".join(parts))
            else:
                self.progress_bar.setFormat(f"{clamped_percentage}%")

    def set_indeterminate(self, message: str | None = None) -> None:
        """Set the progress bar to indeterminate mode.

        Args:
            message: Message to display while in indeterminate mode

        """
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setFormat(
            message if message is not None else _("Downloading...")
        )

    def set_determinate(self, maximum: int = 100) -> None:
        """Set the progress bar to determinate mode.

        Args:
            maximum: Maximum value for the progress bar

        """
        self.progress_bar.setRange(0, maximum)
        self.progress_bar.setValue(0)

    def reset(self) -> None:
        """Reset the progress bar to its initial state."""
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("0%")
        if self._error_active:
            self._restore_colors()
