"""
Tests for the enhanced cleanup functionality in ModBusinessLogicService.

Tests cover:
- Cleanup of unused mods (not just ghost mods)
- Dependency preservation
- Folder size calculation
"""

import logging
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.interfaces.mod_interfaces import IModMetadataProvider
from core.services.mods.mod_business_logic_service.main import ModBusinessLogicService
from core.types.required_mods_report import RequiredModsReport
from tests.mock_factories import make_service_mock


@pytest.fixture
def mock_metadata_provider() -> MagicMock:
    """Create a mock mod metadata provider."""
    return make_service_mock(IModMetadataProvider, get_workshop_mod_details={})


@pytest.fixture
def mock_steam_integration() -> MagicMock:
    """Create a mock steam integration service."""
    return make_service_mock(
        find_steam_path=AsyncMock(return_value=Path("/fake/steam")),
        get_steam_library_paths=AsyncMock(return_value=[Path("/fake/steam")]),
    )


@pytest.fixture
def mock_server_manager() -> MagicMock:
    """Create a mock server manager service."""
    return make_service_mock(get_favorite_servers=MagicMock(return_value=[]))


@pytest.fixture
def mock_acf_manager() -> MagicMock:
    """Create a mock ACF manager."""
    return make_service_mock(
        remove_mods_from_acf_only=MagicMock(),
        delete_mod_folder_with_retry=MagicMock(return_value=True),
        get_mod_folder_size=MagicMock(return_value=1024 * 1024 * 50),  # 50 MB
    )


@pytest.fixture
def mod_business_logic_service(
    mock_metadata_provider: MagicMock,
    mock_steam_integration: MagicMock,
    mock_server_manager: MagicMock,
) -> ModBusinessLogicService:
    """Provides a ModBusinessLogicService instance with mock dependencies."""
    service = ModBusinessLogicService(
        mod_metadata_provider=mock_metadata_provider,
        steam_integration=mock_steam_integration,
        server_manager=mock_server_manager,
    )
    service._required_mods_cache = set()
    return service


