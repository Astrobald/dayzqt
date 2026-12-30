"""Canonical download status identifiers shared by the download subsystem.

The coordinator, the monitor service and the user interface exchange status
strings through the progress callbacks.  Defining the identifiers in a single
place removes the duplicated literals and the fragile substring matching that
was previously needed to recognise an error.
"""

from __future__ import annotations

from core.i18n import _


class ModDownloadStatus:
    """Canonical status identifiers emitted during a mod download.

    Attributes:
        PENDING: Steam has not reported any download activity yet.
        INITIALIZING: Steam is preparing the download (no file activity yet).
        WAITING_FOR_STEAM: The ACF still describes a previous installation
            while Steam is busy with the other mods of the batch.
        VERIFYING_FILES: The Steam client is verifying installed files
            before it stages the download.
        DOWNLOADING: The download is in progress.
        FINALIZING: The download is at its final percent; the last bytes
            may still be written or Steam has not started moving the
            files into the content folder yet.
        INSTALLING: The bytes are transferred; Steam is verifying and
            moving the files into the workshop content folder.
        COMPLETED: The download finished and the mod was validated.
        FAILED: The download did not complete.
        INTEGRITY_ERROR: The downloaded files failed the integrity check.
        STRUCTURE_WARNING: The downloaded files are present but their
            structure raised issues.

    """

    PENDING = "Pending"
    INITIALIZING = "Initializing Steam download..."
    WAITING_FOR_STEAM = "Waiting for Steam..."
    VERIFYING_FILES = "Steam is verifying installed files..."
    DOWNLOADING = "Downloading"
    FINALIZING = "Finalizing..."
    INSTALLING = "Installing..."
    COMPLETED = "Completed"
    FAILED = "Download failed"
    INTEGRITY_ERROR = "Integrity Error"
    STRUCTURE_WARNING = "Structure issues"

    @staticmethod
    def is_failure(status: str) -> bool:
        """Whether the status reports a failure.

        Args:
            status: Status string emitted by the download subsystem.

        Returns:
            True when the status denotes a failure.

        """
        return status in (
            ModDownloadStatus.FAILED,
            ModDownloadStatus.INTEGRITY_ERROR,
        )


def translate_download_status(status: str) -> str:
    """Translate a canonical mod download status for display.

    ``ModDownloadStatus`` labels are English msgids defined in core for
    logic matching; this maps them to the active locale. Custom progress
    messages (free-form ``ModProgress.message`` text) pass through
    unchanged.

    Args:
        status: Status string emitted by the download subsystem.

    Returns:
        The translated label, or ``status`` itself when it is not a
        canonical download status.

    """
    translations = {
        ModDownloadStatus.PENDING: _("Pending"),
        ModDownloadStatus.INITIALIZING: _("Initializing Steam download..."),
        ModDownloadStatus.WAITING_FOR_STEAM: _("Waiting for Steam..."),
        ModDownloadStatus.VERIFYING_FILES: _("Steam is verifying installed files..."),
        ModDownloadStatus.DOWNLOADING: _("Downloading"),
        ModDownloadStatus.FINALIZING: _("Finalizing..."),
        ModDownloadStatus.INSTALLING: _("Installing..."),
        ModDownloadStatus.COMPLETED: _("Completed"),
        ModDownloadStatus.FAILED: _("Download failed"),
        ModDownloadStatus.INTEGRITY_ERROR: _("Integrity Error"),
        ModDownloadStatus.STRUCTURE_WARNING: _("Structure issues"),
    }
    return translations.get(status, status)
