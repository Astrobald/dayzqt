"""
Integration tests for AsyncA2SQueryService with BaseAsyncService.

Tests the harmonization of AsyncA2SQueryService with BaseAsyncService,
including retry logic, metrics, callbacks, and AsyncRuntime integration.
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.async_runtime import AsyncRuntime
from core.services.servers.a2s_parser_service import A2SParserService
from core.services.servers.async_a2s_query_service import AsyncA2SQueryService
from core.types.a2s_data_classes import DayzMod, ServerInfo


class TestAsyncA2SQueryServiceIntegration:
    """Test suite for AsyncA2SQueryService integration with BaseAsyncService."""

    @pytest.fixture
    def service(self) -> AsyncA2SQueryService:
        """Create AsyncA2SQueryService instance for testing."""
        return AsyncA2SQueryService()

    @pytest.fixture
    def mock_runtime(self) -> AsyncMock:
        """Mock AsyncRuntime for testing."""
        runtime = AsyncMock(spec=AsyncRuntime)
        runtime.submit_coroutine = AsyncMock()
        return runtime

    @pytest.fixture
    def sample_server_info(self) -> ServerInfo:
        """Sample ServerInfo for testing."""
        return ServerInfo(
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
            version="1.21.155000",
            ping=50,
            keywords="",
            game_id=0,
            steam_id=0,
            port=2302,
        )

    @pytest.fixture
    def sample_mods(self) -> list[DayzMod]:
        """Sample DayzMod list for testing."""
        return [
            DayzMod(
                hash=12345, workshop_id_len=4, workshop_id=123456789, name="Test Mod"
            ),
            DayzMod(
                hash=67890, workshop_id_len=4, workshop_id=987654321, name="Another Mod"
            ),
        ]

    def test_inheritance_from_base_async_service(
        self, service: AsyncA2SQueryService
    ) -> None:
        """Test that AsyncA2SQueryService properly inherits from BaseAsyncService."""
        from core.services.base_async_service import BaseAsyncService

        assert isinstance(service, BaseAsyncService)
        assert hasattr(service, "default_timeout")
        assert hasattr(service, "max_retries")
        assert hasattr(service, "retry_delay_base")
        assert hasattr(service, "run_with_retry")
        assert hasattr(service, "run_in_thread")
        assert hasattr(service, "run_with_timeout")

    def test_callbacks_integration(self, service: AsyncA2SQueryService) -> None:
        """Test that callback methods are properly inherited."""
        status_callback = MagicMock()
        progress_callback = MagicMock()

        # Set callbacks
        service._set_callbacks(status_callback, progress_callback)

        # Test status callback
        service._status("Test status")
        status_callback.assert_called_once_with("Test status")

        # Test progress callback
        service._progress("Test progress", 50)
        progress_callback.assert_called_once_with("Test progress", 50)

        # Test callback cleanup
        service._clear_callbacks()
        service._status("Should not call")
        status_callback.assert_called_once()  # No additional calls

    @pytest.mark.asyncio
    async def test_run_with_retry_integration(
        self, service: AsyncA2SQueryService, sample_server_info: ServerInfo
    ) -> None:
        """Test that run_with_retry is properly integrated in the full delegation chain."""
        # Mock at orchestrator level so the right A2SProtocolHandler is intercepted
        with patch.object(
            service._orchestrator.protocol_handler,
            "send_info_with_challenge",
            new_callable=AsyncMock,
        ) as mock_send:
            # Fail first call, succeed on retry
            mock_send.side_effect = [
                TimeoutError("Timeout"),
                b"valid_info_response",
            ]

            with patch.object(
                service._orchestrator.parser,
                "parse_info_response",
                return_value=sample_server_info,
            ):
                result = await service.get_server_info_async("127.0.0.1", 27015, 3.0)

                assert result == sample_server_info
                # send_info_with_challenge called once per attempt: 1 fail + 1 succeed
                assert mock_send.call_count == 2

    @pytest.mark.asyncio
    async def test_progress_tracking_in_full_query(
        self,
        service: AsyncA2SQueryService,
        sample_server_info: ServerInfo,
        sample_mods: list[DayzMod],
    ) -> None:
        """Test progress tracking in get_full_server_data_async."""
        status_callback = MagicMock()
        progress_callback = MagicMock()

        service._set_callbacks(status_callback, progress_callback)

        # Mock all async methods on the orchestrator
        # get_server_mods_async returns (mods, source) tuple
        with (
            patch.object(
                service._orchestrator,
                "get_server_mods_async",
                return_value=(sample_mods, "A2S"),
            ),
            patch.object(
                service._orchestrator,
                "get_server_info_async",
                return_value=sample_server_info,
            ),
        ):
            result = await service.get_full_server_data_async(
                "127.0.0.1", 2302, 27015, 8.0, True
            )

            # Verify progress callbacks were called
            progress_callback.assert_any_call("Starting parallel queries", 10)

            # Verify result
            mods, info, mod_source = result
            assert mods == sample_mods
            assert info == sample_server_info
            assert mod_source == "A2S"

    def test_sync_wrappers_use_async_runtime(
        self, service: AsyncA2SQueryService, sample_mods: list[DayzMod]
    ) -> None:
        """Test that sync wrappers use AsyncRuntime.submit_coroutine."""
        with patch("core.async_runtime.async_runtime") as mock_runtime:
            mock_future = MagicMock()
            mock_future.result.return_value = (sample_mods, "A2S")
            mock_runtime.submit_coroutine.return_value = mock_future

            result = service.get_server_mods("127.0.0.1", 2302, 27015, 5.0)

        mock_runtime.submit_coroutine.assert_called_once()
        assert result == (sample_mods, "A2S")

    def test_error_handling_in_sync_wrappers(
        self, service: AsyncA2SQueryService
    ) -> None:
        """Test error handling in sync wrappers."""
        with patch("core.async_runtime.async_runtime") as mock_runtime:
            mock_runtime.submit_coroutine.side_effect = RuntimeError("Test error")

            with patch.object(service.logger, "warning") as mock_warning:
                result = service.get_server_mods("127.0.0.1", 2302, 27015, 5.0)

                # Should return (None, "A2S") on error
                assert result == (None, "A2S")

                # Should log warning
                mock_warning.assert_called_once_with(
                    "Error in get_server_mods: %s: %s",
                    "RuntimeError",
                    "Test error",
                    exc_info=True,
                )

    @pytest.mark.asyncio
    async def test_metrics_and_logging_integration(
        self, service: AsyncA2SQueryService, sample_server_info: ServerInfo
    ) -> None:
        """Test that metrics and logging are properly integrated."""
        with (
            patch.object(service.udp_client, "send_and_recv") as mock_send,
            patch.object(
                service._parser, "parse_info_response", return_value=sample_server_info
            ),
            patch("core.services.base_async_service.logger") as mock_logger,
        ):
            mock_send.return_value = (
                b"\x49\x11\x54\x65\x73\x74\x20\x53\x65\x72\x76\x65\x72\x00\x00\x00"
            )

            result = await service.get_server_info_async("127.0.0.1", 27015, 3.0)

            assert result is sample_server_info
            stats = service.get_query_stats()
            assert stats["total_queries"] >= 1
            mock_logger.error.assert_not_called()

    @pytest.mark.asyncio
    async def test_timeout_handling_with_base_async_service(
        self, service: AsyncA2SQueryService
    ) -> None:
        """Test timeout handling using BaseAsyncService methods."""
        with patch.object(service.udp_client, "send_and_recv") as mock_send:
            mock_send.side_effect = TimeoutError("Timeout")

            result = await service.get_server_info_async("127.0.0.1", 27015, 1.0)

            # Should return None on timeout after retries
            assert result is None

    def test_thread_pool_integration(self, service: AsyncA2SQueryService) -> None:
        """Test that thread pool is properly initialized."""
        assert hasattr(service, "_thread_pool")
        assert hasattr(service, "_thread_pool_lock")
        assert service._thread_pool._max_workers > 0

    @pytest.mark.asyncio
    async def test_run_in_thread_usage(self, service: AsyncA2SQueryService) -> None:
        """Test that run_in_thread can be used for CPU-intensive operations."""

        def cpu_intensive_operation(x: int) -> int:
            return x * 2

        result = await service.run_in_thread(cpu_intensive_operation, 21)
        assert result == 42

    def test_default_configuration(self, service: AsyncA2SQueryService) -> None:
        """Test that default configuration matches BaseAsyncService standards."""
        assert service.default_timeout > 0
        assert service.max_retries > 0
        assert service.retry_delay_base > 0

    @pytest.mark.asyncio
    async def test_concurrent_query_handling(
        self,
        service: AsyncA2SQueryService,
        sample_server_info: ServerInfo,
        sample_mods: list[DayzMod],
    ) -> None:
        """Test handling of concurrent queries."""
        with (
            patch.object(
                service._orchestrator,
                "get_server_mods_async",
                new_callable=AsyncMock,
                return_value=(sample_mods, "A2S"),
            ),
            patch.object(
                service._orchestrator,
                "get_server_info_async",
                new_callable=AsyncMock,
                return_value=sample_server_info,
            ),
        ):
            # Run multiple queries concurrently
            tasks = [
                service.get_full_server_data_async("127.0.0.1", 2302, 27015, 8.0, True),
                service.get_full_server_data_async("127.0.0.2", 2303, 27016, 8.0, True),
                service.get_full_server_data_async("127.0.0.3", 2304, 27017, 8.0, True),
            ]

            results = await asyncio.gather(*tasks)

            # All should succeed
            assert len(results) == 3
            for mods, info, mod_source in results:
                assert mods == sample_mods
                assert info == sample_server_info
                assert mod_source == "A2S"

    # ==========================================================================
    # Delegation tests - cover delegation lines (164, 176, 181, 186, 194, …)
    # ==========================================================================

    @pytest.mark.asyncio
    async def test_delegation_get_server_mods(
        self, service: AsyncA2SQueryService, sample_mods: list[DayzMod]
    ) -> None:
        """get_server_mods_async delegates to orchestrator."""
        with patch.object(
            service._orchestrator,
            "get_server_mods_async",
            new_callable=AsyncMock,
            return_value=(sample_mods, "A2S"),
        ):
            result = await service.get_server_mods_async(
                "127.0.0.1", 27015, 0, 5.0, True
            )
            assert result == (sample_mods, "A2S")
            service._orchestrator.get_server_mods_async.assert_awaited_once_with(  # type: ignore[attr-defined]
                "127.0.0.1", 27015, 0, 5.0, True, None, None
            )

    @pytest.mark.asyncio
    async def test_delegation_get_server_info(
        self, service: AsyncA2SQueryService, sample_server_info: ServerInfo
    ) -> None:
        """get_server_info_async delegates to orchestrator."""
        with patch.object(
            service._orchestrator,
            "get_server_info_async",
            new_callable=AsyncMock,
            return_value=sample_server_info,
        ):
            result = await service.get_server_info_async("127.0.0.1", 27015, 5.0)
            assert result == sample_server_info
            service._orchestrator.get_server_info_async.assert_awaited_once_with(  # type: ignore[attr-defined]
                "127.0.0.1", 27015, 5.0, quiet=False
            )

    @pytest.mark.asyncio
    async def test_delegation_get_rules(self, service: AsyncA2SQueryService) -> None:
        """get_rules delegates to orchestrator."""
        rules = {"sv_cheats": "0"}
        with patch.object(
            service._orchestrator,
            "get_rules",
            new_callable=AsyncMock,
            return_value=rules,
        ):
            result = await service.get_rules("127.0.0.1", 27015, 3.0)
            assert result == rules
            service._orchestrator.get_rules.assert_awaited_once_with(  # type: ignore[attr-defined]
                "127.0.0.1", 27015, 3.0
            )

    # ==========================================================================
    # Backward-compat wrapper tests (lines 330-408)
    # ==========================================================================

    def test_wrapper_parse_info(
        self, service: AsyncA2SQueryService, sample_server_info: ServerInfo
    ) -> None:
        """_parse_info_response delegates to parser."""
        fake_data = b"\x49\x11\x54\x65\x73\x74\x00"
        with patch.object(
            service._parser, "parse_info_response", return_value=sample_server_info
        ):
            result = service._parse_info_response(fake_data, ping=50)
            assert result == sample_server_info
            service._parser.parse_info_response.assert_called_once_with(fake_data, 50)  # type: ignore[attr-defined]

    def test_wrapper_parse_source_info(
        self, service: AsyncA2SQueryService, sample_server_info: ServerInfo
    ) -> None:
        """_parse_source_info delegates to parser."""
        with patch.object(
            service._parser, "_parse_source_info", return_value=sample_server_info
        ):
            result = service._parse_source_info(b"data", ping=50)
            assert result == sample_server_info

    def test_wrapper_parse_goldsrc_info(
        self, service: AsyncA2SQueryService, sample_server_info: ServerInfo
    ) -> None:
        """_parse_goldsrc_info delegates to parser."""
        with patch.object(
            service._parser, "_parse_goldsrc_info", return_value=sample_server_info
        ):
            result = service._parse_goldsrc_info(b"data", ping=50)
            assert result == sample_server_info

    def test_wrapper_parse_rules(self, service: AsyncA2SQueryService) -> None:
        """_parse_rules_response delegates to parser."""
        rules = {"sv_cheats": "0"}
        with patch.object(service._parser, "parse_rules_response", return_value=rules):
            result = service._parse_rules_response(b"\x45\x02")
            assert result == rules

    def test_wrapper_decode_dayz_rules(self, service: AsyncA2SQueryService) -> None:
        """_decode_dayz_rules delegates to parser static method."""
        rules = MagicMock()
        with patch.object(A2SParserService, "decode_dayz_rules", return_value=rules):
            result = service._decode_dayz_rules(
                {b"k": b"v"}, ip="1.2.3.4", query_port=27015
            )
            assert result == rules

    def test_wrapper_validate_mods(self, service: AsyncA2SQueryService) -> None:
        """_validate_and_clean_mods delegates to parser static method."""
        with patch.object(
            A2SParserService, "validate_and_clean_mods", return_value=["1234567"]
        ):
            result = service._validate_and_clean_mods(["1234567", "abc"])
            assert result == ["1234567"]

    def test_wrapper_is_server_cached_offline(
        self, service: AsyncA2SQueryService
    ) -> None:
        """_is_server_cached_offline delegates to cache."""
        with patch.object(
            service._cache, "is_server_cached_offline", return_value=True
        ):
            assert service._is_server_cached_offline("key") is True

    def test_wrapper_control_query_stats(self, service: AsyncA2SQueryService) -> None:
        """get_query_stats delegates to orchestrator and adds cache sizes."""
        with patch.object(
            service._orchestrator, "get_query_stats", return_value={"total": 10}
        ):
            stats = service.get_query_stats()
            assert stats["total"] == 10
            assert "query_cache_entries" in stats

    def test_wrapper_control_log_stats(self, service: AsyncA2SQueryService) -> None:
        """log_query_stats delegates to orchestrator."""
        with patch.object(service._orchestrator, "log_query_stats") as m:
            service.log_query_stats()
            m.assert_called_once()

    def test_wrapper_control_clear_cache(self, service: AsyncA2SQueryService) -> None:
        """clear_cache delegates to cache service."""
        # Mock the clear_cache method since it's synchronous now
        with patch.object(service._cache, "clear_cache") as m:
            service.clear_cache()
            m.assert_called_once()

    def test_wrapper_control_set_cache_ttl(self, service: AsyncA2SQueryService) -> None:
        """set_cache_ttl delegates to cache service."""
        with patch.object(service._cache, "set_cache_ttl") as m:
            service.set_cache_ttl(600)
            m.assert_called_once_with(600)

    # ==========================================================================
    # Adapter property/method tests (lines 375-407)
    # ==========================================================================

    def test_wrapper_adapter_query_stats(self, service: AsyncA2SQueryService) -> None:
        """_query_stats property delegates to orchestrator."""
        service._orchestrator._query_stats = {"total": 5}
        assert service._query_stats == {"total": 5}

    def test_wrapper_adapter_latency_history(
        self, service: AsyncA2SQueryService
    ) -> None:
        """_latency_history property delegates to orchestrator."""
        service._orchestrator._latency_history = {"127.0.0.1:27015": [10.0]}
        assert service._latency_history == {"127.0.0.1:27015": [10.0]}

    def test_wrapper_adapter_check_rate_limit(
        self, service: AsyncA2SQueryService
    ) -> None:
        """_check_rate_limit delegates to orchestrator."""
        with patch.object(
            service._orchestrator, "_check_rate_limit", return_value=True
        ):
            assert service._check_rate_limit("key") is True

    def test_wrapper_adapter_calculate_adaptive_timeout(
        self, service: AsyncA2SQueryService
    ) -> None:
        """_calculate_adaptive_timeout delegates to orchestrator."""
        with patch.object(
            service._orchestrator, "_calculate_adaptive_timeout", return_value=5.0
        ):
            assert service._calculate_adaptive_timeout(("127.0.0.1", 27015)) == 5.0

    def test_wrapper_adapter_record_latency(
        self, service: AsyncA2SQueryService
    ) -> None:
        """_record_latency delegates to orchestrator."""
        with patch.object(service._orchestrator, "_record_latency") as m:
            service._record_latency(("127.0.0.1", 27015), 10.0)
            m.assert_called_once_with(("127.0.0.1", 27015), 10.0)

    def test_wrapper_read_cstring(self, service: AsyncA2SQueryService) -> None:
        """_read_cstatic static method reads from BytesIO."""
        import io

        data = io.BytesIO(b"hello\x00world")
        result = service._read_cstring(data)
        assert result == b"hello"

    # ==========================================================================
    # Sync wrapper exception paths (lines 235, 250, 265, 289)
    # ==========================================================================

    def test_sync_wrapper_get_server_mods_exception_handling(
        self, service: AsyncA2SQueryService
    ) -> None:
        """get_server_mods sync wrapper catches TimeoutError."""
        with patch("core.async_runtime.async_runtime") as mock_runtime:
            mock_runtime.submit_coroutine.side_effect = TimeoutError("Timeout")

            with patch.object(service.logger, "warning") as mock_warning:
                result = service.get_server_mods(
                    "127.0.0.1", 2302, 27015, int(5.0), True
                )
                assert result == (None, "A2S")
                mock_warning.assert_called_once_with(
                    "Error in get_server_mods: %s: %s",
                    "TimeoutError",
                    "Timeout",
                    exc_info=True,
                )

    def test_sync_wrapper_get_server_info_exception_handling(
        self, service: AsyncA2SQueryService
    ) -> None:
        """Test get_server_info sync wrapper catches TimeoutError."""
        with patch("core.async_runtime.async_runtime") as mock_runtime:
            mock_runtime.submit_coroutine.side_effect = TimeoutError("Timeout")

            with patch.object(service.logger, "warning") as mock_warning:
                result = service.get_server_info("127.0.0.1", 2302, int(3.0))
                assert result is None
                mock_warning.assert_called_once_with(
                    "Error in get_server_info: %s: %s",
                    "TimeoutError",
                    "Timeout",
                    exc_info=True,
                )

    def test_sync_wrapper_get_full_server_data_exception_handling(
        self, service: AsyncA2SQueryService
    ) -> None:
        """Test get_full_server_data sync wrapper catches generic Exception."""
        with patch("core.async_runtime.async_runtime") as mock_runtime:
            mock_runtime.submit_coroutine.side_effect = RuntimeError("Async failure")

            with patch.object(service.logger, "warning") as mock_warning:
                result = service.get_full_server_data(
                    "127.0.0.1", 2302, 27015, int(8.0)
                )
                assert result == (None, None, "A2S")
                mock_warning.assert_called_once_with(
                    "Error in get_full_server_data: %s: %s",
                    "RuntimeError",
                    "Async failure",
                    exc_info=True,
                )

    def test_sync_wrapper_timeout_degrades_without_traceback(
        self, service: AsyncA2SQueryService
    ) -> None:
        """A future timeout degrades to (None, None, 'A2S') with a plain warning."""
        import concurrent.futures

        timed_out: concurrent.futures.Future[object] = concurrent.futures.Future()
        timed_out.set_exception(TimeoutError("query timed out"))
        with patch("core.async_runtime.async_runtime") as mock_runtime:
            mock_runtime.submit_coroutine.return_value = timed_out
            with patch.object(service.logger, "warning") as mock_warning:
                result = service.get_full_server_data("127.0.0.1", 2302, 27015, 5)
        assert result == (None, None, "A2S")
        mock_warning.assert_called_once()
        assert "timed out" in str(mock_warning.call_args)

    @pytest.mark.asyncio
    async def test_get_server_info_timeout_returns_none(
        self, service: AsyncA2SQueryService
    ) -> None:
        """An unresponsive server degrades to None instead of raising."""
        service._orchestrator.get_server_info_async = AsyncMock(  # type: ignore[method-assign]
            side_effect=TimeoutError("no response")
        )
        assert await service.get_server_info_async("1.2.3.4", 27015) is None

    @pytest.mark.asyncio
    async def test_get_server_info_generic_error_returns_none(
        self, service: AsyncA2SQueryService
    ) -> None:
        """Orchestrator errors degrade to None instead of propagating."""
        service._orchestrator.get_server_info_async = AsyncMock(  # type: ignore[method-assign]
            side_effect=OSError("socket gone")
        )
        assert await service.get_server_info_async("1.2.3.4", 27015) is None

    def test_cache_delegation_passthrough(
        self, service: AsyncA2SQueryService, sample_server_info: ServerInfo
    ) -> None:
        """Offline-cache helpers delegate verbatim to the A2S cache service."""
        service._cache.is_server_cached_offline = MagicMock(return_value=True)  # type: ignore[method-assign]
        service._cache.get_cached_info = MagicMock(return_value=sample_server_info)  # type: ignore[method-assign]
        service._cache.cache_server_offline = MagicMock()  # type: ignore[method-assign]
        service._cache.cache_info = MagicMock()  # type: ignore[method-assign]
        service._cache.cache_ttl = 42

        assert service.is_server_cached_offline("k") is True
        service.cache_server_offline("k")
        service._cache.cache_server_offline.assert_called_once_with("k")
        assert service.get_cached_server_info("k") is sample_server_info
        service.cache_server_info("k", sample_server_info)
        service._cache.cache_info.assert_called_once_with("k", sample_server_info)
        assert service.info_cache_ttl == 42


def test_result_wait_timeout_uses_given_max_retries() -> None:
    """The wait bound follows the configured max_retries."""
    from core.services.servers.async_a2s_query_service import _result_wait_timeout

    for max_retries in (1, 3, 5):
        backoff_sum = sum(1.0 * (2**i) for i in range(max_retries))
        expected = 2.0 * (max_retries + 1) + backoff_sum
        assert _result_wait_timeout(2.0, max_retries) == expected


def test_service_stores_configured_max_retries() -> None:
    """The wrapper exposes max_retries for the sync wait bound."""
    service = AsyncA2SQueryService(max_retries=5)
    assert service.max_retries == 5
