"""Cache Settings Page.

This module provides cache settings page for DayZQt,
containing configuration for all caching-related features.
"""

import contextlib
from typing import TYPE_CHECKING, Any

from PyQt6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QWidget,
)

from core.config.app_config import AppConfig
from core.config.default_config import DefaultConfig
from core.i18n import _
from core.utils.preference_values import pref_int
from core.utils.safe_logging import get_safe_logger

from ...common.base_settings_page import BaseSettingsPage

logger = get_safe_logger(__name__)

if TYPE_CHECKING:
    from core.interfaces.infrastructure_interfaces import IPreferencesController


class CacheSettingsPage(BaseSettingsPage):
    """Cache Settings Page Widget.

    Provides configuration options for cache-related settings:
    - Server cache enable/disable with TTL configuration.
    - Server info caching (player lists, mod lists).
    - Auto-refresh settings for server data.

    The page integrates with the preferences controller for persistent storage
    and provides tooltips for user guidance.

    Attributes:
        preferences_controller: Controller for reading/writing configuration values.
        server_cache_group: Group box for server cache settings.
        server_cache_checkbox: Toggle for server cache enable/disable.
        server_cache_ttl_spin: Spin box for server cache TTL in minutes.
        server_info_cache_ttl_spin: Spin box for server info cache TTL in minutes.
        auto_refresh_checkbox: Toggle for auto-refresh of server data.
        refresh_interval_spinbox: Spin box for auto-refresh interval in seconds.

    """

    server_cache_group: QGroupBox
    server_cache_checkbox: QCheckBox
    server_cache_ttl_spin: QSpinBox
    server_info_cache_ttl_spin: QSpinBox
    auto_refresh_checkbox: QCheckBox
    refresh_interval_spinbox: QSpinBox

    def __init__(
        self,
        preferences_controller: "IPreferencesController",
        servers_cache_service: Any = None,
        parent: QWidget | None = None,
    ) -> None:
        """Initialize the CacheSettingsPage."""
        self.preferences_controller = preferences_controller
        self._servers_cache_service = servers_cache_service
        super().__init__(parent)

    def _get_description(self) -> str:
        """Get the description for cache settings page."""
        return _(
            "Configure caching settings to optimize performance and data freshness."
        )

    def _setup_specific_settings(self, form_layout: QFormLayout) -> None:
        """Set up specific cache settings."""
        # Server Cache Group
        self.server_cache_group = QGroupBox(_("Server Cache"))
        server_cache_layout = self.create_form_layout(self.server_cache_group)

        self.server_cache_checkbox = QCheckBox(_("Enable Server Cache"))
        self.server_cache_checkbox.setToolTip(
            _(
                "<b>Enable Server Cache</b><br><br>"
                "Stores server list locally to speed up application startup.<br>"
                "When disabled, launcher will fetch a fresh server list every time it starts.<br><br>"
                "<i>Recommended to keep enabled for a faster startup experience.</i>"
            )
        )
        server_cache_layout.addRow(self.server_cache_checkbox)

        self.server_cache_ttl_spin = self.create_spinbox()
        self.server_cache_ttl_spin.setRange(5, 1440)  # 5 minutes to 24 hours
        self.server_cache_ttl_spin.setSuffix("m")
        self.server_cache_ttl_spin.setValue(
            DefaultConfig.SERVER_CACHE_TTL // 60  # Convert seconds to minutes
        )
        self.server_cache_ttl_spin.setToolTip(
            _(
                "<b>Server Cache TTL</b><br><br>"
                "How long to keep cached server data.<br>"
                "Longer values provide better performance but may show outdated server information.<br><br>"
                "<i>Default: 60 minutes (1 hour).</i>"
            )
        )
        server_cache_layout.addRow(_("Cache TTL:"), self.server_cache_ttl_spin)

        # Server Info Cache Group
        server_info_cache_group = QGroupBox(_("Server Info Cache"))
        server_info_cache_layout = self.create_form_layout(server_info_cache_group)

        self.server_info_cache_ttl_spin = self.create_spinbox()
        self.server_info_cache_ttl_spin.setRange(5, 300)  # 5 seconds to 5 minutes
        self.server_info_cache_ttl_spin.setSuffix("s")
        self.server_info_cache_ttl_spin.setToolTip(
            _(
                "<b>Server Info Cache TTL</b><br><br>"
                "How long to keep dynamic server information (Ping, Players, Time) in memory before refreshing.<br>"
                "This prevents spamming server with requests when clicking on it repeatedly.<br><br>"
                "<i>Default: 60 seconds. Lower values mean fresher data but more network traffic.</i>"
            )
        )
        server_info_cache_layout.addRow(
            _("Server Info TTL:"), self.server_info_cache_ttl_spin
        )

        # Auto-Refresh Group
        auto_refresh_group = QGroupBox(_("Auto-Refresh"))
        auto_refresh_layout = self.create_form_layout(auto_refresh_group)

        self.auto_refresh_checkbox = QCheckBox(_("Enable Auto-Refresh"))
        self.auto_refresh_checkbox.setToolTip(
            _(
                "<b>Enable Auto-Refresh</b><br><br>"
                "Automatically refreshes server list while application is running.<br>"
                "This keeps player counts and server statuses up-to-date without manual refreshing.<br><br>"
                "<i>Helpful for monitoring servers over a session.</i>"
            )
        )
        auto_refresh_layout.addRow(self.auto_refresh_checkbox)

        self.refresh_interval_spinbox = self.create_spinbox()
        self.refresh_interval_spinbox.setRange(1, 60)
        self.refresh_interval_spinbox.setSuffix("m")
        self.refresh_interval_spinbox.setToolTip(
            _(
                "<b>Refresh Interval</b><br><br>"
                "How often the server list should be automatically refreshed (in minutes).<br><br>"
                "<i>A shorter interval provides more current data but increases network and API usage.</i>"
            )
        )
        auto_refresh_layout.addRow(
            _("Refresh Interval:"), self.refresh_interval_spinbox
        )

        cache_size_group = QGroupBox(_("Cache Size"))
        cache_size_layout = self.create_form_layout(cache_size_group)

        self.cache_size_label = QLabel(_("Unknown"))
        self.cache_size_label.setToolTip(
            _(
                "<b>Cache Size</b><br><br>"
                "Approximate size of the whole application cache directory "
                "on disk, including the server cache and other cached data."
            )
        )
        cache_size_layout.addRow(_("Current Size:"), self.cache_size_label)

        self.refresh_cache_size_button = QPushButton(_("Refresh Size"))
        self.refresh_cache_size_button.setToolTip(
            _(
                "<b>Refresh Size</b><br><br>"
                "Recompute the current cache size from the cache directory."
            )
        )
        self.refresh_cache_size_button.clicked.connect(self._refresh_cache_size)
        cache_size_layout.addRow(self.refresh_cache_size_button)

        self.clear_cache_button = QPushButton(_("Clear Cache"))
        self.clear_cache_button.setToolTip(
            _(
                "<b>Clear Cache</b><br><br>"
                "Delete all cached server data. The next launch will rebuild the cache."
            )
        )
        self.clear_cache_button.clicked.connect(self.clear_cache)
        cache_size_layout.addRow(self.clear_cache_button)

        self.main_layout.addWidget(self.server_cache_group)
        self.main_layout.addWidget(server_info_cache_group)
        self.main_layout.addWidget(auto_refresh_group)
        self.main_layout.addWidget(cache_size_group)
        self.main_layout.addStretch()

    def load_config(self, preferences_controller: "IPreferencesController") -> None:
        """Load configuration values into the UI controls.

        Args:
            preferences_controller: Controller for reading configuration values.

        """
        cache_available = self._servers_cache_service is not None
        self.clear_cache_button.setEnabled(cache_available)
        if not cache_available:
            self.clear_cache_button.setToolTip(
                _("The server cache service is not available.")
            )
        # Server cache settings
        self.server_cache_checkbox.setChecked(
            preferences_controller.get(
                "SERVER_CACHE_ENABLED", DefaultConfig.SERVER_CACHE_ENABLED
            )
        )
        self.server_cache_ttl_spin.setValue(
            pref_int(
                preferences_controller,
                "SERVER_CACHE_TTL",
                DefaultConfig.SERVER_CACHE_TTL,
            )
            // 60
        )

        # Server info cache settings
        self.server_info_cache_ttl_spin.setValue(
            pref_int(
                preferences_controller,
                "SERVER_INFO_CACHE_TTL",
                DefaultConfig.SERVER_INFO_CACHE_TTL,
            )
        )

        # Auto-refresh settings
        self.auto_refresh_checkbox.setChecked(
            preferences_controller.get(
                "AUTO_REFRESH_ENABLED", DefaultConfig.AUTO_REFRESH_ENABLED
            )
        )
        self.refresh_interval_spinbox.setValue(
            pref_int(
                preferences_controller,
                "AUTO_REFRESH_INTERVAL",
                DefaultConfig.AUTO_REFRESH_INTERVAL,
            )
            // 60
        )

        self._refresh_cache_size()

    def save_config(self, preferences_controller: "IPreferencesController") -> None:
        """Save configuration values from the UI controls.

        Args:
            preferences_controller: Controller for writing configuration values.

        """
        # Get previous state to detect changes
        previous_cache_enabled = preferences_controller.get(
            "SERVER_CACHE_ENABLED", DefaultConfig.SERVER_CACHE_ENABLED
        )
        current_cache_enabled = self.server_cache_checkbox.isChecked()

        # Server cache settings
        preferences_controller.set("SERVER_CACHE_ENABLED", current_cache_enabled)
        preferences_controller.set(
            "SERVER_CACHE_TTL", self.server_cache_ttl_spin.value() * 60
        )

        # If server cache was disabled, clear all server cache files
        if previous_cache_enabled and not current_cache_enabled:
            self._clear_all_server_caches()

        # Server info cache settings
        preferences_controller.set(
            "SERVER_INFO_CACHE_TTL", self.server_info_cache_ttl_spin.value()
        )

        # Auto-refresh settings
        preferences_controller.set(
            "AUTO_REFRESH_ENABLED", self.auto_refresh_checkbox.isChecked()
        )
        preferences_controller.set(
            "AUTO_REFRESH_INTERVAL", self.refresh_interval_spinbox.value() * 60
        )

    def _clear_all_server_caches(self) -> None:
        """Clear all server cache files when server cache is disabled."""
        cache_service = self._servers_cache_service
        if cache_service is None:
            return
        # Don't fail settings save if cache clearing fails due to service unavailability
        with contextlib.suppress(ImportError, AttributeError, RuntimeError):
            cache_service.clear_cache()

    def reset_to_defaults(
        self, preferences_controller: "IPreferencesController"
    ) -> None:
        """Reset all settings to their default values.

        Args:
            preferences_controller: Controller for writing configuration values.

        """
        # Server cache defaults
        self.server_cache_checkbox.setChecked(DefaultConfig.SERVER_CACHE_ENABLED)
        self.server_cache_ttl_spin.setValue(DefaultConfig.SERVER_CACHE_TTL // 60)

        # Server info cache defaults
        self.server_info_cache_ttl_spin.setValue(DefaultConfig.SERVER_INFO_CACHE_TTL)

        # Auto-refresh defaults
        self.auto_refresh_checkbox.setChecked(DefaultConfig.AUTO_REFRESH_ENABLED)
        self.refresh_interval_spinbox.setValue(
            DefaultConfig.AUTO_REFRESH_INTERVAL // 60
        )

    def update_cache_size(self, size_bytes: int) -> None:
        """Update the displayed cache size.

        Args:
            size_bytes: Cache size in bytes.

        """
        if size_bytes <= 1024 * 1024:
            size_text = f"{size_bytes / 1024:.1f} KB"
        elif size_bytes <= 1024 * 1024 * 1024:
            size_text = f"{size_bytes / (1024 * 1024):.1f} MB"
        else:
            size_text = f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"
        self.cache_size_label.setText(size_text)

    def clear_cache(self) -> None:
        """Clear the server cache after user confirmation."""
        from gui.common.dialog_factory import DialogFactory

        cache_service = self._servers_cache_service
        if cache_service is None:
            return
        reply = DialogFactory.question(
            self,
            None,
            self.preferences_controller,
            _("Clear Cache"),
            _(
                "Delete all cached server data?\n"
                "The next server list load will rebuild the cache from scratch."
            ),
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            cache_service.clear_cache()
        except (ImportError, AttributeError, RuntimeError, OSError) as e:
            logger.error("Failed to clear cache: %s", e)
            DialogFactory.critical(
                self,
                None,
                self.preferences_controller,
                _("Clear Cache Failed"),
                _("The cache could not be cleared. Please try again."),
            )
        else:
            # Re-measure instead of assuming 0 KB: the cache directory may
            # still hold files unrelated to the server cache.
            self._refresh_cache_size()

    def _refresh_cache_size(self) -> None:
        """Recompute and display the current cache size."""
        try:
            cache_dir = AppConfig.get_user_cache_dir()
            if not cache_dir.exists():
                self.update_cache_size(0)
                return

            total_size = 0
            for path in cache_dir.rglob("*"):
                if path.is_file():
                    total_size += path.stat().st_size
            self.update_cache_size(total_size)
        except OSError as e:
            logger.warning("Could not compute cache size: %s", e)
            self.cache_size_label.setText(_("Error"))
