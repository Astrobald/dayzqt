"""
Tests for ShutdownService.

Tests the shutdown service functionality including resource cleanup,
thread pool management, and service coordination.
"""

import logging
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.services.shutdown_service import ShutdownService


class TestShutdownService:
    """Test cases for ShutdownService."""

    @pytest.fixture
    def shutdown_service(self) -> ShutdownService:
        """Create a ShutdownService instance for testing."""
        mock_ctx = MagicMock()
        return ShutdownService(mock_ctx)

    @pytest.fixture
    def shutdown_service_no_context(self) -> ShutdownService:
        """Create a ShutdownService without application context."""
        return ShutdownService(None)

    def test_shutdown_service_initialization_no_context(
        self, shutdown_service_no_context: ShutdownService
    ) -> None:
        """Test ShutdownService initialization without application context."""
        assert shutdown_service_no_context._ctx is None
        assert not shutdown_service_no_context.is_shutdown_complete

    @patch("core.utils.signal_manager.SignalManager")
    @patch("core.services.shutdown_service.GeolocationService")
    def test_shutdown_application_complete_flow(
        self,
        mock_geo_service: MagicMock,
        mock_signal_manager: MagicMock,
        shutdown_service: ShutdownService,
    ) -> None:
        """Test complete shutdown application flow."""
        # Mock thread pool injected into service (QThreadPool-like)
        mock_thread_pool = MagicMock()
        mock_thread_pool.activeThreadCount.return_value = 5
        mock_thread_pool.clear = MagicMock()
        mock_thread_pool.waitForDone = MagicMock()

        mock_signal_manager_instance = MagicMock()
        mock_signal_manager.return_value = mock_signal_manager_instance

        mock_geo_instance = MagicMock()
        mock_geo_service.get_instance.return_value = mock_geo_instance

        # Mock application context responses
        if shutdown_service._ctx is not None:
            shutdown_service._ctx.get_initialized.side_effect = (  # type: ignore[attr-defined]
                lambda name: (
                    mock_geo_instance if name == "geolocation_service" else MagicMock()
                )
            )

        # Create service with injected thread pool
        svc_with_pool = ShutdownService(
            shutdown_service._ctx,
            signal_manager=mock_signal_manager_instance,
            thread_pool=mock_thread_pool,
        )

        # Execute shutdown
        svc_with_pool.shutdown_application()

        # Verify shutdown completed
        assert svc_with_pool.is_shutdown_complete

        # Verify cleanup steps
        mock_signal_manager_instance.request_shutdown.assert_called_once()
        mock_thread_pool.clear.assert_called_once()
        mock_thread_pool.waitForDone.assert_called_once_with(3000)
        mock_thread_pool.shutdown.assert_not_called()
        mock_signal_manager_instance.cleanup.assert_called_once()
        mock_geo_instance.clear_cache.assert_called_once()

    def test_shutdown_application_with_none_context(
        self, shutdown_service_no_context: ShutdownService
    ) -> None:
        """Test shutdown application when the context is None."""
        # Should not raise an exception
        shutdown_service_no_context.shutdown_application()
        assert shutdown_service_no_context.is_shutdown_complete

    @patch("core.utils.signal_manager.SignalManager")
    @patch("PyQt6.QtCore.QThreadPool")
    def test_shutdown_application_with_thread_pool_none(
        self, mock_thread_pool: MagicMock, shutdown_service: ShutdownService
    ) -> None:
        """Test shutdown when thread pool is None."""
        # Mock thread pool returning None
        mock_thread_pool.globalInstance.return_value = None

        # Should not raise an exception
        shutdown_service.shutdown_application()
        assert shutdown_service.is_shutdown_complete

    @patch("core.utils.signal_manager.SignalManager")
    @patch("PyQt6.QtCore.QThreadPool")
    @patch("core.services.shutdown_service.async_runtime")
    def test_shutdown_steam_client_success(
        self,
        mock_async_runtime: MagicMock,
        mock_thread_pool: MagicMock,
        mock_signal_manager: MagicMock,
        shutdown_service: ShutdownService,
    ) -> None:
        """Test successful Steam client shutdown."""
        mock_async_runtime.is_running.return_value = True
        mock_async_runtime.submit_coroutine.return_value = MagicMock()

        mock_steam_client = MagicMock()
        mock_steam_client.shutdown = MagicMock()
        if shutdown_service._ctx is not None:
            shutdown_service._ctx.get_initialized.return_value = mock_steam_client  # type: ignore[attr-defined]

        shutdown_service._shutdown_steam_client()

        mock_steam_client.shutdown.assert_called_once()

    def test_shutdown_steam_client_not_found(
        self, shutdown_service: ShutdownService
    ) -> None:
        """Test shutdown when Steam client is not found."""
        if shutdown_service._ctx is not None:
            shutdown_service._ctx.get_initialized.return_value = None  # type: ignore[attr-defined]

        # Should not raise an exception
        shutdown_service._shutdown_steam_client()

        # Should log warning
        # (logging would be captured in test output)

    def test_shutdown_steam_client_context_none(
        self, shutdown_service_no_context: ShutdownService
    ) -> None:
        """Test Steam client shutdown when application context is None."""
        # Should not raise an exception
        shutdown_service_no_context._shutdown_steam_client()

    @patch("core.utils.signal_manager.SignalManager")
    @patch("PyQt6.QtCore.QThreadPool")
    @patch("core.services.shutdown_service.async_runtime")
    def test_shutdown_http_client_success(
        self,
        mock_async_runtime: MagicMock,
        mock_thread_pool: MagicMock,
        mock_signal_manager: MagicMock,
        shutdown_service: ShutdownService,
    ) -> None:
        """Test successful HTTP client shutdown."""
        mock_async_runtime.is_running.return_value = True
        mock_async_runtime.submit_coroutine.return_value = MagicMock()

        mock_http_client = MagicMock()
        mock_http_client.close = MagicMock()
        if shutdown_service._ctx is not None:
            shutdown_service._ctx.get_initialized.return_value = mock_http_client  # type: ignore[attr-defined]

        shutdown_service._shutdown_http_client()

        mock_http_client.close.assert_called_once()

    def test_shutdown_http_client_not_found(
        self, shutdown_service: ShutdownService
    ) -> None:
        """Test shutdown when HTTP client is not found."""
        if shutdown_service._ctx is not None:
            shutdown_service._ctx.get_initialized.return_value = None  # type: ignore[attr-defined]

        # Should not raise an exception
        shutdown_service._shutdown_http_client()

    def test_shutdown_http_client_context_none(
        self, shutdown_service_no_context: ShutdownService
    ) -> None:
        """Test HTTP client shutdown when application context is None."""
        # Should not raise an exception
        shutdown_service_no_context._shutdown_http_client()

    @patch("core.utils.signal_manager.SignalManager")
    def test_shutdown_background_workers(
        self, mock_signal_manager: MagicMock, shutdown_service: ShutdownService
    ) -> None:
        """Test background workers shutdown."""
        mock_signal_manager_instance = MagicMock()
        mock_signal_manager.return_value = mock_signal_manager_instance

        # Execute background workers shutdown
        shutdown_service._shutdown_background_workers()

        # Verify shutdown was requested
        mock_signal_manager_instance.request_shutdown.assert_called_once()

    def test_shutdown_thread_pool(self, shutdown_service: ShutdownService) -> None:
        """Test thread pool shutdown with an injected QThreadPool-like pool."""
        mock_thread_pool = MagicMock()
        mock_thread_pool.activeThreadCount.return_value = 3
        mock_thread_pool.clear = MagicMock()
        mock_thread_pool.waitForDone = MagicMock()

        # Execute thread pool shutdown with injected pool
        svc = ShutdownService(None, thread_pool=mock_thread_pool)
        svc._shutdown_thread_pool()

        # Verify shutdown steps
        mock_thread_pool.clear.assert_called_once()
        mock_thread_pool.waitForDone.assert_called_once_with(3000)
        mock_thread_pool.shutdown.assert_not_called()

    def test_shutdown_thread_pool_executor(
        self, shutdown_service: ShutdownService
    ) -> None:
        """Test thread pool shutdown with a ThreadPoolExecutor-like pool."""
        mock_thread_pool = MagicMock()
        mock_thread_pool.activeThreadCount.return_value = 3
        del mock_thread_pool.clear
        del mock_thread_pool.waitForDone
        calls: list[dict[str, Any]] = []

        def fake_shutdown(*, wait: bool, cancel_futures: bool) -> None:
            calls.append({"wait": wait, "cancel_futures": cancel_futures})

        mock_thread_pool.shutdown = fake_shutdown

        svc = ShutdownService(None, thread_pool=mock_thread_pool)
        svc._shutdown_thread_pool()

        assert calls == [{"wait": False, "cancel_futures": True}]

    @patch("PyQt6.QtCore.QThreadPool")
    def test_shutdown_thread_pool_none(
        self, mock_thread_pool: MagicMock, shutdown_service: ShutdownService
    ) -> None:
        """Test thread pool shutdown when pool is None."""
        mock_thread_pool.globalInstance.return_value = None

        # Should not raise an exception
        shutdown_service._shutdown_thread_pool()

    @patch("core.utils.signal_manager.SignalManager")
    def test_cleanup_ui_components(
        self, mock_signal_manager: MagicMock, shutdown_service: ShutdownService
    ) -> None:
        """Test UI components cleanup."""
        mock_signal_manager_instance = MagicMock()
        mock_signal_manager.return_value = mock_signal_manager_instance

        # Execute UI cleanup
        shutdown_service._cleanup_ui_components()

        # Verify cleanup was called
        mock_signal_manager_instance.cleanup.assert_called_once()

    @patch("core.services.shutdown_service.GeolocationService")
    def test_cleanup_services(
        self, mock_geo_service: MagicMock, shutdown_service: ShutdownService
    ) -> None:
        """Test services cleanup."""
        mock_geo_instance = MagicMock()
        mock_geo_service.get_instance.return_value = mock_geo_instance

        # Resolve the geolocation service from the application context
        if shutdown_service._ctx is not None:
            shutdown_service._ctx.get_initialized.side_effect = (  # type: ignore[attr-defined]
                lambda name: (
                    mock_geo_instance if name == "geolocation_service" else None
                )
            )

        # Execute services cleanup
        shutdown_service._cleanup_services()

        # Verify cleanup was called
        mock_geo_instance.clear_cache.assert_called_once()

    def test_cleanup_network_resources(self, shutdown_service: ShutdownService) -> None:
        """Test network resources cleanup."""
        # Mock application context to return None for all services
        if shutdown_service._ctx is not None:
            shutdown_service._ctx.get_initialized.return_value = None  # type: ignore[attr-defined]

        # Should not raise an exception
        shutdown_service._cleanup_network_resources()

    @patch("core.utils.signal_manager.SignalManager")
    @patch("PyQt6.QtCore.QThreadPool")
    @patch("core.services.shutdown_service.GeolocationService")
    def test_shutdown_application_error_handling(
        self,
        mock_geo_service: MagicMock,
        mock_thread_pool: MagicMock,
        mock_signal_manager: MagicMock,
        shutdown_service: ShutdownService,
    ) -> None:
        """Test error handling during shutdown."""
        # Mock dependencies to raise exceptions
        mock_signal_manager.return_value.request_shutdown.side_effect = RuntimeError(
            "Test error"
        )

        with pytest.raises(RuntimeError, match="Test error"):
            shutdown_service.shutdown_application()

        # Should not be marked as complete
        assert not shutdown_service.is_shutdown_complete

    @patch("core.utils.signal_manager.SignalManager")
    @patch("PyQt6.QtCore.QThreadPool")
    def test_shutdown_application_partial_failure(
        self,
        mock_thread_pool: MagicMock,
        mock_signal_manager: MagicMock,
        shutdown_service: ShutdownService,
    ) -> None:
        """Test shutdown with partial failures."""
        # Mock signal manager to work
        mock_signal_manager_instance = MagicMock()
        mock_signal_manager.return_value = mock_signal_manager_instance

        # Mock thread pool to fail
        mock_global_instance = MagicMock()
        mock_global_instance.clear.side_effect = RuntimeError("Thread pool error")
        mock_thread_pool.globalInstance.return_value = mock_global_instance

        # Should handle the error gracefully
        shutdown_service.shutdown_application()

        # Should still be marked as complete despite partial failure
        assert shutdown_service.is_shutdown_complete

    def test_shutdown_service_logging(
        self, shutdown_service: ShutdownService, caplog: Any
    ) -> None:
        """Test that shutdown service logs appropriately."""
        with caplog.at_level(logging.INFO):
            shutdown_service.shutdown_application()

        # Should log shutdown start and completion
        assert "Starting application shutdown" in caplog.text
        assert "Application shutdown completed successfully" in caplog.text

    @patch("core.services.shutdown_service.async_runtime")
    def test_shutdown_service_timeout_handling(
        self, mock_async_runtime: MagicMock, shutdown_service: ShutdownService
    ) -> None:
        """Test timeout handling in service shutdown."""
        # Mock service with timeout
        mock_service = MagicMock()
        mock_service.shutdown = AsyncMock()
        if shutdown_service._ctx is not None:
            shutdown_service._ctx.get_initialized.return_value = mock_service  # type: ignore[attr-defined]

        # Mock async runtime to raise timeout
        mock_async_runtime.submit_coroutine.side_effect = TimeoutError("Timeout")

        # Should handle timeout gracefully
        shutdown_service._shutdown_steam_client()

        # Should not raise exception to caller
        # (error would be logged)

    def test_shutdown_service_property_access(
        self, shutdown_service: ShutdownService
    ) -> None:
        """Test shutdown service property access."""
        # Initially should not be complete
        assert not shutdown_service.is_shutdown_complete

        # Mark as complete
        shutdown_service._shutdown_complete = True
        assert shutdown_service.is_shutdown_complete

    @patch("core.services.shutdown_service.async_runtime")
    def test_shutdown_service_coroutine_handling(
        self, mock_async_runtime: MagicMock, shutdown_service: ShutdownService
    ) -> None:
        """Test proper handling of coroutines."""
        mock_service = MagicMock()
        mock_service.close = AsyncMock()
        if shutdown_service._ctx is not None:
            shutdown_service._ctx.get_initialized.return_value = mock_service  # type: ignore[attr-defined]

        mock_future = MagicMock()
        mock_async_runtime.submit_coroutine.return_value = mock_future

        shutdown_service._shutdown_http_client()

        # Verify close was called
        mock_service.close.assert_called_once()
        # Verify coroutine was submitted
        assert mock_async_runtime.submit_coroutine.call_count >= 1
        mock_future.result.assert_called_once_with(timeout=5.0)

    def test_shutdown_service_none_context_methods(
        self, shutdown_service_no_context: ShutdownService
    ) -> None:
        """Test all methods when application context is None."""
        # All methods should handle a None context gracefully
        shutdown_service_no_context._shutdown_steam_client()
        shutdown_service_no_context._shutdown_http_client()
        shutdown_service_no_context._cleanup_network_resources()

        # Should not raise any exceptions
        assert True

    def test_shutdown_service_service_not_found_methods(
        self, shutdown_service: ShutdownService
    ) -> None:
        """Test methods when services are not found."""
        # Make all service lookups return None
        if shutdown_service._ctx is not None:
            shutdown_service._ctx.get_initialized.return_value = None  # type: ignore[attr-defined]

        # All methods should handle missing services gracefully
        shutdown_service._shutdown_steam_client()
        shutdown_service._shutdown_http_client()
        shutdown_service._cleanup_network_resources()

        # Should not raise any exceptions
        assert True


