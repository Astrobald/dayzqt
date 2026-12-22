"""Tests for the BaseServerSource shared caching and indexing logic."""

from typing import Any
from unittest.mock import Mock

from core.services.servers.base_server_source import BaseServerSource


class DummySource(BaseServerSource):
    """Concrete subclass for testing the abstract base."""

    cache_key = "dummy_key"
    cache_domain = "dummy_domain"

    def __init__(
        self,
        servers_cache: Any = None,
        cache_service: Any = None,
        cache_domain: str = "dummy_domain",
        cache_key: str = "dummy_key",
    ) -> None:
        super().__init__(servers_cache, cache_service, cache_domain, cache_key)
        self.servers_cache: Any = servers_cache


def make_source() -> DummySource:
    """Build a source with mock services."""
    return DummySource(servers_cache=Mock(), cache_service=Mock())


class TestBaseServerSourceIndexes:
    """Tests for the server indexing helpers."""

    def test_rebuild_indexes_indexes_id_and_ip_port(self) -> None:
        """Servers are indexed by id and by ip:port."""
        source = make_source()
        servers = [
            {"id": "abc", "ip": "1.1.1.1", "port": 2302, "name": "A"},
            {"id": 42, "ip": "2.2.2.2", "port": 27015, "name": "B"},
            {"ip": "3.3.3.3", "port": 1, "name": "C"},  # no id
        ]
        source._rebuild_indexes(servers)

        assert source.get_server_by_id("abc")["name"] == "A"  # type: ignore[index]
        assert source.get_server_by_id(42)["name"] == "B"  # type: ignore[index]
        assert (
            source.get_server_by_ip_port("1.1.1.1", 2302)["name"] == "A"  # type: ignore[index]
        )
        assert (
            source.get_server_by_ip_port("3.3.3.3", 1)["name"] == "C"  # type: ignore[index]
        )

    def test_get_server_by_id_unknown_returns_none(self) -> None:
        """An unknown server id returns None."""
        source = make_source()
        source._rebuild_indexes([{"id": "abc", "name": "A"}])
        assert source.get_server_by_id("missing") is None

    def test_get_server_by_ip_port_unknown_returns_none(self) -> None:
        """An unknown ip:port returns None."""
        source = make_source()
        source._rebuild_indexes([{"id": "a", "ip": "1.1.1.1", "port": 2302}])


