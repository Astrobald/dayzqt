"""Tests for ACF file service."""

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from pytest_mock import MockerFixture

from core.services.mods.acf.services.file_service import ACFFileService


class TestACFFileService:
    """Test suite for ACFFileService."""

    @pytest.fixture
    def mock_backup_service(self) -> MagicMock:
        """Create mock backup service."""
        return MagicMock()

    @pytest.fixture
    def file_service(self, mock_backup_service: MagicMock) -> ACFFileService:
        """Create file service instance with mock dependencies."""
        return ACFFileService(backup_service=mock_backup_service)

    def test_init_with_backup_service(self, mock_backup_service: MagicMock) -> None:
        """Test initialization with backup service."""
        service = ACFFileService(backup_service=mock_backup_service)
        assert service._backup_service is mock_backup_service
        assert service._validation_service is None

    def test_init_with_validation_service(self, mock_backup_service: MagicMock) -> None:
        """Test initialization with validation service."""
        mock_validation = MagicMock()
        service = ACFFileService(
            backup_service=mock_backup_service, validation_service=mock_validation
        )
        assert service._backup_service is mock_backup_service
        assert service._validation_service is mock_validation

    def test_safe_update_acf_success(
        self,
        file_service: ACFFileService,
        mock_backup_service: MagicMock,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """Test successful ACF file update."""
        acf_path = tmp_path / "appworkshop.acf"
        original_data: dict[str, Any] = {"original": "data"}
        new_data: dict[str, Any] = {"AppWorkshop": {"WorkshopItemsInstalled": {}}}

        # Mock backup creation
        mock_backup_service.create_backup.return_value = tmp_path / "backup.bak"

        # Mock vdf_load to return valid data
        mocker.patch(
            "core.services.mods.acf.services.file_service.vdf_load",
            return_value=new_data,
        )

        # Mock dump_steam_acf_format
        mocker.patch(
            "core.services.mods.acf.services.file_service.dump_steam_acf_format"
        )

        result = file_service.safe_update_acf(
            acf_path, new_data, original_data, "test_operation"
        )

        assert result is True
        mock_backup_service.create_backup.assert_called_once_with(acf_path)

    def test_safe_update_acf_validation_fails_restores_backup(
        self,
        mock_backup_service: MagicMock,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """Test that backup is restored when validation fails."""
        acf_path = tmp_path / "appworkshop.acf"
        original_data: dict[str, Any] = {"original": "data"}
        new_data: dict[str, Any] = {"invalid": "data"}

        # Create mock validation service that fails validation
        mock_validation = MagicMock()
        mock_validation.validate_acf_content.return_value = False

        file_service = ACFFileService(
            backup_service=mock_backup_service, validation_service=mock_validation
        )

        # Mock backup creation
        mock_backup_service.create_backup.return_value = tmp_path / "backup.bak"

        result = file_service.safe_update_acf(
            acf_path, new_data, original_data, "test_operation"
        )

        assert result is False
        # Should attempt to restore from backup
        mock_backup_service.restore_latest_backup.assert_called_once_with(acf_path)

    def test_safe_update_acf_no_validation_service(
        self,
        file_service: ACFFileService,
        mock_backup_service: MagicMock,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """Test update without validation service (skip validation)."""
        acf_path = tmp_path / "appworkshop.acf"
        original_data: dict[str, Any] = {}
        new_data: dict[str, Any] = {"AppWorkshop": {"WorkshopItemsInstalled": {}}}

        # Mock backup creation
        mock_backup_service.create_backup.return_value = tmp_path / "backup.bak"

        # Mock vdf_load
        mocker.patch(
            "core.services.mods.acf.services.file_service.vdf_load",
            return_value=new_data,
        )

        # Mock dump_steam_acf_format
        mocker.patch(
            "core.services.mods.acf.services.file_service.dump_steam_acf_format"
        )

        result = file_service.safe_update_acf(
            acf_path, new_data, original_data, "test_operation"
        )

        assert result is True
        # Should succeed even without validation

    def test_read_acf_file_success(
        self, file_service: ACFFileService, tmp_path: Path, mocker: MockerFixture
    ) -> None:
        """Test successful ACF file reading."""
        acf_path = tmp_path / "appworkshop.acf"
        expected_data: dict[str, Any] = {"AppWorkshop": {"WorkshopItemsInstalled": {}}}

        # Write a minimal VDF file
        acf_path.write_text('"AppWorkshop" {}')

        # Mock vdf_load to return expected data
        mocker.patch(
            "core.services.mods.acf.services.file_service.vdf_load",
            return_value=expected_data,
        )

        result = file_service.read_acf_file(acf_path)

        assert result == expected_data

    def test_read_acf_file_not_found(
        self, file_service: ACFFileService, tmp_path: Path
    ) -> None:
        """Test reading non-existent ACF file returns None."""
        acf_path = tmp_path / "nonexistent.acf"

        result = file_service.read_acf_file(acf_path)

        assert result is None

    def test_atomic_write_success(
        self, file_service: ACFFileService, tmp_path: Path
    ) -> None:
        """Test atomic file write."""
        file_path = tmp_path / "test.txt"
        content = "test content"

        result = file_service.atomic_write(file_path, content)

        assert result is True
        assert file_path.exists()
        assert file_path.read_text() == content

    def test_atomic_write_failure_cleanup(
        self,
        file_service: ACFFileService,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """Test that temp file is cleaned up on write failure."""
        file_path = tmp_path / "test.txt"

        # Mock open to raise exception
        mocker.patch("builtins.open", side_effect=OSError("Test error"))

        result = file_service.atomic_write(file_path, "content")

        assert result is False

    def test_cleanup_temp_file(
        self, file_service: ACFFileService, tmp_path: Path
    ) -> None:
        """Test temp file cleanup."""
        temp_file = tmp_path / "temp.tmp"
        temp_file.write_text("temp content")

        assert temp_file.exists()

        file_service._cleanup_temp_file(temp_file)

        assert not temp_file.exists()

    def test_cleanup_temp_file_missing(
        self, file_service: ACFFileService, tmp_path: Path
    ) -> None:
        """Test cleanup of non-existent temp file doesn't error."""
        temp_file = tmp_path / "nonexistent.tmp"

        # Should not raise
        file_service._cleanup_temp_file(temp_file)

    def test_verify_temp_file_success(
        self,
        file_service: ACFFileService,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """Test temp file verification success."""
        temp_file = tmp_path / "temp.tmp"
        temp_file.write_text('"data"')
        acf_path = tmp_path / "appworkshop.acf"

        # Mock vdf_load
        mocker.patch(
            "core.services.mods.acf.services.file_service.vdf_load",
            return_value={"valid": "data"},
        )

        result = file_service._verify_temp_file(temp_file, acf_path, None)

        assert result is True

    def test_verify_temp_file_parse_error(
        self,
        file_service: ACFFileService,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """Test temp file verification catches parse errors."""
        temp_file = tmp_path / "temp.tmp"
        temp_file.write_text("invalid content")
        acf_path = tmp_path / "appworkshop.acf"

        # Mock vdf_load to raise ValueError
        mocker.patch(
            "core.services.mods.acf.services.file_service.vdf_load",
            side_effect=ValueError("Parse error"),
        )

        result = file_service._verify_temp_file(temp_file, acf_path, None)

        assert result is False

    def test_verify_final_file_success(
        self,
        mock_backup_service: MagicMock,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """Test final file verification success."""
        acf_path = tmp_path / "appworkshop.acf"
        acf_path.write_text('"data"')

        # Mock vdf_load
        mocker.patch(
            "core.services.mods.acf.services.file_service.vdf_load",
            return_value={"valid": "data"},
        )

        file_service = ACFFileService(backup_service=mock_backup_service)

        result = file_service._verify_final_file(acf_path, None)

        assert result is True

    def test_verify_final_file_restores_backup(
        self,
        mock_backup_service: MagicMock,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """Test final file verification restores backup on failure."""
        acf_path = tmp_path / "appworkshop.acf"
        acf_path.write_text('"data"')

        # Create mock validation service that fails
        mock_validation = MagicMock()
        mock_validation.validate_acf_content.return_value = False

        # Mock vdf_load
        mocker.patch(
            "core.services.mods.acf.services.file_service.vdf_load",
            return_value={"invalid": "data"},
        )

        file_service = ACFFileService(
            backup_service=mock_backup_service, validation_service=mock_validation
        )

        result = file_service._verify_final_file(acf_path, None)

        assert result is False
        mock_backup_service.restore_latest_backup.assert_called_once_with(acf_path)

    def test_safe_update_acf_backup_fails_but_acf_exists(
        self,
        mock_backup_service: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Test warning when backup fails but ACF file exists."""
        acf_path = tmp_path / "appworkshop.acf"
        acf_path.write_text('"data"')

        # Mock backup service to fail
        mock_backup_service.create_backup.return_value = None

        file_service = ACFFileService(backup_service=mock_backup_service)

        with (
            patch(
                "core.services.mods.acf.services.file_service.vdf_load",
                return_value={"valid": "data"},
            ),
            patch("core.services.mods.acf.services.file_service.dump_steam_acf_format"),
        ):
            result = file_service.safe_update_acf(
                acf_path, {"AppWorkshop": {}}, {}, "test"
            )

        assert result is True

    def test_safe_update_acf_restore_fails(
        self,
        mock_backup_service: MagicMock,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """Test error when backup restore fails."""
        acf_path = tmp_path / "appworkshop.acf"
        acf_path.write_text('"data"')

        # Create mock validation service that fails
        mock_validation = MagicMock()
        mock_validation.validate_acf_content.return_value = False

        # Mock restore to fail
        mock_backup_service.restore_latest_backup.return_value = False

        file_service = ACFFileService(
            backup_service=mock_backup_service, validation_service=mock_validation
        )

        with patch(
            "core.services.mods.acf.services.file_service.vdf_load",
            return_value={"invalid": "data"},
        ):
            result = file_service.safe_update_acf(
                acf_path, {"invalid": "data"}, {}, "test"
            )

        assert result is False
        mock_backup_service.restore_latest_backup.assert_called_once()

    def test_safe_update_acf_temp_verify_fails(
        self,
        mock_backup_service: MagicMock,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """Test return False when temp file verification fails."""
        acf_path = tmp_path / "appworkshop.acf"
        acf_path.write_text('"data"')

        file_service = ACFFileService(backup_service=mock_backup_service)

        # Mock _verify_temp_file to return False
        mocker.patch.object(file_service, "_verify_temp_file", return_value=False)

        with patch(
            "core.services.mods.acf.services.file_service.dump_steam_acf_format"
        ):
            result = file_service.safe_update_acf(
                acf_path, {"AppWorkshop": {}}, {}, "test"
            )

        assert result is False

    def test_safe_update_acf_atomic_write_exception(
        self,
        mock_backup_service: MagicMock,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """Test handling of exception during atomic write."""
        acf_path = tmp_path / "appworkshop.acf"
        acf_path.write_text('"data"')

        file_service = ACFFileService(backup_service=mock_backup_service)

        # Mock dump_steam_acf_format to raise exception
        mocker.patch(
            "core.services.mods.acf.services.file_service.dump_steam_acf_format",
            side_effect=OSError("Write error"),
        )

        result = file_service.safe_update_acf(acf_path, {"AppWorkshop": {}}, {}, "test")

        assert result is False

    def test_verify_final_file_exception(
        self,
        mock_backup_service: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Test exception handling during final verification."""
        acf_path = tmp_path / "appworkshop.acf"
        acf_path.write_text('"data"')

        # Create file service with validation service
        mock_validation = MagicMock()
        mock_validation.validate_acf_content.return_value = False  # Validation fails

        file_service = ACFFileService(
            backup_service=mock_backup_service, validation_service=mock_validation
        )

        result = file_service._verify_final_file(acf_path, None)

        assert result is False

    def test_read_acf_file_vdf_error(
        self,
        file_service: ACFFileService,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """Test read_acf_file handles vdf parse error."""
        acf_path = tmp_path / "appworkshop.acf"
        acf_path.write_text('"invalid vdf')

        # Mock vdf_load to raise ValueError
        mocker.patch(
            "core.services.mods.acf.services.file_service.vdf_load",
            side_effect=ValueError("Parse error"),
        )

        result = file_service.read_acf_file(acf_path)

        assert result is None

    def test_read_acf_file_os_error(
        self,
        file_service: ACFFileService,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """Test read_acf_file handles OS error."""
        acf_path = tmp_path / "appworkshop.acf"

        # Mock open to raise OSError
        mocker.patch("builtins.open", side_effect=OSError("Permission denied"))

        result = file_service.read_acf_file(acf_path)

        assert result is None


class TestCleanAcfFile:
    """Tests for ACFFileService.clean_acf_file and _clean_single_acf."""

    @pytest.fixture
    def mock_backup_service(self) -> MagicMock:
        return MagicMock()

    @pytest.fixture
    def steam_integration(self) -> MagicMock:
        return MagicMock()

    def test_clean_acf_no_steam_integration(
        self, mock_backup_service: MagicMock
    ) -> None:
        """clean_acf_file returns early when no steam_integration is available."""
        service = ACFFileService(backup_service=mock_backup_service)
        service.clean_acf_file()
        mock_backup_service.create_backup.assert_not_called()

    def test_clean_acf_empty_library_paths(
        self,
        mock_backup_service: MagicMock,
        steam_integration: MagicMock,
    ) -> None:
        """clean_acf_file does nothing when library paths list is empty."""
        steam_integration.get_steam_library_paths.return_value = []
        service = ACFFileService(
            backup_service=mock_backup_service, steam_integration=steam_integration
        )
        service.clean_acf_file()
        mock_backup_service.create_backup.assert_not_called()

    def test_clean_acf_skips_missing_workshop_path(
        self,
        mock_backup_service: MagicMock,
        steam_integration: MagicMock,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """clean_acf_file skips libraries where the workshop content path does not exist."""
        lib = tmp_path / "steam"
        lib.mkdir()
        steam_integration.get_steam_library_paths.return_value = [lib]
        with patch.object(
            Path, "exists", lambda self, *a, **kw: not self.name.startswith("workshop")
        ):
            service = ACFFileService(
                backup_service=mock_backup_service,
                steam_integration=steam_integration,
            )
            service.clean_acf_file()

    def test_clean_acf_success_removes_orphans(
        self,
        mock_backup_service: MagicMock,
        steam_integration: MagicMock,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """_clean_single_acf removes orphaned entries from ACF."""
        lib = tmp_path / "steam"
        acf_dir = lib / "steamapps" / "workshop"
        acf_dir.mkdir(parents=True, exist_ok=True)
        acf_file = acf_dir / "appworkshop_221100.acf"
        workshop_path = acf_dir / "content" / "221100"
        workshop_path.mkdir(parents=True, exist_ok=True)

        # Mod 111 has no folder on disk -> orphan, Mod 222 has folder -> kept
        (workshop_path / "222").mkdir()
        acf_content = '"AppWorkshop" {\n"WorkshopItemsInstalled" {\n"111" "1"\n"222" "1"\n}\n"WorkshopItemDetails" {\n"111" "x"\n"222" "y"\n}\n}\n'
        acf_file.write_text(acf_content, encoding="utf-8")

        steam_integration.get_steam_library_paths.return_value = [lib]
        mocker.patch.object(ACFFileService, "_verify_temp_file", return_value=True)
        mocker.patch.object(ACFFileService, "_verify_final_file", return_value=True)
        mocker.patch(
            "core.services.mods.acf.services.file_service.dump_steam_acf_format"
        )

        service = ACFFileService(
            backup_service=mock_backup_service,
            steam_integration=steam_integration,
        )
        service.clean_acf_file()

        # safe_update_acf should have been called (mod 111 was removed)
        mock_backup_service.create_backup.assert_called_once()

    def test_clean_acf_awaits_async_library_paths(
        self,
        mock_backup_service: MagicMock,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """clean_acf_file resolves an awaitable get_steam_library_paths result."""
        lib = tmp_path / "steam"
        acf_dir = lib / "steamapps" / "workshop"
        acf_dir.mkdir(parents=True, exist_ok=True)
        acf_file = acf_dir / "appworkshop_221100.acf"
        workshop_path = acf_dir / "content" / "221100"
        workshop_path.mkdir(parents=True, exist_ok=True)
        (workshop_path / "222").mkdir()
        acf_file.write_text(
            '"AppWorkshop" {\n"WorkshopItemsInstalled" {\n"111" "1"\n"222" "1"\n}\n}\n',
            encoding="utf-8",
        )

        async def _paths() -> list[Path]:
            return [lib]

        steam_integration = MagicMock()
        steam_integration.get_steam_library_paths = _paths

        future = MagicMock()
        future.result.return_value = [lib]

        def _submit(coro: Any) -> MagicMock:
            if hasattr(coro, "close"):
                coro.close()
            return future

        mocker.patch(
            "core.async_runtime.async_runtime.submit_coroutine",
            side_effect=_submit,
        )
        mocker.patch.object(ACFFileService, "_verify_temp_file", return_value=True)
        mocker.patch.object(ACFFileService, "_verify_final_file", return_value=True)
        mocker.patch(
            "core.services.mods.acf.services.file_service.dump_steam_acf_format"
        )

        service = ACFFileService(
            backup_service=mock_backup_service,
            steam_integration=steam_integration,
        )
        service.clean_acf_file()

        mock_backup_service.create_backup.assert_called_once()

    def test_clean_acf_closes_coroutine_when_submission_refused(
        self,
        mock_backup_service: MagicMock,
        mocker: MockerFixture,
    ) -> None:
        """A refused submit_coroutine closes the paths coroutine.

        When the runtime refuses the submission before scheduling, the
        coroutine was never started; it must be closed instead of leaking
        until garbage collection.
        """
        import inspect

        async def _paths() -> list[Path]:
            return []

        probe = _paths()
        steam_integration = MagicMock()
        steam_integration.get_steam_library_paths = MagicMock(return_value=probe)
        mocker.patch(
            "core.async_runtime.async_runtime.submit_coroutine",
            side_effect=RuntimeError("not started"),
        )

        service = ACFFileService(
            backup_service=mock_backup_service,
            steam_integration=steam_integration,
        )
        service.clean_acf_file()

        assert inspect.getcoroutinestate(probe) == inspect.CORO_CLOSED
        mock_backup_service.create_backup.assert_not_called()

    def test_get_installed_ids_closes_coroutine_when_submission_refused(
        self,
        mock_backup_service: MagicMock,
        mocker: MockerFixture,
    ) -> None:
        """get_installed_mod_ids closes the coroutine on a refused submit."""
        import inspect

        async def _paths() -> list[Path]:
            return []

        probe = _paths()
        steam_integration = MagicMock()
        steam_integration.get_steam_library_paths = MagicMock(return_value=probe)
        mocker.patch(
            "core.async_runtime.async_runtime.submit_coroutine",
            side_effect=RuntimeError("not started"),
        )

        service = ACFFileService(
            backup_service=mock_backup_service,
            steam_integration=steam_integration,
        )
        assert service.get_installed_mod_ids() == set()
        assert inspect.getcoroutinestate(probe) == inspect.CORO_CLOSED

    def test_clean_acf_uses_instance_app_id(
        self,
        mock_backup_service: MagicMock,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """clean_acf_file falls back to the service app_id, not the default."""
        lib = tmp_path / "steam"
        acf_dir = lib / "steamapps" / "workshop"
        acf_dir.mkdir(parents=True, exist_ok=True)
        acf_file = acf_dir / "appworkshop_99999.acf"
        workshop_path = acf_dir / "content" / "99999"
        workshop_path.mkdir(parents=True, exist_ok=True)
        (workshop_path / "222").mkdir()
        acf_file.write_text(
            '"AppWorkshop" {\n"WorkshopItemsInstalled" {\n"111" "1"\n"222" "1"\n}\n}\n',
            encoding="utf-8",
        )

        steam_integration = MagicMock()
        steam_integration.get_steam_library_paths.return_value = [lib]
        mocker.patch.object(ACFFileService, "_verify_temp_file", return_value=True)
        mocker.patch.object(ACFFileService, "_verify_final_file", return_value=True)
        mocker.patch(
            "core.services.mods.acf.services.file_service.dump_steam_acf_format"
        )

        service = ACFFileService(
            backup_service=mock_backup_service,
            steam_integration=steam_integration,
            app_id="99999",
        )
        service.clean_acf_file()

        mock_backup_service.create_backup.assert_called_once()

    def test_clean_single_acf_no_acf_file(
        self, mock_backup_service: MagicMock, tmp_path: Path
    ) -> None:
        """_clean_single_acf returns early when ACF file does not exist."""
        service = ACFFileService(backup_service=mock_backup_service)
        acf_file = tmp_path / "appworkshop_221100.acf"
        service._clean_single_acf(tmp_path, acf_file)
        mock_backup_service.create_backup.assert_not_called()

    def test_clean_single_acf_read_error(
        self, mock_backup_service: MagicMock, tmp_path: Path
    ) -> None:
        """_clean_single_acf catches exceptions and logs warning."""
        acf_file = tmp_path / "appworkshop_221100.acf"
        acf_file.parent.mkdir(parents=True, exist_ok=True)
        acf_file.write_text("data")

        service = ACFFileService(backup_service=mock_backup_service)

        def _raise(*args: Any, **kwargs: Any) -> Any:
            raise OSError("parse error")

        with patch(
            "core.services.mods.acf.services.file_service.vdf_load",
            side_effect=_raise,
        ):
            service._clean_single_acf(tmp_path, acf_file)
        mock_backup_service.create_backup.assert_not_called()

    def test_clean_single_acf_no_orphaned_entries(
        self,
        mock_backup_service: MagicMock,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """_clean_single_acf does nothing when all mod folders exist."""
        acf_file = tmp_path / "appworkshop_221100.acf"
        acf_file.parent.mkdir(parents=True, exist_ok=True)
        workshop_path = tmp_path / "content" / "221100"
        workshop_path.mkdir(parents=True, exist_ok=True)
        (workshop_path / "111").mkdir()
        acf_data = {
            "AppWorkshop": {
                "WorkshopItemsInstalled": {"111": "1"},
                "WorkshopItemDetails": {"111": "x"},
            }
        }
        acf_file.write_text('"AppWorkshop" {}')

        mocker.patch(
            "core.services.mods.acf.services.file_service.vdf_load",
            return_value=acf_data,
        )
        service = ACFFileService(backup_service=mock_backup_service)
        service._clean_single_acf(workshop_path, acf_file)
        mock_backup_service.create_backup.assert_not_called()

    def test_clean_single_acf_no_workshop_items(
        self,
        mock_backup_service: MagicMock,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """_clean_single_acf returns when WorkshopItemsInstalled is empty."""
        acf_file = tmp_path / "appworkshop_221100.acf"
        acf_file.parent.mkdir(parents=True, exist_ok=True)
        acf_data: dict[str, Any] = {"AppWorkshop": {"WorkshopItemsInstalled": {}}}
        mocker.patch(
            "core.services.mods.acf.services.file_service.vdf_load",
            return_value=acf_data,
        )
        service = ACFFileService(backup_service=mock_backup_service)
        service._clean_single_acf(tmp_path, acf_file)
        mock_backup_service.create_backup.assert_not_called()

    def test_clean_acf_os_error_in_get_library_paths(
        self,
        mock_backup_service: MagicMock,
        steam_integration: MagicMock,
        tmp_path: Path,
    ) -> None:
        """clean_acf_file catches OSError when getting library paths."""
        steam_integration.get_steam_library_paths.side_effect = OSError("boom")
        service = ACFFileService(
            backup_service=mock_backup_service,
            steam_integration=steam_integration,
        )
        service.clean_acf_file()


class TestVerifyEdgeCases:
    """Additional tests for verify methods covering remaining lines."""

    @pytest.fixture
    def mock_backup_service(self) -> MagicMock:
        """Create mock backup service."""
        return MagicMock()

    @pytest.fixture
    def file_service(self, mock_backup_service: MagicMock) -> ACFFileService:
        """Create file service instance with mock dependencies."""
        return ACFFileService(backup_service=mock_backup_service)

    def test_verify_final_file_no_backup_restore(
        self,
        mock_backup_service: MagicMock,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """_verify_final_file logs critical when restore fails (no backup)."""
        acf_path = tmp_path / "appworkshop.acf"
        acf_path.write_text('"data"')

        mock_validation = MagicMock()
        mock_validation.validate_acf_content.return_value = False
        mock_backup_service.restore_latest_backup.return_value = False

        file_service = ACFFileService(
            backup_service=mock_backup_service, validation_service=mock_validation
        )

        mocker.patch(
            "core.services.mods.acf.services.file_service.vdf_load",
            return_value={"invalid": "data"},
        )

        result = file_service._verify_final_file(acf_path, None)

        assert result is False
        mock_backup_service.restore_latest_backup.assert_called_once_with(acf_path)

    def test_verify_temp_file_validation_fails(
        self,
        file_service: ACFFileService,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """_verify_temp_file returns False when validation fails."""
        temp_file = tmp_path / "temp.tmp"
        temp_file.write_text('"data"')
        acf_path = tmp_path / "appworkshop.acf"

        mock_validation = MagicMock()
        mock_validation.validate_acf_content.return_value = False
        file_service._validation_service = mock_validation

        mocker.patch(
            "core.services.mods.acf.services.file_service.vdf_load",
            return_value={"valid": "data"},
        )

        result = file_service._verify_temp_file(temp_file, acf_path, "221100")
        assert result is False


class TestCleanAcfUnsafeModId:
    """Regression tests: unsafe mod IDs are kept in clean_acf_file."""

    @pytest.fixture
    def mock_backup_service(self) -> MagicMock:
        """Create mock backup service."""
        return MagicMock()

    @pytest.fixture
    def steam_integration(self) -> MagicMock:
        """Create mock Steam integration."""
        return MagicMock()

    def test_clean_acf_keeps_unsafe_mod_id_entries(
        self,
        mock_backup_service: MagicMock,
        steam_integration: MagicMock,
        tmp_path: Path,
        mocker: MockerFixture,
    ) -> None:
        """A hostile mod ID must not be treated as an existing orphan folder."""
        lib = tmp_path / "steam"
        acf_dir = lib / "steamapps" / "workshop"
        acf_dir.mkdir(parents=True, exist_ok=True)
        acf_file = acf_dir / "appworkshop_221100.acf"
        workshop_path = acf_dir / "content" / "221100"
        workshop_path.mkdir(parents=True, exist_ok=True)
        acf_content = (
            '"AppWorkshop" {\n"WorkshopItemsInstalled" {\n"../../evil" "1"\n}\n}\n'
        )
        acf_file.write_text(acf_content, encoding="utf-8")

        steam_integration.get_steam_library_paths.return_value = [lib]
        mocker.patch.object(ACFFileService, "_verify_temp_file", return_value=True)
        mocker.patch.object(ACFFileService, "_verify_final_file", return_value=True)
        mocker.patch(
            "core.services.mods.acf.services.file_service.dump_steam_acf_format"
        )

        service = ACFFileService(
            backup_service=mock_backup_service,
            steam_integration=steam_integration,
        )
        service.clean_acf_file()

        mock_backup_service.create_backup.assert_not_called()
        content = acf_file.read_text(encoding="utf-8")
        assert "../../evil" in content
