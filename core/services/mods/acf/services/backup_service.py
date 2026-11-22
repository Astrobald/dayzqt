"""ACF Backup Service Module.

This module provides a service for managing ACF file backups with
configurable retention policies. It handles creation and cleanup of
backups to ensure data safety during ACF modifications.

Classes:
    ACFBackupService: Service for managing ACF file backups.

Note:
    Backups are stored in an acf_backups subdirectory next to the
    ACF file. The service keeps a minimum number of backups and
    removes old backups based on retention days.

"""

import shutil
import time
from pathlib import Path
from typing import Any

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class ACFBackupService:
    """Service for managing ACF file backups.

    Handles creation and cleanup of ACF backups with configurable
    retention policies. Keeps a minimum number of backups and removes
    old backups based on retention days.

    Attributes:
        _max_backups: Minimum number of backups to retain.
        _backup_retention_days: Days before backup expiration.

    """

    def __init__(self, max_backups: int = 5, backup_retention_days: int = 30) -> None:
        """Initialize backup service.

        Args:
            max_backups: Minimum backups to retain
            backup_retention_days: Days before backup expiration

        """
        self._max_backups = max_backups
        self._backup_retention_days = backup_retention_days

    def create_backup(self, acf_path: Path) -> Path | None:
        """Create a timestamped backup of the ACF file.

        Creates backup in acf_backups subdirectory and cleans up old backups.

        Args:
            acf_path: Path to ACF file to backup

        Returns:
            Path to created backup, or None if backup failed

        """
        if not acf_path.exists():
            return None

        try:
            backup_dir = acf_path.parent / "acf_backups"
            backup_dir.mkdir(exist_ok=True)

            timestamp = time.strftime("%Y%m%d_%H%M%S")
            backup_path = backup_dir / f"{acf_path.name}.{timestamp}.bak"

            shutil.copy2(acf_path, backup_path)
            logger.debug("Created ACF backup: %s", backup_path)

            self.cleanup_old_backups(backup_dir)

            return backup_path

        except (OSError, shutil.Error) as e:
            logger.warning("Failed to create ACF backup for %s: %s", acf_path, e)
            return None

    def cleanup_old_backups(self, backup_dir: Path) -> int:
        """Remove old backups based on retention policy.

        Keeps backups for backup_retention_days days, with a minimum
        of max_backups always retained.

        Args:
            backup_dir: Directory containing backup files

        Returns:
            Number of backups removed

        """
        removed_count = 0

        try:
            backups = list(backup_dir.glob("*.bak"))
            if not backups:
                return 0

            current_time = time.time()
            retention_seconds = self._backup_retention_days * 24 * 60 * 60

            # Separate backups into keep and remove lists
            backups_to_keep = []
            backups_to_remove = []

            for backup in backups:
                backup_age = current_time - backup.stat().st_mtime
                if backup_age < retention_seconds:
                    backups_to_keep.append(backup)
                else:
                    backups_to_remove.append(backup)

            # Always keep at least max_backups, even if they're old
            if len(backups_to_keep) < self._max_backups:
                # Sort all backups by time, keep the newest ones
                backups.sort(key=lambda x: x.stat().st_mtime, reverse=True)
                backups_to_keep = backups[: self._max_backups]
                backups_to_remove = backups[self._max_backups :]

            # Remove old backups
            for old_backup in backups_to_remove:
                if old_backup not in backups_to_keep:
                    old_backup.unlink()
                    logger.debug("Removed old ACF backup: %s", old_backup)
                    removed_count += 1

            if backups_to_remove:
                logger.info(
                    "Cleaned up %s old backup(s), keeping %s recent backup(s)",
                    len(backups_to_remove),
                    len(backups_to_keep),
                )

        except OSError as e:
            logger.warning("Failed to cleanup old ACF backups: %s", e)

        return removed_count

    def get_backup_stats(self, backup_dir: Path) -> dict[str, Any]:
        """Get statistics about backups.

        Args:
            backup_dir: Directory containing backup files

        Returns:
            Dictionary with backup statistics

        """
        try:
            backups = list(backup_dir.glob("*.bak"))
            if not backups:
                return {"count": 0, "total_size": 0, "oldest": None, "newest": None}

            total_size = sum(b.stat().st_size for b in backups)
            backups_sorted = sorted(backups, key=lambda x: x.stat().st_mtime)

            return {
                "count": len(backups),
                "total_size": total_size,
                "oldest": backups_sorted[0] if backups_sorted else None,
                "newest": backups_sorted[-1] if backups_sorted else None,
            }
        except OSError as e:
            logger.warning("Failed to get backup stats: %s", e)
            return {"count": 0, "total_size": 0, "oldest": None, "newest": None}

    def restore_latest_backup(self, acf_path: Path) -> bool:
        """Restore ACF from most recent backup.

        Args:
            acf_path: Path to ACF file to restore

        Returns:
            True if restore succeeded, False otherwise

        """
        backup_dir = acf_path.parent / "acf_backups"

        try:
            backups = list(backup_dir.glob("*.bak"))
            if not backups:
                logger.warning("No backups found for %s", acf_path)
                return False

            # Get most recent backup
            latest_backup = max(backups, key=lambda x: x.stat().st_mtime)

            # Restore the backup
            shutil.copy2(latest_backup, acf_path)
            logger.info("Restored ACF from backup: %s", latest_backup)
            return True

        except (OSError, shutil.Error) as e:
            logger.error("Failed to restore ACF from backup: %s", e)
            return False
