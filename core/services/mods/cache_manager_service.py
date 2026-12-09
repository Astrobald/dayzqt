"""Cache manager service module for mod cache management.

This module provides a service for clearing the centralized
workshop_versions.txt cache timestamp file.

Classes:
    CacheManagerService: Service for cache management.

"""

from __future__ import annotations

from pathlib import Path

from core.interfaces.mod_interfaces import ICacheManagerService
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class CacheManagerService(ICacheManagerService):
    """Service for cache management.

    Owns the centralized workshop_versions.txt file in the user data
    directory. The file stores per-mod last-seen timestamps and is written
    by the mod display service under a per-file lock; this service only
    exposes clearing of the file.

    Args:
        user_data_dir: Path to user data directory

    """

    def __init__(self, user_data_dir: Path) -> None:
        """Initialize the cache manager service.

        Args:
            user_data_dir: Path to user data directory

        """
        self._user_data_dir = user_data_dir
        self._logger = get_safe_logger(__name__)
        self._versions_file = user_data_dir / "workshop_versions.txt"

    def clear_timestamp_cache(self) -> bool:
        """Clear the centralized workshop_versions.txt file.

        Returns:
            True when the file was removed or did not exist.

        """
        try:
            if self._versions_file.exists():
                self._versions_file.unlink()
            self._logger.info("Timestamp cache cleared")
            return True
        except OSError as e:
            self._logger.error(f"Failed to clear cache: {e}")
            return False
