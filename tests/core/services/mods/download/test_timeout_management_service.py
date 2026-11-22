"""Tests for TimeoutManagementService.

Covers setup, should_timeout (reset and expiry paths), get_remaining_time,
remove_mod, and get_timeout_info.
"""

import time
from unittest.mock import MagicMock, patch

import pytest

from core.config.app_config import TimeoutConfig
from core.services.mods.download.timeout_management_service import (
    ModTimeoutInfo,
    TimeoutManagementService,
)


@pytest.fixture
def service() -> TimeoutManagementService:
    return TimeoutManagementService()


class TestSetupModTimeout:
    """Tests for TimeoutManagementService.setup_mod_timeout()."""

    def test_sets_mod_timeout_info(self, service: TimeoutManagementService) -> None:
        service.setup_mod_timeout("12345", 1024 * 1024 * 1024)

        assert "12345" in service.mod_timeouts
        info = service.mod_timeouts["12345"]
        assert info.total_size == 1024 * 1024 * 1024
        assert info.last_progress == 0
        assert info.timeout == TimeoutConfig.calculate_adaptive_timeout(
            1024 * 1024 * 1024
        )
        assert info.start_time > 0
        assert info.last_reset_time > 0

    def test_overwrites_existing_entry(self, service: TimeoutManagementService) -> None:
        service.setup_mod_timeout("abc", 100)
        first_timeout = service.mod_timeouts["abc"].timeout
        time.sleep(0.01)
        service.setup_mod_timeout("abc", 100)
        assert service.mod_timeouts["abc"].timeout == first_timeout

    def test_small_mod_uses_minimum_timeout(
        self, service: TimeoutManagementService
    ) -> None:
        service.setup_mod_timeout("small_mod", 100)

        assert (
            service.mod_timeouts["small_mod"].timeout
            == TimeoutConfig.MOD_DOWNLOAD_MINIMUM
        )


class TestShouldTimeout:
    """Tests for TimeoutManagementService.should_timeout()."""

    def test_nonexistent_mod_returns_false(
        self, service: TimeoutManagementService
    ) -> None:
        assert service.should_timeout("nonexistent", 50) is False

    def test_no_progress_no_timeout_within_window(
        self, service: TimeoutManagementService
    ) -> None:
        service.setup_mod_timeout("mod1", 1024 * 1024 * 1024)
        # Immediately after setup, elapsed ≈ 0, so no timeout
        assert service.should_timeout("mod1", 0) is False

    def test_timeout_expires_when_no_progress(
        self, service: TimeoutManagementService
    ) -> None:
        service.setup_mod_timeout("mod1", 1024 * 1024 * 1024)
        info = service.mod_timeouts["mod1"]
        # Simulate that enough time has passed to exceed the timeout
        info.start_time = time.time() - info.timeout - 1.0

        assert service.should_timeout("mod1", 0) is True

    def test_progress_below_threshold_does_not_reset(
        self, service: TimeoutManagementService
    ) -> None:
        service.setup_mod_timeout("mod1", 1024 * 1024 * 1024)
        info = service.mod_timeouts["mod1"]
        original_start = info.start_time

        threshold = int(TimeoutConfig.TIMEOUT_RESET_THRESHOLD * 100)
        progress_below = threshold - 1
        service.should_timeout("mod1", progress_below)

        # last_progress is NOT updated when below threshold (code only
        # updates it inside the >= branch)
        assert info.last_progress == 0
        assert info.start_time == original_start

    def test_progress_meets_threshold_resets_timeout(
        self, service: TimeoutManagementService
    ) -> None:
        service.setup_mod_timeout("mod1", 1024 * 1024 * 1024)
        info = service.mod_timeouts["mod1"]
        original_start = info.start_time

        threshold = int(TimeoutConfig.TIMEOUT_RESET_THRESHOLD * 100)
        service.should_timeout("mod1", threshold)

        assert info.last_progress == threshold
        assert info.start_time > original_start
        new_timeout = TimeoutConfig.calculate_adaptive_timeout(
            info.total_size, threshold
        )
        assert info.timeout == new_timeout

    def test_progress_above_threshold_resets_timeout(
        self, service: TimeoutManagementService
    ) -> None:
        service.setup_mod_timeout("mod1", 1024 * 1024 * 1024)

        result = service.should_timeout("mod1", 15)

        assert result is False
        info = service.mod_timeouts["mod1"]
        assert info.last_progress == 15

    def test_progress_reset_does_not_timeout_even_if_elapsed_large(
        self, service: TimeoutManagementService
    ) -> None:
        service.setup_mod_timeout("mod1", 1024 * 1024 * 1024)
        info = service.mod_timeouts["mod1"]
        # Push start_time far into the past
        info.start_time = time.time() - 999999

        result = service.should_timeout("mod1", 15)
        assert result is False

    def test_negative_progress_diff_does_not_reset(self) -> None:
        service = TimeoutManagementService()
        service.setup_mod_timeout("mod1", 1024 * 1024 * 1024)
        service.should_timeout("mod1", 50)  # sets last_progress to 50

        # Now progress goes backwards (50 -> 30), diff is -20
        info = service.mod_timeouts["mod1"]
        result = service.should_timeout("mod1", 30)
        assert result is False
        assert info.last_progress == 50  # unchanged


