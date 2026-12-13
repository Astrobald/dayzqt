"""Tests for ModSettingsPage (load_config, reset_to_defaults, save_config)."""

import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

from core.config.default_config import DefaultConfig
from core.interfaces.infrastructure_interfaces import IPreferencesController
from gui.main.settings.mod_settings_page import ModSettingsPage


class FakePrefs(IPreferencesController):
    """In-memory IPreferencesController stub."""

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
        return dict(self._overrides)

    def is_first_run(self) -> bool:
        return False

    def mark_first_run_shown(self) -> None:
        pass


def _make_page(
    qtbot: Any, overrides: dict[str, Any] | None = None
) -> tuple[ModSettingsPage, FakePrefs]:
    prefs = FakePrefs(overrides)
    page = ModSettingsPage(prefs)
    qtbot.addWidget(page)
    return page, prefs


class TestLoadConfig:
    """Tests for ModSettingsPage.load_config."""

    def test_load_config_enabled_1h(self, qtbot: Any) -> None:
        """TTL 3600 (1h) sets combo index 0."""
        page, prefs = _make_page(
            qtbot, {"mod_cache_enabled": True, "mod_cache_ttl": 3600}
        )
        page.load_config(prefs)
        assert page.mod_cache_checkbox.isChecked() is True
        assert page.cache_ttl_combo.currentIndex() == 0

    def test_load_config_enabled_6h(self, qtbot: Any) -> None:
        """TTL 21600 (6h) sets combo index 2."""
        page, prefs = _make_page(
            qtbot, {"mod_cache_enabled": True, "mod_cache_ttl": 21600}
        )
        page.load_config(prefs)
        assert page.cache_ttl_combo.currentIndex() == 2

    def test_load_config_disabled_2h(self, qtbot: Any) -> None:
        """TTL 7200 (2h, default) sets combo index 1, cache disabled."""
        page, prefs = _make_page(
            qtbot, {"mod_cache_enabled": False, "mod_cache_ttl": 7200}
        )
        page.load_config(prefs)
        assert page.mod_cache_checkbox.isChecked() is False
        assert page.cache_ttl_combo.currentIndex() == 1

    def test_load_config_custom_ttl_is_preserved(self, qtbot: Any) -> None:
        """Unknown TTL gets a dynamic entry instead of falling back to 2h.

        A custom TTL set outside the combo (e.g. via CLI) must survive
        the settings round-trip rather than being rewritten to 7200.
        """
        page, prefs = _make_page(
            qtbot, {"mod_cache_enabled": True, "mod_cache_ttl": 99999}
        )
        page.load_config(prefs)
        assert page.cache_ttl_combo.currentIndex() == 3
        assert page.cache_ttl_combo.currentData() == 99999
        page.save_config(prefs)
        assert prefs.get("mod_cache_ttl") == 99999

        # A later load with a known TTL purges the stale dynamic entry.
        prefs.set("mod_cache_ttl", 3600)
        page.load_config(prefs)
        assert page.cache_ttl_combo.count() == 3
        assert page.cache_ttl_combo.currentIndex() == 0

    def test_load_config_app_id(self, qtbot: Any) -> None:
        """Game AppID is loaded into the edit."""
        page, _ = _make_page(qtbot)
        page.load_config(FakePrefs({}))
        assert page.app_id_edit.text() == DefaultConfig.GAME_APP_ID


class TestResetToDefaults:
    """Tests for ModSettingsPage.reset_to_defaults."""

    def test_reset_sets_defaults(self, qtbot: Any) -> None:
        page, prefs = _make_page(qtbot)
        page.mod_cache_checkbox.setChecked(False)
        page.cache_ttl_combo.setCurrentIndex(0)
        page.app_id_edit.setText("99999")

        page.reset_to_defaults(prefs)

        assert page.mod_cache_checkbox.isChecked() == DefaultConfig.MOD_CACHE_ENABLED
        assert page.cache_ttl_combo.currentIndex() == 1
        assert page.app_id_edit.text() == DefaultConfig.GAME_APP_ID


