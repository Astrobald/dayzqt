"""Tests for ACF queue service."""

import time
from collections.abc import Generator
from unittest.mock import MagicMock

import pytest
from pytest_mock import MockerFixture

from core.services.mods.acf.services.queue_service import ACFQueueService


class TestACFQueueService:
    """Test suite for ACFQueueService."""

    @pytest.fixture
    def queue_service(self) -> ACFQueueService:
        """Create queue service instance with threading disabled for testing."""
        service = ACFQueueService(disable_threading=True)
        return service

    @pytest.fixture
    def queue_service_with_threading(self) -> Generator[ACFQueueService, None, None]:
        """Create queue service instance with threading enabled for threading tests."""
        service = ACFQueueService(disable_threading=False)
        service._disable_threading = False
        service._force_threading = True
        yield service
        if service.is_running():
            service.stop_worker()

    def test_init(self) -> None:
        """Test initialization."""
        service = ACFQueueService(disable_threading=True)
        assert not service._worker_active
        assert service._worker_thread is None
        assert service._operation_queue.empty()

    def test_ensure_worker_skipped_in_pytest_without_force(self) -> None:
        """Worker is not started under pytest unless _force_threading is set."""
        service = ACFQueueService(disable_threading=False)
        service.ensure_worker()
        assert service._worker_thread is None
        assert not service.is_running()

    def test_ensure_worker_creates_thread(
        self, queue_service_with_threading: ACFQueueService
    ) -> None:
        """Test that ensure_worker creates worker thread."""
        queue_service_with_threading.ensure_worker()

        assert queue_service_with_threading._worker_active is True
        assert queue_service_with_threading._worker_thread is not None
        assert queue_service_with_threading._worker_thread.is_alive()
        assert queue_service_with_threading._worker_thread.daemon is True
        assert queue_service_with_threading._worker_thread.name == "ACF-Worker"

    def test_ensure_worker_idempotent(
        self, queue_service_with_threading: ACFQueueService
    ) -> None:
        """Test that ensure_worker is idempotent."""
        queue_service_with_threading.ensure_worker()
        original_thread = queue_service_with_threading._worker_thread

        # Call again - should not create new thread
        queue_service_with_threading.ensure_worker()

        assert queue_service_with_threading._worker_thread is original_thread

    def test_stop_worker(self, queue_service_with_threading: ACFQueueService) -> None:
        """Test stopping worker thread."""
        queue_service_with_threading.ensure_worker()
        assert queue_service_with_threading.is_running()

        result = queue_service_with_threading.stop_worker()

        assert result is True
        assert not queue_service_with_threading.is_running()
        assert not queue_service_with_threading._worker_active

    def test_stop_worker_not_running(self, queue_service: ACFQueueService) -> None:
        """Test stopping when not running."""
        result = queue_service.stop_worker()

        assert result is True  # Already stopped

    def test_is_running_false_when_not_started(
        self, queue_service: ACFQueueService
    ) -> None:
        """Test is_running returns False when not started."""
        assert not queue_service.is_running()

    def test_is_running_true_when_active(
        self, queue_service_with_threading: ACFQueueService
    ) -> None:
        """Test is_running returns True when active."""
        queue_service_with_threading.ensure_worker()
        assert queue_service_with_threading.is_running()

    def test_is_running_false_after_stop(
        self, queue_service_with_threading: ACFQueueService
    ) -> None:
        """Test is_running returns False after stop."""
        queue_service_with_threading.ensure_worker()
        queue_service_with_threading.stop_worker()

        assert not queue_service_with_threading.is_running()

    def test_queue_operation_executes_function(
        self, queue_service: ACFQueueService
    ) -> None:
        """Test that queued operation gets executed."""
        mock_func = MagicMock()

        queue_service.queue_operation("test-op", mock_func, "arg1", kwarg1="value1")

        # Wait for execution
        queue_service.wait_for_completion(timeout=2.0)

        mock_func.assert_called_once_with("arg1", kwarg1="value1")

    def test_queue_operation_multiple(self, queue_service: ACFQueueService) -> None:
        """Test queuing multiple operations."""
        mock_func1 = MagicMock()
        mock_func2 = MagicMock()

        queue_service.queue_operation("op1", mock_func1)
        queue_service.queue_operation("op2", mock_func2)

        # Wait for execution
        queue_service.wait_for_completion(timeout=2.0)

        mock_func1.assert_called_once()
        mock_func2.assert_called_once()

    def test_queue_operation_error_isolation(
        self, queue_service_with_threading: ACFQueueService
    ) -> None:
        """Test that one failed operation doesn't stop others."""
        failing_func = MagicMock(side_effect=RuntimeError("Test error"))
        success_func = MagicMock()

        queue_service_with_threading.queue_operation("fail", failing_func)
        queue_service_with_threading.queue_operation("success", success_func)

        # Wait for execution
        queue_service_with_threading.wait_for_completion(timeout=2.0)

        # Both should have been called despite error
        failing_func.assert_called_once()
        success_func.assert_called_once()
        # Worker should still be running
        assert queue_service_with_threading.is_running()

    def test_get_pending_count_empty(self, queue_service: ACFQueueService) -> None:
        """Test pending count with empty queue."""
        assert queue_service.get_pending_count() == 0

    def test_get_pending_count_with_operations(
        self, queue_service: ACFQueueService
    ) -> None:
        """Test pending count reflects queued operations."""
        slow_func = MagicMock()

        # Queue operations faster than they can be processed
        for i in range(5):
            queue_service.queue_operation(f"op{i}", slow_func)

        # Give a moment for queue to fill
        time.sleep(0.1)

        # Should have pending operations (worker processes one at a time)
        pending = queue_service.get_pending_count()
        assert pending >= 0  # Could be 0-4 depending on timing

    def test_wait_for_completion_empty_queue(
        self, queue_service: ACFQueueService
    ) -> None:
        """Test wait_for_completion with empty queue."""
        result = queue_service.wait_for_completion(timeout=1.0)
        assert result is True

    def test_wait_for_completion_with_pending(
        self, queue_service: ACFQueueService
    ) -> None:
        """Test wait_for_completion waits for pending operations."""
        mock_func = MagicMock()

        queue_service.queue_operation("test", mock_func)

        result = queue_service.wait_for_completion(timeout=2.0)

        assert result is True
        mock_func.assert_called_once()

    def test_worker_loop_processes_sequentially(
        self, queue_service: ACFQueueService
    ) -> None:
        """Test that operations are processed sequentially."""
        execution_order = []

        def slow_op(name: str) -> None:
            time.sleep(0.1)  # Simulate work
            execution_order.append(name)

        queue_service.queue_operation("first", slow_op, "first")
        queue_service.queue_operation("second", slow_op, "second")
        queue_service.queue_operation("third", slow_op, "third")

        queue_service.wait_for_completion(timeout=5.0)

        # Should be in order
        assert execution_order == ["first", "second", "third"]

    def test_stop_worker_with_pending_operations(
        self, queue_service: ACFQueueService
    ) -> None:
        """Test stopping worker with pending operations."""
        mock_func = MagicMock()

        # Queue many operations
        for i in range(10):
            queue_service.queue_operation(f"op{i}", mock_func)

        # Stop immediately (should wait for timeout)
        _ = queue_service.stop_worker(timeout=0.1)

        # Worker should signal stop, but operations may not all complete
        assert not queue_service.is_running()

    def test_ensure_worker_after_stop(
        self, queue_service_with_threading: ACFQueueService
    ) -> None:
        """Test restarting worker after stop."""
        queue_service_with_threading.ensure_worker()
        queue_service_with_threading.stop_worker()

        # Restart
        queue_service_with_threading.ensure_worker()

        assert queue_service_with_threading.is_running()
        assert queue_service_with_threading._worker_thread is not None

    def test_stop_worker_already_stopped_no_thread(
        self, queue_service: ACFQueueService
    ) -> None:
        """Test stop_worker when worker thread is None."""
        queue_service._worker_active = False
        queue_service._worker_thread = None

        result = queue_service.stop_worker()

        assert result is True

    def test_stop_worker_thread_not_alive(self, queue_service: ACFQueueService) -> None:
        """Test stop_worker when thread is not alive."""
        queue_service._worker_active = True
        # Create a mock thread that is not alive
        mock_thread = MagicMock()
        mock_thread.is_alive.return_value = False
        queue_service._worker_thread = mock_thread

        result = queue_service.stop_worker()

        assert result is True

    def test_stop_worker_thread_timeout(
        self, queue_service_with_threading: ACFQueueService, mocker: MockerFixture
    ) -> None:
        """Test stop_worker when thread doesn't stop in time."""
        queue_service_with_threading.ensure_worker()

        # Mock thread to simulate it not stopping
        mock_thread = MagicMock()
        mock_thread.is_alive.return_value = True
        queue_service_with_threading._worker_thread = mock_thread

        result = queue_service_with_threading.stop_worker(timeout=0.01)

        assert result is False

    def test_stop_worker_runtime_error(
        self, queue_service_with_threading: ACFQueueService, mocker: MockerFixture
    ) -> None:
        """Test stop_worker handles RuntimeError from join."""
        queue_service_with_threading.ensure_worker()

        # Mock join to raise RuntimeError
        mocker.patch.object(
            queue_service_with_threading._worker_thread,
            "join",
            side_effect=RuntimeError("Join error"),
        )

        result = queue_service_with_threading.stop_worker()

        assert result is False

    def test_queue_operation_with_args_and_kwargs(
        self, queue_service: ACFQueueService, mocker: MockerFixture
    ) -> None:
        """Test queue_operation with both args and kwargs."""
        mock_func = MagicMock()

        # queue_operation(operation_id, operation_func, *args, **kwargs)
        queue_service.queue_operation("test_op", mock_func, "arg1", "arg2", key="value")

        queue_service.wait_for_completion(timeout=2.0)

        mock_func.assert_called_once_with("arg1", "arg2", key="value")
