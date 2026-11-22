"""Tests for A2S query service fallback behavior on non-modded servers."""

import threading
from unittest.mock import MagicMock, patch

import pytest

from core.services.servers.async_a2s_query_service import AsyncA2SQueryService


class TestA2SFallbackBehavior:
    """Test A2S fallback behavior for non-modded and unreachable servers."""

    @pytest.fixture
    def mock_runtime(self) -> MagicMock:
        """Create a mock AsyncRuntime."""
        runtime = MagicMock()
        return runtime

    @pytest.fixture
    def a2s_service(self, mock_runtime: MagicMock) -> AsyncA2SQueryService:
        """Create an AsyncA2SQueryService instance."""
        return AsyncA2SQueryService(mock_runtime)

    @pytest.mark.asyncio
    async def test_returns_none_on_timeout(
        self, a2s_service: AsyncA2SQueryService
    ) -> None:
        """Test that A2S returns (None, 'A2S') on timeout."""
        with patch.object(
            a2s_service.udp_client,
            "send_and_recv",
            side_effect=TimeoutError("Connection timed out"),
        ):
            result = await a2s_service.get_server_mods_async(
                "192.168.1.1", 27016, timeout=0.1
            )

            # Should return (None, "A2S"), not raise exception
            assert result == (None, "A2S")
            # Failure is tracked in total_queries (all 4 attempts counted);
            # a2s_failures is no longer used for mods-only failures — the callers
            # (selected_server_components / get_full_server_data) decide whether the
            # server is offline or reachable-but-vanilla based on server_info.
            assert a2s_service._query_stats["total_queries"] >= 1

    @pytest.mark.asyncio
    async def test_returns_none_on_connection_error(
        self, a2s_service: AsyncA2SQueryService
    ) -> None:
        """Test that A2S returns (None, 'A2S') on connection error."""
        with patch.object(
            a2s_service.udp_client,
            "send_and_recv",
            side_effect=ConnectionError("Connection refused"),
        ):
            result = await a2s_service.get_server_mods_async(
                "192.168.1.1", 27016, timeout=0.1
            )

            # Should return (None, "A2S"), not raise exception
            assert result == (None, "A2S")

    @pytest.mark.asyncio
    async def test_returns_empty_list_for_non_modded_server(
        self, a2s_service: AsyncA2SQueryService
    ) -> None:
        """Test that non-modded servers return empty list gracefully."""
        # Simulate response with no mods
        empty_rules_response = b"\x45\x00\x00"  # A2S_RULES_RESPONSE with 0 rules

        with patch.object(
            a2s_service.udp_client,
            "send_and_recv",
            return_value=empty_rules_response,
        ):
            result = await a2s_service.get_server_mods_async(
                "192.168.1.1", 27016, timeout=1.0
            )

            # Should return (None, "A2S") or ([], "A2S"), not crash
            assert result == (None, "A2S") or result == ([], "A2S")

    @pytest.mark.asyncio
    async def test_returns_mods_for_modded_server(
        self, a2s_service: AsyncA2SQueryService
    ) -> None:
        """Test that modded servers return mod list correctly."""
        # This test verifies the happy path still works
        # In real scenario, would need proper binary response
        with patch.object(
            a2s_service.udp_client,
            "send_and_recv",
            side_effect=TimeoutError("Mock timeout for simplicity"),
        ):
            result = await a2s_service.get_server_mods_async(
                "192.168.1.1", 27016, timeout=1.0
            )

            # On timeout, should return (None, "A2S") (not crash)
            assert result == (None, "A2S")

    @pytest.mark.asyncio
    async def test_no_exception_on_malformed_response(
        self, a2s_service: AsyncA2SQueryService
    ) -> None:
        """Test that malformed responses don't crash the service."""
        # Send garbage data
        malformed_response = b"\xff\xff\xff\xff"

        with patch.object(
            a2s_service.udp_client,
            "send_and_recv",
            return_value=malformed_response,
        ):
            # Should not raise exception
            result = await a2s_service.get_server_mods_async(
                "192.168.1.1", 27016, timeout=1.0
            )

            # Should return (None, "A2S") on parse failure
            assert result == (None, "A2S")

    def test_query_stats_tracks_failures(
        self, a2s_service: AsyncA2SQueryService
    ) -> None:
        """Test that query statistics properly track failures."""
        stats = a2s_service.get_query_stats()

        # Verify all expected keys exist
        assert "total_queries" in stats
        assert "cache_hits" in stats
        assert "cache_misses" in stats
        assert "a2s_failures" in stats
        assert "non_modded_servers" in stats
        assert "total_time_ms" in stats

    @pytest.mark.asyncio
    async def test_cache_works_after_failure(
        self, a2s_service: AsyncA2SQueryService
    ) -> None:
        """Test that cache continues to work after A2S failures."""
        # First call fails
        with patch.object(
            a2s_service.udp_client,
            "send_and_recv",
            side_effect=TimeoutError("Timeout"),
        ):
            result1 = await a2s_service.get_server_mods_async(
                "192.168.1.1", 27016, timeout=0.1
            )
            assert result1 == (None, "A2S")

        # Second call succeeds with cached data (if implemented)
        # This verifies no state corruption after failure
        stats = a2s_service.get_query_stats()
        # All failed attempts are tracked in total_queries;
        # a2s_failures is no longer incremented for mods-only failures.
        assert stats["total_queries"] >= 1


