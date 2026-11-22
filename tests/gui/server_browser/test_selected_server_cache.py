"""Tests for SelectedServerCache."""

import time

from gui.server_browser.selected_server_cache import (
    ISelectedServerCache,
    SelectedServerCache,
)


class TestSelectedServerCache:
    """Test suite for SelectedServerCache."""

    def setup_method(self) -> None:
        """Set up test fixtures."""
        self.cache: ISelectedServerCache = SelectedServerCache()
        # Reset shared mods cache between tests to avoid cross-test pollution
        SelectedServerCache._shared_mods.clear()

    def test_get_server_info_empty(self) -> None:
        """Test getting server info when cache is empty."""
        result = self.cache.get_server_info("test_server")
        assert result is None

    def test_set_and_get_server_info(self) -> None:
        """Test setting and getting server info."""
        server_id = "test_server"
        self.cache.set_server_info(server_id)
        result = self.cache.get_server_info(server_id)
        assert result is not None
        assert isinstance(result, float)

    def test_is_cache_valid_empty(self) -> None:
        """Test cache validity when empty."""
        assert not self.cache.is_cache_valid("test_server", 60)

    def test_is_cache_valid_fresh(self) -> None:
        """Test cache validity with fresh entry."""
        server_id = "test_server"
        self.cache.set_server_info(server_id)
        assert self.cache.is_cache_valid(server_id, 60)

    def test_is_cache_valid_expired(self) -> None:
        """Test cache validity with expired entry."""
        server_id = "test_server"
        self.cache.set_server_info(server_id)
        # Simulate time passing
        time.sleep(0.1)
        assert not self.cache.is_cache_valid(server_id, 0)  # TTL = 0, always expired

    def test_invalidate_server_cache(self) -> None:
        """Test invalidating server cache."""
        server_id = "test_server"
        self.cache.set_server_info(server_id)
        assert self.cache.get_server_info(server_id) is not None

        self.cache.invalidate_server_cache(server_id)
        assert self.cache.get_server_info(server_id) is None

    def test_invalidate_nonexistent_server_cache(self) -> None:
        """Test invalidating non-existent server cache (should not raise)."""
        self.cache.invalidate_server_cache("nonexistent_server")
        # Should not raise any exception

    def test_get_mods_cache_empty(self) -> None:
        """Test getting mods cache when empty."""
        result = self.cache.get_mods_cache("test_server")
        assert result == set()

    def test_set_and_get_mods_cache(self) -> None:
        """Test setting and getting mods cache."""
        server_id = "test_server"
        mod_ids = {"mod1", "mod2", "mod3"}
        self.cache.set_mods_cache(server_id, mod_ids)
        result = self.cache.get_mods_cache(server_id)
        assert result == mod_ids

    def test_has_mods_changed_true(self) -> None:
        """Test detecting mods changed when they have."""
        server_id = "test_server"
        old_mods = {"mod1", "mod2"}
        new_mods = {"mod1", "mod3"}

        self.cache.set_mods_cache(server_id, old_mods)
        assert self.cache.has_mods_changed(server_id, new_mods)

    def test_has_mods_changed_false(self) -> None:
        """Test detecting mods unchanged when they haven't."""
        server_id = "test_server"
        mod_ids = {"mod1", "mod2"}

        self.cache.set_mods_cache(server_id, mod_ids)
        assert not self.cache.has_mods_changed(server_id, mod_ids)

    def test_has_mods_changed_empty_cache(self) -> None:
        """Test detecting mods changed when cache is empty."""
        server_id = "test_server"
        mod_ids = {"mod1", "mod2"}
        assert self.cache.has_mods_changed(server_id, mod_ids)

    def test_multiple_servers(self) -> None:
        """Test cache with multiple servers."""
        server1 = "server1"
        server2 = "server2"

        self.cache.set_server_info(server1)
        self.cache.set_server_info(server2)

        assert self.cache.get_server_info(server1) is not None
        assert self.cache.get_server_info(server2) is not None
        assert self.cache.get_server_info(server1) != self.cache.get_server_info(
            server2
        )

    def test_mods_cache_multiple_servers(self) -> None:
        """Test mods cache with multiple servers."""
        server1 = "server1"
        server2 = "server2"
        mods1 = {"mod1", "mod2"}
        mods2 = {"mod3", "mod4"}

        self.cache.set_mods_cache(server1, mods1)
        self.cache.set_mods_cache(server2, mods2)

        assert self.cache.get_mods_cache(server1) == mods1
        assert self.cache.get_mods_cache(server2) == mods2

    def test_interface_compliance(self) -> None:
        """Test that SelectedServerCache implements ISelectedServerCache."""
        assert isinstance(self.cache, ISelectedServerCache)


def test_is_cache_valid_empty_server_id() -> None:
    """Empty server id is never cache-valid."""
    cache = SelectedServerCache()
    assert cache.is_cache_valid("", 60) is False
