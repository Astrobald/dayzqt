"""Geolocation Settings Page.

This module provides the geolocation settings page for DayZQt,
containing configuration for location and distance-related features.
"""

from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt
from PyQt6.QtCore import pyqtSlot as Slot
from PyQt6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QWidget,
)

from core.config.default_config import DefaultConfig
from core.i18n import _
from core.utils.safe_logging import get_safe_logger

from ...common.base_settings_page import BaseSettingsPage

# Config key constants for geolocation settings
USER_LATITUDE = "USER_LATITUDE"
USER_LONGITUDE = "USER_LONGITUDE"
USE_ONLINE_GEOLOCATION = "USE_ONLINE_GEOLOCATION"
USE_ENHANCED_GEOLOCATION = "USE_ENHANCED_GEOLOCATION"
SERVER_SOURCE = "SERVER_SOURCE"

if TYPE_CHECKING:
    from PyQt6.QtWidgets import QLineEdit

    from core.interfaces.geolocation_interfaces import IGeolocationService
    from core.interfaces.infrastructure_interfaces import IPreferencesController
logger = get_safe_logger(__name__)


class GeolocationSettingsPage(BaseSettingsPage):
    """Geolocation Settings Page Widget.

    Provides configuration options for geolocation-related settings:
    - User location (latitude/longitude) for distance calculation to servers.
    - Online geolocation service configuration (MaxMind GeoIP).
    - Enhanced geolocation features for server proximity display.
    - GeoIP database download and management.

    The database itself is downloaded automatically at startup when
    missing; this page only exposes the related toggles.

    Attributes:
        preferences_controller: Controller for reading/writing configuration values.
        latitude_edit: Line edit for user latitude coordinate.
        longitude_edit: Line edit for user longitude coordinate.
        use_online_geo_checkbox: Toggle for online GeoIP service.
        use_enhanced_geo_checkbox: Toggle for enhanced geolocation data.

    """

    user_latitude_edit: "QLineEdit"
    user_longitude_edit: "QLineEdit"
    use_online_geo_checkbox: "QCheckBox"
    use_enhanced_geo_checkbox: "QCheckBox"
    use_offline_geolocation_cache_checkbox: "QCheckBox"
    ipapi_notice: "QLabel"
    dbip_notice: "QLabel"

    def __init__(
        self,
        preferences_controller: "IPreferencesController",
        parent: QWidget | None = None,
        geolocation_service: "IGeolocationService | None" = None,
    ) -> None:
        """Initialize the GeolocationSettingsPage.

        Args:
            preferences_controller: Controller for reading/writing configuration values.
            parent: Optional parent widget.
            geolocation_service: Optional geolocation service used for
                lookup backend selection and cache management.

        """
        self.preferences_controller = preferences_controller
        self._geolocation_service = geolocation_service
        super().__init__(parent)

    def _get_description(self) -> str:
        """Get the description for geolocation settings page."""
        return _(
            "Configure geolocation settings to enhance server browsing experience.\n"
            "Enable location-based features and customize distance calculations."
        )

    def _setup_specific_settings(self, form_layout: QFormLayout) -> None:
        """Set up specific geolocation settings."""
        # User Location Group
        user_location_group = QGroupBox(_("Your Location"))
        user_location_layout = self.create_form_layout(user_location_group)

        # User GPS coordinates for distance calculation
        self.user_latitude_edit = self.create_lineedit()
        self.user_latitude_edit.setPlaceholderText(_("e.g., 48.8566"))
        self.user_latitude_edit.setToolTip(
            _(
                "<b>Your Latitude</b><br><br>"
                "Your geographic latitude in decimal degrees.<br>"
                "This is used to calculate and display the distance to each game server.<br><br>"
                "<b>How to find it:</b><br>"
                "You can use an online service like <a href='https://www.latlong.net/'>latlong.net</a>.<br><br>"
                "<i>Example: 48.8566 (for Paris)</i>"
            )
        )
        user_location_layout.addRow(_("Your Latitude:"), self.user_latitude_edit)

        self.user_longitude_edit = self.create_lineedit()
        self.user_longitude_edit.setPlaceholderText(_("e.g., 2.3522"))
        self.user_longitude_edit.setToolTip(
            _(
                "<b>Your Longitude</b><br><br>"
                "Your geographic longitude in decimal degrees.<br>"
                "This is used to calculate and display the distance to each game server.<br><br>"
                "<b>How to find it:</b><br>"
                "You can use an online service like <a href='https://www.latlong.net/'>latlong.net</a>.<br><br>"
                "<i>Example: 2.3522 (for Paris)</i>"
            )
        )
        user_location_layout.addRow(_("Your Longitude:"), self.user_longitude_edit)

        # Add validation on text change
        self.user_latitude_edit.textChanged.connect(self._on_coordinates_changed)
        self.user_longitude_edit.textChanged.connect(self._on_coordinates_changed)

        # GeoIP API Group
        geoip_group = QGroupBox(_("GeoIP Services"))
        geoip_layout = self.create_form_layout(geoip_group)

        # Online Geolocation (ip-api.com)
        self.use_online_geo_checkbox = QCheckBox(
            _("Use Online Geolocation (ip-api.com)")
        )
        self.use_online_geo_checkbox.setChecked(False)
        self.use_online_geo_checkbox.setToolTip(
            _(
                "<b>Use Online Geolocation (ip-api.com)</b><br><br>"
                "Use ip-api.com for online geolocation lookup:<br><br>"
                "<b>Benefits:</b><br>"
                "• <b>High accuracy</b> - Real-time IP geolocation data<br>"
                "• <b>Broad coverage</b> - Worldwide IP coverage<br>"
                "• <b>Free tier</b> - No registration required<br><br>"
                "<b>Drawbacks:</b><br>"
                "• <b>Requires internet</b> - Does not work offline<br>"
                "• <b>Slower</b> - Network latency for each lookup<br>"
                "• <b>Rate limited</b> - 45 requests per minute (free tier)<br>"
                "• <b>Privacy concerns</b> - IP data sent to third party<br><br>"
                "<i>When enabled, local geolocation options will be disabled.</i>"
            )
        )
        geoip_layout.addRow(self.use_online_geo_checkbox)

        # IP-API attribution notice
        self.ipapi_notice = QLabel(
            _(
                "Online geolocation powered by "
                "<a href='https://ip-api.com'>ip-api.com</a>. "
                "Data provided by <a href='https://www.maxmind.com'>MaxMind</a> (GeoLite2)."
            )
        )
        self.ipapi_notice.setTextFormat(Qt.TextFormat.RichText)
        self.ipapi_notice.setWordWrap(True)
        self.ipapi_notice.setProperty("class", "caption")
        self.ipapi_notice.setOpenExternalLinks(True)
        self.ipapi_notice.setVisible(
            False
        )  # Hidden by default, shown when online geo is enabled
        geoip_layout.addRow(self.ipapi_notice)

        # Connect online geolocation checkbox to update local options state
        # Type: ignore the mypy issue with PyQt6 signals
        self.use_online_geo_checkbox.toggled.connect(self._update_local_geo_state)

        # Connect online geolocation checkbox to update ip-api notice visibility
        # Type: ignore the mypy issue with PyQt6 signals
        self.use_online_geo_checkbox.toggled.connect(self._update_ipapi_notice_state)

        # Enhanced Geolocation (Simple)
        self.use_enhanced_geo_checkbox = QCheckBox(
            _("Use Local Geolocation (DB-IP Country Lite)")
        )
        self.use_enhanced_geo_checkbox.setChecked(True)
        self.use_enhanced_geo_checkbox.setEnabled(True)  # User can disable it
        self.use_enhanced_geo_checkbox.setToolTip(
            _(
                "<b>Use Local Geolocation (DB-IP Country Lite)</b><br><br>"
                "Fast offline geolocation using local database with cache:<br><br>"
                "<b>Pipeline:</b><br>"
                "• <b>Cache SQLite</b> (0.1ms) - Previously resolved IPs<br>"
                "• <b>DB-IP Country Lite</b> (0.2-0.5ms) - Worldwide coverage<br>"
                "• <b>Heuristic Fallback</b> (0.1ms) - Basic IP patterns<br><br>"
                "<b>Benefits:</b><br>"
                "• <b>10x faster</b> than online APIs<br>"
                "• <b>100% offline</b> - Works without internet connection<br>"
                "• <b>Zero privacy concerns</b> - No IP data sent to third parties<br>"
                "• <b>No rate limiting</b> - Unlimited lookups<br>"
                "• <b>High accuracy</b> (>99%) - Based on DB-IP Country Lite<br><br>"
                "<b>Performance:</b><br>"
                "• Total processing time: <1ms per IP<br>"
                "• 15,000 servers processed in ~10 seconds<br>"
                "• Memory efficient: SQLite cache + pre-compiled networks<br><br>"
                "<i>Can be disabled if you experience issues or prefer no geolocation.</i>"
            )
        )
        geoip_layout.addRow(self.use_enhanced_geo_checkbox)

        # DB-IP attribution notice
        self.dbip_notice = QLabel(
            _(
                "DB-IP database licensed under "
                "<a href='http://creativecommons.org/licenses/by/4.0/'>Creative Commons Attribution 4.0</a>. "
                "Data provided by <a href='https://db-ip.com'>DB-IP</a>."
            )
        )
        self.dbip_notice.setTextFormat(Qt.TextFormat.RichText)
        self.dbip_notice.setWordWrap(True)
        self.dbip_notice.setProperty("class", "caption")
        self.dbip_notice.setOpenExternalLinks(True)
        geoip_layout.addRow(self.dbip_notice)

        # Connect enhanced geolocation checkbox to update offline cache state
        # Type: ignore the mypy issue with PyQt6 signals
        self.use_enhanced_geo_checkbox.toggled.connect(self._update_offline_cache_state)

        # Connect enhanced geolocation checkbox to update DB-IP notice visibility
        # Type: ignore the mypy issue with PyQt6 signals
        self.use_enhanced_geo_checkbox.toggled.connect(self._update_dbip_notice_state)

        # Connect enhanced geolocation checkbox to update online geolocation state
        # Type: ignore the mypy issue with PyQt6 signals
        self.use_enhanced_geo_checkbox.toggled.connect(self._update_online_geo_state)

        # Offline geolocation cache usage
        self.use_offline_geolocation_cache_checkbox = QCheckBox(
            _("Use Offline Geolocation Cache")
        )
        self.use_offline_geolocation_cache_checkbox.setToolTip(
            _(
                "<b>Use Offline Geolocation Cache</b><br><br>"
                "Stores server IP-to-country mappings locally to improve performance and reduce API calls.<br>"
                "This cache is built progressively as servers are discovered and persists between application launches.<br><br>"
                "<b>Benefits:</b><br>"
                "• Faster server list loading when cache is populated<br>"
                "• Reduced network requests to online services<br>"
                "• Offline capability for previously seen servers<br><br>"
                "<b>Storage:</b><br>"
                "Cache file location: ~/.cache/dayzqt/geo_cache.db<br><br>"
                "<i>Cache is used regardless of geolocation method (online or local).</i>"
            )
        )
        geoip_layout.addRow(self.use_offline_geolocation_cache_checkbox)

        # Add all groups to layout
        self.main_layout.addWidget(user_location_group)
        self.main_layout.addWidget(geoip_group)
        self.main_layout.addStretch()

    def load_config(self, preferences_controller: "IPreferencesController") -> None:
        """Load configuration values into the UI controls.

        Args:
            preferences_controller: Controller for reading configuration values.

        """
        # User location settings
        self.user_latitude_edit.setText(
            str(
                preferences_controller.get(USER_LATITUDE, DefaultConfig.USER_LATITUDE)
                or ""
            )
        )
        self.user_longitude_edit.setText(
            str(
                preferences_controller.get(USER_LONGITUDE, DefaultConfig.USER_LONGITUDE)
                or ""
            )
        )

        # GeoIP API settings
        self.use_online_geo_checkbox.setChecked(
            preferences_controller.get(USE_ONLINE_GEOLOCATION, False)
        )
        self.use_enhanced_geo_checkbox.setChecked(
            preferences_controller.get(USE_ENHANCED_GEOLOCATION, True)
        )

        # Always use DB-IP Country Lite for local geolocation
        geo_service = self._geolocation_service
        if geo_service is not None:
            geo_service.set_active_lookup("maxmind")

        # Update DB-IP notice visibility based on local geolocation setting
        self.dbip_notice.setVisible(self.use_enhanced_geo_checkbox.isChecked())

        # Update IP-API notice visibility based on online geolocation setting
        self.ipapi_notice.setVisible(self.use_online_geo_checkbox.isChecked())

        # Update local geolocation state based on online geolocation (must be after setChecked)
        self._update_local_geo_state()

        # Offline geolocation cache settings
        self.use_offline_geolocation_cache_checkbox.setChecked(
            preferences_controller.get(
                "use_offline_geolocation_cache",
                DefaultConfig.USE_OFFLINE_GEOLOCATION_CACHE,
            )
        )

        # Update offline cache checkbox state based on enhanced geolocation
        self._update_offline_cache_state()

        # Update enhanced geolocation state based on server source.
        # The stored preference is already the stable source key
        # ("steam_api", "dayz_sa_launcher", "battlemetrics").
        server_source = preferences_controller.get(
            SERVER_SOURCE, DefaultConfig.SERVER_SOURCE
        )
        self.on_server_source_changed(str(server_source))

    def validate_inputs(self) -> list[str]:
        """Return coordinate validation errors before the window saves."""
        is_valid, error_msg = self._validate_coordinates()
        return [] if is_valid else [error_msg]

    def save_config(self, preferences_controller: "IPreferencesController") -> None:
        """Save configuration values from the UI controls.

        Args:
            preferences_controller: Controller for writing configuration values.

        """
        # Validate coordinates before saving
        is_valid, error_msg = self._validate_coordinates()
        if not is_valid:
            BaseSettingsPage.show_validation_dialog(
                _("Invalid Coordinates"),
                error_msg,
                preferences_controller=preferences_controller,
            )
            return

        # User location settings
        preferences_controller.set(USER_LATITUDE, self.user_latitude_edit.text())
        preferences_controller.set(USER_LONGITUDE, self.user_longitude_edit.text())

        # GeoIP API settings
        preferences_controller.set(
            USE_ONLINE_GEOLOCATION, self.use_online_geo_checkbox.isChecked()
        )
        preferences_controller.set(
            USE_ENHANCED_GEOLOCATION, self.use_enhanced_geo_checkbox.isChecked()
        )

        # Local geolocation database is now fixed to DB-IP Country Lite
        # No need to save selection as only one option is available

        # Offline geolocation cache settings
        use_offline_geolocation_cache = (
            self.use_offline_geolocation_cache_checkbox.isChecked()
        )
        preferences_controller.set(
            "use_offline_geolocation_cache", use_offline_geolocation_cache
        )

        # Clean up geolocation cache if offline geolocation cache is disabled
        if not use_offline_geolocation_cache:
            try:
                geo_service = self._geolocation_service
                if geo_service is not None:
                    geo_service.clear_cache()
                    logger.info("Cleared geolocation cache on user request")
            except (
                ImportError,
                AttributeError,
                RuntimeError,
            ) as e:
                logger.debug("Could not clear geolocation cache: %s", e)

    def reset_to_defaults(
        self, preferences_controller: "IPreferencesController"
    ) -> None:
        """Reset all settings to their default values.

        Args:
            preferences_controller: Controller for writing configuration values.

        """
        # User location defaults
        self.user_latitude_edit.setText(DefaultConfig.USER_LATITUDE)
        self.user_longitude_edit.setText(DefaultConfig.USER_LONGITUDE)

        # GeoIP API defaults
        self.use_online_geo_checkbox.setChecked(False)
        self.use_enhanced_geo_checkbox.setChecked(True)

        # Offline geolocation cache defaults
        self.use_offline_geolocation_cache_checkbox.setChecked(
            DefaultConfig.USE_OFFLINE_GEOLOCATION_CACHE
        )

    def _validate_coordinates(self) -> tuple[bool, str]:
        """Validate user-entered coordinates.

        Returns:
            Tuple of (is_valid, error_message).

        """
        lat_text = self.user_latitude_edit.text().strip()
        lon_text = self.user_longitude_edit.text().strip()

        # Allow empty coordinates (optional)
        if not lat_text and not lon_text:
            return True, ""

        try:
            lat = float(lat_text) if lat_text else 0.0
            lon = float(lon_text) if lon_text else 0.0
        except ValueError:
            return False, _("Coordinates must be numeric values.")

        if lat_text and not -90 <= lat <= 90:
            return (
                False,
                _("Latitude {} is invalid. Must be between -90 and 90.").format(lat),
            )

        if lon_text and not -180 <= lon <= 180:
            return (
                False,
                _("Longitude {} is invalid. Must be between -180 and 180.").format(lon),
            )

        return True, ""

    def _on_coordinates_changed(self, _text: str) -> None:
        """Handle coordinate text changes with visual feedback.

        Args:
            _text: The new text value (unused, but required for signal connection).

        """
        is_valid, _reason = self._validate_coordinates()

        # Visual feedback for invalid coordinates
        if not is_valid:
            self.user_latitude_edit.setProperty("class", "error")
            self.user_longitude_edit.setProperty("class", "error")
        else:
            self.user_latitude_edit.setProperty("class", "")
            self.user_longitude_edit.setProperty("class", "")
        # Force style update
        style = self.user_latitude_edit.style()
        if style is not None:
            style.unpolish(self.user_latitude_edit)
            style.polish(self.user_latitude_edit)
        style = self.user_longitude_edit.style()
        if style is not None:
            style.unpolish(self.user_longitude_edit)
            style.polish(self.user_longitude_edit)

    @Slot(str)
    def on_server_source_changed(self, server_source_key: str) -> None:
        """Update geolocation options state based on server source.

        Args:
            server_source_key: The stable server source key emitted by the
                network settings page (``"steam_api"``, ``"dayz_sa_launcher"``
                or ``"battlemetrics"``).

        """
        # Note: This method is called from load_config and handles server source changes

        # BattleMetrics only supplies its own geolocation when the API is
        # actually usable. When the BattleMetrics API master switch is off, the
        # server-source factory falls back to DZSA/Steam, so GeoIP services are
        # still required and must stay enabled even if "battlemetrics" is the
        # persisted source.
        bm_api_enabled = self.preferences_controller.get(
            "BATTLEMETRICS_API_ENABLED", DefaultConfig.BATTLEMETRICS_API_ENABLED
        )

        if server_source_key == "battlemetrics" and bm_api_enabled:
            # BattleMetrics provides its own geolocation data, disable all geolocation options
            self.use_enhanced_geo_checkbox.setEnabled(False)
            self.use_enhanced_geo_checkbox.setToolTip(
                _(
                    "<b>Use Local Geolocation (DB-IP Country Lite)</b><br><br>"
                    "<b>Disabled:</b> BattleMetrics API provides its own server geolocation data.<br><br>"
                    "<i>This option is not needed when using BattleMetrics API as server source.</i>"
                )
            )
            self.use_online_geo_checkbox.setEnabled(False)
            self.use_online_geo_checkbox.setToolTip(
                _(
                    "<b>Use Online Geolocation (ip-api.com)</b><br><br>"
                    "<b>Disabled:</b> BattleMetrics API provides its own server geolocation data.<br><br>"
                    "<i>This option is not needed when using BattleMetrics API as server source.</i>"
                )
            )
        else:
            # Other server sources can use enhanced geolocation
            self.use_enhanced_geo_checkbox.setEnabled(True)
            self.use_enhanced_geo_checkbox.setToolTip(
                _(
                    "<b>Use Local Geolocation (DB-IP Country Lite)</b><br><br>"
                    "Fast offline geolocation using local database with cache:<br><br>"
                    "<b>Pipeline:</b><br>"
                    "• <b>Cache SQLite</b> (0.1ms) - Previously resolved IPs<br>"
                    "• <b>DB-IP Country Lite</b> (0.2-0.5ms) - Worldwide coverage<br>"
                    "• <b>Heuristic Fallback</b> (0.1ms) - Basic IP patterns<br><br>"
                    "<b>Benefits:</b><br>"
                    "• <b>10x faster</b> than online APIs<br>"
                    "• <b>100% offline</b> - Works without internet connection<br>"
                    "• <b>Zero privacy concerns</b> - No IP data sent to third parties<br>"
                    "• <b>No rate limiting</b> - Unlimited lookups<br>"
                    "• <b>High accuracy</b> (>99%) - Based on DB-IP Country Lite<br><br>"
                    "<b>Performance:</b><br>"
                    "• Total processing time: <1ms per IP<br>"
                    "• 15,000 servers processed in ~10 seconds<br>"
                    "• Memory efficient: SQLite cache + pre-compiled networks<br><br>"
                    "<i>Can be disabled if you experience issues or prefer no geolocation.</i>"
                )
            )
            # Re-enable online geolocation option
            self.use_online_geo_checkbox.setEnabled(True)
            self.use_online_geo_checkbox.setToolTip(
                _(
                    "<b>Use Online Geolocation (ip-api.com)</b><br><br>"
                    "Use ip-api.com for online geolocation lookup:<br><br>"
                    "<b>Benefits:</b><br>"
                    "• <b>High accuracy</b> - Based on real-time IP data<br>"
                    "• <b>Worldwide coverage</b> - Covers all IP addresses<br>"
                    "• <b>City-level precision</b> - More detailed location info<br><br>"
                    "<b>Limitations:</b><br>"
                    "• <b>Requires internet connection</b><br>"
                    "• <b>Rate limited</b> - 15 requests per minute, 100 IPs per request<br>"
                    "• <b>Privacy concerns</b> - IP data sent to third party<br><br>"
                    "<i>When enabled, local geolocation options will be disabled.</i>"
                )
            )

    def _update_local_geo_state(self) -> None:
        """Update local geolocation options state based on online geolocation setting."""
        online_enabled = self.use_online_geo_checkbox.isChecked()

        if online_enabled:
            # Online geolocation is enabled, disable and gray out local options
            self.use_enhanced_geo_checkbox.setChecked(False)
            self.use_enhanced_geo_checkbox.setEnabled(False)
            self.use_enhanced_geo_checkbox.setToolTip(
                _(
                    "<b>Use Local Geolocation (DB-IP Country Lite)</b><br><br>"
                    "<b>Disabled:</b> Online Geolocation (ip-api.com) is enabled.<br><br>"
                    "<i>Disable 'Use Online Geolocation (ip-api.com)' to use local geolocation.</i>"
                )
            )
            # Keep offline cache enabled (user can disable manually)
            self.use_offline_geolocation_cache_checkbox.setEnabled(True)
            self.use_offline_geolocation_cache_checkbox.setToolTip(
                _(
                    "<b>Use Offline Geolocation Cache</b><br><br>"
                    "Stores server IP-to-country mappings locally to improve performance and reduce API calls.<br>"
                    "This cache is built progressively as servers are discovered and persists between application launches.<br><br>"
                    "<b>Benefits:</b><br>"
                    "• Faster server list loading when cache is populated<br>"
                    "• Reduced network requests to online services<br>"
                    "• Offline capability for previously seen servers<br><br>"
                    "<b>Storage:</b><br>"
                    "Cache file location: ~/.cache/dayzqt/geo_cache.db<br><br>"
                    "<i>Cache is used regardless of geolocation method (online or local).</i>"
                )
            )
        else:
            # Online geolocation is disabled, enable local options
            self.use_enhanced_geo_checkbox.setEnabled(True)
            self.use_enhanced_geo_checkbox.setToolTip(
                _(
                    "<b>Use Local Geolocation (DB-IP Country Lite)</b><br><br>"
                    "Fast offline geolocation using local database with cache:<br><br>"
                    "<b>Pipeline:</b><br>"
                    "• <b>Cache SQLite</b> (0.1ms) - Previously resolved IPs<br>"
                    "• <b>DB-IP Country Lite</b> (0.2-0.5ms) - Worldwide coverage<br>"
                    "• <b>Heuristic Fallback</b> (0.1ms) - Basic IP patterns<br><br>"
                    "<b>Benefits:</b><br>"
                    "• <b>10x faster</b> than online APIs<br>"
                    "• <b>100% offline</b> - Works without internet connection<br>"
                    "• <b>Zero privacy concerns</b> - No IP data sent to third parties<br>"
                    "• <b>No rate limiting</b> - Unlimited lookups<br>"
                    "• <b>High accuracy</b> (>99%) - Based on DB-IP Country Lite<br><br>"
                    "<b>Performance:</b><br>"
                    "• Total processing time: <1ms per IP<br>"
                    "• 15,000 servers processed in ~10 seconds<br>"
                    "• Memory efficient: SQLite cache + pre-compiled networks<br><br>"
                    "<i>Can be disabled if you experience issues or prefer no geolocation.</i>"
                )
            )
            # Update offline cache state based on enhanced geolocation
            self._update_offline_cache_state()

    def _update_online_geo_state(self) -> None:
        """Update online geolocation option state based on local geolocation setting."""
        local_enabled = self.use_enhanced_geo_checkbox.isChecked()

        if local_enabled:
            # Local geolocation is enabled, disable and gray out online option
            self.use_online_geo_checkbox.setChecked(False)
            self.use_online_geo_checkbox.setEnabled(False)
            self.use_online_geo_checkbox.setToolTip(
                _(
                    "<b>Use Online Geolocation (ip-api.com)</b><br><br>"
                    "<b>Disabled:</b> Local Geolocation is enabled.<br><br>"
                    "<i>Disable 'Use Local Geolocation' to use online geolocation.</i>"
                )
            )
        else:
            # Local geolocation is disabled, enable online option
            self.use_online_geo_checkbox.setEnabled(True)
            self.use_online_geo_checkbox.setToolTip(
                _(
                    "<b>Use Online Geolocation (ip-api.com)</b><br><br>"
                    "Use ip-api.com for online geolocation lookup:<br><br>"
                    "<b>Benefits:</b><br>"
                    "• <b>High accuracy</b> - Based on real-time IP data<br>"
                    "• <b>Worldwide coverage</b> - Covers all IP addresses<br>"
                    "• <b>City-level precision</b> - More detailed location info<br><br>"
                    "<b>Limitations:</b><br>"
                    "• <b>Requires internet connection</b><br>"
                    "• <b>Rate limited</b> - 15 requests per minute, 100 IPs per request<br>"
                    "• <b>Privacy concerns</b> - IP data sent to third party<br><br>"
                    "<i>When enabled, local geolocation options will be disabled.</i>"
                )
            )

    def _update_dbip_notice_state(self) -> None:
        """Update DB-IP notice visibility based on local geolocation setting."""
        local_geo_enabled = self.use_enhanced_geo_checkbox.isChecked()
        self.dbip_notice.setVisible(local_geo_enabled)

    def _update_ipapi_notice_state(self) -> None:
        """Update IP-API notice visibility based on online geolocation setting."""
        online_geo_enabled = self.use_online_geo_checkbox.isChecked()
        self.ipapi_notice.setVisible(online_geo_enabled)

    def _update_offline_cache_state(self) -> None:
        """Update offline cache checkbox and IP data source state based on enhanced geolocation setting."""
        enhanced_enabled = self.use_enhanced_geo_checkbox.isChecked()

        if enhanced_enabled:
            # Enhanced geolocation is enabled, allow offline cache control
            self.use_offline_geolocation_cache_checkbox.setEnabled(True)
            self.use_offline_geolocation_cache_checkbox.setToolTip(
                _(
                    "<b>Use Offline Geolocation Cache</b><br><br>"
                    "Stores server IP-to-country mappings locally to improve performance and reduce API calls.<br>"
                    "This cache is built progressively as servers are discovered and persists between application launches.<br><br>"
                    "<b>Benefits:</b><br>"
                    "• Faster server list loading when cache is populated<br>"
                    "• Reduced network requests to online services<br>"
                    "• Offline capability for previously seen servers<br><br>"
                    "<b>Storage:</b><br>"
                    "Cache file location: ~/.cache/dayzqt/geo_cache.db<br><br>"
                    "<i>Cache is used regardless of geolocation method (online or local).</i>"
                )
            )
        else:
            # Enhanced geolocation is disabled, keep cache enabled
            self.use_offline_geolocation_cache_checkbox.setEnabled(True)
            self.use_offline_geolocation_cache_checkbox.setToolTip(
                _(
                    "<b>Use Offline Geolocation Cache</b><br><br>"
                    "Stores server IP-to-country mappings locally to improve performance and reduce API calls.<br>"
                    "This cache is built progressively as servers are discovered and persists between application launches.<br><br>"
                    "<b>Benefits:</b><br>"
                    "• Faster server list loading when cache is populated<br>"
                    "• Reduced network requests to online services<br>"
                    "• Offline capability for previously seen servers<br><br>"
                    "<b>Storage:</b><br>"
                    "Cache file location: ~/.cache/dayzqt/geo_cache.db<br><br>"
                    "<i>Cache is used regardless of geolocation method (online or local).</i>"
                )
            )
