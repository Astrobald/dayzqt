"""Tests for the automatic Steam Launch Options import in EnvironmentSettingsPage.

Covers the pure merge logic (:meth:`_apply_imported_launch_options`), the
background worker (:class:`LaunchOptionsImportWorker`) and the async wiring.
"""

from collections.abc import Generator
from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock

import pytest
from PyQt6.QtWidgets import QComboBox

from core.services.path_auto_detector import PathAutoDetector
from gui.main.settings.environment_settings_page.launch_options_worker import (
    LaunchOptionsImportWorker,
)
from gui.main.settings.environment_settings_page.main import EnvironmentSettingsPage


@pytest.fixture
def env_page(qapp: Any) -> Generator[EnvironmentSettingsPage, None, None]:
    """Environment page with a mock preferences controller (no load_config)."""
    page = EnvironmentSettingsPage(MagicMock(), path_auto_detector=MagicMock())
    yield page


def test_completer_suggests_matching_env_vars(
    env_page: EnvironmentSettingsPage, qapp: Any
) -> None:
    """The row completer suggests matching env var names."""
    widget = env_page.audio_vars_edit
    widget._add_row("", "")
    qapp.processEvents()

    combo = widget._table.cellWidget(0, 0)
    assert combo is not None
    completer = cast(QComboBox, combo).completer()
    assert completer is not None

    completer.setCompletionPrefix("DX")
    assert completer.completionCount() > 0
    completer.setCurrentRow(0)
    assert completer.currentCompletion().startswith("DX")


def test_apply_routes_unmanaged_vars_and_wrapper(
    env_page: EnvironmentSettingsPage,
) -> None:
    """Managed vars go to their widgets; the rest fill Custom Variables."""
    env_page._apply_imported_launch_options(
        {"SDL_AUDIODRIVER": "alsa", "DXVK_HUD": "fps"},
        "gamescope -f -- %command%",
    )

    # SDL_AUDIODRIVER is managed by the audio widgets -> excluded.
    assert env_page.audio_vars_edit.text() == "DXVK_HUD=fps"
    assert env_page.launch_wrapper_edit.text() == "gamescope -f -- %command%"


def test_apply_merges_existing_and_dedups(
    env_page: EnvironmentSettingsPage,
) -> None:
    """Existing field vars are kept; Steam wins on key conflict; no duplicate."""
    env_page.audio_vars_edit.setText("KEEP=1 DXVK_HUD=old")

    env_page._apply_imported_launch_options({"DXVK_HUD": "fps", "MANGOHUD": "1"}, "")

    # KEEP preserved, DXVK_HUD updated to Steam value, MANGOHUD appended once.
    assert env_page.audio_vars_edit.text() == "KEEP=1 DXVK_HUD=fps MANGOHUD=1"


def test_apply_empty_preserves_existing_vars(
    env_page: EnvironmentSettingsPage,
) -> None:
    """No imported vars and no wrapper -> fields are preserved (merge, not wipe)."""
    env_page.audio_vars_edit.setText("KEEP=1")
    env_page.launch_wrapper_edit.setText("keepwrap")

    env_page._apply_imported_launch_options({}, "")

    assert env_page.audio_vars_edit.text() == "KEEP=1"
    assert env_page.launch_wrapper_edit.text() == "keepwrap"


def test_apply_empty_wrapper_preserves_existing_wrapper(
    env_page: EnvironmentSettingsPage,
) -> None:
    """A wrapper typed but never launched is not wiped by an empty Steam wrapper."""
    env_page.launch_wrapper_edit.setText("mangohud -- %command%")

    env_page._apply_imported_launch_options({"MANGOHUD": "1"}, "")

    assert env_page.audio_vars_edit.text() == "MANGOHUD=1"
    assert env_page.launch_wrapper_edit.text() == "mangohud -- %command%"


def test_import_failed_slot_leaves_fields_untouched(
    env_page: EnvironmentSettingsPage,
) -> None:
    """The failure slot must not alter the fields."""
    env_page.audio_vars_edit.setText("EXISTING=1")
    env_page.launch_wrapper_edit.setText("keepme")

    env_page._on_launch_options_import_failed()

    assert env_page.audio_vars_edit.text() == "EXISTING=1"
    assert env_page.launch_wrapper_edit.text() == "keepme"


