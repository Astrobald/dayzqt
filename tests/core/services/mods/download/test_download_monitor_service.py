"""
Tests unitaires pour DownloadMonitorService.
"""

import asyncio
import logging
import time
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest

from core.config.app_config import TimeoutConfig
from core.services.mods.download.download_monitor_service import (
    DownloadMonitorService,
)
from core.services.mods.download.mod_cycle_evaluator import ModDirScan
from core.services.mods.download.timeout_management_service import (
    TimeoutManagementService,
)
from core.services.mods.download.validation_service import ValidationService
from core.types.mod_download_status import ModDownloadStatus
from core.types.mod_progress import ModDownloadPhase, ModProgress
from core.utils.cancellation import CancellationToken


class TestDownloadMonitorService:
    """Tests for DownloadMonitorService."""

    @pytest.fixture
    def existence_checker(self) -> Mock:
        checker = Mock()
        checker.check_mod_exists = AsyncMock(return_value=False)
        return checker

    @pytest.fixture
    def path_resolver(self) -> Mock:
        resolver = Mock()
        resolver.resolve_mod_path = AsyncMock(return_value=None)
        return resolver

    @pytest.fixture
    def acf_manager(self) -> Mock:
        manager = Mock()
        manager.get_mod_download_progress = AsyncMock(return_value=None)
        return manager

    @pytest.fixture
    def monitor(
        self, existence_checker: Mock, path_resolver: Mock, acf_manager: Mock
    ) -> DownloadMonitorService:
        return DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=300.0,
            acf_manager=acf_manager,
        )

    @pytest.fixture
    def monitor_no_acf(
        self, existence_checker: Mock, path_resolver: Mock
    ) -> DownloadMonitorService:
        return DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=300.0,
            acf_manager=None,
        )

    @pytest.fixture
    def mod_ids(self) -> list[str]:
        return ["12345", "67890"]

    @pytest.fixture
    def library_paths(self, tmp_path: Path) -> list[Path]:
        return [tmp_path / "steam" / "steamapps"]

    @pytest.fixture
    def mod_sizes(self) -> dict[str, int]:
        return {"12345": 1000, "67890": 2000}

    def test_initialization(self, monitor_no_acf: DownloadMonitorService) -> None:
        assert monitor_no_acf.existence_checker is not None
        assert monitor_no_acf.path_resolver is not None
        assert monitor_no_acf.timeout == 300.0
        assert monitor_no_acf.acf_manager is None
        assert isinstance(monitor_no_acf.timeout_tracker, TimeoutManagementService)
        assert isinstance(monitor_no_acf.validator, ValidationService)

    def test_initialization_with_acf(self, monitor: DownloadMonitorService) -> None:
        assert monitor.acf_manager is not None

    @pytest.mark.asyncio
    async def test_monitor_downloads_returns_empty_on_cancellation(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        mod_ids: list[str],
        library_paths: list[Path],
        mod_sizes: dict[str, int],
    ) -> None:
        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=300.0,
            acf_manager=None,
        )
        cancel_token = CancellationToken()
        cancel_token.cancel()

        result = await monitor.monitor_downloads(
            mod_ids, library_paths, mod_sizes, None, None, cancel_token
        )
        assert result == []

    @pytest.mark.asyncio
    async def test_monitor_downloads_mid_download_cancellation_is_prompt(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        mod_ids: list[str],
        library_paths: list[Path],
        mod_sizes: dict[str, int],
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Cancelling during monitoring aborts promptly, not at the deadline."""
        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=300.0,
            acf_manager=None,
        )
        token = CancellationToken()
        task = asyncio.create_task(
            monitor.monitor_downloads(
                mod_ids, library_paths, mod_sizes, None, None, token
            )
        )
        await asyncio.sleep(0.3)
        token.cancel()
        with caplog.at_level(
            logging.WARNING,
            logger="core.services.mods.download.download_monitor_service",
        ):
            result = await asyncio.wait_for(task, timeout=5)
        assert result == []
        assert "Monitoring cancelled" in caplog.text

    @pytest.mark.asyncio
    async def test_current_steam_snapshot_without_log_monitor(self) -> None:
        """Snapshot delegates to the log probe (None when not wired)."""
        monitor = DownloadMonitorService(
            existence_checker=Mock(),
            path_resolver=Mock(),
            timeout=300.0,
            acf_manager=None,
        )
        assert await monitor.current_steam_snapshot() is None

    @pytest.mark.asyncio
    async def test_monitor_downloads_no_library_paths(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        mod_ids: list[str],
        mod_sizes: dict[str, int],
    ) -> None:
        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=300.0,
            acf_manager=None,
        )
        monitor.validator.validate_integrity_async = AsyncMock(  # type: ignore[method-assign]
            return_value=(False, "Hash mismatch", None)
        )
        monitor.validator.cleanup_temporary_folders = Mock()  # type: ignore[method-assign]

        result = await monitor.monitor_downloads(
            mod_ids, [], mod_sizes, None, None, None
        )
        assert result == []

    @pytest.mark.asyncio
    async def test_monitor_downloads_tracks_timeouts(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        mod_ids: list[str],
        library_paths: list[Path],
        mod_sizes: dict[str, int],
        tmp_path: Path,
    ) -> None:
        # Setup valid mod directories with content so existence_checker gets called
        mods_base = tmp_path / "mods"
        mods_base.mkdir(parents=True)
        for mod_id in mod_ids:
            mod_dir = mods_base / mod_id
            mod_dir.mkdir(parents=True)
            (mod_dir / "dummy.txt").write_bytes(b"test data")

        async def resolve_side_effect(mod_id: str, libs: list[Path]) -> Path:
            return mods_base / mod_id

        path_resolver.resolve_mod_path = AsyncMock(side_effect=resolve_side_effect)

        existence_checker.check_mod_exists.return_value = False
        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=2.0,
            acf_manager=None,
        )

        result = await monitor.monitor_downloads(
            mod_ids, library_paths, mod_sizes, None, None, None
        )

        assert result == []
        assert existence_checker.check_mod_exists.call_count > 5

    @pytest.mark.asyncio
    async def test_monitor_downloads_validates_integrity(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        library_paths: list[Path],
        tmp_path: Path,
    ) -> None:
        """Test that a mod is successfully validated and completed."""
        mod_id = "12345"
        mod_ids = [mod_id]
        mod_sizes = {mod_id: 1000}
        mod_path = (
            library_paths[0] / "steamapps" / "workshop" / "content" / "221100" / mod_id
        )
        mod_path.mkdir(parents=True)
        (mod_path / "addons").mkdir(parents=True)
        (mod_path / "addons" / "test.pbo").write_bytes(b"a" * 1000)

        path_resolver.resolve_mod_path.return_value = mod_path
        existence_checker.check_mod_exists.side_effect = [False, True]

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=300.0,
            acf_manager=None,
        )
        monitor.validator.validate_integrity_async = AsyncMock(  # type: ignore[method-assign]
            return_value=(True, "Valid", "abc123")
        )
        monitor.validator.cleanup_temporary_folders = Mock()  # type: ignore[method-assign]

        result = await monitor.monitor_downloads(
            mod_ids, library_paths, mod_sizes, None, None, None
        )

        assert mod_id in result
        monitor.validator.validate_integrity_async.assert_called_once_with(
            mod_path, mod_sizes[mod_id], None
        )
        monitor.validator.cleanup_temporary_folders.assert_called_once_with(
            mod_id, library_paths, 221100
        )

    @pytest.mark.asyncio
    async def test_monitor_downloads_handles_validation_failure(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        library_paths: list[Path],
        tmp_path: Path,
    ) -> None:
        """Test that a mod failing validation is not added to results."""
        mod_id = "12345"
        mod_ids = [mod_id]
        mod_sizes = {mod_id: 1000}
        mod_path = (
            library_paths[0] / "steamapps" / "workshop" / "content" / "221100" / mod_id
        )
        mod_path.mkdir(parents=True)
        (mod_path / "addons").mkdir(parents=True)
        (mod_path / "addons" / "test.pbo").parent.mkdir(parents=True, exist_ok=True)
        (mod_path / "addons" / "test.pbo").write_bytes(b"a" * 1000)

        path_resolver.resolve_mod_path.return_value = mod_path
        existence_checker.check_mod_exists.side_effect = [False, True]

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=300.0,
            acf_manager=None,
        )
        monitor.validator.validate_integrity_async = AsyncMock(  # type: ignore[method-assign]
            return_value=(False, "Hash mismatch", None)
        )
        monitor.validator.cleanup_temporary_folders = Mock()  # type: ignore[method-assign]

        result = await monitor.monitor_downloads(
            mod_ids, library_paths, mod_sizes, None, None, None
        )

        assert mod_id not in result
        monitor.validator.validate_integrity_async.assert_called_once()

    @pytest.mark.asyncio
    async def test_adaptive_timeout_triggers_reset(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        mod_ids: list[str],
        library_paths: list[Path],
        mod_sizes: dict[str, int],
        tmp_path: Path,
    ) -> None:
        mod_id = mod_ids[0]
        lib_path = library_paths[0]
        mod_path = lib_path / "steamapps" / "workshop" / "content" / "221100" / mod_id
        mod_path.mkdir(parents=True)

        path_resolver.resolve_mod_path.return_value = mod_path
        existence_checker.check_mod_exists.return_value = True

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=300.0,
            acf_manager=None,
        )
        monitor.validator = ValidationService()
        monitor.validator.validate_integrity_async = AsyncMock(  # type: ignore[method-assign]
            return_value=(True, "Valid", "abc123")
        )
        monitor.validator.cleanup_temporary_folders = Mock()  # type: ignore[method-assign]
        monitor.timeout_tracker.setup_mod_timeout(mod_id, mod_sizes[mod_id])

        # First call: 0% progress
        should_timeout_1 = monitor.timeout_tracker.should_timeout(mod_id, 0)
        assert not should_timeout_1

        # Second call: 15% progress -> should reset and not timeout
        should_timeout_2 = monitor.timeout_tracker.should_timeout(mod_id, 15)
        assert not should_timeout_2

        new_info = monitor.timeout_tracker.get_timeout_info(mod_id)
        assert new_info is not None
        assert new_info.last_progress == 15

    def test_temp_progress_counts_toward_adaptive_timeout(
        self, monitor: DownloadMonitorService
    ) -> None:
        """Temp-folder progress must feed the timeout: the content
        directory stays empty while Steam downloads into its staging
        folder, so a content-only progress would never reset the
        timeout and kill healthy downloads."""
        mod_id = "12345"
        total_size = 1000
        monitor.timeout_tracker.setup_mod_timeout(mod_id, total_size)
        info = monitor.timeout_tracker.mod_timeouts[mod_id]
        info.start_time = time.time() - info.timeout - 1.0

        # 50% reported by the temp-folder probe, empty content dir.
        state = monitor._mod_state(mod_id)
        state.last_temp_progress = (500, total_size, 50)
        assert (
            monitor._mod_timed_out_by_progress(mod_id, {mod_id: total_size}, {})
            is False
        )

        # No temp progress and no content: the timeout applies once
        # the inactivity window has elapsed again.
        state.last_temp_progress = None
        info.start_time = time.time() - info.timeout - 1.0
        assert (
            monitor._mod_timed_out_by_progress(mod_id, {mod_id: total_size}, {}) is True
        )

    @pytest.mark.asyncio
    async def test_early_stage_initializing_message(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """Early stage (no activity yet) reports that Steam is preparing."""
        mod_id = "test_mod"

        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        progress_calls: list[ModProgress] = []

        def fake_cb(progress: ModProgress) -> None:
            progress_calls.append(progress)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.3,
            acf_manager=None,
        )

        result = await monitor.monitor_downloads(
            [mod_id], [tmp_path], {mod_id: 1000}, None, fake_cb, None
        )
        assert result == []
        initializing_calls = [
            c for c in progress_calls if c.status == ModDownloadStatus.INITIALIZING
        ]
        assert len(initializing_calls) >= 1
        assert all(call.percent == 0 for call in initializing_calls)

    @pytest.mark.asyncio
    async def test_status_callback_with_remaining_time(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        mod_ids: list[str],
        library_paths: list[Path],
        mod_sizes: dict[str, int],
    ) -> None:
        """Lines 146-150: status_callback receives remaining time when mod tracked."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        status_calls: list[str] = []

        def status_cb(msg: str) -> None:
            status_calls.append(msg)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.5,
            acf_manager=None,
        )

        result = await monitor.monitor_downloads(
            mod_ids, library_paths, mod_sizes, status_cb, None, None
        )
        assert result == []
        assert len(status_calls) > 0
        assert "remaining" in status_calls[0]

    @pytest.mark.asyncio
    async def test_no_files_in_directory_throttled_log(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """Lines 157-165: Directory exists with only subdirs (no files) triggers throttled debug log."""
        mod_id = "test_mod"
        mod_path = tmp_path / "mods" / mod_id
        mod_path.mkdir(parents=True)
        (mod_path / "subdir").mkdir()

        path_resolver.resolve_mod_path = AsyncMock(return_value=mod_path)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.5,
            acf_manager=None,
        )

        result = await monitor.monitor_downloads(
            [mod_id], [tmp_path], {mod_id: 1000}, None, None, None
        )
        assert result == []

    @pytest.mark.asyncio
    async def test_no_files_still_reports_progress(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """A directory with entries but no files must still emit progress.

        Steam creates the mod directory skeleton (empty subdirs) long before
        the files are committed.  The monitor must keep reporting progress
        (initializing/pending or temp-folder bytes) instead of going silent.
        """
        mod_id = "test_mod"
        mod_path = tmp_path / "mods" / mod_id
        mod_path.mkdir(parents=True)
        (mod_path / "addons").mkdir()

        path_resolver.resolve_mod_path = AsyncMock(return_value=mod_path)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        progress_calls: list[ModProgress] = []

        def progress_cb(progress: ModProgress) -> None:
            progress_calls.append(progress)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.5,
            acf_manager=None,
        )

        result = await monitor.monitor_downloads(
            [mod_id], [tmp_path], {mod_id: 1000}, None, progress_cb, None
        )
        assert result == []
        assert len(progress_calls) >= 1
        statuses = {call.status for call in progress_calls}
        assert statuses <= {
            ModDownloadStatus.INITIALIZING,
            ModDownloadStatus.PENDING,
            ModDownloadStatus.DOWNLOADING,
        }

    @pytest.mark.asyncio
    @pytest.mark.parametrize("dir_state", ["missing", "empty", "skeleton"])
    async def test_contract_pending_mod_emits_typed_progress(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
        dir_state: str,
    ) -> None:
        """Contract: a pending mod emits typed ModProgress events.

        Whatever the on-disk state (no directory, empty directory, or a
        skeleton of empty subdirectories), every report must be a
        :class:`ModProgress` carrying a valid :class:`ModDownloadPhase` —
        never a silent cycle and never a raw status string.
        """
        mod_id = "test_mod"
        mod_path = tmp_path / "mods" / mod_id
        if dir_state != "missing":
            mod_path.mkdir(parents=True)
        if dir_state == "skeleton":
            (mod_path / "addons").mkdir()

        path_resolver.resolve_mod_path = AsyncMock(return_value=mod_path)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        events: list[ModProgress] = []

        def progress_cb(progress: ModProgress) -> None:
            events.append(progress)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.5,
            acf_manager=None,
        )

        result = await monitor.monitor_downloads(
            [mod_id], [tmp_path], {mod_id: 1000}, None, progress_cb, None
        )
        assert result == []
        assert len(events) >= 1
        for event in events:
            assert isinstance(event, ModProgress)
            assert event.mod_id == mod_id
            assert isinstance(event.phase, ModDownloadPhase)
            assert event.phase in (
                ModDownloadPhase.PENDING,
                ModDownloadPhase.INITIALIZING,
                ModDownloadPhase.WAITING_FOR_STEAM,
                ModDownloadPhase.DOWNLOADING,
            )
            assert event.percent == 0 or 0 < event.percent <= 100
            # The legacy status string exposed to the tuple adapter must
            # always resolve to a non-empty display label.
            assert isinstance(event.status, str) and event.status

    @pytest.mark.asyncio
    async def test_contract_partial_files_report_downloading(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """Contract: files present but download not finished → DOWNLOADING."""
        mod_id = "test_mod"
        mod_path = tmp_path / "mods" / mod_id
        mod_path.mkdir(parents=True)
        (mod_path / "partial.pbo").write_bytes(b"x" * 500)

        path_resolver.resolve_mod_path = AsyncMock(return_value=mod_path)
        # The mod is not complete yet: Steam still reports it downloading.
        existence_checker.check_mod_exists = AsyncMock(return_value=False)
        acf_manager = Mock()
        acf_manager.get_mod_download_progress = AsyncMock(
            return_value={
                "is_downloading": True,
                "downloaded": 0,
                "total": 1000,
            }
        )

        events: list[ModProgress] = []

        def progress_cb(progress: ModProgress) -> None:
            events.append(progress)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.5,
            acf_manager=acf_manager,
        )

        result = await monitor.monitor_downloads(
            [mod_id], [tmp_path], {mod_id: 1000}, None, progress_cb, None
        )
        assert result == []
        assert events
        assert all(event.phase == ModDownloadPhase.DOWNLOADING for event in events)
        assert all(event.downloaded == 500 for event in events)

    @pytest.mark.asyncio
    async def test_acf_error_handling(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """Lines 182-191: ACF status fetch error increments error count and logs warning."""
        mod_id = "test_mod"
        mod_path = tmp_path / "mods" / mod_id
        mod_path.mkdir(parents=True)
        (mod_path / "test.pbo").write_bytes(b"data")

        path_resolver.resolve_mod_path = AsyncMock(return_value=mod_path)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        acf_manager = Mock()
        acf_manager.get_mod_download_progress = AsyncMock(
            side_effect=KeyError("missing_key")
        )

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.5,
            acf_manager=acf_manager,
        )

        result = await monitor.monitor_downloads(
            [mod_id], [tmp_path], {mod_id: 1000}, None, None, None
        )
        assert result == []
        assert monitor._acf_error_counts[mod_id] >= 1

    @pytest.mark.asyncio
    async def test_steam_reports_0_0_mod_exists_physically(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """Lines 193-208: Steam 0/0 edge case with physical existence marks mod complete."""
        mod_id = "test_mod"
        mod_path = tmp_path / "mods" / mod_id
        mod_path.mkdir(parents=True)
        (mod_path / "test.pbo").write_bytes(b"data" * 250)

        path_resolver.resolve_mod_path = AsyncMock(return_value=mod_path)
        existence_checker.check_mod_exists = AsyncMock(return_value=True)

        acf_manager = Mock()
        acf_manager.get_mod_download_progress = AsyncMock(
            return_value={"is_downloading": True, "total": 0, "downloaded": 0}
        )

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=300.0,
            acf_manager=acf_manager,
        )

        time_values = [0.0] + [30.0] * 500
        with patch(
            "core.services.mods.download.download_monitor_service.time.time",
            side_effect=time_values,
        ):
            result = await monitor.monitor_downloads(
                [mod_id], [tmp_path], {mod_id: 1000}, None, None, None
            )
        assert mod_id in result

    @pytest.mark.asyncio
    async def test_still_downloading_via_steam(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """Lines 210-215: ACF reports active download (total > 0) → mod waits."""
        mod_id = "test_mod"
        mod_path = tmp_path / "mods" / mod_id
        mod_path.mkdir(parents=True)
        (mod_path / "test.pbo").write_bytes(b"data")

        path_resolver.resolve_mod_path = AsyncMock(return_value=mod_path)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        acf_manager = Mock()
        acf_manager.get_mod_download_progress = AsyncMock(
            return_value={"is_downloading": True, "total": 1000, "downloaded": 500}
        )

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.5,
            acf_manager=acf_manager,
        )

        result = await monitor.monitor_downloads(
            [mod_id], [tmp_path], {mod_id: 1000}, None, None, None
        )
        assert result == []

    @pytest.mark.asyncio
    async def test_integrity_empty_download_retry(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """Lines 230-235: Integrity check shows empty download → retry (continue)."""
        mod_id = "test_mod"
        mod_path = tmp_path / "mods" / mod_id
        mod_path.mkdir(parents=True)
        (mod_path / "test.pbo").write_bytes(b"data")

        path_resolver.resolve_mod_path = AsyncMock(return_value=mod_path)
        existence_checker.check_mod_exists = AsyncMock(return_value=True)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.5,
            acf_manager=None,
        )
        monitor.validator.validate_integrity_async = AsyncMock(  # type: ignore[method-assign]
            return_value=(
                False,
                "Download incomplete: expected 1000, got 0 (0.0%)",
                None,
            )
        )

        result = await monitor.monitor_downloads(
            [mod_id], [tmp_path], {mod_id: 1000}, None, None, None
        )
        assert result == []
        monitor.validator.validate_integrity_async.assert_called()

    @pytest.mark.asyncio
    async def test_integrity_partial_download_not_treated_as_empty(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """A "(50.0%)" integrity message must not match the empty-download
        retry branch: "0.0%" is a substring of "50.0%"."""
        mod_id = "test_mod"
        mod_path = tmp_path / "mods" / mod_id
        mod_path.mkdir(parents=True)
        (mod_path / "test.pbo").write_bytes(b"data")

        path_resolver.resolve_mod_path = AsyncMock(return_value=mod_path)
        existence_checker.check_mod_exists = AsyncMock(return_value=True)

        progress_calls: list[ModProgress] = []

        def progress_cb(progress: ModProgress) -> None:
            progress_calls.append(progress)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.5,
            acf_manager=None,
        )
        monitor.validator.validate_integrity_async = AsyncMock(  # type: ignore[method-assign]
            return_value=(
                False,
                "Download incomplete: expected 1000, got 500 (50.0%)",
                None,
            )
        )

        result = await monitor.monitor_downloads(
            [mod_id], [tmp_path], {mod_id: 1000}, None, progress_cb, None
        )
        assert result == []
        integrity_error_calls = [
            c for c in progress_calls if c.status == "Integrity Error"
        ]
        assert len(integrity_error_calls) >= 1

    @pytest.mark.asyncio
    async def test_integrity_failure_with_progress_callback(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """Lines 240-247: Integrity failure → mod_progress_callback('Integrity Error')."""
        mod_id = "test_mod"
        mod_path = tmp_path / "mods" / mod_id
        mod_path.mkdir(parents=True)
        (mod_path / "test.pbo").write_bytes(b"data")

        path_resolver.resolve_mod_path = AsyncMock(return_value=mod_path)
        existence_checker.check_mod_exists = AsyncMock(return_value=True)

        progress_calls: list[ModProgress] = []

        def progress_cb(progress: ModProgress) -> None:
            progress_calls.append(progress)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.5,
            acf_manager=None,
        )
        monitor.validator.validate_integrity_async = AsyncMock(  # type: ignore[method-assign]
            return_value=(False, "Hash mismatch", None)
        )

        result = await monitor.monitor_downloads(
            [mod_id], [tmp_path], {mod_id: 1000}, None, progress_cb, None
        )
        assert result == []
        integrity_error_calls = [
            c for c in progress_calls if c.status == "Integrity Error"
        ]
        assert len(integrity_error_calls) >= 1

    @pytest.mark.asyncio
    async def test_integrity_failure_removes_corrupt_directory(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        acf_manager: Mock,
        tmp_path: Path,
    ) -> None:
        """An integrity failure deletes the mod directory and its ACF entry."""
        mod_id = "test_mod"
        mod_path = tmp_path / "mods" / mod_id
        mod_path.mkdir(parents=True)
        (mod_path / "test.pbo").write_bytes(b"data")

        path_resolver.resolve_mod_path = AsyncMock(return_value=mod_path)
        existence_checker.check_mod_exists = AsyncMock(return_value=True)
        acf_manager.remove_mods_from_acf_only = Mock(return_value=True)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.5,
            acf_manager=acf_manager,
        )
        monitor.validator.validate_integrity_async = AsyncMock(  # type: ignore[method-assign]
            return_value=(False, "Size mismatch", None)
        )

        result = await monitor.monitor_downloads(
            [mod_id], [tmp_path], {mod_id: 1000}, None, None, None
        )
        assert result == []
        assert not mod_path.exists()
        acf_manager.remove_mods_from_acf_only.assert_called_once_with([mod_id])

    @pytest.mark.asyncio
    async def test_structure_issues_with_callback(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """Lines 252-259: Structure issues → mod_progress_callback('Warning', 90)."""
        mod_id = "test_mod"
        mod_path = tmp_path / "mods" / mod_id
        mod_path.mkdir(parents=True)
        (mod_path / "test.pbo").write_bytes(b"data")

        path_resolver.resolve_mod_path = AsyncMock(return_value=mod_path)
        existence_checker.check_mod_exists = AsyncMock(return_value=True)

        progress_calls: list[ModProgress] = []

        def progress_cb(progress: ModProgress) -> None:
            progress_calls.append(progress)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.5,
            acf_manager=None,
        )
        monitor.validator.validate_integrity_async = AsyncMock(  # type: ignore[method-assign]
            return_value=(True, "Valid", "abc123def456")
        )
        monitor.validator.validate_structure = Mock(  # type: ignore[method-assign]
            return_value=(False, ["Missing addons/ directory"])
        )
        monitor.validator.cleanup_temporary_folders = Mock()  # type: ignore[method-assign]

        result = await monitor.monitor_downloads(
            [mod_id], [tmp_path], {mod_id: 1000}, None, progress_cb, None
        )
        assert mod_id in result
        warning_calls = [
            c for c in progress_calls if c.percent == 100 and "\u26a0" in c.status
        ]
        assert len(warning_calls) >= 1

    @pytest.mark.asyncio
    async def test_sha256_none_after_valid_integrity(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """Lines 261-263: SHA-256 is None after valid integrity → log error, continue."""
        mod_id = "test_mod"
        mod_path = tmp_path / "mods" / mod_id
        mod_path.mkdir(parents=True)
        (mod_path / "test.pbo").write_bytes(b"data")

        path_resolver.resolve_mod_path = AsyncMock(return_value=mod_path)
        existence_checker.check_mod_exists = AsyncMock(return_value=True)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.5,
            acf_manager=None,
        )
        monitor.validator.validate_integrity_async = AsyncMock(  # type: ignore[method-assign]
            return_value=(True, "Valid", None)
        )
        monitor.validator.validate_structure = Mock(  # type: ignore[method-assign]
            return_value=(True, [])
        )

        result = await monitor.monitor_downloads(
            [mod_id], [tmp_path], {mod_id: 1000}, None, None, None
        )
        assert result == []

    @pytest.mark.asyncio
    async def test_completed_mod_with_progress_callback(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """Lines 268-279: Completed mod → mod_progress_callback('Completed', 100)."""
        mod_id = "test_mod"
        mod_path = tmp_path / "mods" / mod_id
        mod_path.mkdir(parents=True)
        (mod_path / "addons").mkdir(parents=True)
        (mod_path / "addons" / "test.pbo").write_bytes(b"a" * 1000)

        path_resolver.resolve_mod_path = AsyncMock(return_value=mod_path)
        existence_checker.check_mod_exists = AsyncMock(side_effect=[False, True])

        progress_calls: list[ModProgress] = []

        def progress_cb(progress: ModProgress) -> None:
            progress_calls.append(progress)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=300.0,
            acf_manager=None,
        )
        monitor.validator.validate_integrity_async = AsyncMock(  # type: ignore[method-assign]
            return_value=(True, "Valid", "abc123")
        )
        monitor.validator.cleanup_temporary_folders = Mock()  # type: ignore[method-assign]

        result = await monitor.monitor_downloads(
            [mod_id], [tmp_path], {mod_id: 1000}, None, progress_cb, None
        )
        assert mod_id in result
        completed_calls = [c for c in progress_calls if c.status == "Completed"]
        assert len(completed_calls) >= 1

    @pytest.mark.asyncio
    async def test_no_files_yet_acf_progress(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """Lines 282-303: No mod directory → report ACF progress via callback."""
        mod_id = "test_mod"

        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        progress_calls: list[ModProgress] = []

        def progress_cb(progress: ModProgress) -> None:
            progress_calls.append(progress)

        acf_manager = Mock()
        acf_manager.get_mod_download_progress = AsyncMock(
            return_value={
                "is_downloading": True,
                "total": 1000,
                "downloaded": 500,
                "progress_percent": 50,
            }
        )

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.5,
            acf_manager=acf_manager,
        )

        result = await monitor.monitor_downloads(
            [mod_id], [tmp_path], {mod_id: 1000}, None, progress_cb, None
        )
        assert result == []
        download_calls = [c for c in progress_calls if c.status == "Downloading"]
        assert len(download_calls) >= 1

    @pytest.mark.asyncio
    async def test_no_files_yet_acf_error_in_progress_branch(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """Lines 289-292: ACF error while fetching progress in no-files branch."""
        mod_id = "test_mod"

        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        progress_calls: list[ModProgress] = []

        def progress_cb(progress: ModProgress) -> None:
            progress_calls.append(progress)

        acf_manager = Mock()
        acf_manager.get_mod_download_progress = AsyncMock(
            side_effect=ValueError("ACF parse error")
        )

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.5,
            acf_manager=acf_manager,
        )
        monitor.validator.get_download_progress_from_temp_folders = Mock(return_value=None)  # type: ignore[method-assign]

        result = await monitor.monitor_downloads(
            [mod_id], [tmp_path], {mod_id: 1000}, None, progress_cb, None
        )
        assert result == []

    @pytest.mark.asyncio
    async def test_no_files_yet_temp_progress(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """Lines 304-317: No ACF progress → report temp folder progress via callback."""
        mod_id = "test_mod"

        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        progress_calls: list[ModProgress] = []

        def progress_cb(progress: ModProgress) -> None:
            progress_calls.append(progress)

        acf_manager = Mock()
        acf_manager.get_mod_download_progress = AsyncMock(return_value=None)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.5,
            acf_manager=acf_manager,
        )
        monitor.validator.get_download_progress_from_temp_folders = Mock(return_value=(500, 1000, 50))  # type: ignore[method-assign]

        result = await monitor.monitor_downloads(
            [mod_id], [tmp_path], {mod_id: 1000}, None, progress_cb, None
        )
        assert result == []
        temp_calls = [c for c in progress_calls if c.status == "Downloading"]
        assert len(temp_calls) >= 1

    @pytest.mark.asyncio
    async def test_no_files_yet_current_size_from_dir(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """Lines 318-335: Empty mod dir, total_size > 0 → compute current_size from dir."""
        mod_id = "test_mod"
        mod_path = tmp_path / "mods" / mod_id
        mod_path.mkdir(parents=True)

        path_resolver.resolve_mod_path = AsyncMock(return_value=mod_path)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        progress_calls: list[ModProgress] = []

        def progress_cb(progress: ModProgress) -> None:
            progress_calls.append(progress)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.5,
            acf_manager=None,
        )

        result = await monitor.monitor_downloads(
            [mod_id], [tmp_path], {mod_id: 1000}, None, progress_cb, None
        )
        assert result == []
        download_calls = [c for c in progress_calls if c.status == "Downloading"]
        assert len(download_calls) >= 1

    @pytest.mark.asyncio
    async def test_no_files_yet_pending_zero_size(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """Line 337: No mod path and zero expected size → mod_progress_callback('Pending')."""
        mod_id = "test_mod"

        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        progress_calls: list[ModProgress] = []

        def progress_cb(progress: ModProgress) -> None:
            progress_calls.append(progress)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.5,
            acf_manager=None,
        )

        result = await monitor.monitor_downloads(
            [mod_id], [tmp_path], {mod_id: 0}, None, progress_cb, None
        )
        assert result == []
        pending_calls = [c for c in progress_calls if c.status == "Pending"]
        assert len(pending_calls) >= 1

    @pytest.mark.asyncio
    async def test_timeout_check_progress_and_timed_out_mods(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """Lines 357-379: Progress calculation from dir size and adaptive timeout for pending mods."""
        mod_id = "test_mod"
        mod_path = tmp_path / "mods" / mod_id
        mod_path.mkdir(parents=True)
        (mod_path / "test.pbo").write_bytes(b"data" * 250)

        path_resolver.resolve_mod_path = AsyncMock(return_value=mod_path)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        progress_calls: list[ModProgress] = []

        def progress_cb(progress: ModProgress) -> None:
            progress_calls.append(progress)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=2.0,
            acf_manager=None,
        )
        monitor.timeout_tracker.should_timeout = Mock(return_value=True)  # type: ignore[method-assign]

        result = await monitor.monitor_downloads(
            [mod_id], [tmp_path], {mod_id: 1000}, None, progress_cb, None
        )
        assert result == []

    @pytest.mark.asyncio
    async def test_backoff_tier_one_second(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        mod_ids: list[str],
        library_paths: list[Path],
        mod_sizes: dict[str, int],
    ) -> None:
        """Line 407: Backoff = 1 when elapsed >= 60 and < 300."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=1000.0,
            acf_manager=None,
        )

        sleep_values: list[float] = []

        async def tracked_sleep(seconds: float, token: Any = None) -> bool:
            sleep_values.append(seconds)
            return False

        time_values = [0.0] + [100.0] * 500
        with (
            patch(
                "core.services.mods.download.download_monitor_service.time.time",
                side_effect=time_values,
            ),
            patch(
                "core.services.mods.download.download_monitor_service.sleep_with_cancellation",
                side_effect=tracked_sleep,
            ),
        ):
            result = await monitor.monitor_downloads(
                mod_ids, library_paths, mod_sizes, None, None, None
            )
        assert result == []
        assert sleep_values[0] == 1.0

    @pytest.mark.asyncio
    async def test_backoff_tier_two_seconds(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        mod_ids: list[str],
        library_paths: list[Path],
        mod_sizes: dict[str, int],
    ) -> None:
        """Line 407: Backoff = 2 when elapsed >= 300."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=10000.0,
            acf_manager=None,
        )

        sleep_values: list[float] = []

        async def tracked_sleep(seconds: float, token: Any = None) -> bool:
            sleep_values.append(seconds)
            return False

        time_values = [0.0] + [400.0] * 500
        with (
            patch(
                "core.services.mods.download.download_monitor_service.time.time",
                side_effect=time_values,
            ),
            patch(
                "core.services.mods.download.download_monitor_service.sleep_with_cancellation",
                side_effect=tracked_sleep,
            ),
        ):
            result = await monitor.monitor_downloads(
                mod_ids, library_paths, mod_sizes, None, None, None
            )
        assert result == []
        assert sleep_values[0] == 2.0

    @pytest.mark.asyncio
    async def test_backoff_tier_half_second(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        mod_ids: list[str],
        library_paths: list[Path],
        mod_sizes: dict[str, int],
    ) -> None:
        """Backoff = 0.5 when elapsed < 60."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=1000.0,
            acf_manager=None,
        )

        sleep_values: list[float] = []

        async def tracked_sleep(seconds: float, token: Any = None) -> bool:
            sleep_values.append(seconds)
            return False

        time_values = [0.0] + [10.0] * 500
        with (
            patch(
                "core.services.mods.download.download_monitor_service.time.time",
                side_effect=time_values,
            ),
            patch(
                "core.services.mods.download.download_monitor_service.sleep_with_cancellation",
                side_effect=tracked_sleep,
            ),
        ):
            result = await monitor.monitor_downloads(
                mod_ids, library_paths, mod_sizes, None, None, None
            )
        assert result == []
        assert sleep_values[0] == 0.5

    @pytest.mark.asyncio
    async def test_global_timeout_logs_error(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        mod_ids: list[str],
        library_paths: list[Path],
        mod_sizes: dict[str, int],
    ) -> None:
        """Lines 412-416: Global timeout reached logs error for pending mods."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.3,
            acf_manager=None,
        )

        result = await monitor.monitor_downloads(
            mod_ids, library_paths, mod_sizes, None, None, None
        )
        assert result == []

    @pytest.mark.asyncio
    @patch("asyncio.sleep", new_callable=AsyncMock)
    async def test_stale_acf_triggers_timeout_when_no_files(
        self,
        mock_sleep: AsyncMock,
        existence_checker: Mock,
        path_resolver: Mock,
        acf_manager: Mock,
    ) -> None:
        """Lines 312-323 + timeout section: ACF 100% with no files triggers stale timeout."""
        mod_id = "test_mod"
        acf_manager.get_mod_download_progress = AsyncMock(
            return_value={
                "progress_percent": 100,
                "downloaded": 1000,
                "total": 1000,
                "is_downloading": False,
                "status": "Installed",
            }
        )
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=5.0,
            acf_manager=acf_manager,
        )

        with patch("core.config.app_config.TimeoutConfig.ACF_STALE_GRACE_PERIOD", 0):
            result = await monitor.monitor_downloads(
                [mod_id], [Path("/tmp/steam")], {mod_id: 1000}, None, None, None
            )

        assert result == []
        assert mock_sleep.await_count >= 1

    @pytest.mark.asyncio
    @patch("asyncio.sleep", new_callable=AsyncMock)
    async def test_stale_acf_resets_when_progress_not_100(
        self,
        mock_sleep: AsyncMock,
        existence_checker: Mock,
        path_resolver: Mock,
        acf_manager: Mock,
    ) -> None:
        """_acf_stale_since is cleared when ACF progress drops below 100."""
        mod_id = "test_mod"
        acf_manager.get_mod_download_progress = AsyncMock(
            return_value={
                "progress_percent": 50,
                "downloaded": 500,
                "total": 1000,
                "is_downloading": True,
                "status": "Downloading",
            }
        )
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=5.0,
            acf_manager=acf_manager,
        )

        with patch("core.config.app_config.TimeoutConfig.ACF_STALE_GRACE_PERIOD", 0):
            await monitor.monitor_downloads(
                [mod_id], [Path("/tmp/steam")], {mod_id: 1000}, None, None, None
            )

        state = monitor._mod_states.get(mod_id)
        assert state is None or state.acf_stale_since is None

    @pytest.mark.asyncio
    async def test_stale_acf_cleans_up_on_completion(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        acf_manager: Mock,
        tmp_path: Path,
    ) -> None:
        """_acf_stale_since entry is removed when mod completes validation."""
        mod_id = "test_mod"
        mod_path = tmp_path / "mods" / mod_id
        mod_path.mkdir(parents=True)
        (mod_path / "test.pbo").write_bytes(b"data" * 250)

        acf_manager.get_mod_download_progress = AsyncMock(
            return_value={
                "progress_percent": 100,
                "downloaded": 1000,
                "total": 1000,
                "is_downloading": False,
                "status": "Installed",
            }
        )
        path_resolver.resolve_mod_path = AsyncMock(return_value=mod_path)
        existence_checker.check_mod_exists = AsyncMock(return_value=True)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=5.0,
            acf_manager=acf_manager,
        )
        monitor._mod_state(mod_id).acf_stale_since = time.time()

        result = await monitor.monitor_downloads(
            [mod_id], [tmp_path], {mod_id: 1000}, None, None, None
        )

        assert mod_id in result
        # The per-mod state is dropped once the mod reaches a terminal phase.
        assert mod_id not in monitor._mod_states

    @pytest.mark.asyncio
    async def test_sleep_helper_is_shared_with_the_whole_subsystem(
        self, monitor_no_acf: DownloadMonitorService
    ) -> None:
        """The monitor relies on the shared cancellation-aware sleep helper."""
        from core.utils.cancellation import sleep_with_cancellation

        assert await sleep_with_cancellation(0) is True
        assert await sleep_with_cancellation(-1) is True
        assert await sleep_with_cancellation(0.05) is True

        cancel_token = CancellationToken()
        cancel_token.cancel()
        assert await sleep_with_cancellation(1.0, cancel_token) is False