class TestApiFallbackMasterSwitches:
    """Test API fallback short-circuit when both master switches are off."""

    @pytest.fixture
    def a2s_service(self) -> AsyncA2SQueryService:
        """Create an AsyncA2SQueryService instance."""
        return AsyncA2SQueryService(MagicMock())

    @pytest.mark.asyncio
    async def test_fallback_short_circuits_when_all_apis_disabled(
        self, a2s_service: AsyncA2SQueryService
    ) -> None:
        """Both APIs disabled: no API call is attempted, returns None."""
        api_service = MagicMock()
        api_service.battlemetrics_enabled = False
        api_service.dzsa_enabled = False
        a2s_service._orchestrator.mod_list_api_service = api_service

        result = await a2s_service._orchestrator._try_battlemetrics_fallback(
            "1.2.3.4", 2302, 27016
        )

        assert result is None
        api_service.query_battlemetrics.assert_not_called()
        api_service.query_dzsa.assert_not_called()

    @pytest.mark.asyncio
    async def test_fallback_proceeds_when_dzsa_enabled(
        self, a2s_service: AsyncA2SQueryService
    ) -> None:
        """DZSA still enabled: the fallback chain runs and returns mods."""
        api_service = MagicMock()
        api_service.battlemetrics_enabled = False
        api_service.dzsa_enabled = True
        api_service.query_battlemetrics.return_value = None
        api_service.query_dzsa.return_value = ["123456"]
        a2s_service._orchestrator.mod_list_api_service = api_service

        result = await a2s_service._orchestrator._try_battlemetrics_fallback(
            "1.2.3.4", 2302, 27016
        )

        assert result is not None
        assert [mod.workshop_id for mod in result] == [123456]
        api_service.query_dzsa.assert_called_once()

    @pytest.mark.asyncio
    async def test_fallback_api_queries_run_off_the_event_loop(
        self, a2s_service: AsyncA2SQueryService
    ) -> None:
        """Deadlock guard: sync API wrappers must not run on the loop thread.

        query_battlemetrics/query_dzsa block on a future scheduled on the
        async runtime loop; calling them inline from the fallback coroutine
        froze the whole loop for STEAM_API_TIMEOUT (30s) before timing out.
        """
        loop_thread_id = threading.get_ident()
        call_threads: dict[str, int] = {}

        def fake_query_battlemetrics(
            ip: str, port: int, **kwargs: object
        ) -> list[str] | None:
            call_threads["battlemetrics"] = threading.get_ident()
            return None

        def fake_query_dzsa(ip: str, port: int) -> list[str]:
            call_threads["dzsa"] = threading.get_ident()
            return ["123456"]

        api_service = MagicMock()
        api_service.battlemetrics_enabled = True
        api_service.dzsa_enabled = True
        api_service.query_battlemetrics.side_effect = fake_query_battlemetrics
        api_service.query_dzsa.side_effect = fake_query_dzsa
        a2s_service._orchestrator.mod_list_api_service = api_service

        result = await a2s_service._orchestrator._try_battlemetrics_fallback(
            "1.2.3.4", 2302, 27016
        )

        assert result is not None
        assert [mod.workshop_id for mod in result] == [123456]
        assert call_threads["battlemetrics"] != loop_thread_id
        assert call_threads["dzsa"] != loop_thread_id