def test_worker_emits_imported_with_parsed_options(qapp: Any, tmp_path: Path) -> None:
    """run() reads localconfig.vdf and emits the parsed env vars + wrapper."""
    service = MagicMock()
    service.read_launch_options.return_value = (
        "SDL_AUDIODRIVER=alsa DXVK_HUD=fps gamescope -f -- %command%"
    )
    worker = LaunchOptionsImportWorker(
        str(tmp_path),
        launch_options_service=service,
        path_auto_detector=PathAutoDetector(),
    )
    results: list[tuple[dict[str, str], str]] = []
    worker.imported.connect(lambda env, wrap: results.append((env, wrap)))

    worker.run()

    assert results == [
        ({"SDL_AUDIODRIVER": "alsa", "DXVK_HUD": "fps"}, "gamescope -f -- %command%")
    ]


def test_worker_emits_failed_when_no_steam_path(qapp: Any) -> None:
    """run() emits failed when neither pref nor auto-detection yields a path."""
    detector = MagicMock()
    detector.resolve_steam_path.return_value = None
    worker = LaunchOptionsImportWorker("", path_auto_detector=detector)
    failed = []
    worker.failed.connect(lambda: failed.append(True))

    worker.run()

    assert failed == [True]


def test_worker_emits_failed_when_read_returns_none(qapp: Any, tmp_path: Path) -> None:
    """run() emits failed when Launch Options cannot be read."""
    service = MagicMock()
    service.read_launch_options.return_value = None
    worker = LaunchOptionsImportWorker(
        str(tmp_path),
        launch_options_service=service,
        path_auto_detector=PathAutoDetector(),
    )
    failed = []
    worker.failed.connect(lambda: failed.append(True))

    worker.run()

    assert failed == [True]


def test_import_from_steam_starts_thread_and_applies(
    env_page: EnvironmentSettingsPage, qapp: Any, tmp_path: Path, mocker: Any
) -> None:
    """The full async path merges Steam options into the fields."""
    cast(Any, env_page.preferences_controller).get.return_value = str(tmp_path)
    service = MagicMock()
    service.read_launch_options.return_value = "DXVK_HUD=fps mangohud -- %command%"
    env_page._steam_launch_options_service = service

    env_page._import_launch_options_from_steam()
    thread = env_page._import_thread
    if thread is not None:
        thread.wait(3000)
    for _ in range(5):
        qapp.processEvents()

    assert env_page.audio_vars_edit.text() == "DXVK_HUD=fps"
    assert env_page.launch_wrapper_edit.text() == "mangohud -- %command%"


def test_sync_audio_preset_to_custom_vars_adds_driver(
    env_page: EnvironmentSettingsPage,
) -> None:
    """Syncing a preset adds SDL_AUDIODRIVER to custom variables."""
    env_page.audio_vars_edit.setText("OTHER_VAR=value1")

    env_page._sync_audio_preset_to_custom_vars("pulseaudio")

    assert "SDL_AUDIODRIVER=pulseaudio" in env_page.audio_vars_edit.text()
    assert "OTHER_VAR=value1" in env_page.audio_vars_edit.text()


def test_sync_audio_preset_to_custom_vars_updates_existing_driver(
    env_page: EnvironmentSettingsPage,
) -> None:
    """Syncing a different preset updates the SDL_AUDIODRIVER value."""
    env_page.audio_vars_edit.setText("SDL_AUDIODRIVER=alsa OTHER=1")

    env_page._sync_audio_preset_to_custom_vars("pulseaudio")

    text = env_page.audio_vars_edit.text()
    assert "SDL_AUDIODRIVER=pulseaudio" in text
    assert "OTHER=1" in text
    assert "SDL_AUDIODRIVER=alsa" not in text


def test_sync_audio_preset_to_custom_vars_removes_for_default(
    env_page: EnvironmentSettingsPage,
) -> None:
    """Syncing 'default' preset removes SDL_AUDIODRIVER from custom vars."""
    env_page.audio_vars_edit.setText("SDL_AUDIODRIVER=pulseaudio OTHER=1")

    env_page._sync_audio_preset_to_custom_vars("default")

    text = env_page.audio_vars_edit.text()
    assert "SDL_AUDIODRIVER" not in text
    assert "OTHER=1" in text


def test_sync_audio_preset_to_custom_vars_removes_for_custom(
    env_page: EnvironmentSettingsPage,
) -> None:
    """Syncing 'custom' preset removes SDL_AUDIODRIVER from custom vars."""
    env_page.audio_vars_edit.setText("SDL_AUDIODRIVER=alsa OTHER=1")

    env_page._sync_audio_preset_to_custom_vars("custom")

    text = env_page.audio_vars_edit.text()
    assert "SDL_AUDIODRIVER" not in text
    assert "OTHER=1" in text


