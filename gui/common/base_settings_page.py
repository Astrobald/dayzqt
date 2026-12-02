"""Base class for settings pages to reduce code duplication."""

from typing import TYPE_CHECKING, Any

from PyQt6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.config.default_config import DefaultConfig

if TYPE_CHECKING:
    from core.interfaces.infrastructure_interfaces import IPreferencesController


class BaseSettingsPage(QWidget):
    """Base class for all settings pages with common UI setup."""

    main_layout: QVBoxLayout
    form_layout: QFormLayout
    desc_label: QLabel

    def __init__(self, parent: QWidget | None = None) -> None:
        """Initialize the BaseSettingsPage."""
        super().__init__(parent)
        self._setup_ui()

    def _setup_ui(self) -> None:
        """Initialize the common user interface for settings pages."""
        layout = QVBoxLayout(self)

        # Description
        desc_label = QLabel(self._get_description())
        desc_label.setWordWrap(True)
        layout.addWidget(desc_label)

        # Form layout for settings
        form_layout = self.create_form_layout()
        layout.addLayout(form_layout)

        # Store references for subclasses
        self.main_layout = layout
        self.form_layout = form_layout
        self.desc_label = desc_label

        # Setup specific settings
        self._setup_specific_settings(form_layout)

        # Add stretch at the end for consistent spacing
        layout.addStretch()

    def create_spinbox(self) -> QSpinBox:
        """Return a spin box that fills its form field column.

        ``QAbstractSpinBox`` defaults to ``QSizePolicy.Minimum``, so it
        keeps its ``sizeHint`` width — which varies with the range digits
        and suffix — instead of stretching like ``QLineEdit`` does. An
        expanding policy lets the ``QFormLayout`` give it the whole field
        column, whatever the active Qt style (Fusion or a native one such
        as Breeze).
        """
        spinbox = QSpinBox(self)
        spinbox.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        return spinbox

    def create_combobox(self) -> QComboBox:
        """Return a combo box that fills its form field column.

        ``QComboBox`` keeps its ``sizeHint`` width under native styles (e.g.
        Breeze on KDE Plasma with the ``Native`` theme) instead of stretching
        like ``QLineEdit`` does. An expanding policy lets the ``QFormLayout``
        give it the whole field column, whatever the active Qt style.
        """
        combo = QComboBox(self)
        combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        return combo

    def create_lineedit(self) -> QLineEdit:
        """Return a line edit that fills its form field column.

        ``QLineEdit`` defaults to ``QSizePolicy.Expanding`` under Fusion, but
        some native styles (e.g. Breeze on KDE Plasma) can keep its
        ``sizeHint`` width instead of stretching. An explicit expanding
        policy guarantees it takes the whole field column whatever the active
        Qt style.
        """
        line_edit = QLineEdit(self)
        line_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        return line_edit

    def create_form_layout(self, parent: QWidget | None = None) -> QFormLayout:
        """Return a form layout with increased vertical spacing between rows.

        Native styles (e.g. Breeze on KDE Plasma) render form rows too
        tightly, making group-box titles collide with their first field. A
        larger fixed spacing keeps the layout airy whatever the active Qt
        style. An extra top margin is also added so the first field does not
        touch the group-box title, while the left/right/bottom margins from
        the active style are preserved.
        """
        layout = QFormLayout(parent)
        layout.setVerticalSpacing(DefaultConfig.FORM_LAYOUT_VERTICAL_SPACING)
        margins = layout.contentsMargins()
        layout.setContentsMargins(
            margins.left(),
            margins.top() + DefaultConfig.FORM_LAYOUT_VERTICAL_SPACING,
            margins.right(),
            margins.bottom(),
        )
        return layout

    def _get_description(self) -> str:
        """Get the description for this settings page."""
        raise NotImplementedError("Subclasses must implement _get_description()")

    def _setup_specific_settings(self, form_layout: QFormLayout) -> None:
        """Set up specific settings for the page."""
        raise NotImplementedError(
            "Subclasses must implement _setup_specific_settings()"
        )

    def load_config(self, preferences_controller: "IPreferencesController") -> None:
        """Load configuration values into the UI controls."""
        raise NotImplementedError("Subclasses must implement load_config()")

    def save_config(self, preferences_controller: "IPreferencesController") -> None:
        """Save configuration values from the UI controls."""
        raise NotImplementedError("Subclasses must implement save_config()")

    def reset_to_defaults(
        self, preferences_controller: "IPreferencesController"
    ) -> None:
        """Reset the UI controls to their default values.

        Does not persist: values are written when the user saves the
        settings window.
        """
        raise NotImplementedError("Subclasses must implement reset_to_defaults()")

    def validate_inputs(self) -> list[str]:
        """Validate user inputs and return list of error messages."""
        return []

    @staticmethod
    def show_validation_dialog(
        title: str,
        message: str,
        parent: QWidget | None = None,
        theme_manager: Any | None = None,
        preferences_controller: Any | None = None,
    ) -> None:
        """Show a validation error dialog."""
        from gui.common.dialog_factory import DialogFactory

        if DialogFactory.should_use_custom_dialogs(preferences_controller):
            DialogFactory.warning(
                parent,
                theme_manager,
                preferences_controller,
                title,
                message,
            )
            return
        msg_box = QMessageBox(parent)
        msg_box.setIcon(QMessageBox.Icon.Warning)
        msg_box.setWindowTitle(title)
        msg_box.setText(message)
        msg_box.exec()
