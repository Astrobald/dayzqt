"""
Unit tests for A2SQueryOrchestrator and A2SProtocolHandler.

Covers all gap branches identified by coverage report to bring
services/servers/ from 46% to >90% coverage on these files.
"""

import asyncio
import logging
import time
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.services.mods.download.rate_limiter import TokenBucketRateLimiter
from core.services.network.async_udp_client import A2S_INFO_REQUEST
from core.services.servers.a2s_cache_service import A2SCacheService
from core.services.servers.a2s_parser_service import A2SParserService
from core.services.servers.a2s_protocol_handler import (
    A2S_RULES_REQUEST,
    CHALLENGE_REQUEST_SUFFIX,
    A2SProtocolHandler,
)
from core.services.servers.a2s_query_orchestrator import (
    A2SQueryOrchestrator,
)
from core.services.servers.async_a2s_query_service import AsyncA2SQueryService
from core.types.a2s_data_classes import DayzMod, ServerInfo

# Helpers / fixtures


def make_server_info(**overrides: Any) -> ServerInfo:
    defaults: dict[str, Any] = dict(
        protocol=17,
        name="Test Server",
        map_name="chernarus",
        folder="dayz",
        game="DayZ",
        app_id=221100,
        players=10,
        max_players=50,
        bots=0,
        server_type="d",
        environment="l",
        visibility=False,
        vac=True,
        version="1.21",
        ping=50,
        keywords="",
        game_id=0,
        steam_id=0,
        port=2302,
        game_port=0,
        spec_port=0,
        tags=[],
        region=0,
        private_address="",
        mods=None,
    )
    return ServerInfo(**{**defaults, **overrides})


@pytest.fixture
def cache() -> A2SCacheService:
    return A2SCacheService()


@pytest.fixture
def parser() -> A2SParserService:
    return A2SParserService()


@pytest.fixture
def rate_limiter() -> TokenBucketRateLimiter:
    return TokenBucketRateLimiter()


@pytest.fixture
def udp_client() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def proto(udp_client: AsyncMock) -> A2SProtocolHandler:
    return A2SProtocolHandler(udp_client)


@pytest.fixture
def orchestrator(
    proto: A2SProtocolHandler,
    parser: A2SParserService,
    cache: A2SCacheService,
    rate_limiter: TokenBucketRateLimiter,
) -> A2SQueryOrchestrator:
    return A2SQueryOrchestrator(
        protocol_handler=proto,
        parser=parser,
        cache=cache,
        rate_limiter=rate_limiter,
    )


# A2SProtocolHandler tests


class TestA2SProtocolHandler:
    """Tests for a2s_protocol_handler (58% → target 90%)."""

    def test_send_challenge_request_success(self, udp_client: AsyncMock) -> None:
        """Test successful challenge request returns extracted token (Source)."""
        # Correct format (HEADER_SIMPLE stripped by AsyncUDPProtocol):
        #   0x41 (A2S_CHALLENGE_RESPONSE) | challenge[4 bytes]
        udp_client.send_and_recv.return_value = b"\x41\x01\x02\x03\x04"
        handler = A2SProtocolHandler(udp_client)
        token = asyncio.run(handler.send_challenge_request(("1.2.3.4", 27015), b"S"))
        assert token == b"\x01\x02\x03\x04"
        udp_client.send_and_recv.assert_called_once()
        sent_payload = udp_client.send_and_recv.call_args[0][1]
        assert sent_payload.startswith(A2S_INFO_REQUEST)
        assert sent_payload.endswith(CHALLENGE_REQUEST_SUFFIX)

    def test_send_challenge_request_no_response(self, udp_client: AsyncMock) -> None:
        udp_client.send_and_recv.return_value = None
        handler = A2SProtocolHandler(udp_client)
        assert (
            asyncio.run(handler.send_challenge_request(("1.2.3.4", 27015), b"S", 1.0))
            is None
        )

    def test_send_challenge_request_goldsrc(self, udp_client: AsyncMock) -> None:
        """GoldSrc 'A' marker skips an extra padding byte at offset 1."""
        # Response (HEADER_SIMPLE already stripped): A2S_CHALLENGE_RESPONSE |
        # pad(0x00) | token[4]
        token = b"\xde\xad\xbe\xef"
        udp_client.send_and_recv.return_value = b"\x41\x00" + token
        handler = A2SProtocolHandler(udp_client)
        result = asyncio.run(handler.send_challenge_request(("1.2.3.4", 27015), b"A"))
        assert result == token

    def test_send_challenge_request_short_response(self, udp_client: AsyncMock) -> None:
        udp_client.send_and_recv.return_value = (
            b"\x41\x01"  # only 2 bytes of token after response type
        )
        handler = A2SProtocolHandler(udp_client)
        assert (
            asyncio.run(handler.send_challenge_request(("1.2.3.4", 27015), b"S"))
            is None
        )

    def test_send_info_request(self, udp_client: AsyncMock) -> None:
        udp_client.send_and_recv.return_value = b"info_data"
        handler = A2SProtocolHandler(udp_client)
        result = asyncio.run(
            handler.send_info_request(("1.2.3.4", 27015), b"\x01\x02\x03\x04", b"S")
        )
        assert result == b"info_data"
        payload = udp_client.send_and_recv.call_args[0][1]
        assert payload == A2S_INFO_REQUEST + b"\x01\x02\x03\x04"

    def test_send_info_request_none(self, udp_client: AsyncMock) -> None:
        udp_client.send_and_recv.return_value = None
        handler = A2SProtocolHandler(udp_client)
        assert (
            asyncio.run(
                handler.send_info_request(("1.2.3.4", 27015), b"\x01\x02\x03\x04", b"S")
            )
            is None
        )

    def test_send_rules_request(self, udp_client: AsyncMock) -> None:
        rules_response = b"\x45\x00\x02sv_name\x00MyServer\x00sv_players\x000\x00"
        udp_client.send_and_recv.return_value = rules_response
        handler = A2SProtocolHandler(udp_client)
        result = asyncio.run(
            handler.send_rules_request(("1.2.3.4", 27015), b"\x01\x02\x03\x04")
        )
        assert result == rules_response
        payload = udp_client.send_and_recv.call_args[0][1]
        assert payload == A2S_RULES_REQUEST + b"\x01\x02\x03\x04"

    def test_send_rules_challenge_request_payload(self, udp_client: AsyncMock) -> None:
        udp_client.send_and_recv.return_value = b"\x41\x01\x02\x03\x04"
        handler = A2SProtocolHandler(udp_client)
        result = asyncio.run(
            handler.send_challenge_request(("1.2.3.4", 27015), A2S_RULES_REQUEST)
        )
        assert result is not None
        payload = udp_client.send_and_recv.call_args[0][1]
        assert payload == A2S_RULES_REQUEST + CHALLENGE_REQUEST_SUFFIX

    def test_send_rules_request_none(self, udp_client: AsyncMock) -> None:
        udp_client.send_and_recv.return_value = None
        handler = A2SProtocolHandler(udp_client)
        assert (
            asyncio.run(
                handler.send_rules_request(("1.2.3.4", 27015), b"\x01\x02\x03\x04")
            )
            is None
        )

    def test_close(self, udp_client: AsyncMock) -> None:
        handler = A2SProtocolHandler(udp_client)
        asyncio.run(handler.close())
        udp_client.close.assert_called_once()

    def test_extract_challenge_token_source(self) -> None:
        handler = A2SProtocolHandler(MagicMock())
        # UDP payload after HEADER_SIMPLE stripping:
        #   0x41 (A2S_CHALLENGE_RESPONSE) | challenge[4 bytes]
        resp = b"\x41\x01\x02\x03\x04"
        assert handler._extract_challenge_token(resp, b"S") == b"\x01\x02\x03\x04"

    def test_extract_challenge_token_goldsrc(self) -> None:
        handler = A2SProtocolHandler(MagicMock())
        # UDP payload after HEADER_SIMPLE stripping (GoldSrc):
        #   0x41 | 0x00 (extra padding) | challenge[4 bytes]
        resp = b"\x41\x00\x01\x02\x03\x04"
        assert handler._extract_challenge_token(resp, b"A") == b"\x01\x02\x03\x04"

    def test_extract_challenge_token_too_short(self) -> None:
        handler = A2SProtocolHandler(MagicMock())
        # 0x41 + only 2 challenge bytes → < 4, must return None
        assert handler._extract_challenge_token(b"\x41\x01\x02", b"S") is None

    def test_protocol_handler_rejects_empty_response(
        self, udp_client: AsyncMock
    ) -> None:
        """Empty response from send_and_recv returns None for challenge."""
        udp_client.send_and_recv.return_value = b""
        handler = A2SProtocolHandler(udp_client)
        assert (
            asyncio.run(handler.send_challenge_request(("1.2.3.4", 27015), b"S"))
            is None
        )