if __name__ == "__main__":
    pytest.main([__file__, "-xvs"])


class TestAuditRegression:
    """Non-regression tests for docs/28_MOD_DOWNLOAD_SEQUENTIAL_AUDIT."""

    @pytest.fixture
    def existence_checker(self) -> Mock:
        checker = Mock()
        checker.check_mod_exists = AsyncMock(return_value=False)
        return checker

    @pytest.fixture
    def path_resolver(self) -> Mock:
        resolver = Mock()
        resolver.resolve_mod_path = AsyncMock(return_value=None)
        return resolver

    @pytest.fixture
    def mod_ids(self) -> list[str]:
        return ["12345", "67890"]

    @pytest.fixture
    def library_paths(self, tmp_path: Path) -> list[Path]:
        return [tmp_path / "steam" / "steamapps"]

    @pytest.fixture
    def mod_sizes(self) -> dict[str, int]:
        return {"12345": 1000, "67890": 2000}

    @pytest.mark.asyncio
    async def test_r2_session_stops_at_the_given_deadline(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        mod_ids: list[str],
        library_paths: list[Path],
        mod_sizes: dict[str, int],
    ) -> None:
        """R2: the monitoring session ends when the absolute deadline is reached."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=1000.0,
            acf_manager=None,
        )

        slept: list[float] = []

        async def tracked_sleep(seconds: float, token: Any = None) -> bool:
            slept.append(seconds)
            return True

        with patch(
            "core.services.mods.download.download_monitor_service.sleep_with_cancellation",
            side_effect=tracked_sleep,
        ):
            result = await monitor.monitor_downloads(
                mod_ids,
                library_paths,
                mod_sizes,
                None,
                None,
                None,
                time.time() - 1.0,
            )

        assert result == []
        assert slept == []

    @pytest.mark.asyncio
    async def test_r2_deadline_overrides_the_session_timeout(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        mod_ids: list[str],
        library_paths: list[Path],
        mod_sizes: dict[str, int],
    ) -> None:
        """R2: a later deadline is not preempted by the session timeout."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=1.0,
            acf_manager=None,
        )

        cycles = 0

        async def tracked_sleep(seconds: float, token: Any = None) -> bool:
            nonlocal cycles
            cycles += 1
            return cycles < 5

        with patch(
            "core.services.mods.download.download_monitor_service.sleep_with_cancellation",
            side_effect=tracked_sleep,
        ):
            await monitor.monitor_downloads(
                mod_ids,
                library_paths,
                mod_sizes,
                None,
                None,
                None,
                time.time() + 3600.0,
            )

        # Without the deadline the 1 s session timeout would stop the loop
        # after a single cycle; the later deadline keeps it running.
        assert cycles == 5

    @pytest.mark.asyncio
    async def test_v3_scans_the_mod_directory_once_per_cycle(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        mod_ids: list[str],
        library_paths: list[Path],
        mod_sizes: dict[str, int],
        tmp_path: Path,
    ) -> None:
        """V3: one filesystem walk per mod and per monitoring cycle."""
        mod_dir = tmp_path / "12345"
        mod_dir.mkdir()
        (mod_dir / "dummy.bin").write_bytes(b"x" * 16)

        async def resolve_side_effect(mod_id: str, libs: list[Path]) -> Path:
            return mod_dir

        path_resolver.resolve_mod_path = AsyncMock(side_effect=resolve_side_effect)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=3.0,
            acf_manager=None,
        )

        walks = 0
        original_glob = Path.glob

        def counting_glob(self: Path, pattern: str, **kwargs: Any) -> Any:
            nonlocal walks
            if pattern == "**/*":
                walks += 1
            return original_glob(self, pattern, **kwargs)

        cycles = 0

        async def tracked_sleep(seconds: float, token: Any = None) -> bool:
            nonlocal cycles
            cycles += 1
            return cycles < 3

        with (
            patch.object(Path, "glob", counting_glob),
            patch(
                "core.services.mods.download.download_monitor_service.sleep_with_cancellation",
                side_effect=tracked_sleep,
            ),
        ):
            await monitor.monitor_downloads(mod_ids, library_paths, mod_sizes)

        # One walk per mod and per cycle: the adaptive timeout check reuses
        # the scan collected at the beginning of the cycle.
        assert walks == cycles * len(mod_ids)

    @pytest.mark.asyncio
    async def test_v6_throttles_the_remaining_time_status(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        mod_ids: list[str],
        library_paths: list[Path],
        mod_sizes: dict[str, int],
    ) -> None:
        """V6: the remaining time status is not emitted on every cycle."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=100.0,
            acf_manager=None,
        )

        statuses: list[str] = []

        cycles = 0

        async def tracked_sleep(seconds: float, token: Any = None) -> bool:
            nonlocal cycles
            cycles += 1
            return cycles < 10

        with patch(
            "core.services.mods.download.download_monitor_service.sleep_with_cancellation",
            side_effect=tracked_sleep,
        ):
            await monitor.monitor_downloads(
                mod_ids,
                library_paths,
                mod_sizes,
                statuses.append,
                None,
                None,
            )

        remaining_messages = [s for s in statuses if "remaining" in s]
        assert len(remaining_messages) <= 2


class _BrokenStatEntry:
    """Fake path entry whose stat() fails."""

    def is_file(self) -> bool:
        return True

    def stat(self) -> Any:
        raise OSError("cannot stat")


class TestScanModDir:
    """Tests for the single-pass mod directory scan."""

    def test_missing_directory(self) -> None:
        """A missing directory yields an empty snapshot."""
        scan = DownloadMonitorService._scan_mod_dir(None)

        assert scan.exists is False
        assert scan.is_empty is True
        assert scan.has_files is False
        assert scan.size == 0

    def test_counts_files_and_size(self, tmp_path: Path) -> None:
        """Files are counted and their size accumulated."""
        mod_dir = tmp_path / "12345"
        mod_dir.mkdir()
        (mod_dir / "a.pbo").write_bytes(b"x" * 10)
        (mod_dir / "b.pbo").write_bytes(b"y" * 5)

        scan = DownloadMonitorService._scan_mod_dir(mod_dir)

        assert scan.exists is True
        assert scan.is_empty is False
        assert scan.has_files is True
        assert scan.file_count == 2
        assert scan.size == 15

    def test_ignores_unreadable_entries(self, tmp_path: Path) -> None:
        """A file that cannot be stat'ed does not break the scan."""
        mod_dir = tmp_path / "12345"
        mod_dir.mkdir()
        (mod_dir / "a.pbo").write_bytes(b"x" * 10)

        with patch.object(Path, "glob", return_value=iter([_BrokenStatEntry()])):
            scan = DownloadMonitorService._scan_mod_dir(mod_dir)

        assert scan.file_count == 1
        assert scan.size == 0


