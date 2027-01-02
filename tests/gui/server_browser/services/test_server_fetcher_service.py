"""Tests for ServerFetcherService."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from gui.server_browser.services.server_fetcher_service import ServerFetcherService


@pytest.fixture
def deps() -> dict[str, Any]:
    """Build a fresh set of injected callables for a fetcher service."""
    return {
        "get_current_filters": MagicMock(return_value={}),
        "fetch_servers": MagicMock(return_value=[]),
        "get_cache_service": MagicMock(return_value=None),
        "get_cache_keys": MagicMock(return_value=("steam_api_servers",)),
        "is_offline_mode": MagicMock(return_value=False),
        "schedule_background_api_update": MagicMock(),
        "request_refresh": MagicMock(),
        "set_refreshing": MagicMock(),
        "take_pending_refresh": MagicMock(return_value=None),
        "replay_refresh": MagicMock(),
    }


@pytest.fixture
def service(deps: dict[str, Any]) -> ServerFetcherService:
    """Create a ServerFetcherService wired to the mock callables."""
    return ServerFetcherService(**deps)


class TestFetchWorker:
    """Tests for fetch_worker."""

    def test_strips_internal_filters(
        self, service: ServerFetcherService, deps: dict[str, Any]
    ) -> None:
        """Internal controller filters must not reach the API query."""
        deps["get_current_filters"].return_value = {
            "favorite_ids": ["1"],
            "favorites_only": True,
            "recent_ids": ["2"],
            "recent_only": True,
            "favorite_servers": True,
            "map_filter_service": object(),
            "mod_filter_service": object(),
            "name": "test",
        }
        progress = MagicMock()

        service.fetch_worker(force_refresh=True, progress_callback=progress)

        _args, kwargs = deps["fetch_servers"].call_args
        assert kwargs["filters"] == {"name": "test"}
        assert kwargs["force_refresh"] is True
        assert kwargs["progress_callback"] is progress.emit

    def test_accepts_plain_callable_progress(
        self, service: ServerFetcherService, deps: dict[str, Any]
    ) -> None:
        """A plain callable is forwarded as-is instead of its .emit."""

        def callback(value: int) -> None:
            del value

        service.fetch_worker(force_refresh=False, progress_callback=callback)
        _args, kwargs = deps["fetch_servers"].call_args
        assert kwargs["progress_callback"] is callback
        assert kwargs["filters"] == {}

    def test_returns_server_list(
        self, service: ServerFetcherService, deps: dict[str, Any]
    ) -> None:
        """The fetched server list is returned unchanged."""
        servers = [{"id": "1"}]
        deps["fetch_servers"].return_value = servers

        result = service.fetch_worker(
            force_refresh=False, progress_callback=MagicMock()
        )

        assert result == servers

    def test_propagates_fetch_error(
        self, service: ServerFetcherService, deps: dict[str, Any]
    ) -> None:
        """Errors from the server manager propagate to the caller."""
        deps["fetch_servers"].side_effect = RuntimeError("network down")

        with pytest.raises(RuntimeError, match="network down"):
            service.fetch_worker(force_refresh=True, progress_callback=MagicMock())

    def test_ignores_extra_worker_kwargs(
        self, service: ServerFetcherService, deps: dict[str, Any]
    ) -> None:
        """Extra worker arguments are accepted and ignored."""
        deps["fetch_servers"].return_value = [{"id": "1"}]
        result = service.fetch_worker(
            force_refresh=True, progress_callback=MagicMock(), name="Fetch Servers"
        )
        assert result == [{"id": "1"}]


class TestLoadFromSources:
    """Tests for load_from_sources."""

    def test_offline_mode_returns_cached_servers_without_refresh(
        self, service: ServerFetcherService, deps: dict[str, Any]
    ) -> None:
        """Offline mode reads the cache and schedules nothing."""
        cache = MagicMock()
        cache.get_servers.return_value = [{"id": "1"}]
        deps["get_cache_service"].return_value = cache
        deps["is_offline_mode"].return_value = True

        result = service.load_from_sources()

        assert result == [{"id": "1"}]
        cache.get_servers.assert_called_once_with("steam_api_servers")
        deps["schedule_background_api_update"].assert_not_called()

    def test_offline_mode_without_cache_returns_empty(
        self, service: ServerFetcherService, deps: dict[str, Any]
    ) -> None:
        """Offline mode without a cache service yields no servers."""
        deps["is_offline_mode"].return_value = True

        assert service.load_from_sources() == []

    def test_offline_mode_with_empty_cache_returns_empty(
        self, service: ServerFetcherService, deps: dict[str, Any]
    ) -> None:
        """Offline mode with an empty cache yields no servers."""
        cache = MagicMock()
        cache.get_servers.return_value = []
        deps["get_cache_service"].return_value = cache
        deps["is_offline_mode"].return_value = True

        assert service.load_from_sources() == []

    def test_online_mode_schedules_background_update(
        self, service: ServerFetcherService, deps: dict[str, Any]
    ) -> None:
        """Online cache hit schedules the background API refresh."""
        cache = MagicMock()
        cache.get_servers.return_value = [{"id": "1"}]
        deps["get_cache_service"].return_value = cache
        deps["is_offline_mode"].return_value = False

        result = service.load_from_sources()

        assert result == [{"id": "1"}]
        deps["schedule_background_api_update"].assert_called_once()

    def test_online_mode_without_cached_servers_returns_empty(
        self, service: ServerFetcherService, deps: dict[str, Any]
    ) -> None:
        """No cached servers yields an empty list and no refresh."""
        cache = MagicMock()
        cache.get_servers.return_value = None
        deps["get_cache_service"].return_value = cache
        deps["get_cache_keys"].return_value = ("a", "b")

        assert service.load_from_sources() == []
        assert [c.args[0] for c in cache.get_servers.call_args_list] == ["a", "b"]
        deps["schedule_background_api_update"].assert_not_called()

    def test_falls_back_to_next_cache_key(
        self, service: ServerFetcherService, deps: dict[str, Any]
    ) -> None:
        """The first non-empty cache key wins."""
        cache = MagicMock()
        cache.get_servers.side_effect = [None, [{"id": "2"}]]
        deps["get_cache_service"].return_value = cache
        deps["get_cache_keys"].return_value = ("primary", "fallback")
        deps["is_offline_mode"].return_value = True

        result = service.load_from_sources()

        assert result == [{"id": "2"}]
        assert [c.args[0] for c in cache.get_servers.call_args_list] == [
            "primary",
            "fallback",
        ]


class TestScheduleBackgroundApiUpdate:
    """Tests for schedule_background_api_update."""

    def test_offline_mode_skips_request(
        self, service: ServerFetcherService, deps: dict[str, Any]
    ) -> None:
        """Offline mode skips the background refresh request."""
        deps["is_offline_mode"].return_value = True

        service.schedule_background_api_update()

        deps["request_refresh"].assert_not_called()

    def test_online_mode_requests_auto_refresh(
        self, service: ServerFetcherService, deps: dict[str, Any]
    ) -> None:
        """Online mode requests a non-forced auto refresh."""
        service.schedule_background_api_update()

        deps["request_refresh"].assert_called_once_with(
            force_refresh=False, is_auto_refresh=True
        )


class TestCompleteRefresh:
    """Tests for complete_refresh."""

    def test_clears_refreshing_flag_without_pending(
        self, service: ServerFetcherService, deps: dict[str, Any]
    ) -> None:
        """Completing with no queued refresh only clears the flag."""
        service.complete_refresh()

        deps["set_refreshing"].assert_called_once_with(False)
        deps["replay_refresh"].assert_not_called()

    def test_replays_queued_refresh(
        self, service: ServerFetcherService, deps: dict[str, Any]
    ) -> None:
        """A queued refresh is replayed with its stored arguments."""
        deps["take_pending_refresh"].return_value = (True, True)

        service.complete_refresh()

        deps["set_refreshing"].assert_called_once_with(False)
        deps["replay_refresh"].assert_called_once_with(True, True)

    def test_replay_runs_after_flag_cleared(
        self, service: ServerFetcherService, deps: dict[str, Any]
    ) -> None:
        """The refreshing flag is cleared before replaying."""
        order: list[str] = []

        def record_set(value: bool) -> None:
            order.append(f"set:{value}")

        def record_take() -> tuple[bool, bool]:
            order.append("take")
            return (False, False)

        def record_replay(*_args: bool) -> None:
            order.append("replay")

        deps["set_refreshing"].side_effect = record_set
        deps["take_pending_refresh"].side_effect = record_take
        deps["replay_refresh"].side_effect = record_replay

        service.complete_refresh()

        assert order == ["set:False", "take", "replay"]


class TestWiring:
    """Verify the callables are invoked as wired."""

    def test_callbacks_are_not_invoked_at_construction(self) -> None:
        """Constructing the service performs no state access."""
        callbacks: dict[str, MagicMock] = {
            name: MagicMock()
            for name in (
                "get_current_filters",
                "fetch_servers",
                "get_cache_service",
                "get_cache_keys",
                "is_offline_mode",
                "schedule_background_api_update",
                "request_refresh",
                "set_refreshing",
                "take_pending_refresh",
                "replay_refresh",
            )
        }
        ServerFetcherService(**callbacks)
        for callback in callbacks.values():
            callback.assert_not_called()
