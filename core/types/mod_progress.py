"""Typed progress events for the mod download subsystem.

The download monitor evaluates an explicit semantic phase for every mod on
every cycle and reports it through :class:`ModProgress` events.  The phase
carries the meaning; ``status`` exposes the legacy display string so the
coordinator's tuple adapter and existing consumers keep working unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from core.types.mod_download_status import ModDownloadStatus


class ModDownloadPhase(Enum):
    """Semantic phase of a single mod download.

    Attributes:
        PENDING: Steam has not reported any download activity yet.
        INITIALIZING: Steam is preparing the download (no file activity yet).
        WAITING_FOR_STEAM: The ACF still describes a previous installation
            while Steam has not started staging files for this mod.
        VALIDATING: The Steam client is verifying installed files before
            it stages the download.
        PREPARING: A non-download operation step (e.g. deleting local files
            before a repair); ``message`` carries the display text.
        DOWNLOADING: Download or staging activity was observed.
        FINALIZING: The transfer is nearly complete (or complete) but Steam
            has not started moving the files into the content folder yet.
        INSTALLING: The transfer is complete; Steam is verifying the
            files and moving them into the workshop content folder.
        COMPLETED: The mod was validated and installed.
        FAILED: The download did not complete.
        INTEGRITY_ERROR: The downloaded files failed the integrity check.

    """

    PENDING = "pending"
    INITIALIZING = "initializing"
    WAITING_FOR_STEAM = "waiting_for_steam"
    VALIDATING = "validating"
    PREPARING = "preparing"
    DOWNLOADING = "downloading"
    FINALIZING = "finalizing"
    INSTALLING = "installing"
    COMPLETED = "completed"
    FAILED = "failed"
    INTEGRITY_ERROR = "integrity_error"


_PHASE_STATUS: dict[ModDownloadPhase, str] = {
    ModDownloadPhase.PENDING: ModDownloadStatus.PENDING,
    ModDownloadPhase.INITIALIZING: ModDownloadStatus.INITIALIZING,
    ModDownloadPhase.WAITING_FOR_STEAM: ModDownloadStatus.WAITING_FOR_STEAM,
    ModDownloadPhase.VALIDATING: ModDownloadStatus.VERIFYING_FILES,
    ModDownloadPhase.PREPARING: "",
    ModDownloadPhase.DOWNLOADING: ModDownloadStatus.DOWNLOADING,
    ModDownloadPhase.FINALIZING: ModDownloadStatus.FINALIZING,
    ModDownloadPhase.INSTALLING: ModDownloadStatus.INSTALLING,
    ModDownloadPhase.COMPLETED: ModDownloadStatus.COMPLETED,
    ModDownloadPhase.FAILED: ModDownloadStatus.FAILED,
    ModDownloadPhase.INTEGRITY_ERROR: ModDownloadStatus.INTEGRITY_ERROR,
}


@dataclass(frozen=True)
class ModProgress:
    """One progress report for a single mod download.

    Attributes:
        mod_id: Mod the report belongs to.
        phase: Semantic phase of the download.
        percent: Progress percentage (0-100); -1 marks a failure.
        downloaded: Bytes observed so far (0 when unknown).
        total: Expected total bytes (0 when unknown).
        message: Optional display override.  When empty, ``status`` falls
            back to the canonical label of ``phase``.  Used for custom
            warnings (e.g. structure issues) that carry dynamic text.

    """

    mod_id: str
    phase: ModDownloadPhase
    percent: int
    downloaded: int = 0
    total: int = 0
    message: str = ""

    @property
    def status(self) -> str:
        """Display status string: ``message`` when set, else the phase label."""
        return self.message or _PHASE_STATUS[self.phase]

    @property
    def display_text(self) -> str:
        """Text a progress cell should show, or "" to show bytes/percent.

        Custom messages always win; otherwise the canonical status label is
        forwarded for every phase except PENDING and DOWNLOADING, whose text
        is suppressed so the cell can render byte-level progress.
        """
        if self.message:
            return self.message
        if self.phase in (
            ModDownloadPhase.PENDING,
            ModDownloadPhase.DOWNLOADING,
        ):
            return ""
        return self.status
