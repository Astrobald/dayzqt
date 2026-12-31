"""Environment variables section logic for EnvironmentSettingsPage.

This module owns the custom variables synchronization logic,
keeping the main widget focused on UI orchestration.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from gui.main.settings.environment_settings_page.main import EnvironmentSettingsPage


class EnvVarsSection:
    """Custom environment variables sync logic."""

    def __init__(self, parent: EnvironmentSettingsPage) -> None:
        """Initialize the env vars section.

        Args:
            parent: The owning EnvironmentSettingsPage.

        """
        self.parent = parent

    def on_custom_vars_changed(self) -> None:
        """Handle custom audio variables text change."""
        parent = self.parent
        custom_vars = parent.audio_vars_edit.text().strip()
        parent._update_pulse_latency_state(custom_vars=custom_vars)
        parent._sync_custom_vars_to_audio_preset()
        parent._sync_custom_vars_to_disable_overlay()
        parent._sync_custom_vars_to_pulse_latency()

    def sync_audio_preset_to_custom_vars(self, preset_value: str) -> None:
        """Sync the selected audio preset to custom environment variables.

        Adds or updates SDL_AUDIODRIVER in the custom variables field based
        on the selected preset. This ensures the preset choice is reflected
        in the environment variables that will be passed to the game.

        Args:
            preset_value: The selected audio preset value (e.g., "pulseaudio",
                "alsa", "pipewire", "default", "custom").

        """
        parent = self.parent
        if preset_value == "custom" or preset_value == "default" or not preset_value:
            parent._remove_audio_driver_from_custom_vars()
            return

        if preset_value not in ("alsa", "pulseaudio", "pipewire"):
            return

        vars_dict = parent.audio_vars_edit.get_vars_dict()
        vars_dict["SDL_AUDIODRIVER"] = preset_value
        parent.audio_vars_edit.set_vars_dict(vars_dict)

    def sync_custom_vars_to_audio_preset(self) -> None:
        """Sync custom environment variables to the audio preset selection.

        Parses the custom variables and updates the audio preset combo box
        if SDL_AUDIODRIVER is found. If SDL_AUDIODRIVER is removed from
        the custom variables, the preset is reset to "Default (System)".

        """
        parent = self.parent
        parent.audio_preset_combo.blockSignals(True)
        try:
            vars_dict = parent.audio_vars_edit.get_vars_dict()
            audio_driver: str | None = None
            if "SDL_AUDIODRIVER" in vars_dict:
                value = vars_dict["SDL_AUDIODRIVER"]
                if value in ("alsa", "pulseaudio", "pipewire"):
                    audio_driver = value

            if audio_driver:
                index = parent.audio_preset_combo.findData(audio_driver)
                if index >= 0:
                    parent.audio_preset_combo.setCurrentIndex(index)
                else:
                    parent.audio_preset_combo.setCurrentIndex(0)
            else:
                parent.audio_preset_combo.setCurrentIndex(0)
        finally:
            parent.audio_preset_combo.blockSignals(False)

    def remove_audio_driver_from_custom_vars(self) -> None:
        """Remove SDL_AUDIODRIVER from custom variables if present."""
        parent = self.parent
        vars_dict = parent.audio_vars_edit.get_vars_dict()
        vars_dict.pop("SDL_AUDIODRIVER", None)
        parent.audio_vars_edit.set_vars_dict(vars_dict)

    def sync_disable_overlay_to_custom_vars(self) -> None:
        """Sync the disable Steam overlay checkbox to custom variables.

        When checked, adds LD_PRELOAD="" to custom variables.
        When unchecked, removes LD_PRELOAD from custom variables.
        """
        parent = self.parent
        vars_dict = parent.audio_vars_edit.get_vars_dict()

        if parent.disable_steam_overlay_checkbox.isChecked():
            vars_dict["LD_PRELOAD"] = ""
        elif "LD_PRELOAD" in vars_dict:
            del vars_dict["LD_PRELOAD"]

        parent.audio_vars_edit.set_vars_dict(vars_dict)

    def sync_custom_vars_to_disable_overlay(self) -> None:
        """Sync custom variables to the disable Steam overlay checkbox.

        Checks if LD_PRELOAD="" or LD_PRELOAD= is present in custom variables
        and updates the checkbox accordingly.
        """
        parent = self.parent
        vars_dict = parent.audio_vars_edit.get_vars_dict()

        if "LD_PRELOAD" in vars_dict and vars_dict["LD_PRELOAD"] in ("", '""'):
            parent.disable_steam_overlay_checkbox.blockSignals(True)
            try:
                parent.disable_steam_overlay_checkbox.setChecked(True)
            finally:
                parent.disable_steam_overlay_checkbox.blockSignals(False)
            return

        # LD_PRELOAD not found or value is not empty, ensure checkbox is unchecked
        parent.disable_steam_overlay_checkbox.blockSignals(True)
        try:
            parent.disable_steam_overlay_checkbox.setChecked(False)
        finally:
            parent.disable_steam_overlay_checkbox.blockSignals(False)

    def sync_pulse_latency_to_custom_vars(self) -> None:
        """Sync the PulseAudio latency checkbox and spinbox to custom variables.

        When enabled, adds PULSE_LATENCY_MSEC=<ms> to custom variables.
        When disabled, removes PULSE_LATENCY_MSEC from custom variables.
        """
        parent = self.parent
        vars_dict = parent.audio_vars_edit.get_vars_dict()

        if parent.enable_pulse_latency_checkbox.isChecked():
            latency_ms = parent.audio_latency_spinbox.value()
            vars_dict["PULSE_LATENCY_MSEC"] = str(latency_ms)
        elif "PULSE_LATENCY_MSEC" in vars_dict:
            del vars_dict["PULSE_LATENCY_MSEC"]

        parent.audio_vars_edit.set_vars_dict(vars_dict)

    def sync_custom_vars_to_pulse_latency(self) -> None:
        """Sync custom variables to the PulseAudio latency controls.

        Checks if PULSE_LATENCY_MSEC is present in custom variables and
        updates the checkbox and spinbox accordingly.
        """
        parent = self.parent
        vars_dict = parent.audio_vars_edit.get_vars_dict()

        if "PULSE_LATENCY_MSEC" in vars_dict:
            try:
                latency_ms = int(vars_dict["PULSE_LATENCY_MSEC"])
                parent.enable_pulse_latency_checkbox.blockSignals(True)
                try:
                    parent.enable_pulse_latency_checkbox.setChecked(True)
                finally:
                    parent.enable_pulse_latency_checkbox.blockSignals(False)

                parent.audio_latency_spinbox.blockSignals(True)
                try:
                    parent.audio_latency_spinbox.setValue(latency_ms)
                finally:
                    parent.audio_latency_spinbox.blockSignals(False)
                parent.audio_latency_spinbox.setEnabled(
                    parent.enable_pulse_latency_checkbox.isEnabled()
                    and parent.enable_pulse_latency_checkbox.isChecked()
                )
                return
            except ValueError:
                pass

        # PULSE_LATENCY_MSEC not found or invalid, reset controls
        parent.enable_pulse_latency_checkbox.blockSignals(True)
        try:
            parent.enable_pulse_latency_checkbox.setChecked(False)
        finally:
            parent.enable_pulse_latency_checkbox.blockSignals(False)

        parent.audio_latency_spinbox.blockSignals(True)
        try:
            parent.audio_latency_spinbox.setValue(0)
        finally:
            parent.audio_latency_spinbox.blockSignals(False)
        parent.audio_latency_spinbox.setEnabled(False)