class TestCleanupUnusedMods:
    """Test cases for the cleanup_unused_mods functionality."""

    @pytest.mark.asyncio
    async def test_cleanup_unused_mods_returns_empty_when_no_unused_mods(
        self,
        mod_business_logic_service: ModBusinessLogicService,
    ) -> None:
        """Test that cleanup_unused_mods returns empty results when no unused mods."""
        with (
            patch.object(
                mod_business_logic_service,
                "get_installed_mod_ids",
                new_callable=AsyncMock,
            ) as mock_installed,
            patch.object(
                mod_business_logic_service,
                "get_required_mods_report",
                new_callable=AsyncMock,
            ) as mock_required,
            patch.object(
                mod_business_logic_service, "get_unused_mod_ids", new_callable=AsyncMock
            ) as mock_unused,
        ):
            mock_installed.return_value = {"1001"}
            mock_required.return_value = RequiredModsReport(
                mod_ids={"1001"}, total_servers=0
            )
            mock_unused.return_value = set()

            result = await mod_business_logic_service.cleanup_unused_mods(None)

        assert result["total_cleaned"] == 0
        assert result["cleaned_mods"] == []
        assert result["bytes_freed"] == 0

    @pytest.mark.asyncio
    async def test_cleanup_unused_mods_returns_bytes_freed_key(
        self,
        mod_business_logic_service: ModBusinessLogicService,
        mock_acf_manager: MagicMock,
    ) -> None:
        """Test that cleanup_unused_mods includes bytes_freed in results."""
        installed_mod_ids: set[str] = {"1001", "1002"}
        required_mod_ids: set[str] = {"1001"}
        unused_mod_ids: set[str] = {"1002"}

        with (
            patch.object(
                mod_business_logic_service,
                "get_installed_mod_ids",
                new_callable=AsyncMock,
            ) as mock_installed,
            patch.object(
                mod_business_logic_service,
                "get_required_mods_report",
                new_callable=AsyncMock,
            ) as mock_required,
            patch.object(
                mod_business_logic_service, "get_unused_mod_ids", new_callable=AsyncMock
            ) as mock_unused,
            patch(
                "gui.composition_root.create_application_context"
            ) as mock_ctx_factory,
            patch.object(Path, "exists", return_value=True),
            patch.object(Path, "is_dir", return_value=True),
        ):
            mock_installed.return_value = installed_mod_ids
            mock_required.return_value = RequiredModsReport(
                mod_ids=required_mod_ids, total_servers=0
            )
            mock_unused.return_value = unused_mod_ids

            mock_ctx = MagicMock()
            mock_ctx.get = MagicMock(return_value=mock_acf_manager)
            mock_ctx_factory.return_value = mock_ctx

            result = await mod_business_logic_service.cleanup_unused_mods(
                mock_acf_manager
            )

        assert "bytes_freed" in result
        assert result["bytes_freed"] >= 0

    @pytest.mark.asyncio
    async def test_cleanup_unused_mods_reports_steam_running(
        self,
        mod_business_logic_service: ModBusinessLogicService,
        mock_steam_integration: MagicMock,
    ) -> None:
        """Local ACF edit is skipped and reported when Steam is running."""
        mock_steam_integration.is_steam_running = AsyncMock(return_value=True)

        with (
            patch.object(
                mod_business_logic_service,
                "get_installed_mod_ids",
                new_callable=AsyncMock,
                return_value={"1559212036"},
            ),
            patch.object(
                mod_business_logic_service,
                "get_required_mods_report",
                new_callable=AsyncMock,
                return_value=RequiredModsReport(mod_ids=set(), total_servers=0),
            ),
            patch.object(
                mod_business_logic_service,
                "get_unused_mod_ids",
                new_callable=AsyncMock,
                return_value={"1559212036"},
            ),
            patch.object(
                mod_business_logic_service,
                "_cleanup_mod_folders",
                new_callable=AsyncMock,
            ) as mock_cleanup,
            patch.object(
                mod_business_logic_service,
                "_cleanup_orphan_folders",
                new_callable=AsyncMock,
                return_value={
                    "orphan_cleaned": 0,
                    "orphan_freed": 0,
                    "orphan_mods": [],
                },
            ),
        ):
            mock_cleanup.return_value = {
                "cleaned_mods": [],
                "failed_deletions": [],
                "total_cleaned": 0,
                "bytes_freed": 0,
            }

            result = await mod_business_logic_service.cleanup_unused_mods(None)

        mock_cleanup.assert_not_called()
        assert result["steam_running"] is True

    @pytest.mark.asyncio
    async def test_cleanup_unused_mods_unsubscribes_from_steam(
        self,
        mod_business_logic_service: ModBusinessLogicService,
    ) -> None:
        """Steam-side unsubscription runs before the local folder cleanup."""
        workshop_client = MagicMock()
        workshop_client.unsubscribe_mods = AsyncMock(
            return_value={
                "unsubscribed": ["1559212036"],
                "failed": {},
                "skipped": [],
                "total": 1,
            }
        )
        mod_business_logic_service._workshop_api_client = workshop_client

        with (
            patch.object(
                mod_business_logic_service,
                "get_installed_mod_ids",
                new_callable=AsyncMock,
                return_value={"1559212036"},
            ),
            patch.object(
                mod_business_logic_service,
                "get_required_mods_report",
                new_callable=AsyncMock,
                return_value=RequiredModsReport(mod_ids=set(), total_servers=0),
            ),
            patch.object(
                mod_business_logic_service,
                "get_unused_mod_ids",
                new_callable=AsyncMock,
                return_value={"1559212036"},
            ),
            patch.object(
                mod_business_logic_service,
                "_cleanup_mod_folders",
                new_callable=AsyncMock,
            ) as mock_cleanup,
            patch.object(
                mod_business_logic_service,
                "_cleanup_orphan_folders",
                new_callable=AsyncMock,
                return_value={
                    "orphan_cleaned": 0,
                    "orphan_freed": 0,
                    "orphan_mods": [],
                },
            ),
        ):
            mock_cleanup.return_value = {
                "cleaned_mods": ["1559212036"],
                "failed_deletions": [],
                "total_cleaned": 1,
                "bytes_freed": 0,
            }

            result = await mod_business_logic_service.cleanup_unused_mods(None)

        workshop_client.unsubscribe_mods.assert_awaited_once_with(["1559212036"], None)
        assert result["unsubscribed"] == ["1559212036"]
        assert result["unsubscribe_failed"] == {}

    @pytest.mark.asyncio
    async def test_cleanup_unused_mods_without_workshop_client(
        self,
        mod_business_logic_service: ModBusinessLogicService,
    ) -> None:
        """Local cleanup still runs when no workshop API client is injected."""
        mod_business_logic_service._workshop_api_client = None

        with (
            patch.object(
                mod_business_logic_service,
                "get_installed_mod_ids",
                new_callable=AsyncMock,
                return_value={"1559212036"},
            ),
            patch.object(
                mod_business_logic_service,
                "get_required_mods_report",
                new_callable=AsyncMock,
                return_value=RequiredModsReport(mod_ids=set(), total_servers=0),
            ),
            patch.object(
                mod_business_logic_service,
                "get_unused_mod_ids",
                new_callable=AsyncMock,
                return_value={"1559212036"},
            ),
            patch.object(
                mod_business_logic_service,
                "_cleanup_mod_folders",
                new_callable=AsyncMock,
            ) as mock_cleanup,
            patch.object(
                mod_business_logic_service,
                "_cleanup_orphan_folders",
                new_callable=AsyncMock,
                return_value={
                    "orphan_cleaned": 0,
                    "orphan_freed": 0,
                    "orphan_mods": [],
                },
            ),
        ):
            mock_cleanup.return_value = {
                "cleaned_mods": ["1559212036"],
                "failed_deletions": [],
                "total_cleaned": 1,
                "bytes_freed": 0,
            }

            result = await mod_business_logic_service.cleanup_unused_mods(None)

        mock_cleanup.assert_not_called()
        assert result["total_cleaned"] == 0
        assert "unsubscribed" not in result

    @pytest.mark.asyncio
    async def test_cleanup_summary_mentions_both_stages(
        self,
        mod_business_logic_service: ModBusinessLogicService,
        caplog: Any,
    ) -> None:
        """The summary reports Steam unsubscription and local cleanup apart."""
        caplog.set_level(logging.DEBUG)
        workshop_client = MagicMock()
        workshop_client.unsubscribe_mods = AsyncMock(
            return_value={
                "unsubscribed": ["1111111111", "2222222222"],
                "failed": {},
                "skipped": [],
                "total": 2,
            }
        )
        mod_business_logic_service._workshop_api_client = workshop_client
        with (
            patch.object(
                mod_business_logic_service.steam_integration,
                "is_steam_running",
                new_callable=AsyncMock,
                return_value=True,
            ),
            patch.object(
                mod_business_logic_service,
                "get_installed_mod_ids",
                new_callable=AsyncMock,
                return_value={"1111111111", "2222222222"},
            ),
            patch.object(
                mod_business_logic_service,
                "get_required_mods_report",
                new_callable=AsyncMock,
                return_value=RequiredModsReport(mod_ids=set(), total_servers=0),
            ),
            patch.object(
                mod_business_logic_service,
                "get_unused_mod_ids",
                new_callable=AsyncMock,
                return_value={"1111111111", "2222222222"},
            ),
            patch.object(
                mod_business_logic_service,
                "_cleanup_orphan_folders",
                new_callable=AsyncMock,
                return_value={
                    "orphan_cleaned": 0,
                    "orphan_freed": 0,
                    "orphan_mods": [],
                },
            ),
        ):
            await mod_business_logic_service.cleanup_unused_mods(None)

        records = [
            r.message
            for r in caplog.records
            if "unused mod cleanup" in r.message.lower()
        ]
        assert records, "no cleanup summary logged"
        text = records[-1]
        assert "Steam unsubscription: 2 ok" in text
        assert "local cleanup: 0 mods" in text
        assert "skipped, Steam was running" in text


