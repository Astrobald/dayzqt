"""Selected server components: display, refresh, distance, mod query, launch, favorites, preferences."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    pass

from PyQt6.QtWidgets import QCheckBox

from core.interfaces.infrastructure_interfaces import (
    IPreferencesController,
)
from core.utils.safe_logging import get_safe_logger

# Create a module-level logger
logger = get_safe_logger(__name__)


class IPreferencesManager(ABC):
    """Interface for managing widget preferences."""

    @abstractmethod
    def load_config_to_ui(self, force_check_checkbox: QCheckBox) -> None:
        """Load configuration settings to UI."""

    @abstractmethod
    def save_config_from_ui(self, force_check_checkbox: QCheckBox) -> None:
        """Save configuration settings from UI."""


class PreferencesManager(IPreferencesManager):
    """Manages widget preferences."""

    def __init__(self, preferences_controller: IPreferencesController):
        """Initialize the PreferencesManager."""
        self.preferences_controller = preferences_controller

    def load_config_to_ui(self, force_check_checkbox: QCheckBox) -> None:
        """Load configuration settings to UI."""
        force_check = self.preferences_controller.get("force_mod_verification", False)
        force_check_checkbox.setChecked(force_check)

    def save_config_from_ui(self, force_check_checkbox: QCheckBox) -> None:
        """Save configuration settings from UI."""
        from PyQt6.QtCore import Qt

        is_checked = force_check_checkbox.checkState() == Qt.CheckState.Checked
        self.preferences_controller.set("force_mod_verification", is_checked)
        self.preferences_controller.save_config()
