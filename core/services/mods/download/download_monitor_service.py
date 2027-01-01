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
from pathlib import Path

from core.config.app_config import TimeoutConfig
from core.interfaces.download_interfaces import IModExistenceChecker, IPathResolver
from core.interfaces.mod_interfaces import IACFManager
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.services.mods.download.mod_cycle_evaluator import (
    ModCycleEvaluator,
    ModCycleOutcome,
    ModDirScan,
    ModMonitorState,
)
from core.services.mods.download.progress_reporter import (
    FINALIZING_PERCENT,
    INSTALL_STABLE_SECONDS,
    REMAINING_TIME_STATUS_THROTTLE_SECONDS,
    TEMP_PROGRESS_PROBE_INTERVAL,
    ProgressReporter,
    ProgressThresholds,
)
from core.services.mods.download.steam_log_state_tracker import (
    NEVER_STARTED_TIMEOUT,
    STEAM_ACK_GRACE_SECONDS,
    STEAM_UNRESPONSIVE_TIMEOUT,
    SteamLogStateTracker,
    SteamLogThresholds,
)
from core.services.mods.download.steam_logs import SteamLogSnapshot
from core.services.mods.download.timeout_management_service import (
    TimeoutManagementService,
)
from core.services.mods.download.validation_service import ValidationService
from core.types.mod_progress import ModDownloadPhase, ModProgress
from core.utils.cancellation import CancellationToken, sleep_with_cancellation
from core.utils.safe_logging import get_safe_logger

# Phases that must never be overridden by a Steam-reported failure.
_TERMINAL_PHASES = frozenset(
    {
        ModDownloadPhase.COMPLETED,
        ModDownloadPhase.FAILED,
        ModDownloadPhase.INTEGRITY_ERROR,
    }
)