class TestProductionRecommendations:
    """Non-regression tests for the P4 recommendations (docs/28 §6.1)."""

    @pytest.fixture
    def existence_checker(self) -> Mock:
        checker = Mock()
        checker.check_mod_exists = AsyncMock(return_value=False)
        return checker

    @pytest.fixture
    def path_resolver(self) -> Mock:
        resolver = Mock()
        resolver.resolve_mod_path = AsyncMock(return_value=None)
        return resolver

    @pytest.mark.asyncio
    async def test_r10_reports_the_initializing_status_without_a_toggle(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """R10: the initializing status is emitted from the reachable branch."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        statuses: list[str] = []

        def fake_cb(progress: ModProgress) -> None:
            statuses.append(progress.status)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.3,
            acf_manager=None,
        )

        await monitor.monitor_downloads(
            ["12345"], [tmp_path], {"12345": 1000}, None, fake_cb, None
        )

        assert ModDownloadStatus.INITIALIZING in statuses
        assert ModDownloadStatus.PENDING not in statuses

    @pytest.mark.asyncio
    async def test_r10_falls_back_to_pending_after_the_initializing_window(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """R10: after the initial window the status becomes pending."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        statuses: list[str] = []

        def fake_cb(progress: ModProgress) -> None:
            statuses.append(progress.status)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.3,
            acf_manager=None,
        )

        with patch(
            "core.services.mods.download.mod_cycle_evaluator.INITIALIZING_STATUS_DURATION",
            new=0.0,
        ):
            await monitor.monitor_downloads(
                ["12345"], [tmp_path], {"12345": 1000}, None, fake_cb, None
            )

        assert ModDownloadStatus.PENDING in statuses
        assert ModDownloadStatus.INITIALIZING not in statuses

    @pytest.mark.asyncio
    async def test_r12_throttles_the_temp_folder_probe(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """R12: the temp folder probe is not repeated on every cycle."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=30.0,
            acf_manager=None,
        )
        probe = MagicMock(return_value=None)
        monitor.validator.get_download_progress_from_temp_folders = probe  # type: ignore[method-assign]

        def fake_cb(progress: ModProgress) -> None:
            return None

        cycles = 0

        async def tracked_sleep(seconds: float, token: Any = None) -> bool:
            nonlocal cycles
            cycles += 1
            return cycles < 10

        with patch(
            "core.services.mods.download.download_monitor_service.sleep_with_cancellation",
            side_effect=tracked_sleep,
        ):
            await monitor.monitor_downloads(
                ["12345"], [tmp_path], {"12345": 1000}, None, fake_cb, None
            )

        assert cycles > 1
        assert probe.call_count == 1

    @pytest.mark.asyncio
    async def test_r12_probe_runs_again_after_the_interval(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """R12: the probe runs again once the throttle interval elapsed."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=30.0,
            acf_manager=None,
        )
        probe = MagicMock(return_value=None)
        monitor.validator.get_download_progress_from_temp_folders = probe  # type: ignore[method-assign]

        def fake_cb(progress: ModProgress) -> None:
            return None

        with patch(
            "core.services.mods.download.download_monitor_service.TEMP_PROGRESS_PROBE_INTERVAL",
            new=0.0,
        ):
            cycles = 0

            async def tracked_sleep(seconds: float, token: Any = None) -> bool:
                nonlocal cycles
                cycles += 1
                return cycles < 5

            with patch(
                "core.services.mods.download.download_monitor_service.sleep_with_cancellation",
                side_effect=tracked_sleep,
            ):
                await monitor.monitor_downloads(
                    ["12345"], [tmp_path], {"12345": 1000}, None, fake_cb, None
                )

        assert probe.call_count > 1

    @pytest.mark.asyncio
    async def test_r15_caps_the_acf_progress_while_no_file_is_on_disk(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """R15: an ACF reporting 100% is capped until the files are on disk."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        acf_manager = Mock()
        acf_manager.get_mod_download_progress = AsyncMock(
            return_value={
                "is_downloading": False,
                "total": 10314943,
                "downloaded": 10314943,
                "progress_percent": 100,
                "status": "Completed",
            }
        )

        reported: list[tuple[str, int]] = []

        def fake_cb(progress: ModProgress) -> None:
            reported.append((progress.status, progress.percent))

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.3,
            acf_manager=acf_manager,
        )
        # Steam downloaded the files but has not moved them yet.
        monitor.validator.get_download_progress_from_temp_folders = MagicMock(  # type: ignore[method-assign]
            return_value=(10314943, 10314943, 99)
        )

        await monitor.monitor_downloads(
            ["12345"], [tmp_path], {"12345": 10314943}, None, fake_cb, None
        )

        assert reported
        assert all(pct <= 99 for _, pct in reported)
        assert all(status == ModDownloadStatus.FINALIZING for status, _ in reported)

    @pytest.mark.asyncio
    async def test_r22_reports_waiting_for_steam_on_a_stale_acf(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """R22: a stale ACF without any download activity reports a wait."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        acf_manager = Mock()
        acf_manager.get_mod_download_progress = AsyncMock(
            return_value={
                "is_downloading": False,
                "total": 10314943,
                "downloaded": 10314943,
                "progress_percent": 100,
                "status": "Completed",
            }
        )

        reported: list[tuple[str, int]] = []

        def fake_cb(progress: ModProgress) -> None:
            reported.append((progress.status, progress.percent))

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.3,
            acf_manager=acf_manager,
        )
        # No temporary folder: the ACF describes a previous installation.
        monitor.validator.get_download_progress_from_temp_folders = MagicMock(  # type: ignore[method-assign]
            return_value=None
        )

        await monitor.monitor_downloads(
            ["12345"], [tmp_path], {"12345": 10314943}, None, fake_cb, None
        )

        assert reported
        assert all(pct == 0 for _, pct in reported)
        assert all(
            status == ModDownloadStatus.WAITING_FOR_STEAM for status, _ in reported
        )

    @pytest.mark.asyncio
    async def test_reports_real_temp_progress_under_stale_acf(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """A stale ACF must not hide the real temp folder progress."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        acf_manager = Mock()
        acf_manager.get_mod_download_progress = AsyncMock(
            return_value={
                "is_downloading": False,
                "total": 10000,
                "downloaded": 10000,
                "progress_percent": 100,
                "status": "Completed",
            }
        )

        reported: list[tuple[str, int, int, int]] = []

        def fake_cb(progress: ModProgress) -> None:
            reported.append(
                (progress.status, progress.percent, progress.downloaded, progress.total)
            )

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.3,
            acf_manager=acf_manager,
        )
        # Steam is transferring the files: the temp folder holds 40 %.
        monitor.validator.get_download_progress_from_temp_folders = MagicMock(  # type: ignore[method-assign]
            return_value=(4000, 10000, 40)
        )

        await monitor.monitor_downloads(
            ["12345"], [tmp_path], {"12345": 10000}, None, fake_cb, None
        )

        assert reported
        assert all(status == ModDownloadStatus.DOWNLOADING for status, *_ in reported)
        assert all(pct == 40 for _, pct, _, _ in reported)
        assert all(dl == 4000 for _, _, dl, _ in reported)

    @pytest.mark.asyncio
    async def test_reports_installing_when_temp_size_plateaus_at_full(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """A stable full temp folder means Steam is installing, not downloading."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=30.0,
            acf_manager=None,
        )
        monitor.validator.get_download_progress_from_temp_folders = MagicMock(  # type: ignore[method-assign]
            return_value=(1000, 1000, 100)
        )

        events: list[ModProgress] = []

        def fake_cb(progress: ModProgress) -> None:
            events.append(progress)

        cycles = 0

        async def tracked_sleep(seconds: float, token: Any = None) -> bool:
            nonlocal cycles
            cycles += 1
            return cycles < 6

        with (
            patch(
                "core.services.mods.download.download_monitor_service.TEMP_PROGRESS_PROBE_INTERVAL",
                new=0.0,
            ),
            patch(
                "core.services.mods.download.download_monitor_service.INSTALL_STABLE_SECONDS",
                new=0.0,
            ),
            patch(
                "core.services.mods.download.download_monitor_service.sleep_with_cancellation",
                side_effect=tracked_sleep,
            ),
        ):
            await monitor.monitor_downloads(
                ["12345"], [tmp_path], {"12345": 1000}, None, fake_cb, None
            )

        phases = [event.phase for event in events]
        assert ModDownloadPhase.FINALIZING in phases
        assert phases[-1] == ModDownloadPhase.INSTALLING
        assert events[-1].display_text == ModDownloadStatus.INSTALLING

    @pytest.mark.asyncio
    async def test_reports_finalizing_at_99_percent(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """A nearly transferred temp folder reports FINALIZING, not DOWNLOADING."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.3,
            acf_manager=None,
        )
        monitor.validator.get_download_progress_from_temp_folders = MagicMock(  # type: ignore[method-assign]
            return_value=(9900, 10000, 99)
        )

        events: list[ModProgress] = []

        await monitor.monitor_downloads(
            ["12345"], [tmp_path], {"12345": 10000}, None, events.append, None
        )

        assert events
        assert all(event.phase == ModDownloadPhase.FINALIZING for event in events)
        assert events[0].display_text == ModDownloadStatus.FINALIZING

    @pytest.mark.asyncio
    async def test_reports_finalizing_under_stale_acf_at_99_percent(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """Stale-ACF path also reports FINALIZING near completion."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        acf_manager = Mock()
        acf_manager.get_mod_download_progress = AsyncMock(
            return_value={
                "is_downloading": False,
                "total": 10000,
                "downloaded": 10000,
                "progress_percent": 100,
                "status": "Completed",
            }
        )

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=0.3,
            acf_manager=acf_manager,
        )
        monitor.validator.get_download_progress_from_temp_folders = MagicMock(  # type: ignore[method-assign]
            return_value=(9900, 10000, 99)
        )

        events: list[ModProgress] = []

        await monitor.monitor_downloads(
            ["12345"], [tmp_path], {"12345": 10000}, None, events.append, None
        )

        assert events
        assert all(event.phase == ModDownloadPhase.FINALIZING for event in events)
        assert events[0].display_text == ModDownloadStatus.FINALIZING

    @pytest.mark.asyncio
    async def test_reports_installing_under_stale_acf_at_full_temp_size(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """The stale-ACF path reports INSTALLING once the temp size is stable."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        acf_manager = Mock()
        acf_manager.get_mod_download_progress = AsyncMock(
            return_value={
                "is_downloading": False,
                "total": 10000,
                "downloaded": 10000,
                "progress_percent": 100,
                "status": "Completed",
            }
        )

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=30.0,
            acf_manager=acf_manager,
        )
        monitor.validator.get_download_progress_from_temp_folders = MagicMock(  # type: ignore[method-assign]
            return_value=(10000, 10000, 100)
        )

        events: list[ModProgress] = []

        def fake_cb(progress: ModProgress) -> None:
            events.append(progress)

        cycles = 0

        async def tracked_sleep(seconds: float, token: Any = None) -> bool:
            nonlocal cycles
            cycles += 1
            return cycles < 6

        with (
            patch(
                "core.services.mods.download.download_monitor_service.TEMP_PROGRESS_PROBE_INTERVAL",
                new=0.0,
            ),
            patch(
                "core.services.mods.download.download_monitor_service.INSTALL_STABLE_SECONDS",
                new=0.0,
            ),
            patch(
                "core.services.mods.download.download_monitor_service.sleep_with_cancellation",
                side_effect=tracked_sleep,
            ),
        ):
            await monitor.monitor_downloads(
                ["12345"], [tmp_path], {"12345": 10000}, None, fake_cb, None
            )

        assert events
        assert events[-1].phase == ModDownloadPhase.INSTALLING
        assert events[-1].percent == 100

    @pytest.mark.asyncio
    async def test_stays_downloading_while_temp_size_grows(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """A growing temp folder never triggers the INSTALLING phase."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=30.0,
            acf_manager=None,
        )
        sizes = iter(
            [(400, 1000, 40), (500, 1000, 50), (600, 1000, 60), (700, 1000, 70)]
        )
        last = (700, 1000, 70)
        monitor.validator.get_download_progress_from_temp_folders = MagicMock(  # type: ignore[method-assign]
            side_effect=lambda *a, **k: next(sizes, last)
        )

        events: list[ModProgress] = []

        def fake_cb(progress: ModProgress) -> None:
            events.append(progress)

        cycles = 0

        async def tracked_sleep(seconds: float, token: Any = None) -> bool:
            nonlocal cycles
            cycles += 1
            return cycles < 8

        with (
            patch(
                "core.services.mods.download.download_monitor_service.TEMP_PROGRESS_PROBE_INTERVAL",
                new=0.0,
            ),
            patch(
                "core.services.mods.download.download_monitor_service.INSTALL_STABLE_SECONDS",
                new=0.0,
            ),
            patch(
                "core.services.mods.download.download_monitor_service.sleep_with_cancellation",
                side_effect=tracked_sleep,
            ),
        ):
            await monitor.monitor_downloads(
                ["12345"], [tmp_path], {"12345": 1000}, None, fake_cb, None
            )

        assert events
        assert all(event.phase == ModDownloadPhase.DOWNLOADING for event in events)

    @pytest.mark.asyncio
    async def test_r16_logs_the_progress_only_when_it_changes(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """R16: an unchanged progress is not logged again on every cycle."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=30.0,
            acf_manager=None,
        )
        monitor.validator.get_download_progress_from_temp_folders = MagicMock(  # type: ignore[method-assign]
            return_value=(500, 1000, 50)
        )

        cycles = 0

        async def tracked_sleep(seconds: float, token: Any = None) -> bool:
            nonlocal cycles
            cycles += 1
            return cycles < 4

        with (
            caplog.at_level("INFO"),
            patch(
                "core.services.mods.download.download_monitor_service.sleep_with_cancellation",
                side_effect=tracked_sleep,
            ),
        ):
            await monitor.monitor_downloads(
                ["12345"], [tmp_path], {"12345": 1000}, None, lambda *a: None, None
            )

        temp_progress_logs = [
            record for record in caplog.records if "Temp progress" in record.message
        ]
        assert len(temp_progress_logs) == 1

    @pytest.mark.asyncio
    async def test_r19_keeps_monitoring_a_download_in_progress(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """R19: a stale ACF does not abandon a download that is running."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        acf_manager = Mock()
        acf_manager.get_mod_download_progress = AsyncMock(
            return_value={
                "is_downloading": False,
                "total": 589319023,
                "downloaded": 589319023,
                "progress_percent": 100,
                "status": "Completed",
            }
        )

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=600.0,
            acf_manager=acf_manager,
        )
        # Steam fills the temporary folder before moving the files.
        monitor.validator.get_download_progress_from_temp_folders = MagicMock(  # type: ignore[method-assign]
            return_value=(589319023, 589319023, 99)
        )

        cycles = 0

        async def tracked_sleep(seconds: float, token: Any = None) -> bool:
            nonlocal cycles
            cycles += 1
            return cycles < 4

        clock = {"t": 1000.0}

        def fake_time() -> float:
            # 8 s per read: the stale ACF grace (60 s) expires during the
            # first cycles, while the adaptive timeout (300 s) does not.
            clock["t"] += 8.0
            return clock["t"]

        with (
            patch(
                "core.services.mods.download.download_monitor_service.sleep_with_cancellation",
                side_effect=tracked_sleep,
            ),
            patch(
                "core.services.mods.download.download_monitor_service.time.time",
                side_effect=fake_time,
            ),
        ):
            result = await monitor.monitor_downloads(
                ["12345"],
                [tmp_path],
                {"12345": 589319023},
                None,
                lambda *a: None,
                None,
            )

        # The mod was not abandoned by the stale ACF: the session kept
        # monitoring it instead of stopping on the first cycle.
        assert result == []
        assert cycles >= 2

    @pytest.mark.asyncio
    async def test_r19_still_abandons_a_mod_with_no_download_activity(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """R19: without any download activity the stale ACF still applies."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        acf_manager = Mock()
        acf_manager.get_mod_download_progress = AsyncMock(
            return_value={
                "is_downloading": False,
                "total": 589319023,
                "downloaded": 589319023,
                "progress_percent": 100,
                "status": "Completed",
            }
        )

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=600.0,
            acf_manager=acf_manager,
        )
        monitor.validator.get_download_progress_from_temp_folders = MagicMock(  # type: ignore[method-assign]
            return_value=None
        )

        cycles = 0

        async def tracked_sleep(seconds: float, token: Any = None) -> bool:
            nonlocal cycles
            cycles += 1
            return cycles < 10

        clock = {"t": 1000.0}

        def fake_time() -> float:
            # 8 s per read: the stale ACF grace (60 s) expires during the
            # first cycles, while the adaptive timeout (300 s) does not.
            clock["t"] += 8.0
            return clock["t"]

        with (
            patch(
                "core.services.mods.download.download_monitor_service.sleep_with_cancellation",
                side_effect=tracked_sleep,
            ),
            patch(
                "core.services.mods.download.download_monitor_service.time.time",
                side_effect=fake_time,
            ),
        ):
            result = await monitor.monitor_downloads(
                ["12345"],
                [tmp_path],
                {"12345": 589319023},
                None,
                lambda *a: None,
                None,
            )

        # The mod was abandoned on the stale ACF, so the session ends early.
        assert result == []
        assert cycles < 10

    @pytest.mark.asyncio
    async def test_r16_deduplicates_the_awaiting_files_log(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """R16: the 'Stale-ACF progress' line is logged once, not per cycle."""
        path_resolver.resolve_mod_path = AsyncMock(return_value=None)
        existence_checker.check_mod_exists = AsyncMock(return_value=False)

        acf_manager = Mock()
        acf_manager.get_mod_download_progress = AsyncMock(
            return_value={
                "is_downloading": False,
                "total": 1540416332,
                "downloaded": 1540416332,
                "progress_percent": 100,
                "status": "Completed",
            }
        )

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=600.0,
            acf_manager=acf_manager,
        )

        cycles = 0

        async def tracked_sleep(seconds: float, token: Any = None) -> bool:
            nonlocal cycles
            cycles += 1
            return cycles < 5

        with (
            caplog.at_level("INFO"),
            patch(
                "core.services.mods.download.download_monitor_service.sleep_with_cancellation",
                side_effect=tracked_sleep,
            ),
        ):
            await monitor.monitor_downloads(
                ["12345"],
                [tmp_path],
                {"12345": 1540416332},
                None,
                lambda *a: None,
                None,
            )

        stale_acf_logs = [
            record
            for record in caplog.records
            if "Stale-ACF progress" in record.message
        ]
        assert len(stale_acf_logs) == 1

    @pytest.mark.asyncio
    async def test_content_dir_growth_counts_as_download_activity(
        self,
        existence_checker: Mock,
        path_resolver: Mock,
        tmp_path: Path,
    ) -> None:
        """Files materializing in the content folder are real activity.

        Steam can write directly into ``workshop/content`` while the ACF
        reports the mod as downloading and no temporary folder exists to
        probe.  The "Steam unresponsive" abort must not fire while the
        directory keeps growing.
        """
        mod_dir = tmp_path / "mod"
        mod_dir.mkdir()
        path_resolver.resolve_mod_path = AsyncMock(return_value=mod_dir)

        acf_manager = Mock()
        acf_manager.get_mod_download_progress = AsyncMock(
            return_value={
                "is_downloading": True,
                "total": 1000,
                "downloaded": 100,
                "progress_percent": 10,
            }
        )

        monitor = DownloadMonitorService(
            existence_checker=existence_checker,
            path_resolver=path_resolver,
            timeout=100000.0,
            acf_manager=acf_manager,
        )
        monitor.validator.get_download_progress_from_temp_folders = MagicMock(  # type: ignore[method-assign]
            return_value=None
        )

        sizes = iter(range(100, 100000, 100))

        def fake_scan(mod_path: Path | None) -> ModDirScan:
            return ModDirScan(
                exists=True, entry_count=1, file_count=1, size=next(sizes)
            )

        events: list[ModProgress] = []
        cycles = 0

        async def tracked_sleep(seconds: float, token: Any = None) -> bool:
            nonlocal cycles
            cycles += 1
            return cycles < 8

        clock = {"t": 1000.0}

        def fake_time() -> float:
            clock["t"] += 30.0
            return clock["t"]

        with (
            patch.object(
                DownloadMonitorService, "_scan_mod_dir", side_effect=fake_scan
            ),
            patch(
                "core.services.mods.download.download_monitor_service.sleep_with_cancellation",
                side_effect=tracked_sleep,
            ),
            patch(
                "core.services.mods.download.download_monitor_service.time.time",
                side_effect=fake_time,
            ),
        ):
            result = await monitor.monitor_downloads(
                ["12345"],
                [tmp_path],
                {"12345": 1000},
                None,
                events.append,
                None,
            )

        assert result == []
        assert cycles >= 5
        assert all(event.phase == ModDownloadPhase.DOWNLOADING for event in events)


class TestSteamVerificationPhase:
    """Tests for the VALIDATING phase driven by Steam's content_log.txt."""

    @pytest.mark.asyncio
    async def test_verifying_log_relabels_pre_download_phases(
        self, tmp_path: Path
    ) -> None:
        from datetime import datetime

        steam_root = tmp_path / "steam"
        log_path = steam_root / "logs" / "content_log.txt"
        log_path.parent.mkdir(parents=True)
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        log_path.write_text(
            f"[{stamp}] AppID 221100 Workshop update changed : "
            "Running Update,Verifying Installed\n",
            encoding="utf-8",
        )

        steam_integration = Mock()
        steam_integration.find_steam_path = AsyncMock(return_value=steam_root)

        checker = Mock()
        checker.check_mod_exists = AsyncMock(return_value=False)
        resolver = Mock()
        resolver.resolve_mod_path = AsyncMock(return_value=None)

        monitor = DownloadMonitorService(
            existence_checker=checker,
            path_resolver=resolver,
            timeout=300.0,
            acf_manager=None,
            steam_integration=steam_integration,
        )

        events: list[ModProgress] = []
        token = CancellationToken()

        def on_progress(progress: ModProgress) -> None:
            events.append(progress)
            token.cancel()

        await monitor.monitor_downloads(
            ["12345"], [tmp_path / "lib"], {"12345": 1000}, None, on_progress, token
        )

        assert any(e.phase == ModDownloadPhase.VALIDATING for e in events)

    @pytest.mark.asyncio
    async def test_missing_log_keeps_normal_phase(self, tmp_path: Path) -> None:
        steam_integration = Mock()
        steam_integration.find_steam_path = AsyncMock(
            return_value=tmp_path / "no-such-steam"
        )

        checker = Mock()
        checker.check_mod_exists = AsyncMock(return_value=False)
        resolver = Mock()
        resolver.resolve_mod_path = AsyncMock(return_value=None)

        monitor = DownloadMonitorService(
            existence_checker=checker,
            path_resolver=resolver,
            timeout=300.0,
            acf_manager=None,
            steam_integration=steam_integration,
        )

        events: list[ModProgress] = []
        token = CancellationToken()

        def on_progress(progress: ModProgress) -> None:
            events.append(progress)
            token.cancel()

        await monitor.monitor_downloads(
            ["12345"], [tmp_path / "lib"], {"12345": 1000}, None, on_progress, token
        )

        assert events
        assert all(e.phase != ModDownloadPhase.VALIDATING for e in events)

    @pytest.mark.asyncio
    async def test_steam_item_failure_fails_mod_early(self, tmp_path: Path) -> None:
        from datetime import datetime

        steam_root = tmp_path / "steam"
        workshop_log = steam_root / "logs" / "workshop_log.txt"
        workshop_log.parent.mkdir(parents=True)
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        workshop_log.write_text(
            f"[{stamp}] [AppID 221100] Download item 12345 result : Failure\n",
            encoding="utf-8",
        )

        steam_integration = Mock()
        steam_integration.find_steam_path = AsyncMock(return_value=steam_root)

        checker = Mock()
        checker.check_mod_exists = AsyncMock(return_value=False)
        resolver = Mock()
        resolver.resolve_mod_path = AsyncMock(return_value=None)

        monitor = DownloadMonitorService(
            existence_checker=checker,
            path_resolver=resolver,
            timeout=300.0,
            acf_manager=None,
            steam_integration=steam_integration,
        )

        events: list[ModProgress] = []
        token = CancellationToken()

        def on_progress(progress: ModProgress) -> None:
            events.append(progress)
            if progress.phase == ModDownloadPhase.FAILED:
                token.cancel()

        await monitor.monitor_downloads(
            ["12345"], [tmp_path / "lib"], {"12345": 1000}, None, on_progress, token
        )

        failed = [e for e in events if e.phase == ModDownloadPhase.FAILED]
        assert failed
        assert failed[0].percent == -1
        assert "Failure" in (failed[0].message or "")

    @pytest.mark.asyncio
    async def test_missing_ack_warns_after_grace(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import core.services.mods.download.download_monitor_service as dms

        steam_integration = Mock()
        steam_integration.find_steam_path = AsyncMock(
            return_value=tmp_path / "no-such-steam"
        )

        checker = Mock()
        checker.check_mod_exists = AsyncMock(return_value=False)
        resolver = Mock()
        resolver.resolve_mod_path = AsyncMock(return_value=None)

        monitor = DownloadMonitorService(
            existence_checker=checker,
            path_resolver=resolver,
            timeout=300.0,
            acf_manager=None,
            steam_integration=steam_integration,
        )

        events: list[ModProgress] = []
        statuses: list[str] = []
        token = CancellationToken()

        def on_progress(progress: ModProgress) -> None:
            events.append(progress)
            token.cancel()

        monkeypatch.setattr(dms, "STEAM_ACK_GRACE_SECONDS", 0.0)

        await monitor.monitor_downloads(
            ["12345"],
            [tmp_path / "lib"],
            {"12345": 1000},
            statuses.append,
            on_progress,
            token,
        )

        assert any("acknowledged" in s for s in statuses)

    @pytest.mark.asyncio
    async def test_never_started_mod_dropped_early_for_retrigger(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A mod with no activity and no Steam ack leaves monitoring early.

        The steam:// URL may have been lost while the Steam client was
        starting; dropping the mod lets the coordinator re-issue the
        trigger instead of waiting for the unresponsive timeout.
        """
        import core.services.mods.download.download_monitor_service as dms

        monkeypatch.setattr(dms, "NEVER_STARTED_TIMEOUT", 1.0)

        checker = Mock()
        checker.check_mod_exists = AsyncMock(return_value=False)
        resolver = Mock()
        resolver.resolve_mod_path = AsyncMock(return_value=None)

        monitor = DownloadMonitorService(
            existence_checker=checker,
            path_resolver=resolver,
            timeout=30.0,
            acf_manager=None,
        )

        statuses: list[str] = []
        start = time.time()
        result = await monitor.monitor_downloads(
            ["12345"], [tmp_path / "lib"], {"12345": 1000}, statuses.append
        )
        elapsed = time.time() - start

        assert result == []
        assert elapsed < 15.0
        assert any("re-issuing" in s for s in statuses)

    @pytest.mark.asyncio
    async def test_acked_mod_not_dropped_before_unresponsive_timeout(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An acknowledged mod is queued by Steam, not lost: keep waiting."""
        import asyncio

        import core.services.mods.download.download_monitor_service as dms
        from core.services.mods.download.steam_logs import SteamLogSnapshot

        monkeypatch.setattr(dms, "NEVER_STARTED_TIMEOUT", 1.0)

        checker = Mock()
        checker.check_mod_exists = AsyncMock(return_value=False)
        resolver = Mock()
        resolver.resolve_mod_path = AsyncMock(return_value=None)

        monitor = DownloadMonitorService(
            existence_checker=checker,
            path_resolver=resolver,
            timeout=30.0,
            acf_manager=None,
        )
        monitor._steam_snapshot = AsyncMock(  # type: ignore[method-assign]
            return_value=SteamLogSnapshot(acked_mods=frozenset({"12345"}))
        )

        statuses: list[str] = []
        token = CancellationToken()

        async def cancel_soon() -> None:
            await asyncio.sleep(3.0)
            token.cancel()

        canceller = asyncio.ensure_future(cancel_soon())
        try:
            await monitor.monitor_downloads(
                ["12345"],
                [tmp_path / "lib"],
                {"12345": 1000},
                statuses.append,
                None,
                token,
            )
        finally:
            await canceller

        assert not any("re-issuing" in s for s in statuses)


def test_cold_start_retrigger_cadence_is_fast() -> None:
    """A swallowed cold-start trigger is re-knocked within seconds.

    The first ``workshop_download_item`` command is lost while the Steam
    client is still starting.  The retry cadence must stay short so the
    re-issued trigger reaches the client as soon as it is ready, instead of
    leaving the download stuck at 0% for minutes — while leaving the client
    enough time to start on its own.
    """
    from core.services.mods.download.steam_log_state_tracker import (
        NEVER_STARTED_TIMEOUT,
    )

    assert NEVER_STARTED_TIMEOUT <= 60.0
    assert TimeoutConfig.SILENT_TRIGGER_GRACE_PERIOD < NEVER_STARTED_TIMEOUT
    assert TimeoutConfig.STEAM_TRIGGER_RETRY_DELAY <= 10
