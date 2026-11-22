"""ACF Management Module.

This module provides a service-oriented architecture for managing Steam
ACF (AppCache) files, which track installed Workshop mods. It includes
the main ACFManager facade and interfaces for specialized services.

Classes:
    ACFManager: Facade for ACF file management using service-oriented architecture.

Interfaces:
    IACFBackupService: Interface for ACF backup management.
    IACFFileService: Interface for ACF file operations.
    IACFValidationService: Interface for ACF content validation.
    IACFQueueService: Interface for ACF operation queue management.
    IACFUnsubscribeService: Interface for mod unsubscription.
    IACFSyncService: Interface for ACF synchronization.
    IACFFileLockService: Interface for ACF file locking.

Note:
    ACF files are VDF (Valve Data Format) files used by Steam to track
    installed Workshop mods and their metadata.

"""

from .acf_manager import ACFManager
from .interfaces import (
    IACFBackupService,
    IACFFileLockService,
    IACFFileService,
    IACFQueueService,
    IACFSyncService,
    IACFUnsubscribeService,
    IACFValidationService,
)

__all__ = [
    "ACFManager",
    "IACFBackupService",
    "IACFFileLockService",
    "IACFFileService",
    "IACFQueueService",
    "IACFSyncService",
    "IACFUnsubscribeService",
    "IACFValidationService",
]
