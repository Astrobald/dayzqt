"""
Tests for the BattleMetrics API master-switch gating in the settings UI.

Covers two behaviors:
- ApiSettingsPage: the API key field is greyed out unless the master switch
  checkbox is enabled, and toggling it emits ``battlemetrics_api_enabled_changed``.
- NetworkSettingsPage: the "BattleMetrics API" server-source combo entry is
  disabled (non-selectable) unless the API is enabled, and selecting it while
  disabled falls back to Steam API.
"""

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtGui import QStandardItemModel
from PyQt6.QtWidgets import QApplication

from core.config.default_config import DefaultConfig
from gui.main.settings.api_settings_page import ApiSettingsPage
from gui.main.settings.geolocation_settings_page import GeolocationSettingsPage
from gui.main.settings.network_settings_page import NetworkSettingsPage


@pytest.fixture(scope="session")
def qapp() -> Any:
    """Create QApplication instance for tests."""
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture
def prefs() -> MagicMock:
    """Preferences controller returning falsy defaults."""
    mock = MagicMock()
    mock.get.return_value = False
    return mock


class TestApiSettingsPageKeyGating:
    """The API key field must follow the master-switch checkbox state."""

    def test_key_field_disabled_by_default(self, qapp: Any, prefs: MagicMock) -> None:
        page = ApiSettingsPage(prefs)
        assert page.battlemetrics_api_enabled_checkbox.isChecked() is False
        assert page.battlemetrics_api_key_edit.isEnabled() is False

    def test_toggle_enables_key_field_and_emits_signal(
        self, qapp: Any, prefs: MagicMock
    ) -> None:
        page = ApiSettingsPage(prefs)
        received: list[bool] = []
        page.battlemetrics_api_enabled_changed.connect(received.append)

        page.battlemetrics_api_enabled_checkbox.setChecked(True)
        assert page.battlemetrics_api_key_edit.isEnabled() is True
        assert received == [True]

        page.battlemetrics_api_enabled_checkbox.setChecked(False)
        assert page.battlemetrics_api_key_edit.isEnabled() is False
        assert received == [True, False]

    def test_dzsa_toggle_emits_signal(self, qapp: Any, prefs: MagicMock) -> None:
        page = ApiSettingsPage(prefs)
        received: list[bool] = []
        page.dzsa_api_enabled_changed.connect(received.append)

        page.dzsa_api_enabled_checkbox.setChecked(True)
        page.dzsa_api_enabled_checkbox.setChecked(False)
        assert received == [True, False]


class TestNetworkSettingsPageSourceGating:
    """The BattleMetrics combo entry must follow the master-switch state."""

    @staticmethod
    def _bm_item_enabled(page: NetworkSettingsPage) -> bool:
        combo = page.individual_source_combo
        index = combo.findText("BattleMetrics API")
        model = combo.model()
        assert isinstance(model, QStandardItemModel)
        item = model.item(index)
        assert item is not None
        return item.isEnabled()

    def test_bm_entry_disabled_by_default(self, qapp: Any, prefs: MagicMock) -> None:
        page = NetworkSettingsPage(prefs)
        page.set_battlemetrics_api_enabled(False)
        assert self._bm_item_enabled(page) is False

    def test_bm_entry_enabled_when_api_enabled(
        self, qapp: Any, prefs: MagicMock
    ) -> None:
        page = NetworkSettingsPage(prefs)
        page.set_battlemetrics_api_enabled(True)
        assert self._bm_item_enabled(page) is True

    def test_selecting_bm_then_disabling_falls_back_to_steam(
        self, qapp: Any, prefs: MagicMock
    ) -> None:
        page = NetworkSettingsPage(prefs)
        combo = page.individual_source_combo
        combo.setCurrentIndex(combo.findText("BattleMetrics API"))

        page.set_battlemetrics_api_enabled(False)

        assert combo.currentText() == "Steam API"
        assert self._bm_item_enabled(page) is False


