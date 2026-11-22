"""Targeted edge-case tests for BattleMetricsServerSource.

Covers error branches not exercised by the main test file:
- __init__: API key test exception, AsyncRuntime not running
- get_servers_paginated: ServersCache read/write errors, stale fallback,
  inner cache paths within lock
- _fetch_from_api: AsyncRuntime unavailable, unknown region, parallel task errors
- _fetch_sequential_async: max_pages break, ClientError/KeyError
- get_server_by_ip_port: cache fallback exception, cache add on targeted lookup
- get_server_by_id: legacy ID parse error, AsyncRuntime unavailable
"""

from collections.abc import Generator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.interfaces.server_interfaces import (
    IBattleMetricsAPIClientAsync,
    IBattleMetricsResponseParser,
)
from core.services.cache.servers_cache_service import ServersCacheService
from core.services.servers.battlemetrics_api_client import RequestError
from core.services.servers.battlemetrics_server_source import BattleMetricsServerSource
from core.types.server import Server
from core.utils.exceptions import ServerFetchError

API_KEY = "test_api_key_abcdefghijklmnopqrstuvwxyz"


# Shared fixtures


@pytest.fixture
def mock_api_client() -> MagicMock:
    mock = MagicMock(spec=IBattleMetricsAPIClientAsync)
    mock.test_api_key_async = AsyncMock(return_value=True)
    mock.make_request_async = AsyncMock()
    mock.subscription_blocked = False
    mock.api_key = API_KEY
    return mock


@pytest.fixture
def mock_response_parser() -> MagicMock:
    mock = MagicMock(spec=IBattleMetricsResponseParser)
    mock.parse_server_data.side_effect = lambda server_data, _: server_data
    return mock


@pytest.fixture
def mock_cache_service() -> MagicMock:
    mock = MagicMock(spec=ServersCacheService)
    mock.get_servers.return_value = None
    mock.set_servers.return_value = None
    mock.get_domain.return_value = None
    mock.set_domain.return_value = None
    mock.get_cache_age.return_value = None
    return mock


@pytest.fixture
def mock_preferences_controller() -> MagicMock:
    mock = MagicMock()

    def get_side_effect(key: str, default: Any = None) -> Any:
        if key == "server_page_size":
            return 50
        if key == "battlemetrics_max_servers":
            return 1000
        if key == "server_cache_enabled":
            return True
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
    """Provides a BattleMetricsServerSource with mocked deps and running AsyncRuntime."""
    return BattleMetricsServerSource(
        api_client=mock_api_client,
        response_parser=mock_response_parser,
        cache_service=mock_cache_service,
        preferences_controller=mock_preferences_controller,
    )


def _mock_async_runtime(
    mock_api_client: MagicMock,
    mock_response_parser: MagicMock,
    mock_cache_service: MagicMock,
    mock_preferences_controller: MagicMock,
    is_running: bool = True,
    submit_side_effect: Any = None,
) -> tuple[BattleMetricsServerSource, MagicMock]:
    """Create a source with a mocked module-level async_runtime."""
    mock_rt = MagicMock()
    mock_rt.is_running.return_value = is_running
    if submit_side_effect:
        mock_rt.submit_coroutine.side_effect = submit_side_effect
    else:
        mock_rt.submit_coroutine = MagicMock()

    with patch(
        "core.services.servers.battlemetrics_server_source.async_runtime", mock_rt
    ):
        source = BattleMetricsServerSource(
            api_client=mock_api_client,
            response_parser=mock_response_parser,
            cache_service=mock_cache_service,
            preferences_controller=mock_preferences_controller,
        )
        source._async_runtime = mock_rt
    return source, mock_rt


# __init__ — API key test exception, AsyncRuntime not running