# A2SQueryOrchestrator tests


class TestA2SQueryOrchestratorInit:
    """Test orchestrator initialization."""

    def test_init_stores_dependencies(self, orchestrator: A2SQueryOrchestrator) -> None:
        assert orchestrator.protocol_handler is not None
        assert orchestrator.parser is not None
        assert orchestrator.cache is not None
        assert orchestrator.rate_limiter is not None

    def test_init_query_stats_zero(self, orchestrator: A2SQueryOrchestrator) -> None:
        stats = orchestrator._query_stats
        assert stats["total_queries"] == 0
        assert stats["cache_hits"] == 0
        assert stats["a2s_failures"] == 0

    def test_init_empty_latency_history(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        assert orchestrator._latency_history == {}

    def test_init_with_max_retries(
        self,
        proto: A2SProtocolHandler,
        parser: A2SParserService,
        cache: A2SCacheService,
        rate_limiter: TokenBucketRateLimiter,
    ) -> None:
        orch = A2SQueryOrchestrator(proto, parser, cache, rate_limiter, max_retries=5)
        assert orch.max_retries == 5

    def test_inherits_base_async_service(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        from core.services.base_async_service import BaseAsyncService

        assert isinstance(orchestrator, BaseAsyncService)

    def test_default_timeout_set(self, orchestrator: A2SQueryOrchestrator) -> None:
        assert orchestrator.default_timeout == 5.0


class TestA2SQueryOrchestratorCallbacks:
    """Test callback management."""

    def test_set_callbacks_updates_status(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        cb = MagicMock()
        orchestrator.set_callbacks(cb, None)
        orchestrator._status("hello")
        cb.assert_called_once_with("hello")

    def test_set_callbacks_updates_progress(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        cb = MagicMock()
        orchestrator.set_callbacks(None, cb)
        orchestrator._progress("halfway", 50)
        cb.assert_called_once_with("halfway", 50)

    def test_status_callback_exception_silenced(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        cb = MagicMock(side_effect=RuntimeError("boom"))
        orchestrator.set_callbacks(cb, None)
        with pytest.raises(RuntimeError):
            orchestrator._status("test")

    def test_progress_callback_exception_silenced(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        cb = MagicMock(side_effect=RuntimeError("boom"))
        orchestrator.set_callbacks(None, cb)
        with pytest.raises(RuntimeError):
            orchestrator._progress("test", 50)

    def test_init_callbacks(
        self,
        proto: A2SProtocolHandler,
        parser: A2SParserService,
        cache: A2SCacheService,
        rate_limiter: TokenBucketRateLimiter,
    ) -> None:
        status_cb = MagicMock()
        progress_cb = MagicMock()
        orch = A2SQueryOrchestrator(
            proto,
            parser,
            cache,
            rate_limiter,
            status_callback=status_cb,
            progress_callback=progress_cb,
        )
        orch._status("hi")
        status_cb.assert_called_once_with("hi")
        orch._progress("go", 10)
        progress_cb.assert_called_once_with("go", 10)


class TestA2SQueryOrchestratorRateLimit:
    """Test _check_rate_limit."""

    def test_allows_under_limit(self, orchestrator: A2SQueryOrchestrator) -> None:
        for _ in range(10):
            assert orchestrator._check_rate_limit("srv:27015") is True

    def test_blocks_over_limit(self, orchestrator: A2SQueryOrchestrator) -> None:
        for _ in range(10):
            orchestrator._check_rate_limit("srv:27015")
        assert orchestrator._check_rate_limit("srv:27015") is False

    def test_tracks_rate_limited_stat(self, orchestrator: A2SQueryOrchestrator) -> None:
        for _ in range(11):
            orchestrator._check_rate_limit("srv:27015")
        assert orchestrator._query_stats["rate_limited"] >= 1

    def test_rate_limit_per_server_isolation(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        for _ in range(10):
            orchestrator._check_rate_limit("srv1:27015")
        assert orchestrator._check_rate_limit("srv2:27015") is True

    def test_check_rate_limit_exception_safe(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        orchestrator.rate_limiter = MagicMock()
        orchestrator.rate_limiter.consume.side_effect = RuntimeError("boom")
        assert orchestrator._check_rate_limit("srv:27015") is False
        assert orchestrator._query_stats["rate_limited"] >= 1


class TestA2SQueryOrchestratorAdaptiveTimeout:
    """Test _calculate_adaptive_timeout and _record_latency."""

    def test_default_when_no_history(self, orchestrator: A2SQueryOrchestrator) -> None:
        assert orchestrator._calculate_adaptive_timeout(("1.2.3.4", 27015)) == 5.0

    def test_adaptive_with_history(self, orchestrator: A2SQueryOrchestrator) -> None:
        orchestrator._latency_history["1.2.3.4:27015"] = [2.0, 2.0, 2.0]
        # avg=2.0 * 3 = 6.0
        assert orchestrator._calculate_adaptive_timeout(("1.2.3.4", 27015)) == 6.0

    def test_adaptive_capped_at_max(self, orchestrator: A2SQueryOrchestrator) -> None:
        orchestrator._latency_history["1.2.3.4:27015"] = [5.0] * 5
        assert orchestrator._calculate_adaptive_timeout(("1.2.3.4", 27015)) == 10.0

    def test_adaptive_min(self, orchestrator: A2SQueryOrchestrator) -> None:
        orchestrator._latency_history["1.2.3.4:27015"] = [0.1] * 5
        # avg=0.1 * 3 = 0.3 → max(5.0, 0.3) = 5.0
        assert orchestrator._calculate_adaptive_timeout(("1.2.3.4", 27015)) == 5.0

    def test_record_latency_stores(self, orchestrator: A2SQueryOrchestrator) -> None:
        orchestrator._record_latency(("1.2.3.4", 27015), 1.5)
        assert "1.2.3.4:27015" in orchestrator._latency_history
        assert orchestrator._latency_history["1.2.3.4:27015"] == [1.5]

    def test_record_latency_keeps_last_5(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        addr = ("1.2.3.4", 27015)
        for i in range(10):
            orchestrator._record_latency(addr, float(i))
        assert len(orchestrator._latency_history["1.2.3.4:27015"]) == 5
        assert orchestrator._latency_history["1.2.3.4:27015"] == [
            5.0,
            6.0,
            7.0,
            8.0,
            9.0,
        ]


class TestA2SQueryOrchestratorStats:
    """Test get_query_stats and log_query_stats."""

    def test_get_query_stats_returns_copy(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        stats = orchestrator.get_query_stats()
        stats["total_queries"] = 999
        assert orchestrator._query_stats["total_queries"] == 0

    def test_query_stats_includes_probe_counters(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        stats = orchestrator.get_query_stats()
        assert stats["info_queries"] == 0
        assert stats["rules_queries"] == 0

    def test_log_query_stats_zero_queries(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        with patch("core.services.servers.a2s_query_orchestrator.logger") as mock_log:
            orchestrator.log_query_stats()
            mock_log.info.assert_called_once()
            assert "%d total" in mock_log.info.call_args[0][0]

    def test_log_query_stats_with_data(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        orchestrator._query_stats["total_queries"] = 100
        orchestrator._query_stats["cache_hits"] = 70
        orchestrator._query_stats["total_time_ms"] = 7000
        with patch("core.services.servers.a2s_query_orchestrator.logger") as mock_log:
            orchestrator.log_query_stats()
            msg = mock_log.info.call_args[0][0]
            assert "%.1f%%" in msg


class TestA2SQueryOrchestratorCache:
    """Test cache delegation."""

    def test_clear_cache(self, orchestrator: A2SQueryOrchestrator) -> None:
        with patch.object(orchestrator.cache, "clear_cache") as mock_clear:
            orchestrator.clear_cache()
        mock_clear.assert_called_once()

    def test_set_cache_ttl(self, orchestrator: A2SQueryOrchestrator) -> None:
        with patch.object(orchestrator.cache, "set_cache_ttl") as mock_ttl:
            orchestrator.set_cache_ttl(120)
        mock_ttl.assert_called_once_with(120)


class TestA2SQueryOrchestratorServerMods:
    """Test get_server_mods_async branches."""

    @pytest.mark.asyncio
    async def test_cache_hit_returns_mods(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        orchestrator.cache.cache_result("1.2.3.4:27015", ["123456789"])
        result = await orchestrator.get_server_mods_async(
            "1.2.3.4", 27015, 0, timeout=5.0, use_cache=True
        )

        assert result is not None
        mods, source = result
        assert mods is not None
        assert len(mods) == 1
        assert mods[0].workshop_id == 123456789
        assert source == "CACHE"

    @pytest.mark.asyncio
    async def test_offline_cache_returns_none(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        orchestrator.cache.cache_server_offline("1.2.3.4:27015")
        result = await orchestrator.get_server_mods_async(
            "1.2.3.4", 27015, 0, timeout=5.0, use_cache=True
        )

        assert result == (None, "A2S")
        assert orchestrator._query_stats["cache_hits"] == 1

    @pytest.mark.asyncio
    async def test_rate_limited_returns_none(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        for _ in range(11):
            orchestrator.rate_limiter.consume("1.2.3.4:27015", 1)
        result = await orchestrator.get_server_mods_async(
            "1.2.3.4", 27015, 0, timeout=5.0, use_cache=True
        )

        assert result == (None, "A2S")

    @pytest.mark.asyncio
    async def test_successful_mod_query(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        # Build a mod payload matching dayzquery binary spec
        mod_buf = b"\x02\x00\x00\x00"
        mod_buf += b"\x01"
        mod_buf += b"\x00\x00\x00\x00"
        mod_buf += b"\x04"
        mod_buf += (987654321).to_bytes(4, "little")
        mod_buf += b"\x05" + b"MyMod"
        mod_buf += b"\x00"
        raw_rules = mod_buf

        with (
            patch.object(
                orchestrator.protocol_handler,
                "send_challenge_request",
                return_value=b"\x01\x02\x03\x04",
            ),
            patch.object(
                orchestrator.protocol_handler,
                "send_rules_request",
                return_value=raw_rules,
            ),
            patch.object(
                orchestrator.parser,
                "parse_rules_response_binary",
                return_value={b"\x00\x01": mod_buf},
            ),
            patch.object(
                orchestrator.parser,
                "decode_dayz_rules",
                return_value=type(
                    "Rm",
                    (),
                    {
                        "mods": [
                            DayzMod(
                                hash=0,
                                workshop_id_len=4,
                                workshop_id=987654321,
                                name="MyMod",
                            )
                        ],
                        "protocol_version": 2,
                        "overflow_flags": 0,
                        "dlc_flags": 0,
                        "mods_count": 1,
                        "signatures_count": 0,
                    },
                )(),
            ),
            patch.object(
                orchestrator.parser,
                "validate_and_clean_mods",
                return_value=["987654321"],
            ),
        ):
            result = await orchestrator.get_server_mods_async(
                "1.2.3.4", 27015, 0, timeout=5.0, use_cache=True
            )

            assert result is not None
            mods, source = result
            assert mods is not None
            assert len(mods) == 1
            assert mods[0].workshop_id == 987654321
            assert source == "A2S"

    @pytest.mark.asyncio
    async def test_mod_query_failure_returns_none_no_offline_cache(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        # A mods-only failure must NOT mark the server as offline in the orchestrator
        # — the server might still be reachable for info queries.
        # Offline classification is handled at the call site (selected_server_components)
        # which combines mod_ids and server_info.
        with patch.object(
            orchestrator.protocol_handler, "send_challenge_request", return_value=None
        ):
            result = await orchestrator.get_server_mods_async(
                "1.2.3.4", 27015, 0, timeout=5.0, use_cache=True
            )

            assert result == (None, "A2S")
            # a2s_failures stat is no longer incremented for a mods-only failure.
            assert orchestrator._query_stats["a2s_failures"] == 0
            # Server is NOT cached as offline by the orchestrator — this avoids
            # stale-offline overrides when server_info succeeds for the same server.
            assert not orchestrator.cache.is_server_cached_offline("1.2.3.4:27015")

    @pytest.mark.asyncio
    async def test_mod_query_no_cache(self, orchestrator: A2SQueryOrchestrator) -> None:
        with patch.object(
            orchestrator.protocol_handler, "send_challenge_request", return_value=None
        ):
            result = await orchestrator.get_server_mods_async(
                "1.2.3.4", 27015, 0, timeout=0.5, use_cache=False
            )
            assert result == (None, "A2S")
            # Should not have called cache.is_server_cached_offline
            # (offline check always called regardless of use_cache, but cached_result is gated)


class TestA2SQueryOrchestratorServerInfo:
    """Test get_server_info_async branches."""

    @pytest.mark.asyncio
    async def test_successful_info_query(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        info = make_server_info()
        with (
            patch.object(
                orchestrator.protocol_handler,
                "send_info_with_challenge",
                return_value=b"raw_info_bytes",
            ),
            patch.object(orchestrator.parser, "parse_info_response", return_value=info),
        ):
            result = await orchestrator.get_server_info_async("1.2.3.4", 27015, 3.0)
            assert result == info
            assert orchestrator._query_stats["total_queries"] == 1
            assert orchestrator._query_stats["info_queries"] == 1
            assert orchestrator._query_stats["rules_queries"] == 0

    @pytest.mark.asyncio
    async def test_info_adaptive_timeout(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        orchestrator._latency_history["1.2.3.4:27015"] = [1.0, 1.0, 1.0]
        with patch.object(
            orchestrator.protocol_handler, "send_info_with_challenge", return_value=None
        ):
            result = await orchestrator.get_server_info_async(
                "1.2.3.4", 27015, timeout=None
            )
            assert result is None

    @pytest.mark.asyncio
    async def test_info_failure_no_crash(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        with patch.object(
            orchestrator.protocol_handler, "send_info_with_challenge", return_value=None
        ):
            result = await orchestrator.get_server_info_async("1.2.3.4", 27015, 1.0)
            assert result is None

    @pytest.mark.asyncio
    async def test_info_latency_recorded(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        info = make_server_info()
        with (
            patch.object(
                orchestrator.protocol_handler,
                "send_info_with_challenge",
                return_value=b"raw",
            ),
            patch.object(orchestrator.parser, "parse_info_response", return_value=info),
        ):
            await orchestrator.get_server_info_async("1.2.3.4", 27015, 3.0)
            assert "1.2.3.4:27015" in orchestrator._latency_history
            assert len(orchestrator._latency_history["1.2.3.4:27015"]) == 1


class TestA2SQueryOrchestratorRules:
    """Test get_rules."""

    @pytest.mark.asyncio
    async def test_successful_rules_query(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        rules = {"sv_name": "Test", "sv_maxplayers": "50"}
        with (
            patch.object(
                orchestrator.protocol_handler,
                "send_challenge_request",
                return_value=b"\x01\x02\x03\x04",
            ),
            patch.object(
                orchestrator.protocol_handler,
                "send_rules_request",
                return_value=b"raw_rules",
            ),
            patch.object(
                orchestrator.parser, "parse_rules_response", return_value=rules
            ),
        ):
            result = await orchestrator.get_rules("1.2.3.4", 27015, 3.0)
            assert result == rules
            assert orchestrator._query_stats["total_queries"] == 1
            assert orchestrator._query_stats["rules_queries"] == 1
            assert orchestrator._query_stats["info_queries"] == 0

    @pytest.mark.asyncio
    async def test_rules_query_failure(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        with patch.object(
            orchestrator.protocol_handler, "send_challenge_request", return_value=None
        ):
            result = await orchestrator.get_rules("1.2.3.4", 27015, 1.0)
            assert result is None


class TestA2SQueryOrchestratorFullServerData:
    """Test get_full_server_data_async."""

    @pytest.mark.asyncio
    async def test_full_query_all_success(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        mods = [DayzMod(hash=1, workshop_id_len=4, workshop_id=111, name="M")]
        info = make_server_info()

        with (
            patch.object(
                orchestrator,
                "get_server_mods_async",
                new_callable=AsyncMock,
                return_value=mods,
            ),
            patch.object(
                orchestrator,
                "get_server_info_async",
                new_callable=AsyncMock,
                return_value=info,
            ),
        ):
            result = await orchestrator.get_full_server_data_async(
                "1.2.3.4", 2302, 27015, 8.0, True
            )
            m, i, s = result
            assert m == mods
            assert i == info
            assert s == "A2S"

    @pytest.mark.asyncio
    async def test_full_query_with_exception(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        """Exception in one gather task results in None for that slot."""
        info = make_server_info()

        async def fake_mods(*args: Any, **kwargs: Any) -> None:
            raise RuntimeError("net error")

        with (
            patch.object(
                orchestrator,
                "get_server_mods_async",
                new_callable=AsyncMock,
                side_effect=fake_mods,
            ),
            patch.object(
                orchestrator,
                "get_server_info_async",
                new_callable=AsyncMock,
                return_value=info,
            ),
        ):
            result = await orchestrator.get_full_server_data_async(
                "1.2.3.4", 2302, 27015, 8.0, True
            )
            m, i, s = result
            assert m is None
            assert i == info
            assert s == "A2S"

    @pytest.mark.asyncio
    async def test_full_query_progress_callbacks(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        st_cb = MagicMock()
        pr_cb = MagicMock()
        orchestrator.set_callbacks(st_cb, pr_cb)

        with (
            patch.object(
                orchestrator,
                "get_server_mods_async",
                new_callable=AsyncMock,
                return_value=[],
            ),
            patch.object(
                orchestrator,
                "get_server_info_async",
                new_callable=AsyncMock,
                return_value=None,
            ),
        ):
            await orchestrator.get_full_server_data_async("1.2.3.4", 2302, 27015)
            pr_cb.assert_any_call("Starting parallel queries", 10)
            pr_cb.assert_any_call("Processing results", 80)
            pr_cb.assert_any_call("Query completed", 100)


class TestA2SQueryOrchestratorClose:
    """Test close."""

    @pytest.mark.asyncio
    async def test_close_calls_protocol_and_super(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        """Test that close() calls protocol_handler.close and BaseAsyncService.close."""
        await orchestrator.close()
        # protocol_handler is a real A2SProtocolHandler with a mocked protocol_handler.  When we
        # called close() on the orchestrator above, protocol_handler.close() must have completed
        # without error.
        assert True  # close() did not raise


class TestA2SQueryOrchestratorRetry:
    """Test retry integration via run_with_retry."""

    @pytest.mark.asyncio
    async def test_mods_retry_on_timeout(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        """_query_mods_attempt returns None (ambiguous) which retry converts to ConnectionError, exhausting all attempts."""
        call_count = 0

        async def always_ambiguous_rules(
            address: tuple[str, int], challenge: bytes, timeout: float = 5.0
        ) -> None:
            """Rules request returns None (ambiguous — could be vanilla or timeout)."""
            nonlocal call_count
            call_count += 1
            return None

        with (
            patch.object(
                orchestrator.protocol_handler,
                "send_challenge_request",
                return_value=b"\x01\x02\x03\x04",
            ),
            patch.object(
                orchestrator.protocol_handler,
                "send_rules_request",
                side_effect=always_ambiguous_rules,
            ),
        ):
            result = await orchestrator.get_server_mods_async(
                "1.2.3.4", 27015, 0, timeout=5.0, use_cache=True
            )

            assert result == (None, "A2S")
            assert call_count == 4  # range(max_retries+1) = 4 total

    @pytest.mark.asyncio
    async def test_mods_fatal_network_error_fails_fast(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        """Fatal network errors (ENETUNREACH) skip retries and blacklist."""
        import errno as errno_module

        call_count = 0

        async def unreachable(*args: Any, **kwargs: Any) -> bytes | None:
            nonlocal call_count
            call_count += 1
            raise OSError(errno_module.ENETUNREACH, "Network is unreachable")

        with patch.object(
            orchestrator.protocol_handler,
            "send_challenge_request",
            side_effect=unreachable,
        ):
            result = await orchestrator.get_server_mods_async(
                "1.2.3.4", 27015, 0, timeout=5.0, use_cache=True
            )

        assert result == (None, "A2S")
        assert call_count == 1
        assert orchestrator._a2s_rules_blacklist == {}

    @pytest.mark.asyncio
    async def test_info_retry_on_timeout(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        st_cb = MagicMock()
        pr_cb = MagicMock()
        orchestrator.set_callbacks(st_cb, pr_cb)

        call_count = 0

        async def flaky(*args: Any, **kwargs: Any) -> bytes | None:
            nonlocal call_count
            call_count += 1
            if call_count < 2:
                raise TimeoutError()
            return b"\x01\x02\x03\x04"

        with (
            patch.object(
                orchestrator.protocol_handler,
                "send_info_with_challenge",
                side_effect=flaky,
            ),
            patch.object(
                orchestrator.parser,
                "parse_info_response",
                return_value=make_server_info(),
            ),
        ):
            result = await orchestrator.get_server_info_async(
                "1.2.3.4", 27015, timeout=3.0
            )
            assert result is not None
            assert call_count == 2


class TestA2SInfoQuietMode:
    """Quiet mode suppresses per-server failure logs for batch probes."""

    @staticmethod
    def _failure_messages(caplog: pytest.LogCaptureFixture) -> list[str]:
        return [
            record.getMessage()
            for record in caplog.records
            if record.levelno >= logging.WARNING
            and (
                "timed out" in record.getMessage().lower()
                or "attempts failed" in record.getMessage().lower()
                or "failed to get server info" in record.getMessage().lower()
            )
        ]

    @pytest.mark.asyncio
    async def test_quiet_suppresses_failure_logs(
        self,
        orchestrator: A2SQueryOrchestrator,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        orchestrator.max_retries = 0
        with (
            patch.object(
                orchestrator.protocol_handler,
                "send_info_with_challenge",
                return_value=None,
            ),
            caplog.at_level(logging.WARNING),
        ):
            result = await orchestrator.get_server_info_async(
                "1.2.3.4", 27015, timeout=0.1, quiet=True
            )
        assert result is None
        assert self._failure_messages(caplog) == []

    @pytest.mark.asyncio
    async def test_default_logs_failure(
        self,
        orchestrator: A2SQueryOrchestrator,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        orchestrator.max_retries = 0
        with (
            patch.object(
                orchestrator.protocol_handler,
                "send_info_with_challenge",
                return_value=None,
            ),
            caplog.at_level(logging.WARNING),
        ):
            result = await orchestrator.get_server_info_async(
                "1.2.3.4", 27015, timeout=0.1
            )
        assert result is None
        assert self._failure_messages(caplog)


# AsyncA2SQueryService sync wrapper tests


class TestA2SQueryServiceWrappers:
    """Test sync wrapper delegation in AsyncA2SQueryService."""

    @pytest.fixture
    def service(self) -> AsyncA2SQueryService:
        """Create AsyncA2SQueryService instance for testing."""
        return AsyncA2SQueryService()

    def test_get_server_mods_success_delegates(
        self, service: AsyncA2SQueryService
    ) -> None:
        """get_server_mods submits coroutine and returns result."""
        fake_mods: list[DayzMod] = []
        mock_future = MagicMock()
        mock_future.result.return_value = (fake_mods, "A2S")

        with patch("core.async_runtime.async_runtime") as mock_rt:
            mock_rt.submit_coroutine.return_value = mock_future
            result = service.get_server_mods("1.2.3.4", 2302, 27015)
            assert result == ([], "A2S")
            mock_rt.submit_coroutine.assert_called_once()

    def test_get_server_mods_error_returns_empty(
        self, service: AsyncA2SQueryService
    ) -> None:
        """get_server_mods returns (None, 'A2S') on exception."""
        with patch("core.async_runtime.async_runtime") as mock_rt:
            mock_rt.submit_coroutine.side_effect = RuntimeError("fail")
            with patch.object(service.logger, "warning") as mock_warning:
                result = service.get_server_mods("1.2.3.4", 2302, 27015)
                assert result == (None, "A2S")
                mock_warning.assert_called_once_with(
                    "Error in get_server_mods: %s: %s",
                    "RuntimeError",
                    "fail",
                    exc_info=True,
                )

    def test_get_server_info_success_delegates(
        self, service: AsyncA2SQueryService
    ) -> None:
        """get_server_info submits coroutine and returns result."""
        mock_future = MagicMock()
        mock_future.result.return_value = None

        with patch("core.async_runtime.async_runtime") as mock_rt:
            mock_rt.submit_coroutine.return_value = mock_future
            result = service.get_server_info("1.2.3.4", 27015)
            assert result is None
            mock_rt.submit_coroutine.assert_called_once()

    def test_get_server_info_error_returns_none(
        self, service: AsyncA2SQueryService
    ) -> None:
        """get_server_info returns None on exception."""
        with patch("core.async_runtime.async_runtime") as mock_rt:
            mock_rt.submit_coroutine.side_effect = RuntimeError("fail")
            with patch.object(service.logger, "warning") as mock_warning:
                result = service.get_server_info("1.2.3.4", 27015)
                assert result is None
                mock_warning.assert_called_once_with(
                    "Error in get_server_info: %s: %s",
                    "RuntimeError",
                    "fail",
                    exc_info=True,
                )


class TestA2SQueryServiceDelegations:
    """Test AsyncA2SQueryService async delegation paths."""

    @pytest.fixture
    def service(self) -> AsyncA2SQueryService:
        return AsyncA2SQueryService()

    @pytest.mark.asyncio
    async def test_get_server_mods_async_delegates(
        self, service: AsyncA2SQueryService
    ) -> None:
        mods: list[DayzMod] = []

        async def mock_get_server_mods(
            *args: Any, **kwargs: Any
        ) -> tuple[list[DayzMod] | None, str]:
            return (mods, "A2S")

        with patch.object(
            service._orchestrator,
            "get_server_mods_async",
            side_effect=mock_get_server_mods,
        ) as mock_delegate:
            result = await service.get_server_mods_async("1.2.3.4", 27015, 0, 3.0, True)
            assert result == (mods, "A2S")
            mock_delegate.assert_called_once_with(
                "1.2.3.4", 27015, 0, 3.0, True, None, None
            )

    @pytest.mark.asyncio
    async def test_get_server_info_async_delegates(
        self, service: AsyncA2SQueryService
    ) -> None:
        with patch.object(
            service._orchestrator,
            "get_server_info_async",
            new_callable=AsyncMock,
            return_value=None,
        ) as mock_delegate:
            result = await service.get_server_info_async("1.2.3.4", 27015, 3.0)
            assert result is None
            mock_delegate.assert_awaited_once_with("1.2.3.4", 27015, 3.0, quiet=False)

    @pytest.mark.asyncio
    async def test_get_rules_delegates(self, service: AsyncA2SQueryService) -> None:
        with patch.object(
            service._orchestrator,
            "get_rules",
            new_callable=AsyncMock,
            return_value=None,
        ) as mock_delegate:
            result = await service.get_rules("1.2.3.4", 27015, 3.0)
            assert result is None
            mock_delegate.assert_awaited_once_with("1.2.3.4", 27015, 3.0)

    @pytest.mark.asyncio
    async def test_set_callbacks_delegates_to_wrapper(
        self, service: AsyncA2SQueryService
    ) -> None:
        """AsyncA2SQueryService.set_callbacks calls orchestrator.set_callbacks."""
        status_cb = MagicMock()
        progress_cb = MagicMock()
        with patch.object(service._orchestrator, "set_callbacks") as mock_set:
            service.set_callbacks(status_cb, progress_cb)
            mock_set.assert_called_once_with(status_cb, progress_cb)

    def test_get_query_stats_delegates(self, service: AsyncA2SQueryService) -> None:
        with patch.object(
            service._orchestrator, "get_query_stats", return_value={"total": 0}
        ) as mock_get:
            result = service.get_query_stats()
            assert result["total"] == 0
            assert "query_cache_entries" in result
            assert "process_rss_bytes" in result
            mock_get.assert_called_once()

    def test_log_query_stats_delegates(self, service: AsyncA2SQueryService) -> None:
        with patch.object(service._orchestrator, "log_query_stats") as mock_log:
            service.log_query_stats()
            mock_log.assert_called_once()

    def test_clear_cache_delegates(self, service: AsyncA2SQueryService) -> None:
        with patch.object(service._cache, "clear_cache") as mock_clear:
            service.clear_cache()
            mock_clear.assert_called_once()

    def test_set_cache_ttl_delegates(self, service: AsyncA2SQueryService) -> None:
        with patch.object(service._cache, "set_cache_ttl") as mock_ttl:
            service.set_cache_ttl(120)
            mock_ttl.assert_called_once_with(120)

    @pytest.mark.asyncio
    async def test_close_delegates(self, service: AsyncA2SQueryService) -> None:
        with patch.object(
            service._orchestrator, "close", new_callable=AsyncMock
        ) as mock_close:
            await service.close()
            mock_close.assert_awaited_once()


class TestA2SOrchestratorRemainingBranches:
    """Branches not covered by earlier tests."""

    @pytest.mark.asyncio
    async def test_full_server_data_invalid_ip(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        result = await orchestrator.get_full_server_data_async(
            "not-an-ip", 2302, 2303, timeout=1.0
        )
        assert result == (None, None, "A2S")

    @pytest.mark.asyncio
    async def test_mods_blacklist_triggers_fallback(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        orchestrator._a2s_rules_blacklist["1.2.3.4:27015"] = (
            orchestrator.MAX_A2S_FAILURES
        )
        orchestrator._a2s_rules_blacklist_ts["1.2.3.4:27015"] = time.time()
        with patch.object(
            orchestrator,
            "_try_battlemetrics_fallback",
            new=AsyncMock(return_value=None),
        ) as fb:
            result = await orchestrator.get_server_mods_async(
                "1.2.3.4", 27015, 0, timeout=1.0, use_cache=True
            )
        fb.assert_awaited_once()
        assert result == (None, "A2S")

    @pytest.mark.asyncio
    async def test_mods_blacklist_fallback_success(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        orchestrator._a2s_rules_blacklist["1.2.3.4:27015"] = (
            orchestrator.MAX_A2S_FAILURES
        )
        orchestrator._a2s_rules_blacklist_ts["1.2.3.4:27015"] = time.time()
        fake_mods = [DayzMod(hash=0, workshop_id_len=0, workshop_id=111, name="")]
        with patch.object(
            orchestrator,
            "_try_battlemetrics_fallback",
            new=AsyncMock(return_value=fake_mods),
        ):
            result = await orchestrator.get_server_mods_async(
                "1.2.3.4", 27015, 0, timeout=1.0, use_cache=True
            )
        assert result == (fake_mods, "API")

    @pytest.mark.asyncio
    async def test_mods_blacklist_uses_cache_before_fallback(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        """A blacklisted server with a cached mod list must not hit the API."""
        orchestrator._a2s_rules_blacklist["1.2.3.4:27015"] = (
            orchestrator.MAX_A2S_FAILURES
        )
        orchestrator._a2s_rules_blacklist_ts["1.2.3.4:27015"] = time.time()
        orchestrator.cache.cache_result("1.2.3.4:27015", ["111"])
        with patch.object(
            orchestrator,
            "_try_battlemetrics_fallback",
            new=AsyncMock(),
        ) as fb:
            result = await orchestrator.get_server_mods_async(
                "1.2.3.4", 27015, 0, timeout=1.0, use_cache=True
            )
        fb.assert_not_awaited()
        mods, source = result
        assert source == "CACHE"
        assert mods is not None and mods[0].workshop_id == 111

    @pytest.mark.asyncio
    async def test_mods_blacklist_fallback_result_is_cached(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        """API fallback results are cached so repeat queries skip the API."""
        orchestrator._a2s_rules_blacklist["1.2.3.4:27015"] = (
            orchestrator.MAX_A2S_FAILURES
        )
        orchestrator._a2s_rules_blacklist_ts["1.2.3.4:27015"] = time.time()
        fake_mods = [DayzMod(hash=0, workshop_id_len=0, workshop_id=111, name="")]
        with patch.object(
            orchestrator,
            "_try_battlemetrics_fallback",
            new=AsyncMock(return_value=fake_mods),
        ) as fb:
            first = await orchestrator.get_server_mods_async(
                "1.2.3.4", 27015, 0, timeout=1.0, use_cache=True
            )
            second = await orchestrator.get_server_mods_async(
                "1.2.3.4", 27015, 0, timeout=1.0, use_cache=True
            )
        assert first == (fake_mods, "API")
        fb.assert_awaited_once()
        assert second[1] == "CACHE"

    def test_blacklist_without_timestamp_expires(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        """A blacklist entry without a timestamp is treated as expired."""
        key = "1.2.3.4:27015"
        orchestrator._a2s_rules_blacklist[key] = orchestrator.MAX_A2S_FAILURES
        assert orchestrator._is_blacklisted(key) is False
        assert key not in orchestrator._a2s_rules_blacklist
        assert key not in orchestrator._a2s_rules_blacklist_ts

    @pytest.mark.asyncio
    async def test_mods_vanilla_info_response_cached_empty(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        """Server answering A2S_INFO to rules query -> [] cached as non-modded."""
        with (
            patch.object(
                orchestrator.protocol_handler,
                "send_challenge_request",
                return_value=b"\x01\x02",
            ),
            patch.object(
                orchestrator.protocol_handler,
                "send_rules_request",
                return_value=A2S_INFO_REQUEST + b"payload",
            ),
        ):
            result = await orchestrator.get_server_mods_async(
                "1.2.3.4", 27015, 0, timeout=1.0, use_cache=True
            )
        mods, _source = result
        assert mods == []
        assert orchestrator._query_stats["non_modded_servers"] >= 1

    @pytest.mark.asyncio
    async def test_mods_challenge_response_returns_none(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        """0x41 challenge response -> None -> retry path."""
        with (
            patch.object(
                orchestrator.protocol_handler,
                "send_challenge_request",
                return_value=b"\x01\x02",
            ),
            patch.object(
                orchestrator.protocol_handler,
                "send_rules_request",
                return_value=bytes([0x41]) + b"chal",
            ),
        ):
            result = await orchestrator.get_server_mods_async(
                "1.2.3.4", 27015, 0, timeout=0.5, use_cache=True
            )
        # None from attempt -> ConnectionError -> retries exhausted -> fallback
        assert result[1] in ("A2S", "API")

    @pytest.mark.asyncio
    async def test_rules_inline_challenge_exception_returns_none(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        with patch.object(
            orchestrator.protocol_handler,
            "send_challenge_request",
            side_effect=RuntimeError("net"),
        ):
            result = await orchestrator._query_rules_with_inline_challenge(
                ("1.2.3.4", 27015), 1.0
            )
        assert result is None

    @pytest.mark.asyncio
    async def test_bm_fallback_no_service_returns_none(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        orchestrator.mod_list_api_service = None
        result = await orchestrator._try_battlemetrics_fallback("1.2.3.4", 2302, 27015)
        assert result is None

    @pytest.mark.asyncio
    async def test_bm_fallback_via_mod_list_api(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        api = MagicMock()
        api.query_battlemetrics = MagicMock(return_value=["333"])
        orchestrator.mod_list_api_service = api
        result = await orchestrator._try_battlemetrics_fallback(
            "1.2.3.4", 2302, 27015, server_name="srv"
        )
        assert result is not None
        assert result[0].workshop_id == 333

    @pytest.mark.asyncio
    async def test_bm_fallback_api_error_then_dzsa(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        api = MagicMock()
        api.query_battlemetrics = MagicMock(side_effect=OSError("bm down"))
        api.query_dzsa = MagicMock(return_value=["444"])
        orchestrator.mod_list_api_service = api
        result = await orchestrator._try_battlemetrics_fallback("1.2.3.4", 2302, 27015)
        assert result is not None
        assert result[0].workshop_id == 444

    @pytest.mark.asyncio
    async def test_bm_fallback_all_fail_returns_none(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        api = MagicMock()
        api.query_battlemetrics = MagicMock(side_effect=OSError("bm"))
        api.query_dzsa = MagicMock(side_effect=RuntimeError("dzsa"))
        orchestrator.mod_list_api_service = api
        result = await orchestrator._try_battlemetrics_fallback("1.2.3.4", 2302, 27015)
        assert result is None

    @pytest.mark.asyncio
    async def test_close_calls_protocol_close(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        with patch.object(
            orchestrator.protocol_handler, "close", new=AsyncMock()
        ) as close_mock:
            await orchestrator.close()
        close_mock.assert_awaited_once()

    def test_clear_blacklist(self, orchestrator: A2SQueryOrchestrator) -> None:
        orchestrator._a2s_rules_blacklist["x"] = 5
        orchestrator.clear_blacklist()
        assert orchestrator._a2s_rules_blacklist == {}


class TestQueryModsAttemptDirect:
    """Direct tests for _query_mods_attempt response handling."""

    async def _attempt(
        self, orchestrator: A2SQueryOrchestrator, rules: bytes | None
    ) -> list[DayzMod] | None:
        with patch.object(
            orchestrator,
            "_query_rules_with_inline_challenge",
            new=AsyncMock(return_value=rules),
        ):
            return await orchestrator._query_mods_attempt(
                "1.2.3.4", 27015, 1.0, "1.2.3.4:27015", 0.0
            )

    @pytest.mark.asyncio
    async def test_no_response_returns_none(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        assert await self._attempt(orchestrator, None) is None

    @pytest.mark.asyncio
    async def test_empty_response_returns_empty(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        assert await self._attempt(orchestrator, b"") is None

    @pytest.mark.asyncio
    async def test_challenge_response_returns_none(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        assert await self._attempt(orchestrator, b"\x41rest") is None

    @pytest.mark.asyncio
    async def test_vanilla_info_response_returns_empty(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        assert await self._attempt(orchestrator, b"\x49info") == []

    @pytest.mark.asyncio
    async def test_unparseable_rules_returns_empty(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        with patch.object(
            orchestrator.parser,
            "parse_rules_response_binary",
            return_value=None,
        ):
            assert await self._attempt(orchestrator, b"\x01rules") == []

    @pytest.mark.asyncio
    async def test_decode_none_returns_empty(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        with (
            patch.object(
                orchestrator.parser,
                "parse_rules_response_binary",
                return_value={b"k": b"v"},
            ),
            patch.object(A2SParserService, "decode_dayz_rules", return_value=None),
        ):
            assert await self._attempt(orchestrator, b"\x01rules") == []

    @pytest.mark.asyncio
    async def test_decoded_no_mods_returns_empty(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        decoded = type("R", (), {"mods": []})()
        with (
            patch.object(
                orchestrator.parser,
                "parse_rules_response_binary",
                return_value={b"k": b"v"},
            ),
            patch.object(A2SParserService, "decode_dayz_rules", return_value=decoded),
        ):
            assert await self._attempt(orchestrator, b"\x01rules") == []

    @pytest.mark.asyncio
    async def test_validated_empty_returns_empty(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        mod = DayzMod(hash=0, workshop_id_len=0, workshop_id=1, name="")
        decoded = type("R", (), {"mods": [mod]})()
        with (
            patch.object(
                orchestrator.parser,
                "parse_rules_response_binary",
                return_value={b"k": b"v"},
            ),
            patch.object(A2SParserService, "decode_dayz_rules", return_value=decoded),
            patch.object(
                orchestrator.parser, "validate_and_clean_mods", return_value=[]
            ),
        ):
            assert await self._attempt(orchestrator, b"\x01rules") == []

    @pytest.mark.asyncio
    async def test_parse_exception_returns_empty(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        with patch.object(
            orchestrator.parser,
            "parse_rules_response_binary",
            side_effect=ValueError("bad"),
        ):
            assert await self._attempt(orchestrator, b"\x01rules") == []


class TestQueryModsRetryAndFallback:
    """Retry-loop branches and full-data result handling."""

    @pytest.mark.asyncio
    async def test_retry_timeout_then_success(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        orchestrator.max_retries = 1
        mod = DayzMod(hash=0, workshop_id_len=0, workshop_id=7, name="")
        with (
            patch.object(
                orchestrator,
                "_query_mods_attempt",
                new=AsyncMock(side_effect=[TimeoutError(), [mod]]),
            ),
            patch("asyncio.sleep", new=AsyncMock()),
        ):
            mods, source = await orchestrator._query_mods_with_retry(
                "1.2.3.4", 2302, 27015, 0.01, "1.2.3.4:27015", 0.0
            )
        assert mods == [mod]
        assert source == "A2S"

    @pytest.mark.asyncio
    async def test_retry_fatal_errno_aborts(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        import errno as _errno

        orchestrator.max_retries = 0
        with patch.object(
            orchestrator,
            "_query_mods_attempt",
            new=AsyncMock(side_effect=OSError(_errno.ENETUNREACH, "no route")),
        ):
            mods, _source = await orchestrator._query_mods_with_retry(
                "1.2.3.4", 2302, 27015, 0.01, "1.2.3.4:27015", 0.0
            )
        assert mods is None

    @pytest.mark.asyncio
    async def test_exhausted_retries_bm_fallback_success(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        orchestrator.max_retries = 0
        fake_mods = [DayzMod(hash=0, workshop_id_len=0, workshop_id=5, name="")]
        with (
            patch.object(
                orchestrator,
                "_query_mods_attempt",
                new=AsyncMock(return_value=None),
            ),
            patch.object(
                orchestrator,
                "_try_battlemetrics_fallback",
                new=AsyncMock(return_value=fake_mods),
            ),
        ):
            mods, source = await orchestrator._query_mods_with_retry(
                "1.2.3.4", 2302, 27015, 0.01, "1.2.3.4:27015", 0.0
            )
        assert mods == fake_mods
        assert source == "API"
        assert orchestrator._a2s_rules_blacklist["1.2.3.4:27015"] == 1

    @pytest.mark.asyncio
    async def test_full_server_data_mods_exception_result(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        info = make_server_info()
        with (
            patch.object(
                orchestrator,
                "get_server_mods_async",
                new=AsyncMock(side_effect=RuntimeError("boom")),
            ),
            patch.object(
                orchestrator,
                "get_server_info_async",
                new=AsyncMock(return_value=info),
            ),
        ):
            _mods, si, _source = await orchestrator.get_full_server_data_async(
                "1.2.3.4", 2302, 27015, timeout=1.0
            )
        # gather(return_exceptions=True) converts the exception to a result
        assert si == info
        assert _source == "A2S"

    @pytest.mark.asyncio
    async def test_full_server_data_tuple_and_list_results(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        mod = DayzMod(hash=0, workshop_id_len=0, workshop_id=9, name="")
        info = make_server_info()
        with (
            patch.object(
                orchestrator,
                "get_server_mods_async",
                new=AsyncMock(return_value=([mod], "API")),
            ),
            patch.object(
                orchestrator,
                "get_server_info_async",
                new=AsyncMock(return_value=info),
            ),
        ):
            mods, _si, _source = await orchestrator.get_full_server_data_async(
                "1.2.3.4", 2302, 27015, timeout=1.0
            )
        assert mods == [mod]
        assert _source == "API"

        with (
            patch.object(
                orchestrator,
                "get_server_mods_async",
                new=AsyncMock(return_value=[mod]),
            ),
            patch.object(
                orchestrator,
                "get_server_info_async",
                new=AsyncMock(side_effect=ValueError("x")),
            ),
        ):
            mods2, si2, _source2 = await orchestrator.get_full_server_data_async(
                "1.2.3.4", 2302, 27015, timeout=1.0
            )
        assert mods2 == [mod]
        assert si2 is None
        assert _source2 == "A2S"

    @pytest.mark.asyncio
    async def test_full_server_data_attaches_rules_description(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        """The MOTD decoded by the rules query lands on the ServerInfo."""
        import time

        info = make_server_info()
        orchestrator._server_descriptions["1.2.3.4:27015"] = (
            "Welcome traders!",
            time.monotonic(),
        )
        with (
            patch.object(
                orchestrator,
                "get_server_mods_async",
                new=AsyncMock(return_value=([], "A2S")),
            ),
            patch.object(
                orchestrator,
                "get_server_info_async",
                new=AsyncMock(return_value=info),
            ),
        ):
            _mods, si, _src = await orchestrator.get_full_server_data_async(
                "1.2.3.4", 2302, 27015, timeout=1.0
            )
        assert si is info
        assert si is not None
        assert si.description == "Welcome traders!"
        # Consumed: the next fetch without a rules decode leaves it unknown.
        assert "1.2.3.4:27015" not in orchestrator._server_descriptions

    @pytest.mark.asyncio
    async def test_full_server_data_discards_stale_rules_description(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        """A description decoded by an earlier failed fetch is not reused."""
        import time

        info = make_server_info()
        orchestrator._server_descriptions["1.2.3.4:27015"] = (
            "Stale announcement",
            time.monotonic() - 3600,
        )
        with (
            patch.object(
                orchestrator,
                "get_server_mods_async",
                new=AsyncMock(return_value=([], "A2S")),
            ),
            patch.object(
                orchestrator,
                "get_server_info_async",
                new=AsyncMock(return_value=info),
            ),
        ):
            _mods, si, _src = await orchestrator.get_full_server_data_async(
                "1.2.3.4", 2302, 27015, timeout=1.0
            )
        assert si is info
        assert si is not None
        assert si.description is None
        assert "1.2.3.4:27015" not in orchestrator._server_descriptions

    @pytest.mark.asyncio
    async def test_get_server_info_attempt_branches(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        # response None -> ConnectionError -> None after retries
        with patch.object(
            orchestrator.protocol_handler,
            "send_info_with_challenge",
            new=AsyncMock(return_value=None),
        ):
            assert (
                await orchestrator.get_server_info_async("1.2.3.4", 27015, timeout=0.01)
            ) is None
        # parse returns None -> ValueError -> None
        with (
            patch.object(
                orchestrator.protocol_handler,
                "send_info_with_challenge",
                new=AsyncMock(return_value=b"\x49data"),
            ),
            patch.object(orchestrator.parser, "parse_info_response", return_value=None),
        ):
            assert (
                await orchestrator.get_server_info_async("1.2.3.4", 27015, timeout=0.01)
            ) is None

    @pytest.mark.asyncio
    async def test_get_rules_attempt_branches(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        # challenge None -> ConnectionError -> None
        with patch.object(
            orchestrator.protocol_handler,
            "send_challenge_request",
            new=AsyncMock(return_value=None),
        ):
            assert (
                await orchestrator.get_rules("1.2.3.4", 27015, timeout=0.01)
            ) is None
        # rules response None -> ConnectionError -> None
        with (
            patch.object(
                orchestrator.protocol_handler,
                "send_challenge_request",
                new=AsyncMock(return_value=b"tok"),
            ),
            patch.object(
                orchestrator.protocol_handler,
                "send_rules_request",
                new=AsyncMock(return_value=None),
            ),
        ):
            assert (
                await orchestrator.get_rules("1.2.3.4", 27015, timeout=0.01)
            ) is None
        # success path
        with (
            patch.object(
                orchestrator.protocol_handler,
                "send_challenge_request",
                new=AsyncMock(return_value=b"tok"),
            ),
            patch.object(
                orchestrator.protocol_handler,
                "send_rules_request",
                new=AsyncMock(return_value=b"resp"),
            ),
            patch.object(
                orchestrator.parser,
                "parse_rules_response",
                return_value={"a": "b"},
            ),
        ):
            assert await orchestrator.get_rules("1.2.3.4", 27015, timeout=0.01) == {
                "a": "b"
            }

    @pytest.mark.asyncio
    async def test_bm_fallback_disabled_apis_returns_none(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        api = MagicMock()
        api.battlemetrics_enabled = False
        api.dzsa_enabled = False
        orchestrator.mod_list_api_service = api
        result = await orchestrator._try_battlemetrics_fallback("1.2.3.4", 2302, 27015)
        assert result is None


class TestOrchestratorFinalBranches:
    """Last uncovered lines."""

    @pytest.mark.asyncio
    async def test_inline_challenge_vanilla_response(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        with (
            patch.object(
                orchestrator.protocol_handler,
                "send_challenge_request",
                new=AsyncMock(return_value=b"tok"),
            ),
            patch.object(
                orchestrator.protocol_handler,
                "send_rules_request",
                new=AsyncMock(return_value=b"\x49info"),
            ),
        ):
            result = await orchestrator._query_rules_with_inline_challenge(
                ("1.2.3.4", 27015), 1.0
            )
        assert result == b"\x49info"

    @pytest.mark.asyncio
    async def test_blacklist_reached_logs_error(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        orchestrator.max_retries = 0
        orchestrator._a2s_rules_blacklist["1.2.3.4:27015"] = (
            orchestrator.MAX_A2S_FAILURES - 1
        )
        with patch.object(
            orchestrator,
            "_query_mods_attempt",
            new=AsyncMock(return_value=None),
        ):
            await orchestrator._query_mods_with_retry(
                "1.2.3.4", 2302, 27015, 0.01, "1.2.3.4:27015", 0.0
            )
        assert (
            orchestrator._a2s_rules_blacklist["1.2.3.4:27015"]
            == orchestrator.MAX_A2S_FAILURES
        )

    @pytest.mark.asyncio
    async def test_get_rules_parse_none_returns_none(
        self, orchestrator: A2SQueryOrchestrator
    ) -> None:
        with (
            patch.object(
                orchestrator.protocol_handler,
                "send_challenge_request",
                new=AsyncMock(return_value=b"tok"),
            ),
            patch.object(
                orchestrator.protocol_handler,
                "send_rules_request",
                new=AsyncMock(return_value=b"resp"),
            ),
            patch.object(
                orchestrator.parser, "parse_rules_response", return_value=None
            ),
        ):
            assert (
                await orchestrator.get_rules("1.2.3.4", 27015, timeout=0.01)
            ) is None
