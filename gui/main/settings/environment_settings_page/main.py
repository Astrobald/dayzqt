"""Environment Settings Page main module.

This module provides the environment settings page for DayZQt,
containing configuration for environment variables including audio,
Steam overlay, and other system-level settings.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from PyQt6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from core.config.default_config import DefaultConfig
from core.constants.env_vars import ENV_VAR_SUGGESTIONS
from core.i18n import _
from core.utils.preference_values import pref_int
from core.utils.safe_logging import get_safe_logger
from gui.common.base_settings_page import BaseSettingsPage
from gui.common.client_wrapper_completer import ClientWrapperCompleter
from gui.common.env_var_editor_widget import EnvVarEditorWidget
from gui.main.settings.environment_settings_page.audio_section import AudioSection
from gui.main.settings.environment_settings_page.env_vars_section import EnvVarsSection
from gui.main.settings.environment_settings_page.launch_options_worker import (
    LaunchOptionsImportWorker,
)
from gui.main.settings.environment_settings_page.steam_section import SteamSection

CUSTOM_ENV_VARS = "custom_env_vars"
AUDIO_LATENCY_MS = "audio_latency_ms"
AUDIO_PRESET = "audio_preset"
PIPEWIRE_LOW_LATENCY = "pipewire_low_latency"
PIPEWIRE_QUANTUM = "pipewire_quantum"
LAUNCH_WRAPPER_COMMAND = "launch_wrapper_command"
STEAM_DISPLAY_BACKEND = "steam_display_backend"
STEAM_CLIENT_WRAPPER = "steam_client_wrapper"

# Fallback latency shown when the option is enabled without a saved value.
# 0 cannot be displayed (spinbox minimum is 5) and would clamp to an
# unrealistically low buffer — 60 ms is the recommended gaming value.
DEFAULT_PULSE_LATENCY_MS = 60

logger = get_safe_logger(__name__)

if TYPE_CHECKING:
    from core.interfaces.infrastructure_interfaces import (
        IPathAutoDetector,
        IPreferencesController,
    )


class EnvironmentSettingsPage(BaseSettingsPage):
    """Environment Settings Page Widget.

    Provides configuration options for environment variables and system settings:
    - Audio configuration (PulseAudio, PipeWire, ALSA).
    - Steam overlay enable/disable.
    - DXVK/VKD3D configuration for Vulkan translation.
    - Wine/Proton settings for Linux compatibility.
    - System environment variables for game launch.

    The page integrates with the preferences controller for persistent storage
    and provides tooltips for user guidance.

    Attributes:
        preferences_controller: Controller for reading/writing configuration values.
        audio_group: Group box for audio-related environment variables.
        overlay_group: Group box for Steam overlay settings.
        dxvk_group: Group box for DXVK/VKD3D configuration.
        wine_group: Group box for Wine/Proton settings.
        env_vars_group: Group box for custom environment variables.
        pulse_latency_spin: Spin box for PulseAudio latency in ms.
        disable_steam_overlay_checkbox: Toggle for Steam overlay disable.
        dxvk_hud_checkbox: Toggle for DXVK HUD display.
        wine_editor: Text edit for Wine/Proton environment variables.
        env_vars_editor: Text edit for custom environment variables.

    """

    def __init__(
        self,
        preferences_controller: IPreferencesController,
        parent: QWidget | None = None,
        *,
        path_auto_detector: IPathAutoDetector | None = None,
        steam_launch_options_service: Any | None = None,
    ) -> None:
        """Initialize the environment settings page.

        Args:
            preferences_controller: Controller for reading/writing configuration values.
            parent: Optional parent widget.
            path_auto_detector: Optional detector for the Steam path fallback.
            steam_launch_options_service: Optional service reading Steam
                Launch Options; a default instance is used when omitted.

        """
        super().__init__(parent)
        self.preferences_controller = preferences_controller
        self._path_auto_detector = path_auto_detector
        self._steam_launch_options_service = steam_launch_options_service
        self._import_thread: LaunchOptionsImportWorker | None = None
        # The import worker is a parentless QThread: if the settings window
        # is closed while it runs, the page destruction must stop it or the
        # thread would be destroyed while still running.
        self.destroyed.connect(lambda _obj=None: self._stop_import_thread())

        self._audio = AudioSection(self)
        self._env_vars = EnvVarsSection(self)
        self._steam = SteamSection(self)

    def _get_description(self) -> str:
        """Get the description for environment settings page.

        Returns:
            Description text for the environment settings page.

        """
        return _(
            "Configure environment variables for audio, Steam, and system settings."
        )

    def _setup_specific_settings(self, form_layout: QFormLayout) -> None:
        """Set up specific environment settings.

        Args:
            form_layout: Form layout to add the settings to.

        """
        # Audio Settings section
        audio_group = QGroupBox(_("Audio Settings"))
        audio_form_layout = self.create_form_layout(audio_group)

        self.audio_preset_combo = self.create_combobox()
        self.audio_preset_combo.addItem(_("Default (System)"), "default")
        self.audio_preset_combo.addItem(_("PulseAudio (Default)"), "pulseaudio")
        self.audio_preset_combo.addItem(_("ALSA (Low Latency)"), "alsa")
        self.audio_preset_combo.addItem(_("PipeWire (Modern)"), "pipewire")
        self.audio_preset_combo.addItem(_("Custom"), "custom")
        self.audio_preset_combo.setToolTip(
            _(
                "<b>Audio Preset</b><br><br>"
                "Select a preset to automatically configure audio environment "
                "variables.<br><br>"
                "<b>Presets:</b><br>"
                "• <b>Default</b>: Use system default audio backend<br>"
                "• <b>PulseAudio</b>: SDL_AUDIODRIVER=pulseaudio + optional "
                "PULSE_LATENCY_MSEC below (honored by winepulse — the actual "
                "game audio path under Proton)<br>"
                "• <b>ALSA</b>: SDL_AUDIODRIVER=alsa (affects SDL components; "
                "the game audio itself goes through winepulse)<br>"
                "• <b>PipeWire</b>: SDL_AUDIODRIVER=pipewire + optional "
                "daemon-wide low-latency mode below<br>"
                "• <b>Custom</b>: Enter your own variables below<br><br>"
                "<i>Under Proton, DayZ audio goes through XAudio2 → mmdevapi → "
                "winepulse → PulseAudio/PipeWire. Only PULSE_LATENCY_MSEC and "
                "the PipeWire daemon settings have a verified effect; per-device "
                "selection (AUDIODEV/PULSE_SINK) is not supported by "
                "Wine/Proton.</i>"
            )
        )
        audio_form_layout.addRow(_("Audio Preset:"), self.audio_preset_combo)

        # PulseAudio Latency
        self.enable_pulse_latency_checkbox = QCheckBox(_("Enable PulseAudio Latency"))
        self.enable_pulse_latency_checkbox.setToolTip(
            _(
                "<b>Enable PulseAudio Latency</b><br><br>"
                "If enabled, sets the PULSE_LATENCY_MSEC environment variable.<br>"
                "This can help reduce audio crackling or improve stability.<br>"
                "<b>Verified effective</b>: winepulse (the game's audio path "
                "under Proton) is a libpulse client and honors this variable.<br><br>"
                "<i>Only applies when using PulseAudio backend.</i>"
            )
        )
        self.audio_latency_spinbox = self.create_spinbox()
        self.audio_latency_spinbox.setRange(30, 200)
        self.audio_latency_spinbox.setValue(DEFAULT_PULSE_LATENCY_MS)
        self.audio_latency_spinbox.setSuffix(" ms")
        self.audio_latency_spinbox.setEnabled(False)
        self.audio_latency_spinbox.setToolTip(
            _(
                "<b>PulseAudio Latency</b><br><br>"
                "Sets the audio buffer latency in milliseconds (30-200).<br><br>"
                "<b>Recommended:</b> 60ms for gaming (stable)<br>"
                "<i>Values under ~20ms risk buffer underruns and crackling.</i>"
            )
        )

        latency_layout = QHBoxLayout()
        latency_layout.addWidget(self.enable_pulse_latency_checkbox)
        # Stretch factor 1 : le spin box (QSizePolicy.Expanding via
        # create_spinbox()) occupe tout l'espace restant de la ligne.
        latency_layout.addWidget(self.audio_latency_spinbox, 1)

        # Create a container widget for the entire row (label + widgets)
        latency_row_widget = QWidget()
        latency_row_layout = QHBoxLayout(latency_row_widget)
        latency_row_layout.setContentsMargins(0, 0, 0, 0)
        latency_row_layout.addWidget(QLabel(_("PulseAudio Latency:")))
        latency_row_layout.addLayout(latency_layout)

        # Store reference for showing/hiding (entire row including label)
        self._pulse_latency_row = latency_row_widget
        self._pulse_latency_row.setHidden(True)
        audio_form_layout.addRow(latency_row_widget)

        # PipeWire options
        self.pipewire_low_latency_checkbox = QCheckBox(
            _("Enable PipeWire Ultra-Low Latency")
        )
        self.pipewire_low_latency_checkbox.setToolTip(
            _(
                "<b>PipeWire Ultra-Low Latency</b><br><br>"
                "Applies 48kHz clock rate and the configured quantum (buffer "
                "size) to the <b>whole PipeWire daemon</b> — not just DayZ — "
                "shortly before launch, and restores the previous values when "
                "the game exits.<br>"
                "<b>Note:</b> if DayZQt is killed before the game exits, the "
                "PipeWire settings may stay modified until manually reset.<br><br>"
                "<i>Only available when PipeWire backend is selected.</i>"
            )
        )

        self.pipewire_quantum_spinbox = self.create_spinbox()
        self.pipewire_quantum_spinbox.setRange(64, 2048)
        self.pipewire_quantum_spinbox.setSingleStep(64)
        self.pipewire_quantum_spinbox.setValue(512)
        self.pipewire_quantum_spinbox.setSuffix(" samples")
        self.pipewire_quantum_spinbox.setEnabled(False)
        self.pipewire_quantum_spinbox.setToolTip(
            _(
                "<b>PipeWire Quantum</b><br><br>"
                "Sets the audio buffer size in samples.<br>"
                "<b>Latency = quantum / 48000 Hz</b><br>"
                "• 512 samples = 10.7ms<br>"
                "• 256 samples = 5.3ms<br><br>"
                "<i>Power-of-2 values are most stable.</i>"
            )
        )

        # Container for PipeWire options
        pipewire_widget = QWidget()
        pipewire_layout = QVBoxLayout(pipewire_widget)
        pipewire_layout.setContentsMargins(0, 0, 0, 0)

        pipewire_quantum_label = QLabel(_("PipeWire Quantum:"))
        pipewire_layout.addWidget(pipewire_quantum_label)

        pipewire_layout.addWidget(self.pipewire_low_latency_checkbox)
        pipewire_layout.addWidget(self.pipewire_quantum_spinbox)

        # Hide by default, show when PipeWire is selected
        pipewire_widget.setHidden(True)
        self._pipewire_widget = pipewire_widget

        audio_form_layout.addRow(pipewire_widget)

        self.main_layout.addWidget(audio_group)

        # Steam Options section
        steam_group = QGroupBox(_("Steam Options"))
        steam_layout = self.create_form_layout(steam_group)

        # Launch wrapper command (written to Steam Launch Options)
        self.launch_wrapper_edit = self.create_lineedit()
        self.launch_wrapper_edit.setPlaceholderText(
            _("e.g., gamescope -f -w 1920 -h 1080 -- %command%")
        )
        self.launch_wrapper_edit.setToolTip(
            _(
                "<b>Launch Wrapper Command</b><br><br>"
                "Wraps the <b>game executable</b> (not Steam). Written to the "
                "DayZ Launch Options in Steam (localconfig.vdf), exactly as if "
                "typed in Steam &gt; DayZ Properties &gt; Launch Options.<br><br>"
                "Use <b>%command%</b> as placeholder for the game command; it is "
                "appended automatically when omitted.<br><br>"
                "<b>Examples:</b><br>"
                "• <code>gamescope -f -w 1920 -h 1080 -- %command%</code><br>"
                "• <code>mangohud %command%</code><br><br>"
                "Applied by Steam on every launch method (direct or steam:// "
                "URL). Launch Options set manually in Steam are never "
                "overwritten when this field is empty.<br><br>"
                "<i>Default: empty (no wrapper)</i>"
            )
        )
        steam_layout.addRow(_("Launch Wrapper:"), self.launch_wrapper_edit)

        # Steam client display backend (auto / wayland / x11)
        self.steam_display_backend_combo = self.create_combobox()
        self.steam_display_backend_combo.addItem(_("Auto (detect session)"), "auto")
        self.steam_display_backend_combo.addItem(_("Wayland"), "wayland")
        self.steam_display_backend_combo.addItem(_("X11 / XWayland"), "x11")
        self.steam_display_backend_combo.setToolTip(
            _(
                "<b>Steam Display Backend</b><br><br>"
                "Display backend forced on the <b>Steam client</b> "
                "(SDL_VIDEODRIVER, QT_QPA_PLATFORM, GDK_BACKEND).<br>"
                "• <b>Auto</b>: Wayland when a Wayland session is detected, "
                "otherwise the system default.<br>"
                "• <b>Wayland</b> / <b>X11</b>: force the backend.<br><br>"
                "<i>Applies only when DayZQt starts Steam itself.</i>"
            )
        )
        steam_layout.addRow(_("Display Backend:"), self.steam_display_backend_combo)

        # Steam client wrapper command (prefixed to the Steam client launch)
        self.steam_client_wrapper_edit = self.create_lineedit()
        self.steam_client_wrapper_edit.setPlaceholderText(
            _("e.g., gamescope -e -f -h 1080 --filter fsr --fsr-sharpness 3 --")
        )
        self.steam_client_wrapper_edit.setToolTip(
            _(
                "<b>Steam Client Wrapper</b><br><br>"
                "Applies to the <b>Steam client</b> itself (not the game), only "
                "when DayZQt starts Steam. Two uses, combinable:<br><br>"
                "<b>1. Inject environment variables</b> (leading "
                "<code>VAR=value</code> tokens): set on the Steam process and "
                "<b>inherited by the game</b> Steam launches — unless the same "
                "variable is overridden by the Launch Wrapper / Custom Variables "
                "(per-app Launch Options).<br>"
                "<b>2. Wrap the client</b>: run Steam inside another command, e.g. "
                "a Gamescope embedded session (Steam Deck style).<br><br>"
                "<b>Examples:</b><br>"
                "• <code>SDL_AUDIODRIVER=alsa</code><br>"
                "• <code>SDL_AUDIODRIVER=alsa QT_QPA_PLATFORM=xcb</code><br>"
                "• <code>gamescope -e --</code> &rarr; <code>gamescope -e -- steam</code><br>"
                "• <code>LANG=C gamescope -e --</code> (both at once)<br><br>"
                "<b>Limitations:</b><br>"
                "• No effect if Steam is already running (close it first).<br>"
                "• The command wrapper part is not applied on the steam:// URL "
                "fallback (injected variables still reach Steam via its "
                "environment).<br>"
                "• A malformed command is ignored with a warning.<br><br>"
                "<i>Tip: for the display backend, prefer the dedicated "
                '"Display Backend" selector, which sets a consistent trio.</i><br>'
                "<i>Default: empty (Steam launched normally)</i>"
            )
        )
        self.steam_client_wrapper_completer = ClientWrapperCompleter(
            self.steam_client_wrapper_edit
        )
        steam_layout.addRow(_("Client Wrapper:"), self.steam_client_wrapper_edit)

        # Custom Variables
        self.audio_vars_edit = EnvVarEditorWidget(
            placeholder_text=_("e.g., SDL_AUDIODRIVER=alsa AUDIODEV=hw:0"),
            suggestions=ENV_VAR_SUGGESTIONS,
        )
        steam_layout.addRow(self.audio_vars_edit)

        self.disable_steam_overlay_checkbox = QCheckBox(_("Disable Steam Overlay"))
        self.disable_steam_overlay_checkbox.setToolTip(
            _(
                "<b>Disable Steam Overlay</b><br><br>"
                "If enabled, the Steam in-game overlay will be disabled when "
                "launching DayZ.<br>"
                "This can improve performance and fix compatibility issues.<br><br>"
                "<i>Default: Disabled (overlay enabled)</i>"
            )
        )
        steam_layout.addRow(self.disable_steam_overlay_checkbox)

        self.main_layout.addWidget(steam_group)

        # Connect signals
        self.audio_preset_combo.currentIndexChanged.connect(
            self._on_audio_preset_changed
        )
        self.enable_pulse_latency_checkbox.stateChanged.connect(
            self._on_pulse_latency_checkbox_changed
        )
        self.disable_steam_overlay_checkbox.stateChanged.connect(
            self._on_disable_steam_overlay_changed
        )
        self.pipewire_low_latency_checkbox.stateChanged.connect(
            self._on_pipewire_low_latency_changed
        )
        self.pipewire_quantum_spinbox.valueChanged.connect(
            self._on_pipewire_quantum_changed
        )
        self.audio_latency_spinbox.valueChanged.connect(
            self._on_pulse_latency_spinbox_changed
        )
        self.audio_vars_edit.textChanged.connect(self._on_custom_vars_changed)

    def _on_audio_preset_changed(self, index: int) -> None:
        """Handle audio preset selection change."""
        self._audio.on_audio_preset_changed(index)

    def _on_pipewire_low_latency_changed(self, state: int) -> None:
        """Handle PipeWire low latency checkbox change."""
        self._audio.on_pipewire_low_latency_changed(state)

    def _on_pipewire_quantum_changed(self, value: int) -> None:
        """Handle PipeWire quantum value change."""
        self._audio.on_pipewire_quantum_changed(value)

    def _on_custom_vars_changed(self) -> None:
        """Handle custom audio variables text change."""
        self._env_vars.on_custom_vars_changed()

    def _sync_audio_preset_to_custom_vars(self, preset_value: str) -> None:
        """Sync the selected audio preset to custom environment variables."""
        self._env_vars.sync_audio_preset_to_custom_vars(preset_value)

    def _sync_custom_vars_to_audio_preset(self) -> None:
        """Sync custom environment variables to the audio preset selection."""
        self._env_vars.sync_custom_vars_to_audio_preset()

    def _remove_audio_driver_from_custom_vars(self) -> None:
        """Remove SDL_AUDIODRIVER from custom variables if present."""
        self._env_vars.remove_audio_driver_from_custom_vars()

    def _sync_disable_overlay_to_custom_vars(self) -> None:
        """Sync the disable Steam overlay checkbox to custom variables."""
        self._env_vars.sync_disable_overlay_to_custom_vars()

    def _sync_custom_vars_to_disable_overlay(self) -> None:
        """Sync custom variables to the disable Steam overlay checkbox."""
        self._env_vars.sync_custom_vars_to_disable_overlay()

    def _sync_pulse_latency_to_custom_vars(self) -> None:
        """Sync the PulseAudio latency checkbox and spinbox to custom variables."""
        self._env_vars.sync_pulse_latency_to_custom_vars()

    def _sync_custom_vars_to_pulse_latency(self) -> None:
        """Sync custom variables to the PulseAudio latency controls."""
        self._env_vars.sync_custom_vars_to_pulse_latency()

    def _update_pulse_latency_state(
        self, preset_value: str | None = None, custom_vars: str | None = None
    ) -> None:
        """Update PulseAudio latency option state based on selected backend."""
        self._audio.update_pulse_latency_state(preset_value, custom_vars)

    def _on_pulse_latency_checkbox_changed(self, state: int) -> None:
        """Handle PulseAudio latency checkbox change."""
        self._audio.on_pulse_latency_checkbox_changed(state)

    def _on_pulse_latency_spinbox_changed(self) -> None:
        """Handle PulseAudio latency spinbox value change."""
        self._audio.on_pulse_latency_spinbox_changed()

    def _on_disable_steam_overlay_changed(self, state: int) -> None:
        """Handle disable Steam overlay checkbox change."""
        self._env_vars.sync_disable_overlay_to_custom_vars()

    def load_config(self, preferences_controller: IPreferencesController) -> None:
        """Load configuration values into the UI controls."""
        self.audio_vars_edit.setText(
            preferences_controller.get(CUSTOM_ENV_VARS, DefaultConfig.CUSTOM_ENV_VARS)
        )

        latency_value = pref_int(
            preferences_controller, AUDIO_LATENCY_MS, DefaultConfig.AUDIO_LATENCY_MS
        )
        enable_pulse_latency = preferences_controller.get("enable_pulse_latency", False)

        if enable_pulse_latency and latency_value > 0:
            self.enable_pulse_latency_checkbox.setChecked(True)
            self.audio_latency_spinbox.setValue(latency_value)
            self.audio_latency_spinbox.setEnabled(True)
        else:
            self.enable_pulse_latency_checkbox.setChecked(False)
            self.audio_latency_spinbox.setValue(DEFAULT_PULSE_LATENCY_MS)
            self.audio_latency_spinbox.setEnabled(False)

        self.disable_steam_overlay_checkbox.setChecked(
            preferences_controller.get(
                "disable_steam_overlay", DefaultConfig.DISABLE_STEAM_OVERLAY
            )
        )

        self.launch_wrapper_edit.setText(
            preferences_controller.get(LAUNCH_WRAPPER_COMMAND, "")
        )

        backend_value = preferences_controller.get(
            STEAM_DISPLAY_BACKEND, DefaultConfig.STEAM_DISPLAY_BACKEND
        )
        backend_index = self.steam_display_backend_combo.findData(backend_value)
        self.steam_display_backend_combo.setCurrentIndex(
            backend_index if backend_index >= 0 else 0
        )
        self.steam_client_wrapper_edit.setText(
            preferences_controller.get(
                STEAM_CLIENT_WRAPPER, DefaultConfig.STEAM_CLIENT_WRAPPER
            )
        )

        current_preset = preferences_controller.get(AUDIO_PRESET, "")
        current_custom_vars = preferences_controller.get(CUSTOM_ENV_VARS, "")
        self._update_pulse_latency_state(current_preset, current_custom_vars)

        audio_preset = preferences_controller.get(AUDIO_PRESET, "")
        preset_map = {
            "pulseaudio": 1,
            "alsa": 2,
            "pipewire": 3,
            "custom": 4,
        }
        index = preset_map.get(audio_preset, 0)
        # Block the preset handler: loading the page must not re-parse or
        # rewrite the custom variables field.
        self.audio_preset_combo.blockSignals(True)
        try:
            self.audio_preset_combo.setCurrentIndex(index)
        finally:
            self.audio_preset_combo.blockSignals(False)

        pipewire_low_latency = preferences_controller.get(
            PIPEWIRE_LOW_LATENCY, DefaultConfig.PIPEWIRE_LOW_LATENCY
        )
        self.pipewire_low_latency_checkbox.setChecked(pipewire_low_latency)

        self.pipewire_quantum_spinbox.setValue(
            pref_int(
                preferences_controller, PIPEWIRE_QUANTUM, DefaultConfig.PIPEWIRE_QUANTUM
            )
        )
        self.pipewire_quantum_spinbox.setEnabled(pipewire_low_latency)

        # Show/hide PulseAudio Latency row based on preset
        if audio_preset == "pulseaudio":
            self._pulse_latency_row.setHidden(False)
        else:
            self._pulse_latency_row.setHidden(True)

        # Show/hide PipeWire options based on preset
        if audio_preset == "pipewire":
            self._pipewire_widget.setHidden(False)
        else:
            self._pipewire_widget.setHidden(True)

        # Resync Custom Variables and Launch Wrapper from Steam's actual
        # Launch Options (localconfig.vdf is the source of truth).
        self._import_launch_options_from_steam()

    def _resolve_steam_path(self) -> Path | None:
        """Resolve the Steam installation path (configured pref or detected)."""
        return self._steam.resolve_steam_path()

    def _import_launch_options_from_steam(self) -> None:
        """Start a background import of Steam's Launch Options."""
        self._steam.import_launch_options_from_steam()

    def _on_launch_options_imported(
        self, env_vars: dict[str, str], wrapper: str
    ) -> None:
        """Merge imported Launch Options into the fields, then clean up."""
        self._steam.on_launch_options_imported(env_vars, wrapper)

    def _on_launch_options_import_failed(self) -> None:
        """Leave the fields untouched when the import failed, then clean up."""
        self._steam.on_launch_options_import_failed()

    def _apply_imported_launch_options(
        self, env_vars: dict[str, str], wrapper: str
    ) -> None:
        """Merge Steam's unmanaged env vars and wrapper into the fields."""
        self._steam.apply_imported_launch_options(env_vars, wrapper)

    def _stop_import_thread(self) -> None:
        """Stop and dispose of the import worker thread if any."""
        self._steam.stop_import_thread()

    def save_config(self, preferences_controller: IPreferencesController) -> None:
        """Save configuration values from the UI controls."""
        preferences_controller.set(CUSTOM_ENV_VARS, self.audio_vars_edit.text().strip())
        if self.enable_pulse_latency_checkbox.isChecked():
            preferences_controller.set(
                AUDIO_LATENCY_MS, self.audio_latency_spinbox.value()
            )
            preferences_controller.set("enable_pulse_latency", True)
        else:
            preferences_controller.set(AUDIO_LATENCY_MS, 0)
            preferences_controller.set("enable_pulse_latency", False)
        preset_value = self.audio_preset_combo.itemData(
            self.audio_preset_combo.currentIndex()
        )
        preferences_controller.set(AUDIO_PRESET, preset_value or "")

        preferences_controller.set(
            PIPEWIRE_LOW_LATENCY, self.pipewire_low_latency_checkbox.isChecked()
        )
        preferences_controller.set(
            PIPEWIRE_QUANTUM, self.pipewire_quantum_spinbox.value()
        )
        preferences_controller.set(
            "disable_steam_overlay", self.disable_steam_overlay_checkbox.isChecked()
        )
        preferences_controller.set(
            LAUNCH_WRAPPER_COMMAND, self.launch_wrapper_edit.text().strip()
        )
        preferences_controller.set(
            STEAM_DISPLAY_BACKEND,
            self.steam_display_backend_combo.currentData() or "auto",
        )
        preferences_controller.set(
            STEAM_CLIENT_WRAPPER, self.steam_client_wrapper_edit.text().strip()
        )

    def validate_inputs(self) -> list[str]:
        """Validate user inputs and return list of error messages."""
        import re
        import shlex

        errors: list[str] = []
        errors.extend(self.audio_vars_edit.validation_errors())
        custom_vars = self.audio_vars_edit.text().strip()

        if custom_vars:
            try:
                tokens = shlex.split(custom_vars)
            except ValueError as e:
                return [_("Malformed custom variables: {}").format(e)]

            key_re = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
            for token in tokens:
                if "=" not in token:
                    errors.append(
                        _("Invalid custom variable '{}': expected KEY=VALUE").format(
                            token
                        )
                    )
                    continue
                key, _value = token.split("=", 1)
                if not key_re.match(key):
                    errors.append(
                        _("Invalid variable name '{}': must match ").format(key)
                        + "[A-Za-z_][A-Za-z0-9_]*"
                    )

        return errors

    def reset_to_defaults(self, preferences_controller: IPreferencesController) -> None:
        """Reset all settings to their default values."""
        self.audio_vars_edit.clear()
        self.audio_preset_combo.setCurrentIndex(0)
        self.enable_pulse_latency_checkbox.setChecked(False)
        self.audio_latency_spinbox.setEnabled(False)
        self.pipewire_low_latency_checkbox.setChecked(False)
        self.pipewire_quantum_spinbox.setValue(DefaultConfig.PIPEWIRE_QUANTUM)
        self.pipewire_quantum_spinbox.setEnabled(False)
        self.audio_latency_spinbox.setValue(DEFAULT_PULSE_LATENCY_MS)
        self.disable_steam_overlay_checkbox.setChecked(
            DefaultConfig.DISABLE_STEAM_OVERLAY
        )
        self.launch_wrapper_edit.clear()
        self.steam_display_backend_combo.setCurrentIndex(0)
        self.steam_client_wrapper_edit.clear()

        # Hide advanced audio rows
        self._pulse_latency_row.setHidden(True)
        self._pipewire_widget.setHidden(True)
