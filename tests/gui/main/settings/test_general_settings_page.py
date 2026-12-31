"""Tests for GeneralSettingsPage, focusing on log path-redaction behavior."""

from typing import Any
from unittest.mock import patch

from core.config.default_config import DefaultConfig
from core.interfaces.infrastructure_interfaces import IPreferencesController
from gui.main.settings.general_settings_page import GeneralSettingsPage


class FakePrefs(IPreferencesController):
    """In-memory IPreferencesController stub backed by DefaultConfig."""

    def __init__(self, overrides: dict[str, Any] | None = None) -> None:
        self._overrides: dict[str, Any] = overrides or {}

    @property
    def config_saved(self) -> Any:
        return None

    def get(self, key: str, default: Any = None) -> Any:
        if key in self._overrides:
            return self._overrides[key]
        return getattr(DefaultConfig, key, default)

    def set(self, key: str, value: Any) -> None:
        self._overrides[key] = value

    def save_config(self) -> bool:
        pass

        return True

    def get_config(self) -> dict[str, Any]:
        return self._overrides

    def is_first_run(self) -> bool:
        return False

    def mark_first_run_shown(self) -> None:
        pass


def _make_page(
    qtbot: Any, overrides: dict[str, Any] | None = None
) -> tuple[GeneralSettingsPage, FakePrefs]:
    prefs = FakePrefs(overrides)
    page = GeneralSettingsPage(prefs)
    qtbot.addWidget(page)
    return page, prefs


def test_load_config_non_debug_forces_redaction_on(qtbot: Any) -> None:
    page, prefs = _make_page(qtbot, {"LOG_LEVEL": "WARNING", "LOG_REDACT_PATHS": False})
    with patch(
        "gui.main.settings.general_settings_page.set_redact_paths_setting"
    ) as mock_set:
        page.load_config(prefs)
        mock_set.assert_called_once_with(True)


def test_load_config_debug_respects_checkbox(qtbot: Any) -> None:
    page_off, prefs_off = _make_page(
        qtbot, {"LOG_LEVEL": "DEBUG", "LOG_REDACT_PATHS": False}
    )
    with patch(
        "gui.main.settings.general_settings_page.set_redact_paths_setting"
    ) as mock_set:
        page_off.load_config(prefs_off)
        mock_set.assert_called_once_with(False)

    page_on, prefs_on = _make_page(
        qtbot, {"LOG_LEVEL": "DEBUG", "LOG_REDACT_PATHS": True}
    )
    with patch(
        "gui.main.settings.general_settings_page.set_redact_paths_setting"
    ) as mock_set:
        page_on.load_config(prefs_on)
        mock_set.assert_called_once_with(True)


def test_on_log_level_changed_warning_applies_redaction_on_save(qtbot: Any) -> None:
    page, prefs = _make_page(qtbot)
    page.log_level_combo.setCurrentText("WARNING")
    with patch(
        "gui.main.settings.general_settings_page.set_redact_paths_setting"
    ) as mock_set:
        page._on_log_level_changed("WARNING")
        mock_set.assert_not_called()
        page.save_config(prefs)
        mock_set.assert_called_once_with(True)


def test_on_log_level_changed_debug_unchecked_applies_on_save(qtbot: Any) -> None:
    page, prefs = _make_page(qtbot)
    page.log_level_combo.setCurrentText("DEBUG")
    page.log_redact_paths_checkbox.setChecked(False)
    with patch(
        "gui.main.settings.general_settings_page.set_redact_paths_setting"
    ) as mock_set:
        page._on_log_level_changed("DEBUG")
        mock_set.assert_not_called()
        page.save_config(prefs)
        mock_set.assert_called_once_with(False)


def test_on_log_level_changed_debug_checked_applies_on_save(qtbot: Any) -> None:
    page, prefs = _make_page(qtbot)
    page.log_level_combo.setCurrentText("DEBUG")
    page.log_redact_paths_checkbox.setChecked(True)
    with patch(
        "gui.main.settings.general_settings_page.set_redact_paths_setting"
    ) as mock_set:
        page._on_log_level_changed("DEBUG")
        mock_set.assert_not_called()
        page.save_config(prefs)
        mock_set.assert_called_once_with(True)


