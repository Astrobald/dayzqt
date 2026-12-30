"""Timeout Management Service Module.

This service manages adaptive timeouts for mod downloads, tracking individual
mod progress and resetting timeouts when significant progress is detected.
It implements the ITimeoutManager interface for dependency injection.

Classes:
    ModTimeoutInfo: Timeout information dataclass for a single mod.
    TimeoutManagementService: Manages adaptive timeouts for multiple mods.

Note:
    Uses TimeoutConfig for calculating adaptive timeout values based on
    mod size and progress. Designed to be used by DownloadMonitorService.

"""

import time
from dataclasses import dataclass

from core.config.app_config import TimeoutConfig
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


@dataclass
class ModTimeoutInfo:
    """Timeout information for a single mod."""

    timeout: float
    start_time: float
    last_progress: int
    last_reset_time: float
    total_size: int


class TimeoutManagementService:
    """Manages adaptive timeouts for mod downloads with reset logic.

    Tracks each mod's download progress and resets the timeout whenever
    progress advances. This prevents premature timeout for large mods
    with variable speed while still bounding stalled downloads.
    """

    def __init__(self) -> None:
        """Initialize the timeout tracker with empty state."""
        self.mod_timeouts: dict[str, ModTimeoutInfo] = {}

    def setup_mod_timeout(self, mod_id: str, total_size: int) -> None:
        """Set up individual timeout for a mod based on its total size.

        Args:
            mod_id: The mod identifier
            total_size: Expected total size in bytes

        """
        timeout = TimeoutConfig.calculate_adaptive_timeout(total_size)
        self.mod_timeouts[mod_id] = ModTimeoutInfo(
            timeout=timeout,
            start_time=time.time(),
            last_progress=0,
            last_reset_time=time.time(),
            total_size=total_size,
        )

    def should_timeout(self, mod_id: str, current_progress: int) -> bool:
        """Check if a mod should timeout with adaptive reset logic.

        Args:
            mod_id: The mod identifier
            current_progress: Current download progress percentage (0-100)

        Returns:
            True if timeout reached, False otherwise (including reset)

        """
        if mod_id not in self.mod_timeouts:
            return False

        timeout_info = self.mod_timeouts[mod_id]
        elapsed = time.time() - timeout_info.start_time

        # Any forward progress refreshes the inactivity window. The
        # tracked value follows the reported progress so a regression
        # (e.g. Steam restarting a download) does not block future
        # resets.
        previous_progress = timeout_info.last_progress
        timeout_info.last_progress = current_progress

        if current_progress > previous_progress:
            timeout_info.start_time = time.time()
            timeout_info.last_reset_time = time.time()

            new_timeout = TimeoutConfig.calculate_adaptive_timeout(
                timeout_info.total_size, current_progress
            )
            timeout_info.timeout = new_timeout

            logger.info(
                f"\U0001f504 Timeout reset for {mod_id}: {new_timeout:.1f}s "
                f"(progress: {current_progress}%, "
                f"remaining: {100 - current_progress}%)"
            )
            return False

        if elapsed > timeout_info.timeout:
            logger.warning(
                f"\u23f0 Timeout reached for {mod_id}: {elapsed:.1f}s > {timeout_info.timeout:.1f}s"
            )
            return True

        return False

    def get_remaining_time(self, mod_id: str) -> float | None:
        """Get remaining time before timeout for a mod.

        Args:
            mod_id: The mod identifier

        Returns:
            Remaining seconds, or None if mod not tracked

        """
        if mod_id not in self.mod_timeouts:
            return None

        timeout_info = self.mod_timeouts[mod_id]
        elapsed = time.time() - timeout_info.start_time
        remaining = max(0, timeout_info.timeout - elapsed)
        return remaining

    def remove_mod(self, mod_id: str) -> None:
        """Remove a mod from timeout tracking (when completed or cancelled)."""
        if mod_id in self.mod_timeouts:
            del self.mod_timeouts[mod_id]

    def get_timeout_info(self, mod_id: str) -> ModTimeoutInfo | None:
        """Get timeout info for a mod (for monitoring/debugging).

        Args:
            mod_id: The mod identifier

        Returns:
            ModTimeoutInfo if tracked, None otherwise

        """
        return self.mod_timeouts.get(mod_id)
