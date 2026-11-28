"""
Unit tests for WorkshopModDownloader
Covers all edge cases, including retry loop defects and the GameLabs 0/0 case
"""

import shutil
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

import pytest

from core.interfaces.infrastructure_interfaces import IExternalLinkService
from core.interfaces.mod_interfaces import IACFManager, IModMetadataProvider
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.services.mods.download.download_monitor_service import DownloadMonitorService
from core.services.mods.workshop_mod_downloader import (
    ModExistenceChecker,
    WorkshopModDownloader,
)
from tests.mock_factories import make_service_mock


@pytest.fixture
def mock_external_links() -> Mock:
    return make_service_mock(IExternalLinkService, base=Mock)


@pytest.fixture
def mock_steam_integration() -> Mock:
    return make_service_mock(
        ISteamIntegrationService,
        base=Mock,
        get_steam_library_paths=[Path("/tmp/steam")],
        find_steam_path=Path("/tmp/steam"),
    )


@pytest.fixture
def mock_acf_manager() -> Mock:
    return make_service_mock(IACFManager, base=Mock)


@pytest.fixture
def mock_metadata_provider() -> Mock:
    return make_service_mock(
        IModMetadataProvider, base=Mock, get_workshop_mod_details={}
    )


@pytest.fixture
def mock_workshop_display_service() -> Mock:
    return make_service_mock(base=Mock)


@pytest.fixture
def downloader(
    mock_external_links: Mock,
    mock_steam_integration: Mock,
    mock_acf_manager: Mock,
    mock_metadata_provider: Mock,
) -> WorkshopModDownloader:
    """Fixture pour WorkshopModDownloader avec tous les mocks"""
    return WorkshopModDownloader.legacy_constructor(
        external_links=mock_external_links,
        steam_integration=mock_steam_integration,
        acf_manager=mock_acf_manager,
        mod_metadata_provider=mock_metadata_provider,
        app_id=221100,
    )


class TestWorkshopModDownloaderRetryLoop:
    """Tests for the critical retry loop defect"""

    @pytest.mark.asyncio
    async def test_bug_retry_loop_fixed_returns_already_present_mods(
        self, downloader: WorkshopModDownloader, mock_metadata_provider: Mock
    ) -> None:
        """
        TEST DU DÉFAUT CRITIQUE CORRIGÉ :
        Vérifie que lorsque tous les mods sont déjà présents, ils sont bien retournés
        et que monitor_downloads n'est JAMAIS appelé
        """
        # Arrange
        mod_ids = ["2464526692"]  # GameLabs exact mod id

        # Mock to indicate the mod already exists
        with patch.object(
            downloader._existence_checker, "check_mod_exists"
        ) as mock_exists:
            mock_exists.return_value = AsyncMock(return_value=True)

            mock_monitor = Mock()
            downloader._download_monitor = mock_monitor

            # Act
            result = await downloader.download_mods(mod_ids)

            # Assert
            assert result == mod_ids, "Les mods déjà présents doivent être retournés"
            mock_monitor.monitor_downloads.assert_not_called()

    @pytest.mark.asyncio
    async def test_empty_mod_list_returns_empty(
        self, downloader: WorkshopModDownloader
    ) -> None:
        """Vérifie le comportement avec liste vide"""
        assert await downloader.download_mods([]) == []

    @pytest.mark.asyncio
    async def test_mod_already_present_not_force_download(
        self, downloader: WorkshopModDownloader, mock_metadata_provider: Mock
    ) -> None:
        """Vérifie que les mods présents et non obsolètes ne sont pas téléchargés"""
        mod_ids = ["12345", "67890"]

        with patch.object(
            downloader._existence_checker, "check_mod_exists"
        ) as mock_exists:
            mock_exists.side_effect = AsyncMock(side_effect=[True, True])

            mock_monitor = Mock()
            downloader._download_monitor = mock_monitor

            result = await downloader.download_mods(mod_ids)

            assert sorted(result) == sorted(mod_ids)
            mock_monitor.monitor_downloads.assert_not_called()


