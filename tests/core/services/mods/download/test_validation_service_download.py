"""
Tests unitaires pour ValidationService.

Teste la validation d'intégrité (SHA-256, taille), la validation de structure,
et le nettoyage des dossiers temporaires.
"""

import asyncio
import hashlib
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from core.services.mods.download.validation_service import ValidationService
from core.utils.cancellation import CancellationToken


class TestValidationServiceIntegrity:
    """Tests pour la validation d'intégrité."""

    @pytest.fixture
    def validator(self) -> ValidationService:
        """Create a validator instance."""
        return ValidationService(
            app_id=221100, size_tolerance=0.05, hash_chunk_size=65536
        )

    @pytest.fixture
    def temp_dir(self) -> Any:
        """Create a temporary directory for test files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    def test_validate_integrity_async_with_missing_path(
        self, validator: ValidationService
    ) -> None:
        """Test validation fails when mod path does not exist."""
        result = asyncio.run(
            validator.validate_integrity_async(Path("/nonexistent/path"), 1000, None)
        )
        assert result[0] is False
        assert "does not exist" in result[1]

    def test_validate_integrity_async_with_empty_directory(
        self, validator: ValidationService, temp_dir: Path
    ) -> None:
        """Test validation fails on empty directory."""
        result = asyncio.run(validator.validate_integrity_async(temp_dir, 1000, None))
        assert result[0] is False
        # Empty dir: total_size = 0, expected 1000 => incomplete

    def test_validate_integrity_async_with_valid_mod(
        self, validator: ValidationService, temp_dir: Path
    ) -> None:
        """Test validation succeeds on valid mod with correct size."""
        # Create a small file
        test_file = temp_dir / "test.pbo"
        test_file.write_bytes(b"a" * 1000)

        result = asyncio.run(validator.validate_integrity_async(temp_dir, 1000, None))
        is_valid, msg, sha256 = result
        assert is_valid is True
        assert "1000 bytes" in msg
        assert sha256 is not None
        assert len(sha256) == 64  # SHA-256 hex length

    def test_validate_integrity_async_size_too_small(
        self, validator: ValidationService, temp_dir: Path
    ) -> None:
        """Test validation fails when downloaded size is below tolerance."""
        test_file = temp_dir / "test.pbo"
        test_file.write_bytes(
            b"a" * 900
        )  # 900 vs 1000 expected (10% < 5% tolerance? 900/1000=0.9 < 0.95)

        result = asyncio.run(validator.validate_integrity_async(temp_dir, 1000, None))
        is_valid, msg, _ = result
        assert is_valid is False
        assert "incomplete" in msg.lower() or "expected" in msg.lower()

    def test_validate_integrity_async_cancellation(
        self, validator: ValidationService, temp_dir: Path
    ) -> None:
        """Test validation respects cancellation token."""
        test_file = temp_dir / "test.pbo"
        test_file.write_bytes(b"a" * 1000)

        cancel_token = CancellationToken()
        cancel_token.cancel()

        result = asyncio.run(
            validator.validate_integrity_async(temp_dir, 1000, cancel_token)
        )
        is_valid, msg, _ = result
        assert is_valid is False
        assert "Cancelled" in msg

    def test_validate_integrity_async_permission_denied(
        self, validator: ValidationService, temp_dir: Path
    ) -> None:
        """Test validation handles permission errors gracefully."""
        test_file = temp_dir / "test.pbo"
        test_file.write_bytes(b"a" * 1000)

        with patch("builtins.open", side_effect=PermissionError("Permission denied")):
            result = asyncio.run(
                validator.validate_integrity_async(temp_dir, 1000, None)
            )
        is_valid, msg, _ = result
        assert is_valid is False
        assert "Permission" in msg

    def test_validate_integrity_async_disk_full(
        self, validator: ValidationService, temp_dir: Path
    ) -> None:
        """Test validation handles disk full errors."""
        test_file = temp_dir / "test.pbo"
        test_file.write_bytes(b"a" * 1000)

        with patch("pathlib.Path.glob", side_effect=OSError("No space left on device")):
            result = asyncio.run(
                validator.validate_integrity_async(temp_dir, 1000, None)
            )
        is_valid, msg, _ = result
        assert is_valid is False
        assert "Disk full" in msg


class TestValidationServiceStructure:
    """Tests pour la validation de structure."""

    @pytest.fixture
    def validator(self) -> ValidationService:
        return ValidationService()

    def test_validate_structure_valid_mod_with_addons(self, tmp_path: Path) -> None:
        """Test structure validation passes with addons directory containing .pbo files."""
        mod_dir = tmp_path / "mod"
        mod_dir.mkdir()
        addons_dir = mod_dir / "addons"
        addons_dir.mkdir()
        (addons_dir / "test.pbo").write_bytes(b"data")

        validator = ValidationService()
        is_valid, issues = validator.validate_structure(mod_dir)

        assert is_valid is True
        assert len(issues) == 0

    def test_validate_structure_missing_addons(self, tmp_path: Path) -> None:
        """Test validation fails when no addons directory with .pbo files."""
        mod_dir = tmp_path / "mod"
        mod_dir.mkdir()
        (mod_dir / "config.cpp").write_text("something")

        validator = ValidationService()
        is_valid, issues = validator.validate_structure(mod_dir)

        assert is_valid is False
        assert any("addons" in issue.lower() for issue in issues)

    def test_validate_structure_suspicious_files(self, tmp_path: Path) -> None:
        """Test validation detects suspicious executable files."""
        mod_dir = tmp_path / "mod"
        mod_dir.mkdir()
        (mod_dir / "malware.exe").write_bytes(b"exe data")
        (mod_dir / "addons").mkdir()
        (mod_dir / "addons" / "ok.pbo").write_bytes(b"data")

        validator = ValidationService()
        is_valid, issues = validator.validate_structure(mod_dir)

        assert is_valid is False
        assert any(".exe" in issue for issue in issues)

    def test_validate_structure_empty_directory(self, tmp_path: Path) -> None:
        """Test validation fails on empty directory."""
        mod_dir = tmp_path / "mod"
        mod_dir.mkdir()

        validator = ValidationService()
        is_valid, issues = validator.validate_structure(mod_dir)

        assert is_valid is False
        assert any("empty" in issue.lower() for issue in issues)

    def test_validate_structure_nonexistent_path(
        self, validator: ValidationService
    ) -> None:
        """Test validation fails on non-existent path."""
        is_valid, issues = validator.validate_structure(Path("/nonexistent"))
        assert is_valid is False
        assert any("does not exist" in issue for issue in issues)


class TestValidationServiceCleanup:
    """Tests pour le nettoyage des dossiers temporaires."""

    def test_cleanup_temporary_folders_success(self, tmp_path: Path) -> None:
        """Test cleanup removes Steam temp folders successfully."""
        # Create Steam temp folder structure
        lib_path = tmp_path / "steam"
        downloads = (
            lib_path / "steamapps" / "workshop" / "downloads" / "221100" / "12345"
        )
        downloads.mkdir(parents=True)
        (downloads / "file.pbo").write_bytes(b"data")

        ValidationService.cleanup_temporary_folders("12345", [lib_path], 221100)

        assert not downloads.exists()

    def test_cleanup_temporary_folders_with_retry(self, tmp_path: Path) -> None:
        """Test cleanup retries on transient errors."""
        lib_path = tmp_path / "steam"
        downloads = (
            lib_path / "steamapps" / "workshop" / "downloads" / "221100" / "12345"
        )
        downloads.mkdir(parents=True)
        (downloads / "file.pbo").write_bytes(b"data")

        call_count = 0
        original_rmtree = shutil.rmtree

        def mock_rmtree(path: str, *args: Any, **kwargs: Any) -> None:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise OSError("Permission denied")
            return original_rmtree(path, *args, **kwargs)

        with patch.object(shutil, "rmtree", side_effect=mock_rmtree):
            ValidationService.cleanup_temporary_folders("12345", [lib_path], 221100)

        assert call_count >= 2  # At least one retry
        assert not downloads.exists()

    def test_cleanup_temporary_folders_rejects_unsafe_mod_id(
        self, tmp_path: Path
    ) -> None:
        """Test cleanup refuses mod IDs that could escape the library root."""
        lib_path = tmp_path / "steam"
        victim = tmp_path / "victim"
        victim.mkdir()
        (victim / "keep.txt").write_text("data", encoding="utf-8")

        # "../../../../../victim" would resolve to tmp_path/victim, outside
        # every workshop directory, if the ID were interpolated unchecked.
        for unsafe_id in ("../../../../../victim", "..\\victim", "abc", ""):
            ValidationService.cleanup_temporary_folders(unsafe_id, [lib_path], 221100)

        assert (victim / "keep.txt").exists()

    def test_cleanup_temporary_folders_handles_missing_folders(
        self, tmp_path: Path
    ) -> None:
        """Test cleanup handles missing folders gracefully."""
        lib_path = tmp_path / "steam"
        # No folder exists
        ValidationService.cleanup_temporary_folders("99999", [lib_path], 221100)
        # Should not raise

    def test_cleanup_temporary_folders_force_cleanup_failure(
        self, tmp_path: Path
    ) -> None:
        """Test cleanup handles force cleanup exceptions after max retries."""
        lib_path = tmp_path / "steam"
        downloads = (
            lib_path / "steamapps" / "workshop" / "downloads" / "221100" / "12345"
        )
        downloads.mkdir(parents=True)
        (downloads / "file.pbo").write_bytes(b"data")

        with (
            patch.object(shutil, "rmtree", side_effect=OSError("Cannot delete")),
            (
                patch.object(
                    shutil,
                    "rmtree",
                    side_effect=[
                        OSError("first attempt"),
                        OSError("second attempt"),
                        OSError("third attempt"),
                    ],
                    create=True,
                )
                if False
                else patch.object(shutil, "rmtree", side_effect=OSError("always fails"))
            ),
        ):
            ValidationService.cleanup_temporary_folders("12345", [lib_path], 221100)
        # Should not raise even with all retries failing


class TestGetDownloadProgressFromTempFolders:
    """Tests for ValidationService.get_download_progress_from_temp_folders()."""

    def test_returns_none_for_zero_expected_size(self) -> None:
        result = ValidationService.get_download_progress_from_temp_folders(
            "12345", [], 0, 221100
        )
        assert result is None

    def test_returns_none_for_negative_expected_size(self) -> None:
        result = ValidationService.get_download_progress_from_temp_folders(
            "12345", [Path("/tmp")], -1, 221100
        )
        assert result is None

    def test_returns_none_when_no_temp_folders_exist(self, tmp_path: Path) -> None:
        lib_path = tmp_path / "steam"
        lib_path.mkdir()
        result = ValidationService.get_download_progress_from_temp_folders(
            "12345", [lib_path], 1000, 221100
        )
        assert result is None

    def test_returns_progress_when_temp_folder_exists(self, tmp_path: Path) -> None:
        lib_path = tmp_path / "steam"
        downloads = (
            lib_path / "steamapps" / "workshop" / "downloads" / "221100" / "12345"
        )
        downloads.mkdir(parents=True)
        (downloads / "data.pbo").write_bytes(b"x" * 500)

        result = ValidationService.get_download_progress_from_temp_folders(
            "12345", [lib_path], 1000, 221100
        )
        assert result is not None
        current_size, expected_size, progress = result
        assert current_size == 500
        assert expected_size == 1000
        assert 49 <= progress <= 51  # 50% progress

    def test_returns_max_100_percent_progress(self, tmp_path: Path) -> None:
        """When temp folder size exceeds expected, progress is capped at 100."""
        lib_path = tmp_path / "steam"
        downloads = (
            lib_path / "steamapps" / "workshop" / "downloads" / "221100" / "12345"
        )
        downloads.mkdir(parents=True)
        (downloads / "data.pbo").write_bytes(b"x" * 2000)  # More than expected

        result = ValidationService.get_download_progress_from_temp_folders(
            "12345", [lib_path], 1000, 221100
        )
        assert result is not None
        _, _, progress = result
        assert progress == 100

    def test_all_temp_paths_fail_logs_warning(self, tmp_path: Path) -> None:
        """When all temp folder checks raise OSError, warning is logged."""
        lib_path = tmp_path / "steam"
        lib_path.mkdir()

        with (
            patch("pathlib.Path.exists", return_value=True),
            patch("pathlib.Path.rglob", side_effect=OSError("Disk read error")),
        ):
            result = ValidationService.get_download_progress_from_temp_folders(
                "12345", [lib_path], 1000, 221100
            )

        assert result is None

    def test_progress_from_content_temp_path(self, tmp_path: Path) -> None:
        """Test progress detection from steamapps/workshop/content temp path."""
        lib_path = tmp_path / "steam"
        temp_path = (
            lib_path / "steamapps" / "workshop" / "content" / "221100" / "temp_12345"
        )
        temp_path.mkdir(parents=True)
        (temp_path / "data.pbo").write_bytes(b"x" * 300)

        result = ValidationService.get_download_progress_from_temp_folders(
            "12345", [lib_path], 500, 221100
        )
        assert result is not None
        current_size, expected_size, progress = result
        assert current_size == 300
        assert expected_size == 500
        assert 59 <= progress <= 61  # ~60%

    def test_progress_from_downloading_path(self, tmp_path: Path) -> None:
        """Test progress detection from steamapps/downloading temp path."""
        lib_path = tmp_path / "steam"
        temp_path = lib_path / "steamapps" / "downloading" / "12345"
        temp_path.mkdir(parents=True)
        (temp_path / "data.pbo").write_bytes(b"x" * 750)

        result = ValidationService.get_download_progress_from_temp_folders(
            "12345", [lib_path], 1000, 221100
        )
        assert result is not None
        current_size, _, progress = result
        assert current_size == 750
        assert 74 <= progress <= 76

    def test_reports_activity_when_expected_size_unknown(self, tmp_path: Path) -> None:
        """A mod without a known size still reports temp folder activity."""
        lib_path = tmp_path / "steam"
        downloads = (
            lib_path / "steamapps" / "workshop" / "downloads" / "221100" / "12345"
        )
        downloads.mkdir(parents=True)
        (downloads / "data.pbo").write_bytes(b"x" * 500)

        result = ValidationService.get_download_progress_from_temp_folders(
            "12345", [lib_path], 0, 221100
        )
        assert result is not None
        current_size, expected_size, progress = result
        assert current_size == 500
        assert expected_size == 0
        assert progress == 0

    def test_detects_patch_file_progress(self, tmp_path: Path) -> None:
        """Steam stages depot chunks in state_*_{mod_id}.patch files."""
        lib_path = tmp_path / "steam"
        downloads = lib_path / "steamapps" / "workshop" / "downloads"
        downloads.mkdir(parents=True)
        (downloads / "state_221100_221100_12345.patch").write_bytes(b"x" * 400)
        # A patch file for another mod must not be counted.
        (downloads / "state_221100_221100_99999.patch").write_bytes(b"x" * 900)

        result = ValidationService.get_download_progress_from_temp_folders(
            "12345", [lib_path], 1000, 221100
        )
        assert result is not None
        current_size, _, progress = result
        assert current_size == 400
        assert 39 <= progress <= 41

    def test_ignores_stale_patch_file(self, tmp_path: Path) -> None:
        """Patch files older than the max age are not download activity."""
        lib_path = tmp_path / "steam"
        downloads = lib_path / "steamapps" / "workshop" / "downloads"
        downloads.mkdir(parents=True)
        patch_file = downloads / "state_221100_221100_12345.patch"
        patch_file.write_bytes(b"x" * 400)
        old_time = time.time() - ValidationService._TEMP_PROBE_MAX_AGE_SECONDS - 10
        os.utime(patch_file, (old_time, old_time))

        result = ValidationService.get_download_progress_from_temp_folders(
            "12345", [lib_path], 1000, 221100
        )
        assert result is None

    def test_detects_app_staging_fallback(self, tmp_path: Path) -> None:
        """Fresh files in downloads/{app_id} count when no per-mod path exists."""
        lib_path = tmp_path / "steam"
        staging = (
            lib_path / "steamapps" / "workshop" / "downloads" / "221100" / "layout_x"
        )
        staging.mkdir(parents=True)
        (staging / "data.pbo").write_bytes(b"x" * 300)

        result = ValidationService.get_download_progress_from_temp_folders(
            "12345", [lib_path], 600, 221100
        )
        assert result is not None
        current_size, _, progress = result
        assert current_size == 300
        assert 49 <= progress <= 51

    def test_ignores_stale_staging_files(self, tmp_path: Path) -> None:
        """Stale leftovers in the staging folder are not download activity."""
        lib_path = tmp_path / "steam"
        staging = (
            lib_path / "steamapps" / "workshop" / "downloads" / "221100" / "layout_x"
        )
        staging.mkdir(parents=True)
        data_file = staging / "data.pbo"
        data_file.write_bytes(b"x" * 300)
        old_time = time.time() - ValidationService._TEMP_PROBE_MAX_AGE_SECONDS - 10
        os.utime(data_file, (old_time, old_time))

        result = ValidationService.get_download_progress_from_temp_folders(
            "12345", [lib_path], 600, 221100
        )
        assert result is None


class TestValidateIntegrityEdgeCases:
    """Additional edge case tests for validate_integrity_async."""

    @pytest.fixture
    def validator(self) -> ValidationService:
        return ValidationService(size_tolerance=0.05)

    def test_size_too_large(self, validator: ValidationService, tmp_path: Path) -> None:
        """Test validation fails when size exceeds max tolerance."""
        (tmp_path / "large.bin").write_bytes(b"x" * 1200)

        result = asyncio.run(validator.validate_integrity_async(tmp_path, 1000))
        is_valid, msg, _ = result
        assert is_valid is False
        assert "Size mismatch" in msg

    def test_value_error_handling(
        self, validator: ValidationService, tmp_path: Path
    ) -> None:
        """Test ValueError handling during validation."""
        (tmp_path / "test.pbo").write_bytes(b"a" * 100)

        with patch.object(hashlib, "sha256", side_effect=ValueError("Corrupt hash")):
            result = asyncio.run(validator.validate_integrity_async(tmp_path, 100))
        is_valid, msg, _ = result
        assert is_valid is False
        assert "Data corruption" in msg

    def test_yields_control_every_10_files(
        self, validator: ValidationService, tmp_path: Path
    ) -> None:
        """Test that asyncio.sleep(0) is called when file_count reaches 10."""
        for i in range(10):
            (tmp_path / f"file_{i}.pbo").write_bytes(b"x" * 100)

        sleep_called = False

        original_sleep = asyncio.sleep

        async def tracking_sleep(delay: float = 0) -> None:
            nonlocal sleep_called
            sleep_called = True
            await original_sleep(delay)

        with patch("asyncio.sleep", tracking_sleep):
            result = asyncio.run(validator.validate_integrity_async(tmp_path, 1000))
        assert sleep_called
        assert result[0] is True

    def test_structure_validation_os_error(self, validator: ValidationService) -> None:
        """Test structure validation handles OSError gracefully."""
        nonexistent = Path("/nonexistent/path/12345")
        is_valid, issues = validator.validate_structure(nonexistent)
        assert is_valid is False
        assert len(issues) > 0

    def test_structure_validation_os_error_during_glob(
        self, validator: ValidationService, tmp_path: Path
    ) -> None:
        """Test structure validation catches OSError during glob."""
        mod_dir = tmp_path / "mod"
        mod_dir.mkdir()
        (mod_dir / "addons").mkdir()
        (mod_dir / "addons" / "test.pbo").write_bytes(b"data")

        with patch.object(Path, "glob", side_effect=OSError("Read error")):
            is_valid, issues = validator.validate_structure(mod_dir)
        assert is_valid is False
        assert any("error" in issue.lower() for issue in issues)


if __name__ == "__main__":
    pytest.main([__file__, "-xvs"])
