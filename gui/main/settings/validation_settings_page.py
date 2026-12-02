"""Validation Settings Page.

This module provides validation settings page for DayZQt,
containing security and validation-related configuration options.
"""

from __future__ import annotations

import asyncio
from concurrent.futures import Future
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QCoreApplication, QObject, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFormLayout,
    QGroupBox,
    QMessageBox,
    QWidget,
)

from core.config.default_config import DefaultConfig
from core.i18n import _
from core.interfaces.infrastructure_interfaces import IAsyncRuntime
from core.types.ownership_status import OwnershipStatus
from core.utils.safe_logging import get_safe_logger

from ...common.base_settings_page import BaseSettingsPage
from ...common.dialog_factory import DialogFactory

logger = get_safe_logger(__name__)

# Fixed ID used by the toggle handlers to report the validator state.
_TEST_MOD_ID = "123456789"

# Config key constants for validation settings
VALIDATE_MOD_FORMAT_ENABLED = "validate_mod_format_enabled"
VALIDATE_MOD_OPERATIONS_ENABLED = "validate_mod_operations_enabled"
VERIFY_OWNERSHIP_ENABLED = "verify_ownership_enabled"
# Same casing as the Steam settings page: PreferencesController normalizes keys
# to upper case, so both pages resolve to the same stored entry.
USER_STEAM_ID = "USER_STEAM_ID"

if TYPE_CHECKING:
    from core.interfaces.infrastructure_interfaces import IPreferencesController


class _OwnershipSignals(QObject):
    """Marshals ownership verification results back to the GUI thread.

    ``Future.add_done_callback`` callbacks run on the AsyncRuntime thread,
    which has no Qt event loop; emitting a signal whose receiver lives on
    the GUI thread queues the delivery automatically.
    """

    message_ready = pyqtSignal(str, str, str)
    revert_requested = pyqtSignal()