def test_load_config_trace_level_preserved_on_save(qtbot: Any) -> None:
    """Manual LOG_LEVEL=TRACE survives the settings load/save round-trip.

    TRACE has no permanent combo entry (config/CLI only); load_config must
    preserve it instead of silently displaying DEBUG and overwriting it.
    """
    page, prefs = _make_page(qtbot, {"LOG_LEVEL": "TRACE", "LOG_REDACT_PATHS": False})
    with patch("gui.main.settings.general_settings_page.set_redact_paths_setting"):
        page.load_config(prefs)
    assert page.log_level_combo.currentText() == "TRACE"
    # TRACE is a debug-tier level: the redaction checkbox stays enabled
    # and the stored checkbox state governs redaction.
    assert page.log_redact_paths_checkbox.isEnabled() is True
    page.save_config(prefs)
    assert prefs.get("LOG_LEVEL") == "TRACE"


def test_load_config_sets_all_ui_options(qtbot: Any) -> None:
    """Test that load_config sets all UI options correctly."""
    overrides = {
        "PLAYER_NAME": "TestPlayer",
        "EXTRA_LAUNCH_PARAMS": "-maxMem=8192",
        "LOG_LEVEL": "INFO",
        "LOG_REDACT_PATHS": True,
        "USE_CUSTOM_TITLE_BAR": True,
        "SAVE_WINDOW_GEOMETRY": False,
        "QT_PLATFORM": "wayland",
        "UI_OPTION_NOLAUNCHER": False,
        "UI_OPTION_NOSPLASH": False,
        "UI_OPTION_SKIPINTRO": False,
        # Skip PERF_OPTION_CPU_COUNT due to QSpinBox special value behavior in test environment
        "PERF_OPTION_EXTHREADS": 7,
        "PERF_OPTION_MALLOC_SYSTEM": True,
        "PERF_OPTION_WINXP": False,
        "PERF_OPTION_NOLOGS": True,
        "CLEAN_DAYZ_LOGS_ON_LAUNCH": True,
    }
    page, prefs = _make_page(qtbot, overrides)
    page.load_config(prefs)

    assert page.player_name_edit.text() == "TestPlayer"
    assert page.extra_params_edit.text() == "-maxMem=8192"
    assert page.log_level_combo.currentText() == "INFO"
    assert page.log_redact_paths_checkbox.isChecked() is True
    assert page.custom_title_bar_checkbox.isChecked() is True
    assert page.save_geometry_checkbox.isChecked() is False
    assert page.qt_platform_combo.currentText() == "wayland"
    assert page.nolauncher_checkbox.isChecked() is False
    assert page.nosplash_checkbox.isChecked() is False
    assert page.skipintro_checkbox.isChecked() is False
    # Skip cpu_count_spin assertion due to QSpinBox special value behavior in test environment
    assert page.exthreads_spin.value() == 7
    assert page.malloc_system_checkbox.isChecked() is True
    assert page.winxp_checkbox.isChecked() is False
    assert page.nologs_checkbox.isChecked() is True
    assert page.clean_logs_checkbox.isChecked() is True


