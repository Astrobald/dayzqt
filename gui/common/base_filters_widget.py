"""Base class for filter widgets to reduce code duplication."""

from PyQt6.QtWidgets import QGroupBox, QLabel, QVBoxLayout, QWidget

from core.i18n import _
from gui.theming.font_utils import get_header_font_css


class BaseFiltersWidget(QWidget):
    """Base class for all filter widgets with common UI setup."""

    def __init__(self, parent: QWidget | None = None) -> None:
        """Initialize the BaseFiltersWidget."""
        super().__init__(parent)
        self._setup_ui()

    def _setup_ui(self) -> None:
        """Initialize the common user interface for filter widgets."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        # Filters Group
        filters_group = QGroupBox()
        title_label = QLabel(_("Filters"))
        title_label.setStyleSheet(get_header_font_css(bold=True))
        filters_layout = QVBoxLayout(filters_group)
        # No top margin: the title label is the first layout item and must
        # not stack on top of the QGroupBox padding-top.
        filters_layout.setContentsMargins(10, 0, 10, 10)
        filters_layout.addWidget(title_label)
        layout.addWidget(filters_group)

        # Store references for subclasses
        self.main_layout = layout
        self.filters_group = filters_group
        self.filters_layout = filters_layout

        # Setup specific filters
        self._setup_specific_filters(filters_layout)

    def _setup_specific_filters(self, filters_layout: QVBoxLayout) -> None:
        """Set up specific filters for the widget.

        Must be implemented by subclasses.
        """
        raise NotImplementedError("Subclasses must implement _setup_specific_filters()")
