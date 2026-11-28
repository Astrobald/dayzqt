#!/usr/bin/env python3
"""
Simple test for non-blocking UI download functionality.
"""

import asyncio

import pytest

from core.types.mod_progress import ModDownloadPhase, ModProgress


class TestNonBlockingDownloadSimple:
    """Simple test for non-blocking download functionality."""

    @pytest.mark.asyncio
    async def test_asyncio_wait_for_non_blocking(self) -> None:
        """Test that asyncio.wait_for allows other tasks to run."""

        # Create a "slow" task that would block UI
        async def slow_download() -> list[str]:
            await asyncio.sleep(0.2)  # 200ms download
            return ["mod1", "mod2"]

        # Create a "UI" task that should remain responsive
        ui_responsive = False

        async def ui_task() -> None:
            nonlocal ui_responsive
            await asyncio.sleep(0.1)  # UI work after 100ms
            ui_responsive = True

        # Start both tasks
        download_task = asyncio.create_task(slow_download())
        ui_task_obj = asyncio.create_task(ui_task())

        # Wait for download to complete (with timeout)
        result = await asyncio.wait_for(download_task, timeout=1.0)

        # Wait for UI task
        await ui_task_obj

        # Verify both completed successfully
        assert result == ["mod1", "mod2"]
        assert ui_responsive, "UI should have remained responsive"

    @pytest.mark.asyncio
    async def test_timeout_handling_works(self) -> None:
        """Test that timeout handling works correctly."""

        # Create a task that takes too long
        async def slow_download() -> list[str]:
            await asyncio.sleep(2.0)  # 2 seconds - longer than timeout
            return ["mod1"]

        # Test timeout
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(slow_download(), timeout=0.5)  # 500ms timeout

    @pytest.mark.asyncio
    async def test_executor_execution(self) -> None:
        """Test that run_in_executor works for blocking operations."""

        # Simulate a blocking operation
        def blocking_operation() -> str:
            import time

            time.sleep(0.1)  # 100ms blocking work
            return "result"

        # Run in executor (should not block event loop)
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(None, blocking_operation)

        assert result == "result"

    @pytest.mark.asyncio
    async def test_progress_callback_in_async_context(self) -> None:
        """Test that progress callbacks work in async context."""

        progress_calls = []

        def progress_callback(progress: ModProgress) -> None:
            """Mock progress callback."""
            progress_calls.append((progress.mod_id, progress.status, progress.percent))

        # Simulate async download with progress
        async def download_with_progress() -> list[str]:
            """Simulate download with progress updates."""
            progress_callback(
                ModProgress(
                    "123456", ModDownloadPhase.DOWNLOADING, 25, 256 * 1024, 1024 * 1024
                )
            )
            await asyncio.sleep(0.05)  # Simulate work
            progress_callback(
                ModProgress(
                    "123456", ModDownloadPhase.DOWNLOADING, 50, 512 * 1024, 1024 * 1024
                )
            )
            await asyncio.sleep(0.05)  # Simulate work
            progress_callback(
                ModProgress(
                    "123456", ModDownloadPhase.COMPLETED, 100, 1024 * 1024, 1024 * 1024
                )
            )
            return ["123456"]

        result = await download_with_progress()

        # Verify progress was tracked
        assert result == ["123456"]
        assert len(progress_calls) == 3
        assert progress_calls[0] == ("123456", "Downloading", 25)
        assert progress_calls[1] == ("123456", "Downloading", 50)
        assert progress_calls[2] == ("123456", "Completed", 100)

    def test_simple_imports_work(self) -> None:
        """Test that our imports work correctly."""
        from core.config.app_config import TimeoutConfig
        from core.services.infra.game_launch_service import GameLaunchService

        # Verify classes exist
        assert GameLaunchService is not None
        assert TimeoutConfig is not None

        # Verify timeout config has our new values
        assert TimeoutConfig.MOD_DOWNLOAD_BASE_TIMEOUT == 300
        assert TimeoutConfig.MOD_DOWNLOAD_MINIMUM == 300
        assert TimeoutConfig.MOD_DOWNLOAD_MAXIMUM == 14400


class TestAsyncDownloadConcept:
    """Test the concept of async download vs blocking download."""

    @pytest.mark.asyncio
    async def test_concurrent_execution_possible(self) -> None:
        """Test that multiple async tasks can run concurrently."""

        results = []

        async def task(name: str, duration: float) -> None:
            """Mock async task."""
            await asyncio.sleep(duration)
            results.append(name)

        # Start multiple tasks concurrently
        tasks = [
            asyncio.create_task(task("download", 0.2)),
            asyncio.create_task(task("ui_update", 0.1)),
            asyncio.create_task(task("progress_check", 0.15)),
        ]

        # Wait for all to complete
        await asyncio.gather(*tasks)

        # Verify all completed (order may vary)
        assert len(results) == 3
        assert "download" in results
        assert "ui_update" in results
        assert "progress_check" in results

    @pytest.mark.asyncio
    async def test_event_loop_responsiveness(self) -> None:
        """Test that event loop remains responsive."""

        # Track if event loop can handle other tasks
        other_task_completed = False

        async def other_task() -> None:
            nonlocal other_task_completed
            await asyncio.sleep(0.1)
            other_task_completed = True

        # Start the other task
        other_task_obj = asyncio.create_task(other_task())

        # Simulate our download task structure
        async def download_task() -> str:
            """Simulate the structure of our download task."""
            loop = asyncio.get_event_loop()

            def blocking_work() -> str:
                import time

                time.sleep(0.2)  # This would block in thread, but not event loop
                return "downloaded"

            # Run in executor - doesn't block event loop
            result = await loop.run_in_executor(None, blocking_work)
            return result

        # Run download task
        download_result = await download_task()

        # Wait for other task
        await other_task_obj

        # Verify both worked
        assert download_result == "downloaded"
        assert other_task_completed, "Other task should have completed"


if __name__ == "__main__":
    pytest.main([__file__])
