"""Tests for ACF unsubscribe service."""

import inspect
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_mock import MockerFixture

from core.services.mods.acf.services.unsubscribe_service import ACFUnsubscribeService
from tests.mock_factories import make_service_mock


class TestACFUnsubscribeService:
    """Test suite for ACFUnsubscribeService."""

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
    def unsubscribe_service(
        self,
        mock_steam_integration: MagicMock,
        mock_file_service: MagicMock,
        mock_queue_service: MagicMock,
    ) -> ACFUnsubscribeService:
        """Create unsubscribe service with mock dependencies."""
        return ACFUnsubscribeService(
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
        service = ACFUnsubscribeService(
            game_app_id="221100",
            steam_integration=mock_steam_integration,
            file_service=mock_file_service,
            queue_service=mock_queue_service,
        )
        assert service._game_app_id == "221100"
        assert service._max_delete_retries == 3

    def test_init_custom_values(
        self,
        mock_steam_integration: MagicMock,
        mock_file_service: MagicMock,
        mock_queue_service: MagicMock,
    ) -> None:
        """Test custom initialization."""
        service = ACFUnsubscribeService(
            game_app_id="12345",
            steam_integration=mock_steam_integration,
            file_service=mock_file_service,
            queue_service=mock_queue_service,
            max_delete_retries=5,
        )
        assert service._game_app_id == "12345"
        assert service._max_delete_retries == 5

    def test_unsubscribe_from_mods_queues_operation(
        self,
        unsubscribe_service: ACFUnsubscribeService,
        mock_queue_service: MagicMock,
    ) -> None:
        """Test that unsubscribe queues the guarded operation."""
        unsubscribe_service.unsubscribe_from_mods(["111", "222"])

        mock_queue_service.queue_operation.assert_called_once()
        call_args = mock_queue_service.queue_operation.call_args
        assert call_args[0][0] == "unsubscribe_from_mods"
        assert (
            call_args[0][1] == unsubscribe_service._unsubscribe_from_mods_guard_and_impl
        )
        assert call_args[0][2] == ["111", "222"]
        assert call_args[0][3] is None  # No callback

    def test_unsubscribe_from_mods_with_callback(
        self,
        unsubscribe_service: ACFUnsubscribeService,
        mock_queue_service: MagicMock,
    ) -> None:
        """Test unsubscribe with progress callback."""
        callback = MagicMock()
        unsubscribe_service.unsubscribe_from_mods(["111"], callback)

        call_args = mock_queue_service.queue_operation.call_args
        assert call_args[0][3] is callback

    @pytest.mark.asyncio
    async def test_unsubscribe_empty_list(
        self,
        unsubscribe_service: ACFUnsubscribeService,
    ) -> None:
        """Test unsubscribe with empty list returns early."""
        # Should not raise, just return early
        unsubscribe_service._unsubscribe_from_mods_impl([])

    def test_check_mod_dependencies_no_dependencies(
        self,
        unsubscribe_service: ACFUnsubscribeService,
    ) -> None:
        """Test dependency check with no dependencies."""
        acf_data: dict[str, Any] = {
            "AppWorkshop": {
                "WorkshopItemDetails": {
                    "111": {},
                    "222": {},
                }
            }
        }

        result = ACFUnsubscribeService._check_mod_dependencies(["111"], acf_data)

        assert result == []

    def test_check_mod_dependencies_null_app_workshop(
        self,
        unsubscribe_service: ACFUnsubscribeService,
    ) -> None:
        """ACF data with AppWorkshop set to None does not raise."""
        acf_data: dict[str, Any] = {"AppWorkshop": None}

        result = ACFUnsubscribeService._check_mod_dependencies(["111"], acf_data)

        assert result == []

    def test_check_mod_dependencies_found(
        self,
        unsubscribe_service: ACFUnsubscribeService,
    ) -> None:
        """Test dependency check finds dependent mods."""
        acf_data = {
            "AppWorkshop": {
                "WorkshopItemDetails": {
                    "111": {},
                    "222": {"dependencies": ["111"]},
                    "333": {},
                }
            }
        }

        result = ACFUnsubscribeService._check_mod_dependencies(["111"], acf_data)

        assert result == ["222"]

    def test_delete_mod_folder_with_retry_success(
        self,
        unsubscribe_service: ACFUnsubscribeService,
        tmp_path: Path,
    ) -> None:
        """Test successful folder deletion."""
        mod_path = tmp_path / "mod_folder"
        mod_path.mkdir()
        (mod_path / "file.txt").write_text("test")

        result = ACFUnsubscribeService.delete_mod_folder_with_retry(
            mod_path, "111", max_retries=1
        )

        assert result is True
        assert not mod_path.exists()

    def test_delete_mod_folder_with_retry_failure(
        self,
        unsubscribe_service: ACFUnsubscribeService,
        tmp_path: Path,
    ) -> None:
        """Test folder deletion failure (path doesn't exist)."""
        mod_path = tmp_path / "nonexistent"

        result = ACFUnsubscribeService.delete_mod_folder_with_retry(
            mod_path, "111", max_retries=1
        )

        assert result is False

    @pytest.mark.asyncio
    async def test_get_mod_paths(
        self,
        unsubscribe_service: ACFUnsubscribeService,
        mock_steam_integration: MagicMock,
    ) -> None:
        """Test getting mod paths across libraries."""
        mock_steam_integration.get_steam_library_paths = AsyncMock(
            return_value=[
                Path("/lib1"),
                Path("/lib2"),
            ]
        )

        result = await unsubscribe_service.get_mod_paths("111")

        assert len(result) == 2
        assert Path("/lib1/steamapps/workshop/content/221100/111") in result
        assert Path("/lib2/steamapps/workshop/content/221100/111") in result

    @pytest.mark.asyncio
    async def test_is_mod_installed_true(
        self,
        unsubscribe_service: ACFUnsubscribeService,
        tmp_path: Path,
    ) -> None:
        """Test checking if mod is installed (exists)."""
        mod_path = tmp_path / "steamapps" / "workshop" / "content" / "221100" / "111"
        mod_path.mkdir(parents=True)

        with patch.object(
            unsubscribe_service, "get_mod_paths", return_value=[mod_path]
        ):
            result = await unsubscribe_service.is_mod_installed("111")

        assert result is True

    @pytest.mark.asyncio
    async def test_is_mod_installed_false(
        self,
        unsubscribe_service: ACFUnsubscribeService,
    ) -> None:
        """Test checking if mod is installed (doesn't exist)."""
        with patch.object(
            unsubscribe_service,
            "get_mod_paths",
            return_value=[Path("/nonexistent/mod")],
        ):
            result = await unsubscribe_service.is_mod_installed("111")

        assert result is False

    @pytest.mark.asyncio
    async def test_get_installed_mods(
        self,
        unsubscribe_service: ACFUnsubscribeService,
        tmp_path: Path,
    ) -> None:
        """Test filtering installed mods."""
        # Create only mod 111
        mod_path = tmp_path / "steamapps" / "workshop" / "content" / "221100" / "111"
        mod_path.mkdir(parents=True)

        with patch.object(
            unsubscribe_service._steam_integration,
            "get_steam_library_paths",
            AsyncMock(return_value=[tmp_path]),
        ):
            result = await unsubscribe_service.get_installed_mods(["111", "222", "333"])

        assert result == {"111"}

    def test_find_and_delete_mod_success(
        self,
        unsubscribe_service: ACFUnsubscribeService,
        tmp_path: Path,
    ) -> None:
        """Test finding and deleting mod folder."""
        mod_path = tmp_path / "steamapps" / "workshop" / "content" / "221100" / "111"
        mod_path.mkdir(parents=True)

        result = unsubscribe_service._find_and_delete_mod([tmp_path], "111")

        assert result is True
        assert not mod_path.exists()

    def test_find_and_delete_mod_not_found(
        self,
        unsubscribe_service: ACFUnsubscribeService,
    ) -> None:
        """Test when mod folder not found."""
        result = unsubscribe_service._find_and_delete_mod([Path("/nonexistent")], "111")

        assert result is False

    def test_update_single_acf_file_removes_mods(
        self,
        unsubscribe_service: ACFUnsubscribeService,
        mock_file_service: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Test ACF file update removes mod entries."""
        acf_path = tmp_path / "appworkshop.acf"
        acf_path.write_text('"test" "data"')

        mock_file_service.safe_update_acf.return_value = True

        with patch(
            "core.services.mods.acf.services.unsubscribe_service.vdf_load",
            return_value={
                "AppWorkshop": {
                    "WorkshopItemsInstalled": {"111": {}, "222": {}},
                    "WorkshopItemDetails": {"111": {}, "222": {}},
                }
            },
        ):
            unsubscribe_service._update_single_acf_file(acf_path, ["111"])

        # Verify safe_update_acf was called
        mock_file_service.safe_update_acf.assert_called_once()
        call_args = mock_file_service.safe_update_acf.call_args
        assert call_args[0][1]["AppWorkshop"]["WorkshopItemsInstalled"] == {"222": {}}
        assert call_args[0][1]["AppWorkshop"]["WorkshopItemDetails"] == {"222": {}}

    def test_update_single_acf_file_no_matching_mods(
        self,
        unsubscribe_service: ACFUnsubscribeService,
        mock_file_service: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Test ACF update when no mods match."""
        acf_path = tmp_path / "appworkshop.acf"
        acf_path.write_text('"test" "data"')

        with patch(
            "core.services.mods.acf.services.unsubscribe_service.vdf_load",
            return_value={
                "AppWorkshop": {
                    "WorkshopItemsInstalled": {"222": {}},
                    "WorkshopItemDetails": {"222": {}},
                }
            },
        ):
            unsubscribe_service._update_single_acf_file(acf_path, ["111"])

        # safe_update_acf should not be called since no mods were removed
        mock_file_service.safe_update_acf.assert_not_called()

    def test_report_progress_with_callback(
        self,
        unsubscribe_service: ACFUnsubscribeService,
    ) -> None:
        """Test progress reporting."""
        callback = MagicMock()

        ACFUnsubscribeService._report_progress(callback, 5, 10, "111")

        callback.assert_called_once_with(5, 10, "111")

    def test_report_progress_callback_error(
        self,
        unsubscribe_service: ACFUnsubscribeService,
    ) -> None:
        """Test progress reporting when callback raises."""
        callback = MagicMock(side_effect=RuntimeError("Test error"))

        # Should not raise
        ACFUnsubscribeService._report_progress(callback, 5, 10, "111")

    def test_report_progress_no_callback(
        self,
        unsubscribe_service: ACFUnsubscribeService,
    ) -> None:
        """Test progress reporting with no callback."""
        # Should not raise
        ACFUnsubscribeService._report_progress(None, 5, 10, "111")

    def test_delete_mod_folders_reports_progress(
        self,
        unsubscribe_service: ACFUnsubscribeService,
        tmp_path: Path,
    ) -> None:
        """Test that progress is reported during folder deletion."""
        callback = MagicMock()

        # Create mod folders
        for mod_id in ["111", "222"]:
            mod_path = (
                tmp_path / "steamapps" / "workshop" / "content" / "221100" / mod_id
            )
            mod_path.mkdir(parents=True)

        unsubscribe_service._delete_mod_folders([tmp_path], ["111", "222"], callback)

        # Callback should be called for each mod + final
        assert callback.call_count >= 3

    def test_delete_mod_folders_not_found_warning(
        self,
        unsubscribe_service: ACFUnsubscribeService,
        tmp_path: Path,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Test warning when mod folder not found."""
        # Try to delete mod that doesn't exist
        with caplog.at_level("WARNING"):
            unsubscribe_service._delete_mod_folders([tmp_path], ["999"], None)

        assert "Mod folder not found" in caplog.text
        assert "999" in caplog.text

    def test_delete_mod_folders_not_found(
        self,
        unsubscribe_service: ACFUnsubscribeService,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """Test handling when mod folder is not found."""
        callback = MagicMock()

        # Create mod folder
        mod_path = tmp_path / "steamapps" / "workshop" / "content" / "221100" / "111"
        mod_path.mkdir(parents=True)

        # Mock _find_and_delete_mod to return False (folder not found)
        mocker.patch.object(
            unsubscribe_service,
            "_find_and_delete_mod",
            return_value=False,
        )

        # Should not raise
        unsubscribe_service._delete_mod_folders([tmp_path], ["111"], callback)

        # Callback should be called for progress
        assert callback.call_count >= 1

    def test_update_acf_files_acf_not_exist(
        self,
        unsubscribe_service: ACFUnsubscribeService,
        tmp_path: Path,
    ) -> None:
        """Test _update_acf_files skips non-existent ACF files."""
        # Call with library path that has no ACF file
        unsubscribe_service._update_acf_files([tmp_path], ["111"])

        # Should return early without error

    def test_update_single_acf_file_exception(
        self,
        unsubscribe_service: ACFUnsubscribeService,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """Test error handling in _update_single_acf_file."""
        # Create valid ACF file
        acf_path = tmp_path / "appworkshop_221100.acf"
        acf_path.write_text(
            '"AppWorkshop" {\n'
            '    "WorkshopItemsInstalled" {\n'
            '        "111" {"timeupdated" "1234567890"}\n'
            "    }\n"
            "}"
        )

        # Mock file_service to raise exception
        mocker.patch.object(
            unsubscribe_service._file_service,
            "safe_update_acf",
            side_effect=OSError("Write error"),
        )

        # Should not raise even with exception
        unsubscribe_service._update_single_acf_file(acf_path, ["111"])

    def test_check_mod_dependencies_with_dependencies(
        self,
        unsubscribe_service: ACFUnsubscribeService,
    ) -> None:
        """Test _check_mod_dependencies finds dependent mods."""
        acf_data = {
            "AppWorkshop": {
                "WorkshopItemDetails": {
                    "222": {"dependencies": ["111"]},  # 222 depends on 111
                    "333": {"dependencies": ["444"]},  # 333 depends on 444 (not 111)
                }
            }
        }

        result = ACFUnsubscribeService._check_mod_dependencies(["111"], acf_data)

        assert "222" in result
        assert "333" not in result

    def test_unsubscribe_from_mods_empty_list(
        self,
        unsubscribe_service: ACFUnsubscribeService,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Test unsubscribe_from_mods with empty list returns early."""
        # Should return early without error when mod_ids is empty
        unsubscribe_service.unsubscribe_from_mods([])

        # No assertion needed - just verifying it doesn't raise

    def test_unsubscribe_from_mods_integration(
        self,
        unsubscribe_service: ACFUnsubscribeService,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """Test unsubscribe_from_mods integration with mocked services."""
        # Create workshop content path
        workshop_path = tmp_path / "steamapps" / "workshop" / "content" / "221100"
        mod_path = workshop_path / "111"
        mod_path.mkdir(parents=True)

        # Create ACF file
        acf_path = tmp_path / "steamapps" / "workshop" / "appworkshop_221100.acf"
        acf_path.write_text(
            '"AppWorkshop" {\n'
            '    "WorkshopItemsInstalled" {\n'
            '        "111" {"timeupdated" "1234567890"}\n'
            "    }\n"
            "}"
        )

        # Mock steam integration to return our test path
        unsubscribe_service._steam_integration.get_steam_library_paths.return_value = [  # type: ignore[attr-defined]
            tmp_path
        ]

        # Mock file service and delete operations
        mocker.patch.object(
            unsubscribe_service._file_service,
            "safe_update_acf",
            return_value=True,
        )
        mocker.patch.object(
            unsubscribe_service,
            "delete_mod_folder_with_retry",
            return_value=True,
        )

        callback = MagicMock()
        unsubscribe_service.unsubscribe_from_mods(["111"], callback)

        # Test passes if no exception is raised

    def test_unsubscribe_guard_skips_when_steam_running(
        self,
        unsubscribe_service: ACFUnsubscribeService,
        mock_steam_integration: MagicMock,
        mock_queue_service: MagicMock,
    ) -> None:
        """Local ACF edit is skipped while the Steam client is running."""
        mock_steam_integration.is_steam_running = MagicMock(return_value=True)

        unsubscribe_service.unsubscribe_from_mods(["1559212036"])

        mock_queue_service.queue_operation.assert_called_once()
        queued_func = mock_queue_service.queue_operation.call_args[0][1]
        with patch.object(unsubscribe_service, "_unsubscribe_from_mods_impl") as impl:
            queued_func(["1559212036"])
        impl.assert_not_called()

    def test_unsubscribe_guard_runs_when_steam_closed(
        self,
        unsubscribe_service: ACFUnsubscribeService,
        mock_steam_integration: MagicMock,
        mock_queue_service: MagicMock,
    ) -> None:
        """Local ACF edit runs when the Steam client is not running."""
        mock_steam_integration.is_steam_running = MagicMock(return_value=False)

        unsubscribe_service.unsubscribe_from_mods(["1559212036"])

        queued_func = mock_queue_service.queue_operation.call_args[0][1]
        with patch.object(unsubscribe_service, "_unsubscribe_from_mods_impl") as impl:
            queued_func(["1559212036"])
        impl.assert_called_once()

    def test_unsubscribe_guard_ignores_check_failure(
        self,
        unsubscribe_service: ACFUnsubscribeService,
        mock_steam_integration: MagicMock,
        mock_queue_service: MagicMock,
    ) -> None:
        """A failed Steam check does not block the unsubscription."""
        mock_steam_integration.is_steam_running = MagicMock(
            side_effect=OSError("psutil unavailable")
        )

        unsubscribe_service.unsubscribe_from_mods(["1559212036"])

        queued_func = mock_queue_service.queue_operation.call_args[0][1]
        with patch.object(unsubscribe_service, "_unsubscribe_from_mods_impl") as impl:
            queued_func(["1559212036"])
        impl.assert_called_once()

    @pytest.mark.asyncio
    async def test_get_mod_paths_rejects_traversal(
        self,
        unsubscribe_service: ACFUnsubscribeService,
        mock_steam_integration: MagicMock,
    ) -> None:
        """A traversal mod ID must not resolve to any path."""
        mock_steam_integration.get_steam_library_paths = AsyncMock(
            return_value=[Path("/fake/library")]
        )

        for unsafe in ["../../etc", "/etc/passwd", "..", "  ", "12ab"]:
            result = await unsubscribe_service.get_mod_paths(unsafe)
            assert result == [], unsafe

    @pytest.mark.asyncio
    async def test_get_mod_paths_accepts_valid_id(
        self,
        unsubscribe_service: ACFUnsubscribeService,
        mock_steam_integration: MagicMock,
    ) -> None:
        """A valid numeric mod ID resolves inside the workshop directory."""
        mock_steam_integration.get_steam_library_paths = AsyncMock(
            return_value=[Path("/fake/library")]
        )

        result = await unsubscribe_service.get_mod_paths("1559212036")

        assert len(result) == 1
        assert result[0] == Path(
            "/fake/library/steamapps/workshop/content/221100/1559212036"
        )

    def test_find_and_delete_mod_rejects_traversal(
        self,
        unsubscribe_service: ACFUnsubscribeService,
        mock_steam_integration: MagicMock,
    ) -> None:
        """Deletion must refuse IDs escaping the workshop content directory."""
        mock_steam_integration.get_steam_library_paths = MagicMock(
            return_value=[Path("/fake/library")]
        )

        with patch.object(
            unsubscribe_service, "delete_mod_folder_with_retry"
        ) as mock_delete:
            for unsafe in ["../evil", "/etc", "..", "abc"]:
                assert (
                    unsubscribe_service._find_and_delete_mod([Path("/fake")], unsafe)
                    is False
                )

        mock_delete.assert_not_called()

    def test_find_and_delete_mod_allows_valid_id(
        self,
        unsubscribe_service: ACFUnsubscribeService,
    ) -> None:
        """A valid mod ID inside an existing folder is deleted."""
        with (
            patch("pathlib.Path.exists", return_value=True),
            patch("pathlib.Path.is_dir", return_value=True),
            patch.object(
                unsubscribe_service,
                "delete_mod_folder_with_retry",
                return_value=True,
            ) as mock_delete,
        ):
            result = unsubscribe_service._find_and_delete_mod(
                [Path("/fake/library")], "1559212036"
            )

        assert result is True
        mock_delete.assert_called_once()


class TestUnsubscribeRemainingBranches:
    """Branches missed by earlier tests."""

    def _service(self, steam: MagicMock | None = None) -> ACFUnsubscribeService:
        return ACFUnsubscribeService(
            game_app_id="221100",
            steam_integration=steam if steam is not None else MagicMock(),
            file_service=MagicMock(),
            queue_service=MagicMock(),
        )

    def test_guard_async_steam_running_true_skips(self, mocker: MockerFixture) -> None:
        si = MagicMock()
        svc = self._service(si)

        async def _running() -> bool:
            return True

        si.is_steam_running = MagicMock(return_value=_running())
        with patch.object(svc, "_unsubscribe_from_mods_impl") as impl:
            svc._unsubscribe_from_mods_guard_and_impl(["1"])
        impl.assert_not_called()

    def test_guard_async_steam_check_runtime_error(self, mocker: MockerFixture) -> None:
        si = MagicMock()
        svc = self._service(si)

        async def _boom() -> bool:
            raise RuntimeError("loop issue")

        si.is_steam_running = MagicMock(return_value=_boom())
        with patch.object(svc, "_unsubscribe_from_mods_impl") as impl:
            svc._unsubscribe_from_mods_guard_and_impl(["1"])
        impl.assert_called_once()

    @pytest.mark.asyncio
    async def test_guard_closes_coroutine_when_loop_already_running(self) -> None:
        """asyncio.run() refusal inside a running loop closes the probe coroutine.

        The guard runs on an already-running loop here, so asyncio.run()
        raises immediately; the never-awaited coroutine must be closed
        instead of lingering until garbage collection.
        """
        si = MagicMock()
        svc = self._service(si)

        async def _running() -> bool:
            return True

        probe = _running()
        si.is_steam_running = MagicMock(return_value=probe)
        with patch.object(svc, "_unsubscribe_from_mods_impl") as impl:
            svc._unsubscribe_from_mods_guard_and_impl(["1"])
        assert inspect.getcoroutinestate(probe) == inspect.CORO_CLOSED
        impl.assert_called_once()

    def test_impl_async_library_paths(self, tmp_path: Path) -> None:
        si = MagicMock()
        svc = self._service(si)

        async def _paths() -> list[Path]:
            return [tmp_path]

        si.get_steam_library_paths = MagicMock(return_value=_paths())
        with (
            patch.object(svc, "_update_acf_files") as acf,
            patch.object(svc, "_delete_mod_folders"),
        ):
            svc._unsubscribe_from_mods_impl(["1"], delete_folders=False)
        acf.assert_called_once_with([tmp_path], ["1"])

    def test_impl_async_library_paths_runtime_error(self) -> None:
        si = MagicMock()
        svc = self._service(si)

        async def _boom() -> list[Path]:
            raise RuntimeError("busy")

        si.get_steam_library_paths = MagicMock(return_value=_boom())
        with patch.object(svc, "_update_acf_files") as acf:
            svc._unsubscribe_from_mods_impl(["1"], delete_folders=False)
        acf.assert_called_once_with([], ["1"])

    def test_impl_library_paths_other_exception(self) -> None:
        si = MagicMock()
        svc = self._service(si)
        si.get_steam_library_paths = MagicMock(side_effect=TypeError("bad"))
        with patch.object(svc, "_update_acf_files") as acf:
            svc._unsubscribe_from_mods_impl(["1"], delete_folders=False)
        acf.assert_called_once_with([], ["1"])

    def test_impl_empty_library_paths_warns(self) -> None:
        si = MagicMock()
        svc = self._service(si)
        si.get_steam_library_paths = MagicMock(return_value=[])
        with patch.object(svc, "_update_acf_files") as acf:
            svc._unsubscribe_from_mods_impl(["1"], delete_folders=False)
        acf.assert_called_once_with([], ["1"])

    def test_update_acf_files_existing_acf(
        self, tmp_path: Path, mocker: MockerFixture
    ) -> None:
        svc = self._service()
        acf_path = tmp_path / "steamapps" / "workshop" / "appworkshop_221100.acf"
        acf_path.parent.mkdir(parents=True)
        acf_path.write_text('"AppWorkshop" {}')
        with patch.object(svc, "_update_single_acf_file") as single:
            svc._update_acf_files([tmp_path], ["1"])
        single.assert_called_once_with(acf_path, ["1"])

    def test_update_single_acf_dependent_mods_warns(
        self, tmp_path: Path, mocker: MockerFixture
    ) -> None:
        svc = self._service()
        acf_path = tmp_path / "appworkshop_221100.acf"
        acf_path.write_text('"AppWorkshop" { "WorkshopItemsInstalled" {} }')
        mocker.patch.object(
            svc, "_check_mod_dependencies", return_value=["dep1", "dep2"]
        )
        svc._update_single_acf_file(acf_path, ["1"])

    def test_delete_mod_folder_retry_then_success(
        self, tmp_path: Path, mocker: MockerFixture
    ) -> None:
        mod_path = tmp_path / "mod1"
        mod_path.mkdir()
        mocker.patch(
            "core.services.mods.acf.services.unsubscribe_service.shutil.rmtree",
            side_effect=[OSError("busy"), None],
        )
        mocker.patch("core.services.mods.acf.services.unsubscribe_service.time.sleep")
        assert ACFUnsubscribeService.delete_mod_folder_with_retry(
            mod_path, "1", max_retries=3
        )

    def test_delete_mod_folder_all_retries_fail(
        self, tmp_path: Path, mocker: MockerFixture
    ) -> None:
        mod_path = tmp_path / "mod1"
        mod_path.mkdir()
        mocker.patch(
            "core.services.mods.acf.services.unsubscribe_service.shutil.rmtree",
            side_effect=OSError("denied"),
        )
        mocker.patch("core.services.mods.acf.services.unsubscribe_service.time.sleep")
        assert not ACFUnsubscribeService.delete_mod_folder_with_retry(
            mod_path, "1", max_retries=2
        )

    def test_impl_delete_folders_called(self, tmp_path: Path) -> None:
        si = MagicMock()
        svc = self._service(si)
        si.get_steam_library_paths = MagicMock(return_value=[tmp_path])
        with (
            patch.object(svc, "_update_acf_files"),
            patch.object(svc, "_delete_mod_folders") as delete,
        ):
            svc._unsubscribe_from_mods_impl(["1"], delete_folders=True)
        delete.assert_called_once()

    def test_delete_mod_folder_zero_retries(self, tmp_path: Path) -> None:
        mod_path = tmp_path / "mod1"
        mod_path.mkdir()
        assert not ACFUnsubscribeService.delete_mod_folder_with_retry(
            mod_path, "1", max_retries=0
        )
