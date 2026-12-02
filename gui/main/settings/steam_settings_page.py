"""Steam Settings Page.

This module provides the Steam settings page for DayZQt,
containing configuration for Steam integration, authentication, and paths.
"""

from pathlib import Path
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QThreadPool, QTimer
from PyQt6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QPushButton,
    QWidget,
)

from core.config.default_config import DefaultConfig
from core.i18n import _
from core.interfaces.infrastructure_interfaces import (
    IPathAutoDetector,
    IPreferencesController,
)
from core.utils.safe_logging import get_safe_logger

from ...common.background_worker import Worker
from ...common.base_settings_page import BaseSettingsPage

if TYPE_CHECKING:
    pass

# Config key constants for Steam settings
USER_STEAM_ID = "USER_STEAM_ID"
STEAM_PATH = "STEAM_PATH"
STEAMAPPS_PATH = "STEAMAPPS_PATH"
GAME_PATH = "GAME_PATH"

logger = get_safe_logger(__name__)


class SteamSettingsPage(BaseSettingsPage):
    """Steam Settings Page Widget.

    Provides comprehensive configuration options for Steam integration:
    - Steam ID for API features and ownership verification.
    - Steam installation paths (main directory, steamapps, DayZ game directory).
    - Launch behavior options (direct launch, Steam output display).

    The page handles complex Steam path detection and validation,
    with user-friendly file browser dialogs for path selection.
    Paths are auto-detected but can be overridden manually.

    Attributes:
        preferences_controller: Controller for reading/writing configuration values.
        steam_id_edit: Line edit for SteamID64 identifier.
        steam_path_edit: Line edit for Steam installation directory.
        steamapps_path_edit: Line edit for steamapps directory.
        dayz_path_edit: Line edit for DayZ game directory.
        use_direct_launch_checkbox: Toggle for bypassing Steam confirmation dialog.
        show_steam_output_checkbox: Toggle for displaying Steam logs in DayZQt.

    """

    def __init__(
        self,
        preferences_controller: "IPreferencesController",
        gui_bridge_service: Any = None,
        path_auto_detector: IPathAutoDetector | None = None,
        parent: QWidget | None = None,
    ) -> None:
        """Initialize the SteamSettingsPage."""
        self.preferences_controller = preferences_controller
        self._gui_bridge_service = gui_bridge_service
        self._path_auto_detector = path_auto_detector
        super().__init__(parent)

    def _get_description(self) -> str:
        """Get the description for Steam settings page."""
        return _("Configure Steam integration and installation paths.")

    def _setup_specific_settings(self, form_layout: QFormLayout) -> None:
        """Set up specific Steam settings."""
        # Steam Account section
        account_group = QGroupBox(_("Steam Account"))
        account_layout = self.create_form_layout(account_group)

        # Steam ID
        self.steam_id_edit = self.create_lineedit()
        self.steam_id_edit.setPlaceholderText(_("e.g., 76561198000000000"))
        self.steam_id_edit.setToolTip(
            _(
                "<b>SteamID64</b><br><br>"
                "Your unique 17-digit Steam identifier.<br>"
                "This is required for features that use the Steam API, such as verifying game ownership.<br><br>"
                "<b>How to find it:</b><br>"
                "1. Open your Steam profile.<br>"
                "2. Right-click anywhere and select 'Copy Page URL'.<br>"
                "3. Paste the URL into a tool like <a href='https://steamid.io/'>steamid.io</a> to find your SteamID64.<br><br>"
                "<i>It should start with '7656119'.</i>"
            )
        )
        account_layout.addRow(_("Steam ID:"), self.steam_id_edit)
        self.main_layout.addWidget(account_group)

        # Installation Paths section
        paths_group = QGroupBox(_("Installation Paths"))
        paths_layout = self.create_form_layout(paths_group)

        # Steam paths
        steam_path_layout = QHBoxLayout()
        self.steam_path_edit = self.create_lineedit()
        self._placeholder_timer = QTimer(self)
        self._placeholder_timer.setSingleShot(True)
        self._placeholder_timer.setInterval(400)
        self._placeholder_timer.timeout.connect(self._update_path_placeholders)
        self.steam_path_edit.textChanged.connect(self._on_steam_path_text_changed)
        self.steam_path_edit.setToolTip(
            _(
                "<b>Steam Directory</b><br><br>"
                "The main installation folder for your Steam client.<br>"
                "The launcher will attempt to auto-detect this, but you can set it manually if needed.<br><br>"
                "<b>Default Paths:</b><br>"
                "• <b>Windows:</b> C:\\Program Files (x86)\\Steam<br>"
                "• <b>Linux:</b> /home/<i>your_user</i>/.steam/steam<br><br>"
                "<i>This path is used to find your game libraries and workshop content.</i>"
            )
        )
        steam_path_layout.addWidget(self.steam_path_edit)

        steam_browse_button = QPushButton(_("Browse"))
        steam_browse_button.clicked.connect(self._on_browse_steam_path)
        steam_path_layout.addWidget(steam_browse_button)

        paths_layout.addRow(_("Steam Directory:"), steam_path_layout)

        steamapps_path_layout = QHBoxLayout()
        self.steamapps_path_edit = self.create_lineedit()
        self.steamapps_path_edit.setToolTip(
            _(
                "<b>Steamapps Directory</b><br><br>"
                "The folder where your games and workshop content are installed.<br>"
                "It's usually located inside your main Steam directory.<br><br>"
                "<b>When to set manually:</b><br>"
                "Set this path only if you have moved your `steamapps` folder to a different drive or a custom location.<br><br>"
                "<i>Leave empty to let the launcher find it automatically based on your Steam Directory.</i>"
            )
        )
        steamapps_path_layout.addWidget(self.steamapps_path_edit)

        steamapps_browse_button = QPushButton(_("Browse"))
        steamapps_browse_button.clicked.connect(self._on_browse_steamapps_path)
        steamapps_path_layout.addWidget(steamapps_browse_button)

        paths_layout.addRow(_("Steamapps Directory:"), steamapps_path_layout)

        # DayZ Game Path
        dayz_path_layout = QHBoxLayout()
        self.dayz_path_edit = self.create_lineedit()
        self.dayz_path_edit.setToolTip(
            _(
                "<b>DayZ Game Directory</b><br><br>"
                "The specific installation folder for DayZ.<br>"
                "It's usually located in `steamapps/common/DayZ`.<br><br>"
                "<b>When to set manually:</b><br>"
                "Set this path only if you have installed DayZ in a custom Steam library or a non-standard location.<br><br>"
                "<i>Leave empty to let the launcher find it automatically.</i>"
            )
        )
        dayz_path_layout.addWidget(self.dayz_path_edit)

        dayz_browse_button = QPushButton(_("Browse"))
        dayz_browse_button.clicked.connect(self._on_browse_dayz_path)
        dayz_path_layout.addWidget(dayz_browse_button)

        paths_layout.addRow(_("DayZ Game Directory:"), dayz_path_layout)
        self.main_layout.addWidget(paths_group)

        # Launch Behavior section
        launch_group = QGroupBox(_("Launch Behavior"))
        launch_layout = self.create_form_layout(launch_group)

        self.use_direct_launch_checkbox = QCheckBox(
            _("Use Direct Launch (Bypass Steam Confirmation)")
        )
        self.use_direct_launch_checkbox.setToolTip(
            _(
                "<b>Use Direct Launch</b><br><br>"
                "If enabled, the launcher will try to start DayZ by calling the Steam executable directly.<br>"
                "This usually bypasses the Steam security confirmation dialog ('Allow game launch?').<br><br>"
                "If disabled or if it fails, the launcher will fall back to the standard URL method (steam://run/), "
                "which uses the system's URL handler (e.g., xdg-open on Linux) and may trigger a confirmation popup.<br><br>"
                "<i>Default: Enabled</i>"
            )
        )
        launch_layout.addRow(self.use_direct_launch_checkbox)

        self.show_steam_output_checkbox = QCheckBox(_("Show Steam Output in DayZQt"))
        self.show_steam_output_checkbox.setChecked(False)
        self.show_steam_output_checkbox.setToolTip(
            _(
                "<b>Show Steam Output in DayZQt</b><br><br>"
                "If enabled, Steam client logs will appear interleaved with "
                "DayZQt logs.<br>"
                "This is useful for debugging Steam-specific issues.<br><br>"
                "<i>Default: Disabled (Steam output hidden)</i>"
            )
        )
        launch_layout.addRow(self.show_steam_output_checkbox)
        self.main_layout.addWidget(launch_group)

        self.main_layout.addStretch()

    def _on_browse_steam_path(self) -> None:
        """Browse for Steam installation directory."""
        path = QFileDialog.getExistingDirectory(
            self, _("Select Steam Directory"), self.steam_path_edit.text()
        )
        if path:
            self.steam_path_edit.setText(path)

    def _on_browse_steamapps_path(self) -> None:
        """Browse for Steamapps directory."""
        path = QFileDialog.getExistingDirectory(
            self,
            _("Select Steamapps Directory"),
            self.steamapps_path_edit.text(),
        )
        if path:
            self.steamapps_path_edit.setText(path)

    def _on_browse_dayz_path(self) -> None:
        """Browse for DayZ game directory."""
        path = QFileDialog.getExistingDirectory(
            self, _("Select DayZ Game Directory"), self.dayz_path_edit.text()
        )
        if path:
            self.dayz_path_edit.setText(path)

    def load_config(self, preferences_controller: "IPreferencesController") -> None:
        """Load configuration values into the UI controls.

        Args:
            preferences_controller: Controller for reading configuration values.

        """
        self.steam_id_edit.setText(
            preferences_controller.get(USER_STEAM_ID, DefaultConfig.USER_STEAM_ID)
        )
        self.steam_path_edit.blockSignals(True)
        self.steam_path_edit.setText(
            self._format_path_value(
                preferences_controller.get(STEAM_PATH, DefaultConfig.STEAM_PATH)
            )
        )
        self.steam_path_edit.blockSignals(False)
        self.steamapps_path_edit.setText(
            self._format_path_value(
                preferences_controller.get(STEAMAPPS_PATH, DefaultConfig.STEAMAPPS_PATH)
            )
        )
        self.dayz_path_edit.setText(
            self._format_path_value(
                preferences_controller.get(GAME_PATH, DefaultConfig.GAME_PATH)
            )
        )
        self.use_direct_launch_checkbox.setChecked(
            preferences_controller.get(
                "use_direct_launch", DefaultConfig.USE_DIRECT_LAUNCH
            )
        )
        self.show_steam_output_checkbox.setChecked(
            preferences_controller.get("show_steam_output", False)
        )
        self._update_path_placeholders()

    @staticmethod
    def _format_path_value(value: Any) -> str:
        """Format a stored path preference for display.

        ``None`` and the empty ``Path()`` sentinel both mean auto-detection
        and are displayed as an empty field.
        """
        if value is None:
            return ""
        if isinstance(value, Path):
            return "" if value == Path() else str(value)
        return str(value)

    def _update_path_placeholders(self) -> None:
        """Refresh grayed placeholders showing the auto-detected paths.

        Detection runs on a worker thread to avoid blocking the UI; the
        placeholders are applied when the result arrives. They are purely
        informational and are never saved.
        """
        detector = self._path_auto_detector
        if detector is None:
            return
        # The typed Steam path drives steamapps/DayZ detection.
        steam_path_text = self.steam_path_edit.text().strip()
        worker = Worker(
            self._detect_paths_tagged,
            steam_path_text,
            name="Path Detection",
        )
        worker.signals.result.connect(self._on_detected_paths_tagged)
        pool: QThreadPool | None = QThreadPool.globalInstance()
        if pool is not None:
            pool.start(worker)

    def _on_steam_path_text_changed(self, _text: str) -> None:
        """Schedule a debounced placeholder refresh on Steam path edits."""
        if self._path_auto_detector is None:
            return
        self._placeholder_timer.start()

    def _detect_paths_tagged(self, steam_path_text: str) -> tuple[str, dict[str, str]]:
        """Detect paths and tag the result with the input that produced it."""
        return steam_path_text, self._detect_paths(steam_path_text)

    def _on_detected_paths_tagged(self, tagged: tuple[str, dict[str, str]]) -> None:
        """Apply detected paths unless the Steam path changed since."""
        steam_path_text, detected = tagged
        if steam_path_text != self.steam_path_edit.text().strip():
            return
        self._on_detected_paths(detected)

    def _detect_paths(self, steam_path_text: str) -> dict[str, str]:
        """Resolve the effective installation paths (worker thread).

        Args:
            steam_path_text: User-entered Steam directory, or "" for
                auto-detection.

        Returns:
            Mapping of field key ("steam", "steamapps", "dayz") to the
            detected path, or "" when detection fails.
        """
        detector = self._path_auto_detector
        if detector is None:
            return {"steam": "", "steamapps": "", "dayz": ""}
        steam_path: Path | None
        if steam_path_text:
            steam_path = Path(steam_path_text)
        else:
            steam_path = detector.find_steam_path()
        steamapps_path = steam_path / "steamapps" if steam_path else None
        dayz_path = detector.find_dayz_path(steam_path) if steam_path else None
        return {
            "steam": str(steam_path) if steam_path else "",
            "steamapps": str(steamapps_path) if steamapps_path else "",
            "dayz": str(dayz_path) if dayz_path else "",
        }

    def _on_detected_paths(self, detected: dict[str, str]) -> None:
        """Apply detected paths as placeholders on the GUI thread."""
        for edit, key in (
            (self.steam_path_edit, "steam"),
            (self.steamapps_path_edit, "steamapps"),
            (self.dayz_path_edit, "dayz"),
        ):
            edit.setPlaceholderText(detected.get(key, ""))

    def save_config(self, preferences_controller: "IPreferencesController") -> None:
        """Save configuration values from the UI controls.

        Args:
            preferences_controller: Controller for writing configuration values.

        """
        # Validate and save Steam ID
        steam_id = self.steam_id_edit.text().strip()
        if steam_id and not self._validate_steam_id(steam_id):
            try:
                gui_bridge = self._gui_bridge_service
                if gui_bridge:
                    gui_bridge.show_warning(
                        _("Invalid Steam ID"),
                        _(
                            "Steam ID must be a 17-digit number "
                            "starting with 7656119."
                        ),
                        self,
                    )
            except (
                ImportError,
                AttributeError,
                RuntimeError,
            ) as e:
                logger.error("Failed to show Steam ID validation warning: %s", e)
            return
        preferences_controller.set(USER_STEAM_ID, steam_id)

        preferences_controller.set(STEAM_PATH, self.steam_path_edit.text().strip())
        preferences_controller.set(
            STEAMAPPS_PATH, self.steamapps_path_edit.text().strip()
        )
        preferences_controller.set(GAME_PATH, self.dayz_path_edit.text().strip())
        preferences_controller.set(
            "use_direct_launch", self.use_direct_launch_checkbox.isChecked()
        )
        preferences_controller.set(
            "show_steam_output", self.show_steam_output_checkbox.isChecked()
        )

    def validate_inputs(self) -> list[str]:
        """Validate user inputs and return list of error messages.

        Returns:
            List of error messages, empty if all inputs are valid.

        """
        errors = []

        steam_id = self.steam_id_edit.text().strip()
        if steam_id and not self._validate_steam_id(steam_id):
            errors.append(
                _("Steam ID must be a 17-digit number starting with 7656119.")
            )

        # Validate file paths for security
        for field_name, field_value in [
            (_("Steam Directory"), self.steam_path_edit.text()),
            (_("Steamapps Directory"), self.steamapps_path_edit.text()),
            (_("DayZ Game Directory"), self.dayz_path_edit.text()),
        ]:
            if field_value:
                path_errors = self._validate_path(field_name, field_value)
                errors.extend(path_errors)

        return errors

    def _validate_path(self, field_name: str, path: str) -> list[str]:
        """Validate a file path for security issues.

        Args:
            field_name: Name of the field for error messages.
            path: The path string to validate.

        Returns:
            List of error messages for the path.

        """
        errors = []

        # Check for null bytes (prevents null byte injection)
        if "\x00" in path:
            errors.append(_("{} contains invalid null bytes").format(field_name))
            return errors

        # Check for path traversal attempts
        if ".." in path:
            errors.append(
                _("{} contains invalid path traversal sequences").format(field_name)
            )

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

        self.steam_id_edit.clear()
        self.steam_path_edit.setText(str(DefaultConfig.STEAM_PATH))
        self.steamapps_path_edit.setText(str(DefaultConfig.STEAMAPPS_PATH))
        self.dayz_path_edit.clear()
        self.use_direct_launch_checkbox.setChecked(DefaultConfig.USE_DIRECT_LAUNCH)
        self.show_steam_output_checkbox.setChecked(False)

    @staticmethod
    def _validate_steam_id(steam_id: str) -> bool:
        """Validate Steam ID format.

        Args:
            steam_id: The Steam ID string to validate.

        Returns:
            True if the Steam ID is valid (17 digits starting with 7656119), False otherwise.

        """
        return (
            steam_id.isdigit()
            and len(steam_id) == 17
            and steam_id.startswith("7656119")
        )
