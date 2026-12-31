"""Download Monitor Service Module.

This service monitors the progress of sequential mod downloads by polling
Steam's download state and validating completed downloads. It coordinates
with TimeoutManagementService and ValidationService.

Classes:
    DownloadMonitorService: Monitors downloads with adaptive timeout and validation.
    ModDirScan: Snapshot of a mod directory collected in a single walk.
    ModProgress: Typed progress event emitted once per mod per cycle.

Note:
    Every monitoring cycle evaluates an explicit :class:`ModDownloadPhase`
    for each pending mod and emits exactly one :class:`ModProgress` event —
    no branch may skip the report while the mod is still pending.

"""

import asyncio
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from core.config.app_config import TimeoutConfig
from core.i18n import _
from core.interfaces.download_interfaces import IModExistenceChecker, IPathResolver
from core.interfaces.mod_interfaces import IACFManager
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.services.mods.download.steam_logs import (
    SteamLogMonitor,
    SteamLogSnapshot,
)
from core.services.mods.download.timeout_management_service import (
    TimeoutManagementService,
)
from core.services.mods.download.validation_service import ValidationService
from core.types.mod_progress import ModDownloadPhase, ModProgress
from core.utils.cancellation import CancellationToken, sleep_with_cancellation
from core.utils.safe_logging import get_safe_logger

REMAINING_TIME_STATUS_THROTTLE_SECONDS = 5.0
INITIALIZING_STATUS_DURATION = 30.0
TEMP_PROGRESS_PROBE_INTERVAL = 1.0
INSTALL_STABLE_SECONDS = 5.0
FINALIZING_PERCENT = 99
STEAM_UNRESPONSIVE_TIMEOUT = 300.0
# A cold-started Steam client swallows the first download URL for a while
# and may spend tens of seconds in its initial file verification before
# creating the first temporary folder.  Declaring the URL lost early lets
# the coordinator re-issue it, but the threshold must leave Steam enough
# time to start on its own.
NEVER_STARTED_TIMEOUT = 45.0

# Phases during which the Steam client may still be verifying installed
# files before it stages the download; INSTALLING and later phases already
# mean the transfer happened, so they are never relabelled.
_PRE_DOWNLOAD_PHASES = frozenset(
    {
        ModDownloadPhase.PENDING,
        ModDownloadPhase.INITIALIZING,
        ModDownloadPhase.WAITING_FOR_STEAM,
        ModDownloadPhase.DOWNLOADING,
    }
)

# Phases that must never be overridden by a Steam-reported failure.
_TERMINAL_PHASES = frozenset(
    {
        ModDownloadPhase.COMPLETED,
        ModDownloadPhase.FAILED,
        ModDownloadPhase.INTEGRITY_ERROR,
    }
)

# Delay after the session start before warning that Steam never
# acknowledged the download request in its workshop log.
STEAM_ACK_GRACE_SECONDS = 90.0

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
class _ModMonitorState:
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
class _ModCycleOutcome:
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


