"""General Settings Page.

This module provides the general settings page for DayZQt,
containing basic application settings and user preferences.
"""

from typing import TYPE_CHECKING

from PyQt6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from core.config.default_config import DefaultConfig
from core.i18n import LANGUAGE_CHOICES, _
from core.utils.preference_values import pref_int
from core.utils.safe_logging import get_safe_logger, set_redact_paths_setting

from ...common.base_settings_page import BaseSettingsPage

if TYPE_CHECKING:
    from core.interfaces.infrastructure_interfaces import IPreferencesController

logger = get_safe_logger(__name__)


class GeneralSettingsPage(BaseSettingsPage):
    """General Settings Page Widget.

    Provides configuration options for basic application settings including:
    - Player name used for DayZ servers.
    - Application log verbosity level and path redaction.
    - DayZ launch options (nosplash, skipintro, nolauncher).
    - Game performance settings (CPU count, extension threads, memory allocator).
    - Window options (custom title bar, geometry saving, Qt platform).

    All options are always visible and available for configuration.
    The page integrates with the preferences controller for persistent storage
    and provides tooltips for user guidance.

    Attributes:
        preferences_controller: Controller for reading/writing configuration values.
        player_name_edit: Line edit for the in-game player name.
        log_level_combo: Combo box for log verbosity level selection.
        log_redact_paths_checkbox: Toggle for sensitive path redaction in logs.
        custom_title_bar_checkbox: Toggle for custom themed title bar.
        save_geometry_checkbox: Toggle for window position/size persistence.
        qt_platform_combo: Combo box for Qt platform backend selection.
        language_combo: Combo box for UI language selection.
        nolauncher_checkbox: Toggle for -nolauncher flag.
        nosplash_checkbox: Toggle for -nosplash flag.
        skipintro_checkbox: Toggle for -skipintro flag.
        auto_connect_checkbox: Toggle for auto-connect after launch preparation.
        cpu_count_spin: Spin box for CPU core count allocation.
        exthreads_spin: Spin box for extension thread count.
        malloc_system_checkbox: Toggle for system memory allocator.
        winxp_checkbox: Toggle for Windows XP compatibility mode.
        nologs_checkbox: Toggle for game log file generation.
        clean_logs_checkbox: Toggle for deleting DayZ logs on launch.
        extra_params_edit: Line edit for additional launch parameters.

    """

    def __init__(
        self,
        preferences_controller: "IPreferencesController",
        parent: QWidget | None = None,
    ) -> None:
        """Initialize the GeneralSettingsPage."""
        self.preferences_controller = preferences_controller
        super().__init__(parent)

    def _get_description(self) -> str:
        """Get the description for general settings page."""
        return _(
            "Configure basic application settings and preferences.\n"
            "Set your player name, logging options, and UI preferences."
        )

    def _setup_specific_settings(self, form_layout: QFormLayout) -> None:
        """Set up specific general settings."""
        self.player_name_edit = self.create_lineedit()
        self.player_name_edit.setToolTip(
            _(
                "<b>Player Name</b><br><br>"
                "Sets the in-game name that will be visible to other players and on server lists.<br>"
                "If left empty, DayZ will use your default Steam profile name.<br><br>"
                "<i>Example: Survivor</i>"
            )
        )
        form_layout.addRow(_("Player Name:"), self.player_name_edit)

        self.log_level_combo = self.create_combobox()
        self.log_level_combo.addItems(["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"])
        self.log_level_combo.setToolTip(
            _(
                "<b>Log Level</b><br><br>"
                "Controls the amount of information written to the application's log file.<br>"
                "This is useful for troubleshooting issues.<br><br>"
                "<b>Levels:</b><br>"
                "• <b>DEBUG:</b> Detailed information, useful for developers.<br>"
                "• <b>INFO:</b> Standard operational messages (default).<br>"
                "• <b>WARNING:</b> Issues that don't prevent the app from running.<br>"
                "• <b>ERROR:</b> Problems that may prevent a feature from working.<br>"
                "• <b>CRITICAL:</b> Severe errors that could cause the application to crash.<br><br>"
                "<i>Changes take effect on application restart.</i>"
            )
        )
        form_layout.addRow(_("Log Level:"), self.log_level_combo)

        self.log_redact_paths_checkbox = QCheckBox(_("Redact Sensitive Paths in Logs"))
        self.log_redact_paths_checkbox.setChecked(True)
        self.log_redact_paths_checkbox.setEnabled(False)
        self.log_redact_paths_checkbox.setToolTip(
            _(
                "<b>Redact Sensitive Paths in Logs</b><br><br>"
                "Controls whether sensitive user information in log messages is sanitized:<br>"
                "• When <b>enabled</b> (default): User paths are replaced with ~ (e.g., /home/user becomes ~)<br>"
                "• When <b>disabled</b>: Full paths are logged (DEBUG mode only)<br><br>"
                "<b>Other sanitizations (always active):</b><br>"
                "• Steam IDs (7656...) → [USER_STEAM_ID]<br>"
                "• Deep paths (4+ segments) → [REDACTED_PATH]<br>"
                "• API keys, tokens, passwords, emails, phones → [REDACTED]<br><br>"
                "<b>Public info (never redacted):</b><br>"
                "• API URLs, server IPs, application paths (~/.config/dayzqt)<br><br>"
                "<b>Note:</b><br>"
                "• In non-DEBUG mode, this setting is always enabled for security.<br>"
                "• In DEBUG mode, you can disable it for troubleshooting.<br>"
                "<i>Default: Enabled</i>"
            )
        )
        form_layout.addRow(self.log_redact_paths_checkbox)

        # Connect signal to update checkbox state when log level changes
        self.log_level_combo.currentTextChanged.connect(self._on_log_level_changed)
        self.log_redact_paths_checkbox.toggled.connect(self._on_redact_paths_toggled)

        # Application UI section
        self.ui_group = QGroupBox(_("Application UI"))
        ui_layout = self.create_form_layout(self.ui_group)

        self.custom_title_bar_checkbox = QCheckBox(_("Use Custom Title Bar"))
        self.custom_title_bar_checkbox.setChecked(False)
        self.custom_title_bar_checkbox.setToolTip(
            _(
                "<b>Use Custom Title Bar</b><br><br>"
                "Enables a custom title bar that integrates with the application's theme.<br>"
                "The custom title bar provides a more modern look and feel.<br><br>"
                "<b>Note:</b><br>"
                "• When enabled, the native window title bar is replaced with a custom one.<br>"
                "• The custom title bar supports Dark, Light, and Native themes.<br>"
                "• Window controls (close, minimize, maximize) are provided by the custom title bar.<br>"
                "• Double-click on the title bar to maximize/restore the window.<br>"
                "• Drag the title bar to move the window.<br><br>"
                "<i>Changes take effect on application restart.</i>"
            )
        )
        ui_layout.addRow(self.custom_title_bar_checkbox)

        self.save_geometry_checkbox = QCheckBox(_("Save Window Geometry"))
        self.save_geometry_checkbox.setChecked(True)
        self.save_geometry_checkbox.setToolTip(
            _(
                "<b>Save Window Geometry</b><br><br>"
                "Save the window's position, size, and maximized state when closing the application.<br>"
                "The window will be restored to its last position and size on the next launch.<br><br>"
                "<b>Note:</b><br>"
                "• When enabled, the window will reopen in the same position and size.<br>"
                "• When disabled, the window will open in the default position and size.<br>"
                "• This setting applies to the main window only.<br><br>"
                "<i>Changes take effect immediately.</i>"
            )
        )
        ui_layout.addRow(self.save_geometry_checkbox)

        self.qt_platform_label = QLabel(_("Qt Platform:"))

        self.qt_platform_combo = self.create_combobox()
        self.qt_platform_combo.addItems(["auto", "xcb", "wayland"])
        self.qt_platform_combo.setToolTip(
            _(
                "<b>Qt Platform</b><br><br>"
                "Select the Qt platform backend for window rendering.<br><br>"
                "<b>Options:</b><br>"
                "• <b>auto</b>: Let Qt automatically select the best platform (default).<br>"
                "• <b>xcb</b>: Use X11/XCB backend (good for traditional X11 setups).<br>"
                "• <b>wayland</b>: Use Wayland backend (required for Wayland compositors).<br><br>"
                "<b>Note:</b><br>"
                "• Changes require a full application restart.<br>"
                "• On hybrid systems, 'auto' usually works best.<br>"
                "• If experiencing display issues, try switching between xcb and wayland.<br><br>"
                "<i>Default: auto</i>"
            )
        )
        ui_layout.addRow(self.qt_platform_label, self.qt_platform_combo)

        self.language_label = QLabel(_("Language:"))

        self.language_combo = self.create_combobox()
        self.language_combo.addItem(_("System default"), "")
        for language in LANGUAGE_CHOICES:
            self.language_combo.addItem(language.native_name, language.code)
        self.language_combo.setToolTip(
            _(
                "<b>Language</b><br><br>"
                "Select the language used for the application interface.<br>"
                "'System default' follows your operating system locale.<br><br>"
                "<i>Changes take effect on application restart.</i>"
            )
        )
        ui_layout.addRow(self.language_label, self.language_combo)

        self.main_layout.addWidget(self.ui_group)

        # DayZ Launch Options section
        launch_group = QGroupBox(_("DayZ Launch Options"))
        launch_layout = self.create_form_layout(launch_group)

        self.nolauncher_checkbox = QCheckBox(_("Disable Steam Launcher (-nolauncher)"))
        self.nolauncher_checkbox.setChecked(True)
        self.nolauncher_checkbox.setToolTip(
            _(
                "<b>Disable Steam Launcher (-nolauncher)</b><br><br>"
                "Skips the official DayZQt and starts the game directly.<br>"
                "This is recommended for a faster startup and to avoid potential conflicts with this launcher.<br><br>"
                "<i>Uncheck only if you need to use a feature from the official launcher before the game starts.</i>"
            )
        )
        launch_layout.addRow(self.nolauncher_checkbox)

        self.nosplash_checkbox = QCheckBox(_("Skip Splash Screen (-nosplash)"))
        self.nosplash_checkbox.setChecked(True)
        self.nosplash_checkbox.setToolTip(
            _(
                "<b>Skip Splash Screen (-nosplash)</b><br><br>"
                "Skips the introductory splash screens when the game loads.<br>"
                "This helps you get to the main menu faster.<br><br>"
                "<i>A purely cosmetic change for quicker startup.</i>"
            )
        )
        launch_layout.addRow(self.nosplash_checkbox)

        self.skipintro_checkbox = QCheckBox(_("Skip Intro Videos (-skipintro)"))
        self.skipintro_checkbox.setChecked(True)
        self.skipintro_checkbox.setToolTip(
            _(
                "<b>Skip Intro Videos (-skipintro)</b><br><br>"
                "Skips the cinematic intro videos at the start of the game.<br>"
                "This significantly speeds up the time it takes to get to the main menu.<br><br>"
                "<i>Recommended for players who launch the game frequently.</i>"
            )
        )
        launch_layout.addRow(self.skipintro_checkbox)

        self.auto_connect_checkbox = QCheckBox(
            _("Auto-connect when launch preparation completes")
        )
        self.auto_connect_checkbox.setChecked(False)
        self.auto_connect_checkbox.setToolTip(
            _(
                "<b>Auto-Connect When Ready</b><br><br>"
                "Automatically launches the game and connects to the selected server "
                "as soon as the launch preparation completes.<br><br>"
                "<b>Note:</b><br>"
                "• When enabled, clicking '\U0001f3ae Play DayZ' handles everything in one step.<br>"
                "• When disabled, you review the launch plan and click "
                "'\U0001f680 Connect to Server' yourself.<br><br>"
                "<i>Default: Disabled</i>"
            )
        )
        launch_layout.addRow(self.auto_connect_checkbox)

        self.main_layout.addWidget(launch_group)

        # Game Performance section
        perf_group = QGroupBox(_("Game Performance"))
        perf_layout = self.create_form_layout(perf_group)

        # CPU-related settings
        self.cpu_count_spin = self.create_spinbox()
        self.cpu_count_spin.setRange(0, 32)
        self.cpu_count_spin.setValue(0)  # 0 means auto-detect
        self.cpu_count_spin.setSpecialValueText(_("Auto"))
        self.cpu_count_spin.setToolTip(
            _(
                "<b>CPU Core Count (-cpuCount)</b><br><br>"
                "Specifies the number of CPU cores the game should use.<br>"
                "Set to 'Auto' to let the game decide, which is usually best.<br><br>"
                "<b>When to change:</b><br>"
                "• If you experience stuttering, try setting this to the number of physical cores on your CPU (e.g., 6 or 8).<br>"
                "• Do not count hyper-threaded/virtual cores."
            )
        )
        perf_layout.addRow(_("CPU Core Count:"), self.cpu_count_spin)

        self.exthreads_spin = self.create_spinbox()
        self.exthreads_spin.setRange(1, 16)
        self.exthreads_spin.setValue(7)  # Recommended value
        self.exthreads_spin.setToolTip(
            _(
                "<b>Extension Threads (-exThreads)</b><br><br>"
                "Configures threading for game data loading (files, textures, geometry).<br>"
                "The value is a bitmask, and <b>7</b> is the optimal setting for almost all modern CPUs.<br><br>"
                "<b>Why 7?</b><br>"
                "It enables three dedicated loading threads (1+2+4), which is the most the game engine is designed to use effectively.<br>"
                "Using more threads will not improve performance and can even cause issues.<br><br>"
                "<i>It is highly recommended to leave this at 7.</i>"
            )
        )
        perf_layout.addRow(_("Extension Threads:"), self.exthreads_spin)

        # Thread-related options under Extension Threads
        thread_options_widget = QWidget()
        thread_options_layout = QVBoxLayout(thread_options_widget)
        thread_options_layout.setContentsMargins(0, 0, 0, 0)

        self.malloc_system_checkbox = QCheckBox(
            _("System Memory Allocator (-malloc=system)")
        )
        self.malloc_system_checkbox.setChecked(False)
        self.malloc_system_checkbox.setToolTip(
            _(
                "<b>System Memory Allocator (-malloc=system)</b><br><br>"
                "Forces the game to use the operating system's default memory allocator instead of its own.<br><br>"
                "<b>When to use:</b><br>"
                "• Try enabling this if you experience frequent crashes related to memory.<br>"
                "• It can sometimes improve stability on certain system configurations.<br><br>"
                "<i>Keep disabled unless you are troubleshooting crashes.</i>"
            )
        )
        thread_options_layout.addWidget(self.malloc_system_checkbox)

        self.winxp_checkbox = QCheckBox(_("Windows XP Compatibility (-winxp)"))
        self.winxp_checkbox.setChecked(False)
        self.winxp_checkbox.setToolTip(
            _(
                "<b>Windows XP Compatibility (-winxp)</b><br><br>"
                "This is a legacy option and should not be used on modern systems.<br>"
                "It can cause more problems than it solves.<br><br>"
                "<i>Only consider this as a last resort on very old hardware.</i>"
            )
        )
        thread_options_layout.addWidget(self.winxp_checkbox)

        perf_layout.addRow(thread_options_widget)

        # Performance checkboxes
        self.nologs_checkbox = QCheckBox(_("Disable Game Logs (-nologs)"))
        self.nologs_checkbox.setChecked(False)
        self.nologs_checkbox.setToolTip(
            _(
                "<b>Disable Game Logs (-nologs)</b><br><br>"
                "Prevents the game from writing log files to your disk during gameplay.<br>"
                "This can provide a minor performance boost by reducing disk I/O.<br><br>"
                "<b>Note:</b><br>"
                "Disabling logs makes it much harder to diagnose crashes or other issues.<br>"
                "This launcher's logs are not affected."
            )
        )
        perf_layout.addRow(self.nologs_checkbox)

        # Clean DayZ logs on launch
        self.clean_logs_checkbox = QCheckBox(
            _("Clean DayZ logs on launch (AppData\\Local\\DayZ)")
        )
        self.clean_logs_checkbox.setChecked(False)
        self.clean_logs_checkbox.setToolTip(
            _(
                "<b>Clean DayZ Logs on Launch</b><br><br>"
                "Automatically deletes DayZ client log files (*.rpt, *.mdmp, *.log) "
                "from the DayZ logs folder before the game starts.<br>"
                "This prevents the folder from growing with old crash dumps and logs.<br><br>"
                "<b>Note:</b><br>"
                "• On Windows this targets %LOCALAPPDATA%\\DayZ.<br>"
                "• On Linux (Proton) this targets the game's Proton prefix "
                "(compatdata/221100/.../steamuser/AppData/Local/DayZ).<br>"
                "<i>Default: Disabled</i>"
            )
        )
        perf_layout.addRow(self.clean_logs_checkbox)

        # Extra Parameters field in Performance section
        self.extra_params_label = QLabel(_("Additional launch parameters:"))

        self.extra_params_edit = self.create_lineedit()
        self.extra_params_edit.setPlaceholderText(_("e.g., -maxMem=8192 -maxVRAM=4096"))
        self.extra_params_edit.setToolTip(
            _(
                "<b>Additional Launch Parameters</b><br><br>"
                "Enter any other command-line parameters to pass to the DayZ executable.<br>"
                "Use this for advanced tuning or options not available in the UI.<br><br>"
                "<b>Common Examples:</b><br>"
                "• <b>-maxMem=8192</b> (Limits RAM usage to 8GB)<br>"
                "• <b>-maxVRAM=4096</b> (Limits Video RAM usage to 4GB)<br>"
                "• <b>-hugepages</b> (May improve performance on Linux)<br><br>"
                "<i>Separate parameters with spaces. Do not add parameters already managed by the checkboxes above.</i>"
            )
        )
        perf_layout.addRow(self.extra_params_label, self.extra_params_edit)

        self.main_layout.addWidget(perf_group)

    def _on_log_level_changed(self, level: str) -> None:
        """Handle log level change to update path redaction checkbox state."""
        is_debug_mode = level == "DEBUG"
        self.log_redact_paths_checkbox.setEnabled(is_debug_mode)

        # Update the sanitization setting based on log level and checkbox state
        effective_redact = (
            not is_debug_mode
        ) or self.log_redact_paths_checkbox.isChecked()
        set_redact_paths_setting(effective_redact)

    def _on_redact_paths_toggled(self, checked: bool) -> None:
        """Apply the sanitization setting when the checkbox is toggled.

        Only reachable in DEBUG mode (the checkbox is disabled otherwise),
        where the user controls whether sensitive paths are redacted.
        """
        is_debug_mode = self.log_level_combo.currentText() == "DEBUG"
        set_redact_paths_setting((not is_debug_mode) or checked)

    def _select_qt_platform(self, qt_platform: str) -> None:
        """Select the Qt platform combo entry matching ``qt_platform``.

        Falls back to the first entry (``auto``) when the configured value
        is not in the list, since the combo is not editable and
        ``setCurrentText`` would silently leave the previous selection.

        Args:
            qt_platform: Configured Qt platform value.

        """
        index = self.qt_platform_combo.findText(qt_platform)
        if index >= 0:
            self.qt_platform_combo.setCurrentIndex(index)
        else:
            logger.warning(
                "Unrecognized QT_PLATFORM value %r, falling back to 'auto'",
                qt_platform,
            )
            self.qt_platform_combo.setCurrentIndex(0)

    def load_config(self, preferences_controller: "IPreferencesController") -> None:
        """Load configuration values into the UI controls.

        Args:
            preferences_controller: Controller for reading configuration values.

        """
        self.player_name_edit.setText(
            preferences_controller.get("PLAYER_NAME", DefaultConfig.PLAYER_NAME)
        )
        self.extra_params_edit.setText(
            preferences_controller.get(
                "EXTRA_LAUNCH_PARAMS", DefaultConfig.EXTRA_LAUNCH_PARAMS
            )
        )
        # Block signals during the programmatic update so it does not
        # re-trigger _on_log_level_changed (which would redundantly set
        # the redaction state). The explicit call below is the single
        # source of truth for the redaction setting on load.
        self.log_level_combo.blockSignals(True)
        self.log_level_combo.setCurrentText(
            preferences_controller.get("LOG_LEVEL", DefaultConfig.LOG_LEVEL)
        )
        self.log_level_combo.blockSignals(False)
        current_log_level = self.log_level_combo.currentText()

        log_redact_paths = preferences_controller.get(
            "LOG_REDACT_PATHS", DefaultConfig.LOG_REDACT_PATHS
        )
        # Block signals so the programmatic update does not re-trigger
        # _on_redact_paths_toggled; the explicit call below owns the state.
        self.log_redact_paths_checkbox.blockSignals(True)
        self.log_redact_paths_checkbox.setChecked(log_redact_paths)
        self.log_redact_paths_checkbox.blockSignals(False)

        # Enable the checkbox only in DEBUG mode for user control
        # In non-DEBUG mode, sanitization is always enabled for security
        is_debug_mode = current_log_level == "DEBUG"
        self.log_redact_paths_checkbox.setEnabled(is_debug_mode)

        # Update the sanitization setting based on log level and checkbox state
        # In non-DEBUG mode, sanitization is always enabled for security
        effective_redact = (not is_debug_mode) or log_redact_paths
        set_redact_paths_setting(effective_redact)

        # Load Application UI options
        self.custom_title_bar_checkbox.setChecked(
            preferences_controller.get(
                "USE_CUSTOM_TITLE_BAR", DefaultConfig.USE_CUSTOM_TITLE_BAR
            )
        )

        self.save_geometry_checkbox.setChecked(
            preferences_controller.get(
                "SAVE_WINDOW_GEOMETRY", DefaultConfig.SAVE_WINDOW_GEOMETRY
            )
        )

        # Load Qt Platform setting
        qt_platform = preferences_controller.get(
            "QT_PLATFORM", DefaultConfig.QT_PLATFORM
        )
        self._select_qt_platform(qt_platform)

        # Load Language setting
        language = preferences_controller.get("LANGUAGE", DefaultConfig.LANGUAGE)
        language_index = self.language_combo.findData(language)
        if language_index >= 0:
            self.language_combo.setCurrentIndex(language_index)

        # Load DayZ Launch Options
        self.nolauncher_checkbox.setChecked(
            preferences_controller.get(
                "UI_OPTION_NOLAUNCHER", DefaultConfig.UI_OPTION_NOLAUNCHER
            )
        )
        self.nosplash_checkbox.setChecked(
            preferences_controller.get(
                "UI_OPTION_NOSPLASH", DefaultConfig.UI_OPTION_NOSPLASH
            )
        )
        self.skipintro_checkbox.setChecked(
            preferences_controller.get(
                "UI_OPTION_SKIPINTRO", DefaultConfig.UI_OPTION_SKIPINTRO
            )
        )
        self.auto_connect_checkbox.setChecked(
            preferences_controller.get(
                "AUTO_CONNECT_WHEN_READY", DefaultConfig.AUTO_CONNECT_WHEN_READY
            )
        )

        # Load Game Performance Options
        self.cpu_count_spin.setValue(
            pref_int(
                preferences_controller,
                "PERF_OPTION_CPU_COUNT",
                DefaultConfig.PERF_OPTION_CPU_COUNT,
            )
        )
        self.exthreads_spin.setValue(
            pref_int(
                preferences_controller,
                "PERF_OPTION_EXTHREADS",
                DefaultConfig.PERF_OPTION_EXTHREADS,
            )
        )
        self.malloc_system_checkbox.setChecked(
            preferences_controller.get(
                "PERF_OPTION_MALLOC_SYSTEM", DefaultConfig.PERF_OPTION_MALLOC_SYSTEM
            )
        )
        self.winxp_checkbox.setChecked(
            preferences_controller.get(
                "PERF_OPTION_WINXP", DefaultConfig.PERF_OPTION_WINXP
            )
        )
        self.nologs_checkbox.setChecked(
            preferences_controller.get(
                "PERF_OPTION_NOLOGS", DefaultConfig.PERF_OPTION_NOLOGS
            )
        )
        self.clean_logs_checkbox.setChecked(
            preferences_controller.get(
                "CLEAN_DAYZ_LOGS_ON_LAUNCH", DefaultConfig.CLEAN_DAYZ_LOGS_ON_LAUNCH
            )
        )

    def save_config(self, preferences_controller: "IPreferencesController") -> None:
        """Save configuration values from the UI controls.

        Args:
            preferences_controller: Controller for writing configuration values.

        """
        preferences_controller.set("PLAYER_NAME", self.player_name_edit.text())
        preferences_controller.set("EXTRA_LAUNCH_PARAMS", self.extra_params_edit.text())
        preferences_controller.set("LOG_LEVEL", self.log_level_combo.currentText())
        preferences_controller.set(
            "LOG_REDACT_PATHS", self.log_redact_paths_checkbox.isChecked()
        )

        # Save DayZ Launch Options
        preferences_controller.set(
            "UI_OPTION_NOLAUNCHER", self.nolauncher_checkbox.isChecked()
        )
        preferences_controller.set(
            "UI_OPTION_NOSPLASH", self.nosplash_checkbox.isChecked()
        )
        preferences_controller.set(
            "UI_OPTION_SKIPINTRO", self.skipintro_checkbox.isChecked()
        )
        preferences_controller.set(
            "AUTO_CONNECT_WHEN_READY", self.auto_connect_checkbox.isChecked()
        )

        # Save Game Performance Options
        preferences_controller.set("PERF_OPTION_CPU_COUNT", self.cpu_count_spin.value())
        preferences_controller.set("PERF_OPTION_EXTHREADS", self.exthreads_spin.value())
        preferences_controller.set(
            "PERF_OPTION_MALLOC_SYSTEM", self.malloc_system_checkbox.isChecked()
        )
        preferences_controller.set("PERF_OPTION_WINXP", self.winxp_checkbox.isChecked())
        preferences_controller.set(
            "PERF_OPTION_NOLOGS", self.nologs_checkbox.isChecked()
        )
        preferences_controller.set(
            "CLEAN_DAYZ_LOGS_ON_LAUNCH", self.clean_logs_checkbox.isChecked()
        )

        # Save Application UI options
        preferences_controller.set(
            "USE_CUSTOM_TITLE_BAR", self.custom_title_bar_checkbox.isChecked()
        )
        preferences_controller.set(
            "SAVE_WINDOW_GEOMETRY", self.save_geometry_checkbox.isChecked()
        )

        # Save Qt Platform setting
        preferences_controller.set("QT_PLATFORM", self.qt_platform_combo.currentText())

        # Save Language setting
        preferences_controller.set("LANGUAGE", self.language_combo.currentData() or "")

    def reset_to_defaults(
        self, preferences_controller: "IPreferencesController"
    ) -> None:
        """Reset all settings to their default values.

        Args:
            preferences_controller: Controller for writing configuration values.

        """
        _ = preferences_controller
        self.player_name_edit.setText(DefaultConfig.PLAYER_NAME)
        self.extra_params_edit.setText(DefaultConfig.EXTRA_LAUNCH_PARAMS)
        self.log_level_combo.setCurrentText(DefaultConfig.LOG_LEVEL)
        self.log_redact_paths_checkbox.setChecked(DefaultConfig.LOG_REDACT_PATHS)

        # Reset DayZ Launch Options
        self.nolauncher_checkbox.setChecked(DefaultConfig.UI_OPTION_NOLAUNCHER)
        self.nosplash_checkbox.setChecked(DefaultConfig.UI_OPTION_NOSPLASH)
        self.skipintro_checkbox.setChecked(DefaultConfig.UI_OPTION_SKIPINTRO)
        self.auto_connect_checkbox.setChecked(DefaultConfig.AUTO_CONNECT_WHEN_READY)

        # Reset Game Performance Options
        self.cpu_count_spin.setValue(DefaultConfig.PERF_OPTION_CPU_COUNT)
        self.exthreads_spin.setValue(DefaultConfig.PERF_OPTION_EXTHREADS)
        self.malloc_system_checkbox.setChecked(DefaultConfig.PERF_OPTION_MALLOC_SYSTEM)
        self.winxp_checkbox.setChecked(DefaultConfig.PERF_OPTION_WINXP)
        self.nologs_checkbox.setChecked(DefaultConfig.PERF_OPTION_NOLOGS)
        self.clean_logs_checkbox.setChecked(DefaultConfig.CLEAN_DAYZ_LOGS_ON_LAUNCH)

        # Reset Application UI options
        self.custom_title_bar_checkbox.setChecked(DefaultConfig.USE_CUSTOM_TITLE_BAR)
        self.save_geometry_checkbox.setChecked(DefaultConfig.SAVE_WINDOW_GEOMETRY)

        # Reset Qt Platform setting
        self._select_qt_platform(DefaultConfig.QT_PLATFORM)

        # Reset Language setting
        language_index = self.language_combo.findData(DefaultConfig.LANGUAGE)
        if language_index >= 0:
            self.language_combo.setCurrentIndex(language_index)

    def validate_inputs(self) -> list[str]:
        """Validate user inputs and return list of error messages.

        Returns:
            List of error messages (empty if no errors).

        """
        errors = []

        player_name = self.player_name_edit.text().strip()
        if player_name and len(player_name) > 32:
            errors.append(_("Player name must be 32 characters or less"))

        extra_params = self.extra_params_edit.text().strip()
        if extra_params and len(extra_params) > 256:
            errors.append(
                _("Additional launch parameters must be 256 characters or less")
            )

        # Validate launch parameters for dangerous characters
        if extra_params:
            dangerous_chars = [
                ";",
                "&",
                "|",
                "$",
                "(",
                ")",
                "{",
                "}",
                "[",
                "]",
                "<",
                ">",
                "`",
            ]
            found_dangerous = [c for c in dangerous_chars if c in extra_params]
            if found_dangerous:
                errors.append(
                    _(
                        "Launch parameters contain potentially dangerous characters: {}"
                    ).format(", ".join(found_dangerous))
                )

        return errors

    def get_sanitized_inputs(self) -> dict[str, str]:
        """Get sanitized versions of user inputs for safe display/storage.

        Returns:
            Dictionary with sanitized input values.

        """
        from ...common.input_validator import InputValidator

        return {
            "player_name": InputValidator.sanitize_for_display(
                self.player_name_edit.text()
            ),
            "extra_params": InputValidator.sanitize_for_display(
                self.extra_params_edit.text()
            ),
        }
