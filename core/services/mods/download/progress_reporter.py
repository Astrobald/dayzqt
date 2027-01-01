"""Progress Reporter Module.

Collaborator of :class:`DownloadMonitorService` turning raw Steam download
signals into progress data: throttled temp-folder probes, install plateau
detection, download phase selection, progress-change deduplication and
throttled remaining-time status messages.

Classes:
    TempProgressReader: Minimal contract of the validator used to read
        temp-folder progress.
    ProgressThresholds: Thresholds driving the probe, plateau, phase and
        remaining-time rules.
    ProgressReporter: Computes and reports the progress of a download.

Note:
    The reporter is pure logic plus the injected temp-folder validator — no
    Qt — and the service delegates to it, so every decision stays testable
    without a monitoring loop.

"""

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from core.i18n import _
from core.services.mods.download.mod_cycle_evaluator import ModMonitorState
from core.types.mod_progress import ModDownloadPhase

# Minimum delay between two temp-folder probes of the same mod.
TEMP_PROGRESS_PROBE_INTERVAL = 1.0

# Time a full temporary folder must stay stable before Steam is installing.
INSTALL_STABLE_SECONDS = 5.0

# Progress percentage from which a download reports the finalizing phase.
FINALIZING_PERCENT = 99

# Minimum delay between two remaining-time status messages of the same mod.
REMAINING_TIME_STATUS_THROTTLE_SECONDS = 5.0


class TempProgressReader(Protocol):
    """Minimal contract of the validator reading temp-folder progress."""

    app_id: int

    def get_download_progress_from_temp_folders(
        self,
        mod_id: str,
        library_paths: list[Path],
        expected_size: int,
        app_id: int,
    ) -> tuple[int, int, int] | None:
        """Read the download progress from Steam's temporary folders."""

    ...


@dataclass(frozen=True)
class ProgressThresholds:
    """Thresholds driving the probe, plateau, phase and status rules.

    Attributes:
        temp_probe_interval: Seconds between two temp-folder probes of the
            same mod.
        install_stable: Seconds a full temp folder must stay stable before
            the download counts as installing.
        finalizing_percent: Progress percentage from which the phase is
            ``FINALIZING``.
        remaining_status_throttle: Minimum seconds between two remaining-time
            status messages of the same mod.

    """

    temp_probe_interval: float = TEMP_PROGRESS_PROBE_INTERVAL
    install_stable: float = INSTALL_STABLE_SECONDS
    finalizing_percent: int = FINALIZING_PERCENT
    remaining_status_throttle: float = REMAINING_TIME_STATUS_THROTTLE_SECONDS


