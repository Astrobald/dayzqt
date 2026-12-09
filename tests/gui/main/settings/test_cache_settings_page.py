"""Tests for CacheSettingsPage."""

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtWidgets import QMessageBox

from core.config.default_config import DefaultConfig
from core.interfaces.infrastructure_interfaces import IPreferencesController
from gui.main.settings.cache_settings_page import CacheSettingsPage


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
    qtbot: Any,
    overrides: dict[str, Any] | None = None,
    servers_cache_service: Any = None,
) -> tuple[CacheSettingsPage, FakePrefs]:
    prefs = FakePrefs(overrides)
    page = CacheSettingsPage(prefs, servers_cache_service=servers_cache_service)
    qtbot.addWidget(page)
    return page, prefs


class TestLoadConfig:
    """Tests for CacheSettingsPage.load_config."""

    def test_load_config_defaults(self, qtbot: Any) -> None:
        page, prefs = _make_page(qtbot)
        page.load_config(prefs)
        assert (
            page.server_cache_checkbox.isChecked() == DefaultConfig.SERVER_CACHE_ENABLED
        )
        assert (
            page.server_cache_ttl_spin.value() == DefaultConfig.SERVER_CACHE_TTL // 60
        )
        assert (
            page.server_info_cache_ttl_spin.value()
            == DefaultConfig.SERVER_INFO_CACHE_TTL
        )
        assert (
            page.auto_refresh_checkbox.isChecked() == DefaultConfig.AUTO_REFRESH_ENABLED
        )
        assert (
            page.refresh_interval_spinbox.value()
            == DefaultConfig.AUTO_REFRESH_INTERVAL // 60
        )

    def test_load_config_custom_values(self, qtbot: Any) -> None:
        overrides = {
            "SERVER_CACHE_ENABLED": False,
            "SERVER_CACHE_TTL": 600,
            "SERVER_INFO_CACHE_TTL": 30,
            "AUTO_REFRESH_ENABLED": True,
            "AUTO_REFRESH_INTERVAL": 300,
        }
        page, _ = _make_page(qtbot, overrides)
        page.load_config(FakePrefs(overrides))
        assert page.server_cache_checkbox.isChecked() is False
        assert page.server_cache_ttl_spin.value() == 10  # 600s / 60
        assert page.server_info_cache_ttl_spin.value() == 30
        assert page.auto_refresh_checkbox.isChecked() is True
        assert page.refresh_interval_spinbox.value() == 5  # 300s / 60


class TestSaveConfig:
    """Tests for CacheSettingsPage.save_config."""

    def test_save_config_enabled(self, qtbot: Any) -> None:
        page, prefs = _make_page(qtbot, {"SERVER_CACHE_ENABLED": True})
        page.load_config(prefs)
        page.server_cache_ttl_spin.setValue(45)
        page.server_info_cache_ttl_spin.setValue(90)
        page.auto_refresh_checkbox.setChecked(False)
        page.refresh_interval_spinbox.setValue(15)
        page.save_config(prefs)
        assert prefs.get("SERVER_CACHE_ENABLED") is True
        assert prefs.get("SERVER_CACHE_TTL") == 45 * 60
        assert prefs.get("SERVER_INFO_CACHE_TTL") == 90
        assert prefs.get("AUTO_REFRESH_ENABLED") is False
        assert prefs.get("AUTO_REFRESH_INTERVAL") == 15 * 60

    def test_save_config_disabling_cache_clears_caches(self, qtbot: Any) -> None:
        """Disabling cache when it was enabled triggers cache clearing."""
        mock_cache_service = MagicMock()

        page, prefs = _make_page(
            qtbot,
            {"SERVER_CACHE_ENABLED": True},
            servers_cache_service=mock_cache_service,
        )
        page.server_cache_checkbox.setChecked(False)

        with patch.object(CacheSettingsPage, "_clear_all_server_caches") as mock_clear:
            page.save_config(prefs)
            mock_clear.assert_called_once_with()


class TestClearAllServerCaches:
    """Tests for _clear_all_server_caches."""

    def test_clear_with_no_service(self, qtbot: Any) -> None:
        """No cache service → returns early without crashing."""
        page, _ = _make_page(qtbot)
        page._clear_all_server_caches()

    def test_clear_with_cache_service(self, qtbot: Any) -> None:
        """Injected cache service clears the server cache."""
        mock_cache_service = MagicMock()
        page, _ = _make_page(qtbot, servers_cache_service=mock_cache_service)
        page._clear_all_server_caches()
        mock_cache_service.clear_cache.assert_called_once_with()

    def test_clear_cache_service_raises(self, qtbot: Any) -> None:
        """RuntimeError from the cache service is suppressed."""
        mock_cache_service = MagicMock()
        mock_cache_service.clear_cache.side_effect = RuntimeError("Service unavailable")
        page, _ = _make_page(qtbot, servers_cache_service=mock_cache_service)
        page._clear_all_server_caches()