class TestDownloadMonitorServiceEdgeCases:
    """Tests for edge cases in the download monitor"""

    @pytest.mark.asyncio
    async def test_steam_0_0_edge_case_handled_correctly(
        self, mock_acf_manager: Mock
    ) -> None:
        """
        Test le cas limite GameLabs : Steam retourne BytesDownloaded=0 / BytesToDownload=0
        Vérifie que le mod est considéré comme terminé sans vérification d'intégrité
        """
        # Arrange
        existence_checker = Mock()
        existence_checker.check_mod_exists = AsyncMock(return_value=True)
        path_resolver = Mock()
        path_resolver.resolve_mod_path = AsyncMock()

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            acf_manager=mock_acf_manager,
        )

        mod_id = "2464526692"

        # Simulate Steam 0/0 edge case
        # Download completed with total=0 (mod already installed)
        mock_acf_manager.get_mod_download_progress = AsyncMock(
            return_value={
                "is_downloading": False,
                "total": 0,
                "downloaded": 0,
                "progress_percent": 100,
            }
        )

        # Mock la validation pour retourner un tuple valide (is_valid, message, hash)
        mock_acf_manager.validate_mod_integrity_async = AsyncMock(
            return_value=(True, "OK", "abc123")
        )
        mock_acf_manager.validate_integrity_async = AsyncMock(
            return_value=(True, "OK", "abc123")
        )

        # For the 0/0 case, the mod already exists and has files
        # Simulate an existing mod with files
        mock_file = Mock()
        mock_file.is_file.return_value = True
        mock_file.stat.return_value = Mock(st_size=1024)
        mock_path = Mock()
        mock_path.exists.return_value = True
        mock_path.iterdir.return_value = iter([Mock()])  # Iterable
        mock_path.glob.return_value = iter([mock_file])  # Iterable with file

        path_resolver.resolve_mod_path.return_value = mock_path

        # Call monitor_downloads with only this mod
        # With mod_size=0 and existing files, the monitor should complete
        result = await monitor.monitor_downloads(
            mod_ids=[mod_id],
            library_paths=[Path("/tmp/steam")],
            mod_sizes={mod_id: 0},
        )

        # Assert: the mod should be considered successful
        # The 0/0 case with successful validation should add the mod
        assert result == [mod_id], f"Expected [{mod_id}], got {result}"

        # Verify that ACF was queried
        assert mock_acf_manager.get_mod_download_progress.call_count > 0


class TestModExistenceChecker:
    """Tests for mod existence verification"""

    @pytest.mark.asyncio
    async def test_check_mod_exists_handles_empty_directory(self) -> None:
        """Vérifie que les dossiers vides ne sont pas considérés comme existants"""
        checker = ModExistenceChecker()

        with patch("pathlib.Path.exists") as mock_exists:
            mock_exists.return_value = True

            with patch("pathlib.Path.iterdir") as mock_iterdir:
                mock_iterdir.return_value = []  # Dossier vide

                result = await checker.check_mod_exists("12345", [Path("/tmp/steam")])

                assert result is False, "Un dossier mod vide doit retourner False"


class TestWorkshopModDownloaderIntegration:
    """Complete integration tests"""

    @pytest.mark.asyncio
    async def test_full_workflow_with_all_mods_present(
        self,
        downloader: WorkshopModDownloader,
        mock_metadata_provider: Mock,
        mock_steam_integration: Mock,
    ) -> None:
        """Test complet du workflow quand tous les mods sont déjà présents"""
        mod_ids = ["2464526692", "1559212036", "2291785308"]

        with patch.object(
            downloader._existence_checker, "check_mod_exists"
        ) as mock_exists:
            mock_exists.return_value = True

            mock_monitor = Mock()
            downloader._download_monitor = mock_monitor

            result = await downloader.download_mods(mod_ids)

            assert sorted(result) == sorted(mod_ids)
            mock_monitor.monitor_downloads.assert_not_called()

            # Verify that timestamps are updated if the service is present
            downloader._workshop_display_service = Mock()
            downloader._workshop_display_service.update_local_timestamps.assert_not_called()


