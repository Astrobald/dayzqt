"""Network Settings Page.

This module provides the network settings page for DayZQt,
containing configuration for network-related features and server sources.
"""

from typing import TYPE_CHECKING

from PyQt6.QtCore import pyqtSignal, pyqtSlot
from PyQt6.QtGui import QStandardItemModel
from PyQt6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QGroupBox,
    QVBoxLayout,
    QWidget,
)

from core.config.app_config import TimeoutConfig
from core.config.default_config import DefaultConfig
from core.i18n import _
from core.utils.preference_values import pref_int

from ...common.base_settings_page import BaseSettingsPage

if TYPE_CHECKING:
    from core.interfaces.infrastructure_interfaces import IPreferencesController


class NetworkSettingsPage(BaseSettingsPage):
    """Network Settings Page Widget.

    Provides configuration options for network-related settings:
    - Server source API selection (DayZSALauncher, Steam, BattleMetrics)
    - Server page size for API pagination
    - A2S query timeout and retry configuration
    - Steam and BattleMetrics source-specific options

    The page emits a server_source_changed signal when the source changes,
    allowing other components to react in real-time.

    Attributes:
        preferences_controller: Controller for reading/writing configuration values.
        server_source_changed: Signal emitted when server source selection changes.
        server_source_combo: Combo box for server list source selection.
        server_page_size_spin: Spin box for API page size.
        a2s_timeout_spin: Spin box for A2S query timeout in seconds.
        a2s_retry_spin: Spin box for A2S query retry count.
        steam_source_group: Group box for Steam-specific options.
        battlmetrics_source_group: Group box for BattleMetrics-specific options.

    """

    # Signal emitted when server source changes (for real-time UI updates)
    server_source_changed = pyqtSignal(str)

    def __init__(
        self,
        preferences_controller: "IPreferencesController",
        parent: QWidget | None = None,
    ) -> None:
        """Initialize the NetworkSettingsPage."""
        self.preferences_controller = preferences_controller
        super().__init__(parent)

    def _get_description(self) -> str:
        """Get the description for network settings page."""
        return _(
            "Configure network-related settings for server browsing "
            "and server source selection."
        )

    def _setup_specific_settings(self, form_layout: QFormLayout) -> None:
        """Set up specific network settings."""
        # Server Source Selection
        self.server_discovery_group = QGroupBox(_("Server Source Selection"))
        server_discovery_layout = QVBoxLayout(self.server_discovery_group)

        server_discovery_form = self.create_form_layout()
        server_discovery_layout.addLayout(server_discovery_form)

        # Individual Source dropdown
        self.individual_source_combo = self.create_combobox()
        self.individual_source_combo.addItem(_("Steam API"), "steam_api")
        self.individual_source_combo.addItem(_("DayZ SALauncher"), "dayz_sa_launcher")
        self.individual_source_combo.addItem(_("BattleMetrics API"), "battlemetrics")
        self.individual_source_combo.setToolTip(
            _(
                "<b>Server Source</b><br><br>"
                "Select the server source to use:<br><br>"
                "• <b>Steam API:</b> Direct Steam server list (recommended)<br>"
                "• <b>DayZ SALauncher:</b> Official launcher servers<br>"
                "• <b>BattleMetrics API:</b> Community server browser with detailed stats<br><br>"
                "<i>Steam API is recommended for most users.</i>"
            )
        )
        server_discovery_form.addRow(_("Server Source:"), self.individual_source_combo)

        # Server page size
        self.server_page_size_spin = self.create_spinbox()
        self.server_page_size_spin.setRange(10, 200)
        self.server_page_size_spin.setValue(DefaultConfig.SERVER_PAGE_SIZE)
        self.server_page_size_spin.setToolTip(
            _(
                "<b>Server Page Size</b><br><br>"
                "The number of servers to fetch in a single request from the API.<br>"
                "A smaller page loads faster initially but requires more requests to browse all servers.<br>"
                "A larger page reduces request count but increases wait time per page.<br><br>"
                "<i>API limit: 200 per page. Default: 50 for responsive first load.</i>"
            )
        )
        server_discovery_form.addRow(_("Server Page Size:"), self.server_page_size_spin)

        # Max Pages to Fetch
        self.max_pages_spin = self.create_spinbox()
        self.max_pages_spin.setRange(1, 500)
        self.max_pages_spin.setValue(DefaultConfig.SERVER_MAX_PAGES)
        self.max_pages_spin.setToolTip(
            _(
                "<b>Max Pages to Fetch</b><br><br>"
                "Limit the number of pages to fetch from the server source.<br>"
                "Increasing this allows loading more servers but takes longer.<br><br>"
                "<i>Default: 200 (approx. 20,000 servers). Reduce if loading is too slow.</i>"
            )
        )
        server_discovery_form.addRow(_("Max Pages Limit:"), self.max_pages_spin)

        # A2S Query Options
        a2s_group = QGroupBox(_("A2S Query Options"))
        a2s_layout = self.create_form_layout(a2s_group)

        self.a2s_max_retries_spin = self.create_spinbox()
        self.a2s_max_retries_spin.setRange(1, 4)
        self.a2s_max_retries_spin.setValue(DefaultConfig.A2S_MAX_RETRIES)
        self.a2s_max_retries_spin.setToolTip(
            _(
                "<b>A2S Max Retries</b><br><br>"
                "Number of retry attempts for A2S server queries.<br>"
                "Lower values reduce waiting time for unresponsive servers.<br><br>"
                "<i>Default: 1. Range: 1-4.</i>"
            )
        )
        a2s_layout.addRow(_("Max Retries:"), self.a2s_max_retries_spin)

        self.a2s_query_timeout_spin = self.create_spinbox()
        self.a2s_query_timeout_spin.setRange(1, 30)
        self.a2s_query_timeout_spin.setValue(TimeoutConfig.A2S_QUERY_TIMEOUT)

        self.a2s_query_timeout_spin.setToolTip(
            _(
                "<b>A2S Query Timeout</b><br><br>"
                "Timeout in seconds for A2S server queries.<br>"
                "Increase for slower connections, decrease for faster failure detection.<br><br>"
                "<i>Default: {}s. Range: 1-30s.</i>"
            ).format(TimeoutConfig.A2S_QUERY_TIMEOUT)
        )
        a2s_layout.addRow(_("Query Timeout:"), self.a2s_query_timeout_spin)

        self.main_layout.addWidget(self.server_discovery_group)
        self.main_layout.addWidget(a2s_group)

        self.steam_options_group = QGroupBox(_("Steam API Options"))
        steam_options_layout = self.create_form_layout(self.steam_options_group)

        self.steam_exclude_empty_checkbox = QCheckBox(_("Exclude Empty Servers"))
        self.steam_exclude_empty_checkbox.setToolTip(
            _(
                "If checked, servers with 0 players will not be fetched from Steam.\n"
                "Uncheck to see all servers, including empty ones."
            )
        )
        steam_options_layout.addRow(self.steam_exclude_empty_checkbox)

        self.steam_secure_only_checkbox = QCheckBox(_("Secure (VAC) Only"))
        self.steam_secure_only_checkbox.setToolTip(
            _(
                "If checked, only servers protected by Valve Anti-Cheat (VAC) will be fetched."
            )
        )
        steam_options_layout.addRow(self.steam_secure_only_checkbox)

        # Initially hide Steam API options
        self.steam_options_group.hide()
        self.main_layout.addWidget(self.steam_options_group)

        self.bm_options_group = QGroupBox(_("BattleMetrics API Options"))
        bm_options_layout = self.create_form_layout(self.bm_options_group)

        self.battlemetrics_max_servers_spin = self.create_spinbox()
        self.battlemetrics_max_servers_spin.setRange(100, 10000)
        self.battlemetrics_max_servers_spin.setSingleStep(100)
        self.battlemetrics_max_servers_spin.setValue(
            DefaultConfig.BATTLEMETRICS_MAX_SERVERS
        )
        self.battlemetrics_max_servers_spin.setToolTip(
            _(
                "<b>BattleMetrics Max Servers</b><br><br>"
                "Limit the number of servers to fetch from BattleMetrics for enrichment.<br>"
                "Higher values provide more detailed info (rank, country) for more servers but increase loading time.<br><br>"
                "<i>Default: 1000.</i>"
            )
        )
        bm_options_layout.addRow(
            _("Max Servers to Fetch:"), self.battlemetrics_max_servers_spin
        )

        self.bm_exclude_offline_checkbox = QCheckBox(_("Exclude Offline Servers"))
        self.bm_exclude_offline_checkbox.setToolTip(
            _("If checked, offline servers will be filtered out by BattleMetrics.")
        )
        bm_options_layout.addRow(self.bm_exclude_offline_checkbox)

        self.bm_sort_combo = self.create_combobox()
        self.bm_sort_combo.addItem(_("Rank (Default)"), "rank")
        self.bm_sort_combo.addItem(_("Player Count"), "players")
        self.bm_sort_combo.setToolTip(
            _("Choose how BattleMetrics should sort the results.")
        )
        bm_options_layout.addRow(_("Sort By:"), self.bm_sort_combo)

        self.bm_region_combo = self.create_combobox()
        self.bm_region_combo.addItem(_("Anywhere (Default)"), "")
        self.bm_region_combo.addItem(_("Europe"), "EU")
        self.bm_region_combo.addItem(_("North America"), "NA")
        self.bm_region_combo.addItem(_("South America"), "SA")
        self.bm_region_combo.addItem(_("Asia"), "AS")
        self.bm_region_combo.addItem(_("Oceania"), "OC")
        self.bm_region_combo.setToolTip(_("Filter servers by region."))
        bm_options_layout.addRow(_("Region Filter:"), self.bm_region_combo)

        # Initially hide BattleMetrics options
        self.bm_options_group.hide()
        self.main_layout.addWidget(self.bm_options_group)

        self.main_layout.addStretch()

        # Connect individual source combo box to GeoIP checkbox
        self.individual_source_combo.currentIndexChanged.connect(
            self._on_server_source_changed
        )

    @pyqtSlot(int)
    def _on_server_source_changed(self, index: int) -> None:
        """Handle server source combo box changes.

        Shows/hides Steam and BattleMetrics options based on selection.
        """
        server_source = str(self.individual_source_combo.itemData(index) or "")

        # Hide Steam and BattleMetrics options first
        if self.steam_options_group:
            self.steam_options_group.hide()
        if self.bm_options_group:
            self.bm_options_group.hide()

        # Show relevant options based on individual source selection
        if server_source == "battlemetrics" and self.bm_options_group:
            self.bm_options_group.show()
        elif server_source == "steam_api" and self.steam_options_group:
            self.steam_options_group.show()
        # DayZ SA Launcher - no specific options to show

        # Emit the stable source key (itemData) so consumers do not depend
        # on the displayed label.
        self.server_source_changed.emit(
            str(self.individual_source_combo.itemData(index) or "")
        )

    @pyqtSlot(bool)
    def set_battlemetrics_api_enabled(self, enabled: bool) -> None:
        """Enable/disable the BattleMetrics entry in the server-source combo.

        The BattleMetrics API requires a paid subscription, so its combo entry
        is greyed out (non-selectable) unless the user opts in via the API
        settings page. If BattleMetrics is the current selection while being
        disabled, the source falls back to the first still-enabled source to
        stay consistent with the server-source factory.
        """
        self._set_source_entry_enabled("battlemetrics", enabled)

    @pyqtSlot(bool)
    def set_dzsa_api_enabled(self, enabled: bool) -> None:
        """Enable/disable the DayZ SALauncher entry in the server-source combo.

        Mirrors the BattleMetrics gating: when the DZSA API master switch is
        off, its combo entry is greyed out and, if currently selected, the
        source falls back to the first still-enabled source (Steam API).
        """
        self._set_source_entry_enabled("dayz_sa_launcher", enabled)

    def _set_source_entry_enabled(self, entry_key: str, enabled: bool) -> None:
        """Grey out a server-source combo entry and reselect if needed."""
        combo = self.individual_source_combo
        index = combo.findData(entry_key)
        if index < 0:
            return

        model = combo.model()
        if isinstance(model, QStandardItemModel):
            item = model.item(index)
            if item is not None:
                item.setEnabled(enabled)

        if not enabled and combo.currentIndex() == index:
            self._select_first_enabled_source()

    def _select_first_enabled_source(self) -> None:
        """Select the first still-enabled entry in the server-source combo."""
        combo = self.individual_source_combo
        model = combo.model()
        if not isinstance(model, QStandardItemModel):
            return
        for i in range(combo.count()):
            item = model.item(i)
            if item is not None and item.isEnabled():
                combo.setCurrentIndex(i)
                return

    def load_config(self, preferences_controller: "IPreferencesController") -> None:
        """Load configuration values into the UI controls."""
        # Load Server Source Selection
        server_source = preferences_controller.get(
            "SERVER_SOURCE", DefaultConfig.SERVER_SOURCE
        )
        source_index = self.individual_source_combo.findData(server_source)
        self.individual_source_combo.setCurrentIndex(
            source_index if source_index >= 0 else 0
        )

        # Update GeoIP checkbox state based on server source
        self._on_server_source_changed(self.individual_source_combo.currentIndex())

        self.server_page_size_spin.setValue(
            pref_int(
                preferences_controller,
                "SERVER_PAGE_SIZE",
                DefaultConfig.SERVER_PAGE_SIZE,
            )
        )
        self.max_pages_spin.setValue(
            pref_int(
                preferences_controller,
                "SERVER_MAX_PAGES",
                DefaultConfig.SERVER_MAX_PAGES,
            )
        )

        # Steam Options
        self.steam_exclude_empty_checkbox.setChecked(
            preferences_controller.get(
                "STEAM_EXCLUDE_EMPTY", DefaultConfig.STEAM_EXCLUDE_EMPTY
            )
        )
        self.steam_secure_only_checkbox.setChecked(
            preferences_controller.get(
                "STEAM_SECURE_ONLY", DefaultConfig.STEAM_SECURE_ONLY
            )
        )

        # BattleMetrics Options
        self.battlemetrics_max_servers_spin.setValue(
            pref_int(
                preferences_controller,
                "BATTLEMETRICS_MAX_SERVERS",
                DefaultConfig.BATTLEMETRICS_MAX_SERVERS,
            )
        )
        self.bm_exclude_offline_checkbox.setChecked(
            preferences_controller.get(
                "BATTLEMETRICS_EXCLUDE_OFFLINE",
                DefaultConfig.BATTLEMETRICS_EXCLUDE_OFFLINE,
            )
        )

        bm_sort = preferences_controller.get(
            "BATTLEMETRICS_SORT_BY", DefaultConfig.BATTLEMETRICS_SORT_BY
        )
        index = self.bm_sort_combo.findData(bm_sort)
        if index != -1:
            self.bm_sort_combo.setCurrentIndex(index)

        bm_region = preferences_controller.get(
            "BATTLEMETRICS_REGION",
            DefaultConfig.BATTLEMETRICS_REGION,
        )
        index = self.bm_region_combo.findData(bm_region)
        if index != -1:
            self.bm_region_combo.setCurrentIndex(index)

        # A2S Query Options
        self.a2s_max_retries_spin.setValue(
            pref_int(
                preferences_controller,
                "A2S_MAX_RETRIES",
                DefaultConfig.A2S_MAX_RETRIES,
            )
        )
        self.a2s_query_timeout_spin.setValue(
            pref_int(
                preferences_controller,
                "A2S_QUERY_TIMEOUT",
                TimeoutConfig.A2S_QUERY_TIMEOUT,
            )
        )

        # Update GeoIP checkbox state based on server source
        self._on_server_source_changed(self.individual_source_combo.currentIndex())

        # Grey out sources whose API master switch is disabled. BattleMetrics
        # is applied first, then DZSA, so the final reselection lands on the
        # first still-enabled source.
        self.set_battlemetrics_api_enabled(
            preferences_controller.get(
                "BATTLEMETRICS_API_ENABLED", DefaultConfig.BATTLEMETRICS_API_ENABLED
            )
        )
        self.set_dzsa_api_enabled(
            preferences_controller.get(
                "DZSA_API_ENABLED", DefaultConfig.DZSA_API_ENABLED
            )
        )

    def save_config(self, preferences_controller: "IPreferencesController") -> None:
        """Save configuration values from the UI controls."""
        # Save Server Source Selection
        preferences_controller.set(
            "SERVER_SOURCE",
            self.individual_source_combo.currentData() or "steam_api",
        )

        preferences_controller.set(
            "SERVER_PAGE_SIZE", self.server_page_size_spin.value()
        )
        preferences_controller.set("SERVER_MAX_PAGES", self.max_pages_spin.value())

        # Steam Options
        preferences_controller.set(
            "STEAM_EXCLUDE_EMPTY", self.steam_exclude_empty_checkbox.isChecked()
        )
        preferences_controller.set(
            "STEAM_SECURE_ONLY", self.steam_secure_only_checkbox.isChecked()
        )

        # BattleMetrics Options
        preferences_controller.set(
            "BATTLEMETRICS_MAX_SERVERS", self.battlemetrics_max_servers_spin.value()
        )
        preferences_controller.set(
            "BATTLEMETRICS_EXCLUDE_OFFLINE",
            self.bm_exclude_offline_checkbox.isChecked(),
        )
        preferences_controller.set(
            "BATTLEMETRICS_SORT_BY", self.bm_sort_combo.currentData()
        )
        preferences_controller.set(
            "BATTLEMETRICS_REGION",
            self.bm_region_combo.currentData(),
        )

        # A2S Query Options
        preferences_controller.set(
            "A2S_MAX_RETRIES",
            self.a2s_max_retries_spin.value(),
        )
        preferences_controller.set(
            "A2S_QUERY_TIMEOUT",
            self.a2s_query_timeout_spin.value(),
        )

    def reset_to_defaults(
        self, preferences_controller: "IPreferencesController"
    ) -> None:
        """Reset all settings to their default values."""
        # Use preferences_controller parameter to avoid unused parameter warning
        _ = preferences_controller

        # Reset Server Source Selection
        default_index = self.individual_source_combo.findData(
            DefaultConfig.SERVER_SOURCE
        )
        self.individual_source_combo.setCurrentIndex(
            default_index if default_index >= 0 else 0
        )
        self._on_server_source_changed(self.individual_source_combo.currentIndex())

        self.server_page_size_spin.setValue(DefaultConfig.SERVER_PAGE_SIZE)
        self.max_pages_spin.setValue(DefaultConfig.SERVER_MAX_PAGES)

        # Steam Defaults
        self.steam_exclude_empty_checkbox.setChecked(DefaultConfig.STEAM_EXCLUDE_EMPTY)
        self.steam_secure_only_checkbox.setChecked(DefaultConfig.STEAM_SECURE_ONLY)

        # BattleMetrics Defaults
        self.battlemetrics_max_servers_spin.setValue(
            DefaultConfig.BATTLEMETRICS_MAX_SERVERS
        )
        self.bm_exclude_offline_checkbox.setChecked(
            DefaultConfig.BATTLEMETRICS_EXCLUDE_OFFLINE
        )
        self.bm_sort_combo.setCurrentIndex(
            self.bm_sort_combo.findData(DefaultConfig.BATTLEMETRICS_SORT_BY)
        )
        self.bm_region_combo.setCurrentIndex(
            self.bm_region_combo.findData(DefaultConfig.BATTLEMETRICS_REGION)
        )

        # A2S Defaults
        self.a2s_max_retries_spin.setValue(DefaultConfig.A2S_MAX_RETRIES)
        self.a2s_query_timeout_spin.setValue(TimeoutConfig.A2S_QUERY_TIMEOUT)
