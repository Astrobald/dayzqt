"""Tests unitaires pour ModCycleEvaluator."""

import time
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest

from core.services.mods.download.mod_cycle_evaluator import (
    ModCycleEvaluator,
    ModDirScan,
    ModMonitorState,
)
from core.types.mod_progress import ModDownloadPhase

MOD_ID = "12345"


def make_state(
    acf_stale_since: float | None = None, no_activity: int = 0
) -> ModMonitorState:
    """Build a monitoring state, optionally stale past the grace."""
    state = ModMonitorState()
    if acf_stale_since is not None:
        state.acf_stale_since = acf_stale_since
    state.consecutive_no_activity = no_activity
    return state


def default_get_mod_state(mod_id: str) -> ModMonitorState:
    """Return a fresh monitoring state."""
    return ModMonitorState()


def default_progress_phase(state: ModMonitorState, percent: int) -> ModDownloadPhase:
    """Return the downloading phase by default."""
    return ModDownloadPhase.DOWNLOADING


def default_log_progress_change(state: ModMonitorState, progress: int) -> bool:
    """Report every progress change."""
    return True


def build_evaluator(
    existence_checker: Mock,
    timeout_tracker: Mock,
    validator: Mock,
    *,
    acf_manager: Any = None,
    get_mod_state: Any = None,
    remove_failed_mod: Any = None,
    download_in_progress: Any = None,
    probe_temp_progress: Any = None,
    progress_phase: Any = None,
    log_progress_change: Any = None,
) -> ModCycleEvaluator:
    """Build a ModCycleEvaluator with the given collaborators."""
    return ModCycleEvaluator(
        timeout_tracker=timeout_tracker,
        existence_checker=existence_checker,
        acf_manager=acf_manager,
        validator=validator,
        mod_states={},
        acf_error_counts={},
        get_mod_state=(
            get_mod_state if get_mod_state is not None else default_get_mod_state
        ),
        remove_failed_mod=(
            remove_failed_mod if remove_failed_mod is not None else AsyncMock()
        ),
        download_in_progress=(
            download_in_progress
            if download_in_progress is not None
            else AsyncMock(return_value=False)
        ),
        probe_temp_progress=(
            probe_temp_progress
            if probe_temp_progress is not None
            else AsyncMock(return_value=None)
        ),
        progress_phase=(
            progress_phase if progress_phase is not None else default_progress_phase
        ),
        log_progress_change=(
            log_progress_change
            if log_progress_change is not None
            else default_log_progress_change
        ),
    )


@pytest.fixture
def existence_checker() -> Mock:
    checker = Mock()
    checker.check_mod_exists = AsyncMock(return_value=True)
    return checker


@pytest.fixture
def timeout_tracker() -> Mock:
    tracker = Mock()
    tracker.should_timeout = Mock(return_value=False)
    return tracker


@pytest.fixture
def validator() -> Mock:
    validator = Mock()
    validator.validate_integrity_async = AsyncMock(
        return_value=(True, "Valid", "sha256")
    )
    validator.validate_structure = Mock(return_value=(True, []))
    validator.cleanup_temporary_folders = Mock()
    validator.app_id = 221100
    return validator