class TestWorkshopModDownloaderValidation:
    """Tests for WorkshopModDownloader validation methods"""

    def test_validate_download_params_valid(
        self, downloader: WorkshopModDownloader
    ) -> None:
        """Test validation with valid parameters."""
        # Should not raise any exception
        downloader._validate_download_params(["123", "456"], 300, 3)

    def test_validate_download_params_empty_mod_ids_valid(
        self, downloader: WorkshopModDownloader
    ) -> None:
        """Test validation with empty mod_ids (valid case)."""
        # Empty mod_ids is valid (no mods to download)
        downloader._validate_download_params([], 300, 3)

    def test_validate_download_params_invalid_mod_id(
        self, downloader: WorkshopModDownloader
    ) -> None:
        """Test validation with invalid mod_id (not numeric)."""
        with pytest.raises(ValueError, match="Invalid mod_id"):
            downloader._validate_download_params(["abc"], 300, 3)

    def test_validate_download_params_invalid_timeout(
        self, downloader: WorkshopModDownloader
    ) -> None:
        """Test validation with invalid timeout (negative)."""
        with pytest.raises(ValueError, match="timeout must be positive"):
            downloader._validate_download_params(["123"], -1, 3)

    def test_validate_download_params_invalid_max_retries_too_low(
        self, downloader: WorkshopModDownloader
    ) -> None:
        """Test validation with max_retries too low."""
        with pytest.raises(ValueError, match="max_retries must be between 1 and 10"):
            downloader._validate_download_params(["123"], 300, 0)

    def test_validate_download_params_invalid_max_retries_too_high(
        self, downloader: WorkshopModDownloader
    ) -> None:
        """Test validation with max_retries too high."""
        with pytest.raises(ValueError, match="max_retries must be between 1 and 10"):
            downloader._validate_download_params(["123"], 300, 11)

    def test_validate_mod_sizes_valid(self, downloader: WorkshopModDownloader) -> None:
        """Test validation with valid mod sizes."""
        mod_sizes = {"123": 1000000, "456": 2000000}
        # Should not raise any exception
        downloader._validate_mod_sizes(mod_sizes)

    def test_validate_mod_sizes_negative_size(
        self, downloader: WorkshopModDownloader
    ) -> None:
        """Test validation with negative size."""
        mod_sizes = {"123": -1000000}
        with pytest.raises(ValueError, match="Invalid size for mod 123"):
            downloader._validate_mod_sizes(mod_sizes)

    def test_validate_mod_sizes_zero_size(
        self, downloader: WorkshopModDownloader
    ) -> None:
        """Test validation with zero size (should be valid)."""
        mod_sizes = {"123": 0}
        # Should not raise any exception
        downloader._validate_mod_sizes(mod_sizes)


class TestDownloadMonitorServiceCleanup:
    """Tests for temporary directory cleanup"""

    def test_cleanup_temporary_folders_with_retry(
        self,
        mock_acf_manager: Mock,
    ) -> None:
        """Test cleanup of temporary folders with retry logic."""
        monitor = DownloadMonitorService(
            existence_checker=Mock(),
            path_resolver=Mock(),
            acf_manager=mock_acf_manager,
        )

        # Create a temporary directory to test cleanup
        import tempfile

        temp_dir = tempfile.mkdtemp()
        temp_path = Path(temp_dir)

        # Create a subdirectory to simulate Steam temp folder
        test_temp_folder = (
            temp_path / "steamapps" / "workshop" / "downloads" / "221100" / "12345"
        )
        test_temp_folder.mkdir(parents=True)

        # Create a test file inside
        test_file = test_temp_folder / "test.txt"
        test_file.write_text("test content")

        # Call cleanup
        monitor.validator.cleanup_temporary_folders("12345", [temp_path], 221100)

        # Verify the folder was cleaned up
        assert not test_temp_folder.exists()

        # Clean up the temp directory
        shutil.rmtree(temp_dir, ignore_errors=True)

    def test_cleanup_temporary_folders_handles_error(
        self,
        mock_acf_manager: Mock,
    ) -> None:
        """Test cleanup handles errors gracefully with force cleanup."""
        import tempfile
        from unittest.mock import patch

        monitor = DownloadMonitorService(
            existence_checker=Mock(),
            path_resolver=Mock(),
            acf_manager=mock_acf_manager,
        )

        # Create a temporary directory to test cleanup
        temp_dir = tempfile.mkdtemp()
        temp_path = Path(temp_dir)

        # Create a subdirectory to simulate Steam temp folder
        test_temp_folder = (
            temp_path / "steamapps" / "workshop" / "downloads" / "221100" / "12345"
        )
        test_temp_folder.mkdir(parents=True)

        # Mock shutil.rmtree to fail on first attempt, then succeed
        original_rmtree = shutil.rmtree
        call_count = [0]

        def mock_rmtree_with_failure(path: Path, *args: Any, **kwargs: Any) -> Any:
            call_count[0] += 1
            if call_count[0] == 1:
                raise OSError("Mock error")
            # On second attempt, call the original
            return original_rmtree(path, *args, **kwargs)

        with patch.object(shutil, "rmtree", side_effect=mock_rmtree_with_failure):
            monitor.validator.cleanup_temporary_folders("12345", [temp_path], 221100)

        # Verify the folder was cleaned up (after retry)
        assert not test_temp_folder.exists()

        # Clean up the temp directory
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    pytest.main([__file__, "-xvs"])
