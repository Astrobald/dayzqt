"""Tests for EnvironmentSettingsPage main widget."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from PyQt6.QtWidgets import QApplication

from core.config.default_config import DefaultConfig
from core.interfaces.infrastructure_interfaces import IPreferencesController
from gui.main.settings.environment_settings_page.main import (
    DEFAULT_PULSE_LATENCY_MS,
    EnvironmentSettingsPage,
)


class FakePrefs(IPreferencesController):
    """Dict-backed preferences stub."""

    def __init__(self, overrides: dict[str, Any] | None = None) -> None:
        self._overrides: dict[str, Any] = overrides or {}
        self.set_calls: list[tuple[str, Any]] = []

    @property
    def config_saved(self) -> Any:
        return None

    def get(self, key: str, default: Any = None) -> Any:
        if key in self._overrides:
            return self._overrides[key]
        return getattr(DefaultConfig, key, default)

    def set(self, key: str, value: Any) -> None:
        self.set_calls.append((key, value))
        self._overrides[key] = value

    def save_config(self) -> None:
        pass

    def get_config(self) -> dict[str, Any]:
        return self._overrides

    def is_first_run(self) -> bool:
        return False

    def mark_first_run_shown(self) -> None:
        pass


@pytest.fixture(scope="session")
def qapp() -> Any:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture
def page(qapp: Any, qtbot: Any) -> EnvironmentSettingsPage:
    p = EnvironmentSettingsPage(FakePrefs())
    qtbot.addWidget(p)
    return p


class TestAudioDelegations:
    def test_on_audio_preset_changed(self, page: EnvironmentSettingsPage) -> None:
        page._audio = MagicMock()
        page._on_audio_preset_changed(2)
        page._audio.on_audio_preset_changed.assert_called_once_with(2)

    def test_on_pipewire_low_latency_changed(
        self, page: EnvironmentSettingsPage
    ) -> None:
        page._audio = MagicMock()
        page._on_pipewire_low_latency_changed(1)
        page._audio.on_pipewire_low_latency_changed.assert_called_once_with(1)

    def test_on_pipewire_quantum_changed(self, page: EnvironmentSettingsPage) -> None:
        page._audio = MagicMock()
        page._on_pipewire_quantum_changed(512)
        page._audio.on_pipewire_quantum_changed.assert_called_once_with(512)


class TestLoadConfig:
    def test_pulse_latency_disabled_branch(self, page: EnvironmentSettingsPage) -> None:
        prefs = FakePrefs({"enable_pulse_latency": False})
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(
                page,
                "_import_launch_options_from_steam",
                lambda: None,
            )
            page.load_config(prefs)
        assert not page.enable_pulse_latency_checkbox.isChecked()
        assert page.audio_latency_spinbox.value() == DEFAULT_PULSE_LATENCY_MS
        assert not page.audio_latency_spinbox.isEnabled()

    def test_pulse_latency_enabled_zero_value(
        self, page: EnvironmentSettingsPage
    ) -> None:
        prefs = FakePrefs({"enable_pulse_latency": True, "AUDIO_LATENCY_MS": 0})
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(page, "_import_launch_options_from_steam", lambda: None)
            page.load_config(prefs)
        assert not page.enable_pulse_latency_checkbox.isChecked()

    def test_preset_pulseaudio_shows_latency_row(
        self, page: EnvironmentSettingsPage
    ) -> None:
        prefs = FakePrefs({"audio_preset": "pulseaudio"})
        page.audio_preset_combo.blockSignals(True)
        try:
            with pytest.MonkeyPatch.context() as mp:
                mp.setattr(page, "_import_launch_options_from_steam", lambda: None)
                page.load_config(prefs)
        finally:
            page.audio_preset_combo.blockSignals(False)
        assert page._pulse_latency_row.isHidden() is False
        assert page._pipewire_widget.isHidden() is True

    def test_preset_pipewire_shows_pipewire_widget(
        self, page: EnvironmentSettingsPage
    ) -> None:
        prefs = FakePrefs({"audio_preset": "pipewire"})
        page.audio_preset_combo.blockSignals(True)
        try:
            with pytest.MonkeyPatch.context() as mp:
                mp.setattr(page, "_import_launch_options_from_steam", lambda: None)
                page.load_config(prefs)
        finally:
            page.audio_preset_combo.blockSignals(False)
        assert page._pipewire_widget.isHidden() is False
        assert page._pulse_latency_row.isHidden() is True

    def test_pipewire_quantum_none_uses_default(
        self, page: EnvironmentSettingsPage
    ) -> None:
        prefs = FakePrefs({"pipewire_quantum": None})
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(page, "_import_launch_options_from_steam", lambda: None)
            page.load_config(prefs)
        assert page.pipewire_quantum_spinbox.value() == DefaultConfig.PIPEWIRE_QUANTUM


class TestSteamPath:
    def test_resolve_steam_path_delegates(self, page: EnvironmentSettingsPage) -> None:
        page._steam = MagicMock()
        page._steam.resolve_steam_path.return_value = Path("/opt/steam")
        result = page._resolve_steam_path()
        page._steam.resolve_steam_path.assert_called_once()
        assert result == Path("/opt/steam")

    def test_import_launch_options_delegates(
        self, page: EnvironmentSettingsPage
    ) -> None:
        page._steam = MagicMock()
        page._import_launch_options_from_steam()
        page._steam.import_launch_options_from_steam.assert_called_once()


class TestSaveConfig:
    def test_pulse_latency_unchecked_branch(
        self, page: EnvironmentSettingsPage
    ) -> None:
        prefs = FakePrefs()
        page.enable_pulse_latency_checkbox.setChecked(False)
        page.save_config(prefs)
        assert ("audio_latency_ms", 0) in prefs.set_calls
        assert ("enable_pulse_latency", False) in prefs.set_calls

    def test_pulse_latency_checked_branch(self, page: EnvironmentSettingsPage) -> None:
        prefs = FakePrefs()
        page.enable_pulse_latency_checkbox.setChecked(True)
        page.audio_latency_spinbox.setValue(42)
        page.save_config(prefs)
        assert ("audio_latency_ms", 42) in prefs.set_calls
        assert ("enable_pulse_latency", True) in prefs.set_calls

    def test_save_config_all_fields(self, page: EnvironmentSettingsPage) -> None:
        prefs = FakePrefs()
        page.audio_vars_edit.setText("FOO=bar")
        page.launch_wrapper_edit.setText("mangohud")
        page.steam_client_wrapper_edit.setText("gamescope")
        page.save_config(prefs)
        keys = {k for k, _ in prefs.set_calls}
        assert "custom_env_vars" in keys
        assert "launch_wrapper_command" in keys
        assert "steam_client_wrapper" in keys
        assert "steam_display_backend" in keys
        assert "pipewire_low_latency" in keys
        assert "pipewire_quantum" in keys
        assert "disable_steam_overlay" in keys


class TestValidateInputs:
    def _set_raw_vars(self, page: EnvironmentSettingsPage, raw: str) -> None:
        """Force audio_vars_edit.text() to return a raw unvalidated string."""
        page.audio_vars_edit.text = lambda: raw  # type: ignore[method-assign]

    def test_empty_vars_no_errors(self, page: EnvironmentSettingsPage) -> None:
        self._set_raw_vars(page, "")
        assert page.validate_inputs() == []

    def test_valid_vars_no_errors(self, page: EnvironmentSettingsPage) -> None:
        self._set_raw_vars(page, "FOO=bar BAZ=qux")
        assert page.validate_inputs() == []

    def test_missing_equals_error(self, page: EnvironmentSettingsPage) -> None:
        self._set_raw_vars(page, "FOO")
        errors = page.validate_inputs()
        assert any("expected KEY=VALUE" in e for e in errors)

    def test_invalid_key_error(self, page: EnvironmentSettingsPage) -> None:
        self._set_raw_vars(page, "1BAD=x")
        errors = page.validate_inputs()
        assert any("Invalid variable name" in e for e in errors)

    def test_malformed_shlex_error(self, page: EnvironmentSettingsPage) -> None:
        self._set_raw_vars(page, "'unclosed")
        errors = page.validate_inputs()
        assert any("Malformed custom variables" in e for e in errors)


class TestResetToDefaults:
    def test_reset_clears_fields(self, page: EnvironmentSettingsPage) -> None:
        page.audio_vars_edit.setText("FOO=bar")
        page.launch_wrapper_edit.setText("mangohud")
        page.steam_client_wrapper_edit.setText("gamescope")
        page.enable_pulse_latency_checkbox.setChecked(True)
        page.disable_steam_overlay_checkbox.setChecked(True)
        page._pulse_latency_row.setHidden(False)
        page._pipewire_widget.setHidden(False)
        page.reset_to_defaults(FakePrefs())
        assert page.audio_vars_edit.text() == ""
        assert page.launch_wrapper_edit.text() == ""
        assert page.steam_client_wrapper_edit.text() == ""
        assert not page.enable_pulse_latency_checkbox.isChecked()
        assert not page.audio_latency_spinbox.isEnabled()
        assert not page.pipewire_low_latency_checkbox.isChecked()
        assert page._pulse_latency_row.isHidden()
        assert page._pipewire_widget.isHidden()


class TestPulseLatencyEnabled:
    def test_enabled_branch(self, page: EnvironmentSettingsPage) -> None:
        prefs = FakePrefs(
            {
                "enable_pulse_latency": True,
                "audio_latency_ms": 30,
                "audio_preset": "pulseaudio",
            }
        )
        page.audio_preset_combo.blockSignals(True)
        try:
            with pytest.MonkeyPatch.context() as mp:
                mp.setattr(page, "_import_launch_options_from_steam", lambda: None)
                page.load_config(prefs)
        finally:
            page.audio_preset_combo.blockSignals(False)
        assert page.enable_pulse_latency_checkbox.isChecked()
        assert page.audio_latency_spinbox.value() == 30
        assert page.audio_latency_spinbox.isEnabled()


class TestRemainingDelegations:
    def test_sync_disable_overlay_to_custom_vars(
        self, page: EnvironmentSettingsPage
    ) -> None:
        page._env_vars = MagicMock()
        page._sync_disable_overlay_to_custom_vars()
        page._env_vars.sync_disable_overlay_to_custom_vars.assert_called_once()

    def test_sync_custom_vars_to_disable_overlay(
        self, page: EnvironmentSettingsPage
    ) -> None:
        page._env_vars = MagicMock()
        page._sync_custom_vars_to_disable_overlay()
        page._env_vars.sync_custom_vars_to_disable_overlay.assert_called_once()

    def test_on_launch_options_imported(self, page: EnvironmentSettingsPage) -> None:
        page._steam = MagicMock()
        page._on_launch_options_imported({"A": "1"}, "wrap")
        page._steam.on_launch_options_imported.assert_called_once_with(
            {"A": "1"}, "wrap"
        )

    def test_on_launch_options_import_failed(
        self, page: EnvironmentSettingsPage
    ) -> None:
        page._steam = MagicMock()
        page._on_launch_options_import_failed()
        page._steam.on_launch_options_import_failed.assert_called_once()

    def test_apply_imported_launch_options(self, page: EnvironmentSettingsPage) -> None:
        page._steam = MagicMock()
        page._apply_imported_launch_options({"A": "1"}, "wrap")
        page._steam.apply_imported_launch_options.assert_called_once_with(
            {"A": "1"}, "wrap"
        )

    def test_stop_import_thread(self, page: EnvironmentSettingsPage) -> None:
        page._steam = MagicMock()
        page._stop_import_thread()
        page._steam.stop_import_thread.assert_called_once()

    def test_remove_audio_driver_from_custom_vars(
        self, page: EnvironmentSettingsPage
    ) -> None:
        page._env_vars = MagicMock()
        page._remove_audio_driver_from_custom_vars()
        page._env_vars.remove_audio_driver_from_custom_vars.assert_called_once()
