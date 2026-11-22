#!/usr/bin/env python3
"""
Tests for adaptive timeout functionality.
"""

import time
from unittest.mock import Mock

import pytest

from core.config.app_config import TimeoutConfig
from core.services.mods.download.timeout_management_service import (
    TimeoutManagementService,
)


class TestAdaptiveTimeout:
    """Test adaptive timeout functionality."""

    def test_timeout_config_basic_values(self) -> None:
        """Test that timeout config has correct values."""
        assert TimeoutConfig.MOD_DOWNLOAD_BASE_TIMEOUT == 300  # 5 minutes per mod
        assert TimeoutConfig.MOD_DOWNLOAD_MINIMUM == 300  # 5 minutes minimum
        assert TimeoutConfig.MOD_DOWNLOAD_MAXIMUM == 14400  # 4 hours maximum
        assert TimeoutConfig.TIMEOUT_RESET_THRESHOLD == 0.1  # 10% progress threshold

    def test_calculate_adaptive_timeout_small_mod(self) -> None:
        """Test timeout calculation for small mod."""
        # 100MB mod
        timeout = TimeoutConfig.calculate_adaptive_timeout(100 * 1024 * 1024)
        # Should be minimum 5 minutes
        assert timeout == TimeoutConfig.MOD_DOWNLOAD_MINIMUM

    def test_calculate_adaptive_timeout_large_mod(self) -> None:
        """Test timeout calculation for large mod."""
        # 10GB mod
        timeout = TimeoutConfig.calculate_adaptive_timeout(10 * 1024 * 1024 * 1024)
        # 10GB * 300s/GB = 3000s (50 minutes)
        expected = 10 * 300  # 50 minutes
        assert timeout == expected

    def test_calculate_adaptive_timeout_with_progress(self) -> None:
        """Test timeout adjustment based on progress."""
        # 10GB mod with 50% progress
        timeout = TimeoutConfig.calculate_adaptive_timeout(
            10 * 1024 * 1024 * 1024, current_progress=50
        )
        # Should be reduced proportionally: 50% of original
        expected = int(10 * 300 * 0.5)  # 25 minutes
        assert timeout == expected

    def test_calculate_adaptive_timeout_very_large_mod(self) -> None:
        """Test timeout for very large mod gets capped at maximum."""
        # 50GB mod (should be capped at 4 hours)
        timeout = TimeoutConfig.calculate_adaptive_timeout(50 * 1024 * 1024 * 1024)
        # Should be capped at maximum
        assert timeout == TimeoutConfig.MOD_DOWNLOAD_MAXIMUM

    def test_mod_timeout_tracker_setup(self) -> None:
        """Test TimeoutManagementService setup."""
        tracker = TimeoutManagementService()

        # Setup timeout for 2GB mod
        tracker.setup_mod_timeout("123456", 2 * 1024 * 1024 * 1024)

        assert "123456" in tracker.mod_timeouts
        timeout_info = tracker.mod_timeouts["123456"]
        assert timeout_info.total_size == 2 * 1024 * 1024 * 1024
        assert timeout_info.last_progress == 0
        assert timeout_info.timeout > 0

    def test_mod_timeout_tracker_no_timeout_initially(self) -> None:
        """Test that new mods don't timeout immediately."""
        tracker = TimeoutManagementService()
        tracker.setup_mod_timeout("123456", 1024 * 1024 * 1024)

        # Should not timeout immediately
        assert not tracker.should_timeout("123456", 0)

    def test_mod_timeout_tracker_progress_reset(self) -> None:
        """Test timeout reset when progress is made."""
        tracker = TimeoutManagementService()

        # Setup with very short timeout for testing
        tracker.mod_timeouts["123456"] = Mock(
            timeout=1.0,  # 1 second timeout
            start_time=time.time(),
            last_progress=0,
            last_reset_time=time.time(),
            total_size=1024 * 1024 * 1024,
        )

        # Make some progress (should reset timeout)
        assert not tracker.should_timeout("123456", 15)  # 15% progress

        # Check that timeout was reset (start_time updated)
        timeout_info = tracker.mod_timeouts["123456"]
        assert timeout_info.last_progress == 15

    def test_mod_timeout_tracker_actual_timeout(self) -> None:
        """Test that mods actually timeout when no progress."""
        tracker = TimeoutManagementService()

        # Setup with short timeout
        tracker.setup_mod_timeout("123456", 1024 * 1024 * 1024)

        # Override with very short timeout for testing
        tracker.mod_timeouts["123456"].timeout = 0.1
        tracker.mod_timeouts["123456"].start_time = time.time() - 0.2  # 200ms ago

        # Should timeout now
        assert tracker.should_timeout("123456", 0)

    def test_mod_timeout_tracker_remove_mod(self) -> None:
        """Test mod removal from tracking."""
        tracker = TimeoutManagementService()
        tracker.setup_mod_timeout("123456", 1024 * 1024 * 1024)

        assert "123456" in tracker.mod_timeouts

        tracker.remove_mod("123456")
        assert "123456" not in tracker.mod_timeouts

    def test_mod_timeout_tracker_get_remaining_time(self) -> None:
        """Test remaining time calculation."""
        tracker = TimeoutManagementService()
        tracker.setup_mod_timeout("123456", 1024 * 1024 * 1024)

        # Override with known timeout
        tracker.mod_timeouts["123456"].timeout = 60.0
        tracker.mod_timeouts["123456"].start_time = time.time() - 30.0  # 30s ago

        remaining = tracker.get_remaining_time("123456")
        assert remaining is not None
        assert 29.0 <= remaining <= 31.0  # Should be ~30s remaining

    def test_mod_timeout_tracker_nonexistent_mod(self) -> None:
        """Test behavior with non-existent mod."""
        tracker = TimeoutManagementService()

        # Should not timeout non-existent mod
        assert not tracker.should_timeout("nonexistent", 0)
        assert tracker.get_remaining_time("nonexistent") is None

    def test_timeout_reset_threshold_logic(self) -> None:
        """Test that timeout resets at correct progress threshold."""
        tracker = TimeoutManagementService()
        tracker.setup_mod_timeout("123456", 1024 * 1024 * 1024)

        # Setup mock timeout info
        tracker.mod_timeouts["123456"] = Mock(
            timeout=100.0,
            start_time=time.time(),
            last_progress=0,
            last_reset_time=time.time(),
            total_size=1024 * 1024 * 1024,
        )

        # 5% progress (below 10% threshold) - should not reset
        assert not tracker.should_timeout("123456", 5)

        # 15% progress (above 10% threshold) - should reset
        assert not tracker.should_timeout("123456", 15)

        # Check that last_progress was updated
        assert tracker.mod_timeouts["123456"].last_progress == 15

    def test_adaptive_timeout_real_world_scenarios(self) -> None:
        """Test timeout calculations with real-world scenarios."""

        # Scenario 1: Small mod (50MB)
        timeout_50mb = TimeoutConfig.calculate_adaptive_timeout(50 * 1024 * 1024)
        assert timeout_50mb == TimeoutConfig.MOD_DOWNLOAD_MINIMUM  # 5 min minimum

        # Scenario 2: Medium mod (1GB)
        timeout_1gb = TimeoutConfig.calculate_adaptive_timeout(1024 * 1024 * 1024)
        assert timeout_1gb == 300  # 5 minutes per GB

        # Scenario 3: Large mod (5GB)
        timeout_5gb = TimeoutConfig.calculate_adaptive_timeout(5 * 1024 * 1024 * 1024)
        assert timeout_5gb == 1500  # 25 minutes

        # Scenario 4: Very large mod (10GB) with 80% progress
        timeout_10gb_80 = TimeoutConfig.calculate_adaptive_timeout(
            10 * 1024 * 1024 * 1024, current_progress=80
        )
        assert timeout_10gb_80 == 600  # 20% of 50 minutes = 10 minutes


if __name__ == "__main__":
    pytest.main([__file__])
