"""Tests for GeolocationSettingsPage."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtWidgets import QApplication

from core.config.default_config import DefaultConfig
from core.interfaces.infrastructure_interfaces import IPreferencesController
from gui.main.settings.geolocation_settings_page import GeolocationSettingsPage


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
def page(qapp: QApplication) -> GeolocationSettingsPage:
    return GeolocationSettingsPage(FakePrefs(), geolocation_service=MagicMock())


class TestLoadConfig:
    def test_load_config_server_source_branches(
        self, page: GeolocationSettingsPage
    ) -> None:
        """battlemetrics/steam_api/other map to display names."""
        geo_service: Any = page._geolocation_service
        prefs = FakePrefs({"SERVER_SOURCE": "battlemetrics"})
        page.load_config(prefs)
        geo_service.set_active_lookup.assert_called_once_with("maxmind")

        page.load_config(FakePrefs({"SERVER_SOURCE": "steam_api"}))
        page.load_config(FakePrefs({"SERVER_SOURCE": "dayz_sa_launcher"}))
        assert geo_service.set_active_lookup.call_count == 3


class TestSaveConfig:
    def test_invalid_coordinates_shows_dialog_and_returns(
        self, page: GeolocationSettingsPage
    ) -> None:
        prefs = FakePrefs()
        page.user_latitude_edit.setText("abc")
        with patch(
            "gui.main.settings.geolocation_settings_page."
            "BaseSettingsPage.show_validation_dialog"
        ) as dialog:
            page.save_config(prefs)
        dialog.assert_called_once()
        assert "USER_LATITUDE" not in prefs._overrides

    def test_valid_coordinates_saved(self, page: GeolocationSettingsPage) -> None:
        prefs = FakePrefs()
        page.user_latitude_edit.setText("48.85")
        page.user_longitude_edit.setText("2.35")
        page.save_config(prefs)
        assert prefs._overrides["USER_LATITUDE"] == "48.85"
        assert prefs._overrides["USER_LONGITUDE"] == "2.35"

    def test_offline_cache_disabled_clears_cache(
        self, page: GeolocationSettingsPage
    ) -> None:
        prefs = FakePrefs()
        page.user_latitude_edit.setText("")
        page.user_longitude_edit.setText("")
        page.use_offline_geolocation_cache_checkbox.setChecked(False)
        geo_service: Any = page._geolocation_service
        page.save_config(prefs)
        geo_service.clear_cache.assert_called_once()

    def test_offline_cache_clear_error_swallowed(
        self, page: GeolocationSettingsPage
    ) -> None:
        prefs = FakePrefs()
        page.user_latitude_edit.setText("")
        page.user_longitude_edit.setText("")
        page.use_offline_geolocation_cache_checkbox.setChecked(False)

        geo_service: Any = page._geolocation_service
        geo_service.clear_cache.side_effect = RuntimeError("no geo")
        page.save_config(prefs)

    def test_offline_cache_enabled_no_clear(
        self, page: GeolocationSettingsPage
    ) -> None:
        prefs = FakePrefs()
        page.user_latitude_edit.setText("")
        page.user_longitude_edit.setText("")
        page.use_offline_geolocation_cache_checkbox.setChecked(True)
        geo_service: Any = page._geolocation_service
        page.save_config(prefs)
        geo_service.clear_cache.assert_not_called()


class TestResetToDefaults:
    def test_reset_sets_defaults(self, page: GeolocationSettingsPage) -> None:
        prefs = FakePrefs()
        page.user_latitude_edit.setText("1.0")
        page.use_online_geo_checkbox.setChecked(True)
        page.reset_to_defaults(prefs)
        assert page.user_latitude_edit.text() == DefaultConfig.USER_LATITUDE
        assert page.user_longitude_edit.text() == DefaultConfig.USER_LONGITUDE
        assert page.use_online_geo_checkbox.isChecked() is False
        assert page.use_enhanced_geo_checkbox.isChecked() is True
        assert (
            page.use_offline_geolocation_cache_checkbox.isChecked()
            == DefaultConfig.USE_OFFLINE_GEOLOCATION_CACHE
        )


class TestValidateCoordinates:
    @pytest.mark.parametrize(
        "lat,lon,expected",
        [
            ("", "", True),
            ("48.85", "2.35", True),
            ("abc", "", False),
            ("", "xyz", False),
            ("91", "0", False),
            ("-91", "0", False),
            ("0", "181", False),
            ("0", "-181", False),
            ("90", "180", True),
        ],
    )
    def test_validate(
        self, page: GeolocationSettingsPage, lat: str, lon: str, expected: bool
    ) -> None:
        page.user_latitude_edit.setText(lat)
        page.user_longitude_edit.setText(lon)
        valid, _ = page._validate_coordinates()
        assert valid is expected


class TestValidateInputs:
    def test_invalid_coordinates_block_save(
        self, page: GeolocationSettingsPage
    ) -> None:
        page.user_latitude_edit.setText("999")
        errors = page.validate_inputs()
        assert errors
        assert "latitude" in errors[0].lower() or "99" in errors[0]

    def test_valid_coordinates_allow_save(self, page: GeolocationSettingsPage) -> None:
        page.user_latitude_edit.setText("48.85")
        page.user_longitude_edit.setText("2.35")
        assert page.validate_inputs() == []


class TestCoordinatesChanged:
    def test_invalid_marks_error_class(self, page: GeolocationSettingsPage) -> None:
        page.user_latitude_edit.setText("999")
        page._on_coordinates_changed("")
        assert page.user_latitude_edit.property("class") == "error"
        assert page.user_longitude_edit.property("class") == "error"

    def test_valid_clears_error_class(self, page: GeolocationSettingsPage) -> None:
        page.user_latitude_edit.setText("999")
        page._on_coordinates_changed("")
        page.user_latitude_edit.setText("10")
        page._on_coordinates_changed("")
        assert page.user_latitude_edit.property("class") == ""


class TestServerSourceChanged:
    def test_battlemetrics_disables_geo(self, page: GeolocationSettingsPage) -> None:
        page.preferences_controller = FakePrefs({"BATTLEMETRICS_API_ENABLED": True})
        page.on_server_source_changed("battlemetrics")
        assert not page.use_enhanced_geo_checkbox.isEnabled()
        assert not page.use_online_geo_checkbox.isEnabled()

    def test_battlemetrics_api_disabled_keeps_enabled(
        self, page: GeolocationSettingsPage
    ) -> None:
        page.preferences_controller = FakePrefs({"BATTLEMETRICS_API_ENABLED": False})
        page.on_server_source_changed("battlemetrics")
        assert page.use_enhanced_geo_checkbox.isEnabled()
        assert page.use_online_geo_checkbox.isEnabled()

    def test_other_source_enables_geo(self, page: GeolocationSettingsPage) -> None:
        page.preferences_controller = FakePrefs()
        page.on_server_source_changed("steam_api")
        assert page.use_enhanced_geo_checkbox.isEnabled()
        assert page.use_online_geo_checkbox.isEnabled()


class TestStateUpdates:
    def test_local_geo_state_online_enabled(
        self, page: GeolocationSettingsPage
    ) -> None:
        page.use_online_geo_checkbox.setChecked(True)
        page._update_local_geo_state()
        assert not page.use_enhanced_geo_checkbox.isEnabled()
        assert page.use_offline_geolocation_cache_checkbox.isEnabled()

    def test_local_geo_state_online_disabled(
        self, page: GeolocationSettingsPage
    ) -> None:
        page.use_online_geo_checkbox.setChecked(False)
        page.use_enhanced_geo_checkbox.setChecked(True)
        page._update_local_geo_state()
        assert page.use_enhanced_geo_checkbox.isEnabled()

    def test_online_geo_state_local_enabled(
        self, page: GeolocationSettingsPage
    ) -> None:
        page.use_enhanced_geo_checkbox.setChecked(True)
        page._update_online_geo_state()
        assert not page.use_online_geo_checkbox.isEnabled()

    def test_online_geo_state_local_disabled(
        self, page: GeolocationSettingsPage
    ) -> None:
        page.use_enhanced_geo_checkbox.setChecked(False)
        page._update_online_geo_state()
        assert page.use_online_geo_checkbox.isEnabled()

    def test_notice_states(self, page: GeolocationSettingsPage) -> None:
        page.use_enhanced_geo_checkbox.setChecked(True)
        page._update_dbip_notice_state()
        assert not page.dbip_notice.isHidden()
        page.use_enhanced_geo_checkbox.setChecked(False)
        page._update_dbip_notice_state()
        assert page.dbip_notice.isHidden()

        page.use_online_geo_checkbox.setChecked(True)
        page._update_ipapi_notice_state()
        assert not page.ipapi_notice.isHidden()
        page.use_online_geo_checkbox.setChecked(False)
        page._update_ipapi_notice_state()
        assert page.ipapi_notice.isHidden()

    def test_offline_cache_state_both_branches(
        self, page: GeolocationSettingsPage
    ) -> None:
        page.use_enhanced_geo_checkbox.setChecked(True)
        page._update_offline_cache_state()
        assert page.use_offline_geolocation_cache_checkbox.isEnabled()
        page.use_enhanced_geo_checkbox.setChecked(False)
        page._update_offline_cache_state()
        assert page.use_offline_geolocation_cache_checkbox.isEnabled()
