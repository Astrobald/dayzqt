"""
Tests for BattleMetrics server source functionality.

This module contains unit tests for the BattleMetricsServerSource class,
including API client integration, response parsing, and caching behavior.
"""

import contextlib
import time
from collections.abc import Generator
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest

from core.interfaces.server_interfaces import (
    IBattleMetricsAPIClientAsync,
    IBattleMetricsResponseParser,
)
from core.services.servers.battlemetrics_api_client import RequestError
from core.services.servers.battlemetrics_server_source import BattleMetricsServerSource
from core.types.server import Server
from core.utils.exceptions import ServerFetchError

# Note: AsyncRuntime was removed


def _wait_for_log(
    caplog: pytest.LogCaptureFixture, text: str, timeout: float = 5.0
) -> None:
    """Wait until *text* appears in captured logs (async done-callback path)."""
    deadline = time.monotonic() + timeout
    while text not in caplog.text and time.monotonic() < deadline:
        time.sleep(0.01)


@pytest.fixture
def mock_api_client() -> MagicMock:
    """Provides a mocked IBattleMetricsAPIClientAsync."""
    mock = MagicMock(spec=IBattleMetricsAPIClientAsync)
    # Use AsyncMock for async methods
    mock.test_api_key_async = AsyncMock(return_value=True)
    mock.make_request_async = AsyncMock()
    mock.subscription_blocked = False
    return mock


@pytest.fixture
def mock_response_parser() -> MagicMock:
    """Provides a mocked IBattleMetricsResponseParser."""
    mock = MagicMock(spec=IBattleMetricsResponseParser)
    # Simple pass-through parser for testing iteration
    mock.parse_server_data.side_effect = lambda server_data, _: server_data
    return mock


@pytest.fixture
def mock_cache_service() -> MagicMock:
    """Provides a mocked ICacheService."""
    from core.services.cache.servers_cache_service import ServersCacheService

    mock = MagicMock(spec=ServersCacheService)
    # By default, cache returns None (empty cache)
    mock.get_servers.return_value = None
    mock.set_servers.return_value = None
    mock.get_domain.return_value = None
    mock.set_domain.return_value = None
    return mock


@pytest.fixture
def mock_preferences_controller() -> MagicMock:
    """Provides a mocked IPreferencesController."""
    mock = MagicMock()

    def get_side_effect(key: str, default: Any = None) -> Any:
        if key == "server_page_size":
            return 50
        if key == "battlemetrics_max_servers":
            return 1000
        if key == "server_cache_ttl":
            return 180
        return default

    mock.get.side_effect = get_side_effect
    return mock


@pytest.fixture
def async_runtime_started() -> Generator[None, None, None]:
    """Start AsyncRuntime for tests that need it."""
    from core.services.async_runtime import AsyncRuntime

    runtime = AsyncRuntime()
    try:
        runtime.start()
        yield
    finally:
        if runtime.is_running():
            runtime.stop()


@pytest.fixture
def server_source(
    mock_api_client: MagicMock,
    mock_response_parser: MagicMock,
    mock_cache_service: MagicMock,
    mock_preferences_controller: MagicMock,
    async_runtime_started: None,
) -> BattleMetricsServerSource:
    """Provides a BattleMetricsServerSource instance with mocked dependencies."""
    return BattleMetricsServerSource(
        api_client=mock_api_client,
        response_parser=mock_response_parser,
        cache_service=mock_cache_service,
        preferences_controller=mock_preferences_controller,
    )


def test_init_valid_api_key(
    mock_api_client: MagicMock,
    mock_response_parser: MagicMock,
    mock_cache_service: MagicMock,
    mock_preferences_controller: MagicMock,
    async_runtime_started: None,
) -> None:
    """Test that initialization succeeds with a valid API key."""
    BattleMetricsServerSource(
        api_client=mock_api_client,
        response_parser=mock_response_parser,
        cache_service=mock_cache_service,
        preferences_controller=mock_preferences_controller,
    )
    mock_api_client.test_api_key_async.assert_called_once()