class DownloadMonitorService:
    """Service for monitoring active mod downloads with adaptive timeouts.

    Responsibilities:
    - Evaluate the download phase of each mod every cycle
    - Emit one typed progress event per pending mod per cycle
    - Check file existence when download appears complete
    - Validate integrity and structure via ValidationService
    - Cleanup temporary folders after successful download
    - Handle cancellation and timeouts
    """

    def __init__(
        self,
        existence_checker: IModExistenceChecker,
        path_resolver: IPathResolver,
        timeout: float | None = None,
        acf_manager: IACFManager | None = None,
        steam_integration: ISteamIntegrationService | None = None,
        validator: ValidationService | None = None,
        timeout_tracker: TimeoutManagementService | None = None,
    ):
        """Initialize the download monitor.

        Args:
            existence_checker: Service to check mod existence
            path_resolver: Service to resolve mod paths
            timeout: Global timeout in seconds (uses MOD_DOWNLOAD_MAXIMUM if None)
            acf_manager: Optional ACF manager for Steam download progress
            steam_integration: Optional Steam integration service used to
                locate the client's ``content_log.txt`` and report when the
                client is verifying installed files before staging a download
            validator: Optional validation service; a default instance is
                created when omitted
            timeout_tracker: Optional timeout tracker; a default instance is
                created when omitted

        """
        self.existence_checker = existence_checker
        self.path_resolver = path_resolver
        self.timeout = (
            timeout if timeout is not None else TimeoutConfig.MOD_DOWNLOAD_MAXIMUM
        )
        self.acf_manager = acf_manager
        self.steam_integration = steam_integration
        self.timeout_tracker = (
            timeout_tracker
            if timeout_tracker is not None
            else TimeoutManagementService()
        )
        self.validator = validator if validator is not None else ValidationService()
        self._acf_error_counts: dict[str, int] = {}
        self._steam_log_monitor: SteamLogMonitor | None = None
        self._session_started_at: float | None = None
        self._delay_notified: bool = False

        self._mod_states: dict[str, _ModMonitorState] = {}

        # Track when a mod first showed ACF 100% but no files on disk,
        # so we can detect stale ACF data and trigger a retry sooner.
        # (State now lives in _ModMonitorState.acf_stale_since.)

    def _mod_state(self, mod_id: str) -> _ModMonitorState:
        """Return the monitoring state of a mod, creating it if needed."""
        state = self._mod_states.get(mod_id)
        if state is None:
            state = _ModMonitorState()
            self._mod_states[mod_id] = state
        return state

    async def monitor_downloads(
        self,
        mod_ids: list[str],
        library_paths: list[Path],
        mod_sizes: dict[str, int],
        status_callback: Callable[[str], None] | None = None,
        mod_progress_callback: Callable[[ModProgress], None] | None = None,
        cancellation_token: CancellationToken | None = None,
        deadline: float | None = None,
    ) -> list[str]:
        """Monitor downloads until completion, timeout, or cancellation.

        Args:
            mod_ids: List of mod IDs being downloaded
            library_paths: Steam library paths
            mod_sizes: Expected sizes per mod ID
            status_callback: General status update callback
            mod_progress_callback: Per-mod progress callback receiving one
                :class:`ModProgress` event per pending mod per cycle
            cancellation_token: Optional cancellation token
            deadline: Optional absolute timestamp (``time.time()`` based) after
                which the session stops.  When omitted, the session lasts at
                most ``self.timeout`` seconds.

        Returns:
            List of successfully downloaded mod IDs

        """
        start_time = time.time()
        session_deadline = (
            deadline if deadline is not None else start_time + self.timeout
        )
        mods_to_monitor: set[str] = set(mod_ids)
        successfully_downloaded: list[str] = []

        # Early return: no library paths means we cannot monitor anything
        if not library_paths:
            logger.warning(
                f"\u26a0\ufe0f No library paths provided for monitoring {len(mod_ids)} mods, returning empty"
            )
            return successfully_downloaded

        self._session_started_at = start_time
        self._delay_notified = False
        await self._setup_steam_log_monitor(library_paths)

        # Setup adaptive timeout tracking
        for mod_id in mod_ids:
            total_size = mod_sizes.get(mod_id, 0)
            self.timeout_tracker.setup_mod_timeout(mod_id, total_size)

        logger.info(
            f"Starting download monitoring for {len(mod_ids)} mods with adaptive timeouts"
        )

        return await self._monitor_session(
            mod_ids=mod_ids,
            library_paths=library_paths,
            mod_sizes=mod_sizes,
            status_callback=status_callback,
            mod_progress_callback=mod_progress_callback,
            cancellation_token=cancellation_token,
            start_time=start_time,
            session_deadline=session_deadline,
            mods_to_monitor=mods_to_monitor,
            successfully_downloaded=successfully_downloaded,
        )

    async def _monitor_session(
        self,
        mod_ids: list[str],
        library_paths: list[Path],
        mod_sizes: dict[str, int],
        status_callback: Callable[[str], None] | None,
        mod_progress_callback: Callable[[ModProgress], None] | None,
        cancellation_token: CancellationToken | None,
        start_time: float,
        session_deadline: float,
        mods_to_monitor: set[str],
        successfully_downloaded: list[str],
    ) -> list[str]:
        """Run the monitoring loop until completion, timeout, or cancellation."""
        while time.time() < session_deadline:
            # Check cancellation
            if cancellation_token is not None and cancellation_token.is_cancelled:
                self._log_cancellation(
                    start_time, mods_to_monitor, successfully_downloaded
                )
                return successfully_downloaded

            if not await self._monitor_cycle(
                library_paths=library_paths,
                mod_sizes=mod_sizes,
                status_callback=status_callback,
                mod_progress_callback=mod_progress_callback,
                cancellation_token=cancellation_token,
                start_time=start_time,
                mods_to_monitor=mods_to_monitor,
                successfully_downloaded=successfully_downloaded,
            ):
                return successfully_downloaded

        # Clean up state for all monitored mods
        for _mid in set(mod_ids):
            self._mod_states.pop(_mid, None)
            ValidationService.cleanup_throttle_state(_mid)

        # Session deadline reached
        if mods_to_monitor:
            logger.error(
                f"Global timeout reached. Failed to download mods: {mods_to_monitor}"
            )
        return successfully_downloaded

    async def _monitor_cycle(
        self,
        library_paths: list[Path],
        mod_sizes: dict[str, int],
        status_callback: Callable[[str], None] | None,
        mod_progress_callback: Callable[[ModProgress], None] | None,
        cancellation_token: CancellationToken | None,
        start_time: float,
        mods_to_monitor: set[str],
        successfully_downloaded: list[str],
    ) -> bool:
        """Process one cycle and report whether the session continues."""
        completed_this_cycle: set[str] = set()
        scans: dict[str, ModDirScan] = {}
        timed_out_mods: set[str] = set()
        steam_snapshot = await self._steam_snapshot()

        for mod_id in list(mods_to_monitor):
            await self._process_mod(
                mod_id=mod_id,
                library_paths=library_paths,
                mod_sizes=mod_sizes,
                status_callback=status_callback,
                mod_progress_callback=mod_progress_callback,
                cancellation_token=cancellation_token,
                start_time=start_time,
                steam_snapshot=steam_snapshot,
                scans=scans,
                timed_out_mods=timed_out_mods,
                completed_this_cycle=completed_this_cycle,
                mods_to_monitor=mods_to_monitor,
                successfully_downloaded=successfully_downloaded,
            )

        # Update completed set and check adaptive timeouts
        elapsed = time.time() - start_time
        mods_to_monitor -= completed_this_cycle
        for _cid in completed_this_cycle:
            self._mod_states.pop(_cid, None)
            ValidationService.cleanup_throttle_state(_cid)

        for mod_id in mods_to_monitor:
            if self._mod_timed_out_by_progress(mod_id, mod_sizes, scans):
                timed_out_mods.add(mod_id)

        # Detect stale ACF: mods reporting 100% but no files on disk
        # for longer than ACF_STALE_GRACE_PERIOD
        now = time.time()
        for mod_id in list(mods_to_monitor):
            if await self._stale_acf_timed_out(mod_id, library_paths, mod_sizes, now):
                timed_out_mods.add(mod_id)

        if timed_out_mods:
            logger.warning(
                f"\u23f0 Adaptive timeout reached for mods: {timed_out_mods}"
            )
            for timed_out_mod in timed_out_mods:
                self.timeout_tracker.remove_mod(timed_out_mod)
                self._mod_states.pop(timed_out_mod, None)
            mods_to_monitor -= timed_out_mods

        if not mods_to_monitor:
            return False

        # ── Adaptive polling backoff ──────────────────────────────────────
        # When Steam is busy (no temp folder for >30 s) → 5 s, since
        # Steam won't start the download any sooner.
        any_steam_busy = any(
            state.steam_busy_since is not None
            and time.time() - state.steam_busy_since >= 30.0
            for state in (self._mod_states.get(m) for m in mods_to_monitor)
            if state is not None
        )
        if any_steam_busy:
            backoff = 5.0
        else:
            backoff = 0.5 if elapsed < 60 else 1 if elapsed < 300 else 2
        if not await sleep_with_cancellation(backoff, cancellation_token):
            self._log_cancellation(start_time, mods_to_monitor, successfully_downloaded)
            return False
        return True

    async def _process_mod(
        self,
        mod_id: str,
        library_paths: list[Path],
        mod_sizes: dict[str, int],
        status_callback: Callable[[str], None] | None,
        mod_progress_callback: Callable[[ModProgress], None] | None,
        cancellation_token: CancellationToken | None,
        start_time: float,
        steam_snapshot: SteamLogSnapshot | None,
        scans: dict[str, ModDirScan],
        timed_out_mods: set[str],
        completed_this_cycle: set[str],
        mods_to_monitor: set[str],
        successfully_downloaded: list[str],
    ) -> None:
        """Evaluate and report the current cycle of one mod."""
        state = self._mod_state(mod_id)
        mod_path = await self.path_resolver.resolve_mod_path(mod_id, library_paths)
        total_size = mod_sizes.get(mod_id, 0)
        scan = await asyncio.to_thread(self._scan_mod_dir, mod_path)
        scans[mod_id] = scan

        has_activity = self._update_mod_activity(state, scan)

        # Detect whether Steam is busy (no temp folder for a while)
        self._track_steam_busy(
            mod_id=mod_id,
            state=state,
            has_activity=has_activity,
            total_size=total_size,
            steam_snapshot=steam_snapshot,
            status_callback=status_callback,
            mod_progress_callback=mod_progress_callback,
            timed_out_mods=timed_out_mods,
        )

        self._emit_mod_remaining_time(mod_id, state, status_callback)

        outcome = await self._evaluate_mod_cycle(
            mod_id=mod_id,
            mod_path=mod_path,
            scan=scan,
            total_size=total_size,
            library_paths=library_paths,
            start_time=start_time,
            state=state,
            cancellation_token=cancellation_token,
        )
        event = outcome.event
        if event is not None and event.phase not in _TERMINAL_PHASES:
            outcome, event = self._apply_steam_log_state(
                outcome,
                event,
                mod_id,
                total_size,
                state,
                steam_snapshot,
                start_time,
                status_callback,
            )
        if event is not None and mod_progress_callback is not None:
            mod_progress_callback(event)
        if outcome.succeeded:
            successfully_downloaded.append(mod_id)
        if outcome.succeeded or outcome.failed:
            completed_this_cycle.add(mod_id)
            self.timeout_tracker.remove_mod(mod_id)
            state.acf_stale_since = None
            if outcome.failed:
                mods_to_monitor.discard(mod_id)

    def _update_mod_activity(self, state: _ModMonitorState, scan: ModDirScan) -> bool:
        """Update the inactivity counters for a mod directory snapshot.

        Growth of the content directory counts as activity too: Steam can
        write files directly into the content folder without any temporary
        or staging data to probe.

        Args:
            state: Monitoring state of the mod.
            scan: Directory snapshot of the mod.

        Returns:
            True when the cycle counts as download activity.

        """
        temp_progress = state.last_temp_progress
        content_grew = scan.size > state.last_content_size
        state.last_content_size = scan.size
        has_activity = content_grew or (
            temp_progress is not None and temp_progress[0] > 0
        )
        if has_activity:
            state.consecutive_no_activity = 0
            state.ever_had_activity = True
        else:
            state.consecutive_no_activity += 1
        return has_activity

    def _track_steam_busy(
        self,
        mod_id: str,
        state: _ModMonitorState,
        has_activity: bool,
        total_size: int,
        steam_snapshot: SteamLogSnapshot | None,
        status_callback: Callable[[str], None] | None,
        mod_progress_callback: Callable[[ModProgress], None] | None,
        timed_out_mods: set[str],
    ) -> None:
        """Handle the Steam-busy heuristics for a mod without activity.

        While the mod shows no download activity, a busy Steam client
        (no temp folder for a while) is reported once, and a mod that
        was never acknowledged within ``NEVER_STARTED_TIMEOUT`` or
        that makes Steam unresponsive within
        ``STEAM_UNRESPONSIVE_TIMEOUT`` is marked as timed out.

        Args:
            mod_id: Mod being evaluated.
            state: Monitoring state of the mod.
            has_activity: Whether the cycle counted as activity.
            total_size: Expected size of the mod.
            steam_snapshot: Latest Steam log snapshot, or None.
            status_callback: General status callback.
            mod_progress_callback: Per-mod progress callback.
            timed_out_mods: Set collecting mods to drop.

        """
        if not has_activity:
            if state.steam_busy_since is None:
                state.steam_busy_since = time.time()
            busy_duration = time.time() - state.steam_busy_since
            if busy_duration >= 30.0 and not state.steam_busy_logged:
                logger.info(
                    f"\u23f3 Mod {mod_id}: Steam appears busy "
                    f"(validating/reorganizing files) - no download "
                    f"activity for {busy_duration:.0f}s"
                )
                state.steam_busy_logged = True
                if mod_progress_callback is not None:
                    mod_progress_callback(
                        ModProgress(
                            mod_id=mod_id,
                            phase=ModDownloadPhase.WAITING_FOR_STEAM,
                            percent=0,
                            total=total_size,
                        )
                    )
            steam_acked = (
                steam_snapshot is not None and mod_id in steam_snapshot.acked_mods
            )
            if (
                not state.ever_had_activity
                and not steam_acked
                and busy_duration >= NEVER_STARTED_TIMEOUT
            ):
                logger.info(
                    f"\u23f3 Mod {mod_id}: no download activity "
                    f"{busy_duration:.0f}s after trigger — "
                    f"treating the download URL as lost"
                )
                if status_callback is not None:
                    status_callback(
                        _(
                            "\u26a0\ufe0f Mod {} has not started "
                            "downloading — re-issuing the "
                            "download trigger"
                        ).format(mod_id)
                    )
                timed_out_mods.add(mod_id)
            if busy_duration >= STEAM_UNRESPONSIVE_TIMEOUT:
                logger.error(
                    f"\u23f0 Mod {mod_id}: Steam did not respond for "
                    f"{busy_duration:.0f}s - aborting. Steam may be "
                    f"stuck or the download URL was not processed."
                )
                if status_callback is not None:
                    status_callback(
                        _(
                            "\u26a0\ufe0f Mod {}: Steam did not respond "
                            "after {:.0f} min - aborting"
                        ).format(mod_id, busy_duration / 60)
                    )
                if mod_progress_callback is not None:
                    mod_progress_callback(
                        ModProgress(
                            mod_id=mod_id,
                            phase=ModDownloadPhase.FAILED,
                            percent=-1,
                            total=total_size,
                        )
                    )
                timed_out_mods.add(mod_id)
        else:
            state.steam_busy_since = None
            state.steam_busy_logged = False

    def _emit_mod_remaining_time(
        self,
        mod_id: str,
        state: _ModMonitorState,
        status_callback: Callable[[str], None] | None,
    ) -> None:
        """Emit the estimated remaining time for a mod, throttled per mod."""
        remaining = self.timeout_tracker.get_remaining_time(mod_id)
        if remaining and status_callback is not None:
            self._emit_remaining_time(mod_id, remaining, state, status_callback)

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
        state = self._mod_state(mod_id)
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

    def _log_cancellation(
        self,
        start_time: float,
        mods_to_monitor: set[str],
        successfully_downloaded: list[str],
    ) -> None:
        """Log that the monitoring session was cancelled."""
        elapsed = time.time() - start_time
        completed = len(successfully_downloaded)
        pending = len(mods_to_monitor)
        logger.warning(
            f"\u26d4 Monitoring cancelled after {elapsed:.1f}s - "
            f"{completed}/{completed + pending} mods completed, {pending} pending"
        )

    async def _evaluate_mod_cycle(
        self,
        mod_id: str,
        mod_path: Path | None,
        scan: ModDirScan,
        total_size: int,
        library_paths: list[Path],
        start_time: float,
        state: _ModMonitorState,
        cancellation_token: CancellationToken | None,
    ) -> _ModCycleOutcome:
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
        state: _ModMonitorState,
        cancellation_token: CancellationToken | None,
    ) -> _ModCycleOutcome:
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
            return _ModCycleOutcome(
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
            return _ModCycleOutcome(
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
            return _ModCycleOutcome(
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
                return _ModCycleOutcome(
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
            return _ModCycleOutcome(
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
            return _ModCycleOutcome(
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
        return _ModCycleOutcome(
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
        state: _ModMonitorState,
    ) -> _ModCycleOutcome:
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
            return _ModCycleOutcome(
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
            return _ModCycleOutcome(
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
            return _ModCycleOutcome(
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
        return _ModCycleOutcome(
            event=ModProgress(
                mod_id=mod_id,
                phase=phase,
                percent=0,
                total=total_size,
            )
        )

    async def _remove_failed_mod(self, mod_id: str, mod_path: Path) -> None:
        """Delete a mod directory that failed the integrity check.

        The corrupt directory is removed — along with the mod's ACF entry
        when an ACF manager is available — so the next download attempt sees
        the mod as missing and downloads it again instead of reporting the
        corrupt files as already present.

        Args:
            mod_id: Mod whose directory failed validation.
            mod_path: Directory of the mod on disk.

        """
        try:
            await asyncio.to_thread(shutil.rmtree, mod_path)
        except OSError as e:
            logger.error(
                f"\u274c Failed to remove corrupt mod directory {mod_path}: {e}"
            )
            return
        logger.info(
            f"\U0001f5d1\ufe0f Removed corrupt directory of mod {mod_id} "
            "for re-download"
        )
        if self.acf_manager is not None:
            try:
                await asyncio.to_thread(
                    self.acf_manager.remove_mods_from_acf_only, [mod_id]
                )
            except (OSError, RuntimeError, TypeError, ValueError) as e:
                logger.warning(
                    f"\u26a0\ufe0f Could not remove mod {mod_id} from the ACF "
                    f"file: {e}"
                )

    @staticmethod
    def _scan_mod_dir(mod_path: Path | None) -> ModDirScan:
        """Collect a mod directory snapshot in a single filesystem walk.

        Args:
            mod_path: Directory of the mod, or None when it cannot be resolved.

        Returns:
            The :class:`ModDirScan` snapshot of the directory tree.

        """
        if mod_path is None or not mod_path.exists():
            return ModDirScan(exists=False, entry_count=0, file_count=0, size=0)

        entry_count = 0
        file_count = 0
        size = 0
        for entry in mod_path.glob("**/*"):
            entry_count += 1
            try:
                if not entry.is_file():
                    continue
                file_count += 1
                size += int(entry.stat().st_size)
            except (OSError, TypeError, ValueError):
                logger.debug("Could not stat %s during mod directory scan", entry)

        return ModDirScan(
            exists=True,
            entry_count=entry_count,
            file_count=file_count,
            size=size,
        )

    async def _setup_steam_log_monitor(self, library_paths: list[Path]) -> None:
        """Resolve the Steam log candidates for this session.

        The client writes its logs under ``<steam install>/logs/``; the
        default library root is usually the install dir itself, so library
        paths are probed too.  Any failure leaves the feature disabled: the
        monitor keeps reporting download activity only.

        Args:
            library_paths: Steam library roots of the current session.

        """
        self._steam_log_monitor = None
        if self.steam_integration is None:
            return
        try:
            roots: list[Path] = []
            steam_path = await self.steam_integration.find_steam_path()
            if steam_path is not None:
                roots.append(steam_path)
            roots.extend(library_paths)
            self._steam_log_monitor = SteamLogMonitor(
                content_log_paths=[root / "logs" / "content_log.txt" for root in roots],
                workshop_log_paths=[
                    root / "logs" / "workshop_log.txt" for root in roots
                ],
            )
        except Exception as e:  # optional probe: never break monitoring
            logger.debug(f"Steam log monitor unavailable: {e}")

    async def current_steam_snapshot(self) -> SteamLogSnapshot | None:
        """Return the latest Steam workshop activity snapshot, if available."""
        return await self._steam_snapshot()

    async def _steam_snapshot(self) -> SteamLogSnapshot | None:
        """Return the latest Steam client activity snapshot, if available.

        Returns:
            The snapshot, or None when no Steam integration is wired or the
            probe fails (the feature then stays silent).

        """
        monitor = self._steam_log_monitor
        started = self._session_started_at
        if monitor is None or started is None:
            return None
        try:
            return await asyncio.to_thread(
                monitor.probe, self.validator.app_id, started
            )
        except Exception as e:  # optional probe: never break monitoring
            logger.debug(f"Steam log probe failed: {e}")
            return None

    @staticmethod
    def _steam_failure_reason(
        snapshot: SteamLogSnapshot | None, mod_id: str
    ) -> str | None:
        """Extract a Steam-reported failure reason for a mod, if any.

        A per-item ``Download item N result`` failure wins over the
        app-level job result; ``Update canceled`` entries are deliberately
        ignored because Steam retries cancelled updates internally.

        Args:
            snapshot: Latest Steam log snapshot, or None.
            mod_id: Mod being evaluated.

        Returns:
            The failure reason, or None when Steam reported no failure.

        """
        if snapshot is None:
            return None
        if mod_id in snapshot.failed_mods:
            return snapshot.failed_mods[mod_id]
        return snapshot.job_failure

    def _apply_steam_log_state(
        self,
        outcome: _ModCycleOutcome,
        event: ModProgress,
        mod_id: str,
        total_size: int,
        state: _ModMonitorState,
        snapshot: SteamLogSnapshot | None,
        start_time: float,
        status_callback: Callable[[str], None] | None,
    ) -> tuple[_ModCycleOutcome, ModProgress]:
        """Relabel or fail a pending mod from the Steam log snapshot.

        Steam-reported failures produce an early FAILED outcome so the
        coordinator can retry instead of waiting for the unresponsive
        timeout.  While the client verifies installed files, pre-download
        phases are relabelled VALIDATING — but only while observed bytes
        stay near zero, so a real transfer is never masked.  A mod that is
        never acknowledged by the client logs a warning once the grace
        period elapses.

        Args:
            outcome: Cycle outcome produced by the phase evaluation.
            event: Its progress event.
            mod_id: Mod being evaluated.
            total_size: Expected size of the mod.
            state: Monitoring state of the mod.
            snapshot: Latest Steam log snapshot, or None.
            start_time: Session start timestamp.
            status_callback: General status callback.

        Returns:
            The possibly replaced ``(outcome, event)`` pair.

        """
        if snapshot is not None:
            reason = self._steam_failure_reason(snapshot, mod_id)
            if reason is not None:
                if not state.steam_failure_logged:
                    logger.warning(
                        f"\u274c Mod {mod_id}: Steam reported a download "
                        f"failure: {reason}"
                    )
                    state.steam_failure_logged = True
                failed_event = ModProgress(
                    mod_id=mod_id,
                    phase=ModDownloadPhase.FAILED,
                    percent=-1,
                    total=total_size,
                    message=_("Steam download error: {}").format(reason),
                )
                return (
                    replace(outcome, event=failed_event, failed=True),
                    failed_event,
                )

            if (
                event.phase in _PRE_DOWNLOAD_PHASES
                and snapshot.verifying
                and event.percent <= 1
            ):
                if not state.verifying_logged:
                    logger.info(
                        f"\U0001f50d Mod {mod_id}: Steam client is "
                        "verifying installed files before staging "
                        "the download"
                    )
                    state.verifying_logged = True
                return outcome, replace(event, phase=ModDownloadPhase.VALIDATING)

        if event.phase in _PRE_DOWNLOAD_PHASES:
            state.verifying_logged = False
            if (
                snapshot is not None
                and not snapshot.job_started
                and mod_id not in snapshot.acked_mods
                and time.time() - start_time >= STEAM_ACK_GRACE_SECONDS
                and not state.ack_warned
            ):
                state.ack_warned = True
                logger.warning(
                    f"\u26a0\ufe0f Mod {mod_id}: Steam never acknowledged "
                    "the download request in its workshop log"
                )
                if status_callback:
                    status_callback(
                        _(
                            "Mod {}: Steam has not acknowledged the download request"
                        ).format(mod_id)
                    )

        if (
            snapshot is not None
            and snapshot.delayed
            and not self._delay_notified
            and status_callback is not None
        ):
            self._delay_notified = True
            status_callback(_("Steam postponed the next workshop update"))

        return outcome, event

    async def _download_in_progress(
        self,
        mod_id: str,
        library_paths: list[Path],
        mod_sizes: dict[str, int],
        state: _ModMonitorState,
    ) -> bool:
        """Tell whether a download is currently running for a mod.

        Steam downloads the files into a temporary folder and only moves them
        to the content folder at the very end.  A mod whose ACF entry is stale
        (it still describes the previous installation) therefore shows an
        empty content folder while the download is in progress.

        Args:
            mod_id: Mod being monitored.
            library_paths: Steam library paths.
            mod_sizes: Expected sizes per mod ID.
            state: Monitoring state of the mod.

        Returns:
            True when a temporary folder holds downloaded data.

        """
        progress = await self._probe_temp_progress(
            mod_id, library_paths, mod_sizes.get(mod_id, 0), state
        )
        return progress is not None and progress[0] > 0

    def _log_progress_change(self, state: _ModMonitorState, progress: int) -> bool:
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

    async def _probe_temp_progress(
        self,
        mod_id: str,
        library_paths: list[Path],
        expected_size: int,
        state: _ModMonitorState,
    ) -> tuple[int, int, int] | None:
        """Read the download progress from Steam's temporary folders.

        The probe is throttled: it only hits the filesystem every
        ``TEMP_PROGRESS_PROBE_INTERVAL`` seconds per mod and reuses the last
        result in between.  The probe only carries information while Steam has
        not reported the download yet, so a slower probe costs nothing.

        Args:
            mod_id: Mod being monitored.
            library_paths: Steam library paths.
            expected_size: Expected download size of the mod.
            state: Monitoring state of the mod.

        Returns:
            Tuple of (downloaded bytes, total bytes, progress percent), or None
            when no temporary folder holds data yet.

        """
        now = time.time()
        if now - state.last_temp_probe_time < TEMP_PROGRESS_PROBE_INTERVAL:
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
        state: _ModMonitorState,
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

    def _is_installing(self, state: _ModMonitorState) -> bool:
        """Whether Steam is finalizing a fully transferred download.

        Args:
            state: Monitoring state of the mod.

        Returns:
            True when the temp folder size has been stable at the expected
            size for at least ``INSTALL_STABLE_SECONDS``.

        """
        return (
            state.temp_plateau_since is not None
            and time.time() - state.temp_plateau_since >= INSTALL_STABLE_SECONDS
        )

    def _progress_phase(
        self, state: _ModMonitorState, percent: int
    ) -> ModDownloadPhase:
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
        if percent >= FINALIZING_PERCENT:
            return ModDownloadPhase.FINALIZING
        return ModDownloadPhase.DOWNLOADING

    def _emit_remaining_time(
        self,
        mod_id: str,
        remaining: float,
        state: _ModMonitorState,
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
        if now - state.last_remaining_status_time < (
            REMAINING_TIME_STATUS_THROTTLE_SECONDS
        ):
            return
        state.last_remaining_status_time = now
        mins = int(remaining // 60)
        secs = int(remaining % 60)
        status_callback(_("Mod {}: ~{}m {}s remaining").format(mod_id, mins, secs))