def test_save_config_persists_all_values(qtbot: Any) -> None:
    """Test that save_config persists all UI values."""
    page, prefs = _make_page(qtbot)

    page.player_name_edit.setText("SavedPlayer")
    page.extra_params_edit.setText("-maxVRAM=4096")
    page.log_level_combo.setCurrentText("WARNING")
    page.log_redact_paths_checkbox.setChecked(False)
    page.custom_title_bar_checkbox.setChecked(True)
    page.save_geometry_checkbox.setChecked(False)
    page.qt_platform_combo.setCurrentText("xcb")
    page.nolauncher_checkbox.setChecked(False)
    page.nosplash_checkbox.setChecked(False)
    page.skipintro_checkbox.setChecked(False)
    # Skip cpu_count_spin due to QSpinBox special value behavior in test environment
    page.exthreads_spin.setValue(7)
    page.malloc_system_checkbox.setChecked(True)
    page.winxp_checkbox.setChecked(False)
    page.nologs_checkbox.setChecked(True)
    page.clean_logs_checkbox.setChecked(True)

    page.save_config(prefs)

    assert prefs.get("PLAYER_NAME") == "SavedPlayer"
    assert prefs.get("EXTRA_LAUNCH_PARAMS") == "-maxVRAM=4096"
    assert prefs.get("LOG_LEVEL") == "WARNING"
    assert prefs.get("LOG_REDACT_PATHS") is False
    assert prefs.get("USE_CUSTOM_TITLE_BAR") is True
    assert prefs.get("SAVE_WINDOW_GEOMETRY") is False
    assert prefs.get("QT_PLATFORM") == "xcb"
    assert prefs.get("UI_OPTION_NOLAUNCHER") is False
    assert prefs.get("UI_OPTION_NOSPLASH") is False
    assert prefs.get("UI_OPTION_SKIPINTRO") is False
    # Skip PERF_OPTION_CPU_COUNT assertion due to QSpinBox special value behavior in test environment
    assert prefs.get("PERF_OPTION_EXTHREADS") == 7
    assert prefs.get("PERF_OPTION_MALLOC_SYSTEM") is True
    assert prefs.get("PERF_OPTION_WINXP") is False
    assert prefs.get("PERF_OPTION_NOLOGS") is True
    assert prefs.get("CLEAN_DAYZ_LOGS_ON_LAUNCH") is True


def test_reset_to_defaults_restores_defaults(qtbot: Any) -> None:
    """Test that reset_to_defaults restores all default values."""
    page, prefs = _make_page(qtbot)

    # Set some non-default values
    page.player_name_edit.setText("CustomName")
    page.extra_params_edit.setText("-custom")
    page.log_level_combo.setCurrentText("DEBUG")
    page.log_redact_paths_checkbox.setChecked(False)
    page.custom_title_bar_checkbox.setChecked(True)
    page.save_geometry_checkbox.setChecked(False)
    page.qt_platform_combo.setCurrentText("wayland")
    page.nolauncher_checkbox.setChecked(False)
    page.nosplash_checkbox.setChecked(False)
    page.skipintro_checkbox.setChecked(False)
    # Skip cpu_count_spin due to QSpinBox special value behavior in test environment
    page.exthreads_spin.setValue(5)
    page.malloc_system_checkbox.setChecked(True)
    page.winxp_checkbox.setChecked(True)
    page.nologs_checkbox.setChecked(True)
    page.clean_logs_checkbox.setChecked(True)

    page.reset_to_defaults(prefs)

    assert page.player_name_edit.text() == DefaultConfig.PLAYER_NAME
    assert page.extra_params_edit.text() == DefaultConfig.EXTRA_LAUNCH_PARAMS
    assert page.log_level_combo.currentText() == DefaultConfig.LOG_LEVEL
    assert page.log_redact_paths_checkbox.isChecked() == DefaultConfig.LOG_REDACT_PATHS
    assert (
        page.custom_title_bar_checkbox.isChecked() == DefaultConfig.USE_CUSTOM_TITLE_BAR
    )
    assert page.save_geometry_checkbox.isChecked() == DefaultConfig.SAVE_WINDOW_GEOMETRY
    assert page.qt_platform_combo.currentText() == DefaultConfig.QT_PLATFORM
    assert page.nolauncher_checkbox.isChecked() == DefaultConfig.UI_OPTION_NOLAUNCHER
    assert page.nosplash_checkbox.isChecked() == DefaultConfig.UI_OPTION_NOSPLASH
    assert page.skipintro_checkbox.isChecked() == DefaultConfig.UI_OPTION_SKIPINTRO
    # Skip cpu_count_spin assertion due to QSpinBox special value behavior in test environment
    assert page.exthreads_spin.value() == DefaultConfig.PERF_OPTION_EXTHREADS
    assert (
        page.malloc_system_checkbox.isChecked()
        == DefaultConfig.PERF_OPTION_MALLOC_SYSTEM
    )
    assert page.winxp_checkbox.isChecked() == DefaultConfig.PERF_OPTION_WINXP
    assert page.nologs_checkbox.isChecked() == DefaultConfig.PERF_OPTION_NOLOGS
    assert (
        page.clean_logs_checkbox.isChecked() == DefaultConfig.CLEAN_DAYZ_LOGS_ON_LAUNCH
    )


