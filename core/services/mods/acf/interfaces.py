"""ACF Service Interfaces Module.

This module defines Protocol interfaces for all ACF-related services.
These interfaces enable dependency injection and facilitate testing
by providing clear contracts for service implementations.

Interfaces:
    IACFBackupService: Interface for ACF backup management.
    IACFFileService: Interface for ACF file operations.
    IACFValidationService: Interface for ACF content validation.
    IACFQueueService: Interface for ACF operation queue management.
    IACFUnsubscribeService: Interface for mod unsubscription.
    IACFSyncService: Interface for ACF synchronization.
    IACFFileLockService: Interface for ACF file locking.

Note:
    All interfaces use Python Protocol for structural subtyping,
    allowing flexible implementation while maintaining type safety.

"""

from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol


class IACFBackupService(Protocol):
    """Interface for ACF backup management."""

    def create_backup(self, acf_path: Path) -> None:
        """Create a timestamped backup of the ACF file."""
        ...

    def cleanup_old_backups(self, backup_dir: Path) -> None:
        """Remove old backups based on retention policy."""
        ...


class IACFFileService(Protocol):
    """Interface for ACF file operations."""

    def safe_update_acf(
        self,
        acf_path: Path,
        data: dict[str, Any],
        original_data: dict[str, Any],
        operation: str,
        expected_app_id: str | None = None,
    ) -> bool:
        """Safely update ACF file with atomic writes and backup.

        Args:
            acf_path: Path to the ACF file to update.
            data: New ACF content to write.
            original_data: Pre-modification content kept for logging.
            operation: Name of the operation, used in log messages.
            expected_app_id: Optional AppID the content must declare.
        """
        ...


class IACFValidationService(Protocol):
    """Interface for ACF content validation."""

    def validate_acf_content(
        self,
        data: dict[str, Any],
        acf_path: Path,
        strict: bool = True,
        expected_app_id: str | None = None,
        phase: str = "in-memory",
    ) -> bool:
        """Validate ACF file content structure.

        Args:
            data: Parsed ACF content to validate.
            acf_path: Path logged alongside the result.
            strict: Whether all fields are required.
            expected_app_id: AppID the content must declare.
            phase: Origin of the data, used in the log message.
        """
        ...


class IACFQueueService(Protocol):
    """Interface for ACF operation queue management."""

    def ensure_worker_thread(self) -> None:
        """Ensure the worker thread for processing ACF operations is running."""
        ...

    def queue_operation(
        self, operation_id: str, operation_func: Callable[..., Any]
    ) -> None:
        """Queue an operation for serialized processing."""
        ...


class IACFUnsubscribeService(Protocol):
    """Interface for mod unsubscription."""

    def unsubscribe_from_mods(
        self,
        mod_ids: list[str],
        progress_callback: Callable[[int, int, str], None] | None = None,
        delete_folders: bool = True,
    ) -> None:
        """Unsubscribe from mods and optionally remove folders.

        Args:
            mod_ids: List of mod IDs to unsubscribe
            progress_callback: Optional callback for progress updates.
                Signature: (current_index, total_mods, current_mod_id)
            delete_folders: If True, delete mod folders from disk.
                If False, only update ACF files.

        """
        ...


class IACFSyncService(Protocol):
    """Interface for ACF disk synchronization."""

    def sync_acf_with_disk(self) -> None:
        """Synchronize ACF file with mods present on disk."""
        ...


class IACFFileLockService(Protocol):
    """Interface for ACF file locking."""

    def get_file_lock(self, file_path: Path) -> Any:
        """Get or create a lock for a specific file path."""
        ...

    def update_stored_mtime(self, acf_path: Path) -> None:
        """Update stored modification time after successful write."""
        ...

    def read_acf_with_external_change_detection(
        self, acf_path: Path
    ) -> dict[str, Any] | None:
        """Read ACF file with detection of external changes."""
        ...
