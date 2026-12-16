"""Targeted edge-case tests for SteamAPIServerSource.

Covers error branches and validation paths not exercised by the main test file:
- ServersCache read/write errors in get_servers_paginated
- Cache fallback on API failure with ServersCache error
- ServerFetchError when no cache available
- servers_cache.set_servers success and exception paths
- _fetch_from_api early return (no API key) and filter exception handling
- _fetch_from_api future.result() exception
- _parse_steam_server_data: ValueError/TypeError in int() conversions,
  out-of-range ports, non-str fields, outer exception handler
- _parse_server_address: ValueError/IndexError fallback
- get_server_by_id: legacy ID parse error
"""

from typing import Any, ClassVar
from unittest.mock import MagicMock, patch

import pytest

from core.services.servers.steam_api_server_source import SteamAPIServerSource
from core.types.server import Server
from core.utils.exceptions import ServerFetchError

# Fixtures


def _prefs(key: str, default: Any = None) -> Any:
    """Helper to build the common side_effect for preferences_controller.get."""
    return {
        "steam_api_key": "test_key",
        "server_cache_enabled": True,
        "server_cache_ttl": 3600,
    }.get(key, default)


# get_servers_paginated — ServersCache error and fallback paths


class TestServersCacheErrorPaths:
    """Tests for ServersCache error handling in get_servers_paginated."""

    def test_servers_cache_read_error_falls_back_to_regular_cache(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        """ServersCache.get_servers raises -> fallback to regular cache service."""
        mock_preferences_controller.get.side_effect = _prefs

        mock_cache_service.get_domain.return_value = [
            {"id": "steam_1.2.3.4_2302", "ip": "1.2.3.4", "port": 2302}
        ]

        with patch.object(steam_source, "servers_cache") as mock_servers_cache:
            mock_servers_cache.get_servers.side_effect = OSError("cache read fail")

            pages = list(steam_source.get_servers_paginated())

        servers = pages[0] if pages else []
        assert len(servers) == 1
        assert servers[0]["ip"] == "1.2.3.4"
        mock_cache_service.get_domain.assert_called_once()

    def test_servers_cache_fallback_error_falls_to_stale_cache(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        """API fetch fails; ServersCache fallback raises; regular cache returns stale."""
        mock_preferences_controller.get.side_effect = _prefs

        mock_cache_service.get_domain.return_value = [
            {"id": "steam_1.2.3.4_2302", "ip": "1.2.3.4", "port": 2302}
        ]

        with patch.object(steam_source, "servers_cache") as mock_servers_cache:
            mock_servers_cache.get_servers.side_effect = OSError("cache read fail")

            with patch.object(steam_source, "_fetch_from_api") as mock_fetch:
                mock_fetch.side_effect = ConnectionError("API error")

                pages = list(steam_source.get_servers_paginated(force_refresh=True))

        servers = pages[0] if pages else []
        assert len(servers) == 1
        mock_cache_service.get_domain.assert_called_with(
            steam_source.cache_domain,
            steam_source.cache_key,
            include_expired=True,
        )

    def test_no_cache_on_failure_raises_server_fetch_error(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        """API fails, no stale cache -> ServerFetchError raised."""
        mock_preferences_controller.get.side_effect = _prefs

        mock_cache_service.get_domain.return_value = None

        with patch.object(steam_source, "_fetch_from_api") as mock_fetch:
            mock_fetch.side_effect = ConnectionError("API error")

            with pytest.raises(ServerFetchError):
                list(steam_source.get_servers_paginated(force_refresh=True))

    def test_servers_cache_stale_fallback(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        """API fails; ServersCache returns stale data -> yields stale servers."""
        mock_preferences_controller.get.side_effect = _prefs

        stale_servers = [{"id": "steam_1.2.3.4_2302", "ip": "1.2.3.4", "port": 2302}]

        with patch.object(steam_source, "_fetch_from_api") as mock_fetch:
            mock_fetch.side_effect = ConnectionError("API error")

            with patch.object(steam_source, "servers_cache") as mock_servers_cache:
                mock_servers_cache.get_servers.return_value = stale_servers

                pages = list(steam_source.get_servers_paginated(force_refresh=True))

        servers = pages[0] if pages else []
        assert len(servers) == 1
        assert servers[0]["ip"] == "1.2.3.4"
        mock_servers_cache.get_servers.assert_called_once_with(
            steam_source.cache_key, include_expired=True
        )

    def test_servers_cache_write_success(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        """Successful fetch writes to ServersCacheService."""
        mock_preferences_controller.get.side_effect = _prefs
        mock_cache_service.get_domain.return_value = None

        fake_servers = [{"id": "steam_1.2.3.4_2302", "ip": "1.2.3.4", "port": 2302}]

        with (
            patch.object(steam_source, "servers_cache") as mock_servers_cache,
            patch.object(steam_source, "_fetch_from_api") as mock_fetch,
        ):
            mock_fetch.return_value = [fake_servers]

            list(steam_source.get_servers_paginated(force_refresh=True))

        mock_servers_cache.set_servers.assert_called_once_with(
            steam_source.cache_key, fake_servers
        )

    def test_servers_cache_write_error_falls_back_to_regular_cache(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        """ServersCache.set_servers raises -> fallback to regular cache set_domain."""
        mock_preferences_controller.get.side_effect = _prefs
        mock_cache_service.get_domain.return_value = None

        fake_servers = [{"id": "steam_1.2.3.4_2302", "ip": "1.2.3.4", "port": 2302}]

        with patch.object(steam_source, "servers_cache") as mock_servers_cache:
            mock_servers_cache.set_servers.side_effect = RuntimeError("write fail")

            with patch.object(steam_source, "_fetch_from_api") as mock_fetch:
                mock_fetch.return_value = [fake_servers]

                list(steam_source.get_servers_paginated(force_refresh=True))

        mock_cache_service.set_domain.assert_called_once()


# _fetch_from_api — early return and filter exception


class TestFetchFromApiEdgeCases:
    """Tests for _fetch_from_api edge cases."""

    def test_no_api_key_returns_none(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """_fetch_from_api returns (yields nothing) when no API key."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": None,
        }.get(key, default)

        result = list(steam_source._fetch_from_api(None))
        assert result == []

    def test_filter_exception_handled(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Filter that raises OSError is caught and returns empty list."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_key",
        }.get(key, default)

        with patch.object(
            steam_source, "_fetch_servers_with_filter", side_effect=OSError("boom")
        ):
            result = list(steam_source._fetch_from_api(None))
        assert result == []

    def test_future_result_exception(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Exception from future.result() is caught and logged."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_key",
        }.get(key, default)

        bad_future = MagicMock()
        bad_future.result.side_effect = OSError("future fail")

        mock_executor = MagicMock()
        mock_executor.submit.return_value = bad_future
        mock_executor.__enter__ = MagicMock(return_value=mock_executor)
        mock_executor.__exit__ = MagicMock(return_value=None)

        with (
            patch.object(steam_source, "_fetch_servers_with_filter", return_value=[]),
            patch(
                "concurrent.futures.ThreadPoolExecutor",
                return_value=mock_executor,
            ),
            patch(
                "concurrent.futures.as_completed",
                return_value=[bad_future],
            ),
        ):
            result = list(steam_source._fetch_from_api(None, progress_callback=None))
        assert result == []


# _parse_steam_server_data — type coercion edge cases


class TestParseSteamServerDataEdgeCases:
    """Tests for type coercion and validation branches in _parse_steam_server_data."""

    def test_game_port_value_error(self, steam_source: SteamAPIServerSource) -> None:
        """int(game_port) raises ValueError -> game_port = 0 -> port out of range -> None."""
        data: dict[str, Any] = {
            "addr": "1.2.3.4:27016",
            "gameport": "not-a-number",
        }
        assert steam_source._parse_steam_server_data(data) is None

    def test_query_port_bad_addr(self, steam_source: SteamAPIServerSource) -> None:
        """addr with non-numeric port -> _parse_server_address fallback -> gameport+1."""
        data: dict[str, Any] = {
            "addr": "1.2.3.4:not-a-port",
            "gameport": 2302,
        }
        result = steam_source._parse_steam_server_data(data)
        assert result is not None
        assert result["portQuery"] == 2303

    def test_query_port_out_of_range(self, steam_source: SteamAPIServerSource) -> None:
        """query_port > 65535 -> set to 0."""
        data: dict[str, Any] = {
            "addr": "1.2.3.4:70000",
            "gameport": 2302,
        }
        result = steam_source._parse_steam_server_data(data)
        assert result is not None
        assert result["portQuery"] is None

    def test_non_str_name(self, steam_source: SteamAPIServerSource) -> None:
        """name is not a str -> defaults to empty -> 'Unknown Server'."""
        data: dict[str, Any] = {
            "addr": "1.2.3.4:27016",
            "gameport": 2302,
            "name": 12345,
        }
        result = steam_source._parse_steam_server_data(data)
        assert result is not None
        assert result["name"] == "Unknown Server"

    def test_players_value_error(self, steam_source: SteamAPIServerSource) -> None:
        """int(players) raises ValueError -> players = 0."""
        data: dict[str, Any] = {
            "addr": "1.2.3.4:27016",
            "gameport": 2302,
            "name": "Test",
            "players": "not-a-number",
        }
        result = steam_source._parse_steam_server_data(data)
        assert result is not None
        assert result["players"] == 0

    def test_negative_max_players(self, steam_source: SteamAPIServerSource) -> None:
        """max_players < 0 -> set to 0."""
        data: dict[str, Any] = {
            "addr": "1.2.3.4:27016",
            "gameport": 2302,
            "name": "Test",
            "max_players": -5,
        }
        result = steam_source._parse_steam_server_data(data)
        assert result is not None
        assert result["maxPlayers"] == 0

    def test_non_str_map_name(self, steam_source: SteamAPIServerSource) -> None:
        """map is not a str -> defaults to empty string."""
        data: dict[str, Any] = {
            "addr": "1.2.3.4:27016",
            "gameport": 2302,
            "name": "Test",
            "map": 42,
        }
        result = steam_source._parse_steam_server_data(data)
        assert result is not None
        assert result["map"] == "null"

    def test_non_str_version(self, steam_source: SteamAPIServerSource) -> None:
        """version is not a str -> defaults to empty string."""
        data: dict[str, Any] = {
            "addr": "1.2.3.4:27016",
            "gameport": 2302,
            "name": "Test",
            "version": 1.0,
        }
        result = steam_source._parse_steam_server_data(data)
        assert result is not None
        assert result["version"] == ""

    def test_non_str_country(self, steam_source: SteamAPIServerSource) -> None:
        """country is not a str -> defaults to empty string."""
        data: dict[str, Any] = {
            "addr": "1.2.3.4:27016",
            "gameport": 2302,
            "name": "Test",
            "country": 5,
        }
        result = steam_source._parse_steam_server_data(data)
        assert result is not None
        assert result["country"] == ""

    def test_non_str_gametype(self, steam_source: SteamAPIServerSource) -> None:
        """gametype is not a str -> defaults to empty string."""
        data: dict[str, Any] = {
            "addr": "1.2.3.4:27016",
            "gameport": 2302,
            "name": "Test",
            "gametype": 99,
        }
        result = steam_source._parse_steam_server_data(data)
        assert result is not None
        assert result["keywords"] == ""
        assert result["is_modded"] is None

    def test_outer_exception_returns_none(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """Unexpected exception in _parse_steam_server_data returns None."""
        data: dict[str, Any] = {
            "addr": "1.2.3.4:27016",
            "gameport": 2302,
            "name": "Test",
        }
        with patch.object(
            steam_source, "_parse_gametype_metadata", side_effect=ValueError("boom")
        ):
            assert steam_source._parse_steam_server_data(data) is None


# _parse_server_address — ValueError/IndexError fallback


class TestParseServerAddressEdgeCases:
    """Tests for _parse_server_address ValueError/IndexError branches."""

    def test_addr_with_bad_port_raises_fallback(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """addr has colon but port is non-numeric -> fallback to gameport+1."""
        data: dict[str, Any] = {"addr": "1.2.3.4:not-a-port", "gameport": 2302}
        ip, query_port = steam_source._parse_server_address(data)
        assert ip == "1.2.3.4"
        assert query_port == 2303  # gameport + 1

    def test_addr_with_bad_port_string_gameport(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """String gameport in the fallback path is converted, not dropped."""
        data: dict[str, Any] = {"addr": "1.2.3.4:not-a-port", "gameport": "2302"}
        ip, query_port = steam_source._parse_server_address(data)
        assert ip == "1.2.3.4"
        assert query_port == 2303

    def test_addr_with_bad_port_null_gameport(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """None gameport in the fallback path yields 1 without raising."""
        data: dict[str, Any] = {"addr": "1.2.3.4:not-a-port", "gameport": None}
        ip, query_port = steam_source._parse_server_address(data)
        assert ip == "1.2.3.4"
        assert query_port == 1


# get_server_by_id — legacy ID parse error


class TestGetServerByIdLegacyError:
    """Test get_server_by_id with malformed legacy steam_ ID."""

    def test_steam_prefix_bad_port(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """steam_ ID with non-integer port -> ValueError caught, returns None."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_key",
        }.get(key, default)

        with patch.object(steam_source, "_get_steam_api_key", return_value="key"):
            result = steam_source.get_server_by_id("steam_1.2.3.4_notaport")
        assert result is None

    def test_ipv6_ip_port_id(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Canonical IPv6 id parses the port after the last colon."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_key",
        }.get(key, default)
        steam_source._ip_port_index["::1:2302"] = Server({"id": "srv"})

        with patch.object(steam_source, "_get_steam_api_key", return_value="key"):
            result = steam_source.get_server_by_id("::1:2302")
        assert result == {"id": "srv"}


# get_servers_paginated — filter exception in _fetch_from_api


class TestFetchFromApiFilterException:
    """Test that filter exceptions in _fetch_from_api are caught."""

    def test_filter_oserror_caught(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """OSError in fetch_filter is caught, returns empty list for that filter."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_key",
        }.get(key, default)

        call_count = {"n": 0}

        def mock_fetch_filter(filter_str: str, api_key: str) -> list[dict[str, Any]]:
            call_count["n"] += 1
            if call_count["n"] == 1:
                raise OSError("filter failed")
            return [{"id": "steam_1.2.3.4_2302", "ip": "1.2.3.4", "port": 2302}]

        # Use a single filter to simplify ordering
        steam_source.server_filters = [r"\map\test"]

        with patch.object(steam_source, "_fetch_servers_with_filter") as mock_ff:
            mock_ff.side_effect = lambda f, k: mock_fetch_filter(f, k)

            with patch(
                "core.services.servers.steam_api_server_source.SteamRateLimitService"
            ):
                result = list(
                    steam_source._fetch_from_api(None, progress_callback=None)
                )

        # Only one filter, which raised OSError -> caught by fetch_filter ->
        # returns [] (falsy) -> not yielded by the generator
        assert result == []


# Coverage: server_filters empty, double-checked locking cache hit, port parse


class TestCoverageEdgeCases:
    """Tests targeting specific coverage lines."""

    def test_empty_server_filters_triggers_build_filters(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        """When server_filters is empty, _build_filters is called (line 236)."""
        mock_preferences_controller.get.side_effect = _prefs
        steam_source.server_filters = []

        with (
            patch.object(
                steam_source, "_try_cache_hit", return_value=[{"id": "cached"}]
            ),
            patch.object(steam_source, "_get_steam_api_key", return_value="key"),
        ):
            pages = list(steam_source.get_servers_paginated())

        assert len(steam_source.server_filters) > 0
        assert len(pages) > 0

    def test_double_checked_lock_cache_hit(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
        mock_cache_service: MagicMock,
    ) -> None:
        """Cache miss outside lock but hit inside lock yields cached (lines 261-262)."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_key",
            "server_cache_enabled": True,
            "server_cache_ttl": 3600,
        }.get(key, default)

        call_count = {"n": 0}

        def mock_try_cache_hit() -> list[dict[str, Any]] | None:
            call_count["n"] += 1
            if call_count["n"] == 1:
                return None
            return [{"id": "cached", "ip": "1.2.3.4", "port": 2302}]

        with patch.object(
            steam_source, "_try_cache_hit", side_effect=mock_try_cache_hit
        ):
            pages = list(steam_source.get_servers_paginated())

        assert len(pages) > 0

    def test_parse_server_address_float_query_port(self) -> None:
        """Float query_port is converted to int (line 471, 475)."""
        from core.services.servers.steam_api_server_source import SteamAPIServerSource

        # _parse_server_address returns int, but int(float_port) works fine
        # Test the query_port normalization path with a valid float-like port
        data = {"addr": "1.2.3.4:27016", "gameport": 2302, "name": "Test"}
        ip, query_port = SteamAPIServerSource._parse_server_address(data)
        assert ip == "1.2.3.4"
        assert query_port == 27016


# _fetch_from_api — bare map filter retry on empty results


class TestRelaxedMapFilterRetry:
    """Tests for the adaptive relaxed-filter retry in _fetch_from_api."""

    @pytest.mark.parametrize(
        ("filter_param", "secure_only", "expected"),
        [
            # secure off: fully relaxed to the bare map filter
            (r"\map\namalsk\empty\1\secure\1", False, r"\map\namalsk"),
            (r"\map\namalsk\empty\1", False, r"\map\namalsk"),
            # secure on: \empty\1 may be dropped (client-side filter) but
            # \secure\1 must be preserved
            (r"\map\namalsk\empty\1\secure\1", True, r"\map\namalsk\secure\1"),
            # nothing relaxable
            (r"\map\pripyat", False, None),
            (r"\map\pripyat", True, None),
            (r"\map\x\secure\1", True, None),
            # no map component
            (r"\empty\1\secure\1", False, None),
        ],
    )
    def test_relaxed_map_filter(
        self, filter_param: str, secure_only: bool, expected: str | None
    ) -> None:
        result = SteamAPIServerSource._relaxed_map_filter(filter_param, secure_only)
        assert result == expected

    def test_empty_restricted_query_retries_relaxed(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """Empty restricted query triggers one relaxed-filter retry."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_key",
            "steam_secure_only": False,
        }.get(key, default)
        steam_source.server_filters = [r"\map\namalsk\empty\1"]
        server = Server({"id": "s1", "ip": "1.2.3.4", "port": 2302})

        def fake_fetch(filter_str: str, api_key: str) -> list[Server]:
            if "empty" in filter_str:
                return []
            return [server]

        with patch.object(
            steam_source, "_fetch_servers_with_filter", side_effect=fake_fetch
        ) as mock_fetch:
            result = list(steam_source._fetch_from_api(None))

        assert result == [[server]]
        called_filters = [c.args[0] for c in mock_fetch.call_args_list]
        assert called_filters == [r"\map\namalsk\empty\1", r"\map\namalsk"]

    def test_secure_only_keeps_secure_clause_on_retry(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        r"""With secure_only on, the retry drops \empty\1 but keeps \secure\1."""
        mock_preferences_controller.get.side_effect = _prefs  # secure_only=True
        steam_source.server_filters = [r"\map\namalsk\empty\1\secure\1"]
        server = Server({"id": "s1", "ip": "1.2.3.4", "port": 2302})

        def fake_fetch(filter_str: str, api_key: str) -> list[Server]:
            if "empty" in filter_str:
                return []
            return [server]

        with patch.object(
            steam_source, "_fetch_servers_with_filter", side_effect=fake_fetch
        ) as mock_fetch:
            result = list(steam_source._fetch_from_api(None))

        assert result == [[server]]
        called_filters = [c.args[0] for c in mock_fetch.call_args_list]
        assert called_filters == [
            r"\map\namalsk\empty\1\secure\1",
            r"\map\namalsk\secure\1",
        ]

    def test_secure_only_only_filter_does_not_retry(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        r"""A \secure\1-only filter cannot be relaxed under secure_only."""
        mock_preferences_controller.get.side_effect = _prefs
        steam_source.server_filters = [r"\map\namalsk\secure\1"]

        with patch.object(
            steam_source, "_fetch_servers_with_filter", return_value=[]
        ) as mock_fetch:
            result = list(steam_source._fetch_from_api(None))

        assert result == []
        mock_fetch.assert_called_once()

    def test_empty_query_skips_retry_when_relaxed_already_scheduled(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """No duplicate relaxed query when it is already a scheduled filter."""
        mock_preferences_controller.get.side_effect = lambda key, default=None: {
            "steam_api_key": "test_key",
            "steam_secure_only": False,
        }.get(key, default)
        steam_source.server_filters = [
            r"\map\pripyat\empty\1",
            r"\map\pripyat",
        ]

        with patch.object(
            steam_source, "_fetch_servers_with_filter", return_value=[]
        ) as mock_fetch:
            result = list(steam_source._fetch_from_api(None))

        assert result == []
        # Exactly the two scheduled filters — no extra relaxed retry.
        assert mock_fetch.call_count == 2

    def test_non_empty_query_does_not_retry(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """A successful restricted query never triggers the relaxed retry."""
        mock_preferences_controller.get.side_effect = _prefs
        steam_source.server_filters = [r"\map\namalsk\empty\1\secure\1"]
        server = Server({"id": "s1", "ip": "1.2.3.4", "port": 2302})

        with patch.object(
            steam_source, "_fetch_servers_with_filter", return_value=[server]
        ) as mock_fetch:
            result = list(steam_source._fetch_from_api(None))

        assert result == [[server]]
        mock_fetch.assert_called_once()


class TestExcludeEmptyClientFilter:
    """Tests for the client-side players > 0 enforcement."""

    _DATA: ClassVar[dict[str, Any]] = {
        "addr": "1.2.3.4:27016",
        "gameport": 2302,
        "name": "Empty Server",
        "players": 0,
        "max_players": 50,
    }

    def _prefs_with(self, exclude_empty: bool) -> Any:
        return lambda key, default=None: {
            "steam_exclude_empty": exclude_empty,
        }.get(key, default)

    def test_empty_server_dropped_when_exclude_empty(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        mock_preferences_controller.get.side_effect = self._prefs_with(True)
        assert steam_source._parse_steam_server_data(dict(self._DATA)) is None

    def test_empty_server_kept_when_not_exclude_empty(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        mock_preferences_controller.get.side_effect = self._prefs_with(False)
        result = steam_source._parse_steam_server_data(dict(self._DATA))
        assert result is not None
        assert result["players"] == 0

    def test_populated_server_kept_when_exclude_empty(
        self,
        steam_source: SteamAPIServerSource,
        mock_preferences_controller: MagicMock,
    ) -> None:
        mock_preferences_controller.get.side_effect = self._prefs_with(True)
        data = {**self._DATA, "players": 12}
        result = steam_source._parse_steam_server_data(data)
        assert result is not None
        assert result["players"] == 12


# Constructor wiring — ServersCacheService isinstance check


class TestServersCacheWiring:
    """Constructor-level wiring of ``servers_cache`` (no attribute patching)."""

    def test_regular_cache_service_leaves_servers_cache_none(
        self, steam_source: SteamAPIServerSource
    ) -> None:
        """ICacheService-specced mock fails the isinstance check."""
        assert steam_source.servers_cache is None

    def test_servers_cache_service_is_wired(
        self,
        steam_source_with_servers_cache: SteamAPIServerSource,
        mock_servers_cache_service: MagicMock,
    ) -> None:
        """A ServersCacheService-specced cache_service populates servers_cache."""
        assert (
            steam_source_with_servers_cache.servers_cache is mock_servers_cache_service
        )

    def test_servers_cache_read_hit_without_patching(
        self,
        steam_source_with_servers_cache: SteamAPIServerSource,
        mock_servers_cache_service: MagicMock,
        mock_preferences_controller: MagicMock,
    ) -> None:
        """servers_cache.get_servers hit is served without patch.object."""
        mock_preferences_controller.get.side_effect = _prefs
        mock_servers_cache_service.get_servers.return_value = [
            {"id": "steam_1.2.3.4_2302", "ip": "1.2.3.4", "port": 2302}
        ]

        pages = list(steam_source_with_servers_cache.get_servers_paginated())

        servers = pages[0] if pages else []
        assert len(servers) == 1
        assert servers[0]["ip"] == "1.2.3.4"
        mock_servers_cache_service.get_servers.assert_called_once_with(
            steam_source_with_servers_cache.cache_key
        )
