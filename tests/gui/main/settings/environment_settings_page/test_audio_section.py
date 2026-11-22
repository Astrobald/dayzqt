"""Tests for AudioSection preset/latency logic."""

from unittest.mock import MagicMock

import pytest

from gui.main.settings.environment_settings_page.audio_section import (
    AudioSection,
)


@pytest.fixture
def parent() -> MagicMock:
    """Mock EnvironmentSettingsPage exposing the widgets AudioSection uses."""
    p = MagicMock()
    p.audio_preset_combo = MagicMock()
    p._pulse_latency_row = MagicMock()
    p._pipewire_widget = MagicMock()
    p.enable_pulse_latency_checkbox = MagicMock()
    p.audio_latency_spinbox = MagicMock()
    p.pipewire_quantum_spinbox = MagicMock()
    p.pipewire_quantum_spinbox.blockSignals.return_value = True
    p.pipewire_quantum_spinbox.isChecked.return_value = False
    return p


@pytest.fixture
def section(parent: MagicMock) -> AudioSection:
    return AudioSection(parent)


class TestOnAudioPresetChanged:
    def test_custom_preset_hides_rows(
        self, section: AudioSection, parent: MagicMock
    ) -> None:
        parent.audio_preset_combo.itemData.return_value = "custom"
        section.on_audio_preset_changed(0)
        parent._pulse_latency_row.setHidden.assert_called_with(True)
        parent._pipewire_widget.setHidden.assert_called_with(True)
        parent._update_pulse_latency_state.assert_called_once_with()
        parent._sync_audio_preset_to_custom_vars.assert_not_called()

    def test_default_preset_removes_audio_driver(
        self, section: AudioSection, parent: MagicMock
    ) -> None:
        parent.audio_preset_combo.itemData.return_value = "default"
        section.on_audio_preset_changed(0)
        parent._pulse_latency_row.setHidden.assert_called_with(True)
        parent._pipewire_widget.setHidden.assert_called_with(True)
        parent.enable_pulse_latency_checkbox.setChecked.assert_called_with(False)
        parent.audio_latency_spinbox.setEnabled.assert_called_with(False)
        parent._remove_audio_driver_from_custom_vars.assert_called_once()
        parent._sync_audio_preset_to_custom_vars.assert_not_called()

    def test_pulseaudio_preset_shows_latency(
        self, section: AudioSection, parent: MagicMock
    ) -> None:
        parent.audio_preset_combo.itemData.return_value = "pulseaudio"
        section.on_audio_preset_changed(1)
        parent._pulse_latency_row.setHidden.assert_called_with(False)
        parent._update_pulse_latency_state.assert_called_once_with("pulseaudio")
        parent._pipewire_widget.setHidden.assert_called_with(True)
        parent._sync_audio_preset_to_custom_vars.assert_called_once_with("pulseaudio")

    def test_other_preset_disables_latency(
        self, section: AudioSection, parent: MagicMock
    ) -> None:
        parent.audio_preset_combo.itemData.return_value = "alsa"
        section.on_audio_preset_changed(2)
        parent._pulse_latency_row.setHidden.assert_called_with(True)
        parent.enable_pulse_latency_checkbox.setChecked.assert_called_with(False)
        parent.audio_latency_spinbox.setEnabled.assert_called_with(False)
        parent._pipewire_widget.setHidden.assert_called_with(True)
        parent._sync_audio_preset_to_custom_vars.assert_called_once_with("alsa")

    def test_pipewire_preset_shows_widget(
        self, section: AudioSection, parent: MagicMock
    ) -> None:
        parent.audio_preset_combo.itemData.return_value = "pipewire"
        section.on_audio_preset_changed(3)
        parent._pipewire_widget.setHidden.assert_called_with(False)
        parent._sync_audio_preset_to_custom_vars.assert_called_once_with("pipewire")


