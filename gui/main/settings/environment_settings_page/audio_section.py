"""Audio section logic for EnvironmentSettingsPage.

This module owns the audio preset and latency logic, keeping the main
widget focused on UI orchestration.
"""

from __future__ import annotations

import shlex
from typing import TYPE_CHECKING

from core.i18n import _

if TYPE_CHECKING:
    from gui.main.settings.environment_settings_page.main import EnvironmentSettingsPage


class AudioSection:
    """Audio preset and latency logic."""

    def __init__(self, parent: EnvironmentSettingsPage) -> None:
        """Initialize the audio section.

        Args:
            parent: The owning EnvironmentSettingsPage.

        """
        self.parent = parent

    def on_audio_preset_changed(self, index: int) -> None:
        """Handle audio preset selection change.

        Args:
            index: The index of the selected item in the combo box.

        """
        parent = self.parent
        preset_value = parent.audio_preset_combo.itemData(index)
        if preset_value == "custom":
            parent._pulse_latency_row.setHidden(True)
            parent._pipewire_widget.setHidden(True)
            parent._update_pulse_latency_state()
            return

        if preset_value == "default" or not preset_value:
            parent._pulse_latency_row.setHidden(True)
            parent._pipewire_widget.setHidden(True)
            parent.enable_pulse_latency_checkbox.setChecked(False)
            parent.audio_latency_spinbox.setEnabled(False)
            parent._remove_audio_driver_from_custom_vars()
            return

        if preset_value == "pulseaudio":
            parent._pulse_latency_row.setHidden(False)
            parent._update_pulse_latency_state(preset_value)
        else:
            parent._pulse_latency_row.setHidden(True)
            parent.enable_pulse_latency_checkbox.setChecked(False)
            parent.audio_latency_spinbox.setEnabled(False)

        if preset_value == "pipewire":
            parent._pipewire_widget.setHidden(False)
        else:
            parent._pipewire_widget.setHidden(True)

        parent._sync_audio_preset_to_custom_vars(preset_value)

    def on_pipewire_low_latency_changed(self, state: int) -> None:
        """Handle PipeWire low latency checkbox change.

        Args:
            state: The state of the checkbox (0 for unchecked, 2 for checked).

        """
        self.parent.pipewire_quantum_spinbox.setEnabled(state == 2)

    # Power-of-two quanta are the most stable for PipeWire; snap any
    # other value to the nearest one within the allowed range.
    _PIPEWIRE_QUANTA = (64, 128, 256, 512, 1024, 2048)

    def on_pipewire_quantum_changed(self, value: int) -> None:
        """Handle PipeWire quantum value change.

        Args:
            value: The new value for the quantum spinbox.

        """
        snapped = min(self._PIPEWIRE_QUANTA, key=lambda q: (abs(q - value), q))
        if snapped != value:
            spinbox = self.parent.pipewire_quantum_spinbox
            spinbox.blockSignals(True)
            try:
                spinbox.setValue(snapped)
            finally:
                spinbox.blockSignals(False)
            value = snapped

        latency_ms = value / 48000 * 1000
        self.parent.pipewire_quantum_spinbox.setToolTip(
            _(
                "<b>PipeWire Quantum</b><br><br>"
                "Buffer size: {} samples = {:.1f}ms at 48kHz<br><br>"
                "<i>Power-of-2 values are most stable (256, 512, 1024, 2048).</i>"
            ).format(value, latency_ms)
        )

    def on_pulse_latency_checkbox_changed(self, state: int) -> None:
        """Handle PulseAudio latency checkbox change.

        Args:
            state: The state of the checkbox (0 for unchecked, 2 for checked).

        """
        self.parent.audio_latency_spinbox.setEnabled(state == 2)
        self.parent._sync_pulse_latency_to_custom_vars()

    def on_pulse_latency_spinbox_changed(self) -> None:
        """Handle PulseAudio latency spinbox value change."""
        if self.parent.enable_pulse_latency_checkbox.isChecked():
            self.parent._sync_pulse_latency_to_custom_vars()

    def update_pulse_latency_state(
        self, preset_value: str | None = None, custom_vars: str | None = None
    ) -> None:
        """Update PulseAudio latency option state based on selected backend.

        Args:
            preset_value: The selected audio preset value.
            custom_vars: The custom environment variables text.

        """
        parent = self.parent
        is_pulseaudio_backend = False

        if preset_value and preset_value == "pulseaudio":
            is_pulseaudio_backend = True

        if custom_vars:
            # Match the exact KEY=VALUE token so prefixed names such as
            # XSDL_AUDIODRIVER do not enable the PulseAudio options.
            try:
                tokens = shlex.split(custom_vars)
            except ValueError:
                tokens = custom_vars.split()
            for token in tokens:
                key, sep, value = token.partition("=")
                if sep and key == "SDL_AUDIODRIVER" and value == "pulseaudio":
                    is_pulseaudio_backend = True
                    break

        if is_pulseaudio_backend:
            parent.enable_pulse_latency_checkbox.setEnabled(True)
            parent.audio_latency_spinbox.setEnabled(
                parent.enable_pulse_latency_checkbox.isChecked()
            )
        else:
            parent.enable_pulse_latency_checkbox.setEnabled(False)
            parent.audio_latency_spinbox.setEnabled(False)
