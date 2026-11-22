"""
Unit tests for ModListApiService.

Covers all query methods (DZSA, Steam, BattleMetrics), edge cases,
error paths, the static display formatting helper, and the unified
query_all_sources method.
"""

import logging
import time
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest

from core.services.async_runtime import async_runtime as rt
from core.services.servers.mod_list_api_service import (
    VANILLA,
    ModListApiService,
    ModQueryError,
    ModQueryErrorType,
    calculate_backoff_with_jitter,
)


@pytest.fixture
def steam_source() -> MagicMock:
    """Create a mock Steam API source."""
    return MagicMock()


@pytest.fixture
def bm_client() -> MagicMock:
    """Create a mock BattleMetrics client with an API key."""
    client = MagicMock()
    client.api_key = "test-bm-key"
    return client


@pytest.fixture
def bm_client_no_key() -> MagicMock:
    """Create a mock BattleMetrics client without an API key."""
    client = MagicMock()
    client.api_key = None
    return client


@pytest.fixture
def service(steam_source: MagicMock, bm_client: MagicMock) -> ModListApiService:
    """Create a ModListApiService with mocked dependencies (BM API enabled)."""
    return ModListApiService(
        steam_api_source=steam_source,
        battlemetrics_api_client=bm_client,
        battlemetrics_enabled=True,
    )


@pytest.fixture
def service_no_bm_key(
    steam_source: MagicMock,
    bm_client_no_key: MagicMock,
) -> ModListApiService:
    """Create a ModListApiService without BattleMetrics key (BM API enabled)."""
    return ModListApiService(
        steam_api_source=steam_source,
        battlemetrics_api_client=bm_client_no_key,
        battlemetrics_enabled=True,
    )


# Helpers


def _patch_async_runtime(
    service: ModListApiService,
    return_value: Any,
    side_effect: Any = None,
) -> Any:
    """Patch async_runtime.submit_coroutine so sync wrappers work in tests.

    Returns a Future-like mock whose .result() returns the given value
    (or raises the given side_effect). The mock handles the new lambda pattern
    where submit_coroutine receives a callable instead of a coroutine.
    """
    from core.services.async_runtime import async_runtime as rt

    mock_future = MagicMock()
    if side_effect is not None:
        mock_future.result.side_effect = side_effect
    else:
        mock_future.result.return_value = return_value

    patcher = patch.object(rt, "submit_coroutine")
    mock_submit = patcher.start()
    mock_submit.return_value = mock_future
    return patcher


# query_all_sources tests


class TestQueryAllSources:
    """Tests for ModListApiService.query_all_sources()."""

    def test_all_sources_dzsa_wins(self, service: ModListApiService) -> None:
        """DZSA returns mods -> query_all_sources returns DZSA result first."""
        with (
            patch.object(service, "query_battlemetrics") as mock_bm,
            patch.object(service, "query_dzsa") as mock_dzsa,
            patch.object(service, "query_steam") as mock_steam,
        ):
            mock_dzsa.return_value = ["111", "222"]

            result = service.query_all_sources("1.2.3.4", 2302)

            assert result["source"] == "dzsa"
            assert result["mod_ids"] == ["111", "222"]
            assert result["error"] is None
            mock_dzsa.assert_called_once()
            mock_bm.assert_not_called()
            mock_steam.assert_not_called()

    def test_all_sources_dzsa_empty_bm_wins(self, service: ModListApiService) -> None:
        """DZSA empty -> BM with mods -> returns BM result (paid subscribers)."""
        with (
            patch.object(service, "query_battlemetrics") as mock_bm,
            patch.object(service, "query_dzsa") as mock_dzsa,
            patch.object(service, "query_steam"),
        ):
            mock_dzsa.return_value = []
            mock_bm.return_value = ["333"]

            result = service.query_all_sources("1.2.3.4", 2302)

            assert result["source"] == "battlemetrics"
            assert result["mod_ids"] == ["333"]

    def test_all_sources_bm_dzsa_none_steam_modded(
        self, service: ModListApiService
    ) -> None:
        """BM+dzsa None -> Steam modded -> returns modded signal for A2S fallback."""
        with (
            patch.object(service, "query_battlemetrics") as mock_bm,
            patch.object(service, "query_dzsa") as mock_dzsa,
            patch.object(service, "query_steam") as mock_steam,
        ):
            mock_bm.return_value = None
            mock_dzsa.return_value = None
            mock_steam.return_value = ["modded"]

            result = service.query_all_sources("1.2.3.4", 2302)

            # ["modded"] is now a valid signal for A2S fallback
            assert result["source"] == "steam"
            assert result["mod_ids"] == ["modded"]
            assert result["error"] is None

    def test_all_sources_all_return_empty_vanilla(
        self, service: ModListApiService
    ) -> None:
        """All sources return [] -> vanilla result (from primary DZSA source)."""
        with (
            patch.object(service, "query_battlemetrics") as mock_bm,
            patch.object(service, "query_dzsa") as mock_dzsa,
            patch.object(service, "query_steam") as mock_steam,
        ):
            mock_bm.return_value = []
            mock_dzsa.return_value = []
            mock_steam.return_value = []

            result = service.query_all_sources("1.2.3.4", 2302)

            assert result["source"] == "dzsa"
            assert result["mod_ids"] == []

    def test_all_sources_all_return_none_error(
        self, service: ModListApiService
    ) -> None:
        """All sources return None -> error result."""
        with (
            patch.object(service, "query_battlemetrics") as mock_bm,
            patch.object(service, "query_dzsa") as mock_dzsa,
            patch.object(service, "query_steam") as mock_steam,
        ):
            mock_bm.return_value = None
            mock_dzsa.return_value = None
            mock_steam.return_value = None

            result = service.query_all_sources("1.2.3.4", 2302)

            assert result["source"] is None
            assert result["mod_ids"] is None
            assert result["error"] is not None

    def test_all_sources_bm_no_key_falls_to_dzsa(
        self, service_no_bm_key: ModListApiService
    ) -> None:
        """No BM key -> skip BM -> DZSA returns mods."""
        with (
            patch.object(service_no_bm_key, "query_dzsa") as mock_dzsa,
            patch.object(service_no_bm_key, "query_steam") as mock_steam,
        ):
            mock_dzsa.return_value = ["555"]
            mock_steam.return_value = []

            result = service_no_bm_key.query_all_sources("1.2.3.4", 2302)

            assert result["source"] == "dzsa"
            assert result["mod_ids"] == ["555"]

    def test_all_sources_bm_vanilla_dzsa_none_steam_vanilla(
        self, service: ModListApiService
    ) -> None:
        """BM=[] (vanilla) -> DZSA=None -> Steam=[] -> vanilla (BM source)."""
        with (
            patch.object(service, "query_battlemetrics") as mock_bm,
            patch.object(service, "query_dzsa") as mock_dzsa,
            patch.object(service, "query_steam") as mock_steam,
        ):
            mock_bm.return_value = []
            mock_dzsa.return_value = None
            mock_steam.return_value = []

            result = service.query_all_sources("1.2.3.4", 2302)

            assert result["source"] == "battlemetrics"
            assert result["mod_ids"] == []

    def test_all_sources_passes_server_name(self, service: ModListApiService) -> None:
        """server_name forwarded to BM query (after DZSA misses)."""
        with (
            patch.object(service, "query_battlemetrics") as mock_bm,
            patch.object(service, "query_dzsa") as mock_dzsa,
        ):
            mock_dzsa.return_value = None
            mock_bm.return_value = ["111"]

            service.query_all_sources("1.2.3.4", 2302, server_name="My Server")

            mock_bm.assert_called_once_with("1.2.3.4", 2302, "My Server")