class TestSaveConfig:
    """Tests for ModSettingsPage.save_config."""

    def test_save_config_enabled_1h(self, qtbot: Any) -> None:
        page, prefs = _make_page(qtbot)
        page.cache_ttl_combo.setCurrentIndex(0)
        # The AppID field is only writable when the experimental opt-in is checked.
        page.app_id_checkbox.setChecked(True)
        page.app_id_edit.setText("12345")

        page.save_config(prefs)

        assert prefs.get("mod_cache_enabled") is True
        assert prefs.get("mod_cache_ttl") == 3600
        assert prefs.get(DefaultConfig.GAME_APP_ID) == "12345"
        assert prefs.get("game_app_id_editable") is True

    def test_save_config_enabled_6h(self, qtbot: Any) -> None:
        page, prefs = _make_page(qtbot)
        page.cache_ttl_combo.setCurrentIndex(2)

        page.save_config(prefs)

        assert prefs.get("mod_cache_ttl") == 21600

    def test_save_config_enabled_2h(self, qtbot: Any) -> None:
        page, prefs = _make_page(qtbot)
        page.cache_ttl_combo.setCurrentIndex(1)

        page.save_config(prefs)

        assert prefs.get("mod_cache_ttl") == 7200

    def test_save_config_disabled_empty_app_id(self, qtbot: Any) -> None:
        page, prefs = _make_page(qtbot)
        page.mod_cache_checkbox.setChecked(False)
        page.app_id_edit.setText("")

        page.save_config(prefs)

        assert prefs.get("mod_cache_enabled") is False
        assert prefs.get("game_app_id_editable") is False
        assert prefs.get(DefaultConfig.GAME_APP_ID) == DefaultConfig.GAME_APP_ID

    def test_save_config_checkbox_unchecked_ignores_custom_app_id(
        self, qtbot: Any
    ) -> None:
        """A custom AppID typed while locked must NOT be persisted."""
        page, prefs = _make_page(qtbot)
        page.app_id_checkbox.setChecked(False)
        page.app_id_edit.setText("99999")  # field is effectively disabled

        page.save_config(prefs)

        assert prefs.get("game_app_id_editable") is False
        assert prefs.get(DefaultConfig.GAME_APP_ID) == DefaultConfig.GAME_APP_ID

    def test_save_config_checkbox_checked_persists_custom_app_id(
        self, qtbot: Any
    ) -> None:
        """A numeric custom AppID is persisted only when opt-in is checked."""
        page, prefs = _make_page(qtbot)
        page.app_id_checkbox.setChecked(True)
        page.app_id_edit.setText("12345678")

        page.save_config(prefs)

        assert prefs.get("game_app_id_editable") is True
        assert prefs.get(DefaultConfig.GAME_APP_ID) == "12345678"

    @patch("gui.main.settings.mod_settings_page.AppConfig.get_user_cache_dir")
    def test_save_config_disabled_removes_cache_files(
        self, mock_cache_dir: MagicMock, qtbot: Any
    ) -> None:
        """When cache is disabled and files exist, they are removed."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir)
            cache_file = cache_dir / "mods_cache.json"
            cache_file.write_text("{}")
            cache_db = cache_dir / "mods.db"
            cache_db.write_text("data")
            (cache_dir / "mods.db-wal").write_text("wal")
            (cache_dir / "mods.db-shm").write_text("shm")

            mock_cache_dir.return_value = cache_dir

            page, prefs = _make_page(qtbot)
            page.mod_cache_checkbox.setChecked(False)
            page.save_config(prefs)

            assert not cache_file.exists()
            assert not cache_db.exists()
            assert not (cache_dir / "mods.db-wal").exists()
            assert not (cache_dir / "mods.db-shm").exists()

    @patch("gui.main.settings.mod_settings_page.AppConfig.get_user_cache_dir")
    def test_save_config_disabled_no_cache_files(
        self, mock_cache_dir: MagicMock, qtbot: Any
    ) -> None:
        """When cache is disabled and files don't exist, no error."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir)
            mock_cache_dir.return_value = cache_dir

            page, prefs = _make_page(qtbot)
            page.mod_cache_checkbox.setChecked(False)
            page.save_config(prefs)

            assert prefs.get("mod_cache_enabled") is False

    @patch("gui.main.settings.mod_settings_page.AppConfig.get_user_cache_dir")
    def test_save_config_disabled_cache_unlink_raises_oserror(
        self, mock_cache_dir: MagicMock, qtbot: Any
    ) -> None:
        """OSError during cache file unlink is caught and logged."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir)
            cache_file = cache_dir / "mods_cache.json"
            cache_file.write_text("{}")
            cache_db = cache_dir / "mods.db"
            cache_db.write_text("data")
            mock_cache_dir.return_value = cache_dir

            page, prefs = _make_page(qtbot)
            page.mod_cache_checkbox.setChecked(False)

            with patch.object(Path, "unlink", side_effect=OSError("test error")):
                page.save_config(prefs)

            assert prefs.get("mod_cache_enabled") is False

    @patch("gui.main.settings.mod_settings_page.AppConfig.get_user_cache_dir")
    def test_save_config_disabled_resets_live_cache_service(
        self, mock_cache_dir: MagicMock, qtbot: Any
    ) -> None:
        """With a live ModsCacheService, reset() replaces raw file deletion."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir)
            cache_db = cache_dir / "mods.db"
            cache_db.write_text("data")
            mock_cache_dir.return_value = cache_dir

            cache_service = MagicMock()
            prefs = FakePrefs()
            page = ModSettingsPage(prefs, mods_cache_service=cache_service)
            qtbot.addWidget(page)
            page.mod_cache_checkbox.setChecked(False)
            page.save_config(prefs)

            cache_service.reset.assert_called_once_with()
            # The DB file is left to the service, which recreates it.
            assert cache_db.exists()

    @patch("gui.main.settings.mod_settings_page.AppConfig.get_user_cache_dir")
    def test_save_config_disabled_cache_reset_raises(
        self, mock_cache_dir: MagicMock, qtbot: Any
    ) -> None:
        """A failing cache reset is logged, not propagated."""
        with tempfile.TemporaryDirectory() as tmpdir:
            mock_cache_dir.return_value = Path(tmpdir)

            cache_service = MagicMock()
            cache_service.reset.side_effect = OSError("locked")
            prefs = FakePrefs()
            page = ModSettingsPage(prefs, mods_cache_service=cache_service)
            qtbot.addWidget(page)
            page.mod_cache_checkbox.setChecked(False)
            page.save_config(prefs)

            assert prefs.get("mod_cache_enabled") is False

    def test_save_config_disabled_real_service_keeps_cache_usable(
        self, qtbot: Any, tmp_path: Path
    ) -> None:
        """Integration: a real ModsCacheService survives the cache wipe.

        Regression test: deleting mods.db externally left the live service
        pointing at a schema-less database until restart.
        """
        from core.services.cache.mods_cache_service import ModsCacheService

        service = ModsCacheService(tmp_path)
        try:
            assert service.set_mod_data("12345", {"name": "Test Mod"}, ttl_seconds=3600)
            assert service.get_mod_data("12345") is not None

            prefs = FakePrefs()
            page = ModSettingsPage(prefs, mods_cache_service=service)
            qtbot.addWidget(page)
            page.mod_cache_checkbox.setChecked(False)
            page.save_config(prefs)

            # Cache is empty and the schema was rebuilt: writes work again.
            assert service.get_mod_data("12345") is None
            assert service.set_mod_data(
                "99999", {"name": "Other Mod"}, ttl_seconds=3600
            )
            assert service.get_mod_data("99999") is not None
        finally:
            service.close()


class TestToggleAppIdEdit:
    """Cover _toggle_app_id_edit lock behavior."""

    def test_disable_resets_app_id_to_default(self, qtbot: Any) -> None:
        page, _ = _make_page(qtbot)
        page.app_id_edit.setText("999999")
        page._toggle_app_id_edit(False)
        assert page.app_id_edit.isEnabled() is False
        assert page.app_id_edit.text() == DefaultConfig.GAME_APP_ID

    def test_enable_keeps_value(self, qtbot: Any) -> None:
        page, _ = _make_page(qtbot)
        page.app_id_edit.setText("12345")
        page._toggle_app_id_edit(True)
        assert page.app_id_edit.isEnabled() is True
        assert page.app_id_edit.text() == "12345"
