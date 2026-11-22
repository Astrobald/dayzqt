"""Tests for the canonical mod download status identifiers."""

from core.types.mod_download_status import ModDownloadStatus


class TestModDownloadStatus:
    """Tests for ModDownloadStatus."""

    def test_identifiers_are_stable(self) -> None:
        """The identifiers are the ones exchanged with the user interface."""
        assert ModDownloadStatus.PENDING == "Pending"
        assert ModDownloadStatus.INITIALIZING == "Initializing Steam download..."
        assert ModDownloadStatus.DOWNLOADING == "Downloading"
        assert ModDownloadStatus.COMPLETED == "Completed"
        assert ModDownloadStatus.FAILED == "Download failed"
        assert ModDownloadStatus.INTEGRITY_ERROR == "Integrity Error"

    def test_is_failure_detects_the_error_statuses(self) -> None:
        """Only the failure statuses are reported as failures."""
        assert ModDownloadStatus.is_failure(ModDownloadStatus.FAILED) is True
        assert ModDownloadStatus.is_failure(ModDownloadStatus.INTEGRITY_ERROR) is True
        assert ModDownloadStatus.is_failure(ModDownloadStatus.DOWNLOADING) is False
        assert ModDownloadStatus.is_failure(ModDownloadStatus.COMPLETED) is False
        assert ModDownloadStatus.is_failure(ModDownloadStatus.PENDING) is False