class TestResetToDefaults:
    """Tests for CacheSettingsPage.reset_to_defaults (lines 244-269)."""

    def test_reset_to_defaults(self, qtbot: Any) -> None:
        page, _ = _make_page(
            qtbot,
            {
                "SERVER_CACHE_ENABLED": False,
                "SERVER_CACHE_TTL": 10,
                "SERVER_INFO_CACHE_TTL": 5,
                "AUTO_REFRESH_ENABLED": False,
                "AUTO_REFRESH_INTERVAL": 1,
            },
        )
        page.load_config(
            FakePrefs(
                {
                    "SERVER_CACHE_ENABLED": False,
                    "SERVER_CACHE_TTL": 10,
                    "SERVER_INFO_CACHE_TTL": 5,
                    "AUTO_REFRESH_ENABLED": False,
                    "AUTO_REFRESH_INTERVAL": 1,
                }
            )
        )
        page.reset_to_defaults(FakePrefs({}))
        assert (
            page.server_cache_checkbox.isChecked() == DefaultConfig.SERVER_CACHE_ENABLED
        )
        assert (
            page.server_cache_ttl_spin.value() == DefaultConfig.SERVER_CACHE_TTL // 60
        )
        assert (
            page.server_info_cache_ttl_spin.value()
            == DefaultConfig.SERVER_INFO_CACHE_TTL
        )
        assert (
            page.auto_refresh_checkbox.isChecked() == DefaultConfig.AUTO_REFRESH_ENABLED
        )
        assert (
            page.refresh_interval_spinbox.value()
            == DefaultConfig.AUTO_REFRESH_INTERVAL // 60
        )


class TestUpdateCacheSize:
    """Tests for update_cache_size unit formatting."""

    @pytest.mark.parametrize(
        "size,expected",
        [
            (512, "0.5 KB"),
            (2 * 1024 * 1024, "2.0 MB"),
            (3 * 1024 * 1024 * 1024, "3.00 GB"),
        ],
    )
    def test_formats(self, qtbot: Any, size: int, expected: str) -> None:
        page, _ = _make_page(qtbot)
        page.update_cache_size(size)
        assert page.cache_size_label.text() == expected


class TestClearCache:
    """Tests for the public clear_cache method."""

    def test_no_service_returns_early(self, qtbot: Any) -> None:
        page, _ = _make_page(qtbot)
        page.clear_cache()  # must not raise

    def test_asks_confirmation_before_clearing(self, qtbot: Any) -> None:
        mock_cache = MagicMock()
        page, _ = _make_page(qtbot, servers_cache_service=mock_cache)
        with patch(
            "gui.common.dialog_factory.DialogFactory.question",
            return_value=QMessageBox.StandardButton.No,
        ) as mock_question:
            page.clear_cache()
            mock_question.assert_called_once()
        mock_cache.clear_cache.assert_not_called()

    def test_clears_cache(self, qtbot: Any, tmp_path: Any) -> None:
        mock_cache = MagicMock()
        page, _ = _make_page(qtbot, servers_cache_service=mock_cache)
        with (
            patch(
                "gui.common.dialog_factory.DialogFactory.question",
                return_value=QMessageBox.StandardButton.Yes,
            ),
            patch(
                "gui.main.settings.cache_settings_page.AppConfig.get_user_cache_dir",
                return_value=tmp_path / "nonexistent",
            ),
        ):
            page.clear_cache()
        mock_cache.clear_cache.assert_called_once_with()
        # Size is re-measured after clearing, not hardcoded.
        assert page.cache_size_label.text() == "0.0 KB"

    def test_service_error_suppressed(self, qtbot: Any) -> None:
        mock_cache = MagicMock()
        mock_cache.clear_domain.side_effect = RuntimeError("down")
        page, _ = _make_page(qtbot, servers_cache_service=mock_cache)
        with patch(
            "gui.common.dialog_factory.DialogFactory.question",
            return_value=QMessageBox.StandardButton.Yes,
        ):
            page.clear_cache()  # must not raise


class TestRefreshCacheSize:
    """Tests for _refresh_cache_size."""

    def test_missing_dir_shows_zero(self, qtbot: Any, tmp_path: Any) -> None:
        page, _ = _make_page(qtbot)
        with patch(
            "gui.main.settings.cache_settings_page.AppConfig.get_user_cache_dir",
            return_value=tmp_path / "nonexistent",
        ):
            page._refresh_cache_size()
        assert page.cache_size_label.text() == "0.0 KB"

    def test_sums_file_sizes(self, qtbot: Any, tmp_path: Any) -> None:
        (tmp_path / "a.bin").write_bytes(b"x" * 100)
        (tmp_path / "sub").mkdir()
        (tmp_path / "sub" / "b.bin").write_bytes(b"y" * 200)
        page, _ = _make_page(qtbot)
        with patch(
            "gui.main.settings.cache_settings_page.AppConfig.get_user_cache_dir",
            return_value=tmp_path,
        ):
            page._refresh_cache_size()
        assert page.cache_size_label.text() == "0.3 KB"

    def test_oserror_shows_error(self, qtbot: Any, tmp_path: Any) -> None:
        page, _ = _make_page(qtbot)
        with patch(
            "gui.main.settings.cache_settings_page.AppConfig.get_user_cache_dir",
            side_effect=OSError("denied"),
        ):
            page._refresh_cache_size()
        assert page.cache_size_label.text() == "Error"