class ProgressReporter:
    """Compute and report the progress of a monitored download.

    Attributes:
        validator: Validator reading temp-folder progress and exposing the
            monitored Steam AppID.

    """

    def __init__(
        self,
        validator: TempProgressReader,
        thresholds: Callable[[], ProgressThresholds] | None = None,
    ) -> None:
        """Initialize the reporter with its injected dependencies.

        Args:
            validator: Validator reading temp-folder progress.
            thresholds: Callable returning the thresholds of the progress
                rules; the module values are read on every call when
                omitted.

        """
        self.validator = validator
        self._thresholds = thresholds if thresholds is not None else ProgressThresholds

    async def _probe_temp_progress(
        self,
        mod_id: str,
        library_paths: list[Path],
        expected_size: int,
        state: ModMonitorState,
    ) -> tuple[int, int, int] | None:
        """Read the download progress from Steam's temporary folders.

        The probe is throttled: it only hits the filesystem every
        ``temp_probe_interval`` seconds per mod and reuses the last result
        in between.  The probe only carries information while Steam has not
        reported the download yet, so a slower probe costs nothing.

        Args:
            mod_id: Mod being monitored.
            library_paths: Steam library paths.
            expected_size: Expected download size of the mod.
            state: Monitoring state of the mod.

        Returns:
            Tuple of (downloaded bytes, total bytes, progress percent), or
            None when no temporary folder holds data yet.

        """
        now = time.time()
        thresholds = self._thresholds()
        if now - state.last_temp_probe_time < thresholds.temp_probe_interval:
            return state.last_temp_progress

        state.last_temp_probe_time = now
        previous = state.last_temp_progress
        progress = await asyncio.to_thread(
            self.validator.get_download_progress_from_temp_folders,
            mod_id,
            library_paths,
            expected_size,
            self.validator.app_id,
        )
        state.last_temp_progress = progress
        state.temp_plateau_since = self._update_install_plateau(
            state, progress, previous, expected_size, now
        )
        return progress

    @staticmethod
    def _update_install_plateau(
        state: ModMonitorState,
        progress: tuple[int, int, int] | None,
        previous: tuple[int, int, int] | None,
        expected_size: int,
        now: float,
    ) -> float | None:
        """Track how long the temp folder size has been stable at full.

        Once the transferred bytes reach the expected size and stop growing,
        Steam is no longer downloading: it verifies the files and moves them
        into the content folder.  The plateau start is the first probe that
        observes an unchanged full size; any growth or shrinkage resets it.

        Args:
            state: Monitoring state of the mod; its ``temp_plateau_since``
                holds the running plateau start when one was already seen.
            progress: Fresh probe result, or None when no temp data exists.
            previous: Probe result from the previous fresh scan.
            expected_size: Expected download size of the mod.
            now: Current timestamp.

        Returns:
            The plateau start timestamp, or None when the size is still
            growing or has not reached the expected size.

        """
        if (
            progress is None
            or expected_size <= 0
            or progress[0] < expected_size
            or previous is None
            or previous[0] != progress[0]
            or previous[0] < expected_size
        ):
            return None
        return state.temp_plateau_since if state.temp_plateau_since is not None else now

    def _is_installing(self, state: ModMonitorState) -> bool:
        """Whether Steam is finalizing a fully transferred download.

        Args:
            state: Monitoring state of the mod.

        Returns:
            True when the temp folder size has been stable at the expected
            size for at least ``install_stable`` seconds.

        """
        thresholds = self._thresholds()
        return (
            state.temp_plateau_since is not None
            and time.time() - state.temp_plateau_since >= thresholds.install_stable
        )

    def _progress_phase(self, state: ModMonitorState, percent: int) -> ModDownloadPhase:
        """Return the phase for an in-progress download.

        Args:
            state: Monitoring state of the mod.
            percent: Progress percentage reported for the mod.

        Returns:
            ``INSTALLING`` once the transfer has been full and stable,
            ``FINALIZING`` from 99% upward (the last percent keeps the
            finalizing phase even if bytes resume), ``DOWNLOADING``
            otherwise.

        """
        if self._is_installing(state):
            return ModDownloadPhase.INSTALLING
        thresholds = self._thresholds()
        if percent >= thresholds.finalizing_percent:
            return ModDownloadPhase.FINALIZING
        return ModDownloadPhase.DOWNLOADING

    def _log_progress_change(self, state: ModMonitorState, progress: int) -> bool:
        """Tell whether the progress of a mod changed since the last report.

        The progress of a mod often stalls (the download is complete but the
        files are not moved yet, or the ACF has not been refreshed), and
        repeating an identical line on every cycle only adds noise.

        Args:
            state: Monitoring state of the mod.
            progress: Progress percentage to report.

        Returns:
            True when the progress differs from the last reported one.

        """
        if state.last_reported_progress == progress:
            return False
        state.last_reported_progress = progress
        return True

    def _emit_remaining_time(
        self,
        mod_id: str,
        remaining: float,
        state: ModMonitorState,
        status_callback: Callable[[str], None],
    ) -> None:
        """Emit the estimated remaining time, throttled per mod.

        Args:
            mod_id: Mod the estimate belongs to.
            remaining: Remaining seconds for that mod.
            state: Monitoring state of the mod.
            status_callback: Callback receiving the status message.

        """
        now = time.time()
        thresholds = self._thresholds()
        if (
            now - state.last_remaining_status_time
            < thresholds.remaining_status_throttle
        ):
            return
        state.last_remaining_status_time = now
        mins = int(remaining // 60)
        secs = int(remaining % 60)
        status_callback(_("Mod {}: ~{}m {}s remaining").format(mod_id, mins, secs))