def test_sync_custom_vars_to_audio_preset_updates_preset(
    env_page: EnvironmentSettingsPage,
) -> None:
    """Syncing custom vars with SDL_AUDIODRIVER updates the preset combo."""
    env_page.audio_vars_edit.setText("SDL_AUDIODRIVER=pipewire OTHER=1")

    env_page._sync_custom_vars_to_audio_preset()

    # Check that preset changed to PipeWire
    current_index = env_page.audio_preset_combo.currentIndex()
    current_data = env_page.audio_preset_combo.itemData(current_index)
    assert current_data == "pipewire"


def test_sync_custom_vars_to_audio_preset_resets_for_missing_driver(
    env_page: EnvironmentSettingsPage,
) -> None:
    """Syncing custom vars without SDL_AUDIODRIVER resets preset to Default."""
    env_page.audio_vars_edit.setText("OTHER=1")

    env_page._sync_custom_vars_to_audio_preset()

    current_index = env_page.audio_preset_combo.currentIndex()
    current_data = env_page.audio_preset_combo.itemData(current_index)
    assert current_data == "default"


def test_sync_custom_vars_preserves_other_variables(
    env_page: EnvironmentSettingsPage,
) -> None:
    """Syncing preset preserves other custom variables."""
    env_page.audio_vars_edit.setText("DXVK_HUD=fps MANGOHUD=1")

    env_page._sync_audio_preset_to_custom_vars("pulseaudio")

    text = env_page.audio_vars_edit.text()
    assert "DXVK_HUD=fps" in text
    assert "MANGOHUD=1" in text
    assert "SDL_AUDIODRIVER=pulseaudio" in text


def test_sync_alsa_preset_sets_correct_audio_driver(
    env_page: EnvironmentSettingsPage,
) -> None:
    """Syncing ALSA preset sets SDL_AUDIODRIVER=alsa."""
    env_page.audio_vars_edit.setText("")

    env_page._sync_audio_preset_to_custom_vars("alsa")

    assert env_page.audio_vars_edit.text() == "SDL_AUDIODRIVER=alsa"


def test_sync_unknown_preset_leaves_custom_vars_untouched(
    env_page: EnvironmentSettingsPage,
) -> None:
    """Syncing an unknown preset (e.g. 'jack') does not modify the field."""
    env_page.audio_vars_edit.setText("FOO=1")

    env_page._sync_audio_preset_to_custom_vars("jack")

    assert env_page.audio_vars_edit.text() == "FOO=1"


def test_sync_invalid_audio_driver_keeps_default_preset(
    env_page: EnvironmentSettingsPage,
) -> None:
    """Syncing invalid SDL_AUDIODRIVER value keeps preset at Default."""
    env_page.audio_vars_edit.setText("SDL_AUDIODRIVER=invalid_backend OTHER=1")

    env_page._sync_custom_vars_to_audio_preset()

    current_index = env_page.audio_preset_combo.currentIndex()
    current_data = env_page.audio_preset_combo.itemData(current_index)
    assert current_data == "default"


def test_on_custom_vars_changed_triggers_sync(
    env_page: EnvironmentSettingsPage,
) -> None:
    """_on_custom_vars_changed triggers the sync to preset."""
    env_page.audio_vars_edit.setText("SDL_AUDIODRIVER=alsa")

    env_page._on_custom_vars_changed()

    current_index = env_page.audio_preset_combo.currentIndex()
    current_data = env_page.audio_preset_combo.itemData(current_index)
    assert current_data == "alsa"


def test_preset_selection_syncs_to_custom_vars(
    env_page: EnvironmentSettingsPage,
) -> None:
    """Syncing a preset updates the custom variables field."""
    env_page.audio_vars_edit.setText("OTHER=1")

    # Call the sync method directly (avoiding audio device detection)
    env_page._sync_audio_preset_to_custom_vars("pulseaudio")

    assert "SDL_AUDIODRIVER=pulseaudio" in env_page.audio_vars_edit.text()
    assert "OTHER=1" in env_page.audio_vars_edit.text()


def test_disable_overlay_checkbox_adds_ld_preload(
    env_page: EnvironmentSettingsPage,
) -> None:
    """Checking 'Disable Steam Overlay' adds LD_PRELOAD="" to custom vars."""
    env_page.audio_vars_edit.setText("OTHER=1")

    env_page.disable_steam_overlay_checkbox.setChecked(True)
    env_page._sync_disable_overlay_to_custom_vars()

    text = env_page.audio_vars_edit.text()
    assert 'LD_PRELOAD=""' in text
    assert "OTHER=1" in text