class TestNetworkSettingsPageDzsaGating:
    """The DZSA combo entry must follow the DZSA master-switch state."""

    @staticmethod
    def _item_enabled(page: NetworkSettingsPage, text: str) -> bool:
        combo = page.individual_source_combo
        index = combo.findText(text)
        model = combo.model()
        assert isinstance(model, QStandardItemModel)
        item = model.item(index)
        assert item is not None
        return item.isEnabled()

    def test_dzsa_entry_disabled_when_api_disabled(
        self, qapp: Any, prefs: MagicMock
    ) -> None:
        page = NetworkSettingsPage(prefs)
        page.set_dzsa_api_enabled(False)
        assert self._item_enabled(page, "DayZ SALauncher") is False

    def test_dzsa_entry_enabled_when_api_enabled(
        self, qapp: Any, prefs: MagicMock
    ) -> None:
        page = NetworkSettingsPage(prefs)
        page.set_dzsa_api_enabled(True)
        assert self._item_enabled(page, "DayZ SALauncher") is True

    def test_disabling_dzsa_and_bm_falls_back_to_steam(
        self, qapp: Any, prefs: MagicMock
    ) -> None:
        # Mirrors the default scenario (BM off): once both free-of-charge and
        # paid alternatives to Steam are greyed, the selection lands on Steam.
        page = NetworkSettingsPage(prefs)
        combo = page.individual_source_combo
        combo.setCurrentIndex(combo.findText("DayZ SALauncher"))

        page.set_battlemetrics_api_enabled(False)
        page.set_dzsa_api_enabled(False)

        assert combo.currentText() == "Steam API"
        assert self._item_enabled(page, "DayZ SALauncher") is False


class TestGeolocationGeoIpGating:
    """GeoIP options must stay enabled unless BattleMetrics is actually used."""

    @staticmethod
    def _prefs(bm_api_enabled: bool) -> MagicMock:
        mock = MagicMock()
        mock.get.side_effect = lambda key, default=None: (
            bm_api_enabled if key == "BATTLEMETRICS_API_ENABLED" else default
        )
        return mock

    def test_geoip_enabled_for_steam_source(self, qapp: Any) -> None:
        page = GeolocationSettingsPage(self._prefs(bm_api_enabled=False))
        page.on_server_source_changed("steam_api")
        assert page.use_online_geo_checkbox.isEnabled() is True
        assert page.use_enhanced_geo_checkbox.isEnabled() is True

    def test_geoip_enabled_for_dzsa_source(self, qapp: Any) -> None:
        page = GeolocationSettingsPage(self._prefs(bm_api_enabled=False))
        page.on_server_source_changed("dayz_sa_launcher")
        assert page.use_online_geo_checkbox.isEnabled() is True
        assert page.use_enhanced_geo_checkbox.isEnabled() is True

    def test_geoip_enabled_when_bm_source_but_api_disabled(self, qapp: Any) -> None:
        # "battlemetrics" persisted but master switch off -> runtime uses DZSA,
        # so GeoIP must remain available.
        page = GeolocationSettingsPage(self._prefs(bm_api_enabled=False))
        page.on_server_source_changed("battlemetrics")
        assert page.use_online_geo_checkbox.isEnabled() is True
        assert page.use_enhanced_geo_checkbox.isEnabled() is True

    def test_geoip_disabled_when_bm_source_and_api_enabled(self, qapp: Any) -> None:
        page = GeolocationSettingsPage(self._prefs(bm_api_enabled=True))
        page.on_server_source_changed("battlemetrics")
        assert page.use_online_geo_checkbox.isEnabled() is False
        assert page.use_enhanced_geo_checkbox.isEnabled() is False


class TestApiSettingsPageValidation:
    """Cover validate_inputs, reset_to_defaults and _is_valid_api_key."""

    def test_validate_inputs_empty_keys_no_errors(
        self, qapp: Any, prefs: MagicMock
    ) -> None:
        page = ApiSettingsPage(prefs)
        assert page.validate_inputs() == []

    def test_validate_inputs_valid_keys(self, qapp: Any, prefs: MagicMock) -> None:
        page = ApiSettingsPage(prefs)
        page.battlemetrics_api_key_edit.setText("abc123")
        page.steam_api_key_edit.setText("key-with_underscore")
        assert page.validate_inputs() == []

    def test_validate_inputs_invalid_bm_key(self, qapp: Any, prefs: MagicMock) -> None:
        page = ApiSettingsPage(prefs)
        page.battlemetrics_api_key_edit.setText("bad key!")
        errors = page.validate_inputs()
        assert any("BattleMetrics" in e for e in errors)

    def test_validate_inputs_invalid_steam_key(
        self, qapp: Any, prefs: MagicMock
    ) -> None:
        page = ApiSettingsPage(prefs)
        page.steam_api_key_edit.setText("bad key!")
        errors = page.validate_inputs()
        assert any("Steam" in e for e in errors)

    def test_reset_to_defaults(self, qapp: Any, prefs: MagicMock) -> None:
        page = ApiSettingsPage(prefs)
        page.battlemetrics_api_enabled_checkbox.setChecked(True)
        page.dzsa_api_enabled_checkbox.setChecked(True)
        page.battlemetrics_api_key_edit.setText("secret")
        page.steam_api_key_edit.setText("key")
        page.reset_to_defaults(prefs)
        assert (
            page.battlemetrics_api_enabled_checkbox.isChecked()
            == DefaultConfig.BATTLEMETRICS_API_ENABLED
        )
        assert (
            page.dzsa_api_enabled_checkbox.isChecked() == DefaultConfig.DZSA_API_ENABLED
        )
        assert page.battlemetrics_api_key_edit.text() == ""
        assert page.steam_api_key_edit.text() == ""

    @pytest.mark.parametrize(
        "key,expected",
        [
            ("", True),
            ("abc123", True),
            ("key-with_underscore", True),
            ("bad key!", False),
            ("key space", False),
        ],
    )
    def test_is_valid_api_key(self, key: str, expected: bool) -> None:
        assert ApiSettingsPage._is_valid_api_key(key) == expected


