import time

from core.services.servers.a2s_query_lock import A2SQueryLock


class TestA2SQueryLock:
    """Test the specialized A2S query lock component."""

    def test_basic_lock_functionality(self) -> None:
        """Test basic acquire/release functionality."""
        lock = A2SQueryLock()
        server_id = "test_server"

        # Should acquire successfully
        assert lock.try_acquire(server_id) is True
        assert lock.get_current_server() == server_id

        # Should not acquire again
        assert lock.try_acquire(server_id) is False

        # Release
        lock.release(server_id)
        assert lock.get_current_server() is None

        # Should acquire again
        assert lock.try_acquire(server_id) is True
        lock.release(server_id)

    def test_different_server_locking(self) -> None:
        """Test that different servers cannot acquire simultaneously."""
        lock = A2SQueryLock()
        server1 = "server_1"
        server2 = "server_2"

        # Acquire first server
        assert lock.try_acquire(server1) is True

        # Should not be able to acquire different server
        assert lock.try_acquire(server2) is False

        # Release first server
        lock.release(server1)

        # Should now be able to acquire second server
        assert lock.try_acquire(server2) is True
        lock.release(server2)

    def test_timeout_monitoring(self) -> None:
        """Test timeout monitoring functionality."""
        lock = A2SQueryLock(query_timeout_seconds=0.1)  # Very short timeout
        server_id = "slow_server"

        # Acquire lock
        assert lock.try_acquire(server_id) is True

        # Wait longer than timeout
        time.sleep(0.2)

        # Release should trigger timeout warning
        lock.release(server_id)

        # Check metrics
        metrics = lock.get_metrics()
        assert metrics["lock_acquires"] == 1
        assert metrics["lock_releases"] == 1

    def test_metrics_collection(self) -> None:
        """Test metrics are collected correctly."""
        lock = A2SQueryLock()

        # Perform operations
        assert lock.try_acquire("server1") is True
        assert lock.try_acquire("server2") is False  # Should fail
        lock.release("server1")

        # Check metrics
        metrics = lock.get_metrics()
        assert metrics["lock_acquires"] == 1
        assert metrics["lock_releases"] == 1
        assert metrics["active_queries"] == 0

    def test_release_wrong_server(self) -> None:
        """Test releasing lock for wrong server."""
        lock = A2SQueryLock()

        # Try to release without acquiring
        lock.release("non_existent_server")  # Should not crash

        # Acquire server1
        assert lock.try_acquire("server1") is True

        # Try to release server2
        lock.release("server2")  # Should not crash or affect server1

        # server1 should still be locked
        assert lock.get_current_server() == "server1"
        lock.release("server1")
