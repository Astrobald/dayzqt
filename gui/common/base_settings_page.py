"""Base class for settings pages to reduce code duplication."""

from typing import TYPE_CHECKING, Any

from PyQt6.QtWidgets import QFormLayout, QLabel, QMessageBox, QVBoxLayout, QWidget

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
        form_layout = QFormLayout()
        layout.addLayout(form_layout)

        # Store references for subclasses
        self.main_layout = layout
        self.form_layout = form_layout
        self.desc_label = desc_label

        # Setup specific settings
        self._setup_specific_settings(form_layout)

        # Add stretch at the end for consistent spacing
        layout.addStretch()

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
    def _show_validation_dialog(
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