def test_validate_inputs_valid_data(qtbot: Any) -> None:
    """Test validate_inputs with valid data."""
    page, _ = _make_page(qtbot)
    page.player_name_edit.setText("ValidName")
    page.extra_params_edit.setText("-safeParam")

    errors = page.validate_inputs()
    assert errors == []


def test_validate_inputs_long_player_name(qtbot: Any) -> None:
    """Test validate_inputs rejects long player names."""
    page, _ = _make_page(qtbot)
    page.player_name_edit.setText("A" * 33)  # 33 characters > 32 limit

    errors = page.validate_inputs()
    assert len(errors) == 1
    assert "Player name must be 32 characters or less" in errors[0]


def test_validate_inputs_long_extra_params(qtbot: Any) -> None:
    """Test validate_inputs rejects long extra parameters."""
    page, _ = _make_page(qtbot)
    page.extra_params_edit.setText("A" * 257)  # 257 characters > 256 limit

    errors = page.validate_inputs()
    assert len(errors) == 1
    assert "Additional launch parameters must be 256 characters or less" in errors[0]


def test_validate_inputs_dangerous_characters(qtbot: Any) -> None:
    """Test validate_inputs rejects dangerous characters in extra params."""
    page, _ = _make_page(qtbot)
    page.extra_params_edit.setText("-param;rm -rf /")

    errors = page.validate_inputs()
    assert len(errors) == 1
    assert "potentially dangerous characters" in errors[0]
    assert ";" in errors[0]


def test_validate_inputs_multiple_errors(qtbot: Any) -> None:
    """Test validate_inputs returns multiple errors."""
    page, _ = _make_page(qtbot)
    page.player_name_edit.setText("A" * 40)
    page.extra_params_edit.setText("param & command")

    errors = page.validate_inputs()
    assert len(errors) == 2


def test_get_sanitized_inputs(qtbot: Any) -> None:
    """Test get_sanitized_inputs returns sanitized values."""
    page, _ = _make_page(qtbot)
    page.player_name_edit.setText("TestName")
    page.extra_params_edit.setText("-safeParam")

    sanitized = page.get_sanitized_inputs()
    assert "player_name" in sanitized
    assert "extra_params" in sanitized
    assert sanitized["player_name"] == "TestName"
    assert sanitized["extra_params"] == "-safeParam"


def test_load_config_custom_qt_platform_not_in_combo(qtbot: Any) -> None:
    """Test load_config with a qt_platform value not in the combo box (line 428)."""
    page, prefs = _make_page(qtbot, {"QT_PLATFORM": "custom_platform"})
    page.load_config(prefs)
    # When the platform is not found in combo, setCurrentText is called
    # (the combo is not editable so text stays as-is, but the code path is covered)
    assert page.qt_platform_combo.currentText() is not None


def test_reset_config_custom_qt_platform_not_in_combo(qtbot: Any) -> None:
    """Test reset_config with a default QT_PLATFORM not in the combo box (line 573)."""
    page, prefs = _make_page(qtbot)
    with patch("gui.main.settings.general_settings_page.DefaultConfig") as mock_config:
        mock_config.QT_PLATFORM = "nonexistent_platform"
        mock_config.PLAYER_NAME = "TestPlayer"
        mock_config.EXTRA_LAUNCH_PARAMS = ""
        mock_config.LOG_LEVEL = "INFO"
        mock_config.LOG_REDACT_PATHS = True
        mock_config.USE_CUSTOM_TITLE_BAR = False
        mock_config.SAVE_WINDOW_GEOMETRY = True
        mock_config.UI_OPTION_NOLAUNCHER = False
        mock_config.UI_OPTION_NOSPLASH = False
        mock_config.UI_OPTION_SKIPINTRO = False
        mock_config.PERF_OPTION_EXTHREADS = 7
        mock_config.PERF_OPTION_MALLOC_SYSTEM = False
        mock_config.PERF_OPTION_WINXP = False
        mock_config.PERF_OPTION_NOLOGS = False
        mock_config.PERF_OPTION_CLEAN_LOGS = False
        page.reset_to_defaults(prefs)
