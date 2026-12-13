"""Mod Settings Page.

This module provides the mod settings page for DayZQt,
containing mod management and update configuration options.
"""

from typing import TYPE_CHECKING, Any, ClassVar

from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from core.config.app_config import AppConfig
from core.config.default_config import DefaultConfig
from core.i18n import _
from core.utils.game_app_id import APP_ID_EDITABLE_PREF
from core.utils.preference_values import pref_int
from core.utils.safe_logging import get_safe_logger

from ...common.base_settings_page import BaseSettingsPage

logger = get_safe_logger(__name__)

if TYPE_CHECKING:
    from PyQt6.QtWidgets import QLineEdit

    from core.interfaces.infrastructure_interfaces import IPreferencesController


class ModSettingsPage(BaseSettingsPage):
    """Mod Settings Page Widget.

    Provides configuration options for mod management including:
    - Mod update behavior (auto-update, update on launch).
    - Mod cache management (enable/disable, TTL configuration).
    - Steam Workshop App ID configuration.
    - Mod download and installation preferences.

    The page integrates with the preferences controller for persistent storage
    and provides tooltips for user guidance.

    Attributes:
        preferences_controller: Controller for reading/writing configuration values.
        mod_cache_checkbox: Toggle for mod cache enable/disable.
        cache_ttl_combo: Combo box for cache TTL duration selection.
        app_id_edit: Line edit for Steam Workshop App ID.
        cache_ttl_label: Label for cache TTL combo box.

    """

    mod_cache_checkbox: "QCheckBox"
    cache_ttl_combo: "QComboBox"
    app_id_edit: "QLineEdit"
    app_id_checkbox: "QCheckBox"
    cache_ttl_label: "QLabel"

    # Static TTL options offered by the combo, in seconds (index-ordered).
    _TTL_OPTIONS: ClassVar[tuple[int, ...]] = (3600, 7200, 21600)

    def __init__(
        self,
        preferences_controller: "IPreferencesController",
        mods_cache_service: Any = None,
        parent: QWidget | None = None,
    ) -> None:
        """Initialize the ModSettingsPage."""
        self.preferences_controller = preferences_controller
        self._mods_cache_service = mods_cache_service
        super().__init__(parent)

    def _toggle_app_id_edit(self, enabled: bool) -> None:
        """Enable or lock the Game AppID line edit.

        Args:
            enabled: Whether the AppID field should be editable.

        """
        self.app_id_edit.setEnabled(enabled)
        if not enabled:
            # Lock the field: persist the default and clear any custom value
            # shown in the UI so a stale value cannot leak without intent.
            self.app_id_edit.setText(DefaultConfig.GAME_APP_ID)

    def _get_description(self) -> str:
        """Get the description for mod settings page."""
        return _(
            "Configure mod management preferences and cache options.\n"
            "Control update behavior and storage settings for workshop mods."
        )

    def _setup_specific_settings(self, form_layout: QFormLayout) -> None:
        """Set up specific mod settings."""
        # Cache Management section
        cache_group = QGroupBox(_("Mod Data Caching"))
        cache_layout = QVBoxLayout(cache_group)

        # Mod details cache toggle
        self.mod_cache_checkbox = QCheckBox(_("Enable Mod Details Cache"))
        self.mod_cache_checkbox.setChecked(True)
        self.mod_cache_checkbox.setToolTip(
            _(
                "<b>Enable Mod Details Cache</b><br><br>"
                "Stores mod information (name, author, etc.) from the Steam Workshop locally.<br>"
                "This significantly improves performance and reduces the number of requests sent to the Steam API.<br><br>"
                "<b>Benefits:</b><br>"
                "• Faster loading of mod lists.<br>"
                "• Reduces the chance of hitting Steam API rate limits.<br><br>"
                "<i>It is highly recommended to keep this enabled for the best experience.</i>"
            )
        )
        cache_layout.addWidget(self.mod_cache_checkbox)

        # Cache TTL setting
        self.cache_ttl_label = QLabel(_("Cache Time-to-Live (TTL):"))
        cache_layout.addWidget(self.cache_ttl_label)

        # Cache TTL selection
        self.cache_ttl_combo = self.create_combobox()
        self.cache_ttl_combo.addItems(
            [
                _("1 hour - Faster updates, more API calls"),
                _("2 hours - Balanced performance (default)"),
                _("6 hours - Maximum performance, less updates"),
            ]
        )
        for ttl_index, ttl_seconds in enumerate(self._TTL_OPTIONS):
            self.cache_ttl_combo.setItemData(ttl_index, ttl_seconds)
        self.cache_ttl_combo.setToolTip(
            _(
                "<b>Cache Time-to-Live (TTL)</b><br><br>"
                "How long mod details are stored before being automatically refreshed.<br><br>"
                "<b>Options:</b><br>"
                "• <b>1 hour:</b> Good for when you are actively modding and need frequent updates.<br>"
                "• <b>2 hours:</b> A good balance between performance and data freshness (recommended).<br>"
                "• <b>6 hours:</b> Best for performance if you play with a stable set of mods.<br><br>"
                "\u26a0\ufe0f Using 'Update Required Mods' in the Mod Manager will always fetch fresh data, ignoring the cache."
            )
        )
        cache_layout.addWidget(self.cache_ttl_combo)

        self.main_layout.addWidget(cache_group)

        # Advanced Settings section
        advanced_group = QGroupBox(_("Advanced Settings"))
        advanced_layout = QVBoxLayout(advanced_group)

        # Warning label
        warning_label = QLabel(
            _(
                "\u26a0\ufe0f These settings are for advanced users only.\n"
                "Changing them may affect mod compatibility."
            )
        )
        warning_label.setWordWrap(True)
        advanced_layout.addWidget(warning_label)

        # Game AppID setting (experimental / opt-in)
        app_id_form = self.create_form_layout()
        self.app_id_edit = self.create_lineedit()
        self.app_id_edit.setText(
            self.preferences_controller.get(
                DefaultConfig.GAME_APP_ID, DefaultConfig.GAME_APP_ID
            )
        )

        # Opt-in checkbox: only editable when checked (defaults to False).
        self.app_id_checkbox = QCheckBox(_("Enable custom Game AppID (experimental)"))
        self.app_id_checkbox.setChecked(
            self.preferences_controller.get(APP_ID_EDITABLE_PREF, False)
        )
        self.app_id_edit.setEnabled(self.app_id_checkbox.isChecked())
        self.app_id_checkbox.stateChanged.connect(
            lambda: self._toggle_app_id_edit(self.app_id_checkbox.isChecked())
        )
        self.app_id_checkbox.setToolTip(
            _(
                "<b>Enable custom Game AppID (experimental)</b><br><br>"
                "When enabled, the Game AppID field above can be edited to target "
                "another Steam game that uses the Steam Workshop (e.g. DayZ: "
                "221100).<br><br>"
                "<b>Warning:</b> this option is experimental and the launcher has "
                "<b>not</b> been tested with other Steam games.<br>"
                "Only the Workshop mod download/subscription layer uses the AppID; "
                "maps, A2S <i>dayzquery</i> server queries, DayZ-specific launch "
                "flags and DayZ log paths remain DayZ-specific and will not work "
                "with another game.<br>"
                "A restart is recommended after enabling or changing the AppID."
            )
        )
        self.app_id_edit.setToolTip(self.app_id_checkbox.toolTip())

        app_id_form.addRow(self.app_id_checkbox)
        app_id_form.addRow(_("Game AppID:"), self.app_id_edit)
        advanced_layout.addLayout(app_id_form)

        self.main_layout.addWidget(advanced_group)

    def load_config(self, preferences_controller: "IPreferencesController") -> None:
        """Load configuration values into the UI controls.

        Args:
            preferences_controller: Controller for reading configuration values.

        """
        # Load cache settings
        mod_cache_enabled = preferences_controller.get(
            "mod_cache_enabled", DefaultConfig.MOD_CACHE_ENABLED
        )
        self.mod_cache_checkbox.setChecked(mod_cache_enabled)

        # Load cache TTL setting
        mod_cache_ttl = pref_int(
            preferences_controller, "mod_cache_ttl", DefaultConfig.MOD_CACHE_TTL
        )  # Default 2 hours
        # Drop any dynamic entry left by a previous load, then match the
        # stored TTL against the static options; an unknown value (set
        # outside this combo, e.g. via CLI) gets a fresh dynamic entry so
        # it survives the save round-trip instead of being rewritten to
        # the 2-hour default.
        while self.cache_ttl_combo.count() > len(self._TTL_OPTIONS):
            self.cache_ttl_combo.removeItem(self.cache_ttl_combo.count() - 1)
        ttl_index = self.cache_ttl_combo.findData(mod_cache_ttl)
        if ttl_index < 0:
            self.cache_ttl_combo.addItem(
                f'{_("Custom")} ({mod_cache_ttl})', mod_cache_ttl
            )
            ttl_index = self.cache_ttl_combo.count() - 1
        self.cache_ttl_combo.setCurrentIndex(ttl_index)

        # Load game AppID setting (experimental opt-in)
        app_id_editable = preferences_controller.get(
            APP_ID_EDITABLE_PREF, DefaultConfig.GAME_APP_ID_EDITABLE
        )
        self.app_id_checkbox.setChecked(app_id_editable)
        self.app_id_edit.setEnabled(app_id_editable)

        game_app_id = preferences_controller.get(
            DefaultConfig.GAME_APP_ID, DefaultConfig.GAME_APP_ID
        )
        self.app_id_edit.setText(game_app_id)

    def reset_to_defaults(
        self, preferences_controller: "IPreferencesController"
    ) -> None:
        """Reset all settings to their default values.

        Args:
            preferences_controller: Controller for writing configuration values.

        """
        # Use preferences_controller parameter to avoid unused parameter warning
        _ = preferences_controller

        self.mod_cache_checkbox.setChecked(DefaultConfig.MOD_CACHE_ENABLED)
        self.cache_ttl_combo.setCurrentIndex(1)  # Reset to 2 hours (default)
        self.app_id_checkbox.setChecked(DefaultConfig.GAME_APP_ID_EDITABLE)
        self.app_id_edit.setEnabled(DefaultConfig.GAME_APP_ID_EDITABLE)
        self.app_id_edit.setText(DefaultConfig.GAME_APP_ID)

    def save_config(self, preferences_controller: "IPreferencesController") -> None:
        """Save configuration values from the UI controls.

        Args:
            preferences_controller: Controller for writing configuration values.

        """
        # Save cache settings
        mod_cache_enabled = self.mod_cache_checkbox.isChecked()
        preferences_controller.set("mod_cache_enabled", mod_cache_enabled)

        # Clean up cache files if mod cache is disabled
        if not mod_cache_enabled:
            cache_dir = AppConfig.get_user_cache_dir()

            # Remove old JSON cache file
            cache_file = cache_dir / "mods_cache.json"
            if cache_file.exists():
                try:
                    cache_file.unlink()
                    logger.info("Removed mod cache file: %s", cache_file)
                except OSError as e:
                    logger.warning(
                        "Failed to remove mod cache file %s: %s", cache_file, e
                    )

            # Reset the SQLite cache through the live service so its schema
            # is recreated; unlinking the file directly would leave it
            # pointing at an empty database until restart.
            if self._mods_cache_service is not None:
                try:
                    self._mods_cache_service.reset()
                    logger.info("Reset mod cache database")
                except Exception as e:  # pylint: disable=broad-exception-caught
                    logger.warning("Failed to reset mod cache database: %s", e)
            else:
                # Remove new SQLite cache database and its WAL sidecars
                for suffix in ("", "-wal", "-shm"):
                    cache_db = cache_dir / f"mods.db{suffix}"
                    if cache_db.exists():
                        try:
                            cache_db.unlink()
                            logger.info("Removed mod cache file: %s", cache_db)
                        except OSError as e:
                            logger.warning(
                                "Failed to remove mod cache file %s: %s",
                                cache_db,
                                e,
                            )

        # Save cache TTL setting (item data carries the seconds value,
        # including a preserved custom TTL)
        ttl_value = self.cache_ttl_combo.currentData()
        if isinstance(ttl_value, int) and ttl_value > 0:
            preferences_controller.set("mod_cache_ttl", ttl_value)
        else:
            ttl_index = self.cache_ttl_combo.currentIndex()
            fallback_ttl = (
                self._TTL_OPTIONS[ttl_index]
                if 0 <= ttl_index < len(self._TTL_OPTIONS)
                else DefaultConfig.MOD_CACHE_TTL
            )
            preferences_controller.set("mod_cache_ttl", fallback_ttl)

        # Save game AppID setting (experimental opt-in)
        app_id_editable = self.app_id_checkbox.isChecked()
        preferences_controller.set(APP_ID_EDITABLE_PREF, app_id_editable)

        if app_id_editable:
            game_app_id = self.app_id_edit.text().strip()
        else:
            # Locked: never persist a custom AppID without explicit consent.
            game_app_id = DefaultConfig.GAME_APP_ID
            self.app_id_edit.setText(game_app_id)
            self.app_id_edit.setEnabled(False)
        preferences_controller.set(
            DefaultConfig.GAME_APP_ID,
            game_app_id if game_app_id else DefaultConfig.GAME_APP_ID,
        )
