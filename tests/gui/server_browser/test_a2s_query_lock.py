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
        """Test that different servers can be queried in parallel."""
        lock = A2SQueryLock()
        server1 = "server_1"
        server2 = "server_2"

        # Acquire first server
        assert lock.try_acquire(server1) is True

        # A different server can be acquired in parallel (per-server lock)
        assert lock.try_acquire(server2) is True
        assert lock.get_active_queries_count() == 2

        # Release first server
        lock.release(server1)

        # Second server still locked; first can be re-acquired
        assert lock.get_current_server() == server2
        assert lock.try_acquire(server1) is True
        lock.release(server1)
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
        assert lock.try_acquire("server2") is True  # different server, parallel
        lock.release("server1")

        # Check metrics
        metrics = lock.get_metrics()
        assert metrics["lock_acquires"] == 2
        assert metrics["lock_releases"] == 1
        assert metrics["active_queries"] == 1
        lock.release("server2")

    def test_stale_lock_is_reclaimed(self) -> None:
        """A lock outliving its timeout is reclaimed on next acquire."""
        lock = A2SQueryLock(query_timeout_seconds=0.1)
        server_id = "stale_server"

        assert lock.try_acquire(server_id) is True
        assert lock.get_active_queries_count() == 1

        # Wait longer than the timeout without releasing
        time.sleep(0.2)

        # Next acquire reclaims the stale lock and succeeds
        assert lock.try_acquire(server_id) is True
        metrics = lock.get_metrics()
        assert metrics["lock_acquires"] == 2
        assert metrics["stale_lock_recoveries"] == 1
        assert metrics["active_queries"] == 1

        lock.release(server_id)

    def test_stale_lock_for_other_server_is_reclaimed(self) -> None:
        """A stale lock for a different server does not block this server."""
        lock = A2SQueryLock(query_timeout_seconds=0.1)
        server1 = "stale_server"
        server2 = "fresh_server"

        assert lock.try_acquire(server1) is True
        time.sleep(0.2)  # let server1's lock go stale

        # server2 can be acquired while server1's lock is stale
        assert lock.try_acquire(server2) is True
        assert lock.get_active_queries_count() == 1  # server1 reclaimed

        lock.release(server2)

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
