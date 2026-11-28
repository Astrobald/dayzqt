"""Tests for ACFManager facade."""

from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.services.mods.acf import ACFManager
from tests.mock_factories import make_service_mock


class TestACFManager:
    """Test suite for ACFManager facade."""

    @pytest.fixture
    def mock_steam_integration(self) -> MagicMock:
        """Create mock Steam integration."""
        return make_service_mock(
            get_steam_library_paths=AsyncMock(return_value=[Path("/steam")])
        )

    @pytest.fixture
    def mock_workshop_api(self) -> MagicMock:
        """Create mock Workshop API client."""
        return make_service_mock()

    @pytest.fixture
    def acf_manager(
        self,
        mock_steam_integration: MagicMock,
    ) -> ACFManager:
        """Create ACFManager with mock dependencies."""
        return ACFManager(
            steam_integration=mock_steam_integration,
            workshop_api_client=None,
            game_app_id="221100",
        )

    @pytest.fixture
    def acf_manager_with_api(
        self,
        mock_steam_integration: MagicMock,
        mock_workshop_api: MagicMock,
    ) -> ACFManager:
        """Create ACFManager with API client."""
        return ACFManager(
            steam_integration=mock_steam_integration,
            workshop_api_client=mock_workshop_api,
            game_app_id="221100",
        )

    def test_init_default_values(
        self,
        mock_steam_integration: MagicMock,
    ) -> None:
        """Test default initialization."""
        manager = ACFManager(steam_integration=mock_steam_integration)

        assert manager._game_app_id == "221100"
        assert manager.steam_integration is mock_steam_integration
        assert manager.workshop_api_client is None

    def test_init_custom_values(
        self,
        mock_steam_integration: MagicMock,
        mock_workshop_api: MagicMock,
    ) -> None:
        """Test custom initialization."""
        manager = ACFManager(
            steam_integration=mock_steam_integration,
            workshop_api_client=mock_workshop_api,
            game_app_id="12345",
        )

        assert manager._game_app_id == "12345"
        assert manager.workshop_api_client is mock_workshop_api

    def test_services_initialized(
        self,
        acf_manager: ACFManager,
    ) -> None:
        """Test that all services are initialized."""
        assert acf_manager.backup_service is not None
        assert acf_manager.validation_service is not None
        assert acf_manager.queue_service is not None
        assert acf_manager.backup_service is not None
        assert acf_manager.validation_service is not None
        assert acf_manager.queue_service is not None
        assert acf_manager.file_service is not None
        assert acf_manager.unsubscribe_service is not None
        assert acf_manager.sync_service is not None

    def test_clean_acf_file_delegates_to_service(
        self,
        acf_manager: ACFManager,
        mock_steam_integration: MagicMock,
    ) -> None:
        """Test that clean_acf_file delegates to cleaning service."""
        with patch.object(
            acf_manager.file_service,
            "clean_acf_file",
        ) as mock_clean:
            acf_manager.clean_acf_file()
            mock_clean.assert_called_once()

    def test_unsubscribe_from_mods_delegates(
        self,
        acf_manager: ACFManager,
    ) -> None:
        """Test that unsubscribe_from_mods delegates correctly."""
        mod_ids = ["111", "222"]

        with patch.object(
            acf_manager._unsubscribe_service,
            "unsubscribe_from_mods",
        ) as mock_unsub:
            acf_manager.unsubscribe_from_mods(mod_ids)
            mock_unsub.assert_called_once_with(mod_ids, None)

    def test_unsubscribe_with_callback(
        self,
        acf_manager: ACFManager,
    ) -> None:
        """Test unsubscribe with progress callback."""
        mod_ids = ["111"]
        callback = MagicMock()

        with patch.object(
            acf_manager._unsubscribe_service,
            "unsubscribe_from_mods",
        ) as mock_unsub:
            acf_manager.unsubscribe_from_mods(mod_ids, callback)
            mock_unsub.assert_called_once_with(mod_ids, callback)

    @pytest.mark.asyncio
    async def test_sync_acf_with_disk_delegates(
        self,
        acf_manager: ACFManager,
    ) -> None:
        """Test sync delegates to sync service."""
        with patch.object(
            acf_manager._sync_service,
            "sync_acf_with_disk",
            new_callable=MagicMock,
        ) as mock_sync:
            acf_manager.sync_acf_with_disk()
            mock_sync.assert_called_once()

    def test_service_properties(
        self,
        acf_manager: ACFManager,
    ) -> None:
        """Test service property accessors."""
        assert acf_manager.backup_service is not None
        assert acf_manager.file_service is not None
        assert acf_manager.validation_service is not None
        assert acf_manager.queue_service is not None
        assert acf_manager.sync_service is not None
        assert acf_manager.unsubscribe_service is not None

    def test_shutdown_stops_queue(
        self,
        acf_manager: ACFManager,
    ) -> None:
        """Test shutdown stops queue worker."""
        with patch.object(
            acf_manager.queue_service,
            "stop_worker",
        ) as mock_stop:
            acf_manager.shutdown()
            mock_stop.assert_called_once_with(timeout=2.0)

    def test_default_constants(self) -> None:
        """Test default configuration constants."""
        assert ACFManager.MAX_BACKUPS == 5
        assert ACFManager.BACKUP_RETENTION_DAYS == 30

    def test_remove_mods_from_acf_only_logs_message(
        self,
        acf_manager: ACFManager,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Test remove_mods_from_acf_only logs message (placeholder implementation)."""
        mod_ids = ["111", "222"]

        with caplog.at_level("DEBUG"):
            acf_manager.remove_mods_from_acf_only(
                mod_ids, steam_library_paths=[Path("/steam")]
            )

        assert "Removing" in caplog.text
        assert "2 mods" in caplog.text

    @pytest.mark.asyncio
    async def test_get_mod_download_progress_found(
        self,
        acf_manager: ACFManager,
    ) -> None:
        """Test get_mod_download_progress when the mod is present in the ACF.

        A mod listed in the ACF is fully installed, so `downloaded` and `total`
        are byte counts (not booleans) and `progress_percent` is 100.
        """
        acf_manager.steam_integration.get_steam_library_paths.return_value = [  # type: ignore[attr-defined]
            Path("/steam")
        ]

        # Mock file service to return ACF data with the mod
        acf_data: dict[str, Any] = {
            "AppWorkshop": {
                "WorkshopItemsInstalled": {
                    "12345": {"size": "1000", "timeupdated": "1234567890"}
                }
            }
        }
        acf_manager._file_service.read_acf_file = MagicMock(return_value=acf_data)  # type: ignore[method-assign]

        with patch("pathlib.Path.exists", return_value=True):
            result = await acf_manager.get_mod_download_progress("12345")

        assert result is not None
        assert result["mod_id"] == "12345"
        assert result["downloaded"] == 1000
        assert result["total"] == 1000
        assert result["progress_percent"] == 100
        assert result["is_downloading"] is False
        assert result["timeupdated"] == "1234567890"

    @pytest.mark.asyncio
    async def test_get_mod_download_progress_not_found(
        self,
        acf_manager: ACFManager,
    ) -> None:
        """Test get_mod_download_progress when mod not found."""
        acf_manager.steam_integration.get_steam_library_paths.return_value = [  # type: ignore[attr-defined]
            Path("/steam")
        ]

        acf_data: dict[str, Any] = {"AppWorkshop": {"WorkshopItemsInstalled": {}}}
        acf_manager._file_service.read_acf_file = MagicMock(return_value=acf_data)  # type: ignore[method-assign]

        with patch("pathlib.Path.exists", return_value=True):
            result = await acf_manager.get_mod_download_progress("12345")

        assert result is None

    @pytest.mark.asyncio
    async def test_get_mod_download_progress_no_acf_path(
        self,
        acf_manager: ACFManager,
    ) -> None:
        """Test get_mod_download_progress when no ACF path found."""
        acf_manager.steam_integration.get_steam_library_paths.return_value = []  # type: ignore[attr-defined]

        result = await acf_manager.get_mod_download_progress("12345")

        assert result is None

    def test_find_acf_path_from_libraries_uses_workshop_subdir(
        self,
        acf_manager: ACFManager,
        tmp_path: Path,
    ) -> None:
        """ACF must be located under steamapps/workshop/ (not steamapps/).

        Regression test: _find_acf_path_from_libraries previously looked in
        steamapps/appworkshop_<appid>.acf and failed to find the real file at
        steamapps/workshop/appworkshop_<appid>.acf, producing a false
        "ACF file not found locally" warning even though the file exists.
        """
        library_path = tmp_path / "SteamLibrary"
        acf_path = library_path / "steamapps" / "workshop" / "appworkshop_221100.acf"
        acf_path.parent.mkdir(parents=True)
        acf_path.write_text("// test acf")

        # Wrong location must NOT be used
        wrong_path = library_path / "steamapps" / "appworkshop_221100.acf"
        assert not wrong_path.exists()

        found = acf_manager._find_acf_path_from_libraries([library_path])
        assert found == acf_path

    def test_delete_mod_folder_with_retry_success_first_try(
        self,
        acf_manager: ACFManager,
        tmp_path: Path,
    ) -> None:
        """Test delete_mod_folder_with_retry succeeds on first try."""
        mod_path = tmp_path / "test_mod"
        mod_path.mkdir()
        (mod_path / "file.txt").write_text("test")

        result = acf_manager.delete_mod_folder_with_retry(mod_path, "12345")

        assert result is True
        assert not mod_path.exists()

    def test_delete_mod_folder_with_retry_path_not_exists(
        self,
        acf_manager: ACFManager,
        tmp_path: Path,
    ) -> None:
        """Test delete_mod_folder_with_retry when path doesn't exist."""
        mod_path = tmp_path / "nonexistent_mod"

        result = acf_manager.delete_mod_folder_with_retry(mod_path, "12345")

        assert result is True  # Should return True since path doesn't need deletion