class TestCalculateFolderSize:
    """Test cases for the _calculate_folder_size method."""

    def test_calculate_folder_size_empty_directory(
        self, mod_business_logic_service: ModBusinessLogicService
    ) -> None:
        """Test that _calculate_folder_size returns 0 for empty directory."""
        with patch("os.scandir") as mock_scandir:
            mock_scandir.return_value = []
            result = mod_business_logic_service._calculate_folder_size(
                Path("/fake/path")
            )
            assert result == 0

    def test_calculate_folder_size_with_files(
        self, mod_business_logic_service: ModBusinessLogicService
    ) -> None:
        """Test that _calculate_folder_size sums file sizes correctly."""
        with patch("os.scandir") as mock_scandir:
            mock_file = MagicMock()
            mock_file.is_file.return_value = True
            mock_file.stat.return_value.st_size = 1024
            mock_file.is_dir.return_value = False
            mock_scandir.return_value = [mock_file]

            result = mod_business_logic_service._calculate_folder_size(
                Path("/fake/path")
            )
            assert result == 1024


class TestCleanupModFoldersRegression:
    """Regression tests for _cleanup_mod_folders behavior."""

    @pytest.mark.asyncio
    async def test_cleanup_mod_folders_calls_delete_folder_on_failure(
        self,
        mod_business_logic_service: ModBusinessLogicService,
        mock_acf_manager: MagicMock,
    ) -> None:
        """Test that _cleanup_mod_folders deletes folders if remove_mods fails.

        Regression test: Even if unsubscribe_from_mods fails, folders should
        be deleted as a fallback to ensure complete cleanup.
        """
        with (
            patch.object(
                mod_business_logic_service,
                "get_installed_mod_ids",
                new_callable=AsyncMock,
            ) as mock_installed,
            patch.object(
                mod_business_logic_service,
                "get_required_mods_report",
                new_callable=AsyncMock,
            ) as mock_required,
            patch.object(
                mod_business_logic_service, "get_unused_mod_ids", new_callable=AsyncMock
            ) as mock_unused,
            patch(
                "gui.composition_root.create_application_context"
            ) as mock_ctx_factory,
            patch.object(Path, "exists", return_value=True),
            patch.object(Path, "is_dir", return_value=True),
        ):
            mock_installed.return_value = {"1001", "1002"}
            mock_required.return_value = RequiredModsReport(
                mod_ids={"1001"}, total_servers=0
            )
            mock_unused.return_value = {"1002"}

            mock_ctx = MagicMock()
            mock_ctx.get = MagicMock(return_value=None)
            mock_ctx_factory.return_value = mock_ctx

            mock_acf_manager.remove_mods_from_acf_only = MagicMock(return_value=False)

            results = {
                "cleaned_mods": [],
                "failed_deletions": [],
                "total_cleaned": 0,
                "bytes_freed": 0,
            }

            await mod_business_logic_service._cleanup_mod_folders(
                {"1002"}, mock_acf_manager, results
            )

            mock_acf_manager.delete_mod_folder_with_retry.assert_called_once()


