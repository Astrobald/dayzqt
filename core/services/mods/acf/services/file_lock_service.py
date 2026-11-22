"""ACF File Lock Service Module.

This module provides a service for managing ACF file locks and detecting
external modifications. It prevents race conditions during ACF operations
and tracks file modification times to detect changes made by external
processes like Steam.

Classes:
    ACFFileLockService: Service for managing ACF file locks and detecting
                        external modifications.

Note:
    All operations are thread-safe using class-level locks. The service
    tracks modification times to detect when files are changed externally.

"""

import threading
from pathlib import Path
from typing import Any, ClassVar

from core.utils.safe_logging import get_safe_logger
from core.utils.vdf_parser import load as vdf_load

logger = get_safe_logger(__name__)


class ACFFileLockService:
    """Service for managing ACF file locks and detecting external modifications.

    Provides per-file locks to prevent race conditions during ACF operations
    and tracks file modification times to detect external changes (e.g., by Steam).
    All operations are thread-safe using class-level locks.

    Class Attributes:
        _file_mtimes: Dictionary mapping file paths to their last known mtime.
        _file_mtimes_lock: Thread lock for _file_mtimes access.
        _file_locks: Dictionary mapping file paths to their threading.Lock.
        _file_locks_lock: Thread lock for _file_locks access.
    """

    # Track file modification times to detect external changes
    _file_mtimes: ClassVar[dict[str, float]] = {}
    _file_mtimes_lock = threading.Lock()

    # File locking mechanism to prevent race conditions
    _file_locks: ClassVar[dict[str, threading.Lock]] = {}
    _file_locks_lock = threading.Lock()

    @classmethod
    def get_file_lock(cls, file_path: Path) -> threading.Lock:
        """Get or create a lock for a specific file path.

        This prevents race conditions when multiple operations access
        the same file concurrently.

        Args:
            file_path: Path to the file to lock

        Returns:
            Threading lock for the file

        """
        path_str = str(file_path)
        with cls._file_locks_lock:
            if path_str not in cls._file_locks:
                cls._file_locks[path_str] = threading.Lock()
            return cls._file_locks[path_str]

    @classmethod
    def read_acf_with_external_change_detection(
        cls, acf_path: Path
    ) -> dict[str, Any] | None:
        """Read an ACF file with detection of external modifications.

        This method checks if the file has been modified externally (e.g., by Steam)
        since the last read, and logs a warning if so. It then updates the stored
        modification time and returns the file contents.

        Args:
            acf_path: Path to the ACF file

        Returns:
            ACF data dictionary or None if read failed

        """
        try:
            current_mtime = acf_path.stat().st_mtime
            path_str = str(acf_path)

            with cls._file_mtimes_lock:
                last_mtime = cls._file_mtimes.get(path_str)

                if last_mtime is not None and current_mtime > last_mtime:
                    logger.warning(
                        "ACF file %s was modified externally (last: %s, current: %s). "
                        "Re-reading fresh data.",
                        acf_path,
                        last_mtime,
                        current_mtime,
                    )

                cls._file_mtimes[path_str] = current_mtime

            with open(acf_path, encoding="utf-8") as f:
                data = vdf_load(f)

            return data

        except (OSError, ValueError) as e:
            logger.error("Failed to read ACF file %s: %s", acf_path, e)
            return None

    @classmethod
    def update_stored_mtime(cls, acf_path: Path) -> bool:
        """Update the stored modification time after a successful write.

        This should be called after writing to an ACF file to update
        the tracked modification time and avoid false external change
        detection warnings.

        Args:
            acf_path: Path to the ACF file

        Returns:
            True if update succeeded, False otherwise

        """
        try:
            current_mtime = acf_path.stat().st_mtime
            with cls._file_mtimes_lock:
                cls._file_mtimes[str(acf_path)] = current_mtime
            return True
        except OSError:
            logger.debug("Could not update stored mtime for %s", acf_path)
            return False

    @classmethod
    def get_stored_mtime(cls, acf_path: Path) -> float | None:
        """Get the stored modification time for a file.

        Args:
            acf_path: Path to the ACF file

        Returns:
            Stored modification time or None if not tracked

        """
        with cls._file_mtimes_lock:
            return cls._file_mtimes.get(str(acf_path))

    @classmethod
    def is_externally_modified(cls, acf_path: Path) -> bool:
        """Check if a file has been modified externally.

        Args:
            acf_path: Path to the ACF file

        Returns:
            True if file was modified externally, False otherwise

        """
        try:
            current_mtime = acf_path.stat().st_mtime
            path_str = str(acf_path)

            with cls._file_mtimes_lock:
                last_mtime = cls._file_mtimes.get(path_str)

                if last_mtime is None:
                    # Not tracked yet, not considered externally modified
                    return False

                return current_mtime > last_mtime

        except OSError:
            return False

    @classmethod
    def clear_file_tracking(cls, acf_path: Path | None = None) -> None:
        """Clear tracking data for a specific file or all files.

        Args:
            acf_path: Path to clear tracking for, or None to clear all

        """
        if acf_path is not None:
            path_str = str(acf_path)
            with cls._file_mtimes_lock:
                if path_str in cls._file_mtimes:
                    del cls._file_mtimes[path_str]
                    logger.debug("Cleared mtime tracking for %s", acf_path)
        else:
            with cls._file_mtimes_lock:
                cls._file_mtimes.clear()
                logger.debug("Cleared all mtime tracking")

    @classmethod
    def get_tracked_files_count(cls) -> int:
        """Get the number of files being tracked.

        Returns:
            Number of tracked files

        """
        with cls._file_mtimes_lock:
            return len(cls._file_mtimes)

    @classmethod
    def get_locks_count(cls) -> int:
        """Get the number of active file locks.

        Returns:
            Number of file locks created

        """
        with cls._file_locks_lock:
            return len(cls._file_locks)

    @classmethod
    def reset_all(cls) -> None:
        """Reset all tracking and locks.

        This clears all stored modification times and file locks.
        Use with caution as it may affect concurrent operations.
        """
        with cls._file_mtimes_lock:
            cls._file_mtimes.clear()

        with cls._file_locks_lock:
            cls._file_locks.clear()

        logger.info("Reset all file tracking and locks")
