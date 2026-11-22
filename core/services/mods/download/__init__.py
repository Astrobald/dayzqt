"""Mod Download Services Package.

This package contains specialized services for mod downloading:
- TimeoutManagementService: Adaptive timeout tracking
- ValidationService: Integrity, structure validation, cleanup
- DownloadMonitorService: Progress monitoring and state machine
- DownloadCoordinator: Orchestrates the complete download workflow
- TokenBucketRateLimiter: Token bucket rate limiting for API calls

These services replace the monolithic WorkshopModDownloader (1487 lines)
with a modular, testable architecture.
"""

from core.services.mods.download.download_coordinator import DownloadCoordinator
from core.services.mods.download.download_monitor_service import DownloadMonitorService
from core.services.mods.download.rate_limiter import TokenBucketRateLimiter
from core.services.mods.download.timeout_management_service import (
    TimeoutManagementService,
)
from core.services.mods.download.validation_service import ValidationService

__all__ = [
    "DownloadCoordinator",
    "DownloadMonitorService",
    "TimeoutManagementService",
    "TokenBucketRateLimiter",
    "ValidationService",
]
