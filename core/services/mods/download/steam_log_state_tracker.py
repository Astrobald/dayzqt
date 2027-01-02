"""Steam Log State Tracker Module.

Collaborator of :class:`DownloadMonitorService` handling the Steam client
logs: resolving the log candidates of a session, probing the client's
workshop activity, and applying that activity to the progress events of
the monitored mods (failure relabelling, verification relabelling,
acknowledgement warning, delay notification and Steam-busy timeouts).

Classes:
    SteamLogThresholds: Thresholds driving the Steam-busy and
        acknowledgement heuristics.
    SteamLogStateTracker: Probes the Steam logs and applies their state to
        the monitoring cycle.

Note:
    The tracker is pure logic with injected dependencies — no Qt — and the
    service delegates to it, so every decision stays testable without a
    monitoring loop.

"""

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from core.i18n import _
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.services.mods.download.mod_cycle_evaluator import (
    ModCycleOutcome,
    ModMonitorState,
)
from core.services.mods.download.steam_logs import SteamLogMonitor, SteamLogSnapshot
from core.types.mod_progress import ModDownloadPhase, ModProgress
from core.utils.safe_logging import get_safe_logger

# Duration without any download activity after which a Steam client that
# never acknowledged the request is considered unresponsive.
STEAM_UNRESPONSIVE_TIMEOUT = 300.0

# A cold-started Steam client swallows the first download URL for a while
# and may spend tens of seconds in its initial file verification before
# creating the first temporary folder.  Declaring the URL lost early lets
# the coordinator re-issue it, but the threshold must leave Steam enough
# time to start on its own.
NEVER_STARTED_TIMEOUT = 45.0

# Delay after the session start before warning that Steam never
# acknowledged the download request in its workshop log.
STEAM_ACK_GRACE_SECONDS = 90.0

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

logger = get_safe_logger(__name__)


@dataclass(frozen=True)
class SteamLogThresholds:
    """Thresholds driving the Steam-busy and acknowledgement heuristics.

    Attributes:
        never_started: Seconds without activity after which a mod Steam
            never acknowledged is dropped so the coordinator re-issues the
            trigger.
        unresponsive: Seconds without activity after which the mod is
            aborted as a Steam that does not respond.
        ack_grace: Seconds after the session start before warning that
            Steam never acknowledged the download request.

    """

    never_started: float = NEVER_STARTED_TIMEOUT
    unresponsive: float = STEAM_UNRESPONSIVE_TIMEOUT
    ack_grace: float = STEAM_ACK_GRACE_SECONDS


class SteamLogStateTracker:
    """Probe the Steam logs and apply their state to the monitoring cycle.

    Attributes:
        steam_integration: Steam integration locating the client logs, or
            None to keep the feature disabled.
        delay_notified: Whether the postponed-update status was already
            reported for the current session.

    """

    def __init__(
        self,
        steam_integration: ISteamIntegrationService | None,
        get_app_id: Callable[[], int],
        thresholds: Callable[[], SteamLogThresholds] | None = None,
    ) -> None:
        """Initialize the tracker with its injected dependencies.

        Args:
            steam_integration: Steam integration used to locate the client
                logs, or None to keep the feature disabled.
            get_app_id: Callable returning the monitored Steam AppID.
            thresholds: Callable returning the thresholds of the busy
                heuristics; the module values are read on every call when
                omitted.

        """
        self.steam_integration = steam_integration
        self._get_app_id = get_app_id
        self._thresholds = thresholds if thresholds is not None else SteamLogThresholds
        self._steam_log_monitor: SteamLogMonitor | None = None
        self._session_started_at: float | None = None
        self.delay_notified = False

    def reset_session(self, started_at: float) -> None:
        """Start a new monitoring session.

        Args:
            started_at: Timestamp at which the session started.

        """
        self._session_started_at = started_at
        self.delay_notified = False

    async def setup_monitor(self, library_paths: list[Path]) -> None:
        """Resolve the Steam log candidates for this session.

        The client writes its logs under ``<steam install>/logs/``; the
        default library root is usually the install dir itself, so library
        paths are probed too.  Any failure leaves the feature disabled: the
        tracker then stays silent and the service reports download activity
        only.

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
        except (
            AttributeError,
            OSError,
            OverflowError,
            RuntimeError,
            TypeError,
            ValueError,
        ) as e:
            logger.debug(f"Steam log monitor unavailable: {e}")

    async def snapshot(self) -> SteamLogSnapshot | None:
        """Return the latest Steam client activity snapshot, if available.

        Returns:
            The snapshot, or None when no monitor was set up, the session
            never started, or the probe fails (the feature then stays
            silent).

        """
        monitor = self._steam_log_monitor
        started = self._session_started_at
        if monitor is None or started is None:
            return None
        try:
            return await asyncio.to_thread(monitor.probe, self._get_app_id(), started)
        except (
            AttributeError,
            OSError,
            OverflowError,
            RuntimeError,
            TypeError,
            ValueError,
        ) as e:
            logger.debug(f"Steam log probe failed: {e}")
            return None

    @staticmethod
    def failure_reason(snapshot: SteamLogSnapshot | None, mod_id: str) -> str | None:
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

    def apply_log_state(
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
            reason = self.failure_reason(snapshot, mod_id)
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
            ack_grace = self._thresholds().ack_grace
            if (
                snapshot is not None
                and not snapshot.job_started
                and mod_id not in snapshot.acked_mods
                and time.time() - start_time >= ack_grace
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
            and not self.delay_notified
            and status_callback is not None
        ):
            self.delay_notified = True
            status_callback(_("Steam postponed the next workshop update"))

        return outcome, event

    def track_steam_busy(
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
        """Handle the Steam-busy heuristics for a mod without activity.

        While the mod shows no download activity, a busy Steam client
        (no temp folder for a while) is reported once, and a mod that was
        never acknowledged within ``NEVER_STARTED_TIMEOUT`` or that makes
        Steam unresponsive within ``STEAM_UNRESPONSIVE_TIMEOUT`` is marked
        as timed out.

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
        if has_activity:
            state.steam_busy_since = None
            state.steam_busy_logged = False
            return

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
        thresholds = self._thresholds()
        steam_acked = steam_snapshot is not None and mod_id in steam_snapshot.acked_mods
        if (
            not state.ever_had_activity
            and not steam_acked
            and busy_duration >= thresholds.never_started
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
        if busy_duration >= thresholds.unresponsive:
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