class TestModCycleEvaluator:
    """Tests for ModCycleEvaluator."""

    @pytest.mark.asyncio
    async def test_evaluate_mod_cycle_files_present(
        self,
        existence_checker: Mock,
        timeout_tracker: Mock,
        validator: Mock,
    ) -> None:
        """A mod with files on disk is validated and completed."""
        evaluator = build_evaluator(existence_checker, timeout_tracker, validator)
        scan = ModDirScan(exists=True, entry_count=1, file_count=1, size=10)
        mod_path = Path("/tmp/mod")
        state = ModMonitorState()
        outcome = await evaluator._evaluate_mod_cycle(
            mod_id=MOD_ID,
            mod_path=mod_path,
            scan=scan,
            total_size=10,
            library_paths=[],
            start_time=time.time(),
            state=state,
            cancellation_token=None,
        )
        assert outcome.succeeded is True
        assert outcome.failed is False
        assert outcome.event is not None
        assert outcome.event.phase == ModDownloadPhase.COMPLETED
        assert outcome.event.percent == 100
        validator.validate_integrity_async.assert_awaited_once_with(mod_path, 10, None)

    @pytest.mark.asyncio
    async def test_evaluate_mod_cycle_no_files(
        self,
        existence_checker: Mock,
        timeout_tracker: Mock,
        validator: Mock,
    ) -> None:
        """A mod without files on disk reports the initializing phase."""
        evaluator = build_evaluator(existence_checker, timeout_tracker, validator)
        scan = ModDirScan(exists=False, entry_count=0, file_count=0, size=0)
        state = ModMonitorState()
        outcome = await evaluator._evaluate_mod_cycle(
            mod_id=MOD_ID,
            mod_path=None,
            scan=scan,
            total_size=1000,
            library_paths=[],
            start_time=time.time(),
            state=state,
            cancellation_token=None,
        )
        assert outcome.succeeded is False
        assert outcome.failed is False
        assert outcome.event is not None
        assert outcome.event.phase == ModDownloadPhase.INITIALIZING
        assert outcome.event.percent == 0

    def test_mod_timed_out_by_progress_with_temp_progress(
        self,
        existence_checker: Mock,
        timeout_tracker: Mock,
        validator: Mock,
    ) -> None:
        """Temp-folder progress feeds the adaptive timeout."""
        evaluator = build_evaluator(existence_checker, timeout_tracker, validator)
        state = ModMonitorState()
        state.last_temp_progress = (500, 1000, 50)
        evaluator._mod_states[MOD_ID] = state
        timeout_tracker.should_timeout = Mock(return_value=True)
        result = evaluator._mod_timed_out_by_progress(MOD_ID, {MOD_ID: 1000}, {})
        assert result is True
        timeout_tracker.should_timeout.assert_called_once_with(MOD_ID, 50)

    def test_mod_timed_out_by_progress_without_progress(
        self,
        existence_checker: Mock,
        timeout_tracker: Mock,
        validator: Mock,
    ) -> None:
        """Without scan or temp progress, the timeout sees 0 percent."""
        evaluator = build_evaluator(existence_checker, timeout_tracker, validator)
        timeout_tracker.should_timeout = Mock(return_value=False)
        result = evaluator._mod_timed_out_by_progress(MOD_ID, {MOD_ID: 1000}, {})
        assert result is False
        timeout_tracker.should_timeout.assert_called_once_with(MOD_ID, 0)

    @pytest.mark.asyncio
    async def test_stale_acf_timed_out_after_grace(
        self,
        existence_checker: Mock,
        timeout_tracker: Mock,
        validator: Mock,
    ) -> None:
        """A stale ACF with sustained inactivity and no download times out."""
        state = make_state(acf_stale_since=time.time() - 1000.0, no_activity=6)
        download_in_progress = AsyncMock(return_value=False)
        evaluator = build_evaluator(
            existence_checker,
            timeout_tracker,
            validator,
            get_mod_state=lambda mod_id: state,
            download_in_progress=download_in_progress,
        )
        result = await evaluator._stale_acf_timed_out(MOD_ID, [], {}, time.time())
        assert result is True
        download_in_progress.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_stale_acf_timed_out_false_when_download_in_progress(
        self,
        existence_checker: Mock,
        timeout_tracker: Mock,
        validator: Mock,
    ) -> None:
        """A stale ACF is kept while a download is in progress."""
        state = make_state(acf_stale_since=time.time() - 1000.0, no_activity=6)
        download_in_progress = AsyncMock(return_value=True)
        evaluator = build_evaluator(
            existence_checker,
            timeout_tracker,
            validator,
            get_mod_state=lambda mod_id: state,
            download_in_progress=download_in_progress,
        )
        result = await evaluator._stale_acf_timed_out(MOD_ID, [], {}, time.time())
        assert result is False
        download_in_progress.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_stale_acf_timed_out_false_within_grace(
        self,
        existence_checker: Mock,
        timeout_tracker: Mock,
        validator: Mock,
    ) -> None:
        """A stale ACF before the grace period is not timed out."""
        state = make_state(acf_stale_since=time.time() - 1.0, no_activity=10)
        download_in_progress = AsyncMock(return_value=False)
        evaluator = build_evaluator(
            existence_checker,
            timeout_tracker,
            validator,
            get_mod_state=lambda mod_id: state,
            download_in_progress=download_in_progress,
        )
        result = await evaluator._stale_acf_timed_out(MOD_ID, [], {}, time.time())
        assert result is False
        download_in_progress.assert_not_awaited()
