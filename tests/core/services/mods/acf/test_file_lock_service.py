"""Tests for ACF file lock service."""

import threading
import time
from collections.abc import Generator
from pathlib import Path
from unittest.mock import patch

import pytest

from core.services.mods.acf.services.file_lock_service import ACFFileLockService


class TestACFFileLockService:
    """Test suite for ACFFileLockService."""

    @pytest.fixture(autouse=True)
    def reset_service(self) -> Generator[None, None, None]:
        """Reset service state before each test."""
        ACFFileLockService.reset_all()
        yield
        ACFFileLockService.reset_all()

    def test_get_file_lock_creates_new_lock(self, tmp_path: Path) -> None:
        """Test that get_file_lock creates a new lock."""
        file_path = tmp_path / "test.acf"

        lock = ACFFileLockService.get_file_lock(file_path)

        assert isinstance(lock, type(threading.Lock()))
        assert ACFFileLockService.get_locks_count() == 1

    def test_get_file_lock_returns_existing_lock(self, tmp_path: Path) -> None:
        """Test that get_file_lock returns existing lock for same file."""
        file_path = tmp_path / "test.acf"

        lock1 = ACFFileLockService.get_file_lock(file_path)
        lock2 = ACFFileLockService.get_file_lock(file_path)

        assert lock1 is lock2
        assert ACFFileLockService.get_locks_count() == 1

    def test_get_file_lock_different_files(self, tmp_path: Path) -> None:
        """Test that different files get different locks."""
        file_path1 = tmp_path / "test1.acf"
        file_path2 = tmp_path / "test2.acf"

        lock1 = ACFFileLockService.get_file_lock(file_path1)
        lock2 = ACFFileLockService.get_file_lock(file_path2)

        assert lock1 is not lock2
        assert ACFFileLockService.get_locks_count() == 2

    def test_read_acf_with_external_change_detection_success(
        self, tmp_path: Path
    ) -> None:
        """Test successful ACF reading."""
        acf_path = tmp_path / "appworkshop.acf"
        acf_path.write_text('"AppWorkshop" {}')

        with patch(
            "core.services.mods.acf.services.file_lock_service.vdf_load",
            return_value={"AppWorkshop": {}},
        ):
            result = ACFFileLockService.read_acf_with_external_change_detection(
                acf_path
            )

        assert result == {"AppWorkshop": {}}
        # Should store mtime
        assert ACFFileLockService.get_stored_mtime(acf_path) is not None

    def test_read_acf_detects_external_modification(self, tmp_path: Path) -> None:
        """Test detection of external modification."""
        acf_path = tmp_path / "appworkshop.acf"
        acf_path.write_text('"AppWorkshop" {}')

        # First read - stores mtime
        with patch(
            "core.services.mods.acf.services.file_lock_service.vdf_load",
            return_value={"AppWorkshop": {}},
        ):
            ACFFileLockService.read_acf_with_external_change_detection(acf_path)

        # Simulate external modification by updating mtime
        time.sleep(0.01)  # Small delay to ensure different mtime
        acf_path.touch()

        # Second read - should detect modification
        with patch(
            "core.services.mods.acf.services.file_lock_service.vdf_load",
            return_value={"AppWorkshop": {}},
        ):
            result = ACFFileLockService.read_acf_with_external_change_detection(
                acf_path
            )

        assert result is not None  # Still reads successfully
        assert ACFFileLockService.is_externally_modified(acf_path) is False  # Updated

    def test_read_acf_file_not_found(self, tmp_path: Path) -> None:
        """Test reading non-existent file."""
        acf_path = tmp_path / "nonexistent.acf"

        result = ACFFileLockService.read_acf_with_external_change_detection(acf_path)

        assert result is None

    def test_update_stored_mtime_success(self, tmp_path: Path) -> None:
        """Test successful mtime update."""
        acf_path = tmp_path / "appworkshop.acf"
        acf_path.write_text('"test"')

        result = ACFFileLockService.update_stored_mtime(acf_path)

        assert result is True
        assert ACFFileLockService.get_stored_mtime(acf_path) is not None

    def test_update_stored_mtime_failure(self, tmp_path: Path) -> None:
        """Test mtime update for non-existent file."""
        acf_path = tmp_path / "nonexistent.acf"

        result = ACFFileLockService.update_stored_mtime(acf_path)

        assert result is False

    def test_is_externally_modified_true(self, tmp_path: Path) -> None:
        """Test detecting external modification."""
        acf_path = tmp_path / "appworkshop.acf"
        acf_path.write_text('"test"')

        # Store initial mtime
        ACFFileLockService.update_stored_mtime(acf_path)

        # Simulate external modification
        time.sleep(0.01)
        acf_path.touch()

        result = ACFFileLockService.is_externally_modified(acf_path)

        assert result is True

    def test_is_externally_modified_false(self, tmp_path: Path) -> None:
        """Test when file is not externally modified."""
        acf_path = tmp_path / "appworkshop.acf"
        acf_path.write_text('"test"')

        # Store mtime
        ACFFileLockService.update_stored_mtime(acf_path)

        # Check immediately (no external modification)
        result = ACFFileLockService.is_externally_modified(acf_path)

        assert result is False

    def test_is_externally_modified_not_tracked(self, tmp_path: Path) -> None:
        """Test when file is not being tracked."""
        acf_path = tmp_path / "appworkshop.acf"
        acf_path.write_text('"test"')

        result = ACFFileLockService.is_externally_modified(acf_path)

        assert result is False

    def test_clear_file_tracking_single(self, tmp_path: Path) -> None:
        """Test clearing tracking for a single file."""
        acf_path1 = tmp_path / "test1.acf"
        acf_path2 = tmp_path / "test2.acf"
        acf_path1.write_text('"test"')
        acf_path2.write_text('"test"')

        ACFFileLockService.update_stored_mtime(acf_path1)
        ACFFileLockService.update_stored_mtime(acf_path2)

        assert ACFFileLockService.get_tracked_files_count() == 2

        ACFFileLockService.clear_file_tracking(acf_path1)

        assert ACFFileLockService.get_tracked_files_count() == 1
        assert ACFFileLockService.get_stored_mtime(acf_path1) is None
        assert ACFFileLockService.get_stored_mtime(acf_path2) is not None

    def test_clear_file_tracking_all(self, tmp_path: Path) -> None:
        """Test clearing all file tracking."""
        acf_path1 = tmp_path / "test1.acf"
        acf_path2 = tmp_path / "test2.acf"
        acf_path1.write_text('"test"')
        acf_path2.write_text('"test"')

        ACFFileLockService.update_stored_mtime(acf_path1)
        ACFFileLockService.update_stored_mtime(acf_path2)

        assert ACFFileLockService.get_tracked_files_count() == 2

        ACFFileLockService.clear_file_tracking()

        assert ACFFileLockService.get_tracked_files_count() == 0

    def test_get_tracked_files_count_empty(self) -> None:
        """Test count when no files tracked."""
        assert ACFFileLockService.get_tracked_files_count() == 0

    def test_get_locks_count_empty(self) -> None:
        """Test locks count when no locks created."""
        assert ACFFileLockService.get_locks_count() == 0

    def test_reset_all(self, tmp_path: Path) -> None:
        """Test resetting all state."""
        acf_path = tmp_path / "test.acf"
        acf_path.write_text('"test"')

        # Create some state
        ACFFileLockService.get_file_lock(acf_path)
        ACFFileLockService.update_stored_mtime(acf_path)

        assert ACFFileLockService.get_locks_count() == 1
        assert ACFFileLockService.get_tracked_files_count() == 1

        # Reset
        ACFFileLockService.reset_all()

        assert ACFFileLockService.get_locks_count() == 0
        assert ACFFileLockService.get_tracked_files_count() == 0

    def test_thread_safety_locks(self, tmp_path: Path) -> None:
        """Test thread safety of file locks."""
        file_path = tmp_path / "test.acf"
        results = []

        def get_lock() -> None:
            lock = ACFFileLockService.get_file_lock(file_path)
            results.append(lock)

        # Create multiple threads
        threads = [threading.Thread(target=get_lock) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # All threads should get the same lock
        assert len(set(id(r) for r in results)) == 1
        assert ACFFileLockService.get_locks_count() == 1

    def test_get_stored_mtime_not_tracked(self, tmp_path: Path) -> None:
        """Test getting mtime for untracked file."""
        acf_path = tmp_path / "test.acf"

        result = ACFFileLockService.get_stored_mtime(acf_path)

        assert result is None