class TestGetRemainingTime:
    """Tests for TimeoutManagementService.get_remaining_time()."""

    def test_returns_remaining_for_tracked_mod(
        self, service: TimeoutManagementService
    ) -> None:
        service.setup_mod_timeout("mod1", 1024 * 1024 * 1024)
        info = service.mod_timeouts["mod1"]
        info.timeout = 60.0
        info.start_time = time.time() - 30.0

        remaining = service.get_remaining_time("mod1")
        assert remaining is not None
        assert 29.0 <= remaining <= 31.0

    def test_returns_none_for_untracked_mod(
        self, service: TimeoutManagementService
    ) -> None:
        assert service.get_remaining_time("nonexistent") is None

    def test_returns_zero_when_timeout_exceeded(
        self, service: TimeoutManagementService
    ) -> None:
        service.setup_mod_timeout("mod1", 1024 * 1024 * 1024)
        info = service.mod_timeouts["mod1"]
        info.timeout = 10.0
        info.start_time = time.time() - 30.0

        remaining = service.get_remaining_time("mod1")
        assert remaining == 0.0


class TestRemoveMod:
    """Tests for TimeoutManagementService.remove_mod()."""

    def test_removes_tracked_mod(self, service: TimeoutManagementService) -> None:
        service.setup_mod_timeout("mod1", 1024 * 1024 * 1024)
        assert "mod1" in service.mod_timeouts

        service.remove_mod("mod1")
        assert "mod1" not in service.mod_timeouts

    def test_remove_nonexistent_mod_is_noop(
        self, service: TimeoutManagementService
    ) -> None:
        service.remove_mod("nonexistent")
        assert len(service.mod_timeouts) == 0


class TestGetTimeoutInfo:
    """Tests for TimeoutManagementService.get_timeout_info()."""

    def test_returns_info_for_tracked_mod(
        self, service: TimeoutManagementService
    ) -> None:
        service.setup_mod_timeout("mod1", 1024 * 1024 * 1024)

        info = service.get_timeout_info("mod1")
        assert info is not None
        assert isinstance(info, ModTimeoutInfo)
        assert info.total_size == 1024 * 1024 * 1024

    def test_returns_none_for_untracked_mod(
        self, service: TimeoutManagementService
    ) -> None:
        assert service.get_timeout_info("nonexistent") is None


class TestModTimeoutInfo:
    """Tests for ModTimeoutInfo dataclass."""

    def test_mod_timeout_info_attributes(self) -> None:
        info = ModTimeoutInfo(
            timeout=60.0,
            start_time=1000.0,
            last_progress=50,
            last_reset_time=2000.0,
            total_size=5000,
        )
        assert info.timeout == 60.0
        assert info.start_time == 1000.0
        assert info.last_progress == 50
        assert info.last_reset_time == 2000.0
        assert info.total_size == 5000

    def test_mod_timeout_info_defaults(self) -> None:
        info = ModTimeoutInfo(
            timeout=0,
            start_time=0,
            last_progress=0,
            last_reset_time=0,
            total_size=0,
        )
        assert info.timeout == 0
        assert info.last_progress == 0


class TestIntegrationWithTimeoutConfig:
    """Integration tests verifying interaction with TimeoutConfig."""

    @patch("core.services.mods.download.timeout_management_service.time")
    def test_should_timeout_uses_time_module(
        self, mock_time: MagicMock, service: TimeoutManagementService
    ) -> None:
        mock_time.time.return_value = 1000.0
        service.setup_mod_timeout("mod1", 1024 * 1024 * 1024)
        info = service.mod_timeouts["mod1"]
        info.timeout = 5.0
        info.start_time = 1000.0

        mock_time.time.return_value = 1006.0
        assert service.should_timeout("mod1", 0) is True

    @patch("core.services.mods.download.timeout_management_service.time")
    def test_get_remaining_time_uses_time_module(
        self, mock_time: MagicMock, service: TimeoutManagementService
    ) -> None:
        mock_time.time.return_value = 1000.0
        service.setup_mod_timeout("mod1", 1024 * 1024 * 1024)
        info = service.mod_timeouts["mod1"]
        info.timeout = 60.0
        info.start_time = 1000.0

        mock_time.time.return_value = 1030.0
        remaining = service.get_remaining_time("mod1")
        assert remaining is not None
        assert remaining == 30.0
