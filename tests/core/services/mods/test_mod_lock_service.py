from __future__ import annotations

import threading
import time

from core.services.mods.mod_lock_service import ModLockService


class TestModLockService:
    """Tests for ModLockService following pytest conventions."""

    def setup_method(self) -> None:
        """Setup test fixtures."""
        self.service = ModLockService()

    def test_init_success(self) -> None:
        """Test successful initialization."""
        assert self.service._lock is not None
        assert isinstance(self.service._operations_in_progress, set)
        assert self.service._logger is not None
        assert len(self.service._operations_in_progress) == 0

    def test_acquire_operation_lock_success(self) -> None:
        """Test successful lock acquisition."""
        result = self.service.acquire_operation_lock("test_operation")

        assert result is True
        assert "test_operation" in self.service._operations_in_progress

    def test_acquire_operation_lock_already_locked(self) -> None:
        """Test lock acquisition when already locked."""
        # First acquisition should succeed
        result1 = self.service.acquire_operation_lock("test_operation")
        assert result1 is True

        # Second acquisition should fail
        result2 = self.service.acquire_operation_lock("test_operation")
        assert result2 is False

    def test_acquire_operation_lock_different_operations(self) -> None:
        """Test acquiring locks for different operations."""
        result1 = self.service.acquire_operation_lock("operation_1")
        result2 = self.service.acquire_operation_lock("operation_2")

        assert result1 is True
        assert result2 is True
        assert "operation_1" in self.service._operations_in_progress
        assert "operation_2" in self.service._operations_in_progress

    def test_release_operation_lock_success(self) -> None:
        """Test successful lock release."""
        # Acquire lock first
        self.service.acquire_operation_lock("test_operation")
        assert "test_operation" in self.service._operations_in_progress

        # Release lock
        self.service.release_operation_lock("test_operation")
        assert "test_operation" not in self.service._operations_in_progress

    def test_release_operation_lock_not_locked(self) -> None:
        """Test releasing lock that wasn't acquired."""
        # Should not raise exception
        self.service.release_operation_lock("non_existent_operation")
        assert "non_existent_operation" not in self.service._operations_in_progress

    def test_is_operation_in_progress_specific(self) -> None:
        """Test checking if specific operation is in progress."""
        assert self.service.is_operation_in_progress("test_operation") is False

        self.service.acquire_operation_lock("test_operation")
        assert self.service.is_operation_in_progress("test_operation") is True

        self.service.release_operation_lock("test_operation")
        assert self.service.is_operation_in_progress("test_operation") is False

    def test_is_operation_in_progress_any(self) -> None:
        """Test checking if any operation is in progress."""
        assert self.service.is_operation_in_progress() is False

        self.service.acquire_operation_lock("test_operation")
        assert self.service.is_operation_in_progress() is True

        self.service.release_operation_lock("test_operation")
        assert self.service.is_operation_in_progress() is False

    def test_get_locked_operations(self) -> None:
        """Test getting list of locked operations."""
        # Initially empty
        locked = self.service.get_locked_operations()
        assert len(locked) == 0

        # Add operations
        self.service.acquire_operation_lock("operation_1")
        self.service.acquire_operation_lock("operation_2")

        locked = self.service.get_locked_operations()
        assert len(locked) == 2
        assert "operation_1" in locked
        assert "operation_2" in locked

        # Release one operation
        self.service.release_operation_lock("operation_1")

        locked = self.service.get_locked_operations()
        assert len(locked) == 1
        assert "operation_2" in locked
        assert "operation_1" not in locked

    def test_force_release_all(self) -> None:
        """Test force releasing all locks."""
        # Acquire multiple locks
        self.service.acquire_operation_lock("operation_1")
        self.service.acquire_operation_lock("operation_2")
        self.service.acquire_operation_lock("operation_3")

        assert len(self.service._operations_in_progress) == 3

        # Force release all
        self.service.force_release_all()

        assert len(self.service._operations_in_progress) == 0

    def test_force_release_all_empty(self) -> None:
        """Test force releasing all locks when none are active."""
        # Should not raise exception
        self.service.force_release_all()
        assert len(self.service._operations_in_progress) == 0

    def test_get_lock_status_empty(self) -> None:
        """Test getting lock status when no operations are locked."""
        status = self.service.get_lock_status()

        assert status["operations_in_progress"] == []
        assert status["total_locked_operations"] == 0
        assert status["is_any_operation_locked"] is False

    def test_get_lock_status_with_operations(self) -> None:
        """Test getting lock status with operations locked."""
        self.service.acquire_operation_lock("operation_1")
        self.service.acquire_operation_lock("operation_2")

        status = self.service.get_lock_status()

        assert len(status["operations_in_progress"]) == 2
        assert "operation_1" in status["operations_in_progress"]
        assert "operation_2" in status["operations_in_progress"]
        assert status["total_locked_operations"] == 2
        assert status["is_any_operation_locked"] is True

    def test_thread_safety_concurrent_access(self) -> None:
        """Test thread safety with concurrent access."""
        results = []

        def worker(worker_id: int) -> None:
            for i in range(100):
                operation = f"worker_{worker_id}_op_{i}"
                if self.service.acquire_operation_lock(operation):
                    # Simulate some work
                    time.sleep(0.001)
                    self.service.release_operation_lock(operation)
                    results.append(worker_id)

        # Start multiple threads
        threads = []
        for i in range(5):
            thread = threading.Thread(target=worker, args=(i,))
            threads.append(thread)
            thread.start()

        # Wait for all threads to complete
        for thread in threads:
            thread.join()

        # All operations should have completed
        assert len(self.service._operations_in_progress) == 0
        assert len(results) == 500  # 5 workers * 100 operations each

    def test_acquire_operation_lock_with_timeout_success(self) -> None:
        """Test acquiring lock with timeout successfully."""
        result = self.service.acquire_operation_lock_with_timeout("test_op")
        assert result is True
        assert self.service.is_operation_in_progress("test_op") is True

    def test_acquire_operation_lock_with_timeout_already_locked(self) -> None:
        """Test timeout lock acquisition when operation already locked."""
        # First lock succeeds
        result1 = self.service.acquire_operation_lock_with_timeout("test_op")
        assert result1 is True

        # Second lock fails
        result2 = self.service.acquire_operation_lock_with_timeout("test_op")
        assert result2 is False

    def test_acquire_operation_lock_with_timeout_stuck_operation(self) -> None:
        """Test automatic recovery from stuck operation."""
        import time

        # Simulate a stuck operation by manually setting start time
        self.service._operations_in_progress.add("stuck_op")
        self.service._operation_start_times["stuck_op"] = (
            time.time() - 400
        )  # 400 seconds ago

        # Should force release and acquire new lock
        result = self.service.acquire_operation_lock_with_timeout(
            "stuck_op", timeout_seconds=300
        )
        assert result is True

        # Should still be locked (but with fresh timestamp)
        assert self.service.is_operation_in_progress("stuck_op") is True

    def test_is_operation_stuck(self) -> None:
        """Test detection of stuck operations."""
        import time

        # Not stuck (no start time)
        assert self.service._is_operation_stuck("no_start", 300) is False

        # Not stuck (recent)
        self.service._operation_start_times["recent"] = time.time() - 100
        assert self.service._is_operation_stuck("recent", 300) is False

        # Stuck (too old)
        self.service._operation_start_times["stuck"] = time.time() - 400
        assert self.service._is_operation_stuck("stuck", 300) is True

    def test_get_stuck_operations(self) -> None:
        """Test getting list of stuck operations."""
        import time

        current_time = time.time()

        # Setup operations with different ages
        self.service._operation_start_times = {
            "normal": current_time - 100,  # Not stuck
            "stuck1": current_time - 400,  # Stuck
            "stuck2": current_time - 500,  # Stuck
        }

        stuck_ops = self.service.get_stuck_operations(timeout_seconds=300)

        # Should only return stuck operations
        assert "stuck1" in stuck_ops
        assert "stuck2" in stuck_ops
        assert "normal" not in stuck_ops

        # Check elapsed times are reasonable
        assert stuck_ops["stuck1"] > 300
        assert stuck_ops["stuck2"] > 300

    def test_get_lock_status_includes_start_times(self) -> None:
        """Test that lock status includes operation start times."""
        self.service.acquire_operation_lock("test_op")
        status = self.service.get_lock_status()

        assert "operation_start_times" in status
        assert "test_op" in status["operation_start_times"]
        assert isinstance(status["operation_start_times"]["test_op"], float)

        # Clean up
        self.service.release_operation_lock("test_op")