# DZSA query tests


class TestQueryDZSA:
    """Tests for ModListApiService.query_dzsa()."""

    def test_dzsa_returns_mod_list(self, service: ModListApiService) -> None:
        """DZSA returns workshop IDs when server is found with mods."""
        patcher = _patch_async_runtime(service, ["221100", "221101"])
        try:
            result = service.query_dzsa("1.2.3.4", 2302)
            assert result == ["221100", "221101"]
        finally:
            patcher.stop()

    def test_dzsa_returns_empty_when_no_mods(self, service: ModListApiService) -> None:
        """DZSA returns empty list when server found but has no mods."""
        patcher = _patch_async_runtime(service, [])
        try:
            result = service.query_dzsa("1.2.3.4", 2302)
            assert result == []
        finally:
            patcher.stop()

    def test_dzsa_returns_none_when_server_not_found(
        self, service: ModListApiService
    ) -> None:
        """DZSA returns None when server is not listed in the API."""
        patcher = _patch_async_runtime(service, None)
        try:
            result = service.query_dzsa("1.2.3.4", 2302)
            assert result is None
        finally:
            patcher.stop()

    def test_dzsa_timeout_returns_none(self, service: ModListApiService) -> None:
        """DZSA timeout raises, caught by wrapper, returns None."""
        patcher = _patch_async_runtime(
            service, None, side_effect=TimeoutError("Timeout")
        )
        try:
            result = service.query_dzsa("1.2.3.4", 2302)
            assert result is None
        finally:
            patcher.stop()

    def test_dzsa_http_error_returns_none(self, service: ModListApiService) -> None:
        """DZSA HTTP error returns None."""
        patcher = _patch_async_runtime(
            service, None, side_effect=RuntimeError("HTTP 500")
        )
        try:
            result = service.query_dzsa("1.2.3.4", 2302)
            assert result is None
        finally:
            patcher.stop()

    @pytest.mark.asyncio
    async def test_dzsa_contract_full_format(self, service: ModListApiService) -> None:
        """Contract test: realistic DZSA response with all expected fields."""
        payload = {
            "result": [
                {
                    "endpoint": {"ip": "1.2.3.4", "port": 27015},
                    "gamePort": 2302,
                    "mods": [
                        {"steamWorkshopId": "111", "name": "Mod A"},
                        {"steamWorkshopId": "222", "name": "Mod B"},
                    ],
                    "name": "Test Server",
                    "players": 10,
                    "maxPlayers": 60,
                }
            ]
        }
        with patch("aiohttp.ClientSession", return_value=_session(_resp(200, payload))):
            result = await service._fetch_dzsa_async("1.2.3.4", 2302)
        assert result == ["111", "222"]

    @pytest.mark.asyncio
    async def test_dzsa_format_change_warning(
        self, service: ModListApiService, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Warn when DZSA response lacks expected fields."""
        import logging

        payload = {
            "result": [
                {
                    "ip": "1.2.3.4",
                    "port": 2302,
                    "modList": [{"id": "111"}],
                }
            ]
        }
        with (
            caplog.at_level(logging.WARNING),
            patch(
                "aiohttp.ClientSession",
                return_value=_session(_resp(200, payload)),
            ),
        ):
            await service._fetch_dzsa_async("1.2.3.4", 2302)
        assert any("format may have changed" in r.message for r in caplog.records)

    def test_dzsa_sync_wrapper_exception(self, service: ModListApiService) -> None:
        """Exception in the sync wrapper itself returns None."""
        patcher = _patch_async_runtime(
            service, None, side_effect=RuntimeError("Unexpected error")
        )
        try:
            result = service.query_dzsa("1.2.3.4", 2302)
            assert result is None
        finally:
            patcher.stop()


# Steam query tests


class TestQuerySteam:
    """Tests for ModListApiService.query_steam()."""

    def test_steam_returns_modded_flag(
        self, service: ModListApiService, steam_source: MagicMock
    ) -> None:
        """Steam returns ['modded'] when server has mod keyword."""
        steam_source.get_server_by_ip_port.return_value = {
            "keywords": "mod,dayz,expansion",
        }

        result = service.query_steam("1.2.3.4", 2302)

        assert result == ["modded"]

    def test_steam_returns_empty_when_vanilla(
        self, service: ModListApiService, steam_source: MagicMock
    ) -> None:
        """Steam returns [] when server has no mod keyword."""
        steam_source.get_server_by_ip_port.return_value = {
            "keywords": "dayz,vanilla",
        }

        result = service.query_steam("1.2.3.4", 2302)

        assert result == []

    def test_steam_returns_empty_when_no_keywords(
        self, service: ModListApiService, steam_source: MagicMock
    ) -> None:
        """Steam returns [] when keywords are empty."""
        steam_source.get_server_by_ip_port.return_value = {
            "keywords": "",
        }

        result = service.query_steam("1.2.3.4", 2302)

        assert result == []

    def test_steam_returns_none_when_server_not_found(
        self, service: ModListApiService, steam_source: MagicMock
    ) -> None:
        """Steam returns None when server not in Steam API."""
        steam_source.get_server_by_ip_port.return_value = None

        result = service.query_steam("1.2.3.4", 2302)

        assert result is None

    def test_steam_exception_returns_none(
        self, service: ModListApiService, steam_source: MagicMock
    ) -> None:
        """Steam exception caught by wrapper, returns None."""
        steam_source.get_server_by_ip_port.side_effect = RuntimeError("API error")

        result = service.query_steam("1.2.3.4", 2302)

        assert result is None


# BattleMetrics query tests


class TestQueryBattleMetrics:
    """Tests for ModListApiService.query_battlemetrics()."""

    def test_bm_returns_mod_ids(self, service: ModListApiService) -> None:
        """BattleMetrics returns mod IDs when server found with mods."""
        patcher = _patch_async_runtime(service, ["12345", "67890"])
        try:
            result = service.query_battlemetrics("1.2.3.4", 2302)
            assert result == ["12345", "67890"]
        finally:
            patcher.stop()

    def test_bm_returns_empty_when_no_mods(self, service: ModListApiService) -> None:
        """BattleMetrics returns [] when server found but has no modIds."""
        patcher = _patch_async_runtime(service, [])
        try:
            result = service.query_battlemetrics("1.2.3.4", 2302)
            assert result == []
        finally:
            patcher.stop()

    def test_bm_returns_none_when_server_not_found(
        self, service: ModListApiService
    ) -> None:
        """BattleMetrics returns None when server not indexed."""
        patcher = _patch_async_runtime(service, None)
        try:
            result = service.query_battlemetrics("1.2.3.4", 2302)
            assert result is None
        finally:
            patcher.stop()

    def test_bm_no_api_key_returns_none(
        self, service_no_bm_key: ModListApiService
    ) -> None:
        """BattleMetrics returns None when no API key configured."""
        result = service_no_bm_key.query_battlemetrics("1.2.3.4", 2302)
        assert result is None

    def test_bm_disabled_returns_none(
        self, steam_source: MagicMock, bm_client: MagicMock
    ) -> None:
        """BattleMetrics returns None when the API is disabled (default).

        Even with a valid API key, no request must be issued when the master
        switch is off (the BattleMetrics API requires a paid subscription).
        """
        disabled_service = ModListApiService(
            steam_api_source=steam_source,
            battlemetrics_api_client=bm_client,
            battlemetrics_enabled=False,
        )
        result = disabled_service.query_battlemetrics("1.2.3.4", 2302)
        assert result is None

    def test_dzsa_disabled_returns_none(
        self, steam_source: MagicMock, bm_client: MagicMock
    ) -> None:
        """DZSA returns None when its API is disabled via the master switch.

        No HTTP request must be issued when DZSA is disabled, even though it is
        the default primary source.
        """
        disabled_service = ModListApiService(
            steam_api_source=steam_source,
            battlemetrics_api_client=bm_client,
            dzsa_enabled=False,
        )
        result = disabled_service.query_dzsa("1.2.3.4", 2302)
        assert result is None

    def test_bm_timeout_returns_none(self, service: ModListApiService) -> None:
        """BattleMetrics timeout returns None."""
        patcher = _patch_async_runtime(
            service, None, side_effect=TimeoutError("Timeout")
        )
        try:
            result = service.query_battlemetrics("1.2.3.4", 2302)
            assert result is None
        finally:
            patcher.stop()

    def test_bm_sync_wrapper_exception(self, service: ModListApiService) -> None:
        """Exception in BM sync wrapper returns None."""
        patcher = _patch_async_runtime(
            service, None, side_effect=RuntimeError("Unexpected")
        )
        try:
            result = service.query_battlemetrics("1.2.3.4", 2302)
            assert result is None
        finally:
            patcher.stop()

    def test_bm_passes_server_name(self, service: ModListApiService) -> None:
        """server_name is forwarded to _fetch_bm_async."""
        patcher = _patch_async_runtime(service, ["12345"])
        try:
            result = service.query_battlemetrics(
                "1.2.3.4", 2302, server_name="My Server"
            )
            assert result == ["12345"]
        finally:
            patcher.stop()


# _fetch_bm_async integration-style tests (simulate real HTTP calls)


class TestFetchBMAsync:
    """Tests for the async BattleMetrics fetch logic (search strategies)."""

    @pytest.mark.asyncio
    async def test_bm_fetch_finds_by_battlemetrics_id(
        self,
    ) -> None:
        """Search by battlemetrics_id finds server and returns modIds."""
        bm_client = MagicMock()
        bm_client.api_key = "test-key"
        bm_client.make_request_async = AsyncMock(
            return_value={
                "data": [
                    {
                        "attributes": {
                            "ip": "1.2.3.4",
                            "port": 2302,
                            "details": {
                                "modIds": ["101", "102"],
                            },
                        }
                    }
                ]
            }
        )

        service = ModListApiService(
            steam_api_source=MagicMock(),
            battlemetrics_api_client=bm_client,
        )
        result = await service._fetch_bm_async(
            "1.2.3.4", 2302, battlemetrics_id="12345"
        )
        assert result == ["101", "102"]

    @pytest.mark.asyncio
    async def test_bm_fetch_uses_server_name_strategy(
        self,
    ) -> None:
        """Search uses server_name strategy if provided."""
        bm_client = MagicMock()
        bm_client.api_key = "test-key"
        bm_client.make_request_async = AsyncMock(
            return_value={
                "data": [
                    {
                        "attributes": {
                            "ip": "1.2.3.4",
                            "port": 2302,
                            "details": {
                                "modIds": ["303"],
                            },
                        }
                    }
                ]
            }
        )

        service = ModListApiService(
            steam_api_source=MagicMock(),
            battlemetrics_api_client=bm_client,
        )
        result = await service._fetch_bm_async("1.2.3.4", 2302, server_name="My Server")
        assert result == ["303"]
        assert bm_client.make_request_async.call_count == 1

    @pytest.mark.asyncio
    async def test_bm_fetch_remote_values_passed_as_params(self) -> None:
        """Remote server_name/battlemetrics_id must reach the API via
        ``params`` so crafted values cannot inject query parameters."""
        bm_client = MagicMock()
        bm_client.api_key = "test-key"
        bm_client.make_request_async = AsyncMock(return_value={"data": []})

        service = ModListApiService(
            steam_api_source=MagicMock(),
            battlemetrics_api_client=bm_client,
        )
        await service._fetch_bm_async(
            "1.2.3.4",
            2302,
            server_name="x&admin=true#frag",
            battlemetrics_id="id&extra=1",
        )

        for call in bm_client.make_request_async.call_args_list:
            url, params = call.args[0], call.args[1]
            assert "?" not in url and "&" not in url
            assert params["filter[game]"] == "dayz"
        sent_params = [c.args[1] for c in bm_client.make_request_async.call_args_list]
        assert {
            "filter[game]": "dayz",
            "filter[ids][whitelist]": "id&extra=1",
        } in sent_params
        assert {
            "filter[game]": "dayz",
            "filter[search]": "x&admin=true#frag",
        } in sent_params

    @pytest.mark.asyncio
    async def test_bm_fetch_all_strategies_fail(
        self,
    ) -> None:
        """All search strategies fail, returns None."""
        bm_client = MagicMock()
        bm_client.api_key = "test-key"
        bm_client.make_request_async = AsyncMock(side_effect=RuntimeError("API error"))

        service = ModListApiService(
            steam_api_source=MagicMock(),
            battlemetrics_api_client=bm_client,
        )
        result = await service._fetch_bm_async("1.2.3.4", 2302, server_name="My Server")
        assert result is None

    @pytest.mark.asyncio
    async def test_bm_fetch_returns_none_on_ip_mismatch(
        self,
    ) -> None:
        """When exact IP:port match not found and no server name, returns None (no first-result fallback)."""
        bm_client = MagicMock()
        bm_client.api_key = "test-key"
        bm_client.make_request_async = AsyncMock(
            return_value={
                "data": [
                    {
                        "attributes": {
                            "ip": "9.9.9.9",
                            "port": 9999,
                            "details": {
                                "modIds": ["777"],
                            },
                        }
                    }
                ]
            }
        )

        service = ModListApiService(
            steam_api_source=MagicMock(),
            battlemetrics_api_client=bm_client,
        )
        result = await service._fetch_bm_async("1.2.3.4", 2302)
        assert result is None

    @pytest.mark.asyncio
    async def test_bm_fetch_similarity_fallback(
        self,
    ) -> None:
        """When IP mismatch but server name is very similar, returns modIds."""
        bm_client = MagicMock()
        bm_client.api_key = "test-key"
        bm_client.make_request_async = AsyncMock(
            return_value={
                "data": [
                    {
                        "attributes": {
                            "name": "My Awesome Server",
                            "ip": "9.9.9.9",
                            "port": 9999,
                            "details": {
                                "modIds": ["888"],
                            },
                        }
                    }
                ]
            }
        )

        service = ModListApiService(
            steam_api_source=MagicMock(),
            battlemetrics_api_client=bm_client,
        )
        # 0.9 similarity match
        result = await service._fetch_bm_async(
            "1.2.3.4", 2302, server_name="My Awesome Server!"
        )
        assert result == ["888"]


# mod_ids_to_display tests


class TestModIdsToDisplay:
    """Tests for the static helper mod_ids_to_display."""

    def test_returns_unknown_when_none(self) -> None:
        work_ids, label = ModListApiService.mod_ids_to_display(None)
        assert work_ids == []
        assert label == "unknown"

    def test_returns_modded_when_modded_flag(self) -> None:
        work_ids, label = ModListApiService.mod_ids_to_display(["modded"])
        assert work_ids == []
        assert label == "modded (workshop IDs not provided by Steam API)"

    def test_returns_ok_when_valid_mods(self) -> None:
        work_ids, label = ModListApiService.mod_ids_to_display(["123", "456"])
        assert work_ids == ["123", "456"]
        assert label == "ok"

    def test_returns_ok_when_empty_list(self) -> None:
        work_ids, label = ModListApiService.mod_ids_to_display([])
        assert work_ids == []
        assert label == "ok"


# ModQueryError tests


class TestModQueryError:
    """Tests for ModQueryError exception."""

    def test_error_type_attribute(self) -> None:
        """ModQueryError stores error_type."""
        error = ModQueryError("Test error", ModQueryErrorType.NETWORK)
        assert error.error_type == ModQueryErrorType.NETWORK
        assert str(error) == "Test error"

    def test_all_error_types_exist(self) -> None:
        """All error types are defined."""
        types = [
            ModQueryErrorType.NETWORK,
            ModQueryErrorType.API,
            ModQueryErrorType.TIMEOUT,
            ModQueryErrorType.DATA,
            ModQueryErrorType.UNKNOWN,
        ]
        assert len(types) == 5


class TestCalculateBackoffWithJitter:
    """Tests for the backoff calculation function."""

    def test_zero_attempt_returns_zero_to_base(self) -> None:
        """Attempt 0 returns delay between 0 and base_delay."""
        delays = [
            calculate_backoff_with_jitter(0, base_delay=0.5, max_delay=5.0)
            for _ in range(10)
        ]
        assert all(0 <= d <= 0.5 for d in delays)

    def test_exponential_growth(self) -> None:
        """Delays grow exponentially with attempt (on average)."""
        # Run multiple times to account for randomness
        delay_0s = [
            calculate_backoff_with_jitter(0, base_delay=0.5, max_delay=10.0)
            for _ in range(20)
        ]
        delay_1s = [
            calculate_backoff_with_jitter(1, base_delay=0.5, max_delay=10.0)
            for _ in range(20)
        ]
        delay_2s = [
            calculate_backoff_with_jitter(2, base_delay=0.5, max_delay=10.0)
            for _ in range(20)
        ]
        # Average delays should grow: 0.5 -> 1.0 -> 2.0
        assert sum(delay_2s) / len(delay_2s) > sum(delay_0s) / len(delay_0s)
        assert sum(delay_1s) / len(delay_1s) > sum(delay_0s) / len(delay_0s)

    def test_max_delay_cap(self) -> None:
        """Delays are capped at max_delay."""
        delay = calculate_backoff_with_jitter(10, base_delay=0.5, max_delay=2.0)
        assert 0 <= delay <= 2.0

    def test_full_jitter_range(self) -> None:
        """Full jitter stays within [0, cap] for every draw.

        The bounds are deterministic; asserting that a random sample happens to
        span the range would fail roughly half the time.
        """
        cap = min(0.5 * (2**2), 5.0)
        for _ in range(200):
            delay = calculate_backoff_with_jitter(2, base_delay=0.5, max_delay=5.0)
            assert 0.0 <= delay <= cap

    def test_full_jitter_covers_range(self) -> None:
        """The jitter generator does reach both ends of the interval."""
        cap = min(0.5 * (2**2), 5.0)
        values = [
            calculate_backoff_with_jitter(2, base_delay=0.5, max_delay=5.0)
            for _ in range(200)
        ]
        assert min(values) < cap * 0.25
        assert max(values) > cap * 0.75


# Master switch properties and A2S-only warning


class TestMasterSwitchState:
    """Tests for the API master switch properties and startup warning."""

    def test_enabled_properties_reflect_flags(
        self, steam_source: MagicMock, bm_client: MagicMock
    ) -> None:
        """Properties expose the constructor master switch flags."""
        service = ModListApiService(
            steam_api_source=steam_source,
            battlemetrics_api_client=bm_client,
            battlemetrics_enabled=True,
            dzsa_enabled=False,
        )
        assert service.battlemetrics_enabled is True
        assert service.dzsa_enabled is False

    def test_all_apis_disabled_logs_info(
        self,
        steam_source: MagicMock,
        bm_client: MagicMock,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Disabling both APIs logs an explicit A2S-only info message."""
        with caplog.at_level(logging.INFO):
            ModListApiService(
                steam_api_source=steam_source,
                battlemetrics_api_client=bm_client,
                battlemetrics_enabled=False,
                dzsa_enabled=False,
            )
        assert "rely solely on direct A2S queries" in caplog.text

    def test_no_info_when_one_api_enabled(
        self,
        steam_source: MagicMock,
        bm_client: MagicMock,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """No A2S-only info when at least one API remains enabled."""
        with caplog.at_level(logging.INFO):
            ModListApiService(
                steam_api_source=steam_source,
                battlemetrics_api_client=bm_client,
                battlemetrics_enabled=False,
                dzsa_enabled=True,
            )
        assert "rely solely on direct A2S queries" not in caplog.text

    def test_bm_enabled_without_key_logs_warning(
        self,
        steam_source: MagicMock,
        bm_client_no_key: MagicMock,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Enabling BattleMetrics without API key logs a specific warning."""
        with caplog.at_level(logging.WARNING):
            ModListApiService(
                steam_api_source=steam_source,
                battlemetrics_api_client=bm_client_no_key,
                battlemetrics_enabled=True,
                dzsa_enabled=False,
            )
        assert (
            "BattleMetrics API is enabled but no API key is configured" in caplog.text
        )

    def test_bm_disabled_with_configured_key_logs_info(
        self,
        steam_source: MagicMock,
        bm_client: MagicMock,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Disabling BattleMetrics while key is configured logs an info."""
        with caplog.at_level(logging.INFO):
            ModListApiService(
                steam_api_source=steam_source,
                battlemetrics_api_client=bm_client,
                battlemetrics_enabled=False,
                dzsa_enabled=True,
            )
        assert (
            "BattleMetrics API is disabled but an API key is configured" in caplog.text
        )

    def test_dzsa_enabled_logs_info(
        self,
        steam_source: MagicMock,
        bm_client: MagicMock,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Enabling DZSA logs an explicit info message."""
        with caplog.at_level(logging.INFO):
            ModListApiService(
                steam_api_source=steam_source,
                battlemetrics_api_client=bm_client,
                battlemetrics_enabled=False,
                dzsa_enabled=True,
            )
        assert "DZSA API is enabled" in caplog.text

    def test_dzsa_disabled_logs_info(
        self,
        steam_source: MagicMock,
        bm_client: MagicMock,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Disabling DZSA logs an explicit info message."""
        with caplog.at_level(logging.INFO):
            ModListApiService(
                steam_api_source=steam_source,
                battlemetrics_api_client=bm_client,
                battlemetrics_enabled=True,
                dzsa_enabled=False,
            )
        assert "DZSA API is disabled" in caplog.text


# Appended targeted coverage: decorators, DZSA async fetch, error branches


def _resp(status: int = 200, payload: Any = None, json_exc: Any = None) -> MagicMock:
    """Build a mock aiohttp response object."""
    r = MagicMock()
    r.status = status
    r.json = AsyncMock(return_value=payload, side_effect=json_exc)
    return r


def _cm(resp: Any) -> MagicMock:
    """Build a mock async context manager yielding ``resp``."""
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=resp)
    cm.__aexit__ = AsyncMock(return_value=None)
    return cm


def _session(resp: Any = None, get_side_effects: Any = None) -> MagicMock:
    """Build a mock aiohttp.ClientSession for _fetch_dzsa_async."""
    s = MagicMock()
    s.__aenter__ = AsyncMock(return_value=s)
    s.__aexit__ = AsyncMock(return_value=None)
    if get_side_effects is None:
        s.get.return_value = _cm(resp)
    else:
        s.get.side_effect = get_side_effects
    return s


class TestInitAsyncRuntime:
    def test_init_handles_already_started_runtime(
        self,
        steam_source: MagicMock,
        bm_client: MagicMock,
    ) -> None:
        """Construction does not crash when async_runtime is already started (174-175)."""
        with patch.object(rt, "start", side_effect=RuntimeError):
            svc = ModListApiService(
                steam_api_source=steam_source,
                battlemetrics_api_client=bm_client,
                battlemetrics_enabled=False,
                dzsa_enabled=False,
            )
        assert svc.dzsa_enabled is False


class TestQueryAllSourcesErrors:
    def test_modqueryerror_from_source_is_captured(
        self, service: ModListApiService
    ) -> None:
        with (
            patch.object(
                service,
                "query_dzsa",
                side_effect=ModQueryError("x", ModQueryErrorType.NETWORK),
            ),
            patch.object(service, "query_battlemetrics", return_value=None),
            patch.object(service, "query_steam", return_value=None),
        ):
            result = service.query_all_sources("1.2.3.4", 2302)
        assert result["source"] is None
        assert result["mod_ids"] is None
        assert "network" in result["error"]


def test_bm_query_raises_modqueryerror(service: ModListApiService) -> None:
    fut = MagicMock()
    fut.result.side_effect = ModQueryError("x", ModQueryErrorType.NETWORK)
    with (
        patch.object(rt, "submit_coroutine", return_value=fut),
        pytest.raises(ModQueryError),
    ):
        service.query_battlemetrics("1.2.3.4", 2302)


class TestFetchDZSAAync:
    @pytest.fixture
    def service(
        self, steam_source: MagicMock, bm_client: MagicMock
    ) -> ModListApiService:
        return ModListApiService(
            steam_api_source=steam_source,
            battlemetrics_api_client=bm_client,
        )

    @pytest.mark.asyncio
    async def test_cache_hit_returns_mods(self, service: ModListApiService) -> None:
        service._dzsa_cache = {
            "result": [
                {
                    "endpoint": {"ip": "1.2.3.4", "port": 27015},
                    "gamePort": 2302,
                    "mods": [
                        {"steamWorkshopId": "111"},
                        {"steamWorkshopId": "222"},
                    ],
                }
            ]
        }
        service._dzsa_cache_time = time.time()
        with patch("aiohttp.ClientSession") as sess:
            result = await service._fetch_dzsa_async("1.2.3.4", 2302)
        assert result == ["111", "222"]
        sess.assert_not_called()

    @pytest.mark.asyncio
    async def test_cache_hit_vanilla(self, service: ModListApiService) -> None:
        service._dzsa_cache = {
            "result": [
                {
                    "endpoint": {"ip": "1.2.3.4", "port": 27015},
                    "gamePort": 2302,
                    "mods": [],
                }
            ]
        }
        service._dzsa_cache_time = time.time()
        assert await service._fetch_dzsa_async("1.2.3.4", 2302) == VANILLA

    @pytest.mark.asyncio
    async def test_no_server_matches_returns_none(
        self, service: ModListApiService
    ) -> None:
        """Returns None when DZSA server list has no matching IP:port."""
        service._dzsa_cache = {
            "result": [
                {
                    "endpoint": {"ip": "1.2.3.4", "port": 27015},
                    "gamePort": 2302,
                    "mods": [{"steamWorkshopId": "111"}],
                }
            ]
        }
        service._dzsa_cache_time = time.time()
        result = await service._fetch_dzsa_async("9.9.9.9", 2302)
        assert result is None

    @pytest.mark.asyncio
    async def test_cache_miss_fetch_success(self, service: ModListApiService) -> None:
        payload = {
            "result": [
                {
                    "endpoint": {"ip": "1.2.3.4", "port": 27015},
                    "gamePort": 2302,
                    "mods": [{"steamWorkshopId": "333"}],
                }
            ]
        }
        with patch("aiohttp.ClientSession", return_value=_session(_resp(200, payload))):
            result = await service._fetch_dzsa_async("1.2.3.4", 2302)
        assert result == ["333"]
        assert service._dzsa_cache is not None

    @pytest.mark.asyncio
    async def test_port_conversion_fallback(self, service: ModListApiService) -> None:
        service._dzsa_cache = {
            "result": [
                {
                    "endpoint": {"ip": "1.2.3.4", "port": 2302},
                    "gamePort": "not-an-int",
                    "mods": [{"steamWorkshopId": "999"}],
                }
            ]
        }
        service._dzsa_cache_time = time.time()
        assert await service._fetch_dzsa_async("1.2.3.4", 2302) == ["999"]

    @pytest.mark.asyncio
    async def test_http_error_raises_api(self, service: ModListApiService) -> None:
        with (
            patch(
                "aiohttp.ClientSession",
                return_value=_session(
                    get_side_effects=[_cm(_resp(404)), _cm(_resp(404))]
                ),
            ),
            pytest.raises(ModQueryError) as ei,
        ):
            await service._fetch_dzsa_async("1.2.3.4", 2302)
        assert ei.value.error_type == ModQueryErrorType.API

    @pytest.mark.asyncio
    async def test_timeout_retries_then_success(
        self, service: ModListApiService
    ) -> None:
        payload = {
            "result": [
                {
                    "endpoint": {"ip": "1.2.3.4", "port": 27015},
                    "gamePort": 2302,
                    "mods": [{"steamWorkshopId": "100"}],
                }
            ]
        }
        with (
            patch(
                "aiohttp.ClientSession",
                return_value=_session(
                    get_side_effects=[
                        TimeoutError(),
                        _cm(_resp(200, payload)),
                    ]
                ),
            ),
            patch.object(time, "sleep"),
        ):
            result = await service._fetch_dzsa_async("1.2.3.4", 2302)
        assert result == ["100"]

    @pytest.mark.asyncio
    async def test_timeout_raises_after_exhaustion(
        self, service: ModListApiService
    ) -> None:
        with (
            patch(
                "aiohttp.ClientSession",
                return_value=_session(
                    get_side_effects=[TimeoutError(), TimeoutError()]
                ),
            ),
            patch.object(time, "sleep"),
            pytest.raises(ModQueryError) as ei,
        ):
            await service._fetch_dzsa_async("1.2.3.4", 2302)
        assert ei.value.error_type == ModQueryErrorType.TIMEOUT

    @pytest.mark.asyncio
    async def test_client_error_raises_network(
        self, service: ModListApiService
    ) -> None:
        with (
            patch(
                "aiohttp.ClientSession",
                return_value=_session(
                    get_side_effects=[
                        aiohttp.ClientError("boom"),
                        aiohttp.ClientError("boom"),
                    ]
                ),
            ),
            patch.object(time, "sleep"),
            pytest.raises(ModQueryError) as ei,
        ):
            await service._fetch_dzsa_async("1.2.3.4", 2302)
        assert ei.value.error_type == ModQueryErrorType.NETWORK

    @pytest.mark.asyncio
    async def test_unexpected_error_raises_unknown(
        self, service: ModListApiService
    ) -> None:
        with (
            patch(
                "aiohttp.ClientSession",
                return_value=_session(get_side_effects=[ValueError("x")]),
            ),
            pytest.raises(ModQueryError) as ei,
        ):
            await service._fetch_dzsa_async("1.2.3.4", 2302)
        assert ei.value.error_type == ModQueryErrorType.UNKNOWN


class TestFetchBMAsyncGaps:
    @pytest.mark.asyncio
    async def test_id_lookup_vanilla(self) -> None:
        bm = MagicMock()
        bm.api_key = "k"
        bm.make_request_async = AsyncMock(
            return_value={"data": [{"attributes": {"details": {}}}]}
        )
        svc = ModListApiService(MagicMock(), bm, battlemetrics_enabled=True)
        result = await svc._fetch_bm_async("1.2.3.4", 2302, battlemetrics_id="123")
        assert result == VANILLA

    @pytest.mark.asyncio
    async def test_modqueryerror_reraises_from_name_search(self) -> None:
        """Name-search path re-raises ModQueryError (508-509)."""
        bm = MagicMock()
        bm.api_key = "k"
        bm.make_request_async = AsyncMock(
            side_effect=ModQueryError("x", ModQueryErrorType.API)
        )
        svc = ModListApiService(MagicMock(), bm, battlemetrics_enabled=True)
        with pytest.raises(ModQueryError):
            await svc._fetch_bm_async("1.2.3.4", 2302, server_name="My Server")

    @pytest.mark.asyncio
    async def test_similarity_no_mods_vanilla(self) -> None:
        bm = MagicMock()
        bm.api_key = "k"
        bm.make_request_async = AsyncMock(
            return_value={
                "data": [
                    {"attributes": {"name": "My Server", "details": {"modIds": []}}}
                ]
            }
        )
        svc = ModListApiService(MagicMock(), bm, battlemetrics_enabled=True)
        result = await svc._fetch_bm_async("1.2.3.4", 2302, server_name="My Server")
        assert result == VANILLA
        assert result is VANILLA


# Residual branches for full module coverage


def test_dzsa_query_reraises_modqueryerror(service: ModListApiService) -> None:
    """query_dzsa re-raises ModQueryError from the async fetch (273)."""
    patcher = _patch_async_runtime(
        service,
        None,
        side_effect=ModQueryError("x", ModQueryErrorType.NETWORK),
    )
    try:
        with pytest.raises(ModQueryError):
            service.query_dzsa("1.2.3.4", 2302)
    finally:
        patcher.stop()


@pytest.mark.asyncio
async def test_bm_id_lookup_swallows_non_modquery_exception() -> None:
    """ID-lookup path logs and falls through on non-ModQueryError (459-460)."""
    bm = MagicMock()
    bm.api_key = "k"
    bm.make_request_async = AsyncMock(side_effect=RuntimeError("boom"))
    svc = ModListApiService(MagicMock(), bm, battlemetrics_enabled=True)
    result = await svc._fetch_bm_async("1.2.3.4", 2302, battlemetrics_id="123")
    assert result is None


@pytest.mark.asyncio
async def test_bm_exact_match_vanilla_no_mods() -> None:
    """Exact IP:port match with empty modIds returns VANILLA (484)."""
    bm = MagicMock()
    bm.api_key = "k"
    bm.make_request_async = AsyncMock(
        return_value={
            "data": [
                {
                    "attributes": {
                        "ip": "1.2.3.4",
                        "port": 2302,
                        "details": {"modIds": []},
                    }
                }
            ]
        }
    )
    svc = ModListApiService(MagicMock(), bm, battlemetrics_enabled=True)
    result = await svc._fetch_bm_async("1.2.3.4", 2302, server_name="My Server")
    assert result == VANILLA
    assert result is VANILLA


class TestFetchDZSAGaps:
    """Cover remaining guards in _fetch_dzsa_async."""

    @pytest.mark.asyncio
    async def test_oversized_response_raises_api(
        self, service: ModListApiService
    ) -> None:
        resp = _resp(200, {"result": []})
        resp.headers = {"Content-Length": str(11 * 1024 * 1024)}
        with (
            patch(
                "aiohttp.ClientSession",
                return_value=_session(resp),
            ),
            pytest.raises(ModQueryError) as ei,
        ):
            await service._fetch_dzsa_async("1.2.3.4", 2302)
        assert ei.value.error_type == ModQueryErrorType.API
        assert "too large" in str(ei.value)

    @pytest.mark.asyncio
    async def test_non_dict_data_returns_none(self, service: ModListApiService) -> None:
        with patch(
            "aiohttp.ClientSession",
            return_value=_session(_resp(200, ["not", "a", "dict"])),
        ):
            result = await service._fetch_dzsa_async("1.2.3.4", 2302)
        assert result is None

    @pytest.mark.asyncio
    async def test_result_not_list_returns_none(
        self, service: ModListApiService
    ) -> None:
        with patch(
            "aiohttp.ClientSession",
            return_value=_session(_resp(200, {"result": "oops"})),
        ):
            result = await service._fetch_dzsa_async("1.2.3.4", 2302)
        assert result is None