class TestPipewireHandlers:
    def test_low_latency_checked_enables_spinbox(
        self, section: AudioSection, parent: MagicMock
    ) -> None:
        section.on_pipewire_low_latency_changed(2)
        parent.pipewire_quantum_spinbox.setEnabled.assert_called_with(True)

    def test_low_latency_unchecked_disables_spinbox(
        self, section: AudioSection, parent: MagicMock
    ) -> None:
        section.on_pipewire_low_latency_changed(0)
        parent.pipewire_quantum_spinbox.setEnabled.assert_called_with(False)

    def test_quantum_snaps_to_power_of_two(
        self, section: AudioSection, parent: MagicMock
    ) -> None:
        section.on_pipewire_quantum_changed(300)
        # 300 snaps to 256
        parent.pipewire_quantum_spinbox.blockSignals.assert_any_call(True)
        parent.pipewire_quantum_spinbox.setValue.assert_called_with(256)
        parent.pipewire_quantum_spinbox.blockSignals.assert_any_call(False)
        tip = parent.pipewire_quantum_spinbox.setToolTip.call_args[0][0]
        assert "256 samples" in tip
        assert "5.3ms" in tip

    def test_quantum_exact_value_no_snap(
        self, section: AudioSection, parent: MagicMock
    ) -> None:
        section.on_pipewire_quantum_changed(512)
        parent.pipewire_quantum_spinbox.setValue.assert_not_called()
        tip = parent.pipewire_quantum_spinbox.setToolTip.call_args[0][0]
        assert "512 samples" in tip

    def test_quantum_out_of_range_snaps_to_boundary(
        self, section: AudioSection, parent: MagicMock
    ) -> None:
        section.on_pipewire_quantum_changed(99999)
        parent.pipewire_quantum_spinbox.setValue.assert_called_with(2048)

    def test_quantum_tiny_snaps_to_min(
        self, section: AudioSection, parent: MagicMock
    ) -> None:
        section.on_pipewire_quantum_changed(1)
        parent.pipewire_quantum_spinbox.setValue.assert_called_with(64)


class TestPulseLatencyHandlers:
    def test_checkbox_checked_enables_spinbox(
        self, section: AudioSection, parent: MagicMock
    ) -> None:
        section.on_pulse_latency_checkbox_changed(2)
        parent.audio_latency_spinbox.setEnabled.assert_called_with(True)
        parent._sync_pulse_latency_to_custom_vars.assert_called_once()

    def test_checkbox_unchecked_disables_spinbox(
        self, section: AudioSection, parent: MagicMock
    ) -> None:
        section.on_pulse_latency_checkbox_changed(0)
        parent.audio_latency_spinbox.setEnabled.assert_called_with(False)
        parent._sync_pulse_latency_to_custom_vars.assert_called_once()

    def test_spinbox_change_syncs_when_checked(
        self, section: AudioSection, parent: MagicMock
    ) -> None:
        parent.enable_pulse_latency_checkbox.isChecked.return_value = True
        section.on_pulse_latency_spinbox_changed()
        parent._sync_pulse_latency_to_custom_vars.assert_called_once()

    def test_spinbox_change_noop_when_unchecked(
        self, section: AudioSection, parent: MagicMock
    ) -> None:
        parent.enable_pulse_latency_checkbox.isChecked.return_value = False
        section.on_pulse_latency_spinbox_changed()
        parent._sync_pulse_latency_to_custom_vars.assert_not_called()


class TestUpdatePulseLatencyState:
    def test_pulseaudio_preset_enables(
        self, section: AudioSection, parent: MagicMock
    ) -> None:
        parent.enable_pulse_latency_checkbox.isChecked.return_value = True
        section.update_pulse_latency_state(preset_value="pulseaudio")
        parent.enable_pulse_latency_checkbox.setEnabled.assert_called_with(True)
        parent.audio_latency_spinbox.setEnabled.assert_called_with(True)

    def test_custom_vars_pulseaudio_enables(
        self, section: AudioSection, parent: MagicMock
    ) -> None:
        section.update_pulse_latency_state(
            custom_vars="FOO=1 SDL_AUDIODRIVER=pulseaudio BAR=2"
        )
        parent.enable_pulse_latency_checkbox.setEnabled.assert_called_with(True)

    def test_prefixed_audio_driver_does_not_enable(
        self, section: AudioSection, parent: MagicMock
    ) -> None:
        section.update_pulse_latency_state(
            custom_vars="XSDL_AUDIODRIVER=pulseaudio FOO=1"
        )
        parent.enable_pulse_latency_checkbox.setEnabled.assert_called_with(False)

    def test_non_pulseaudio_disables(
        self, section: AudioSection, parent: MagicMock
    ) -> None:
        section.update_pulse_latency_state(preset_value="pipewire")
        parent.enable_pulse_latency_checkbox.setEnabled.assert_called_with(False)
        parent.audio_latency_spinbox.setEnabled.assert_called_with(False)

    def test_pulseaudio_spinbox_follows_checkbox(
        self, section: AudioSection, parent: MagicMock
    ) -> None:
        parent.enable_pulse_latency_checkbox.isChecked.return_value = False
        section.update_pulse_latency_state(preset_value="pulseaudio")
        parent.audio_latency_spinbox.setEnabled.assert_called_with(False)
