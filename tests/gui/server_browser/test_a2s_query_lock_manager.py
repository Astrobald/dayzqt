from core.services.servers.a2s_query_lock_manager import A2SQueryLockManager


class TestA2SQueryLockManager:
    def test_singleton(self) -> None:
        """Test that A2SQueryLockManager is a singleton."""
        a = A2SQueryLockManager()
        b = A2SQueryLockManager()
        assert a is b

    def test_try_acquire_release_server_lock(self) -> None:
        """Test acquiring and releasing server locks."""
        manager = A2SQueryLockManager()
        server_id = "test_server"

        # Should acquire successfully
        assert manager.try_acquire_server_lock(server_id)

        # Should not acquire again
        assert not manager.try_acquire_server_lock(server_id)

        # Release
        manager.release_server_lock(server_id)

        # Should acquire again
        assert manager.try_acquire_server_lock(server_id)

        # Clean up
        manager.release_server_lock(server_id)

    def test_dialog_cache(self) -> None:
        """Test dialog cache behavior."""
        manager = A2SQueryLockManager()
        server_id = "test_server"

        # Clear any existing
        manager.clear_dialog_cache(server_id)

        # First call should allow dialog
        assert manager.can_show_dialog(server_id)

        # Second call should not
        assert not manager.can_show_dialog(server_id)

        # Clear cache
        manager.clear_dialog_cache(server_id)

        # Should allow again
        assert manager.can_show_dialog(server_id)

    def test_metrics_collection(self) -> None:
        """Test that metrics are collected."""
        manager = A2SQueryLockManager()

        # Perform some operations
        manager.try_acquire_server_lock("server1")
        manager.release_server_lock("server1")
        manager.can_show_dialog("server2")

        # Get metrics
        metrics = manager.get_lock_metrics()

        # Check that counts are incremented
        assert metrics["lock_acquires"] >= 1
        assert metrics["lock_releases"] >= 1
        assert metrics["dialog_cache_checks"] >= 1

        # Check types
        assert isinstance(metrics, dict)
        for _, value in metrics.items():
            assert isinstance(value, int)
