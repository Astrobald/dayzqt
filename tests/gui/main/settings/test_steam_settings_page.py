"""Tests for SteamSettingsPage."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtWidgets import QApplication

from core.config.default_config import DefaultConfig
from core.interfaces.infrastructure_interfaces import IPreferencesController
from gui.main.settings.steam_settings_page import SteamSettingsPage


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


@pytest.fixture
def page(qapp: QApplication) -> SteamSettingsPage:
    return SteamSettingsPage(FakePrefs())


class TestLoadConfig:
    def test_load_config_populates_fields(self, page: SteamSettingsPage) -> None:
        prefs = FakePrefs(
            {
                "USER_STEAM_ID": "76561198000000000",
                "STEAM_PATH": "/opt/steam",
                "STEAMAPPS_PATH": "/opt/steam/steamapps",
                "GAME_PATH": "/games/dayz",
                "use_direct_launch": True,
                "show_steam_output": True,
            }
        )
        page.load_config(prefs)
        assert page.steam_id_edit.text() == "76561198000000000"
        assert page.steam_path_edit.text() == "/opt/steam"
        assert page.steamapps_path_edit.text() == "/opt/steam/steamapps"
        assert page.dayz_path_edit.text() == "/games/dayz"
        assert page.use_direct_launch_checkbox.isChecked() is True
        assert page.show_steam_output_checkbox.isChecked() is True

    def test_load_config_none_paths_display_empty(
        self, page: SteamSettingsPage
    ) -> None:
        prefs = FakePrefs(
            {"STEAM_PATH": None, "STEAMAPPS_PATH": None, "GAME_PATH": None}
        )
        page.load_config(prefs)
        assert page.steam_path_edit.text() == ""
        assert page.steamapps_path_edit.text() == ""
        assert page.dayz_path_edit.text() == ""


class TestFormatPathValue:
    def test_none_and_empty_path_display_empty(self) -> None:
        assert SteamSettingsPage._format_path_value(None) == ""
        assert SteamSettingsPage._format_path_value(Path()) == ""
        assert SteamSettingsPage._format_path_value("") == ""

    def test_real_paths_displayed(self) -> None:
        assert SteamSettingsPage._format_path_value("/opt/steam") == "/opt/steam"
        assert SteamSettingsPage._format_path_value(Path("/opt/steam")) == "/opt/steam"


class TestPathPlaceholders:
    @pytest.fixture
    def detector(self) -> MagicMock:
        detector = MagicMock()
        detector.find_steam_path.return_value = Path("/detected/steam")
        detector.find_dayz_path.return_value = Path("/detected/dayz")
        return detector

    @pytest.fixture
    def detector_page(
        self, qapp: QApplication, detector: MagicMock
    ) -> SteamSettingsPage:
        return SteamSettingsPage(FakePrefs(), path_auto_detector=detector)

    def test_detect_paths_auto_detection(
        self, detector_page: SteamSettingsPage, detector: MagicMock
    ) -> None:
        result = detector_page._detect_paths("")
        assert result == {
            "steam": "/detected/steam",
            "steamapps": "/detected/steam/steamapps",
            "dayz": "/detected/dayz",
        }
        detector.find_dayz_path.assert_called_once_with(Path("/detected/steam"))

    def test_detect_paths_uses_typed_steam_path(
        self, detector_page: SteamSettingsPage, detector: MagicMock
    ) -> None:
        result = detector_page._detect_paths("/custom/steam")
        assert result["steam"] == "/custom/steam"
        assert result["steamapps"] == "/custom/steam/steamapps"
        detector.find_steam_path.assert_not_called()
        detector.find_dayz_path.assert_called_once_with(Path("/custom/steam"))

    def test_detect_paths_detection_failure(self, qapp: QApplication) -> None:
        detector = MagicMock()
        detector.find_steam_path.return_value = None
        page = SteamSettingsPage(FakePrefs(), path_auto_detector=detector)
        result = page._detect_paths("")
        assert result == {"steam": "", "steamapps": "", "dayz": ""}

    def test_on_detected_paths_sets_placeholders(
        self, detector_page: SteamSettingsPage
    ) -> None:
        detector_page._on_detected_paths(
            {"steam": "/s", "steamapps": "/s/steamapps", "dayz": "/d"}
        )
        assert detector_page.steam_path_edit.placeholderText() == "/s"
        assert detector_page.steamapps_path_edit.placeholderText() == "/s/steamapps"
        assert detector_page.dayz_path_edit.placeholderText() == "/d"

    def test_placeholders_cleared_on_empty_result(
        self, detector_page: SteamSettingsPage
    ) -> None:
        detector_page.steam_path_edit.setPlaceholderText("/old")
        detector_page._on_detected_paths({"steam": "", "steamapps": "", "dayz": ""})
        assert detector_page.steam_path_edit.placeholderText() == ""

    def test_no_detector_no_placeholder_update(self, qapp: QApplication) -> None:
        page = SteamSettingsPage(FakePrefs())
        page._update_path_placeholders()  # must not raise

    def test_text_change_schedules_debounced_detection(
        self, detector_page: SteamSettingsPage
    ) -> None:
        detector_page.steam_path_edit.setText("/typed/steam")
        assert detector_page._placeholder_timer.isActive() is True

    def test_text_change_without_detector_does_not_schedule(
        self, qapp: QApplication
    ) -> None:
        page = SteamSettingsPage(FakePrefs())
        page.steam_path_edit.setText("/typed/steam")
        assert page._placeholder_timer.isActive() is False

    def test_detect_paths_tagged_returns_input_and_result(
        self, detector_page: SteamSettingsPage
    ) -> None:
        tagged = detector_page._detect_paths_tagged("/custom/steam")
        assert tagged[0] == "/custom/steam"
        assert tagged[1]["steam"] == "/custom/steam"

    def test_tagged_result_applied_when_input_unchanged(
        self, detector_page: SteamSettingsPage
    ) -> None:
        detector_page.steam_path_edit.setText("/custom/steam")
        detector_page._on_detected_paths_tagged(
            ("/custom/steam", {"steam": "/s", "steamapps": "/sa", "dayz": "/d"})
        )
        assert detector_page.steam_path_edit.placeholderText() == "/s"
        assert detector_page.dayz_path_edit.placeholderText() == "/d"

    def test_stale_tagged_result_is_dropped(
        self, detector_page: SteamSettingsPage
    ) -> None:
        detector_page.steam_path_edit.setText("/new/steam")
        detector_page._on_detected_paths_tagged(
            ("/old/steam", {"steam": "/s", "steamapps": "/sa", "dayz": "/d"})
        )
        assert detector_page.steam_path_edit.placeholderText() == ""
        assert detector_page.dayz_path_edit.placeholderText() == ""

    def test_load_config_does_not_schedule_debounced_detection(
        self, detector_page: SteamSettingsPage
    ) -> None:
        detector_page.load_config(FakePrefs())
        assert detector_page._placeholder_timer.isActive() is False


class TestBrowseHandlers:
    def test_browse_steam_path(self, page: SteamSettingsPage) -> None:
        with patch(
            "gui.main.settings.steam_settings_page.QFileDialog." "getExistingDirectory",
            return_value="/opt/steam",
        ):
            page._on_browse_steam_path()
        assert page.steam_path_edit.text() == "/opt/steam"

    def test_browse_steam_path_cancelled(self, page: SteamSettingsPage) -> None:
        page.steam_path_edit.setText("/keep")
        with patch(
            "gui.main.settings.steam_settings_page.QFileDialog." "getExistingDirectory",
            return_value="",
        ):
            page._on_browse_steam_path()
        assert page.steam_path_edit.text() == "/keep"

    def test_browse_steamapps_path(self, page: SteamSettingsPage) -> None:
        with patch(
            "gui.main.settings.steam_settings_page.QFileDialog." "getExistingDirectory",
            return_value="/opt/steam/steamapps",
        ):
            page._on_browse_steamapps_path()
        assert page.steamapps_path_edit.text() == "/opt/steam/steamapps"

    def test_browse_dayz_path(self, page: SteamSettingsPage) -> None:
        with patch(
            "gui.main.settings.steam_settings_page.QFileDialog." "getExistingDirectory",
            return_value="/games/dayz",
        ):
            page._on_browse_dayz_path()
        assert page.dayz_path_edit.text() == "/games/dayz"


class TestSaveConfig:
    def test_valid_steam_id_saved(self, page: SteamSettingsPage) -> None:
        prefs = FakePrefs()
        page.steam_id_edit.setText("76561198000000000")
        page.save_config(prefs)
        assert prefs._overrides["USER_STEAM_ID"] == "76561198000000000"

    def test_invalid_steam_id_shows_warning_and_returns(
        self, page: SteamSettingsPage
    ) -> None:
        bridge = MagicMock()
        page._gui_bridge_service = bridge
        prefs = FakePrefs()
        page.steam_id_edit.setText("123")
        page.save_config(prefs)
        bridge.show_warning.assert_called_once()
        assert "USER_STEAM_ID" not in prefs._overrides

    def test_invalid_steam_id_no_bridge(self, page: SteamSettingsPage) -> None:
        page._gui_bridge_service = None
        prefs = FakePrefs()
        page.steam_id_edit.setText("123")
        page.save_config(prefs)
        assert "USER_STEAM_ID" not in prefs._overrides

    def test_bridge_error_swallowed(self, page: SteamSettingsPage) -> None:
        bridge = MagicMock()
        bridge.show_warning.side_effect = RuntimeError("no gui")
        page._gui_bridge_service = bridge
        prefs = FakePrefs()
        page.steam_id_edit.setText("123")
        page.save_config(prefs)
        assert "USER_STEAM_ID" not in prefs._overrides

    def test_empty_steam_id_saved(self, page: SteamSettingsPage) -> None:
        prefs = FakePrefs()
        page.steam_id_edit.setText("")
        page.save_config(prefs)
        assert prefs._overrides["USER_STEAM_ID"] == ""


class TestValidateInputs:
    def test_valid_inputs_no_errors(self, page: SteamSettingsPage) -> None:
        page.steam_id_edit.setText("76561198000000000")
        page.steam_path_edit.setText("/opt/steam")
        page.steamapps_path_edit.setText("/opt/steam/steamapps")
        page.dayz_path_edit.setText("/games/dayz")
        assert page.validate_inputs() == []

    def test_invalid_steam_id_error(self, page: SteamSettingsPage) -> None:
        page.steam_id_edit.setText("abc")
        errors = page.validate_inputs()
        assert any("Steam ID" in e for e in errors)

    def test_null_byte_path_error(self, page: SteamSettingsPage) -> None:
        page.steam_path_edit.setText("/opt/\x00steam")
        errors = page.validate_inputs()
        assert any("null bytes" in e for e in errors)

    def test_path_traversal_error(self, page: SteamSettingsPage) -> None:
        page.dayz_path_edit.setText("/games/../dayz")
        errors = page.validate_inputs()
        assert any("path traversal" in e for e in errors)

    def test_empty_fields_skipped(self, page: SteamSettingsPage) -> None:
        page.steam_path_edit.setText("")
        page.steamapps_path_edit.setText("")
        page.dayz_path_edit.setText("")
        assert page.validate_inputs() == []


class TestValidatePath:
    def test_null_byte_returns_early(self, page: SteamSettingsPage) -> None:
        errors = page._validate_path("Field", "/a\x00b")
        assert errors == ["Field contains invalid null bytes"]

    def test_traversal_detected(self, page: SteamSettingsPage) -> None:
        errors = page._validate_path("Field", "/a/../b")
        assert errors == ["Field contains invalid path traversal sequences"]

    def test_clean_path_no_errors(self, page: SteamSettingsPage) -> None:
        assert page._validate_path("Field", "/opt/steam") == []


class TestResetToDefaults:
    def test_reset(self, page: SteamSettingsPage) -> None:
        prefs = FakePrefs()
        page.steam_id_edit.setText("76561198000000000")
        page.steam_path_edit.setText("/custom")
        page.use_direct_launch_checkbox.setChecked(True)
        page.reset_to_defaults(prefs)
        assert page.steam_id_edit.text() == ""
        assert page.steam_path_edit.text() == str(DefaultConfig.STEAM_PATH)
        assert page.steamapps_path_edit.text() == str(DefaultConfig.STEAMAPPS_PATH)
        assert page.dayz_path_edit.text() == ""
        assert (
            page.use_direct_launch_checkbox.isChecked()
            == DefaultConfig.USE_DIRECT_LAUNCH
        )
        assert page.show_steam_output_checkbox.isChecked() is False


class TestValidateSteamId:
    @pytest.mark.parametrize(
        "steam_id,expected",
        [
            ("76561198000000000", True),
            ("7656119800000000", False),  # 16 digits
            ("765611980000000000", False),  # 18 digits
            ("16561198000000000", False),  # wrong prefix
            ("7656119800000000a", False),  # non-digit
            ("", False),
        ],
    )
    def test_validate(self, steam_id: str, expected: bool) -> None:
        assert SteamSettingsPage._validate_steam_id(steam_id) is expected
