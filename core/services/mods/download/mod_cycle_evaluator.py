"""Mod Cycle Evaluator Module.

Extracted from download_monitor_service.py. Holds the per-mod cycle
evaluation: files-present handling, no-files progress reporting, adaptive
timeout detection and stale-ACF detection. The class is pure logic with
injected dependencies; DownloadMonitorService delegates to it.

Classes:
    ModDirScan: Snapshot of a mod directory collected in a single walk.
    ModMonitorState: Mutable per-mod monitoring state, dropped at
        terminal phases.
    ModCycleOutcome: Result of evaluating one mod for one cycle.
    ModCycleEvaluator: Evaluates the download phase of each mod for one
        monitoring cycle.

Note:
    Every monitoring cycle evaluates an explicit :class:`ModDownloadPhase`
    for each pending mod and emits exactly one :class:`ModProgress` event —
    no branch may skip the report while the mod is still pending.

"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from core.config.app_config import TimeoutConfig
from core.interfaces.download_interfaces import IModExistenceChecker
from core.interfaces.mod_interfaces import IACFManager
from core.services.mods.download.timeout_management_service import (
    TimeoutManagementService,
)
from core.services.mods.download.validation_service import ValidationService
from core.types.mod_progress import ModDownloadPhase, ModProgress
from core.utils.cancellation import CancellationToken
from core.utils.safe_logging import get_safe_logger

# Duration after the session start before the no-files path reports the
# mod as still initializing instead of pending.
INITIALIZING_STATUS_DURATION = 30.0

logger = get_safe_logger(__name__)


@dataclass(frozen=True)
class ModDirScan:
    """Snapshot of a mod directory collected during a single filesystem walk.

    Attributes:
        exists: Whether the mod directory exists on disk.
        entry_count: Number of entries found in the directory tree.
        file_count: Number of regular files found in the directory tree.
        size: Total size in bytes of the regular files found.

    """

    exists: bool
    entry_count: int
    file_count: int
    size: int

    @property
    def is_empty(self) -> bool:
        """Whether the directory holds no entry at all."""
        return not self.entry_count

    @property
    def has_files(self) -> bool:
        """Whether the directory holds at least one regular file."""
        return self.file_count > 0


@dataclass
class ModMonitorState:
    """Mutable per-mod monitoring state, dropped at terminal phases.

    Consolidates the bookkeeping that used to live in parallel dicts so a
    mod's lifecycle has a single owner and a single cleanup point.
    """

    last_remaining_status_time: float = 0.0
    last_temp_probe_time: float = 0.0
    last_temp_progress: tuple[int, int, int] | None = None
    last_reported_progress: int | None = None
    steam_busy_since: float | None = None
    steam_busy_logged: bool = False
    consecutive_no_activity: int = 0
    ever_had_activity: bool = False
    acf_stale_since: float | None = None
    temp_plateau_since: float | None = None
    last_content_size: int = 0
    verifying_logged: bool = False
    ack_warned: bool = False
    steam_failure_logged: bool = False


@dataclass(frozen=True)
class ModCycleOutcome:
    """Result of evaluating one mod for one monitoring cycle.

    Attributes:
        event: The progress event to emit, or None to stay silent (reserved
            for cycles where no report carries information).
        succeeded: The mod completed and must be recorded as downloaded.
        failed: The mod reached a terminal failure and leaves monitoring.

    """

    event: ModProgress | None
    succeeded: bool = False
    failed: bool = False


class ModCycleEvaluator:
    """Evaluate the download phase of each mod for one monitoring cycle.

    The constructing service injects the collaborators this class
    needs: the timeout tracker, the existence checker, the ACF manager,
    the validation service, the per-mod state registry and the service
    helpers that own progress probing, state lookup and failure removal.

    Attributes:
        timeout_tracker: Adaptive timeout tracker consulted by
            :meth:`_mod_timed_out_by_progress`.
        existence_checker: Existence checker used by the files-present
            path.
        acf_manager: Optional ACF manager used to read Steam download
            progress.
        validator: Validation service used by the files-present path.
        _mod_states: Registry of per-mod monitoring states.
        _acf_error_counts: Shared ACF error counters per mod.
        _get_mod_state: Callable returning the state of a mod,
            creating it on first use.
        _remove_failed_mod: Callable removing a failed mod directory.
        _download_in_progress: Callable telling whether a mod download
            is in progress.
        _probe_temp_progress: Callable reading temp-folder progress.
        _progress_phase: Callable mapping observed progress to a
            phase.
        _log_progress_change: Callable telling whether a progress
            change was logged.

    """

    def __init__(
        self,
        timeout_tracker: TimeoutManagementService,
        existence_checker: IModExistenceChecker,
        acf_manager: IACFManager | None,
        validator: ValidationService,
        mod_states: dict[str, ModMonitorState],
        acf_error_counts: dict[str, int],
        get_mod_state: Callable[[str], ModMonitorState],
        remove_failed_mod: Callable[[str, Path], Awaitable[None]],
        download_in_progress: Callable[
            [str, list[Path], dict[str, int], ModMonitorState],
            Awaitable[bool],
        ],
        probe_temp_progress: Callable[
            [str, list[Path], int, ModMonitorState],
            Awaitable[tuple[int, int, int] | None],
        ],
        progress_phase: Callable[[ModMonitorState, int], ModDownloadPhase],
        log_progress_change: Callable[[ModMonitorState, int], bool],
    ) -> None:
        """Initialize the evaluator with its injected dependencies.

        Args:
            timeout_tracker: Adaptive timeout tracker.
            existence_checker: Existence checker.
            acf_manager: ACF manager, or None when ACF is disabled.
            validator: Validation service.
            mod_states: Registry of per-mod monitoring states.
            acf_error_counts: Shared ACF error counters per mod.
            get_mod_state: Callable returning the state of a mod,
                creating it on first use.
            remove_failed_mod: Callable removing a failed mod
                directory.
            download_in_progress: Callable telling whether a mod
                download is in progress.
            probe_temp_progress: Callable reading temp-folder progress.
            progress_phase: Callable mapping observed progress to a
                phase.
            log_progress_change: Callable telling whether a progress
                change was logged.

        """
        self.timeout_tracker = timeout_tracker
        self.existence_checker = existence_checker
        self.acf_manager = acf_manager
        self.validator = validator
        self._mod_states = mod_states
        self._acf_error_counts = acf_error_counts
        self._get_mod_state = get_mod_state
        self._remove_failed_mod = remove_failed_mod
        self._download_in_progress = download_in_progress
        self._probe_temp_progress = probe_temp_progress
        self._progress_phase = progress_phase
        self._log_progress_change = log_progress_change

    def _mod_timed_out_by_progress(
        self,
        mod_id: str,
        mod_sizes: dict[str, int],
        scans: dict[str, ModDirScan],
    ) -> bool:
        """Tell whether the adaptive timeout reached the given mod."""
        current_progress = 0
        total_size = mod_sizes.get(mod_id, 0)
        mod_scan = scans.get(mod_id)
        if mod_scan is not None and total_size > 0:
            current_progress = int((mod_scan.size / total_size) * 100)

        # Steam writes the download into a temporary folder first: the
        # content scan stays empty until the files are moved, so the
        # temp-folder progress must feed the timeout as well.
        state = self._mod_states.get(mod_id)
        temp_progress = state.last_temp_progress if state is not None else None
        if temp_progress is not None:
            current_progress = max(current_progress, temp_progress[2])

        return self.timeout_tracker.should_timeout(mod_id, current_progress)

    async def _stale_acf_timed_out(
        self,
        mod_id: str,
        library_paths: list[Path],
        mod_sizes: dict[str, int],
        now: float,
    ) -> bool:
        """Tell whether a stale-ACF mod must be dropped.

        A stale ACF (reports 100% with no files on disk) is only
        dropped when no download is in progress and the mod has shown
        sustained inactivity.

        Args:
            mod_id: Mod being evaluated.
            library_paths: Steam library paths.
            mod_sizes: Expected sizes per mod ID.
            now: Current timestamp.

        Returns:
            True when the mod must be timed out.

        """
        state = self._get_mod_state(mod_id)
        if state.acf_stale_since is None:
            return False
        stale_duration = now - state.acf_stale_since
        if stale_duration < TimeoutConfig.ACF_STALE_GRACE_PERIOD:
            return False
        # Distinguish the two cases: Steam validating files
        # (temp folder has data) vs Steam ignoring the URL
        # (no temp folder at all).
        download_in_progress = await self._download_in_progress(
            mod_id, library_paths, mod_sizes, state
        )
        no_activity_cycles = state.consecutive_no_activity
        if download_in_progress:
            # Steam is validating/moving files: the ACF is stale
            # but the download is progressing.  Keep monitoring.
            logger.info(
                "Mod %s: ACF is stale but the download is in "
                "progress (%d consecutive cycles without new "
                "files) — Steam is validating/moving files, "
                "keeping the monitoring",
                mod_id,
                no_activity_cycles,
            )
            return False
        # No temp folder activity at all: Steam may be ignoring
        # the URL.  Require sustained inactivity before abandoning.
        if no_activity_cycles < 5:
            logger.debug(
                "Mod %s: ACF is stale but only %d consecutive "
                "cycles without activity — waiting before "
                "concluding",
                mod_id,
                no_activity_cycles,
            )
            return False
        logger.warning(
            f"\u23f0 Stale ACF for {mod_id}: reports 100%% "
            f"but no files on disk for {stale_duration:.0f}s "
            f"(grace={TimeoutConfig.ACF_STALE_GRACE_PERIOD}s, "
            f"{no_activity_cycles} cycles without activity) — "
            f"Steam appears to be ignoring the download URL"
        )
        return True

    async def _evaluate_mod_cycle(
        self,
        mod_id: str,
        mod_path: Path | None,
        scan: ModDirScan,
        total_size: int,
        library_paths: list[Path],
        start_time: float,
        state: ModMonitorState,
        cancellation_token: CancellationToken | None,
    ) -> ModCycleOutcome:
        """Evaluate one mod for the current cycle and pick its phase.

        Exactly one :class:`ModProgress` event is produced per call: the
        reporting path is exhaustive, so a pending mod can never go silent.

        """
        if (
            mod_path is not None
            and scan.exists
            and not scan.is_empty
            and scan.has_files
        ):
            return await self._evaluate_files_present(
                mod_id,
                mod_path,
                scan,
                total_size,
                library_paths,
                start_time,
                state,
                cancellation_token,
            )
        return await self._evaluate_no_files(
            mod_id,
            scan,
            total_size,
            library_paths,
            start_time,
            state,
        )

    async def _evaluate_files_present(
        self,
        mod_id: str,
        mod_path: Path,
        scan: ModDirScan,
        total_size: int,
        library_paths: list[Path],
        start_time: float,
        state: ModMonitorState,
        cancellation_token: CancellationToken | None,
    ) -> ModCycleOutcome:
        """Handle a mod whose directory holds usable files.

        The files may be complete (validation runs) or still arriving
        (Steam is downloading directly into the content folder).
        """
        logger.debug(
            f"\U0001f4c2 Mod {mod_id} found in directory: "
            f"{mod_path} ({scan.file_count} files, {scan.size} bytes)"
        )

        # Determine download status from ACF if available
        acf_downloading = False
        acf_total = 0

        if self.acf_manager is not None:
            try:
                acf_status = await self.acf_manager.get_mod_download_progress(mod_id)
                acf_downloading = (
                    acf_status.get("is_downloading", False) if acf_status else False
                )
                acf_total = acf_status.get("total", 0) if acf_status else 0
            except (KeyError, ValueError, TypeError, OSError) as e:
                self._acf_error_counts[mod_id] = (
                    self._acf_error_counts.get(mod_id, 0) + 1
                )
                logger.warning(
                    f"\u26a0\ufe0f Could not get ACF status for {mod_id} "
                    f"(attempt {self._acf_error_counts[mod_id]}): {e}"
                )
                acf_downloading = False
                acf_total = 0

        # Edge case: Steam may report 0/0 for already-installed mods
        if (
            acf_downloading
            and not acf_total
            and (time.time() - start_time) > 25
            and await self.existence_checker.check_mod_exists(mod_id, library_paths)
        ):
            logger.info(
                f"\u2705 Mod {mod_id} exists physically, Steam reports 0/0: considered complete"
            )
            return ModCycleOutcome(
                event=ModProgress(
                    mod_id=mod_id,
                    phase=ModDownloadPhase.COMPLETED,
                    percent=100,
                    downloaded=total_size,
                    total=total_size,
                ),
                succeeded=True,
            )

        # Still downloading via Steam?  Report the on-disk growth instead of
        # staying silent: files materializing in the content folder are real
        # download activity.
        if acf_downloading:
            progress = (
                min(int((scan.size / total_size) * 100), 99) if total_size > 0 else 0
            )
            logger.debug(
                f"\u23f3 Mod {mod_id} present but Steam still downloading, waiting..."
            )
            return ModCycleOutcome(
                event=ModProgress(
                    mod_id=mod_id,
                    phase=ModDownloadPhase.DOWNLOADING,
                    percent=progress,
                    downloaded=scan.size,
                    total=total_size,
                )
            )

        # Download appears complete: validate
        if not await self.existence_checker.check_mod_exists(mod_id, library_paths):
            # Files are present but the existence checker disagrees: keep
            # reporting the observed growth rather than going silent.
            progress = (
                min(int((scan.size / total_size) * 100), 99) if total_size > 0 else 0
            )
            return ModCycleOutcome(
                event=ModProgress(
                    mod_id=mod_id,
                    phase=ModDownloadPhase.DOWNLOADING,
                    percent=progress,
                    downloaded=scan.size,
                    total=total_size,
                )
            )

        (
            is_valid,
            integrity_msg,
            sha256_hash,
        ) = await self.validator.validate_integrity_async(
            mod_path, total_size, cancellation_token
        )
        if not is_valid:
            # If integrity check fails due to empty download, retry instead of giving up
            if "got 0" in integrity_msg or "(0.0%)" in integrity_msg:
                logger.warning(
                    f"\u26a0\ufe0f Integrity check for {mod_id} shows empty download, retrying..."
                )
                # Don't mark as completed, let it retry in next cycle
                return ModCycleOutcome(
                    event=ModProgress(
                        mod_id=mod_id,
                        phase=ModDownloadPhase.DOWNLOADING,
                        percent=0,
                        downloaded=scan.size,
                        total=total_size,
                    )
                )

            logger.error(f"\u274c Integrity check FAILED for {mod_id}: {integrity_msg}")
            await self._remove_failed_mod(mod_id, mod_path)
            return ModCycleOutcome(
                event=ModProgress(
                    mod_id=mod_id,
                    phase=ModDownloadPhase.INTEGRITY_ERROR,
                    percent=-1,
                    total=total_size,
                ),
                failed=True,
            )

        is_valid_structure, structure_issues = await asyncio.to_thread(
            self.validator.validate_structure, mod_path
        )
        warning_message = ""
        if not is_valid_structure:
            logger.warning(
                f"\u26a0\ufe0f Structure issues for {mod_id}: {structure_issues}"
            )
            warning_message = f"\u26a0 {structure_issues[:60]}"

        if sha256_hash is None:
            logger.error(f"SHA-256 is None for {mod_id}, unexpected")
            return ModCycleOutcome(
                event=ModProgress(
                    mod_id=mod_id,
                    phase=ModDownloadPhase.DOWNLOADING,
                    percent=(
                        min(int((scan.size / total_size) * 100), 99)
                        if total_size > 0
                        else 0
                    ),
                    downloaded=scan.size,
                    total=total_size,
                )
            )

        # Cleanup temp folders
        await asyncio.to_thread(
            self.validator.cleanup_temporary_folders,
            mod_id,
            library_paths,
            self.validator.app_id,
        )

        logger.info(
            f"\u2705 Download completed and validated: {mod_id} "
            f"(SHA-256: {sha256_hash[:16]}...)"
        )
        return ModCycleOutcome(
            event=ModProgress(
                mod_id=mod_id,
                phase=ModDownloadPhase.COMPLETED,
                percent=100,
                downloaded=total_size,
                total=total_size,
                message=warning_message,
            ),
            succeeded=True,
        )

    async def _evaluate_no_files(
        self,
        mod_id: str,
        scan: ModDirScan,
        total_size: int,
        library_paths: list[Path],
        start_time: float,
        state: ModMonitorState,
    ) -> ModCycleOutcome:
        """Report progress while the mod directory holds no usable file.

        Covers every pending state: ACF-reported progress (possibly stale),
        Steam temporary/staging folders, and the pre-activity initializing
        phase.  Always returns an event — this is the reporting path.
        """
        acf_progress = None
        if self.acf_manager is not None:
            try:
                acf_progress = await self.acf_manager.get_mod_download_progress(mod_id)
            except (KeyError, ValueError, TypeError, OSError) as e:
                logger.warning(f"Could not get ACF progress for {mod_id}: {e}")

        if acf_progress and acf_progress.get("total", 0) > 0:
            downloaded = acf_progress.get("downloaded", 0)
            total = acf_progress.get("total", 0)
            progress = acf_progress.get("progress_percent", 0)
            # This branch is only reached while the mod directory
            # holds no file: the download is therefore not
            # complete, whatever the ACF reports.  Completion is
            # still decided by the file validation, so a stale ACF
            # alone never reports more than 99 %.
            acf_reports_full = progress == 100
            if acf_reports_full:
                progress = 99
                phase = ModDownloadPhase.DOWNLOADING
                temp_progress = await self._probe_temp_progress(
                    mod_id, library_paths, total, state
                )
                if temp_progress is not None and temp_progress[0] > 0:
                    # The ACF describes the previous installation;
                    # the real progress comes from Steam's
                    # temporary folders and may reach 100 % once
                    # every expected byte was transferred.
                    downloaded = temp_progress[0]
                    progress = temp_progress[2]
                    phase = self._progress_phase(state, progress)
                else:
                    # No temporary folder: the ACF describes a
                    # previous installation, not the download
                    # being started.  Steam queues the batch and
                    # validates the files it just wrote, so the
                    # download may not have started yet.
                    progress = 0
                    downloaded = 0
                    phase = ModDownloadPhase.WAITING_FOR_STEAM
                if state.acf_stale_since is None:
                    state.acf_stale_since = time.time()
            else:
                phase = ModDownloadPhase.DOWNLOADING
                state.acf_stale_since = None

            if self._log_progress_change(state, progress):
                label = "Stale-ACF" if acf_reports_full else "ACF"
                logger.info(
                    f"\U0001f4ca {label} progress {mod_id}: "
                    f"{progress}% ({downloaded}/{total})"
                )
            return ModCycleOutcome(
                event=ModProgress(
                    mod_id=mod_id,
                    phase=phase,
                    percent=progress,
                    downloaded=downloaded,
                    total=total,
                )
            )

        temp_progress = await self._probe_temp_progress(
            mod_id, library_paths, total_size, state
        )
        if temp_progress:
            downloaded, total, progress = temp_progress
            if self._log_progress_change(state, progress):
                logger.info(
                    f"\U0001f4c1 Temp progress {mod_id}: {progress}% ({downloaded}/{total})"
                )
            return ModCycleOutcome(
                event=ModProgress(
                    mod_id=mod_id,
                    phase=self._progress_phase(state, progress),
                    percent=progress,
                    downloaded=downloaded,
                    total=total,
                )
            )
        if total_size > 0 and scan.exists:
            current_size = scan.size
            progress = int((current_size / total_size) * 100) if total_size > 0 else 0
            return ModCycleOutcome(
                event=ModProgress(
                    mod_id=mod_id,
                    phase=self._progress_phase(state, progress),
                    percent=progress,
                    downloaded=current_size,
                    total=total_size,
                )
            )
        # Steam has not reported any activity yet: tell
        # the user the download is being prepared, then
        # fall back to a neutral pending state.
        if total_size > 0 and time.time() - start_time < INITIALIZING_STATUS_DURATION:
            phase = ModDownloadPhase.INITIALIZING
        else:
            phase = ModDownloadPhase.PENDING
        return ModCycleOutcome(
            event=ModProgress(
                mod_id=mod_id,
                phase=phase,
                percent=0,
                total=total_size,
            )
        )