class TestShutdownApplicationAsync:
    """Tests for the asynchronous shutdown sequence."""

    @pytest.mark.asyncio
    async def test_shutdown_application_async_completes(self) -> None:
        """The async sequence completes and closes every network client."""
        steam_client = MagicMock()
        steam_client.shutdown = AsyncMock()
        http_client = MagicMock()
        http_client.close = AsyncMock()
        bm_client = MagicMock()
        bm_client.close = AsyncMock()
        preferences = MagicMock()
        preferences.get.return_value = False

        ctx = MagicMock()
        services: dict[str, Any] = {
            "steam_user_api_client": steam_client,
            "async_http_client": http_client,
            "battlemetrics_api_client": bm_client,
            "preferences_controller": preferences,
        }
        ctx.get_initialized.side_effect = lambda key: services.get(key)
        ctx.has_service.return_value = False
        shutdown_service = ShutdownService(ctx)

        with (
            patch("PyQt6.QtCore.QThreadPool"),
            patch("core.utils.signal_manager.SignalManager"),
            patch("core.services.shutdown_service.GeolocationService"),
        ):
            await shutdown_service.shutdown_application_async()

        assert shutdown_service.is_shutdown_complete
        steam_client.shutdown.assert_awaited_once()
        http_client.close.assert_awaited_once()
        bm_client.close.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_shutdown_application_async_hung_close_times_out(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A network close that never returns is bounded, not a hang."""
        import asyncio

        async def _hang() -> None:
            await asyncio.Event().wait()

        http_client = MagicMock()
        http_client.close = AsyncMock(side_effect=_hang)
        ctx = MagicMock()
        ctx.get_initialized.side_effect = lambda key: (
            http_client if key == "async_http_client" else None
        )
        shutdown_service = ShutdownService(ctx)
        monkeypatch.setattr(
            "core.services.shutdown_service._CLOSE_TIMEOUT_SECONDS", 0.1
        )

        with (
            patch("PyQt6.QtCore.QThreadPool"),
            patch("core.utils.signal_manager.SignalManager"),
            patch("core.services.shutdown_service.GeolocationService"),
        ):
            await shutdown_service.shutdown_application_async()

        assert shutdown_service.is_shutdown_complete

    @pytest.mark.asyncio
    async def test_shutdown_application_async_suppressing_close_is_abandoned(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A close suppressing CancelledError is abandoned at the bound.

        The shielded wait returns at the timeout instead of waiting for
        the cancellation-suppressing cleanup tail to finish.
        """
        import asyncio
        import time

        async def _suppressing_close() -> None:
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                await asyncio.sleep(0.3)

        http_client = MagicMock()
        http_client.close = AsyncMock(side_effect=_suppressing_close)
        ctx = MagicMock()
        ctx.get_initialized.side_effect = lambda key: (
            http_client if key == "async_http_client" else None
        )
        shutdown_service = ShutdownService(ctx)
        monkeypatch.setattr(
            "core.services.shutdown_service._CLOSE_TIMEOUT_SECONDS", 0.1
        )

        with (
            patch("PyQt6.QtCore.QThreadPool"),
            patch("core.utils.signal_manager.SignalManager"),
            patch("core.services.shutdown_service.GeolocationService"),
        ):
            start = time.monotonic()
            await shutdown_service.shutdown_application_async()
            elapsed = time.monotonic() - start

        assert shutdown_service.is_shutdown_complete
        assert elapsed < 0.29

    @pytest.mark.asyncio
    async def test_close_failure_before_bound_is_not_double_logged(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Ordinary close failures keep single logging (no abandoned tag)."""
        import asyncio

        from core.services import shutdown_service as shutdown_module

        callback = MagicMock()
        monkeypatch.setattr(shutdown_module, "_log_abandoned_close_failure", callback)

        async def _fail() -> None:
            raise ValueError("close boom")

        with pytest.raises(ValueError, match="close boom"):
            await shutdown_module._await_close_with_timeout(_fail())
        # Let any registered done-callbacks fire.
        await asyncio.sleep(0)
        callback.assert_not_called()

        async def _raise_timeout() -> None:
            raise TimeoutError("inner timeout")

        with pytest.raises(TimeoutError, match="inner timeout"):
            await shutdown_module._await_close_with_timeout(_raise_timeout())
        await asyncio.sleep(0)
        callback.assert_not_called()

    @pytest.mark.asyncio
    async def test_shutdown_application_async_handles_missing_context(self) -> None:
        """A missing context completes the sequence without raising."""
        shutdown_service = ShutdownService(None)

        with (
            patch("PyQt6.QtCore.QThreadPool"),
            patch("core.utils.signal_manager.SignalManager"),
            patch("core.services.shutdown_service.GeolocationService"),
        ):
            await shutdown_service.shutdown_application_async()

        assert shutdown_service.is_shutdown_complete


class TestShutdownServiceRemainingBranches:
    """Exception handlers and edge branches missed by earlier tests."""

    def test_cleanup_ui_components_exception(self) -> None:
        sm = MagicMock()
        sm.cleanup.side_effect = RuntimeError("cleanup fail")
        svc = ShutdownService(None, signal_manager=sm)
        svc._cleanup_ui_components()

    def test_cleanup_services_geolocation_exception(self) -> None:
        svc = ShutdownService(None)
        with patch("core.services.shutdown_service.GeolocationService") as geo:
            geo.get_instance.side_effect = OSError("geo fail")
            svc._cleanup_services()

    def test_cleanup_services_cache_shutdown_error(self) -> None:
        ctx = MagicMock()
        ctx.has_service.return_value = True
        svc_inst = MagicMock()
        svc_inst.shutdown.side_effect = RuntimeError("svc fail")
        ctx.get.return_value = svc_inst
        svc = ShutdownService(ctx)
        svc._cleanup_services()

    def test_cleanup_network_resources_exception(self) -> None:
        ctx = MagicMock()
        svc = ShutdownService(ctx)
        with patch.object(svc, "_shutdown_steam_client", side_effect=RuntimeError("x")):
            svc._cleanup_network_resources()

    @patch("core.services.shutdown_service.async_runtime")
    def test_shutdown_http_client_close_error(self, mock_rt: MagicMock) -> None:
        mock_rt.is_running.return_value = True
        fut = MagicMock()
        fut.result.side_effect = RuntimeError("timeout")
        mock_rt.submit_coroutine.return_value = fut
        ctx = MagicMock()
        client = MagicMock()
        client.close = AsyncMock()
        ctx.get.return_value = client
        svc = ShutdownService(ctx)
        svc._shutdown_http_client()

    @patch("core.services.shutdown_service.async_runtime")
    def test_shutdown_battlemetrics_client_branches(self, mock_rt: MagicMock) -> None:
        mock_rt.is_running.return_value = True
        fut = MagicMock()
        mock_rt.submit_coroutine.return_value = fut

        # bm client None -> early return
        ctx = MagicMock()
        ctx.get.return_value = None
        svc = ShutdownService(ctx)
        svc._shutdown_battlemetrics_client()

        # bm client with close -> submit_coroutine path
        bm = MagicMock()
        bm.close = AsyncMock()
        ctx2 = MagicMock()
        ctx2.get.side_effect = lambda k: (
            bm if k == "battlemetrics_api_client" else None
        )
        svc2 = ShutdownService(ctx2)
        svc2._shutdown_battlemetrics_client()
        mock_rt.submit_coroutine.assert_called()

        # exception -> warning
        mock_rt.submit_coroutine.return_value.result.side_effect = RuntimeError(
            "future fail"
        )
        ctx3 = MagicMock()
        bm3 = MagicMock()
        bm3.close = AsyncMock()
        ctx3.get.side_effect = lambda k: (
            bm3 if k == "battlemetrics_api_client" else None
        )
        svc3 = ShutdownService(ctx3)
        svc3._shutdown_battlemetrics_client()

    @pytest.mark.asyncio
    async def test_aclose_steam_user_api_branches(self) -> None:
        # client None -> warning + return
        ctx = MagicMock()
        ctx.get.return_value = None
        svc = ShutdownService(ctx)
        await svc._aclose_steam_user_api()

        # shutdown raises -> except
        client = MagicMock()
        client.shutdown = AsyncMock(side_effect=RuntimeError("boom"))
        ctx2 = MagicMock()
        ctx2.get.return_value = client
        svc2 = ShutdownService(ctx2)
        await svc2._aclose_steam_user_api()

    @pytest.mark.asyncio
    async def test_aclose_http_client_branches(self) -> None:
        ctx = MagicMock()
        ctx.get.return_value = None
        svc = ShutdownService(ctx)
        await svc._aclose_http_client()

        client = MagicMock()
        client.close = AsyncMock(side_effect=OSError("net"))
        ctx2 = MagicMock()
        ctx2.get.return_value = client
        svc2 = ShutdownService(ctx2)
        await svc2._aclose_http_client()

    @pytest.mark.asyncio
    async def test_aclose_battlemetrics_client_branches(self) -> None:
        # client None -> return
        ctx = MagicMock()
        ctx.get.return_value = None
        svc = ShutdownService(ctx)
        await svc._aclose_battlemetrics_client()

        # close raises -> except
        bm = MagicMock()
        bm.close = AsyncMock(side_effect=ValueError("bad"))
        ctx2 = MagicMock()
        ctx2.get.side_effect = lambda k: (
            bm if k == "battlemetrics_api_client" else None
        )
        svc2 = ShutdownService(ctx2)
        await svc2._aclose_battlemetrics_client()

        # enabled preference -> debug log path
        bm_ok = MagicMock()
        bm_ok.close = AsyncMock()
        ctx3 = MagicMock()
        ctx3.get.side_effect = lambda k: {
            "battlemetrics_api_client": bm_ok,
            "preferences_controller": {"battlemetrics_api_enabled": True},
        }.get(k)
        svc3 = ShutdownService(ctx3)
        await svc3._aclose_battlemetrics_client()

    @patch("core.services.shutdown_service.async_runtime")
    def test_shutdown_async_runtime_branches(self, mock_rt: MagicMock) -> None:
        # running -> stop called
        mock_rt.is_running.return_value = True
        svc = ShutdownService(None)
        svc._shutdown_async_runtime()
        mock_rt.stop.assert_called_once()

        # exception -> warning
        mock_rt.is_running.side_effect = RuntimeError("rt fail")
        svc._shutdown_async_runtime()

    @patch("core.services.shutdown_service.async_runtime")
    def test_shutdown_battlemetrics_ctx_none(self, mock_rt: MagicMock) -> None:
        svc = ShutdownService(None)
        svc._shutdown_battlemetrics_client()

    @patch("core.services.shutdown_service.async_runtime")
    def test_shutdown_battlemetrics_enabled_logs(self, mock_rt: MagicMock) -> None:
        mock_rt.is_running.return_value = True
        mock_rt.submit_coroutine.return_value = MagicMock()
        bm = MagicMock()
        bm.close = AsyncMock()
        prefs = {"battlemetrics_api_enabled": True}
        ctx = MagicMock()
        ctx.get.side_effect = lambda k: {
            "battlemetrics_api_client": bm,
            "preferences_controller": prefs,
        }.get(k)
        svc = ShutdownService(ctx)
        svc._shutdown_battlemetrics_client()

    def test_cleanup_services_ctx_bool_raises(self) -> None:
        ctx = MagicMock()
        ctx.__bool__.side_effect = RuntimeError("bool fail")
        svc = ShutdownService(ctx)
        svc._cleanup_services()