class TestInitEdgeCases:
    """Tests for __init__ edge cases."""

    def test_init_api_key_test_exception(
        self,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """future.result() raises -> logs 'Failed to test API key' (lines 148-149)."""
        mock_api_client = MagicMock(spec=IBattleMetricsAPIClientAsync)
        mock_api_client.test_api_key_async = AsyncMock()
        mock_api_client.subscription_blocked = False
        mock_api_client.api_key = API_KEY

        mock_rt = MagicMock()
        mock_rt.is_running.return_value = True
        mock_rt.submit_coroutine.return_value = MagicMock(
            result=MagicMock(side_effect=TimeoutError("test timeout"))
        )

        with patch(
            "core.services.servers.battlemetrics_server_source.async_runtime", mock_rt
        ):
            source = BattleMetricsServerSource(
                api_client=mock_api_client,
                response_parser=mock_response_parser,
                cache_service=mock_cache_service,
                preferences_controller=mock_preferences_controller,
            )
        assert source is not None

    def test_init_async_runtime_not_running(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """AsyncRuntime not running -> logs 'Cannot test API key' (lines 150-151)."""
        mock_rt = MagicMock()
        mock_rt.is_running.return_value = False

        with patch(
            "core.services.servers.battlemetrics_server_source.async_runtime", mock_rt
        ):
            source = BattleMetricsServerSource(
                api_client=mock_api_client,
                response_parser=mock_response_parser,
                cache_service=mock_cache_service,
                preferences_controller=mock_preferences_controller,
            )
        assert source is not None


# get_servers_paginated — ServersCache read error (pre-lock)


class TestServersCacheReadErrorPreLock:
    """ServersCache read error when not force_refresh."""

    def test_servers_cache_read_error_falls_back(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """ServersCache.get_servers raises -> fallback to regular cache (lines 217-218)."""
        source, _ = _mock_async_runtime(
            mock_api_client,
            mock_response_parser,
            mock_cache_service,
            mock_preferences_controller,
        )

        mock_cache_service.get_servers.side_effect = OSError("read fail")
        mock_cache_service.get_domain.return_value = [
            {"id": "cached1", "ip": "1.2.3.4", "port": 2302}
        ]

        pages = list(source.get_servers_paginated())
        servers = pages[0] if pages else []
        assert len(servers) == 1
        assert servers[0]["id"] == "cached1"


# get_servers_paginated — inner cache paths within _fetch_lock


class TestServersCacheInnerPaths:
    """ServersCache read/write error and hit paths within _fetch_lock."""

    def test_inner_cache_hit_within_lock(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Cache populated while waiting for lock -> yields from cache (lines 261-266)."""
        source, _ = _mock_async_runtime(
            mock_api_client,
            mock_response_parser,
            mock_cache_service,
            mock_preferences_controller,
        )

        cached_servers = [{"id": "cached1", "ip": "1.2.3.4", "port": 2302}]
        mock_cache_service.get_servers.return_value = cached_servers

        pages = list(source.get_servers_paginated())
        servers = pages[0] if pages else []
        assert len(servers) == 1
        assert servers[0]["id"] == "cached1"

    def test_servers_cache_write_error_fallback(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """ServersCache.set_servers raises -> fallback to regular cache (lines 290-310)."""
        source, mock_rt = _mock_async_runtime(
            mock_api_client,
            mock_response_parser,
            mock_cache_service,
            mock_preferences_controller,
        )

        mock_cache_service.get_servers.return_value = None
        mock_cache_service.set_servers.side_effect = RuntimeError("write fail")

        fake_servers = [{"id": "srv1", "ip": "1.2.3.4", "port": 2302}]

        def fake_submit(coroutine: Any) -> Any:
            future = MagicMock()
            future.result.return_value = fake_servers
            return future

        mock_rt.submit_coroutine.side_effect = fake_submit

        with patch.object(source, "_fetch_from_api") as mock_fetch:
            mock_fetch.return_value = [fake_servers]
            list(source.get_servers_paginated())

        mock_cache_service.set_domain.assert_called()


# get_servers_paginated — stale cache via ServersCache


class TestStaleCacheFallback:
    """Stale cache fallback via ServersCache on fetch failure."""

    def test_servers_cache_stale_fallback(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """API fails; ServersCache returns stale data -> yields stale (lines 330-337)."""
        source, _ = _mock_async_runtime(
            mock_api_client,
            mock_response_parser,
            mock_cache_service,
            mock_preferences_controller,
        )

        stale_servers = [{"id": "stale1", "ip": "1.2.3.4", "port": 2302}]

        # First get_servers call (pre-fetch) returns None
        # Second get_servers call (fallback) returns stale
        mock_cache_service.get_servers.side_effect = [None, stale_servers]
        mock_cache_service.get_domain.return_value = None

        with patch.object(source, "_fetch_from_api") as mock_fetch:
            mock_fetch.side_effect = ConnectionError("API error")
            pages = list(source.get_servers_paginated(force_refresh=True))

        servers = pages[0] if pages else []
        assert len(servers) == 1
        assert servers[0]["id"] == "stale1"
        # Verify the fallback call used include_expired=True
        calls = mock_cache_service.get_servers.call_args_list
        assert calls[-1].kwargs.get("include_expired") is True


# _fetch_from_api — AsyncRuntime unavailable


class TestFetchFromApiRuntimeNotAvailable:
    """Tests for _fetch_from_api when AsyncRuntime is unavailable."""

    def test_async_not_running_sequential(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Sequential fetch with AsyncRuntime not running -> ServerFetchError (line 377)."""
        source, _ = _mock_async_runtime(
            mock_api_client,
            mock_response_parser,
            mock_cache_service,
            mock_preferences_controller,
            is_running=False,
        )

        with pytest.raises(ServerFetchError, match="AsyncRuntime not available"):
            list(source.get_servers_paginated(filters={"search": "test"}))

    def test_async_not_running_parallel(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Parallel fetch with AsyncRuntime not running -> ServerFetchError (line 473)."""
        source, _ = _mock_async_runtime(
            mock_api_client,
            mock_response_parser,
            mock_cache_service,
            mock_preferences_controller,
            is_running=False,
        )

        with pytest.raises(ServerFetchError, match="cannot fetch"):
            list(source.get_servers_paginated())


# _fetch_from_api — unknown region


class TestUnknownRegion:
    """Test fallback to all regions for unknown configured region."""

    def test_unknown_region_fallback(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        """Unknown region code triggers all-regions fallback (lines 404, 407-411)."""
        mock_prefs = MagicMock()
        mock_prefs.get.side_effect = lambda k, d: {
            "server_page_size": 50,
            "battlemetrics_max_servers": 1000,
            "battlemetrics_region": "UNKNOWN",
        }.get(k, d)

        mock_cache_service.get_servers.return_value = None
        mock_cache_service.get_domain.return_value = None

        def fake_submit(coroutine: Any) -> Any:
            future = MagicMock()
            future.result.return_value = [{"id": "srv1", "ip": "1.2.3.4", "port": 2302}]
            future.done.return_value = True
            return future

        source, _ = _mock_async_runtime(
            mock_api_client,
            mock_response_parser,
            mock_cache_service,
            mock_prefs,
            submit_side_effect=fake_submit,
        )

        pages = list(source.get_servers_paginated())
        servers = pages[0] if pages else []
        assert len(servers) > 0

    def test_unknown_region_no_servers_raises(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        """Unknown region returns no servers -> ServerFetchError."""
        mock_prefs = MagicMock()
        mock_prefs.get.side_effect = lambda k, d: {
            "server_page_size": 50,
            "battlemetrics_max_servers": 1000,
            "battlemetrics_region": "UNKNOWN",
        }.get(k, d)

        mock_cache_service.get_servers.return_value = None
        mock_cache_service.get_domain.return_value = None

        source, _ = _mock_async_runtime(
            mock_api_client,
            mock_response_parser,
            mock_cache_service,
            mock_prefs,
        )

        with pytest.raises(ServerFetchError):
            list(source.get_servers_paginated())


# _fetch_from_api — task cancellation on error


class TestParallelTaskCancellation:
    """Test parallel task cancellation when one region fails."""

    def test_task_cancellation_on_region_error(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
        async_runtime_started: None,
    ) -> None:
        """Region failure -> remaining tasks cancelled (lines 514-517, 520)."""
        mock_prefs = MagicMock()
        mock_prefs.get.side_effect = lambda k, d: {
            "server_page_size": 50,
            "battlemetrics_max_servers": 200,
            "battlemetrics_region": "NA",
        }.get(k, d)

        mock_cache_service.get_servers.return_value = None
        mock_cache_service.get_domain.return_value = None

        call_count = [0]

        def fake_submit(coroutine: Any) -> Any:
            future = MagicMock()
            call_count[0] += 1
            if call_count[0] == 1:
                future.result.side_effect = RequestError("region failed")
            else:
                future.result.return_value = [
                    {"id": f"s{i}", "ip": "1.2.3.4", "port": 2302} for i in range(10)
                ]
            future.done.return_value = call_count[0] != 1
            return future

        mock_rt = MagicMock()
        mock_rt.is_running.return_value = True
        mock_rt.submit_coroutine.side_effect = fake_submit

        with patch.object(
            BattleMetricsServerSource, "_async_runtime", mock_rt, create=True
        ):
            source = BattleMetricsServerSource(
                api_client=mock_api_client,
                response_parser=mock_response_parser,
                cache_service=mock_cache_service,
                preferences_controller=mock_prefs,
            )
            source._async_runtime = mock_rt

            with patch("asyncio.sleep"), pytest.raises(ServerFetchError):
                list(source.get_servers_paginated())


# get_server_by_ip_port — cache fallback exception and cache add


class TestGetServerByIpPortEdgeCases:
    """Tests for get_server_by_ip_port edge cases."""

    def test_cache_fallback_exception(
        self,
        server_source: BattleMetricsServerSource,
        mock_api_client: MagicMock,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Cache fallback exception caught in get_server_by_ip_port (lines 679-680)."""
        mock_preferences_controller.get.side_effect = lambda k, d: {
            "server_page_size": 50,
            "battlemetrics_max_servers": 1000,
            "server_cache_enabled": True,
        }.get(k, d)

        with patch.object(
            server_source, "get_servers_paginated", side_effect=ConnectionError("stop")
        ):
            result = server_source.get_server_by_ip_port("1.2.3.4", 2302)
        assert result is None

    def test_cache_add_on_targeted_lookup(
        self,
        server_source: BattleMetricsServerSource,
        mock_api_client: MagicMock,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Server found via targeted lookup is added to cache (lines 697-700)."""
        mock_preferences_controller.get.side_effect = lambda k, d: {
            "server_page_size": 50,
            "battlemetrics_max_servers": 1000,
            "server_cache_enabled": True,
        }.get(k, d)

        def fake_paginated(*args: Any, **kwargs: Any) -> Any:
            return iter([[{"id": "srv1", "ip": "1.2.3.4", "port": 2302}]])

        with patch.object(
            server_source, "get_servers_paginated", side_effect=fake_paginated
        ):
            result = server_source.get_server_by_ip_port("1.2.3.4", 2302)
            assert result is not None
            assert result["id"] == "srv1"

        assert "srv1" in server_source._server_index

    def test_targeted_lookup_connection_error(
        self,
        server_source: BattleMetricsServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Targeted lookup OSError caught (line 703)."""
        mock_preferences_controller.get.side_effect = lambda k, d: {
            "server_page_size": 50,
            "battlemetrics_max_servers": 1000,
            "server_cache_enabled": False,
        }.get(k, d)

        with patch.object(
            server_source, "get_servers_paginated", side_effect=OSError("network")
        ):
            result = server_source.get_server_by_ip_port("1.2.3.4", 2302)
        assert result is None


# get_server_by_id — legacy ID error


class TestGetServerByIdEdgeCases:
    """Tests for get_server_by_id edge cases."""

    def test_legacy_id_parse_error_steam(
        self, server_source: BattleMetricsServerSource
    ) -> None:
        """Malformed steam_ ID causes ValueError (lines 728-730)."""
        result = server_source.get_server_by_id("steam_abc_def")
        assert result is None

    def test_legacy_id_parse_error_dzsa(
        self, server_source: BattleMetricsServerSource
    ) -> None:
        """Malformed dzsa_ ID causes ValueError (lines 728-730)."""
        result = server_source.get_server_by_id("dzsa_abc_def")
        assert result is None

    def test_ipv6_ip_port_id(self, server_source: BattleMetricsServerSource) -> None:
        """Canonical IPv6 id parses the port after the last colon."""
        server_source._ip_port_index["::1:2302"] = Server({"id": "srv"})

        result = server_source.get_server_by_id("::1:2302")
        assert result == {"id": "srv"}

    def test_async_runtime_not_available_for_lookup(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """get_server_by_id with AsyncRuntime not running -> ServerFetchError (line 748)."""
        source, _ = _mock_async_runtime(
            mock_api_client,
            mock_response_parser,
            mock_cache_service,
            mock_preferences_controller,
            is_running=False,
        )

        with pytest.raises(ServerFetchError, match="AsyncRuntime not available"):
            source.get_server_by_id("server1")


# Remaining branch coverage: inner cache paths, region expansion,
# progress callback, max_pages, ClientError/KeyError


class TestInnerCachePaths:
    """Tests for inner cache paths within _fetch_lock."""

    def test_inner_cache_hit_within_lock(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
        async_runtime_started: None,
    ) -> None:
        """Cache hit within lock after pre-lock miss (lines 246-251)."""
        source = BattleMetricsServerSource(
            api_client=mock_api_client,
            response_parser=mock_response_parser,
            cache_service=mock_cache_service,
            preferences_controller=mock_preferences_controller,
        )

        cached_servers = [{"id": "inner1", "ip": "1.2.3.4", "port": 2302}]
        # First call: pre-lock miss, Second call: within-lock hit
        mock_cache_service.get_servers.side_effect = [None, cached_servers]

        pages = list(source.get_servers_paginated())
        servers = pages[0] if pages else []
        assert len(servers) == 1
        assert servers[0]["id"] == "inner1"

    def test_inner_cache_read_error_fallback(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
        async_runtime_started: None,
    ) -> None:
        """Inner ServersCache read error falls back to regular cache (lines 252-253)."""
        source = BattleMetricsServerSource(
            api_client=mock_api_client,
            response_parser=mock_response_parser,
            cache_service=mock_cache_service,
            preferences_controller=mock_preferences_controller,
        )

        # Pre-lock: get_servers returns None, get_domain returns None
        # Within-lock: get_servers raises OSError, get_domain returns data
        mock_cache_service.get_servers.side_effect = [None, OSError("read")]
        mock_cache_service.get_domain.side_effect = [
            None,
            [{"id": "from_regular", "ip": "1.2.3.4", "port": 2302}],
        ]

        pages = list(source.get_servers_paginated())
        servers = pages[0] if pages else []
        assert len(servers) == 1
        assert servers[0]["id"] == "from_regular"

    def test_regular_cache_hit_within_lock(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
        async_runtime_started: None,
    ) -> None:
        """Regular cache hit when ServersCache misses within lock (lines 261-266)."""
        source = BattleMetricsServerSource(
            api_client=mock_api_client,
            response_parser=mock_response_parser,
            cache_service=mock_cache_service,
            preferences_controller=mock_preferences_controller,
        )

        # Pre-lock: both miss
        # Within-lock: ServersCache miss, regular cache hit
        mock_cache_service.get_servers.side_effect = [None, None]
        mock_cache_service.get_domain.side_effect = [
            None,
            [{"id": "reg1", "ip": "1.2.3.4", "port": 2302}],
        ]

        pages = list(source.get_servers_paginated())
        servers = pages[0] if pages else []
        assert len(servers) == 1
        assert servers[0]["id"] == "reg1"


class TestNoServersCacheService:
    """Tests for when cache_service is not a ServersCacheService instance."""

    def test_else_branch_set_servers_regular_cache(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_preferences_controller: MagicMock,
        async_runtime_started: None,
    ) -> None:
        """When servers_cache is None, uses regular cache for writes (lines 304-310)."""
        # Use a plain MagicMock that is NOT a ServersCacheService instance
        regular_cache = MagicMock()
        regular_cache.get_servers.return_value = None
        regular_cache.get_domain.return_value = None
        regular_cache.set_domain.return_value = None

        source = BattleMetricsServerSource(
            api_client=mock_api_client,
            response_parser=mock_response_parser,
            cache_service=regular_cache,
            preferences_controller=mock_preferences_controller,
        )
        # servers_cache should be None because isinstance returns False
        assert source.servers_cache is None

        fake_servers = [{"id": "srv1", "ip": "1.2.3.4", "port": 2302}]
        with patch.object(source, "_fetch_from_api") as mock_fetch:
            mock_fetch.return_value = [fake_servers]
            list(source.get_servers_paginated())

        regular_cache.set_domain.assert_called()


class TestStaleCacheFallbackError:
    """Tests for stale cache fallback error handling."""

    def test_servers_cache_fallback_error(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
        async_runtime_started: None,
    ) -> None:
        """ServersCache fallback error caught, regular cache used (lines 336-337)."""
        source = BattleMetricsServerSource(
            api_client=mock_api_client,
            response_parser=mock_response_parser,
            cache_service=mock_cache_service,
            preferences_controller=mock_preferences_controller,
        )

        # Pre-fetch: get_servers returns None
        # After failure: get_servers(include_expired=True) raises
        # Regular cache has data
        mock_cache_service.get_servers.side_effect = [
            None,  # pre-lock
            OSError("fallback read"),  # stale fallback
        ]
        mock_cache_service.get_domain.return_value = [
            {"id": "stale_regular", "ip": "1.2.3.4", "port": 2302}
        ]

        with patch.object(source, "_fetch_from_api") as mock_fetch:
            mock_fetch.side_effect = ConnectionError("API error")
            pages = list(source.get_servers_paginated(force_refresh=True))

        servers = pages[0] if pages else []
        assert len(servers) == 1
        assert servers[0]["id"] == "stale_regular"


class TestRegionExpansion:
    """Tests for SA and OC region expansion."""

    def _make_source_with_region(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        region: str,
    ) -> BattleMetricsServerSource:
        mock_prefs = MagicMock()
        mock_prefs.get.side_effect = lambda k, d: {
            "server_page_size": 50,
            "battlemetrics_max_servers": 1000,
            "battlemetrics_region": region,
        }.get(k, d)

        source = BattleMetricsServerSource(
            api_client=mock_api_client,
            response_parser=mock_response_parser,
            cache_service=mock_cache_service,
            preferences_controller=mock_prefs,
        )
        return source

    def test_sa_region_expansion(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        async_runtime_started: None,
    ) -> None:
        """SA region expands to single region SA (line 404)."""
        source = self._make_source_with_region(
            mock_api_client, mock_response_parser, mock_cache_service, "SA"
        )
        mock_cache_service.get_servers.return_value = None
        mock_cache_service.get_domain.return_value = None

        mock_api_client.make_request_async.return_value = {
            "data": [{"id": str(i)} for i in range(50)],
            "links": {"next": None},
        }

        list(source.get_servers_paginated())
        assert mock_api_client.make_request_async.call_count == 1

    def test_oc_region_expansion(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        async_runtime_started: None,
    ) -> None:
        """OC region expands to single region OC (line 408)."""
        source = self._make_source_with_region(
            mock_api_client, mock_response_parser, mock_cache_service, "OC"
        )
        mock_cache_service.get_servers.return_value = None
        mock_cache_service.get_domain.return_value = None

        mock_api_client.make_request_async.return_value = {
            "data": [{"id": str(i)} for i in range(50)],
            "links": {"next": None},
        }

        list(source.get_servers_paginated())
        assert mock_api_client.make_request_async.call_count == 1


class TestProgressCallbackInParallel:
    """Tests for progress_callback usage in parallel fetch."""

    def test_progress_callback_region_completed_on_error(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        async_runtime_started: None,
    ) -> None:
        """progress_callback triggers region_completed on error (line 520)."""
        mock_prefs = MagicMock()
        mock_prefs.get.side_effect = lambda k, d: {
            "server_page_size": 50,
            "battlemetrics_max_servers": 200,
            "battlemetrics_region": "NA",
        }.get(k, d)

        mock_cache_service.get_servers.return_value = None
        mock_cache_service.get_domain.return_value = None

        call_count = [0]

        def fake_submit(coroutine: Any) -> Any:
            future = MagicMock()
            call_count[0] += 1
            if call_count[0] == 1:
                future.result.side_effect = RequestError("region failed")
            else:
                future.result.return_value = [
                    {"id": f"s{i}", "ip": "1.2.3.4", "port": 2302} for i in range(10)
                ]
            future.done.return_value = call_count[0] != 1
            return future

        mock_rt = MagicMock()
        mock_rt.is_running.return_value = True
        mock_rt.submit_coroutine.side_effect = fake_submit

        progress_calls = []

        def progress_cb(n: int) -> None:
            progress_calls.append(n)

        with patch.object(
            BattleMetricsServerSource, "_async_runtime", mock_rt, create=True
        ):
            source = BattleMetricsServerSource(
                api_client=mock_api_client,
                response_parser=mock_response_parser,
                cache_service=mock_cache_service,
                preferences_controller=mock_prefs,
            )
            source._async_runtime = mock_rt

            with patch("asyncio.sleep"), pytest.raises(ServerFetchError):
                list(source.get_servers_paginated(progress_callback=progress_cb))


class TestSequentialFetchEdgeCases:
    """Tests for _fetch_sequential_async edge cases."""

    def test_max_pages_break_limit(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        async_runtime_started: None,
    ) -> None:
        """max_pages breaks the loop early (line 629)."""
        mock_prefs = MagicMock()
        mock_prefs.get.side_effect = lambda k, d: {
            "server_page_size": 50,
            "battlemetrics_max_servers": 50,  # Only 1 page needed
        }.get(k, d)

        source = BattleMetricsServerSource(
            api_client=mock_api_client,
            response_parser=mock_response_parser,
            cache_service=mock_cache_service,
            preferences_controller=mock_prefs,
        )

        # API keeps returning next page links, but max_pages limits to 1
        mock_api_client.make_request_async.return_value = {
            "data": [{"id": "srv"}],
            "links": {"next": "https://api.battlemetrics.com/servers?page=2"},
        }

        pages = list(source.get_servers_paginated(filters={"search": "test"}))
        # max_pages = ceil(50/50) = 1, so only 1 page fetched
        assert len(pages) == 1

    def test_progress_callback_in_sequential(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
        async_runtime_started: None,
    ) -> None:
        """progress_callback is called in sequential fetch (line 634)."""
        source = BattleMetricsServerSource(
            api_client=mock_api_client,
            response_parser=mock_response_parser,
            cache_service=mock_cache_service,
            preferences_controller=mock_preferences_controller,
        )

        mock_api_client.make_request_async.return_value = {
            "data": [{"id": "srv"}],
            "links": {"next": None},
        }

        progress_calls = []

        def progress_cb(n: int) -> None:
            progress_calls.append(n)

        list(
            source.get_servers_paginated(
                filters={"search": "test"}, progress_callback=progress_cb
            )
        )
        assert len(progress_calls) >= 1
        assert progress_calls[0] == 0

    def test_off_origin_next_link_not_followed(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
        async_runtime_started: None,
    ) -> None:
        """A ``links.next`` pointing outside the API origin must be ignored so
        the Bearer API key is never sent to an arbitrary host."""
        source = BattleMetricsServerSource(
            api_client=mock_api_client,
            response_parser=mock_response_parser,
            cache_service=mock_cache_service,
            preferences_controller=mock_preferences_controller,
        )

        mock_api_client.make_request_async.return_value = {
            "data": [{"id": "srv"}],
            "links": {"next": "https://evil.example.com/steal"},
        }

        pages = list(source.get_servers_paginated(filters={"search": "test"}))
        assert len(pages) == 1
        assert mock_api_client.make_request_async.call_count == 1

    def test_sequential_fetch_client_error(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
        async_runtime_started: None,
    ) -> None:
        """aiohttp.ClientError caught in sequential fetch (lines 653-655)."""
        import aiohttp

        source = BattleMetricsServerSource(
            api_client=mock_api_client,
            response_parser=mock_response_parser,
            cache_service=mock_cache_service,
            preferences_controller=mock_preferences_controller,
        )

        mock_api_client.make_request_async.side_effect = aiohttp.ClientError("network")

        with pytest.raises(ServerFetchError, match="network"):
            list(source.get_servers_paginated(filters={"search": "test"}))

    def test_sequential_fetch_key_error(
        self,
        mock_api_client: MagicMock,
        mock_response_parser: MagicMock,
        mock_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
        async_runtime_started: None,
    ) -> None:
        """KeyError caught in sequential fetch (lines 653-655)."""
        source = BattleMetricsServerSource(
            api_client=mock_api_client,
            response_parser=mock_response_parser,
            cache_service=mock_cache_service,
            preferences_controller=mock_preferences_controller,
        )

        # make_request_async returns dict without expected structure -> KeyError
        # when parse_server_data tries to access a missing key
        mock_api_client.make_request_async.side_effect = KeyError("missing_key")

        with pytest.raises(ServerFetchError, match="missing_key"):
            list(source.get_servers_paginated(filters={"search": "test"}))