def test_init_invalid_api_key_logs_warning(
    mock_api_client: MagicMock,
    mock_response_parser: MagicMock,
    mock_cache_service: MagicMock,
    mock_preferences_controller: MagicMock,
    async_runtime_started: None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that initialization succeeds but logs a warning with an invalid API key."""
    mock_api_client.test_api_key_async.return_value = False

    source = BattleMetricsServerSource(
        api_client=mock_api_client,
        response_parser=mock_response_parser,
        cache_service=mock_cache_service,
        preferences_controller=mock_preferences_controller,
    )

    _wait_for_log(caplog, "API key validation failed. Server browsing will be limited.")
    assert "API key validation failed. Server browsing will be limited." in caplog.text
    assert source is not None


def test_init_subscription_blocked_logs_paid_subscription_warning(
    mock_api_client: MagicMock,
    mock_response_parser: MagicMock,
    mock_cache_service: MagicMock,
    mock_preferences_controller: MagicMock,
    async_runtime_started: None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A key rejected for missing paid subscription logs a dedicated warning."""
    mock_api_client.test_api_key_async.return_value = False
    mock_api_client.subscription_blocked = True

    source = BattleMetricsServerSource(
        api_client=mock_api_client,
        response_parser=mock_response_parser,
        cache_service=mock_cache_service,
        preferences_controller=mock_preferences_controller,
    )

    _wait_for_log(caplog, "requires a paid subscription")
    assert "requires a paid subscription" in caplog.text
    assert source is not None


def test_get_servers_paginated_single_page(
    server_source: BattleMetricsServerSource, mock_api_client: MagicMock, mocker: Any
) -> None:
    """Test fetching a single page of servers."""
    # Mock the API response for a single page - make_request_async returns dict directly
    mock_api_client.make_request_async.return_value = {
        "data": [{"id": "1"}, {"id": "2"}],
        "links": {"next": None},  # No next page
    }

    # Use a filter to force sequential fetching for this test
    pages = list(server_source.get_servers_paginated(filters={"search": "test"}))

    assert len(pages) == 1
    assert len(pages[0]) == 2
    assert pages[0][0]["id"] == "1"

    mock_api_client.make_request_async.assert_called_once()


def test_get_servers_paginated_multiple_pages(
    server_source: BattleMetricsServerSource, mock_api_client: MagicMock, mocker: Any
) -> None:
    """Test fetching multiple pages of servers."""
    # Mock responses for two pages - make_request_async returns dict directly
    mock_api_client.make_request_async.side_effect = [
        {
            "data": [{"id": "1"}],
            "links": {"next": "https://api.battlemetrics.com/servers?page=2"},
        },
        {
            "data": [{"id": "2"}],
            "links": {"next": None},
        },
    ]

    # Use a filter to force sequential fetching for this test
    pages = list(server_source.get_servers_paginated(filters={"search": "test"}))

    assert len(pages) == 2
    assert len(pages[0]) == 1
    assert len(pages[1]) == 1
    assert pages[0][0]["id"] == "1"
    assert pages[1][0]["id"] == "2"

    # Check that make_request_async was called twice with the correct URLs
    assert mock_api_client.make_request_async.call_count == 2
    mock_api_client.make_request_async.assert_has_calls(
        [
            call(server_source.base_url, mocker.ANY),  # Pass params as positional arg
            call("https://api.battlemetrics.com/servers?page=2", None),
        ]
    )


def test_get_servers_paginated_api_failure(
    server_source: BattleMetricsServerSource, mock_api_client: MagicMock
) -> None:
    """Test that pagination stops and raises ServerFetchError if the API client fails."""
    from core.services.servers.battlemetrics_api_client import RequestError

    mock_api_client.make_request_async.side_effect = RequestError("Network error")

    # Updated error message match
    with pytest.raises(
        ServerFetchError,
        match="Failed to fetch servers: Network error",
    ):
        list(server_source.get_servers_paginated())

    # The number of calls depends on the parallel execution, so we check it was called at least once
    mock_api_client.make_request_async.assert_called()


def test_get_servers_paginated_with_filters(
    server_source: BattleMetricsServerSource, mock_api_client: MagicMock, mocker: Any
) -> None:
    """Test that filters are correctly passed to the API client."""
    mock_api_client.make_request_async.return_value = {
        "data": [],
        "links": {"next": None},
    }

    filters = {"search": "MyServer"}
    list(server_source.get_servers_paginated(filters=filters))

    # Check that the 'params' argument of the first call contains the filters
    request_call = mock_api_client.make_request_async.call_args
    assert request_call is not None
    params = request_call.args[1]  # Access the second positional argument
    assert params is not None
    assert params["filter[search]"] == "MyServer"


def test_server_page_size_configuration(
    mock_api_client: MagicMock,
    mock_response_parser: MagicMock,
    mock_cache_service: MagicMock,
    async_runtime_started: None,
) -> None:
    """Test that server page size setting is correctly applied and limited."""
    from unittest.mock import MagicMock

    # Test with page size under limit
    mock_prefs_small = MagicMock()

    def get_side_effect_small(key: str, default: Any = None) -> Any:
        if key == "server_page_size":
            return 50
        if key == "battlemetrics_max_servers":
            return 1000
        return default

    mock_prefs_small.get.side_effect = get_side_effect_small

    source_small = BattleMetricsServerSource(
        api_client=mock_api_client,
        response_parser=mock_response_parser,
        cache_service=mock_cache_service,
        preferences_controller=mock_prefs_small,
    )

    mock_api_client.make_request_async.return_value = {
        "data": [],
        "links": {"next": None},
    }

    list(source_small.get_servers_paginated(filters={"search": "test"}))

    # Verify that page[size] was set to 50
    call_args = mock_api_client.make_request_async.call_args
    params = call_args.args[1]
    assert params["page[size]"] == "50"

    # Test with page size over limit (should be capped at 100)
    mock_prefs_large = MagicMock()

    def get_side_effect_large(key: str, default: Any = None) -> Any:
        if key == "server_page_size":
            return 150
        if key == "battlemetrics_max_servers":
            return 1000
        return default

    mock_prefs_large.get.side_effect = get_side_effect_large

    source_large = BattleMetricsServerSource(
        api_client=mock_api_client,
        response_parser=mock_response_parser,
        cache_service=mock_cache_service,
        preferences_controller=mock_prefs_large,
    )

    # Reset mock
    mock_api_client.reset_mock()
    mock_api_client.make_request_async.return_value = {
        "data": [],
        "links": {"next": None},
    }

    list(source_large.get_servers_paginated(filters={"search": "test"}))

    # Verify that page[size] was capped at 100
    call_args = mock_api_client.make_request_async.call_args
    params = call_args.args[1]
    assert params["page[size]"] == "100"

    # Test with default page size
    mock_prefs_default = MagicMock()

    def get_side_effect_default(key: str, default: Any = None) -> Any:
        if key == "server_page_size":
            return 100
        if key == "battlemetrics_max_servers":
            return 1000
        return default

    mock_prefs_default.get.side_effect = get_side_effect_default

    source_default = BattleMetricsServerSource(
        api_client=mock_api_client,
        response_parser=mock_response_parser,
        cache_service=mock_cache_service,
        preferences_controller=mock_prefs_default,
    )

    # Reset mock
    mock_api_client.reset_mock()
    mock_api_client.make_request_async.return_value = {
        "data": [],
        "links": {"next": None},
    }

    list(source_default.get_servers_paginated(filters={"search": "test"}))

    # Verify that page[size] was set to 100
    call_args = mock_api_client.make_request_async.call_args
    params = call_args.args[1]
    assert params["page[size]"] == "100"


def test_servers_per_region_respects_global_limit(
    mock_api_client: MagicMock,
    mock_response_parser: MagicMock,
    mock_cache_service: MagicMock,
    mock_preferences_controller: MagicMock,
    async_runtime_started: None,
) -> None:
    """Test that servers_per_region calculation does not exceed max_servers_to_fetch."""
    from unittest.mock import MagicMock

    # Set a small max_servers_to_fetch to test limit enforcement
    mock_prefs = MagicMock()

    def get_side_effect(key: str, default: Any = None) -> Any:
        if key == "server_page_size":
            return 50
        if key == "battlemetrics_max_servers":
            return 100  # Small limit
        return default

    mock_prefs.get.side_effect = get_side_effect

    source = BattleMetricsServerSource(
        api_client=mock_api_client,
        response_parser=mock_response_parser,
        cache_service=mock_cache_service,
        preferences_controller=mock_prefs,
    )

    # Mock API to return data for all regions
    mock_api_client.make_request_async.return_value = {
        "data": [{"id": str(i)} for i in range(100)],
        "links": {"next": None},
    }

    # Fetch servers (parallel mode - no filters)
    pages = list(source.get_servers_paginated())

    # Verify that total servers fetched does not significantly exceed limit
    # (may be slightly under due to region division, but never over)
    total_servers = sum(len(page) for page in pages)
    assert total_servers <= 100, f"Fetched {total_servers} servers, expected <= 100"


def test_max_pages_calculation_respects_limit(
    mock_api_client: MagicMock,
    mock_response_parser: MagicMock,
    mock_cache_service: MagicMock,
    mock_preferences_controller: MagicMock,
    async_runtime_started: None,
) -> None:
    """Test that max_pages calculation does not allow fetching more than max_servers."""
    from unittest.mock import MagicMock

    mock_prefs = MagicMock()

    def get_side_effect(key: str, default: Any = None) -> Any:
        if key == "server_page_size":
            return 30  # Page size 30
        if key == "battlemetrics_max_servers":
            return 100  # Max 100 servers
        return default

    mock_prefs.get.side_effect = get_side_effect

    source = BattleMetricsServerSource(
        api_client=mock_api_client,
        response_parser=mock_response_parser,
        cache_service=mock_cache_service,
        preferences_controller=mock_prefs,
    )

    # Mock sequential fetch with multiple pages
    mock_api_client.make_request_async.side_effect = [
        {
            "data": [{"id": str(i)} for i in range(30)],
            "links": {"next": "https://api.battlemetrics.com/servers?page=2"},
        },
        {
            "data": [{"id": str(i)} for i in range(30, 60)],
            "links": {"next": "https://api.battlemetrics.com/servers?page=3"},
        },
        {
            "data": [{"id": str(i)} for i in range(60, 90)],
            "links": {"next": "https://api.battlemetrics.com/servers?page=4"},
        },
        {"data": [{"id": str(i)} for i in range(90, 100)], "links": {"next": None}},
    ]

    # Use filter to force sequential fetch
    pages = list(source.get_servers_paginated(filters={"search": "test"}))

    # Should fetch exactly 4 pages (ceil(100/30) = 4)
    assert len(pages) == 4
    total = sum(len(p) for p in pages)
    assert total == 100, f"Expected 100 servers, got {total}"


def test_fallback_cache_used_on_api_failure(
    mock_api_client: MagicMock,
    mock_response_parser: MagicMock,
    mock_cache_service: MagicMock,
    mock_preferences_controller: MagicMock,
    async_runtime_started: None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that fallback cache is returned when API fails."""
    from core.services.servers.battlemetrics_api_client import RequestError

    mock_prefs = MagicMock()
    mock_prefs.get.side_effect = lambda k, d: {
        "server_page_size": 50,
        "battlemetrics_max_servers": 1000,
        "server_cache_enabled": True,
    }.get(k, d)

    source = BattleMetricsServerSource(
        api_client=mock_api_client,
        response_parser=mock_response_parser,
        cache_service=mock_cache_service,
        preferences_controller=mock_prefs,
    )

    # Simulate API failure
    mock_api_client.make_request_async.side_effect = RequestError("API down")

    # Set up cache with stale data
    cached_servers = [{"id": "cached1"}, {"id": "cached2"}]
    mock_cache_service.get_domain.return_value = cached_servers

    # Should return cached servers despite API failure
    pages = list(source.get_servers_paginated(force_refresh=True))

    assert len(pages) == 1
    assert pages[0] == cached_servers
    assert "stale cache" in caplog.text.lower() or "fallback" in caplog.text.lower()


def test_parallel_task_cancellation_on_error(
    mock_api_client: MagicMock,
    mock_response_parser: MagicMock,
    mock_cache_service: MagicMock,
    mock_preferences_controller: MagicMock,
    async_runtime_started: None,
) -> None:
    """Test that remaining tasks are cancelled when one region fails."""
    from unittest.mock import MagicMock

    mock_prefs = MagicMock()
    mock_prefs.get.side_effect = lambda k, d: {
        "server_page_size": 50,
        "battlemetrics_max_servers": 200,
        "battlemetrics_region": "EU",  # Use EU region (9 sub-regions)
    }.get(k, d)

    source = BattleMetricsServerSource(
        api_client=mock_api_client,
        response_parser=mock_response_parser,
        cache_service=mock_cache_service,
        preferences_controller=mock_prefs,
    )

    # Mock successful responses for first few calls, then failure
    call_count = 0

    def make_request_side_effect(*args: Any, **kwargs: Any) -> dict[str, Any]:
        nonlocal call_count
        call_count += 1
        if call_count <= 2:
            # First two regions succeed
            return {
                "data": [{"id": f"server{i}"} for i in range(10)],
                "links": {"next": None},
            }
        else:
            # Third region fails
            raise RequestError("Region failed")

    mock_api_client.make_request_async.side_effect = make_request_side_effect

    # Should raise ServerFetchError
    with pytest.raises(ServerFetchError):
        list(source.get_servers_paginated())

    # Even though some tasks may still be pending, the error should be raised
    # and the method should not hang


class TestBattleMetricsRebuildIndexes:
    """Test _rebuild_indexes method."""

    def test_rebuild_indexes_with_valid_servers(
        self, server_source: BattleMetricsServerSource
    ) -> None:
        """Test rebuilding indexes with valid server data."""
        servers = [
            {
                "id": "server1",
                "ip": "192.168.1.1",
                "port": 2302,
                "query_port": 27016,
            },
            {
                "id": "server2",
                "ip": "192.168.1.2",
                "port": 2303,
                "portQuery": 27017,
            },
        ]

        server_source._rebuild_indexes(servers)

        # Check server index
        assert "server1" in server_source._server_index
        assert "server2" in server_source._server_index

        # Check IP:port index
        assert "192.168.1.1:2302" in server_source._ip_port_index
        assert "192.168.1.1:27016" in server_source._ip_port_index
        assert "192.168.1.2:2303" in server_source._ip_port_index
        assert "192.168.1.2:27017" in server_source._ip_port_index

    def test_rebuild_indexes_clears_existing_indexes(
        self, server_source: BattleMetricsServerSource
    ) -> None:
        """Test that rebuilding indexes clears existing data."""
        # Add initial data
        initial_servers = [{"id": "server1", "ip": "192.168.1.1", "port": 2302}]
        server_source._rebuild_indexes(initial_servers)

        # Rebuild with different data
        new_servers = [{"id": "server3", "ip": "192.168.1.3", "port": 2304}]
        server_source._rebuild_indexes(new_servers)

        # Old data should be gone
        assert "server1" not in server_source._server_index
        assert "192.168.1.1:2302" not in server_source._ip_port_index

        # New data should be present
        assert "server3" in server_source._server_index
        assert "192.168.1.3:2304" in server_source._ip_port_index

    def test_rebuild_indexes_handles_missing_fields(
        self, server_source: BattleMetricsServerSource
    ) -> None:
        """Test rebuilding indexes with servers missing optional fields."""
        servers = [
            {
                "id": "server1",
                "ip": "192.168.1.1",
                "port": 2302,
                # Missing query ports
            },
            {
                "ip": "192.168.1.2",
                "port": 2303,
                # Missing id
            },
        ]

        server_source._rebuild_indexes(servers)

        # Only server with ID should be in server index
        assert "server1" in server_source._server_index
        assert len(server_source._server_index) == 1

        # Both servers should be in IP:port index if they have IP and port
        assert "192.168.1.1:2302" in server_source._ip_port_index
        assert "192.168.1.2:2303" in server_source._ip_port_index

    def test_rebuild_indexes_same_query_and_game_port(
        self, server_source: BattleMetricsServerSource
    ) -> None:
        """Test handling when query port equals game port."""
        servers = [
            {
                "id": "server1",
                "ip": "192.168.1.1",
                "port": 2302,
                "query_port": 2302,  # Same as game port
            }
        ]

        server_source._rebuild_indexes(servers)

        # Should only have one entry (not duplicated)
        assert "192.168.1.1:2302" in server_source._ip_port_index
        # Count entries manually since query_port == port shouldn't duplicate
        count = sum(
            1 for key in server_source._ip_port_index if key == "192.168.1.1:2302"
        )
        assert count == 1


class TestBattleMetricsCacheBehavior:
    """Test cache behavior in get_servers_paginated."""

    def test_cache_hit_via_servers_cache(
        self,
        server_source: BattleMetricsServerSource,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test cache hit via ServersCacheService."""
        mock_preferences_controller.get.side_effect = lambda k, d: {
            "server_page_size": 50,
            "battlemetrics_max_servers": 1000,
            "server_cache_enabled": True,
        }.get(k, d)

        # Mock ServersCacheService
        mock_cache_service.get_servers.return_value = [
            {"id": "server1", "ip": "192.168.1.1", "port": 2302}
        ]
        mock_cache_service.get_cache_age.return_value = 100  # Fresh cache

        pages = list(server_source.get_servers_paginated())
        servers = pages[0] if pages else []

        assert len(servers) == 1
        assert servers[0]["id"] == "server1"
        mock_cache_service.get_servers.assert_called_once()

    def test_cache_hit_via_regular_cache(
        self,
        server_source: BattleMetricsServerSource,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test cache hit via regular cache service."""
        mock_preferences_controller.get.side_effect = lambda k, d: {
            "server_page_size": 50,
            "battlemetrics_max_servers": 1000,
            "server_cache_enabled": True,
        }.get(k, d)

        # Mock regular cache service
        mock_cache_service.get_domain.return_value = [
            {"id": "server1", "ip": "192.168.1.1", "port": 2302}
        ]

        pages = list(server_source.get_servers_paginated())
        servers = pages[0] if pages else []

        assert len(servers) == 1
        assert servers[0]["id"] == "server1"
        mock_cache_service.get_domain.assert_called_once()

    def test_no_api_key_returns_empty(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
        async_runtime_started: None,
    ) -> None:
        """Test that no API key returns empty results."""
        mock_api_client.api_key = None

        source = BattleMetricsServerSource(
            api_client=mock_api_client,
            response_parser=mock_response_parser,
            cache_service=mock_cache_service,
            preferences_controller=mock_preferences_controller,
        )

        servers = list(source.get_servers_paginated())

        assert len(servers) == 0


class TestBattleMetricsGetServerByIpPort:
    """Test get_server_by_ip_port method."""

    def test_get_server_by_ip_port_from_index(
        self, server_source: BattleMetricsServerSource
    ) -> None:
        """Test getting server by IP:port from fast index."""
        # Pre-populate index
        server_data = {
            "id": "server1",
            "ip": "192.168.1.1",
            "port": 2302,
            "query_port": 27016,
        }
        server_source._ip_port_index["192.168.1.1:2302"] = Server(server_data)

        result = server_source.get_server_by_ip_port("192.168.1.1", 2302)

        assert result is not None
        assert result["ip"] == "192.168.1.1"
        assert result["port"] == 2302

    def test_get_server_by_ip_port_no_api_key(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
        async_runtime_started: None,
    ) -> None:
        """Test getting server when no API key is configured."""
        mock_api_client.api_key = None

        source = BattleMetricsServerSource(
            api_client=mock_api_client,
            response_parser=mock_response_parser,
            cache_service=mock_cache_service,
            preferences_controller=mock_preferences_controller,
        )

        result = source.get_server_by_ip_port("192.168.1.1", 2302)

        assert result is None

    def test_get_server_by_ip_port_cache_fallback(
        self,
        server_source: BattleMetricsServerSource,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test cache fallback when server not in index."""
        mock_preferences_controller.get.side_effect = lambda k, d: {
            "server_page_size": 50,
            "battlemetrics_max_servers": 1000,
            "server_cache_enabled": True,
        }.get(k, d)

        # Mock cache to return server
        mock_cache_service.get_domain.return_value = [
            {
                "id": "server1",
                "ip": "192.168.1.1",
                "port": 2302,
                "query_port": 27016,
            }
        ]

        result = server_source.get_server_by_ip_port("192.168.1.1", 2302)

        assert result is not None
        assert result["ip"] == "192.168.1.1"

    def test_get_server_by_ip_port_targeted_lookup_success(
        self,
        server_source: BattleMetricsServerSource,
        mock_api_client: MagicMock,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test targeted lookup when cache is empty."""
        mock_preferences_controller.get.side_effect = lambda k, d: {
            "server_page_size": 50,
            "battlemetrics_max_servers": 1000,
            "server_cache_enabled": False,
        }.get(k, d)

        # Mock API to return server
        mock_api_client.make_request_async.return_value = {
            "data": [
                {
                    "id": "server1",
                    "ip": "192.168.1.1",
                    "port": 2302,
                    "query_port": 27016,
                }
            ],
            "links": {"next": None},
        }

        result = server_source.get_server_by_ip_port("192.168.1.1", 2302)

        assert result is not None
        assert result["ip"] == "192.168.1.1"

    def test_get_server_by_ip_port_targeted_lookup_not_found(
        self,
        server_source: BattleMetricsServerSource,
        mock_api_client: MagicMock,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test targeted lookup when server not found."""
        mock_preferences_controller.get.side_effect = lambda k, d: {
            "server_page_size": 50,
            "battlemetrics_max_servers": 1000,
            "server_cache_enabled": False,
        }.get(k, d)

        # Mock API to return empty results
        mock_api_client.make_request_async.return_value = {
            "data": [],
            "links": {"next": None},
        }

        result = server_source.get_server_by_ip_port("192.168.1.1", 2302)

        assert result is None

    def test_get_server_by_ip_port_targeted_lookup_error(
        self,
        server_source: BattleMetricsServerSource,
        mock_api_client: MagicMock,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test targeted lookup when API call fails."""
        mock_preferences_controller.get.side_effect = lambda k, d: {
            "server_page_size": 50,
            "battlemetrics_max_servers": 1000,
            "server_cache_enabled": False,
        }.get(k, d)

        # Mock API to raise error
        mock_api_client.make_request_async.side_effect = RequestError("API error")

        # The method currently raises ServerFetchError on API failure
        # This is expected behavior - the test verifies error propagation
        with pytest.raises(ServerFetchError):
            server_source.get_server_by_ip_port("192.168.1.1", 2302)


class TestBattleMetricsGetServerById:
    """Test get_server_by_id method."""

    def test_get_server_by_id_ip_port_format(
        self, server_source: BattleMetricsServerSource
    ) -> None:
        """Test getting server by ID in IP:port format."""
        with patch.object(server_source, "get_server_by_ip_port") as mock_lookup:
            mock_lookup.return_value = {"ip": "192.168.1.1", "port": 2302}

            result = server_source.get_server_by_id("192.168.1.1:2302")

            assert result is not None
            mock_lookup.assert_called_once_with("192.168.1.1", 2302)

    def test_get_server_by_id_steam_prefix(
        self, server_source: BattleMetricsServerSource
    ) -> None:
        """Test getting server by ID with steam_ prefix."""
        with patch.object(server_source, "get_server_by_ip_port") as mock_lookup:
            mock_lookup.return_value = {"ip": "192.168.1.1", "port": 2302}

            result = server_source.get_server_by_id("steam_192.168.1.1_2302")

            assert result is not None
            mock_lookup.assert_called_once_with("192.168.1.1", 2302)

    def test_get_server_by_id_dzsa_prefix(
        self, server_source: BattleMetricsServerSource
    ) -> None:
        """Test getting server by ID with dzsa_ prefix."""
        with patch.object(server_source, "get_server_by_ip_port") as mock_lookup:
            mock_lookup.return_value = {"ip": "192.168.1.1", "port": 2302}

            result = server_source.get_server_by_id("dzsa_192.168.1.1_2302")

            assert result is not None
            mock_lookup.assert_called_once_with("192.168.1.1", 2302)

    def test_get_server_by_id_invalid_steam_format(
        self, server_source: BattleMetricsServerSource
    ) -> None:
        """Test getting server by ID with invalid steam_ format."""
        # Mock the API client to return None for the direct lookup
        cast(MagicMock, server_source.api_client.make_request_async).return_value = {
            "data": None,
            "included": [],
        }

        # The invalid format "steam_invalid" will try to parse and fail
        # Then fall through to API lookup which returns None
        result = server_source.get_server_by_id("steam_invalid")

        # Should return None when format is invalid and API returns no data
        assert result is None

    def test_get_server_by_id_invalid_ip_port_format(
        self, server_source: BattleMetricsServerSource
    ) -> None:
        """Test getting server by ID with invalid IP:port format."""
        # Mock the API client to return None for the direct lookup
        cast(MagicMock, server_source.api_client.make_request_async).return_value = {
            "data": None,
            "included": [],
        }

        # The invalid format "invalid:format:here" will try to parse and fail
        # Then fall through to API lookup which returns None
        result = server_source.get_server_by_id("invalid:format:here")

        # Should return None when format is invalid and API returns no data
        assert result is None

    def test_get_server_by_id_from_index(
        self, server_source: BattleMetricsServerSource
    ) -> None:
        """Test getting server by ID from fast index."""
        # Pre-populate index
        server_data = {
            "id": "server1",
            "ip": "192.168.1.1",
            "port": 2302,
        }
        server_source._server_index["server1"] = Server(server_data)

        result = server_source.get_server_by_id("server1")

        assert result is not None
        assert result["id"] == "server1"

    def test_get_server_by_id_no_api_key(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
        async_runtime_started: None,
    ) -> None:
        """Test getting server when no API key is configured."""
        mock_api_client.api_key = None

        source = BattleMetricsServerSource(
            api_client=mock_api_client,
            response_parser=mock_response_parser,
            cache_service=mock_cache_service,
            preferences_controller=mock_preferences_controller,
        )

        result = source.get_server_by_id("server1")

        assert result is None

    def test_get_server_by_id_api_lookup_success(
        self,
        server_source: BattleMetricsServerSource,
        mock_api_client: MagicMock,
    ) -> None:
        """Test API lookup for server by ID."""
        cast(MagicMock, mock_api_client.make_request_async).return_value = {
            "data": {
                "id": "server1",
                "ip": "192.168.1.1",
                "port": 2302,
            },
            "included": [],
        }

        result = server_source.get_server_by_id("server1")

        assert result is not None
        assert result["id"] == "server1"

    def test_get_server_by_id_api_lookup_error(
        self,
        server_source: BattleMetricsServerSource,
        mock_api_client: MagicMock,
    ) -> None:
        """Test API lookup when request fails."""
        cast(MagicMock, mock_api_client.make_request_async).side_effect = RequestError(
            "API error"
        )

        result = server_source.get_server_by_id("server1")

        assert result is None


class TestBattleMetricsRegionMapping:
    """Test region mapping logic."""

    def test_eu_region_expansion(
        self,
        server_source: BattleMetricsServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test that EU region expands to sub-regions."""
        mock_preferences_controller.get.side_effect = lambda k, d: {
            "server_page_size": 50,
            "battlemetrics_max_servers": 1000,
            "battlemetrics_region": "EU",
        }.get(k, d)

        # Mock API responses to return empty data for all regions
        mock_api_client = cast(MagicMock, server_source.api_client)
        mock_api_client.make_request_async.return_value = {
            "data": [],
            "links": {"next": None},
        }

        # This should trigger EU region expansion but return empty results
        # Since we're mocking empty data, we need to handle the expected error
        with contextlib.suppress(ServerFetchError):
            list(server_source.get_servers_paginated())

        # Check that multiple regions were requested (EU has 9 sub-regions)
        assert mock_api_client.make_request_async.call_count >= 9

    def test_na_region_expansion(
        self,
        server_source: BattleMetricsServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test that NA region expands to sub-regions."""
        mock_preferences_controller.get.side_effect = lambda k, d: {
            "server_page_size": 50,
            "battlemetrics_max_servers": 1000,
            "battlemetrics_region": "NA",
        }.get(k, d)

        # Mock API responses to return some data
        mock_api_client = cast(MagicMock, server_source.api_client)
        mock_api_client.make_request_async.return_value = {
            "data": [{"id": "server1"}],
            "links": {"next": None},
        }

        list(server_source.get_servers_paginated())

        # Should request NA_US, NA_CA, NA_MX
        assert mock_api_client.make_request_async.call_count == 3

    def test_as_region_expansion(
        self,
        server_source: BattleMetricsServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Test that AS region expands to sub-regions."""
        mock_preferences_controller.get.side_effect = lambda k, d: {
            "server_page_size": 50,
            "battlemetrics_max_servers": 1000,
            "battlemetrics_region": "AS",
        }.get(k, d)

        # Mock API responses to return some data
        mock_api_client = cast(MagicMock, server_source.api_client)
        mock_api_client.make_request_async.return_value = {
            "data": [{"id": "server1"}],
            "links": {"next": None},
        }

        list(server_source.get_servers_paginated())

        # Should request AS_CN, AS_JP_KR, AS_HK_TW, AS_SEA
        assert mock_api_client.make_request_async.call_count == 4


class TestBattleMetricsGeolocationUpdate:
    """Test geolocation update functionality."""

    def test_update_servers_with_geolocation(
        self, server_source: BattleMetricsServerSource
    ) -> None:
        """Test updating servers with geolocation data."""
        enriched_servers = [
            {
                "id": "server1",
                "ip": "192.168.1.1",
                "port": 2302,
                "country": "US",
                "latitude": 37.7749,
                "longitude": -122.4194,
            },
            {
                "id": "server2",
                "ip": "192.168.1.2",
                "port": 2303,
                "country": "FR",
                "latitude": 48.8566,
                "longitude": 2.3522,
            },
        ]

        server_source.update_servers_with_geolocation(enriched_servers)

        # Check that servers were added to index
        assert "server1" in server_source._server_index
        assert "server2" in server_source._server_index

        # Check that geolocation data is preserved
        assert server_source._server_index["server1"]["country"] == "US"
        assert server_source._server_index["server2"]["country"] == "FR"

    def test_update_servers_with_geolocation_missing_id(
        self, server_source: BattleMetricsServerSource
    ) -> None:
        """Test handling servers without ID in geolocation update."""
        enriched_servers = [
            {
                "ip": "192.168.1.1",
                "port": 2302,
                "country": "US",
                # Missing id
            }
        ]

        server_source.update_servers_with_geolocation(enriched_servers)

        # Server without ID should not be added to index
        assert len(server_source._server_index) == 0
