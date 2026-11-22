"""
Unit tests for the progress tracking utilities.
"""

import unittest
from unittest.mock import Mock

from core.utils.progress_tracker import (
    create_parallel_progress,
    create_stepped_progress,
)


class TestProgressTracker(unittest.TestCase):
    """Test cases for the progress tracking functions."""

    def setUp(self) -> None:
        self.callback = Mock()
        self.logger = Mock()

    def test_create_stepped_progress(self) -> None:
        """Test create_stepped_progress convenience function."""
        step_completed = create_stepped_progress(self.callback, 5, final_progress=90)

        step_completed()
        self.callback.assert_called_with(18)  # 90/5 = 18

        step_completed()
        self.callback.assert_called_with(36)  # 2*18 = 36

        step_completed()
        step_completed()
        step_completed()
        self.callback.assert_called_with(90)  # 5*18 = 90

    def test_create_parallel_progress(self) -> None:
        """Test create_parallel_progress convenience function."""
        task_completed = create_parallel_progress(self.callback, 4, final_progress=80)

        task_completed()
        self.callback.assert_called_with(20)  # 80/4 = 20

        task_completed()
        self.callback.assert_called_with(40)  # 2*20 = 40

        task_completed()
        task_completed()
        self.callback.assert_called_with(80)  # 4*20 = 80

    def test_no_callback(self) -> None:
        """Test behavior with no callback."""
        step_completed = create_stepped_progress(None, 5)

        # Should not raise any errors
        step_completed()
        step_completed()

    def test_final_progress_calculation(self) -> None:
        """Test final progress calculation accuracy."""
        callback = Mock()

        # Test with different final_progress values
        for final_progress in [50, 75, 95, 100]:
            step_completed = create_stepped_progress(callback, 4, final_progress)

            for i in range(4):
                step_completed()
                expected = int(((i + 1) / 4) * final_progress)
                callback.assert_called_with(expected)

    def test_zero_steps(self) -> None:
        """Test behavior with zero steps."""
        callback = Mock()

        step_completed = create_stepped_progress(callback, 0)
        step_completed()

        # Should not call callback since no steps to complete
        callback.assert_not_called()

    def test_single_step(self) -> None:
        """Test behavior with single step."""
        callback = Mock()

        step_completed = create_stepped_progress(callback, 1, final_progress=100)
        step_completed()

        callback.assert_called_with(100)


class TestIntegrationScenarios(unittest.TestCase):
    """Integration tests for real-world scenarios."""

    def test_battlemetrics_scenario(self) -> None:
        """Test BattleMetrics 19 regions scenario."""
        callback = Mock()

        # Simulate 19 regions completing
        region_completed = create_parallel_progress(callback, 19, final_progress=95)

        for i in range(19):
            region_completed()
            expected = int(((i + 1) / 19) * 95)
            callback.assert_called_with(expected)

    def test_steam_api_scenario(self) -> None:
        """Test Steam API filters scenario."""
        callback = Mock()

        # Simulate 8 filters completing
        filter_completed = create_stepped_progress(callback, 8, final_progress=100)

        for i in range(8):
            filter_completed()
            expected = int(((i + 1) / 8) * 100)
            callback.assert_called_with(expected)

    def test_partial_completion(self) -> None:
        """Test partial completion scenarios."""
        callback = Mock()

        step_completed = create_stepped_progress(callback, 10, final_progress=80)

        # Complete only 3 out of 10 steps
        for i in range(3):
            step_completed()
            expected = int(((i + 1) / 10) * 80)
            callback.assert_called_with(expected)

        # Should be at 24% (3/10 * 80)
        self.assertEqual(callback.call_args_list[-1][0][0], 24)


if __name__ == "__main__":
    unittest.main()
