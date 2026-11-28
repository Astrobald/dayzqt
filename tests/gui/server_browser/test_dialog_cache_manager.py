import time

from core.services.servers.dialog_cache_manager import DialogCacheManager


class TestDialogCacheManager:
    """Test the specialized dialog cache manager component."""

    def test_basic_cache_functionality(self) -> None:
        """Test basic cache functionality."""
        cache = DialogCacheManager(max_size=2, ttl_seconds=1.0)
        server_id = "test_server"

        # First call should allow dialog
        assert cache.can_show_dialog(server_id) is True
        assert cache.get_cache_size() == 1

        # Second call should not allow dialog
        assert cache.can_show_dialog(server_id) is False

        # Clear cache
        cache.clear_cache(server_id)
        assert cache.get_cache_size() == 0

        # Should allow again
        assert cache.can_show_dialog(server_id) is True

    def test_ttl_expiration(self) -> None:
        """Test time-based expiration."""
        cache = DialogCacheManager(max_size=10, ttl_seconds=0.1)
        server_id = "expire_server"

        # Add to cache
        assert cache.can_show_dialog(server_id) is True

        # Should be blocked immediately
        assert cache.can_show_dialog(server_id) is False

        # Wait for expiration
        time.sleep(0.2)

        # Should be allowed again after expiration
        assert cache.can_show_dialog(server_id) is True

    def test_lru_eviction(self) -> None:
        """Test LRU eviction when cache is full."""
        cache = DialogCacheManager(max_size=2, ttl_seconds=10.0, cleanup_threshold=1)

        # Fill cache
        assert cache.can_show_dialog("server1") is True  # Added to cache
        assert cache.can_show_dialog("server2") is True  # Added to cache
        assert cache.get_cache_size() == 2

        # Add third server - should trigger eviction of oldest (server1)
        assert cache.can_show_dialog("server3") is True
        assert cache.get_cache_size() == 2  # Should still be max_size

        # Now server1 should be evicted, but server2 and server3 are in cache
        # The previous calls to can_show_dialog already updated the cache
        # So we need to check the current state

        # Clear cache and check eviction worked by re-adding
        cache.clear_cache("server2")
        cache.clear_cache("server3")
        assert cache.get_cache_size() == 0

        # server1 should be allowed (was evicted)
        assert cache.can_show_dialog("server1") is True
        cache.clear_cache("server1")

        # Test with explicit eviction check
        cache.can_show_dialog("server1")  # Add back
        cache.can_show_dialog("server2")  # Add back
        cache.can_show_dialog("server4")  # Trigger eviction

        # server1 should be evicted (oldest)
        assert cache.can_show_dialog("server1") is True  # Should be allowed now
        cache.clear_cache("server1")

    def test_metrics_collection(self) -> None:
        """Test metrics are collected correctly."""
        cache = DialogCacheManager()

        # Perform operations
        cache.can_show_dialog("server1")  # miss
        cache.can_show_dialog("server1")  # hit
        cache.can_show_dialog("server2")  # miss
        cache.clear_cache("server1")

        # Check metrics
        metrics = cache.get_metrics()
        assert metrics["dialog_cache_checks"] == 3
        assert metrics["dialog_cache_hits"] == 1
        assert metrics["dialog_cache_misses"] == 2
        assert metrics["current_cache_size"] == 1

    def test_clear_nonexistent_cache(self) -> None:
        """Test clearing cache for non-existent server."""
        cache = DialogCacheManager()

        # Should not crash
        cache.clear_cache("non_existent_server")
        assert cache.get_cache_size() == 0

    def test_cache_size_tracking(self) -> None:
        """Test cache size is tracked correctly."""
        cache = DialogCacheManager(max_size=3)

        assert cache.get_cache_size() == 0

        # Add entries
        cache.can_show_dialog("server1")
        assert cache.get_cache_size() == 1

        cache.can_show_dialog("server2")
        assert cache.get_cache_size() == 2

        cache.can_show_dialog("server1")  # Duplicate
        assert cache.get_cache_size() == 2

        # Clear one
        cache.clear_cache("server1")
        assert cache.get_cache_size() == 1
