"""Qt-free per-mod download state machine for the launch progress panel.

Tracks each mod's log phase (started/finished), side flags (error/warning)
and download timing window, and turns ``ModProgress`` events into log lines
plus progress-bar updates.  Rendering (log widget, progress bar) stays in
``LaunchProgressPanel``.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from core.i18n import _
from core.types.mod_download_status import translate_download_status
from core.types.mod_progress import ModDownloadPhase, ModProgress

from .mod_info_manager import ModInfoManager


@dataclass
class ModProgressUpdate:
    """Outcome of processing one ``ModProgress`` event.

    Attributes:
        log_lines: Translated log lines to append, in order.
        bar_value: Progress bar value (0-100) to display, or None when the
            bar should keep its current value.
        bar_text: Text to display inside the progress bar, or None.

    """

    log_lines: list[str] = field(default_factory=list)
    bar_value: int | None = None
    bar_text: str | None = None


_QUEUE_PHASES = (
    ModDownloadPhase.PENDING,
    ModDownloadPhase.INITIALIZING,
    ModDownloadPhase.WAITING_FOR_STEAM,
    ModDownloadPhase.VALIDATING,
    ModDownloadPhase.PREPARING,
)

_TRANSFER_PHASES = (
    ModDownloadPhase.DOWNLOADING,
    ModDownloadPhase.FINALIZING,
    ModDownloadPhase.INSTALLING,
)


class ModDownloadTracker:
    """Per-mod download state machine driven by ``ModProgress`` events.

    State is tracked per ``mod_id`` (not per status) so a mod is logged
    exactly once on start and once on completion regardless of the
    intermediate phases it goes through.
    """

    def __init__(self) -> None:
        """Initialize empty per-mod tracking state."""
        self.names: dict[str, str] = {}
        self.phases: dict[str, str] = {}
        self.side_flags: dict[str, set[str]] = {}
        # Per-mod download timing: (perf_counter, percent) captured when the
        # mod's first active progress event arrives. The ETA is computed from
        # this window so earlier mods' elapsed time does not inflate it.
        self.download_start: dict[str, tuple[float, float]] = {}
        self.downloaded_size: int = 0
        self.downloaded_count: int = 0

    def reset(self) -> None:
        """Clear all tracked state for a new launch preparation."""
        self.names.clear()
        self.phases.clear()
        self.side_flags.clear()
        self.download_start.clear()
        self.downloaded_size = 0
        self.downloaded_count = 0

    @staticmethod
    def classify(progress: ModProgress) -> str:
        """Map a typed progress event to a coarse logging category.

        The phase carries the semantics; ``message`` only refines the
        warning case (structure issues arrive as COMPLETED events with a
        warning-sign marker).  Returns one of: ``"error"``, ``"warning"``,
        ``"done"``, ``"active"`` or ``"other"``.
        """
        if progress.phase in (
            ModDownloadPhase.FAILED,
            ModDownloadPhase.INTEGRITY_ERROR,
        ):
            return "error"
        if "\u26a0" in progress.message:
            return "warning"
        if progress.phase == ModDownloadPhase.COMPLETED:
            return "done"
        if progress.phase in _QUEUE_PHASES or progress.phase in _TRANSFER_PHASES:
            return "active"
        return "other"

    def process(self, progress: ModProgress) -> ModProgressUpdate:
        """Fold one ``ModProgress`` event into the tracked state.

        Args:
            progress: The progress event emitted by the download subsystem.

        Returns:
            A :class:`ModProgressUpdate` describing the log lines and the
            progress-bar update to display.

        """
        mod_name = self.names.setdefault(
            progress.mod_id, _("Mod {}").format(progress.mod_id)
        )
        category = self.classify(progress)
        flags = self.side_flags.setdefault(progress.mod_id, set())
        update = ModProgressUpdate()

        if category == "error":
            if "error" not in flags:
                update.log_lines.append(
                    _("\u274c Error with {}: {}").format(
                        mod_name, translate_download_status(progress.status)
                    )
                )
                flags.add("error")
            return update

        if category == "warning":
            if "warning" not in flags:
                update.log_lines.append(
                    _("\u26a0\ufe0f Warning for {}: {}").format(
                        mod_name, translate_download_status(progress.status)
                    )
                )
                flags.add("warning")
            return update

        phase = self.phases.get(progress.mod_id)

        if category == "done":
            if phase != "finished":
                size_str = (
                    ModInfoManager.format_size(progress.total)
                    if progress.total > 0
                    else ""
                )
                suffix = f" ({size_str})" if size_str else ""
                update.log_lines.append(
                    _("\u2705 Completed: {}{}").format(mod_name, suffix)
                )
                if phase in (None, "started", "pending"):
                    self.downloaded_count += 1
                    if progress.total > 0:
                        self.downloaded_size += progress.total
                self.phases[progress.mod_id] = "finished"
            return update

        if category == "active":
            queue_state = progress.phase in _QUEUE_PHASES
            if queue_state:
                # Steam has not started moving bytes: the mod waits in
                # queue. Track it as pending so the run summary can tell
                # queued mods apart from ones that actually transferred.
                # A started or finished mod never regresses to pending.
                if phase is None:
                    self.phases[progress.mod_id] = "pending"
                return update
            elif phase in (None, "pending"):
                # First transfer activity for this mod: announce the
                # download and fix the ETA baseline.
                size_str = (
                    ModInfoManager.format_size(progress.total)
                    if progress.total > 0
                    else _("Unknown size")
                )
                update.log_lines.append(
                    _("\u2b07\ufe0f {} ({})").format(mod_name, size_str)
                )
                self.phases[progress.mod_id] = "started"
                self.download_start[progress.mod_id] = (
                    time.perf_counter(),
                    progress.percent,
                )
            else:
                # DOWNLOADING/INSTALLIZING on an already started mod: rebase
                # the window the first time real progress arrives so queue
                # wait time is not counted in the ETA.
                start = self.download_start.get(progress.mod_id)
                if start is not None and not start[1] and progress.percent > 0:
                    self.download_start[progress.mod_id] = (
                        time.perf_counter(),
                        progress.percent,
                    )
            update.bar_value, update.bar_text = self.bar_update(
                progress.mod_id,
                mod_name,
                progress.percent,
                progress.downloaded,
                progress.total,
            )
        return update

    def bar_update(
        self,
        mod_id: str,
        mod_name: str,
        progress: int,
        current_size: int,
        total_size: int,
    ) -> tuple[int, str]:
        """Compute the progress-bar value and text for an active mod.

        Args:
            mod_id: Identifier of the mod being downloaded.
            mod_name: Display name of the mod.
            progress: Download percentage reported by the subsystem.
            current_size: Bytes downloaded so far.
            total_size: Expected total size in bytes (0 when unknown).

        Returns:
            A ``(value, text)`` tuple; ``value`` is clamped to 0-100.

        """
        value = max(0, min(progress, 100))
        if total_size > 0:
            downloaded = ModInfoManager.format_size(current_size)
            total = ModInfoManager.format_size(total_size)
            eta_str = ""
            # Rate is measured over the current mod's own window: the first
            # active event fixes the baseline percent, so time spent on
            # previous mods or non-download phases does not skew the ETA.
            start = self.download_start.get(mod_id)
            if start is not None:
                start_time, start_percent = start
                elapsed = time.perf_counter() - start_time
                percent_delta = value - start_percent
                if elapsed > 0.5 and percent_delta > 0 and value < 100:
                    pct_per_sec = percent_delta / elapsed
                    remaining_secs = (100 - value) / pct_per_sec
                    if remaining_secs < 60:
                        eta_str = _(" · ~{}s left").format(int(remaining_secs))
                    else:
                        eta_str = _(" · ~{}m {}s left").format(
                            int(remaining_secs // 60), int(remaining_secs % 60)
                        )
            text = _("\U0001f4e5 {} {}/{} · {}%{}").format(
                mod_name, downloaded, total, value, eta_str
            )
        else:
            text = _("\U0001f4e5 {} · {}%").format(mod_name, value)
        return value, text


__all__ = ["ModDownloadTracker", "ModProgressUpdate"]
