from __future__ import annotations

import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from core.services.mods.cache_manager_service import CacheManagerService


class TestCacheManagerService:
    """Tests for CacheManagerService following pytest conventions."""

    def setup_method(self) -> None:
        """Setup test fixtures."""
        self.temp_dir = Path(tempfile.mkdtemp())
        self.service = CacheManagerService(self.temp_dir)

    def teardown_method(self) -> None:
        """Cleanup test fixtures."""
        import shutil

        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_init_success(self) -> None:
        """Test successful initialization."""
        assert self.service._user_data_dir == self.temp_dir
        assert self.service._versions_file == self.temp_dir / "workshop_versions.txt"
        assert self.service._logger is not None

    def test_clear_timestamp_cache_file_exists(self) -> None:
        """Test clearing cache when file exists."""
        cache_file = self.temp_dir / "workshop_versions.txt"
        cache_file.write_text("123,100\n456,200")

        assert cache_file.exists()

        self.service.clear_timestamp_cache()

        assert not cache_file.exists()

    def test_clear_timestamp_cache_file_not_exists(self) -> None:
        """Test clearing cache when file doesn't exist."""
        cache_file = self.temp_dir / "workshop_versions.txt"

        assert not cache_file.exists()

        self.service.clear_timestamp_cache()

        assert not cache_file.exists()


class TestCacheManagerServiceErrorPaths:
    """Tests for error-handling branches in CacheManagerService."""

    def setup_method(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp())
        self.service = CacheManagerService(self.temp_dir)

    def teardown_method(self) -> None:
        import shutil

        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_clear_timestamp_cache_os_error(self) -> None:
        """clear_timestamp_cache catches OSError when unlink fails."""
        mock_file = MagicMock()
        mock_file.exists.return_value = True
        mock_file.unlink.side_effect = OSError("permission")
        with patch.object(self.service, "_versions_file", mock_file):
            self.service.clear_timestamp_cache()