class TestCleanupOrphanFolders:
    """Test cases for the _cleanup_orphan_folders functionality."""

    @pytest.mark.asyncio
    async def test_cleanup_orphan_folders_removes_orphan_dirs(
        self,
        mod_business_logic_service: ModBusinessLogicService,
        mock_steam_integration: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Orphan folders (not in ACF nor required by favorites) are removed."""
        content_dir = tmp_path / "steamapps" / "workshop" / "content" / "221100"
        content_dir.mkdir(parents=True)

        orphan_mod = content_dir / "999999999"
        orphan_mod.mkdir()
        (orphan_mod / "datamodel.bin").write_bytes(b"x" * 1024)

        install_mod = content_dir / "111111111"
        install_mod.mkdir()
        (install_mod / "data.pak").write_bytes(b"y" * 2048)

        mock_steam_integration.find_steam_path = AsyncMock(return_value=tmp_path)

        with patch.object(
            mod_business_logic_service,
            "get_required_mods_report",
            new_callable=AsyncMock,
            return_value=RequiredModsReport(mod_ids=set(), total_servers=0),
        ):
            result = await mod_business_logic_service._cleanup_orphan_folders(
                {"111111111"}
            )

        assert result["orphan_cleaned"] == 1
        assert result["orphan_mods"] == ["999999999"]
        assert result["orphan_freed"] == 1024
        assert not orphan_mod.exists()
        assert install_mod.exists()

    @pytest.mark.asyncio
    async def test_cleanup_orphan_folders_preserves_installed_and_required(
        self,
        mod_business_logic_service: ModBusinessLogicService,
        mock_steam_integration: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Installed mods and required mods are not treated as orphans."""
        content_dir = tmp_path / "steamapps" / "workshop" / "content" / "221100"
        content_dir.mkdir(parents=True)

        orphan_mod = content_dir / "999999999"
        orphan_mod.mkdir()

        installed_mod = content_dir / "111111111"
        installed_mod.mkdir()

        required_mod = content_dir / "222222222"
        required_mod.mkdir()

        mock_steam_integration.find_steam_path = AsyncMock(return_value=tmp_path)

        original_method = mod_business_logic_service.get_required_mods_report
        mod_business_logic_service.get_required_mods_report = AsyncMock(  # type: ignore[method-assign]
            return_value=RequiredModsReport(mod_ids={"222222222"}, total_servers=1)
        )

        try:
            result = await mod_business_logic_service._cleanup_orphan_folders(
                {"111111111"}
            )

            assert result["orphan_cleaned"] == 1
            assert result["orphan_mods"] == ["999999999"]
            assert not orphan_mod.exists()
            assert installed_mod.exists()
            assert required_mod.exists()
        finally:
            mod_business_logic_service.get_required_mods_report = original_method  # type: ignore[method-assign]

    @pytest.mark.asyncio
    async def test_cleanup_orphan_folders_returns_empty_when_no_content_dir(
        self,
        mod_business_logic_service: ModBusinessLogicService,
        mock_steam_integration: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Returns empty results when content directory does not exist."""
        mock_steam_integration.find_steam_path = AsyncMock(return_value=tmp_path)

        result = await mod_business_logic_service._cleanup_orphan_folders({"111111111"})

        assert result["orphan_cleaned"] == 0
        assert result["orphan_freed"] == 0
        assert result["orphan_mods"] == []

    @pytest.mark.asyncio
    async def test_cleanup_passes_progress_callback_to_unsubscribe(
        self,
        mod_business_logic_service: ModBusinessLogicService,
    ) -> None:
        """The progress callback reaches workshop_client.unsubscribe_mods."""
        progress: list[tuple[int, int]] = []
        workshop_client = MagicMock()
        workshop_client.unsubscribe_mods = AsyncMock(
            return_value={
                "unsubscribed": ["1559212036"],
                "failed": {},
                "skipped": [],
                "total": 1,
            }
        )

        def callback(done: int, total: int) -> None:
            progress.append((done, total))

        with (
            patch.object(
                mod_business_logic_service,
                "get_installed_mod_ids",
                new_callable=AsyncMock,
                return_value={"1559212036"},
            ),
            patch.object(
                mod_business_logic_service,
                "get_required_mods_report",
                new_callable=AsyncMock,
                return_value=RequiredModsReport(mod_ids=set(), total_servers=0),
            ),
            patch.object(
                mod_business_logic_service,
                "get_unused_mod_ids",
                new_callable=AsyncMock,
                return_value={"1559212036"},
            ),
            patch.object(
                mod_business_logic_service.steam_integration,
                "is_steam_running",
                new_callable=AsyncMock,
                return_value=False,
            ),
            patch.object(
                mod_business_logic_service,
                "_workshop_api_client",
                workshop_client,
            ),
        ):
            await mod_business_logic_service.cleanup_unused_mods(
                None, {"1559212036"}, callback
            )

        workshop_client.unsubscribe_mods.assert_awaited_once_with(
            ["1559212036"], callback
        )


class TestCleanupModFoldersUnsafeIds:
    """Regression tests: unsafe mod IDs are skipped during cleanup."""

    @pytest.mark.asyncio
    async def test_cleanup_mod_folders_skips_unsafe_mod_ids(
        self,
        mod_business_logic_service: ModBusinessLogicService,
        mock_acf_manager: MagicMock,
    ) -> None:
        """Unsafe mod IDs never reach folder deletion or ACF removal."""
        results: dict[str, Any] = {}
        await mod_business_logic_service._cleanup.cleanup_mod_folders(
            {"/etc/passwd", "../evil", "111"}, mock_acf_manager, results
        )
        mock_acf_manager.delete_mod_folder_with_retry.assert_not_called()
        call = mock_acf_manager.remove_mods_from_acf_only.call_args
        assert call[0][0] == ["111"]