def test_disable_overlay_checkbox_removes_ld_preload(
    env_page: EnvironmentSettingsPage,
) -> None:
    """Unchecking 'Disable Steam Overlay' removes LD_PRELOAD from custom vars."""
    env_page.audio_vars_edit.setText('LD_PRELOAD="" OTHER=1')

    env_page.disable_steam_overlay_checkbox.setChecked(False)
    env_page._sync_disable_overlay_to_custom_vars()

    text = env_page.audio_vars_edit.text()
    assert "LD_PRELOAD" not in text
    assert "OTHER=1" in text


def test_custom_vars_with_ld_preload_updates_overlay_checkbox(
    env_page: EnvironmentSettingsPage,
) -> None:
    """Finding LD_PRELOAD="" in custom vars updates the overlay checkbox."""
    env_page.audio_vars_edit.setText('LD_PRELOAD="" OTHER=1')

    env_page._sync_custom_vars_to_disable_overlay()

    assert env_page.disable_steam_overlay_checkbox.isChecked()


def test_custom_vars_with_empty_ld_preload_updates_overlay_checkbox(
    env_page: EnvironmentSettingsPage,
) -> None:
    """Finding LD_PRELOAD= (empty value) in custom vars updates the overlay checkbox."""
    env_page.audio_vars_edit.setText("LD_PRELOAD= OTHER=1")

    env_page._sync_custom_vars_to_disable_overlay()

    assert env_page.disable_steam_overlay_checkbox.isChecked()


def test_custom_vars_without_ld_preload_resets_overlay_checkbox(
    env_page: EnvironmentSettingsPage,
) -> None:
    """Missing LD_PRELOAD in custom vars resets the overlay checkbox."""
    env_page.disable_steam_overlay_checkbox.setChecked(True)
    env_page.audio_vars_edit.setText("OTHER=1")

    env_page._sync_custom_vars_to_disable_overlay()

    assert not env_page.disable_steam_overlay_checkbox.isChecked()


def test_pulse_latency_checkbox_adds_latency_var(
    env_page: EnvironmentSettingsPage,
) -> None:
    """Checking 'Enable PulseAudio Latency' adds PULSE_LATENCY_MSEC to custom vars."""
    env_page.audio_vars_edit.setText("OTHER=1")
    env_page.enable_pulse_latency_checkbox.setChecked(True)
    env_page.audio_latency_spinbox.setValue(80)

    env_page._sync_pulse_latency_to_custom_vars()

    text = env_page.audio_vars_edit.text()
    assert "PULSE_LATENCY_MSEC=80" in text
    assert "OTHER=1" in text


def test_pulse_latency_checkbox_removes_latency_var(
    env_page: EnvironmentSettingsPage,
) -> None:
    """Unchecking 'Enable PulseAudio Latency' removes PULSE_LATENCY_MSEC from custom vars."""
    env_page.audio_vars_edit.setText("PULSE_LATENCY_MSEC=80 OTHER=1")
    env_page.enable_pulse_latency_checkbox.setChecked(True)

    env_page.enable_pulse_latency_checkbox.setChecked(False)
    env_page._sync_pulse_latency_to_custom_vars()

    text = env_page.audio_vars_edit.text()
    assert "PULSE_LATENCY_MSEC" not in text
    assert "OTHER=1" in text


def test_custom_vars_with_latency_updates_latency_controls(
    env_page: EnvironmentSettingsPage,
) -> None:
    """Finding PULSE_LATENCY_MSEC in custom vars updates the latency controls."""
    env_page.audio_vars_edit.setText("PULSE_LATENCY_MSEC=100 OTHER=1")

    env_page._sync_custom_vars_to_pulse_latency()

    assert env_page.enable_pulse_latency_checkbox.isChecked()
    assert env_page.audio_latency_spinbox.value() == 100


def test_custom_vars_with_pulse_backend_and_latency_enables_spinbox(
    env_page: EnvironmentSettingsPage,
) -> None:
    """PulseAudio backend + latency in custom vars keeps the spinbox usable."""
    env_page.audio_vars_edit.setText(
        "SDL_AUDIODRIVER=pulseaudio PULSE_LATENCY_MSEC=100"
    )

    env_page._env_vars.on_custom_vars_changed()

    assert env_page.enable_pulse_latency_checkbox.isChecked()
    assert env_page.audio_latency_spinbox.value() == 100
    assert env_page.audio_latency_spinbox.isEnabled()