logger = get_safe_logger(__name__)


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
        self._progress_reporter = ProgressReporter(
            validator=self.validator,
            thresholds=self._progress_thresholds,
        )
        self._steam_log_tracker = SteamLogStateTracker(
            steam_integration=self.steam_integration,
            get_app_id=self._steam_app_id,
            thresholds=self._steam_log_thresholds,
        )

        self._mod_states: dict[str, ModMonitorState] = {}

        # Track when a mod first showed ACF 100% but no files on disk,
        # so we can detect stale ACF data and trigger a retry sooner.
        # (State now lives in ModMonitorState.acf_stale_since.)

        self._mod_cycle_evaluator = ModCycleEvaluator(
            timeout_tracker=self.timeout_tracker,
            existence_checker=self.existence_checker,
            acf_manager=self.acf_manager,
            validator=self.validator,
            mod_states=self._mod_states,
            acf_error_counts=self._acf_error_counts,
            get_mod_state=self._mod_state,
            remove_failed_mod=self._remove_failed_mod,
            download_in_progress=self._download_in_progress,
            probe_temp_progress=self._probe_temp_progress,
            progress_phase=self._progress_phase,
            log_progress_change=self._log_progress_change,
        )

    def _mod_state(self, mod_id: str) -> ModMonitorState:
        """Return the monitoring state of a mod, creating it if needed."""
        state = self._mod_states.get(mod_id)
        if state is None:
            state = ModMonitorState()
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

        self._steam_log_tracker.reset_session(start_time)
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

    def _update_mod_activity(self, state: ModMonitorState, scan: ModDirScan) -> bool:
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
        state: ModMonitorState,
        has_activity: bool,
        total_size: int,
        steam_snapshot: SteamLogSnapshot | None,
        status_callback: Callable[[str], None] | None,
        mod_progress_callback: Callable[[ModProgress], None] | None,
        timed_out_mods: set[str],
    ) -> None:
        """Handle the Steam-busy heuristics for a mod without activity."""
        self._steam_log_tracker.track_steam_busy(
            mod_id,
            state,
            has_activity,
            total_size,
            steam_snapshot,
            status_callback,
            mod_progress_callback,
            timed_out_mods,
        )

    def _emit_mod_remaining_time(
        self,
        mod_id: str,
        state: ModMonitorState,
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
        return self._mod_cycle_evaluator._mod_timed_out_by_progress(
            mod_id,
            mod_sizes,
            scans,
        )

    async def _stale_acf_timed_out(
        self,
        mod_id: str,
        library_paths: list[Path],
        mod_sizes: dict[str, int],
        now: float,
    ) -> bool:
        """Tell whether a stale-ACF mod must be dropped."""
        return await self._mod_cycle_evaluator._stale_acf_timed_out(
            mod_id,
            library_paths,
            mod_sizes,
            now,
        )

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
        state: ModMonitorState,
        cancellation_token: CancellationToken | None,
    ) -> ModCycleOutcome:
        """Evaluate one mod for the current cycle and pick its phase."""
        return await self._mod_cycle_evaluator._evaluate_mod_cycle(
            mod_id,
            mod_path,
            scan,
            total_size,
            library_paths,
            start_time,
            state,
            cancellation_token,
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
        """Handle a mod whose directory holds usable files."""
        return await self._mod_cycle_evaluator._evaluate_files_present(
            mod_id,
            mod_path,
            scan,
            total_size,
            library_paths,
            start_time,
            state,
            cancellation_token,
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
        """Report progress while the mod directory holds no usable file."""
        return await self._mod_cycle_evaluator._evaluate_no_files(
            mod_id,
            scan,
            total_size,
            library_paths,
            start_time,
            state,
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

    def _progress_thresholds(self) -> ProgressThresholds:
        """Return the progress thresholds from the module tuning values."""
        return ProgressThresholds(
            temp_probe_interval=TEMP_PROGRESS_PROBE_INTERVAL,
            install_stable=INSTALL_STABLE_SECONDS,
            finalizing_percent=FINALIZING_PERCENT,
            remaining_status_throttle=REMAINING_TIME_STATUS_THROTTLE_SECONDS,
        )

    def _steam_app_id(self) -> int:
        """Return the Steam AppID monitored by the validator."""
        return self.validator.app_id

    def _steam_log_thresholds(self) -> SteamLogThresholds:
        """Return the Steam-busy thresholds from the module tuning values."""
        return SteamLogThresholds(
            never_started=NEVER_STARTED_TIMEOUT,
            unresponsive=STEAM_UNRESPONSIVE_TIMEOUT,
            ack_grace=STEAM_ACK_GRACE_SECONDS,
        )

    async def _setup_steam_log_monitor(self, library_paths: list[Path]) -> None:
        """Resolve the Steam log candidates for this session."""
        await self._steam_log_tracker.setup_monitor(library_paths)

    async def current_steam_snapshot(self) -> SteamLogSnapshot | None:
        """Return the latest Steam workshop activity snapshot, if available."""
        return await self._steam_snapshot()

    async def _steam_snapshot(self) -> SteamLogSnapshot | None:
        """Return the latest Steam client activity snapshot, if available."""
        return await self._steam_log_tracker.snapshot()

    @staticmethod
    def _steam_failure_reason(
        snapshot: SteamLogSnapshot | None, mod_id: str
    ) -> str | None:
        """Extract a Steam-reported failure reason for a mod, if any."""
        return SteamLogStateTracker.failure_reason(snapshot, mod_id)

    def _apply_steam_log_state(
        self,
        outcome: ModCycleOutcome,
        event: ModProgress,
        mod_id: str,
        total_size: int,
        state: ModMonitorState,
        snapshot: SteamLogSnapshot | None,
        start_time: float,
        status_callback: Callable[[str], None] | None,
    ) -> tuple[ModCycleOutcome, ModProgress]:
        """Relabel or fail a pending mod from the Steam log snapshot."""
        return self._steam_log_tracker.apply_log_state(
            outcome,
            event,
            mod_id,
            total_size,
            state,
            snapshot,
            start_time,
            status_callback,
        )

    async def _download_in_progress(
        self,
        mod_id: str,
        library_paths: list[Path],
        mod_sizes: dict[str, int],
        state: ModMonitorState,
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

    def _log_progress_change(self, state: ModMonitorState, progress: int) -> bool:
        """Tell whether the progress of a mod changed since the last report."""
        return self._progress_reporter._log_progress_change(state, progress)

    async def _probe_temp_progress(
        self,
        mod_id: str,
        library_paths: list[Path],
        expected_size: int,
        state: ModMonitorState,
    ) -> tuple[int, int, int] | None:
        """Read the download progress from Steam's temporary folders."""
        return await self._progress_reporter._probe_temp_progress(
            mod_id, library_paths, expected_size, state
        )

    @staticmethod
    def _update_install_plateau(
        state: ModMonitorState,
        progress: tuple[int, int, int] | None,
        previous: tuple[int, int, int] | None,
        expected_size: int,
        now: float,
    ) -> float | None:
        """Track how long the temp folder size has been stable at full."""
        return ProgressReporter._update_install_plateau(
            state, progress, previous, expected_size, now
        )

    def _is_installing(self, state: ModMonitorState) -> bool:
        """Whether Steam is finalizing a fully transferred download."""
        return self._progress_reporter._is_installing(state)

    def _progress_phase(self, state: ModMonitorState, percent: int) -> ModDownloadPhase:
        """Return the phase for an in-progress download."""
        return self._progress_reporter._progress_phase(state, percent)

    def _emit_remaining_time(
        self,
        mod_id: str,
        remaining: float,
        state: ModMonitorState,
        status_callback: Callable[[str], None],
    ) -> None:
        """Emit the estimated remaining time, throttled per mod."""
        self._progress_reporter._emit_remaining_time(
            mod_id, remaining, state, status_callback
        )
