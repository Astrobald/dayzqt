"""Tests for ACF backup service."""

import time
from pathlib import Path

import pytest
from pytest_mock import MockerFixture

from core.services.mods.acf.services.backup_service import ACFBackupService


class TestACFBackupService:
    """Test suite for ACFBackupService."""

    @pytest.fixture
    def backup_service(self) -> ACFBackupService:
        """Create backup service instance."""
        return ACFBackupService(max_backups=3, backup_retention_days=7)

    def test_init_default_values(self) -> None:
        """Test default initialization values."""
        service = ACFBackupService()
        assert service._max_backups == 5
        assert service._backup_retention_days == 30

    def test_init_custom_values(self) -> None:
        """Test custom initialization values."""
        service = ACFBackupService(max_backups=10, backup_retention_days=60)
        assert service._max_backups == 10
        assert service._backup_retention_days == 60

    def test_create_backup_nonexistent_file(
        self, backup_service: ACFBackupService, tmp_path: Path
    ) -> None:
        """Test backup creation for non-existent file returns None."""
        nonexistent = tmp_path / "nonexistent.acf"
        result = backup_service.create_backup(nonexistent)
        assert result is None

    def test_create_backup_success(
        self, backup_service: ACFBackupService, tmp_path: Path, mocker: MockerFixture
    ) -> None:
        """Test successful backup creation."""
        # Create test ACF file
        acf_file = tmp_path / "appworkshop.acf"
        acf_file.write_text("test content")

        # Mock cleanup to avoid side effects
        mocker.patch.object(backup_service, "cleanup_old_backups")

        result = backup_service.create_backup(acf_file)

        assert result is not None
        assert result.parent.name == "acf_backups"
        assert result.name.startswith("appworkshop.acf.")
        assert result.name.endswith(".bak")
        assert result.suffix == ".bak"
        assert result.exists()

    def test_create_backup_creates_directory(
        self, backup_service: ACFBackupService, tmp_path: Path, mocker: MockerFixture
    ) -> None:
        """Test that backup directory is created if it doesn't exist."""
        acf_file = tmp_path / "appworkshop.acf"
        acf_file.write_text("test content")

        mocker.patch.object(backup_service, "cleanup_old_backups")

        backup_service.create_backup(acf_file)

        backup_dir = tmp_path / "acf_backups"
        assert backup_dir.exists()
        assert backup_dir.is_dir()

    def test_create_backup_error_handling(
        self, backup_service: ACFBackupService, tmp_path: Path, mocker: MockerFixture
    ) -> None:
        """Test error handling during backup creation."""
        acf_file = tmp_path / "appworkshop.acf"
        acf_file.write_text("test content")

        # Mock shutil.copy2 to raise exception
        mocker.patch(
            "core.services.mods.acf.services.backup_service.shutil.copy2",
            side_effect=OSError("Test error"),
        )

        result = backup_service.create_backup(acf_file)

        assert result is None

    def test_cleanup_old_backups_no_backups(
        self, backup_service: ACFBackupService, tmp_path: Path
    ) -> None:
        """Test cleanup with no backup files."""
        backup_dir = tmp_path / "acf_backups"
        backup_dir.mkdir()

        result = backup_service.cleanup_old_backups(backup_dir)

        assert result == 0

    def test_cleanup_old_backups_respects_retention(
        self, backup_service: ACFBackupService, tmp_path: Path
    ) -> None:
        """Test that old backups are removed based on retention policy.

        Note: With only 2 backups and max_backups=3, both are kept despite age.
        This test uses 5 backups to properly test retention logic.
        """
        backup_dir = tmp_path / "acf_backups"
        backup_dir.mkdir()

        # Create 5 backups: 4 old (8 days), 1 recent (1 day)
        old_backups = []
        for i in range(4):
            old_backup = backup_dir / f"appworkshop.acf.old{i}.bak"
            old_backup.write_text(f"old{i}")
            old_time = time.time() - (8 * 24 * 60 * 60)  # 8 days
            import os

            os.utime(old_backup, (old_time, old_time))
            old_backups.append(old_backup)

        recent_backup = backup_dir / "appworkshop.acf.recent.bak"
        recent_backup.write_text("recent")
        recent_time = time.time() - (1 * 24 * 60 * 60)  # 1 day
        import os

        os.utime(recent_backup, (recent_time, recent_time))

        result = backup_service.cleanup_old_backups(backup_dir)

        # With 5 total and max_backups=3, we keep the 3 newest
        # All 4 old ones exceed retention but we need to keep 3 minimum
        assert result == 2  # 5 - 3 = 2 removed (oldest 2)
        assert recent_backup.exists()  # Always kept (newest)
        # At least 2 old backups should still exist (kept as minimum)
        remaining_old = sum(1 for b in old_backups if b.exists())
        assert remaining_old >= 2  # Minimum kept

    def test_cleanup_old_backups_keeps_minimum(
        self, backup_service: ACFBackupService, tmp_path: Path
    ) -> None:
        """Test that minimum number of backups is always kept."""
        backup_dir = tmp_path / "acf_backups"
        backup_dir.mkdir()

        # Create 5 old backups (all older than retention)
        for i in range(5):
            backup = backup_dir / f"appworkshop.acf.{i}.bak"
            backup.write_text(f"backup {i}")
            old_time = time.time() - (10 * 24 * 60 * 60)
            import os

            os.utime(backup, (old_time, old_time))

        result = backup_service.cleanup_old_backups(backup_dir)

        # Should keep 3 (max_backups) even though they're all old
        assert result == 2  # 5 - 3 = 2 removed
        remaining = list(backup_dir.glob("*.bak"))
        assert len(remaining) == 3

    def test_get_backup_stats_empty(
        self, backup_service: ACFBackupService, tmp_path: Path
    ) -> None:
        """Test backup stats with no backups."""
        backup_dir = tmp_path / "acf_backups"
        backup_dir.mkdir()

        stats = backup_service.get_backup_stats(backup_dir)

        assert stats["count"] == 0
        assert stats["total_size"] == 0
        assert stats["oldest"] is None
        assert stats["newest"] is None

    def test_get_backup_stats_with_backups(
        self, backup_service: ACFBackupService, tmp_path: Path
    ) -> None:
        """Test backup stats calculation."""
        backup_dir = tmp_path / "acf_backups"
        backup_dir.mkdir()

        # Create two backups at different times
        backup1 = backup_dir / "appworkshop.acf.1.bak"
        backup1.write_text("content1")
        time.sleep(0.1)

        backup2 = backup_dir / "appworkshop.acf.2.bak"
        backup2.write_text("content2")

        stats = backup_service.get_backup_stats(backup_dir)

        assert stats["count"] == 2
        assert stats["total_size"] == len("content1") + len("content2")
        assert stats["oldest"] == backup1
        assert stats["newest"] == backup2

    def test_restore_latest_backup_success(
        self, backup_service: ACFBackupService, tmp_path: Path
    ) -> None:
        """Test successful restore from latest backup."""
        backup_dir = tmp_path / "acf_backups"
        backup_dir.mkdir()

        # Create backup
        backup = backup_dir / "appworkshop.acf.latest.bak"
        backup.write_text("backup content")

        # Create empty ACF file
        acf_file = tmp_path / "appworkshop.acf"
        acf_file.write_text("original content")

        result = backup_service.restore_latest_backup(acf_file)

        assert result is True
        assert acf_file.read_text() == "backup content"

    def test_restore_latest_backup_no_backups(
        self, backup_service: ACFBackupService, tmp_path: Path
    ) -> None:
        """Test restore fails when no backups exist."""
        backup_dir = tmp_path / "acf_backups"
        backup_dir.mkdir()

        acf_file = tmp_path / "appworkshop.acf"
        acf_file.write_text("content")

        result = backup_service.restore_latest_backup(acf_file)

        assert result is False