def test_custom_vars_without_latency_resets_latency_controls(
    env_page: EnvironmentSettingsPage,
) -> None:
    """Missing PULSE_LATENCY_MSEC in custom vars resets the latency controls."""
    env_page.enable_pulse_latency_checkbox.setChecked(True)
    env_page.audio_latency_spinbox.setValue(100)
    env_page.audio_vars_edit.setText("OTHER=1")

    env_page._sync_custom_vars_to_pulse_latency()

    assert not env_page.enable_pulse_latency_checkbox.isChecked()
    # Spinbox should be disabled when checkbox is unchecked
    assert not env_page.audio_latency_spinbox.isEnabled()


def test_spinbox_change_updates_latency_var(
    env_page: EnvironmentSettingsPage,
) -> None:
    """Changing the latency spinbox value updates PULSE_LATENCY_MSEC in custom vars."""
    env_page.audio_vars_edit.setText("OTHER=1")
    env_page.enable_pulse_latency_checkbox.setChecked(True)
    env_page.audio_latency_spinbox.setValue(60)

    env_page.audio_latency_spinbox.setValue(100)
    env_page._on_pulse_latency_spinbox_changed()

    text = env_page.audio_vars_edit.text()
    assert "PULSE_LATENCY_MSEC=100" in text


class TestEnvVarsSectionGaps:
    """Cover remaining env_vars_section branches."""

    def test_sync_custom_vars_no_audio_driver_resets_combo(
        self, env_page: EnvironmentSettingsPage
    ) -> None:
        env_page.audio_preset_combo.setCurrentIndex(2)
        env_page.audio_vars_edit.blockSignals(True)
        env_page.audio_vars_edit.set_vars_dict({"FOO": "bar"})
        env_page.audio_vars_edit.blockSignals(False)
        env_page._env_vars.sync_custom_vars_to_audio_preset()
        assert env_page.audio_preset_combo.currentIndex() == 0

    def test_sync_custom_vars_invalid_pulse_latency_resets(
        self, env_page: EnvironmentSettingsPage
    ) -> None:
        env_page.enable_pulse_latency_checkbox.setChecked(True)
        env_page.audio_vars_edit.blockSignals(True)
        env_page.audio_vars_edit.set_vars_dict({"PULSE_LATENCY_MSEC": "abc"})
        env_page.audio_vars_edit.blockSignals(False)
        env_page._env_vars.sync_custom_vars_to_pulse_latency()
        assert env_page.enable_pulse_latency_checkbox.isChecked() is False


class TestSteamSectionResolve:
    """Cover SteamSection.resolve_steam_path."""

    def test_delegates_to_detector(
        self, env_page: EnvironmentSettingsPage, tmp_path: Any
    ) -> None:
        assert env_page._path_auto_detector is not None
        detector = cast(Any, env_page._path_auto_detector)
        detector.resolve_steam_path.return_value = tmp_path
        cast(Any, env_page.preferences_controller).get = lambda key, default=None: (
            str(tmp_path) if key == "steam_path" else default
        )
        result = env_page._steam.resolve_steam_path()
        assert result == tmp_path
        detector.resolve_steam_path.assert_called_once_with(str(tmp_path))

    def test_detector_result_passthrough(
        self, env_page: EnvironmentSettingsPage
    ) -> None:
        assert env_page._path_auto_detector is not None
        detector = cast(Any, env_page._path_auto_detector)
        detector.resolve_steam_path.return_value = Path("/detected")
        cast(Any, env_page.preferences_controller).get = (
            lambda key, default=None: default
        )
        result = env_page._steam.resolve_steam_path()
        assert result == Path("/detected")

    def test_no_detector_returns_none(self, qapp: Any) -> None:
        page = EnvironmentSettingsPage(MagicMock())
        cast(Any, page.preferences_controller).get = lambda key, default=None: (
            "/some/path" if key == "steam_path" else default
        )
        assert page._steam.resolve_steam_path() is None


class TestLaunchOptionsWorkerErrors:
    """Cover worker exception branch."""

    def test_run_oserror_emits_failed(self, qapp: Any) -> None:
        service = MagicMock()
        service.read_launch_options.side_effect = OSError("io")
        worker = LaunchOptionsImportWorker("", launch_options_service=service)
        failures: list[bool] = []
        worker.failed.connect(lambda: failures.append(True))
        worker._resolve_steam_path = lambda: Path("/tmp/steam")  # type: ignore[method-assign]
        worker.run()
        assert failures == [True]
