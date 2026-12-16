"""
Tests for DayZSALauncherServerSource.
Verifies API interaction, data mapping, and caching logic.
"""

import asyncio
import json
from collections.abc import Callable, Generator
from concurrent.futures import Future
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest

from core.interfaces.infrastructure_interfaces import IPreferencesController
from core.services.servers.dayz_sa_launcher_server_source import (
    DayZSALauncherServerSource,
)
from core.types.server import Server
from core.utils.exceptions import ServerFetchError
from tests.mock_factories import make_service_mock


@pytest.fixture
def mock_cache_service() -> Generator[MagicMock, None, None]:
    """Mock cache service that behaves like ServersCacheService."""
    import shutil
    import tempfile
    from pathlib import Path

    from core.services.cache.servers_cache_service import ServersCacheService

    # Create a temporary directory for testing
    temp_dir = Path(tempfile.mkdtemp())
    mock_service = make_service_mock(ServersCacheService)

    # Store the temp_dir for cleanup
    mock_service._temp_dir = temp_dir

    yield mock_service

    # Cleanup
    if temp_dir.exists():
        shutil.rmtree(temp_dir)


@pytest.fixture
def mock_preferences_controller() -> MagicMock:
    return make_service_mock(IPreferencesController, get=True)  # Enable cache


@pytest.fixture
def mock_async_runtime() -> MagicMock:
    """Mock AsyncRuntime for testing async execution."""
    return make_service_mock(is_running=True)


@pytest.fixture
def dzsa_source(
    mock_cache_service: MagicMock,
    mock_preferences_controller: MagicMock,
    mock_async_runtime: MagicMock,
) -> DayZSALauncherServerSource:
    """Create DayZSALauncherServerSource with mocked dependencies."""
    with patch(
        "core.services.servers.dayz_sa_launcher_server_source.async_runtime",
        mock_async_runtime,
    ):
        source = DayZSALauncherServerSource(
            cache_service=mock_cache_service,
            preferences_controller=mock_preferences_controller,
        )
    return source