class TestNetworkSettingsPageSourceMapping:
    """Cover load_config/save_config SERVER_SOURCE mapping and edge branches."""

    def test_set_source_entry_unknown_text_returns(
        self, qapp: Any, prefs: MagicMock
    ) -> None:
        page = NetworkSettingsPage(prefs)
        page._set_source_entry_enabled("Nonexistent Source", True)

    def test_select_first_enabled_non_standard_model(
        self, qapp: Any, prefs: MagicMock
    ) -> None:
        page = NetworkSettingsPage(prefs)
        combo = page.individual_source_combo
        with patch.object(type(combo), "model", return_value=object()):
            page._select_first_enabled_source()

    @pytest.mark.parametrize(
        "server_source,expected_text",
        [
            ("battlemetrics", "BattleMetrics API"),
            ("steam_api", "Steam API"),
            ("dayz_sa_launcher", "DayZ SALauncher"),
            ("unknown_value", "Steam API"),
        ],
    )
    def test_load_config_maps_source(
        self,
        qapp: Any,
        prefs: MagicMock,
        server_source: str,
        expected_text: str,
    ) -> None:
        def _get(key: str, default: Any = None) -> Any:
            if key == "SERVER_SOURCE":
                return server_source
            if key in ("BATTLEMETRICS_API_ENABLED", "DZSA_API_ENABLED"):
                return True
            return default

        prefs.get.side_effect = _get
        page = NetworkSettingsPage(prefs)
        page.load_config(prefs)
        assert page.individual_source_combo.currentText() == expected_text

    @pytest.mark.parametrize(
        "combo_text,expected",
        [
            ("DayZ SALauncher", "dayz_sa_launcher"),
            ("BattleMetrics API", "battlemetrics"),
            ("Steam API", "steam_api"),
        ],
    )
    def test_save_config_maps_source(
        self,
        qapp: Any,
        prefs: MagicMock,
        combo_text: str,
        expected: str,
    ) -> None:
        page = NetworkSettingsPage(prefs)
        combo = page.individual_source_combo
        combo.setCurrentIndex(combo.findText(combo_text))
        page.save_config(prefs)
        prefs.set.assert_any_call("SERVER_SOURCE", expected)


class TestApiSettingsPageKeyPersistence:
    """API key fields must not wipe stored secrets on unrelated saves."""

    def _prefs_with_steam_key(self) -> MagicMock:
        prefs = MagicMock()

        def _get(key: str, default: Any = None) -> Any:
            if key == "STEAM_API_KEY":
                return "stored-key"
            if key == "BATTLEMETRICS_API_KEY":
                return None  # secure read failed / absent
            return default

        prefs.get.side_effect = _get
        return prefs

    def test_untouched_empty_field_is_not_persisted(self, qapp: Any) -> None:
        """An empty field identical to the loaded value writes nothing."""
        prefs = MagicMock()
        # All secure reads fail (None); other keys return their defaults.
        prefs.get.side_effect = lambda key, default=None: (
            None if key.endswith("_API_KEY") else default
        )
        page = ApiSettingsPage(prefs)
        page.load_config(prefs)
        page.save_config(prefs)
        written = {c.args[0] for c in prefs.set.call_args_list}
        assert "STEAM_API_KEY" not in written
        assert "BATTLEMETRICS_API_KEY" not in written

    def test_cleared_field_persists_empty_string(self, qapp: Any) -> None:
        """Clearing a previously shown key is an explicit delete."""
        prefs = self._prefs_with_steam_key()
        page = ApiSettingsPage(prefs)
        page.load_config(prefs)
        page.steam_api_key_edit.clear()
        page.save_config(prefs)
        prefs.set.assert_any_call("STEAM_API_KEY", "")

    def test_new_key_value_is_persisted(self, qapp: Any) -> None:
        prefs = self._prefs_with_steam_key()
        page = ApiSettingsPage(prefs)
        page.load_config(prefs)
        page.steam_api_key_edit.setText("new-key-123")
        page.save_config(prefs)
        prefs.set.assert_any_call("STEAM_API_KEY", "new-key-123")
