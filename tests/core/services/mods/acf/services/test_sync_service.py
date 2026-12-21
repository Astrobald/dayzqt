"""Tests for ACF sync service."""

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from pytest_mock import MockerFixture

from core.services.mods.acf.services.sync_service import ACFSyncService
from tests.mock_factories import make_service_mock


class TestACFSyncService:
    """Test suite for ACFSyncService."""

    @pytest.fixture
    def mock_steam_integration(self) -> MagicMock:
        """Create mock Steam integration."""
        return make_service_mock()

    @pytest.fixture
    def mock_file_service(self) -> MagicMock:
        """Create mock file service."""
        return make_service_mock()

    @pytest.fixture
    def mock_queue_service(self) -> MagicMock:
        """Create mock queue service."""
        return make_service_mock()

    @pytest.fixture
    def sync_service(
        self,
        mock_steam_integration: MagicMock,
        mock_file_service: MagicMock,
        mock_queue_service: MagicMock,
    ) -> ACFSyncService:
        """Create sync service with mock dependencies."""
        # Clear cache before each test
        ACFSyncService.invalidate_timestamp_cache()
        return ACFSyncService(
            game_app_id="221100",
            steam_integration=mock_steam_integration,
            file_service=mock_file_service,
            queue_service=mock_queue_service,
        )

    def test_init_default_values(
        self,
        mock_steam_integration: MagicMock,
        mock_file_service: MagicMock,
        mock_queue_service: MagicMock,
    ) -> None:
        """Test default initialization."""
        service = ACFSyncService(
            game_app_id="221100",
            steam_integration=mock_steam_integration,
            file_service=mock_file_service,
            queue_service=mock_queue_service,
        )
        assert service._game_app_id == "221100"

    def test_init_custom_values(
        self,
        mock_steam_integration: MagicMock,
        mock_file_service: MagicMock,
        mock_queue_service: MagicMock,
    ) -> None:
        """Test custom initialization."""
        service = ACFSyncService(
            game_app_id="12345",
            steam_integration=mock_steam_integration,
            file_service=mock_file_service,
            queue_service=mock_queue_service,
        )
        assert service._game_app_id == "12345"

    def test_sync_acf_with_disk_queues_operation(
        self,
        sync_service: ACFSyncService,
        mock_queue_service: MagicMock,
    ) -> None:
        """Test that sync queues the operation."""
        sync_service.sync_acf_with_disk()

        mock_queue_service.queue_operation.assert_called_once()
        call_args = mock_queue_service.queue_operation.call_args
        assert call_args[0][0] == "sync_acf_with_disk"
        assert call_args[0][1] == sync_service._sync_acf_with_disk_impl

    def test_queued_impl_is_not_a_coroutine_function(
        self, sync_service: ACFSyncService
    ) -> None:
        """The queue worker calls the function without awaiting its result.

        A coroutine function would return an unawaited coroutine and the
        sync would silently never run.
        """
        import inspect

        assert not inspect.iscoroutinefunction(sync_service._sync_acf_with_disk_impl)

    @pytest.mark.asyncio
    async def test_sync_closes_coroutine_when_loop_already_running(
        self,
        sync_service: ACFSyncService,
        mock_steam_integration: MagicMock,
        mock_file_service: MagicMock,
    ) -> None:
        """asyncio.run() refusal closes the never-awaited paths coroutine.

        Running inside an event loop makes asyncio.run() raise immediately;
        the coroutine must be closed instead of lingering until GC, and the
        sync must abort without touching ACF files.
        """
        import inspect

        async def _paths() -> list[Path]:
            return []

        probe = _paths()
        mock_steam_integration.get_steam_library_paths = MagicMock(return_value=probe)
        sync_service._sync_acf_with_disk_impl()
        assert inspect.getcoroutinestate(probe) == inspect.CORO_CLOSED
        mock_file_service.load_acf.assert_not_called()

    def test_sync_single_library_success(
        self,
        sync_service: ACFSyncService,
        mock_steam_integration: MagicMock,
        mock_file_service: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Test syncing a single library."""
        library_path = tmp_path / "steam"
        acf_path = library_path / "steamapps" / "workshop" / "appworkshop_221100.acf"
        content_path = library_path / "steamapps" / "workshop" / "content" / "221100"
        mod_path = content_path / "111"

        acf_path.parent.mkdir(parents=True)
        content_path.mkdir(parents=True)
        mod_path.mkdir()

        # Create manifest with timestamp
        manifest_path = mod_path / "manifest.vdf"
        manifest_path.write_text('"manifest" {"timeupdated" "1234567890"}')

        acf_path.write_text('"test" "data"')

        mock_file_service.safe_update_acf.return_value = True

        with patch(
            "core.services.mods.acf.services.sync_service.vdf_load",
            return_value={
                "AppWorkshop": {
                    "WorkshopItemsInstalled": {
                        "111": {"timeupdated": "0"}  # Invalid timestamp
                    },
                    "WorkshopItemDetails": {"111": {"timeupdated": "0"}},
                }
            },
        ):
            sync_service._sync_single_library(library_path)

        # Should update ACF since timestamp was invalid
        mock_file_service.safe_update_acf.assert_called_once()

    def test_sync_single_library_no_changes(
        self,
        sync_service: ACFSyncService,
        mock_file_service: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Test syncing when no changes needed."""
        library_path = tmp_path / "steam"
        acf_path = library_path / "steamapps" / "workshop" / "appworkshop_221100.acf"
        content_path = library_path / "steamapps" / "workshop" / "content" / "221100"
        mod_path = content_path / "111"

        acf_path.parent.mkdir(parents=True)
        content_path.mkdir(parents=True)
        mod_path.mkdir()

        acf_path.write_text('"test" "data"')

        with patch(
            "core.services.mods.acf.services.sync_service.vdf_load",
            return_value={
                "AppWorkshop": {
                    "WorkshopItemsInstalled": {
                        "111": {"timeupdated": "1234567890"}  # Valid timestamp
                    },
                    "WorkshopItemDetails": {"111": {"timeupdated": "1234567890"}},
                }
            },
        ):
            sync_service._sync_single_library(library_path)

        # Should not update ACF since timestamps are valid
        mock_file_service.safe_update_acf.assert_not_called()

    def test_sync_single_library_no_content_dir(
        self,
        sync_service: ACFSyncService,
        tmp_path: Path,
    ) -> None:
        """Test syncing when content directory doesn't exist."""
        library_path = tmp_path / "steam"
        # Don't create content directory

        # Should not raise
        sync_service._sync_single_library(library_path)

    def test_sync_single_library_no_acf_file(
        self,
        sync_service: ACFSyncService,
        tmp_path: Path,
    ) -> None:
        """Test syncing when ACF file doesn't exist."""
        library_path = tmp_path / "steam"
        content_path = library_path / "steamapps" / "workshop" / "content" / "221100"
        content_path.mkdir(parents=True)
        # Don't create ACF file

        # Should not raise
        sync_service._sync_single_library(library_path)

    def test_update_mod_timestamp_needs_update(
        self,
        sync_service: ACFSyncService,
        tmp_path: Path,
    ) -> None:
        """Test updating mod timestamp when needed."""
        mod_path = tmp_path / "111"
        mod_path.mkdir()

        # Create manifest with timestamp
        manifest_path = mod_path / "manifest.vdf"
        manifest_path.write_text('"manifest" {"timeupdated" "1234567890"}')

        workshop_items = {"111": {"timeupdated": "0"}}  # Invalid
        workshop_details = {"111": {"timeupdated": "0"}}  # Invalid

        result = sync_service._update_mod_timestamp(
            "111", mod_path, workshop_items, workshop_details
        )

        assert result is True
        assert workshop_items["111"]["timeupdated"] == "1234567890"
        assert workshop_details["111"]["timeupdated"] == "1234567890"

    def test_update_mod_timestamp_no_change_needed(
        self,
        sync_service: ACFSyncService,
        tmp_path: Path,
    ) -> None:
        """Test when no timestamp update is needed."""
        mod_path = tmp_path / "111"
        mod_path.mkdir()

        workshop_items = {"111": {"timeupdated": "1234567890"}}  # Valid
        workshop_details = {"111": {"timeupdated": "1234567890"}}  # Valid

        result = sync_service._update_mod_timestamp(
            "111", mod_path, workshop_items, workshop_details
        )

        assert result is False

    def test_get_timestamp_from_manifest_vdf_success(
        self,
        tmp_path: Path,
    ) -> None:
        """Test getting timestamp from manifest.vdf."""
        mod_path = tmp_path / "111"
        mod_path.mkdir()

        manifest_path = mod_path / "manifest.vdf"
        manifest_path.write_text('"manifest" {"timeupdated" "1234567890"}')

        result = ACFSyncService._get_timestamp_from_manifest_vdf(mod_path, "111")

        assert result == 1234567890

    def test_get_timestamp_from_manifest_vdf_not_found(
        self,
        tmp_path: Path,
    ) -> None:
        """Test when manifest.vdf doesn't exist."""
        mod_path = tmp_path / "111"
        mod_path.mkdir()

        result = ACFSyncService._get_timestamp_from_manifest_vdf(mod_path, "111")

        assert result is None

    def test_get_timestamp_from_acf_file_success(
        self,
        tmp_path: Path,
    ) -> None:
        """Test getting timestamp from .acf file."""
        mod_path = tmp_path / "111"
        mod_path.mkdir()

        acf_path = mod_path / "data.acf"
        acf_path.write_text(
            '"AppWorkshop" {"WorkshopItemDetails" {"111" {"timeupdated" "1234567890"}}}'
        )

        result = ACFSyncService._get_timestamp_from_acf_file(mod_path, "111")

        assert result == 1234567890

    def test_get_timestamp_from_file_mtime(
        self,
        tmp_path: Path,
    ) -> None:
        """Test getting timestamp from file mtime."""
        mod_path = tmp_path / "111"
        mod_path.mkdir()

        # Create a file
        test_file = mod_path / "test.txt"
        test_file.write_text("test content")

        result = ACFSyncService._get_timestamp_from_file_mtime(mod_path)

        assert result is not None
        assert result > 0

    def test_get_timestamp_from_dir_mtime(
        self,
        tmp_path: Path,
    ) -> None:
        """Test getting timestamp from directory mtime."""
        mod_path = tmp_path / "111"
        mod_path.mkdir()

        result = ACFSyncService._get_timestamp_from_dir_mtime(mod_path, "111")

        assert result is not None
        assert result > 0

    def test_get_fallback_timestamp(self) -> None:
        """Test fallback timestamp."""
        result = ACFSyncService._get_fallback_timestamp("111")

        assert result > 0
        import time

        # Should be approximately current time minus 1 hour
        assert result < int(time.time())
        assert result > int(time.time()) - 7200  # Within 2 hours

    def test_invalidate_timestamp_cache_single(
        self,
        sync_service: ACFSyncService,
    ) -> None:
        """Test invalidating single cache entry."""
        # Add entries to cache
        ACFSyncService._timestamp_cache["111"] = 123
        ACFSyncService._timestamp_cache["222"] = 456

        ACFSyncService.invalidate_timestamp_cache("111")

        assert "111" not in ACFSyncService._timestamp_cache
        assert "222" in ACFSyncService._timestamp_cache

    def test_invalidate_timestamp_cache_all(
        self,
        sync_service: ACFSyncService,
    ) -> None:
        """Test clearing entire cache."""
        ACFSyncService._timestamp_cache["111"] = 123
        ACFSyncService._timestamp_cache["222"] = 456

        ACFSyncService.invalidate_timestamp_cache()

        assert len(ACFSyncService._timestamp_cache) == 0

    def test_get_sync_status(
        self,
        sync_service: ACFSyncService,
    ) -> None:
        """Test getting sync status."""
        ACFSyncService._timestamp_cache["111"] = 123
        ACFSyncService._timestamp_cache["222"] = 456

        status = sync_service.get_sync_status()

        assert status["cache_size"] == 2
        assert status["game_app_id"] == "221100"

    def test_clear_cache(
        self,
        sync_service: ACFSyncService,
    ) -> None:
        """Test clearing cache via method."""
        ACFSyncService._timestamp_cache["111"] = 123

        sync_service.clear_cache()

        assert len(ACFSyncService._timestamp_cache) == 0

    def test_get_mod_timestamp_from_manifest_with_cache(
        self,
        tmp_path: Path,
    ) -> None:
        """Test that timestamp is cached after first read."""
        mod_path = tmp_path / "111"
        mod_path.mkdir()

        manifest_path = mod_path / "manifest.vdf"
        manifest_path.write_text('"manifest" {"timeupdated" "1234567890"}')

        # First read
        result1 = ACFSyncService._get_mod_timestamp_from_manifest(mod_path)
        assert result1 == 1234567890

        # Second read should come from cache
        result2 = ACFSyncService._get_mod_timestamp_from_manifest(mod_path)
        assert result2 == 1234567890

        # Should be in cache
        assert ACFSyncService._timestamp_cache["111"] == 1234567890

    def test_sync_single_library_no_workshop_path(
        self,
        sync_service: ACFSyncService,
        tmp_path: Path,
    ) -> None:
        """Test _sync_single_library when workshop path doesn't exist."""
        # Call with non-existent path
        sync_service._sync_single_library(tmp_path)

        # Should return early without error

    def test_sync_single_library_no_acf_file_v2(
        self,
        sync_service: ACFSyncService,
        tmp_path: Path,
    ) -> None:
        """Test _sync_single_library when ACF file doesn't exist (v2)."""
        # Create workshop content path but not ACF file
        workshop_path = (
            tmp_path / "steamapps" / "workshop" / "content" / sync_service._game_app_id
        )
        workshop_path.mkdir(parents=True)

        sync_service._sync_single_library(tmp_path)

        # Should return early without error

    def test_sync_single_library_no_workshop_items(
        self,
        sync_service: ACFSyncService,
        tmp_path: Path,
    ) -> None:
        """Test _sync_single_library when no WorkshopItemsInstalled section."""
        # Create workshop content path
        workshop_path = (
            tmp_path / "steamapps" / "workshop" / "content" / sync_service._game_app_id
        )
        workshop_path.mkdir(parents=True)

        # Create ACF file without WorkshopItemsInstalled
        acf_path = (
            tmp_path
            / "steamapps"
            / "workshop"
            / f"appworkshop_{sync_service._game_app_id}.acf"
        )
        acf_path.write_text('"AppWorkshop" {}')

        sync_service._sync_single_library(tmp_path)

        # Should return early without error

    def test_sync_single_library_no_changes_needed(
        self,
        sync_service: ACFSyncService,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """Test _sync_single_library when no timestamp changes needed."""
        # Create workshop content path with mod
        workshop_path = (
            tmp_path / "steamapps" / "workshop" / "content" / sync_service._game_app_id
        )
        mod_path = workshop_path / "111"
        mod_path.mkdir(parents=True)

        # Create ACF file with valid timestamp
        acf_path = (
            tmp_path
            / "steamapps"
            / "workshop"
            / f"appworkshop_{sync_service._game_app_id}.acf"
        )
        acf_path.write_text(
            '"AppWorkshop" {\n'
            '    "WorkshopItemsInstalled" {\n'
            '        "111" {"timeupdated" "1234567890"}\n'
            "    }\n"
            "}"
        )

        # Mock _update_mod_timestamp to return False (no change needed)
        mocker.patch.object(sync_service, "_update_mod_timestamp", return_value=False)

        sync_service._sync_single_library(tmp_path)

        # Should complete without updating ACF

    def test_update_mod_timestamp_invalid_format(
        self,
        sync_service: ACFSyncService,
    ) -> None:
        """Test _update_mod_timestamp handles invalid timestamp format."""
        workshop_items: dict[str, Any] = {"111": {"timeupdated": "invalid"}}
        workshop_details: dict[str, Any] = {}

        # Create a mock mod path that exists
        with (
            patch("pathlib.Path.exists", return_value=True),
            patch.object(
                sync_service, "_get_mod_timestamp_from_manifest", return_value=12345
            ),
        ):
            result = sync_service._update_mod_timestamp(
                "111", Path("/fake/path/111"), workshop_items, workshop_details
            )

        assert result is True
        assert workshop_items["111"]["timeupdated"] == "12345"

    def test_update_mod_timestamp_value_error(
        self,
        sync_service: ACFSyncService,
    ) -> None:
        """Test _update_mod_timestamp handles ValueError from int()."""
        workshop_items: dict[str, Any] = {"111": {"timeupdated": "abc"}}
        workshop_details: dict[str, Any] = {}

        with (
            patch("pathlib.Path.exists", return_value=True),
            patch.object(
                sync_service, "_get_mod_timestamp_from_manifest", return_value=12345
            ),
        ):
            result = sync_service._update_mod_timestamp(
                "111", Path("/fake/path/111"), workshop_items, workshop_details
            )

        assert result is True

    def test_update_mod_timestamp_no_details_update(
        self,
        sync_service: ACFSyncService,
    ) -> None:
        """Test _update_mod_timestamp when mod not in workshop_details."""
        workshop_items: dict[str, Any] = {"111": {"timeupdated": "0"}}
        workshop_details: dict[str, Any] = {}  # No "111" key

        with (
            patch("pathlib.Path.exists", return_value=True),
            patch.object(
                sync_service, "_get_mod_timestamp_from_manifest", return_value=12345
            ),
        ):
            result = sync_service._update_mod_timestamp(
                "111", Path("/fake/path/111"), workshop_items, workshop_details
            )

        assert result is True

    def test_update_mod_details_timestamp_invalid(
        self,
        sync_service: ACFSyncService,
    ) -> None:
        """Test updating mod details timestamp when invalid."""
        workshop_items: dict[str, Any] = {"111": {"timeupdated": "0"}}
        workshop_details: dict[str, Any] = {"111": {"timeupdated": "invalid"}}

        with (
            patch("pathlib.Path.exists", return_value=True),
            patch.object(
                sync_service, "_get_mod_timestamp_from_manifest", return_value=12345
            ),
        ):
            result = sync_service._update_mod_timestamp(
                "111", Path("/fake/path/111"), workshop_items, workshop_details
            )

        assert result is True
        assert workshop_details["111"]["timeupdated"] == "12345"

    def test_get_timestamp_from_manifest_vdf_parse_error(
        self,
        tmp_path: Path,
    ) -> None:
        """Test _get_timestamp_from_manifest_vdf handles parse error."""
        mod_path = tmp_path / "111"
        mod_path.mkdir()

        # Create invalid manifest.vdf
        manifest_path = mod_path / "manifest.vdf"
        manifest_path.write_text("invalid vdf content")

        with patch(
            "core.services.mods.acf.services.sync_service.vdf_load",
            side_effect=ValueError("Parse error"),
        ):
            result = ACFSyncService._get_timestamp_from_manifest_vdf(mod_path, "111")

        assert result is None

    def test_get_timestamp_from_acf_file_parse_error(
        self,
        tmp_path: Path,
    ) -> None:
        """Test _get_timestamp_from_acf_file handles parse error."""
        mod_path = tmp_path / "111"
        mod_path.mkdir()

        acf_path = mod_path / "data.acf"
        acf_path.write_text("invalid vdf")

        with patch(
            "core.services.mods.acf.services.sync_service.vdf_load",
            side_effect=ValueError("Parse error"),
        ):
            result = ACFSyncService._get_timestamp_from_acf_file(mod_path, "111")

        assert result is None


class TestACFSyncUnsafeModId:
    """Regression tests: unsafe mod IDs are skipped during sync."""

    @pytest.fixture
    def mock_steam_integration(self) -> MagicMock:
        """Create mock Steam integration."""
        return make_service_mock()

    @pytest.fixture
    def mock_file_service(self) -> MagicMock:
        """Create mock file service."""
        return make_service_mock()

    @pytest.fixture
    def mock_queue_service(self) -> MagicMock:
        """Create mock queue service."""
        return make_service_mock()

    @pytest.fixture
    def sync_service(
        self,
        mock_steam_integration: MagicMock,
        mock_file_service: MagicMock,
        mock_queue_service: MagicMock,
    ) -> ACFSyncService:
        """Create sync service with mock dependencies."""
        ACFSyncService.invalidate_timestamp_cache()
        return ACFSyncService(
            game_app_id="221100",
            steam_integration=mock_steam_integration,
            file_service=mock_file_service,
            queue_service=mock_queue_service,
        )

    def test_sync_single_library_skips_unsafe_mod_id(
        self,
        sync_service: ACFSyncService,
        mock_file_service: MagicMock,
        tmp_path: Path,
    ) -> None:
        """A hostile mod ID must not resolve to a folder outside content."""
        library_path = tmp_path / "steam"
        acf_path = library_path / "steamapps" / "workshop" / "appworkshop_221100.acf"
        acf_path.parent.mkdir(parents=True)
        outside = library_path / "steamapps" / "workshop" / "evil"
        outside.mkdir(parents=True)
        (outside / "manifest.vdf").write_text('"manifest" {"timeupdated" "1234567890"}')
        acf_path.write_text('"test" "data"')

        with patch(
            "core.services.mods.acf.services.sync_service.vdf_load",
            return_value={
                "AppWorkshop": {
                    "WorkshopItemsInstalled": {"../../evil": {"timeupdated": "0"}},
                    "WorkshopItemDetails": {"../../evil": {"timeupdated": "0"}},
                }
            },
        ):
            sync_service._sync_single_library(library_path)

        mock_file_service.safe_update_acf.assert_not_called()