class TestDayZSALauncherServerSource:
    def test_initialization(
        self, dzsa_source: DayZSALauncherServerSource, mock_async_runtime: MagicMock
    ) -> None:
        """Test that the source is initialized correctly."""
        assert dzsa_source.cache_service is not None
        assert dzsa_source.preferences_controller is not None
        assert (
            dzsa_source.API_URL
            == "https://dayzsalauncher.com/api/v1/launcher/servers/dayz"
        )
        # Verify indexes are initialized
        assert dzsa_source._server_index == {}
        assert dzsa_source._ip_port_index == {}
        # Verify async runtime is set
        assert dzsa_source._async_runtime is mock_async_runtime

    def test_map_server_data_valid(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test mapping of valid server data from API format to internal format."""
        api_data = {
            "name": "Test Server",
            "endpoint": {"ip": "127.0.0.1", "port": 27016},
            "gamePort": 2302,
            "players": "10",
            "maxPlayers": "60",
            "map": "chernarusplus",
            "country": "US",
            "version": "1.23",
            "time": "12:00",
            "online": True,
            "mods": [{"name": "Mod1", "workshopId": "7654321"}],
        }

        mapped = dzsa_source._map_server_data(api_data)
        assert mapped is not None

        assert mapped["name"] == "Test Server"
        assert mapped["ip"] == "127.0.0.1"
        assert mapped["port"] == 2302
        assert mapped["portQuery"] == 27016
        assert mapped["players"] == 10
        assert mapped["maxPlayers"] == 60
        assert mapped["status"] == "online"
        assert mapped["id"] == "dzsa_127.0.0.1_2302"
        assert len(mapped["mods"]) == 1
        assert mapped["mods"][0] == "7654321"
        assert mapped["details"]["modIds"] == ["7654321"]

    def test_map_server_data_missing_fields(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test mapping robustly handles missing or malformed fields."""
        api_data = {
            "name": "Broken Server",
            # Missing endpoint, gamePort, players, etc.
        }

        mapped = dzsa_source._map_server_data(api_data)
        assert mapped is None

    def test_get_servers_paginated_success(
        self,
        dzsa_source: DayZSALauncherServerSource,
        mock_async_runtime: MagicMock,
    ) -> None:
        """Test successful fetching and caching of servers via async runtime."""
        # Prepare raw API data (as returned by the API)
        raw_api_data = {
            "result": [
                {
                    "name": "Server 1",
                    "endpoint": {"ip": "1.1.1.1", "port": 27016},
                    "gamePort": 2302,
                }
            ]
        }

        # Create a mock coroutine for _fetch_servers_async
        async def mock_fetch_servers_async(
            use_cache: bool,
            progress_callback: Callable[[int], None] | None = None,
        ) -> list[Server]:
            # Map the raw data
            mapped_servers = [
                m
                for m in (
                    dzsa_source._map_server_data(s) for s in raw_api_data["result"]
                )
                if m is not None
            ]
            # Update memory cache and indexes (as real implementation does)
            dzsa_source._memory_cache = mapped_servers
            dzsa_source._rebuild_indexes(mapped_servers)
            if progress_callback:
                progress_callback(100)
            return mapped_servers

        # Mock submit_coroutine to execute the coroutine and return a Future
        def mock_submit_coroutine(coro_or_factory: Any) -> Future[Any]:
            """Execute the coroutine or callable and return a completed Future."""
            future: Future[Any] = Future()
            try:
                if callable(coro_or_factory):
                    coro = coro_or_factory()
                else:
                    coro = coro_or_factory
                # Run the coroutine to get result
                result = asyncio.run(coro)
                future.set_result(result)
            except (
                RuntimeError,
                OSError,
                ValueError,
                TypeError,
                KeyError,
                ConnectionError,
                TimeoutError,
            ) as e:
                future.set_exception(e)
            return future

        mock_async_runtime.submit_coroutine.side_effect = mock_submit_coroutine

        # Patch _fetch_servers_async on the source using patch.object
        with patch.object(
            dzsa_source, "_fetch_servers_async", side_effect=mock_fetch_servers_async
        ):
            # Execute
            iterator = dzsa_source.get_servers_paginated(force_refresh=True)
            servers = next(iterator)

        # Verify
        assert len(servers) == 1
        assert servers[0]["name"] == "Server 1"
        assert servers[0]["id"] == "dzsa_1.1.1.1_2302"

        # Verify submit_coroutine was called
        mock_async_runtime.submit_coroutine.assert_called_once()

        # Verify indexes are updated (by mock_fetch_servers_async side effect)
        assert "dzsa_1.1.1.1_2302" in dzsa_source._server_index
        assert "1.1.1.1:2302" in dzsa_source._ip_port_index

    def test_get_servers_paginated_cache_hit(
        self,
        dzsa_source: DayZSALauncherServerSource,
        mock_cache_service: MagicMock,
    ) -> None:
        """Test that cache is used when available and force_refresh is False."""
        # Setup cache
        cached_data = [
            {
                "id": "cached_1",
                "name": "Cached Server",
                "ip": "1.2.3.4",
                "port": 2302,
                "portQuery": 27016,
                "players": 0,
                "maxPlayers": 60,
                "status": "offline",
                "mods": [],
            }
        ]
        mock_cache_service.get_servers.return_value = cached_data

        # Execute
        iterator = dzsa_source.get_servers_paginated(force_refresh=False)
        servers = next(iterator)

        # Verify
        assert servers == cached_data

        # Verify indexes are updated from cache
        assert "cached_1" in dzsa_source._server_index
        assert "1.2.3.4:2302" in dzsa_source._ip_port_index

    def test_get_servers_paginated_api_error(
        self,
        dzsa_source: DayZSALauncherServerSource,
        mock_async_runtime: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        """Test error handling when async fetch fails and no cache is available."""
        # Configure cache to return empty (no stale cache available)
        mock_cache_service.get_servers.return_value = []

        # Mock submit_coroutine to raise an exception
        mock_future: Future[Any] = Future()
        mock_future.set_exception(RuntimeError("Async API Error"))
        mock_async_runtime.submit_coroutine.return_value = mock_future

        # Execute and assert that ServerFetchError is raised
        with pytest.raises(
            ServerFetchError, match="Failed to fetch servers: Async API Error"
        ):
            list(dzsa_source.get_servers_paginated(force_refresh=True))

    def test_get_server_by_id_indexed(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test fast lookup by ID using index."""
        # Pre-populate index
        server_data = {"id": "test_id", "name": "Test Server"}
        dzsa_source._server_index["test_id"] = Server(server_data)

        # Execute
        result = dzsa_source.get_server_by_id("test_id")

        # Verify
        assert result == server_data

    def test_get_server_by_ip_port_indexed(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test fast lookup by IP:Port using index."""
        # Pre-populate index
        server_data = {"id": "test_id", "ip": "1.2.3.4", "port": 2302}
        dzsa_source._ip_port_index["1.2.3.4:2302"] = Server(server_data)

        # Execute
        result = dzsa_source.get_server_by_ip_port("1.2.3.4", 2302)

        # Verify
        assert result == server_data


class TestMapServerDataEdgeCases:
    """Tests for _map_server_data edge cases."""

    def test_map_server_data_invalid_port_string(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test port validation with non-numeric string."""
        api_data = {
            "name": "Bad Port",
            "endpoint": {"ip": "1.2.3.4", "port": "invalid"},
            "gamePort": "not_a_number",
        }
        mapped = dzsa_source._map_server_data(api_data)
        assert mapped is None

    def test_map_server_data_port_out_of_range(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test port validation with out-of-range values."""
        api_data = {
            "name": "Out of Range",
            "endpoint": {"ip": "1.2.3.4", "port": 70000},
            "gamePort": 0,
        }
        mapped = dzsa_source._map_server_data(api_data)
        assert mapped is None

    def test_map_server_data_negative_port(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test port validation with negative value."""
        api_data = {
            "endpoint": {"ip": "1.2.3.4", "port": -1},
            "gamePort": -5,
        }
        mapped = dzsa_source._map_server_data(api_data)
        assert mapped is None

    def test_map_server_data_non_string_ip(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test IP validation with non-string value."""
        api_data = {
            "endpoint": {"ip": 12345, "port": 27016},
            "gamePort": 2302,
        }
        mapped = dzsa_source._map_server_data(api_data)
        assert mapped is None

    def test_map_server_data_status_field_offline(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test status detection from 'status' field set to 'offline'."""
        api_data = {
            "endpoint": {"ip": "1.2.3.4", "port": 27016},
            "gamePort": 2302,
            "players": "0",
            "maxPlayers": "20",
            "status": "offline",
            "mods": [],
        }
        mapped = dzsa_source._map_server_data(api_data)
        assert mapped is not None
        assert mapped["status"] == "offline"

    def test_map_server_data_status_field_online(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test status detection from 'status' field set to 'online'."""
        api_data = {
            "endpoint": {"ip": "1.2.3.4", "port": 27016},
            "gamePort": 2302,
            "players": "0",
            "status": "online",
        }
        mapped = dzsa_source._map_server_data(api_data)
        assert mapped is not None
        assert mapped["status"] == "online"

    def test_map_server_data_invalid_status_field(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test status detection falls back when 'status' field is invalid."""
        api_data = {
            "endpoint": {"ip": "1.2.3.4", "port": 27016},
            "gamePort": 2302,
            "players": "0",
            "status": "maintenance",
            "mods": [],
        }
        mapped = dzsa_source._map_server_data(api_data)
        assert mapped is not None
        assert mapped["status"] == "offline"  # has mods (empty list, so not has_mods)

    def test_map_server_data_invalid_status_no_mods(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test status detection when no mods and invalid status."""
        api_data = {
            "endpoint": {"ip": "1.2.3.4", "port": 27016},
            "gamePort": 2302,
            "players": "0",
            "status": "unknown_status",
            "mods": [],
        }
        mapped = dzsa_source._map_server_data(api_data)
        assert mapped is not None
        assert mapped["status"] == "offline"

    def test_map_server_data_no_status_no_online_field(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test status detection when neither 'online' nor 'status' fields exist."""
        api_data = {
            "endpoint": {"ip": "1.2.3.4", "port": 27016},
            "gamePort": 2302,
            "players": "0",
            "mods": [],
        }
        mapped = dzsa_source._map_server_data(api_data)
        assert mapped is not None
        assert mapped["status"] in ("offline", "unknown")

    def test_map_server_data_negative_players(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test that negative player count is normalized to 0."""
        api_data = {
            "endpoint": {"ip": "1.2.3.4", "port": 27016},
            "gamePort": 2302,
            "players": -5,
            "maxPlayers": "60",
        }
        mapped = dzsa_source._map_server_data(api_data)
        assert mapped is not None
        assert mapped["players"] == 0

    def test_map_server_data_invalid_max_players(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test that non-numeric maxPlayers is handled."""
        api_data = {
            "endpoint": {"ip": "1.2.3.4", "port": 27016},
            "gamePort": 2302,
            "players": "10",
            "maxPlayers": "NaN",
        }
        mapped = dzsa_source._map_server_data(api_data)
        assert mapped is not None
        assert mapped["maxPlayers"] == 0

    def test_map_server_data_empty_name(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test that empty name defaults to 'Unknown Server'."""
        api_data = {
            "name": "",
            "endpoint": {"ip": "1.2.3.4", "port": 27016},
            "gamePort": 2302,
        }
        mapped = dzsa_source._map_server_data(api_data)
        assert mapped is not None
        assert mapped["name"] == "Unknown Server"

    def test_map_server_data_none_name(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test that None name defaults to 'Unknown Server'."""
        api_data = {
            "name": None,
            "endpoint": {"ip": "1.2.3.4", "port": 27016},
            "gamePort": 2302,
        }
        mapped = dzsa_source._map_server_data(api_data)
        assert mapped is not None
        assert mapped["name"] == "Unknown Server"

    def test_map_server_data_non_string_name(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test that non-string name defaults to 'Unknown Server'."""
        api_data = {
            "name": 12345,
            "endpoint": {"ip": "1.2.3.4", "port": 27016},
            "gamePort": 2302,
        }
        mapped = dzsa_source._map_server_data(api_data)
        assert mapped is not None
        assert mapped["name"] == "Unknown Server"

    def test_map_server_data_non_list_mods(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test that non-list mods are normalized to empty list."""
        api_data = {
            "endpoint": {"ip": "1.2.3.4", "port": 27016},
            "gamePort": 2302,
            "players": "10",
            "mods": "not_a_list",
        }
        mapped = dzsa_source._map_server_data(api_data)
        assert mapped is not None
        assert mapped["mods"] == []
        assert mapped["is_modded"] is False
        assert mapped["mod_status"] == "UNKNOWN"

    def test_map_server_data_with_mod_names(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test that mod names are extracted correctly."""
        api_data = {
            "endpoint": {"ip": "1.2.3.4", "port": 27016},
            "gamePort": 2302,
            "players": "5",
            "mods": [
                {"name": "Mod One", "workshopId": "111"},
                {"name": "Mod Two", "workshopId": "222"},
                {"name": "No ID Mod"},
            ],
        }
        mapped = dzsa_source._map_server_data(api_data)
        assert mapped is not None
        assert mapped["mods"] == ["111", "222"]
        assert mapped["mod_names"] == ["Mod One", "Mod Two", "No ID Mod"]
        assert mapped["is_modded"] is True
        assert mapped["details"]["modIds"] == ["111", "222"]

    def test_map_server_data_with_int_workshop_id(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test that integer workshopId is converted to string."""
        api_data = {
            "endpoint": {"ip": "1.2.3.4", "port": 27016},
            "gamePort": 2302,
            "players": "5",
            "mods": [{"name": "Mod", "workshopId": 7654321}],
        }
        mapped = dzsa_source._map_server_data(api_data)
        assert mapped is not None
        assert mapped["mods"] == ["7654321"]


class TestGetCacheTtl:
    """Tests for _get_cache_ttl method."""

    def test_uses_default_ttl(self, dzsa_source: DayZSALauncherServerSource) -> None:
        from core.config.default_config import DefaultConfig

        dzsa_source.preferences_controller.get.return_value = (  # type: ignore[attr-defined]
            DefaultConfig.SERVER_CACHE_TTL
        )
        assert dzsa_source._get_cache_ttl() == DefaultConfig.SERVER_CACHE_TTL

    def test_uses_custom_ttl(self, dzsa_source: DayZSALauncherServerSource) -> None:
        dzsa_source.preferences_controller.get.return_value = 999  # type: ignore[attr-defined]
        assert dzsa_source._get_cache_ttl() == 999


class TestMemoryCacheFallback:
    """Tests for get_servers_paginated memory cache paths."""

    def test_memory_cache_hit_with_progress_callback(
        self,
        dzsa_source: DayZSALauncherServerSource,
        mock_async_runtime: MagicMock,
    ) -> None:
        """Test that memory cache is returned first with progress callback."""
        cached_servers = [{"id": "mem_1", "name": "Mem Server"}]
        dzsa_source._memory_cache = [Server(sv) for sv in cached_servers]

        progress_values: list[int] = []

        def progress_cb(val: int) -> None:
            progress_values.append(val)

        iterator = dzsa_source.get_servers_paginated(progress_callback=progress_cb)
        servers = next(iterator)

        assert servers == cached_servers
        assert progress_values == [100]

    def test_servers_cache_read_error_falls_back(
        self,
        dzsa_source: DayZSALauncherServerSource,
        mock_cache_service: MagicMock,
        mock_async_runtime: MagicMock,
    ) -> None:
        """Test fallback to default key when primary cache read fails."""
        fallback_data = [{"id": "fallback_1"}]
        mock_cache_service.get_servers.side_effect = [
            RuntimeError("Cache error"),  # primary fails
            fallback_data,  # fallback succeeds
        ]

        iterator = dzsa_source.get_servers_paginated(force_refresh=False)
        servers = next(iterator)

        assert servers == fallback_data
        assert "fallback_1" in dzsa_source._server_index

    def test_servers_cache_read_error_no_fallback(
        self,
        dzsa_source: DayZSALauncherServerSource,
        mock_cache_service: MagicMock,
        mock_async_runtime: MagicMock,
    ) -> None:
        """Test that cache fallback handles both primary and fallback failing."""
        mock_cache_service.get_servers.side_effect = [
            RuntimeError("Cache error"),
            [],
        ]

        iterator = dzsa_source.get_servers_paginated(force_refresh=False)
        next(iterator)

        # Falls through to API call
        assert mock_async_runtime.submit_coroutine.called


class TestCircuitBreaker:
    """Tests for circuit breaker behavior in get_servers_paginated."""

    def test_circuit_breaker_open_raises_error(
        self,
        dzsa_source: DayZSALauncherServerSource,
        mock_async_runtime: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        """Test that open circuit breaker raises ServerFetchError."""
        # Force circuit breaker to be open
        dzsa_source._circuit_breaker.record_failure()
        dzsa_source._circuit_breaker.record_failure()
        dzsa_source._circuit_breaker.record_failure()
        dzsa_source._circuit_breaker.record_failure()
        dzsa_source._circuit_breaker.record_failure()

        mock_cache_service.get_servers.return_value = []

        with pytest.raises(ServerFetchError, match="API temporarily unavailable"):
            list(dzsa_source.get_servers_paginated(force_refresh=True))

    def test_circuit_breaker_open_with_cache_fallback(
        self,
        dzsa_source: DayZSALauncherServerSource,
        mock_async_runtime: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        """Test circuit breaker fallback to expired cache."""
        # Open the circuit breaker
        for _ in range(5):
            dzsa_source._circuit_breaker.record_failure()

        cached_data = [{"id": "cached", "name": "Cached"}]
        mock_cache_service.get_servers.return_value = cached_data

        iterator = dzsa_source.get_servers_paginated(force_refresh=True)
        servers = next(iterator)

        assert servers == cached_data

    def test_circuit_breaker_fallback_cache_error_logs(
        self,
        dzsa_source: DayZSALauncherServerSource,
        mock_async_runtime: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        """Test circuit breaker fallback cache error is logged."""
        for _ in range(5):
            dzsa_source._circuit_breaker.record_failure()

        mock_cache_service.get_servers.side_effect = RuntimeError("Cache fail")

        with pytest.raises(ServerFetchError):
            list(dzsa_source.get_servers_paginated(force_refresh=True))


class TestFetchServersAsync:
    """Tests for _fetch_servers_async method."""

    @staticmethod
    def _make_mock_response(
        status: int = 200,
        json_data: Any = None,
        json_side_effect: Any = None,
    ) -> MagicMock:
        """Create a mock aiohttp response for async context manager."""
        mock_response = MagicMock()
        mock_response.status = status
        if json_side_effect is not None:
            mock_response.json = AsyncMock(side_effect=json_side_effect)
        else:
            mock_response.json = AsyncMock(return_value=json_data)
        return mock_response

    @staticmethod
    def _make_mock_session(mock_response: MagicMock) -> MagicMock:
        """Create a mock aiohttp session that returns the given response."""
        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.get.return_value.__aenter__.return_value = mock_response
        mock_session.get.return_value.__aexit__.return_value = None
        return mock_session

    @pytest.mark.asyncio
    async def test_fetch_servers_async_success_with_cache(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test successful async fetch with caching."""
        raw_data = {
            "result": [
                {
                    "name": "Test",
                    "endpoint": {"ip": "1.1.1.1", "port": 27016},
                    "gamePort": 2302,
                }
            ]
        }

        mock_response = self._make_mock_response(status=200, json_data=raw_data)
        mock_session = self._make_mock_session(mock_response)

        with (
            patch.object(dzsa_source, "_get_session", return_value=mock_session),
            patch.object(dzsa_source._circuit_breaker, "record_success"),
        ):
            result = await dzsa_source._fetch_servers_async(use_cache=True)

        assert len(result) == 1
        assert result[0]["name"] == "Test"
        cast(Any, dzsa_source.servers_cache).set_servers.assert_called_once()

    @pytest.mark.asyncio
    async def test_fetch_servers_async_skips_malformed_entries(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Malformed entries are skipped instead of failing the whole fetch."""
        raw_data = {
            "result": [
                "not-a-dict",
                {
                    "name": "Bad Players",
                    "endpoint": {"ip": "2.2.2.2", "port": 27016},
                    "gamePort": 2302,
                    "players": "not-a-number",
                },
                {
                    "name": "Good Server",
                    "endpoint": {"ip": "1.1.1.1", "port": 27016},
                    "gamePort": 2302,
                },
            ]
        }

        mock_response = self._make_mock_response(status=200, json_data=raw_data)
        mock_session = self._make_mock_session(mock_response)

        with (
            patch.object(dzsa_source, "_get_session", return_value=mock_session),
            patch.object(dzsa_source._circuit_breaker, "record_success"),
        ):
            result = await dzsa_source._fetch_servers_async(use_cache=False)

        # The non-dict entry is skipped; the dict entry with a malformed
        # "players" value is mapped with players=0 rather than raising.
        names = [s["name"] for s in result]
        assert "Good Server" in names
        assert "Bad Players" in names
        bad = next(s for s in result if s["name"] == "Bad Players")
        assert bad["players"] == 0

    @pytest.mark.asyncio
    async def test_fetch_servers_async_http_error(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test HTTP error raises ServerFetchError."""
        mock_response = self._make_mock_response(status=500)
        mock_response.request_info = MagicMock()
        mock_response.history = []
        mock_session = self._make_mock_session(mock_response)

        with (
            patch.object(dzsa_source, "_get_session", return_value=mock_session),
            pytest.raises(ServerFetchError, match="HTTP error"),
        ):
            await dzsa_source._fetch_servers_async(use_cache=True)

    @pytest.mark.asyncio
    async def test_fetch_servers_async_empty_result(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test that empty API result returns empty list."""
        raw_data: dict[str, Any] = {"result": []}

        mock_response = self._make_mock_response(status=200, json_data=raw_data)
        mock_session = self._make_mock_session(mock_response)

        with (
            patch.object(dzsa_source, "_get_session", return_value=mock_session),
            patch.object(dzsa_source._circuit_breaker, "record_success"),
        ):
            result = await dzsa_source._fetch_servers_async(use_cache=True)

        assert result == []

    @pytest.mark.asyncio
    async def test_fetch_servers_async_missing_result_field(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test that missing 'result' field returns empty list."""
        raw_data = {"other": "data"}

        mock_response = self._make_mock_response(status=200, json_data=raw_data)
        mock_session = self._make_mock_session(mock_response)

        with (
            patch.object(dzsa_source, "_get_session", return_value=mock_session),
            patch.object(dzsa_source._circuit_breaker, "record_success"),
        ):
            result = await dzsa_source._fetch_servers_async(use_cache=True)

        assert result == []

    @pytest.mark.asyncio
    async def test_fetch_servers_async_json_error(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test JSON decode error raises ServerFetchError."""
        mock_response = self._make_mock_response(
            status=200,
            json_side_effect=json.JSONDecodeError("bad", "doc", 0),
        )
        mock_session = self._make_mock_session(mock_response)

        with (
            patch.object(dzsa_source, "_get_session", return_value=mock_session),
            pytest.raises(ServerFetchError, match="Invalid API response"),
        ):
            await dzsa_source._fetch_servers_async(use_cache=True)

    @pytest.mark.asyncio
    async def test_fetch_servers_async_timeout_error(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test timeout raises ServerFetchError."""
        mock_response = self._make_mock_response(
            status=200, json_side_effect=TimeoutError("timeout")
        )
        mock_session = self._make_mock_session(mock_response)

        with (
            patch.object(dzsa_source, "_get_session", return_value=mock_session),
            pytest.raises(ServerFetchError, match="Timeout"),
        ):
            await dzsa_source._fetch_servers_async(use_cache=True)

    @pytest.mark.asyncio
    async def test_fetch_servers_async_client_error(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test aiohttp client error raises ServerFetchError."""
        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.get = MagicMock(
            side_effect=aiohttp.ClientError("Connection refused")
        )

        with (
            patch.object(dzsa_source, "_get_session", return_value=mock_session),
            pytest.raises(ServerFetchError, match="HTTP error"),
        ):
            await dzsa_source._fetch_servers_async(use_cache=True)

    @pytest.mark.asyncio
    async def test_fetch_servers_async_cache_write_error(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test cache write fallback to fallback key."""
        raw_data = {
            "result": [
                {
                    "name": "Test",
                    "endpoint": {"ip": "1.1.1.1", "port": 27016},
                    "gamePort": 2302,
                }
            ]
        }

        mock_response = self._make_mock_response(status=200, json_data=raw_data)
        mock_session = self._make_mock_session(mock_response)

        cast(Any, dzsa_source.servers_cache).set_servers.side_effect = [
            OSError("Cache write failed"),
            None,
        ]

        with (
            patch.object(dzsa_source, "_get_session", return_value=mock_session),
            patch.object(dzsa_source._circuit_breaker, "record_success"),
        ):
            result = await dzsa_source._fetch_servers_async(use_cache=True)

        assert len(result) == 1
        assert cast(Any, dzsa_source.servers_cache).set_servers.call_count >= 2


class TestGetServerByIdEdgeCases:
    """Tests for get_server_by_id with IP:port format and fallback."""

    def test_get_server_by_id_ip_port_format(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test get_server_by_id with IP:port format delegates to get_server_by_ip_port."""
        server_data = {"id": "dzsa_1.2.3.4_2302"}
        dzsa_source._ip_port_index["1.2.3.4:2302"] = Server(server_data)

        result = dzsa_source.get_server_by_id("1.2.3.4:2302")
        assert result == server_data

    def test_get_server_by_id_ip_port_invalid_port(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test get_server_by_id with invalid port falls through to index lookup."""
        dzsa_source._server_index["1.2.3.4:abc"] = Server({"id": "test"})

        result = dzsa_source.get_server_by_id("1.2.3.4:abc")
        assert result == {"id": "test"}

    def test_get_server_by_id_ipv6(
        self, dzsa_source: DayZSALauncherServerSource
    ) -> None:
        """Test get_server_by_id parses the port after the last colon for IPv6."""
        server_data = {"id": "dzsa_::1_2302"}
        dzsa_source._ip_port_index["::1:2302"] = Server(server_data)

        result = dzsa_source.get_server_by_id("::1:2302")
        assert result == server_data

    def test_get_server_by_id_not_indexed_fetches_servers(
        self,
        dzsa_source: DayZSALauncherServerSource,
        mock_async_runtime: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        """Test that non-indexed lookup fetches servers if index is empty."""
        mock_cache_service.get_servers.return_value = []
        mock_future: Future[Any] = Future()
        mock_future.set_result([])
        mock_async_runtime.submit_coroutine.return_value = mock_future

        result = dzsa_source.get_server_by_id("nonexistent_id")
        assert result is None

    def test_get_server_by_ip_port_not_indexed_fetches(
        self,
        dzsa_source: DayZSALauncherServerSource,
        mock_async_runtime: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        """Test that non-indexed IP:port lookup fetches servers if index is empty."""
        mock_cache_service.get_servers.return_value = []
        mock_future: Future[Any] = Future()
        mock_future.set_result([])
        mock_async_runtime.submit_coroutine.return_value = mock_future

        result = dzsa_source.get_server_by_ip_port("9.9.9.9", 9999)
        assert result is None


class TestInitializationEdgeCases:
    """Tests for DayZSALauncherServerSource initialization edge cases."""

    def test_init_with_non_servers_cache_service(self) -> None:
        """Test that ServersCacheService is created when cache_service lacks required methods."""
        mock_prefs = MagicMock()

        with (
            patch(
                "core.services.servers.dayz_sa_launcher_server_source.AppConfig"
            ) as mock_app_config,
            patch(
                "core.services.servers.dayz_sa_launcher_server_source.ServersCacheService"
            ) as mock_cache_class,
            patch("core.services.servers.dayz_sa_launcher_server_source.async_runtime"),
        ):
            mock_app_config.get_user_cache_dir.return_value = "/tmp/test_cache"
            mock_cache_service = MagicMock()
            # Remove get_servers/set_servers to trigger fallback
            del mock_cache_service.get_servers
            del mock_cache_service.set_servers

            source = DayZSALauncherServerSource(
                cache_service=mock_cache_service,
                preferences_controller=mock_prefs,
            )

            mock_cache_class.assert_called_once_with("/tmp/test_cache")
            assert source.servers_cache is mock_cache_class.return_value

    def test_init_with_timeout_override(
        self,
    ) -> None:
        """Test that custom timeout is used."""
        mock_cache = MagicMock(spec=["get_servers", "set_servers"])
        mock_cache.get_servers.return_value = None
        mock_cache.set_servers.return_value = None
        mock_prefs = MagicMock()
        mock_prefs.get.return_value = True

        with patch(
            "core.services.servers.dayz_sa_launcher_server_source.async_runtime"
        ):
            source = DayZSALauncherServerSource(
                cache_service=mock_cache,
                preferences_controller=mock_prefs,
                timeout=120,
            )
            assert source._timeout == 120

    def test_shutdown_closes_session(self) -> None:
        """Test that shutdown closes the aiohttp session."""
        import asyncio

        mock_cache = MagicMock()
        mock_prefs = MagicMock()

        with patch(
            "core.services.servers.dayz_sa_launcher_server_source.async_runtime"
        ):
            source = DayZSALauncherServerSource(
                cache_service=mock_cache,
                preferences_controller=mock_prefs,
            )

        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.close = AsyncMock()
        source._session = mock_session

        asyncio.run(source.shutdown())

        mock_session.close.assert_called_once()
        assert source._session is None

    def test_shutdown_no_session_noop(self) -> None:
        """Test that shutdown with no session is a no-op."""
        mock_cache = MagicMock()
        mock_prefs = MagicMock()

        with patch(
            "core.services.servers.dayz_sa_launcher_server_source.async_runtime"
        ):
            source = DayZSALauncherServerSource(
                cache_service=mock_cache,
                preferences_controller=mock_prefs,
            )

        # No session set (None)
        asyncio.run(source.shutdown())  # Should not raise

    def test_close_session_already_closed(self) -> None:
        """Test _close_session when session is already closed."""
        mock_cache = MagicMock()
        mock_prefs = MagicMock()

        with patch(
            "core.services.servers.dayz_sa_launcher_server_source.async_runtime"
        ):
            source = DayZSALauncherServerSource(
                cache_service=mock_cache,
                preferences_controller=mock_prefs,
            )

        mock_session = MagicMock()
        mock_session.closed = True
        source._session = mock_session

        asyncio.run(source._close_session())

        mock_session.close.assert_not_called()

    def test_get_session_creates_new_session(self) -> None:
        """Test _get_session creates a new session when none exists."""
        mock_cache = MagicMock()
        mock_prefs = MagicMock()

        with patch(
            "core.services.servers.dayz_sa_launcher_server_source.async_runtime"
        ):
            source = DayZSALauncherServerSource(
                cache_service=mock_cache,
                preferences_controller=mock_prefs,
            )

        with (
            patch(
                "core.services.servers.dayz_sa_launcher_server_source.aiohttp.ClientSession"
            ) as mock_session_class,
            patch(
                "core.services.servers.dayz_sa_launcher_server_source.aiohttp.TCPConnector"
            ),
        ):
            source._session = None
            session = source._get_session()

            mock_session_class.assert_called_once()
            assert session is mock_session_class.return_value

    def test_get_session_returns_existing_session(self) -> None:
        """Test _get_session returns existing session if not closed."""
        mock_cache = MagicMock()
        mock_prefs = MagicMock()

        with patch(
            "core.services.servers.dayz_sa_launcher_server_source.async_runtime"
        ):
            source = DayZSALauncherServerSource(
                cache_service=mock_cache,
                preferences_controller=mock_prefs,
            )

        mock_session = MagicMock()
        mock_session.closed = False
        source._session = mock_session

        assert source._get_session() is mock_session

    def test_get_session_recreates_after_closed(self) -> None:
        """Test _get_session creates new session when previous was closed."""
        mock_cache = MagicMock()
        mock_prefs = MagicMock()

        with patch(
            "core.services.servers.dayz_sa_launcher_server_source.async_runtime"
        ):
            source = DayZSALauncherServerSource(
                cache_service=mock_cache,
                preferences_controller=mock_prefs,
            )

        old_session = MagicMock()
        old_session.closed = True
        source._session = old_session

        with (
            patch(
                "core.services.servers.dayz_sa_launcher_server_source.aiohttp.ClientSession"
            ) as mock_session_class,
            patch(
                "core.services.servers.dayz_sa_launcher_server_source.aiohttp.TCPConnector"
            ),
        ):
            session = source._get_session()
            mock_session_class.assert_called_once()
            assert session is mock_session_class.return_value