class ValidationSettingsPage(BaseSettingsPage):
    """Validation Settings Page Widget.

    Provides configuration options for security and validation features:
    - Mod ID format validation (numeric ID checking)
    - DayZ ownership verification via Steam API
    - Mod operation validation (install/remove safety checks)

    The page integrates with the preferences controller for persistent storage
    and provides tooltips for user guidance.

    Attributes:
        preferences_controller: Controller for reading/writing configuration values.
        validate_mod_format_checkbox: Toggle for mod ID format validation.
        validate_mod_operations_checkbox: Toggle for mod operation safety checks.
        verify_ownership_checkbox: Toggle for DayZ ownership verification.

    """

    def __init__(
        self,
        preferences_controller: IPreferencesController,
        workshop_api_client: Any = None,
        steam_ownership_verifier: Any = None,
        async_runtime: IAsyncRuntime | None = None,
        parent: QWidget | None = None,
    ) -> None:
        """Initialize the ValidationSettingsPage."""
        self.preferences_controller = preferences_controller
        self._workshop_api_client = workshop_api_client
        self._steam_ownership_verifier = steam_ownership_verifier
        self._async_runtime = async_runtime
        self._signals_connected = False  # Prevent recursive signal handling
        super().__init__(parent)
        self._ownership_signals = _OwnershipSignals(self)
        self._ownership_signals.message_ready.connect(self._show_validation_message)
        self._ownership_signals.revert_requested.connect(
            lambda: self._revert_checkbox(self.verify_ownership_checkbox)
        )

    def _get_description(self) -> str:
        """Get the description for validation settings page."""
        return _(
            "Configure security and validation settings to ensure safe mod operations."
        )

    def _setup_specific_settings(self, form_layout: QFormLayout) -> None:
        """Set up specific validation settings."""
        # Mod Validation Group
        mod_validation_group = QGroupBox(_("Mod Validation"))
        mod_validation_layout = self.create_form_layout(mod_validation_group)

        # Mod ID Format Validation
        self.validate_mod_format_checkbox = QCheckBox(_("Validate Mod ID Format"))
        self.validate_mod_format_checkbox.setToolTip(
            _(
                "<b>Validate Mod ID Format</b><br><br>"
                "Automatically validates Steam Workshop mod ID format before operations.<br>"
                "Prevents invalid mod IDs from being processed.<br><br>"
                "<b>Validation rules:</b><br>"
                "• Must be 8-12 digits<br>"
                "• Must contain only numbers<br>"
                "• Warns for unusual lengths<br><br>"
                "<i>Recommended to keep enabled for security.</i>"
            )
        )
        mod_validation_layout.addRow(self.validate_mod_format_checkbox)

        # Mod Operation Validation
        self.validate_mod_operations_checkbox = QCheckBox(_("Validate Mod Operations"))
        self.validate_mod_operations_checkbox.setToolTip(
            _(
                "<b>Validate Mod Operations</b><br><br>"
                "Validates mod operations before execution.<br>"
                "Checks Steam status and prerequisites before mod operations.<br><br>"
                "<b>Validations:</b><br>"
                "• Steam client running check<br>"
                "• Workshop access verification<br>"
                "• Mod ID format check before install<br><br>"
                "<i>Prevents failed operations and improves reliability.</i>"
            )
        )
        mod_validation_layout.addRow(self.validate_mod_operations_checkbox)

        self.main_layout.addWidget(mod_validation_group)

        # Steam Validation Group
        steam_validation_group = QGroupBox(_("Steam Validation"))
        steam_validation_layout = self.create_form_layout(steam_validation_group)

        # DayZ Ownership Verification
        self.verify_ownership_checkbox = QCheckBox(_("Verify DayZ Ownership"))
        self.verify_ownership_checkbox.setToolTip(
            _(
                "<b>Verify DayZ Ownership</b><br><br>"
                "Automatically verifies that the user owns DayZ before operations.<br>"
                "Uses Steam Web API to validate game ownership.<br><br>"
                "<b>Benefits:</b><br>"
                "• Prevents unauthorized access attempts<br>"
                "• Ensures legitimate game ownership<br>"
                "• Reduces support issues<br><br>"
                "<i>Required for secure mod operations.</i>"
            )
        )
        steam_validation_layout.addRow(self.verify_ownership_checkbox)

        self.main_layout.addWidget(steam_validation_group)

        self.main_layout.addStretch()

        # Connect signals after UI is fully set up
        self._connect_signals()

    def _connect_signals(self) -> None:
        """Connect signals to their respective callback methods."""
        if self._signals_connected:
            return
        self._signals_connected = True

        # Connect validation checkboxes to callbacks
        self.validate_mod_format_checkbox.toggled.connect(
            self._on_validate_mod_format_toggled
        )
        self.validate_mod_operations_checkbox.toggled.connect(
            self._on_validate_mod_operations_toggled
        )
        self.verify_ownership_checkbox.toggled.connect(
            self._on_verify_ownership_toggled
        )

    def load_config(self, preferences_controller: IPreferencesController) -> None:
        """Load configuration values into UI controls.

        Args:
            preferences_controller: Controller for reading configuration values.

        """
        # Temporarily block signals to prevent callbacks during loading
        checkboxes = (
            self.validate_mod_format_checkbox,
            self.validate_mod_operations_checkbox,
            self.verify_ownership_checkbox,
        )
        for checkbox in checkboxes:
            checkbox.blockSignals(True)

        try:
            # Load validation settings
            self.validate_mod_format_checkbox.setChecked(
                preferences_controller.get(
                    VALIDATE_MOD_FORMAT_ENABLED,
                    DefaultConfig.VALIDATE_MOD_FORMAT_ENABLED,
                )
            )
            self.validate_mod_operations_checkbox.setChecked(
                preferences_controller.get(
                    VALIDATE_MOD_OPERATIONS_ENABLED,
                    DefaultConfig.VALIDATE_MOD_OPERATIONS_ENABLED,
                )
            )
            self.verify_ownership_checkbox.setChecked(
                preferences_controller.get(
                    VERIFY_OWNERSHIP_ENABLED, DefaultConfig.VERIFY_OWNERSHIP_ENABLED
                )
            )
        finally:
            # Re-enable signals
            for checkbox in checkboxes:
                checkbox.blockSignals(False)

    @staticmethod
    def _revert_checkbox(checkbox: QCheckBox) -> None:
        """Uncheck a validation option after its enable-time check failed.

        Signals are blocked so reverting does not re-enter the toggle
        handler; the user can re-enable the option once the underlying
        problem is fixed.

        Args:
            checkbox: The checkbox to uncheck.

        """
        checkbox.blockSignals(True)
        try:
            checkbox.setChecked(False)
        finally:
            checkbox.blockSignals(False)

    def _on_validate_mod_format_toggled(self, checked: bool) -> None:
        """Handle mod format validation checkbox toggle.

        Args:
            checked: Whether the checkbox is checked.

        """
        if not checked:
            return
        workshop_client = self._workshop_api_client
        if workshop_client is None:
            self._revert_checkbox(self.validate_mod_format_checkbox)
            self._show_message(
                _("Service not available"),
                _("Service Error"),
                "warning",
            )
            return
        is_valid, error_msg = workshop_client.validate_mod_id_format(_TEST_MOD_ID)
        if not is_valid:
            self._revert_checkbox(self.validate_mod_format_checkbox)
            self._show_validation_message(
                _("Validation Test Failed"),
                _(
                    "Mod format validation test failed: {}\n\n"
                    "Please check your configuration."
                ).format(error_msg),
                "critical",
            )

    def _on_validate_mod_operations_toggled(self, checked: bool) -> None:
        """Handle mod operations validation checkbox toggle.

        Args:
            checked: Whether the checkbox is checked.

        """
        if not checked:
            return
        workshop_client = self._workshop_api_client
        if workshop_client is None:
            self._revert_checkbox(self.validate_mod_operations_checkbox)
            self._show_message(
                _("Service not available"),
                _("Service Error"),
                "warning",
            )
            return
        is_valid, error_msg = workshop_client.validate_mod_id_format(_TEST_MOD_ID)
        if not is_valid:
            self._revert_checkbox(self.validate_mod_operations_checkbox)
            self._show_validation_message(
                _("Validation Test Failed"),
                _(
                    "Mod operations validation test failed: {}\n\n"
                    "Please check your configuration."
                ).format(error_msg),
                "critical",
            )

    def _on_verify_ownership_toggled(self, checked: bool) -> None:
        """Handle ownership verification checkbox toggle.

        Args:
            checked: Whether the checkbox is checked.

        """
        if not checked:
            return
        try:
            prefs = self.preferences_controller
            steam_id = prefs.get(USER_STEAM_ID, DefaultConfig.USER_STEAM_ID)

            if not steam_id:
                self._revert_checkbox(self.verify_ownership_checkbox)
                self._show_validation_message(
                    _("Steam ID Required"),
                    _("Please set your Steam ID in Steam settings first."),
                    "warning",
                )
                return

            ownership_verifier = self._steam_ownership_verifier
            if ownership_verifier is None:
                self._revert_checkbox(self.verify_ownership_checkbox)
                self._show_message(
                    _("Service not available"),
                    _("Service Error"),
                    "warning",
                )
                return

            runtime = self._async_runtime
            if runtime is None:
                logger.warning("AsyncRuntime unavailable, skipping ownership check")
                self._revert_checkbox(self.verify_ownership_checkbox)
                return
            request_id = runtime.submit_coroutine(
                ownership_verifier.verify_dayz_ownership(steam_id)
            )
        except (KeyError, RuntimeError) as e:
            logger.warning(f"Could not verify ownership: {e}")
            self._revert_checkbox(self.verify_ownership_checkbox)
            return
        request_id.add_done_callback(
            lambda fut: self._on_ownership_result(fut, steam_id)
        )

    def _on_ownership_result(self, future: Future[Any], steam_id: str) -> None:
        """Handle the ownership verification result (Qt thread)."""
        try:
            if future.cancelled():
                return
            exc = future.exception()
            if exc is not None:
                raise exc
            status = future.result()
        except (
            asyncio.CancelledError,
            RuntimeError,
            OSError,
            ValueError,
            KeyError,
        ) as e:
            logger.warning(f"Could not verify ownership: {e}")
            self._ownership_signals.revert_requested.emit()
            self._deliver_message(
                _("Ownership Verification Unavailable"),
                _(
                    "Ownership could not be checked right now.\n\n"
                    "Please verify your Steam API configuration."
                ),
                "warning",
            )
            return

        if status is OwnershipStatus.NOT_OWNED:
            self._ownership_signals.revert_requested.emit()
            self._deliver_message(
                _("Ownership Verification Failed"),
                _(
                    "DayZ ownership NOT found for Steam ID: {}...\n\n"
                    "Please ensure you own DayZ on Steam."
                ).format(steam_id[:8]),
                "critical",
            )
        elif status is OwnershipStatus.UNVERIFIABLE:
            self._ownership_signals.revert_requested.emit()
            self._deliver_message(
                _("Ownership Verification Unavailable"),
                _(
                    "DayZ ownership could not be verified.\n\n"
                    "A Steam Web API key is required: set it in "
                    "Settings -> Steam."
                ),
                "warning",
            )

    def _deliver_message(self, title: str, message: str, message_type: str) -> None:
        """Show a validation message, marshalling to the GUI thread if needed."""
        app: QCoreApplication | None = QApplication.instance()
        if app is None or QThread.currentThread() == app.thread():
            self._show_validation_message(title, message, message_type)
        else:
            self._ownership_signals.message_ready.emit(title, message, message_type)

    def _show_validation_message(
        self, title: str, message: str, message_type: str
    ) -> None:
        """Show a validation status message to the user.

        Args:
            title: The title of the message box.
            message: The message text to display.
            message_type: The type of message ('warning', 'error'/'critical',
                or 'information').

        """
        self._show_message(title, message, message_type)

    def _show_message(self, title: str, message: str, message_type: str) -> None:
        """Show a message box with the specified title and message.

        Args:
            title: The title of the message box.
            message: The message text to display.
            message_type: The type of message ('warning', 'error'/'critical',
                or 'information').

        """
        icon = QMessageBox.Icon.Information
        if message_type == "warning":
            icon = QMessageBox.Icon.Warning
        elif message_type in ("error", "critical"):
            icon = QMessageBox.Icon.Critical

        if icon == QMessageBox.Icon.Warning:
            DialogFactory.warning(
                self,
                None,
                self.preferences_controller,
                title,
                message,
            )
        elif icon == QMessageBox.Icon.Critical:
            DialogFactory.critical(
                self,
                None,
                self.preferences_controller,
                title,
                message,
            )
        else:
            DialogFactory.information(
                self,
                None,
                self.preferences_controller,
                title,
                message,
            )

    def save_config(self, preferences_controller: IPreferencesController) -> None:
        """Save configuration values from UI controls.

        Args:
            preferences_controller: Controller for writing configuration values.

        """
        # Save validation settings
        preferences_controller.set(
            VALIDATE_MOD_FORMAT_ENABLED, self.validate_mod_format_checkbox.isChecked()
        )
        preferences_controller.set(
            VALIDATE_MOD_OPERATIONS_ENABLED,
            self.validate_mod_operations_checkbox.isChecked(),
        )
        preferences_controller.set(
            VERIFY_OWNERSHIP_ENABLED, self.verify_ownership_checkbox.isChecked()
        )

    def reset_to_defaults(self, preferences_controller: IPreferencesController) -> None:
        """Reset all settings to their default values.

        Args:
            preferences_controller: Controller for writing configuration values.

        """
        # Validation defaults come from DefaultConfig so the page never
        # contradicts the runtime values. Signals stay blocked so resetting
        # does not fire the per-option callbacks.
        checkboxes = (
            self.validate_mod_format_checkbox,
            self.validate_mod_operations_checkbox,
            self.verify_ownership_checkbox,
        )
        for checkbox in checkboxes:
            checkbox.blockSignals(True)

        try:
            self.validate_mod_format_checkbox.setChecked(
                DefaultConfig.VALIDATE_MOD_FORMAT_ENABLED
            )
            self.validate_mod_operations_checkbox.setChecked(
                DefaultConfig.VALIDATE_MOD_OPERATIONS_ENABLED
            )
            self.verify_ownership_checkbox.setChecked(
                DefaultConfig.VERIFY_OWNERSHIP_ENABLED
            )
        finally:
            for checkbox in checkboxes:
                checkbox.blockSignals(False)