class TestBaseServerSourceCacheRead:
    """Tests for the cached-server read path."""

    def test_returns_none_when_cache_disabled(self) -> None:
        """When use_cache is False, the cache read returns None."""
        source = make_source()
        assert (
            source._get_cached_servers(
                use_cache=False, force_refresh=False, has_filters=False
            )
            is None
        )

    def test_returns_none_when_force_refresh(self) -> None:
        """force_refresh bypasses the cache."""
        source = make_source()
        assert (
            source._get_cached_servers(
                use_cache=True, force_refresh=True, has_filters=False
            )
            is None
        )

    def test_returns_none_when_has_filters(self) -> None:
        """Filtered reads bypass the cache."""
        source = make_source()
        assert (
            source._get_cached_servers(
                use_cache=True, force_refresh=False, has_filters=True
            )
            is None
        )

    def test_fresh_servers_cache_hit(self) -> None:
        """A fresh ServersCache hit rebuilds indexes and returns servers."""
        source = make_source()
        fake_servers = [{"id": "a", "ip": "1.1.1.1", "port": 2302}]
        source.servers_cache.get_servers.return_value = fake_servers
        source.servers_cache.get_cache_age.return_value = 10

        result = source._get_cached_servers(
            use_cache=True, force_refresh=False, has_filters=False
        )
        assert result == fake_servers
        assert source.get_server_by_id("a") is not None

    def test_servers_cache_without_age(self) -> None:
        """A cached hit with no age still returns servers."""
        source = make_source()
        fake_servers = [{"id": "a"}]
        source.servers_cache.get_servers.return_value = fake_servers
        source.servers_cache.get_cache_age.return_value = None

        result = source._get_cached_servers(
            use_cache=True, force_refresh=False, has_filters=False
        )
        assert result == fake_servers

    def test_servers_cache_error_falls_back(self) -> None:
        """A ServersCache read error falls back to the regular cache."""
        source = make_source()
        source.servers_cache.get_servers.side_effect = OSError("read error")
        source.cache_service.get_domain.return_value = [
            {"id": "a", "ip": "1.1.1.1", "port": 2302}
        ]
        source.cache_service.get_cache_age.return_value = 0

        result = source._get_cached_servers(
            use_cache=True, force_refresh=False, has_filters=False
        )
        assert result is not None
        assert result[0]["id"] == "a"

    def test_regular_cache_fallback_when_no_servers_cache(self) -> None:
        """Regular cache is used when no ServersCache is available."""
        source = DummySource(servers_cache=None, cache_service=Mock())
        cached = [{"id": "a"}]
        source.cache_service.get_domain.return_value = cached
        source.cache_service.get_cache_age.return_value = 0

        result = source._get_cached_servers(
            use_cache=True, force_refresh=False, has_filters=False
        )
        assert result == cached

    def test_regular_cache_stale_with_force_refresh_returns_none(
        self,
    ) -> None:
        """With force_refresh, an aged fallback entry is skipped."""
        source = DummySource(servers_cache=None, cache_service=Mock())
        source.cache_service.get_domain.return_value = [{"id": "a"}]
        source.cache_service.get_cache_age.return_value = 9999

        result = source._get_cached_servers(
            use_cache=True, force_refresh=True, has_filters=False
        )
        assert result is None

    def test_regular_cache_ignored_when_force_refresh(self) -> None:
        """Even a cached result is skipped on force_refresh."""
        source = DummySource(servers_cache=None, cache_service=Mock())
        source.cache_service.get_domain.return_value = [{"id": "a"}]
        source.cache_service.get_cache_age.return_value = 0

        result = source._get_cached_servers(
            use_cache=True, force_refresh=True, has_filters=False
        )
        assert result is None

    def test_regular_cache_miss_returns_none(self) -> None:
        """A regular-cache miss (no data) returns None."""
        source = DummySource(servers_cache=None, cache_service=Mock())
        source.cache_service.get_domain.return_value = None

        result = source._get_cached_servers(
            use_cache=True, force_refresh=False, has_filters=False
        )
        assert result is None


class TestBaseServerSourceCacheWrite:
    """Tests for the cached-server write path."""

    def test_no_cache_does_nothing(self) -> None:
        """When use_cache is False, nothing is written."""
        source = make_source()
        source._set_cached_servers([{"id": "a"}], use_cache=False, cache_ttl=300)
        source.servers_cache.set_servers.assert_not_called()

    def test_writes_to_servers_cache(self) -> None:
        """Servers are written to the ServersCache when available."""
        source = make_source()
        servers = [{"id": "a"}]
        source._set_cached_servers(servers, use_cache=True, cache_ttl=300)
        source.servers_cache.set_servers.assert_called_once_with("dummy_key", servers)

    def test_servers_cache_write_error_falls_back(self) -> None:
        """A ServersCache write error falls back to the regular cache."""
        source = make_source()
        source.servers_cache.set_servers.side_effect = RuntimeError("write error")
        source._set_cached_servers([{"id": "a"}], use_cache=True, cache_ttl=300)
        source.cache_service.set_domain.assert_called_once()
        assert source.cache_service.set_domain.call_args[0][0] == "dummy_domain"

    def test_writes_to_regular_cache_without_servers_cache(self) -> None:
        """Regular cache is used when ServersCache is unavailable."""
        source = DummySource(servers_cache=None, cache_service=Mock())
        servers = [{"id": "a"}]
        source._set_cached_servers(servers, use_cache=True, cache_ttl=120)
        source.cache_service.set_domain.assert_called_once_with(
            "dummy_domain", "dummy_key", servers, 120
        )
