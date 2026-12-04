"""API Settings Page.

This module provides the API settings page for DayZQt,
containing configuration for external service API keys.
"""

from typing import TYPE_CHECKING

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QCheckBox, QFormLayout, QGroupBox, QLabel, QWidget

from core.config.default_config import DefaultConfig
from core.i18n import _
from core.services.servers.battlemetrics_api_client import BattleMetricsAPIClientAsync
from gui.common.password_line_edit import PasswordLineEdit

from ...common.base_settings_page import BaseSettingsPage

if TYPE_CHECKING:
    from core.interfaces.infrastructure_interfaces import IPreferencesController


class ApiSettingsPage(BaseSettingsPage):
    """API Settings Page Widget.

    Provides configuration options for external service API keys:
    - Steam API key for workshop content, community features, and ownership verification
      (the default server source).
    - DZSA API enable toggle (disabled by default; no key required) that
      gates DayZSALauncher as an alternative server-list and mod-list source.
    - BattleMetrics API enable toggle (disabled by default) plus API key for
      advanced server monitoring and player tracking
      (requires a paid BattleMetrics API subscription).

    API keys are stored securely using PasswordLineEdit widgets that mask input.
    The page integrates with the preferences controller for persistent storage
    and provides tooltips for user guidance.

    Attributes:
        preferences_controller: Controller for reading/writing configuration values.
        dzsa_api_enabled_checkbox: Master toggle for DZSA API usage.
        battlemetrics_api_enabled_checkbox: Master toggle for BattleMetrics API usage.
        battlemetrics_api_key_edit: Password field for BattleMetrics API key.
        steam_api_key_edit: Password field for Steam Web API key.

    """

    dzsa_api_enabled_checkbox: "QCheckBox"
    battlemetrics_api_enabled_checkbox: "QCheckBox"
    battlemetrics_api_key_edit: "PasswordLineEdit"
    steam_api_key_edit: "PasswordLineEdit"

    # Emitted when the DZSA API master switch is toggled, so other settings
    # pages (e.g. the server-source combo) can react in real time.
    dzsa_api_enabled_changed = pyqtSignal(bool)
    # Emitted when the BattleMetrics API master switch is toggled, so other
    # settings pages (e.g. the server-source combo) can react in real time.
    battlemetrics_api_enabled_changed = pyqtSignal(bool)

    def __init__(
        self,
        preferences_controller: "IPreferencesController",
        parent: QWidget | None = None,
    ) -> None:
        """Initialize the ApiSettingsPage."""
        self.preferences_controller = preferences_controller
        self._loaded_battlemetrics_api_key = ""
        self._loaded_steam_api_key = ""
        super().__init__(parent)

    def _get_description(self) -> str:
        """Get the description for API settings page."""
        return _("Configure API keys for external services.")

    def _setup_specific_settings(self, form_layout: QFormLayout) -> None:
        """Set up specific API settings."""
        # Steam API Key section (default server source)
        steam_group = QGroupBox(_("Steam API Key"))
        steam_layout = self.create_form_layout(steam_group)

        self.steam_api_key_edit = PasswordLineEdit()
        self.steam_api_key_edit.setToolTip(
            _(
                "<b>Steam API Key</b><br><br>"
                "Allows the launcher to access Steam's public web API.<br>"
                "This is used to fetch mod details from the Steam Workshop.<br><br>"
                "<b>Why use it?</b><br>"
                "• Retrieves up-to-date mod names, authors, and update times.<br>"
                "• Helps identify outdated or removed mods.<br>"
                "• Anonymous access is heavily rate-limited and may fail.<br><br>"
                "<b>How to get a key:</b><br>"
                "1. Go to the Steam API key page: <a href='https://steamcommunity.com/dev/apikey'>steamcommunity.com/dev/apikey</a>.<br>"
                "2. Enter a domain name (you can use 'localhost').<br>"
                "3. Agree to the terms and register.<br><br>"
                "<i>Highly recommended for reliable mod information.</i>"
            )
        )
        steam_layout.addRow(_("API Key:"), self.steam_api_key_edit)
        self.main_layout.addWidget(steam_group)

        # DZSA API section (no key required)
        dzsa_group = QGroupBox(_("DZSA API"))
        dzsa_layout = self.create_form_layout(dzsa_group)

        self.dzsa_api_enabled_checkbox = QCheckBox(_("Enable DZSA API"))
        self.dzsa_api_enabled_checkbox.setToolTip(
            _(
                "<b>Enable DZSA API</b><br><br>"
                "Master switch for every DayZSALauncher (dayzsalauncher.com) API usage:<br>"
                "\u2022 DZSA as the server-list source.<br>"
                "\u2022 DZSA as the primary mod-list source.<br><br>"
                "<b>Recommended alternative:</b> the default server source is the<br>"
                "free, documented Steam API. DZSA is the recommended alternative:<br>"
                "it is free, needs no API key, and has no usage constraints.<br>"
                "The trade-off is that the DZSA API is unofficial \u2014 closed and<br>"
                "poorly documented \u2014 so it may change or break without notice.<br><br>"
                "It is <b>disabled</b> by default; enable it only if you prefer<br>"
                "DZSA over the Steam source."
            )
        )
        self.dzsa_api_enabled_checkbox.toggled.connect(
            self._on_dzsa_api_enabled_toggled
        )
        dzsa_layout.addRow(self.dzsa_api_enabled_checkbox)

        dzsa_note = QLabel(
            _(
                "Free, keyless alternative to the Steam API, but unofficial "
                "and poorly documented. Disabled by default; enable it only "
                "if you prefer DZSA."
            )
        )
        dzsa_note.setWordWrap(True)
        dzsa_note.setProperty("class", "caption")
        dzsa_layout.addRow(dzsa_note)
        self.main_layout.addWidget(dzsa_group)

        # BattleMetrics API Key section
        bm_group = QGroupBox(_("BattleMetrics API"))
        bm_layout = self.create_form_layout(bm_group)

        self.battlemetrics_api_enabled_checkbox = QCheckBox(
            _("Enable BattleMetrics API (requires paid subscription)")
        )
        self.battlemetrics_api_enabled_checkbox.setToolTip(
            _(
                "<b>Enable BattleMetrics API</b><br><br>"
                "Master switch for every BattleMetrics API usage:<br>"
                "\u2022 BattleMetrics as the server-list source.<br>"
                "\u2022 A2S mod-list fallback via BattleMetrics.<br>"
                "\u2022 IP \u2192 BattleMetrics ID resolution for server page links.<br><br>"
                "<b>\u26a0 Paid subscription required:</b><br>"
                "The BattleMetrics API now requires a paid subscription and is<br>"
                "unusable without one (keys are rejected with HTTP 403).<br>"
                "Leave this <b>disabled</b> unless you have an active subscription<br>"
                "and an API key configured below. When disabled, DayZQt uses the<br>"
                "free DZSA and Steam sources instead."
            )
        )
        bm_layout.addRow(self.battlemetrics_api_enabled_checkbox)

        self.battlemetrics_api_key_edit = PasswordLineEdit()
        self.battlemetrics_api_key_edit.setToolTip(
            _(
                "<b>BattleMetrics API Key</b><br><br>"
                "Provides access to the BattleMetrics API for fetching server data.<br>"
                "This is required if you set BattleMetrics as your server list source.<br><br>"
                "<b>\u26a0 Paid subscription required:</b><br>"
                "BattleMetrics now requires a paid subscription to use its API.<br>"
                "Keys without an active subscription are rejected (HTTP 403).<br>"
                "Without a subscription, DayZQt automatically falls back to the<br>"
                "free DZSA and Steam sources.<br><br>"
                "<b>How to get a key (subscribers):</b><br>"
                "1. Create an account on <a href='https://www.battlemetrics.com'>battlemetrics.com</a> and subscribe to an API plan.<br>"
                "2. Go to your personal access tokens page: <a href='https://www.battlemetrics.com/developers'>battlemetrics.com/developers</a>.<br>"
                "3. Generate a new token.<br><br>"
                "<i>This key is optional: DZSA is used as the primary source.</i>"
            )
        )
        bm_layout.addRow(_("API Key:"), self.battlemetrics_api_key_edit)

        # The key field is only usable when the master switch is enabled.
        self.battlemetrics_api_enabled_checkbox.toggled.connect(
            self._on_battlemetrics_api_enabled_toggled
        )
        self.battlemetrics_api_key_edit.setEnabled(
            self.battlemetrics_api_enabled_checkbox.isChecked()
        )

        bm_note = QLabel(
            _(
                "\u26a0 The BattleMetrics API now requires a paid subscription. "
                "Without one, this key is rejected and DayZQt automatically "
                "uses the free DZSA and Steam sources instead."
            )
        )
        bm_note.setWordWrap(True)
        bm_note.setProperty("class", "caption")
        bm_layout.addRow(bm_note)
        self.main_layout.addWidget(bm_group)

        self.main_layout.addStretch()

    def _on_dzsa_api_enabled_toggled(self, enabled: bool) -> None:
        """Notify other pages when the DZSA master switch is toggled."""
        self.dzsa_api_enabled_changed.emit(enabled)

    def _on_battlemetrics_api_enabled_toggled(self, enabled: bool) -> None:
        """Grey out the API key field and notify other pages when toggled."""
        self.battlemetrics_api_key_edit.setEnabled(enabled)
        self.battlemetrics_api_enabled_changed.emit(enabled)

    def load_config(self, preferences_controller: "IPreferencesController") -> None:
        """Load configuration values into the UI controls.

        Args:
            preferences_controller: Controller for reading configuration values.

        """
        self.battlemetrics_api_enabled_checkbox.setChecked(
            preferences_controller.get(
                "BATTLEMETRICS_API_ENABLED", DefaultConfig.BATTLEMETRICS_API_ENABLED
            )
        )
        self.dzsa_api_enabled_checkbox.setChecked(
            preferences_controller.get(
                "DZSA_API_ENABLED", DefaultConfig.DZSA_API_ENABLED
            )
        )
        self.battlemetrics_api_key_edit.setEnabled(
            self.battlemetrics_api_enabled_checkbox.isChecked()
        )
        battlemetrics_key = (
            preferences_controller.get(
                "BATTLEMETRICS_API_KEY", DefaultConfig.BATTLEMETRICS_API_KEY
            )
            or ""
        )
        self.battlemetrics_api_key_edit.setText(battlemetrics_key)
        self._loaded_battlemetrics_api_key = battlemetrics_key
        steam_key = (
            preferences_controller.get("STEAM_API_KEY", DefaultConfig.STEAM_API_KEY)
            or ""
        )
        self.steam_api_key_edit.setText(steam_key)
        self._loaded_steam_api_key = steam_key

    def validate_inputs(self) -> list[str]:
        """Validate user inputs and return list of error messages.

        Returns:
            List of error messages (empty if no errors).

        """
        errors = []

        bm_key = self.battlemetrics_api_key_edit.text().strip()
        steam_key = self.steam_api_key_edit.text().strip()

        # Validate BattleMetrics API key format (if provided)
        if bm_key and not self._is_valid_api_key(bm_key):
            errors.append(
                _("BattleMetrics API key format is invalid (should be alphanumeric)")
            )

        # Validate Steam API key format (if provided)
        if steam_key and not self._is_valid_api_key(steam_key):
            errors.append(_("Steam API key format is invalid (should be alphanumeric)"))

        return errors

    def reset_to_defaults(
        self, preferences_controller: "IPreferencesController"
    ) -> None:
        """Reset the UI controls to their default values.

        Does not persist: values are written when the user saves the
        settings window, so ``preferences_controller`` is unused here.

        Args:
            preferences_controller: Controller for writing configuration
                values (unused: reset is UI-only).

        """
        _ = preferences_controller

        self.battlemetrics_api_enabled_checkbox.setChecked(
            DefaultConfig.BATTLEMETRICS_API_ENABLED
        )
        self.dzsa_api_enabled_checkbox.setChecked(DefaultConfig.DZSA_API_ENABLED)
        self.battlemetrics_api_key_edit.clear()
        self.steam_api_key_edit.clear()

    def save_config(self, preferences_controller: "IPreferencesController") -> None:
        """Save configuration values from the UI controls.

        Args:
            preferences_controller: Controller for writing configuration values.

        """
        preferences_controller.set(
            "BATTLEMETRICS_API_ENABLED",
            self.battlemetrics_api_enabled_checkbox.isChecked(),
        )
        preferences_controller.set(
            "DZSA_API_ENABLED",
            self.dzsa_api_enabled_checkbox.isChecked(),
        )
        # Only persist keys that are set or were actually modified: an
        # untouched empty field must not clear a stored secret whose secure
        # read may have failed (the field then shows empty for both cases).
        bm_raw = self.battlemetrics_api_key_edit.text()
        bm_key = bm_raw.strip()
        if bm_key:
            preferences_controller.set("BATTLEMETRICS_API_KEY", bm_key)
        elif bm_raw != self._loaded_battlemetrics_api_key:
            preferences_controller.set("BATTLEMETRICS_API_KEY", "")

        steam_raw = self.steam_api_key_edit.text()
        steam_key = steam_raw.strip()
        if steam_key:
            preferences_controller.set("STEAM_API_KEY", steam_key)
        elif steam_raw != self._loaded_steam_api_key:
            preferences_controller.set("STEAM_API_KEY", "")

    @staticmethod
    def _is_valid_api_key(api_key: str) -> bool:
        """Validate API key format (basic alphanumeric check).

        Args:
            api_key: The API key string to validate.

        Returns:
            True if the API key is valid, False otherwise.

        """
        if not api_key:
            return True  # Empty keys are allowed
        # Reuse the client's character set so both layers stay aligned.
        return BattleMetricsAPIClientAsync.is_valid_api_key_chars(api_key)
