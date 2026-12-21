"""Shutdown Service - Application Cleanup and Resource Management.

Centralized service for handling application shutdown operations.
Extracts shutdown logic from UI components to follow SRP principles.

Responsibilities:
- Thread pool shutdown coordination
- Background worker cleanup
- Service cleanup coordination
- Graceful shutdown with timeouts
"""

import asyncio
import inspect
from collections.abc import Awaitable, Callable
from typing import Any

from core.application_context import ApplicationContext
from core.async_runtime import async_runtime
from core.interfaces.infrastructure_interfaces import IShutdownService
from core.services.geolocation.geolocation_service.main import GeolocationService
from core.utils.exceptions import EXPECTED_ERRORS
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

# Bound for each network client close, mirroring the synchronous
# shutdown path's future.result(timeout=5.0): a hung close must not
# stall application shutdown indefinitely.
_CLOSE_TIMEOUT_SECONDS = 5.0


def _log_abandoned_close_failure(task: asyncio.Task[Any]) -> None:
    """Log a failure from a close task abandoned at its timeout."""
    if task.cancelled():
        return
    try:
        exc = task.exception()
    except asyncio.CancelledError:
        return
    if exc is not None:
        logger.error(f"Abandoned network close failed: {exc}")


async def _await_close_with_timeout(coro: Awaitable[Any]) -> None:
    """Await a network close with a hard bound.

    ``asyncio.wait_for`` alone waits for cancellation to be honoured,
    so a close that suppresses ``CancelledError`` could still stall
    shutdown. Shielding the inner task aligns with the synchronous
    path (``future.result(timeout=...)``): at the bound, shutdown
    proceeds and the close is abandoned in the background, its
    eventual failure logged instead of lost.
    """
    task = asyncio.ensure_future(coro)
    try:
        await asyncio.wait_for(asyncio.shield(task), timeout=_CLOSE_TIMEOUT_SECONDS)
    except TimeoutError:
        # A timeout raised by the coroutine itself leaves the task done:
        # only a still-running task was actually abandoned at the bound,
        # so only then attach the failure logger (avoids double-logging
        # ordinary close failures, which callers log as warnings).
        if not task.done():
            task.add_done_callback(_log_abandoned_close_failure)
        raise


class ShutdownService(IShutdownService):
    """Service for handling application shutdown operations."""

    def __init__(
        self,
        ctx: ApplicationContext | None = None,
        signal_manager: Any | None = None,
        thread_pool: Any | None = None,
    ) -> None:
        """Initialize shutdown service with optional dependencies.

        Args:
            ctx: Application context for resolving services.
            signal_manager: Signal manager for background worker cleanup.
            thread_pool: Thread pool to shut down (``clear`` /
                ``waitForDone`` or ``shutdown``); optional,
                defaults to None which means no thread pool shutdown.

        """
        self._ctx = ctx
        self._signal_manager = signal_manager
        self._thread_pool = thread_pool
        self._shutdown_complete = False

    def shutdown_application(self) -> None:
        """Execute complete application shutdown sequence."""
        logger.info("Starting application shutdown...")

        self._shutdown_background_workers()
        self._cleanup_ui_components()
        self._cleanup_services()
        self._cleanup_network_resources()
        self._shutdown_thread_pool()
        self._shutdown_async_runtime()

        self._shutdown_complete = True
        logger.info("Application shutdown completed successfully")

    async def shutdown_application_async(self) -> None:
        """Execute the shutdown sequence from a running event loop.

        Network clients are closed directly on the current loop (each
        session hops to its owning loop when needed), then the
        synchronous cleanup steps run in the same order as
        shutdown_application().
        """
        logger.info("Starting application shutdown...")

        self._shutdown_background_workers()
        self._cleanup_ui_components()
        self._cleanup_services()
        await self._aclose_network_resources()

        # Let the running loop process any pending aiohttp connector
        # close work before the runtime/loop is torn down.
        await asyncio.sleep(0)

        self._shutdown_thread_pool()
        self._shutdown_async_runtime()

        self._shutdown_complete = True
        logger.info("Application shutdown completed successfully")

    def _shutdown_background_workers(self) -> None:
        """Shutdown background workers gracefully."""
        signal_manager = self._signal_manager
        if signal_manager is None:
            from core.utils.signal_manager import SignalManager

            signal_manager = SignalManager()
        signal_manager.request_shutdown()
        logger.info("Requested graceful shutdown of all background workers")

    def _shutdown_thread_pool(self) -> None:
        """Shutdown thread pool with timeout.

        Uses the injected thread_pool if available, otherwise falls back to
        concurrent.futures for thread pool management without requiring PyQt6.
        """
        try:
            thread_pool = self._thread_pool
            if thread_pool is None:
                # No thread pool configured - use AsyncRuntime or just log
                # In CLI mode, threads are typically daemon and die with the process
                logger.info(
                    "No thread pool configured, proceeding with application shutdown"
                )
                return

            active_count = getattr(thread_pool, "activeThreadCount", None)
            active = active_count() if callable(active_count) else "unknown"
            logger.info(f"Shutting down thread pool with {active} active threads")

            # Cancel all pending tasks (QThreadPool only)
            clear = getattr(thread_pool, "clear", None)
            if callable(clear):
                clear()

            # Wait for active work to finish (with timeout): QThreadPool uses
            # waitForDone(ms), ThreadPoolExecutor uses shutdown(wait=True)
            wait_for_done = getattr(thread_pool, "waitForDone", None)
            shutdown = getattr(thread_pool, "shutdown", None)
            if callable(wait_for_done):
                wait_for_done(3000)
            elif callable(shutdown):
                # Bound the wait: ThreadPoolExecutor supports
                # cancel_futures (Python 3.9+), so pending tasks
                # are cancelled instead of blocking shutdown.
                if "cancel_futures" in inspect.signature(shutdown).parameters:
                    shutdown(wait=False, cancel_futures=True)
                else:
                    shutdown(wait=False)
            logger.info("Thread pool shutdown completed")
        except EXPECTED_ERRORS as e:
            logger.warning(f"Error during thread pool shutdown: {e}")

    def _cleanup_ui_components(self) -> None:
        """Clean up UI components and managers."""
        try:
            # Clean up WorkerSignals to prevent RuntimeError
            signal_manager = self._signal_manager
            if signal_manager is None:
                from core.utils.signal_manager import SignalManager

                signal_manager = SignalManager()
            signal_manager.cleanup()
            logger.info("Cleaned up WorkerSignals instances on application close.")
        except EXPECTED_ERRORS as e:
            logger.warning(f"Error cleaning up UI components: {e}")

    def _cleanup_services(self) -> None:
        """Clean up application services."""
        try:
            # Clean up geolocation service (manually unlinks WAL/SHM).
            # Prefer the context instance; fall back to the singleton when
            # the context is unavailable.
            geolocation_service = None
            if self._ctx is not None:
                geolocation_service = self._ctx.get_initialized("geolocation_service")
            if geolocation_service is None:
                geolocation_service = GeolocationService.get_instance()
            geolocation_service.clear_cache()
            logger.info("Cleaned up geolocation service on application close.")
        except EXPECTED_ERRORS as e:
            logger.warning(f"Error cleaning up geolocation service: {e}")

        # Clean up the external link service's lazy I/O executor, if created.
        try:
            if self._ctx is not None:
                external_links = self._ctx.get_initialized("external_link_service")
                if external_links is not None and callable(
                    getattr(external_links, "close", None)
                ):
                    external_links.close()
                    logger.info(
                        "Cleaned up external link service on application close."
                    )
        except EXPECTED_ERRORS as e:
            logger.warning(f"Error cleaning up external link service: {e}")

        # Clean up SQLite cache services
        try:
            if self._ctx:
                for service_name in ["servers_cache_service", "mods_cache_service"]:
                    try:
                        # Only resolve if already initialized to avoid creating them during shutdown
                        service = self._ctx.get_initialized(service_name)
                        if (
                            service is not None
                            and hasattr(service, "shutdown")
                            and callable(service.shutdown)
                        ):
                            service.shutdown()
                            logger.info(
                                f"Cleaned up {service_name} on application close."
                            )
                    except (
                        AttributeError,
                        RuntimeError,
                        OSError,
                        ValueError,
                        TypeError,
                    ) as e:
                        logger.debug(f"Failed to shutdown {service_name}: {e}")
        except EXPECTED_ERRORS as e:
            logger.warning(f"Error cleaning up cache services: {e}")

    def _cleanup_network_resources(self) -> None:
        """Clean up network resources and sessions."""
        try:
            if self._ctx:
                self._shutdown_steam_client()
                self._shutdown_http_client()
                self._shutdown_battlemetrics_client()
        except EXPECTED_ERRORS as e:
            logger.warning(f"Error cleaning up network resources: {e}")

    def _shutdown_steam_client(self) -> None:
        """Shutdown SteamUserAPIClient session."""
        try:
            if self._ctx is None:
                logger.warning(
                    "Application context is None, skipping Steam client shutdown"
                )
                return
            steam_user_api_client = self._ctx.get_initialized("steam_user_api_client")
            if steam_user_api_client is None:
                logger.warning("SteamUserAPIClient not found in application context")
                return
            if hasattr(steam_user_api_client, "shutdown") and callable(
                steam_user_api_client.shutdown
            ):
                if async_runtime.is_running():
                    async_runtime.submit_coroutine(
                        steam_user_api_client.shutdown()
                    ).result(timeout=5.0)
                logger.debug("SteamUserAPIClient session closed")
        except EXPECTED_ERRORS as e:
            logger.warning(f"Error shutting down SteamUserAPIClient: {e}")

    def _shutdown_http_client(self) -> None:
        """Shutdown AsyncHttpClient shared session."""
        try:
            if self._ctx is None:
                logger.warning(
                    "Application context is None, skipping HTTP client shutdown"
                )
                return
            async_http_client = self._ctx.get_initialized("async_http_client")
            if async_http_client is None:
                logger.warning("AsyncHttpClient not found in application context")
                return
            if hasattr(async_http_client, "close") and callable(
                async_http_client.close
            ):
                if async_runtime.is_running():
                    async_runtime.submit_coroutine(async_http_client.close()).result(
                        timeout=5.0
                    )
                logger.debug("AsyncHttpClient session closed")
        except EXPECTED_ERRORS as e:
            logger.warning(f"Error shutting down AsyncHttpClient: {e}")

    def _shutdown_battlemetrics_client(self) -> None:
        """Shutdown BattleMetrics API client session."""
        try:
            if self._ctx is None:
                return
            bm_client = self._ctx.get_initialized("battlemetrics_api_client")
            if bm_client is None:
                return
            if hasattr(bm_client, "close") and callable(bm_client.close):
                if async_runtime.is_running():
                    async_runtime.submit_coroutine(bm_client.close()).result(
                        timeout=5.0
                    )
                preferences = self._ctx.get_initialized("preferences_controller")
                enabled = bool(
                    preferences.get("battlemetrics_api_enabled", False)
                    if preferences is not None
                    else False
                )
                if enabled:
                    logger.debug("BattleMetrics API client session closed")
        except EXPECTED_ERRORS as e:
            logger.warning(f"Error shutting down BattleMetrics API client: {e}")

    async def _aclose_network_resources(self) -> None:
        """Close shared network clients on their owning event loops."""
        await self._aclose_steam_user_api()
        await self._aclose_http_client()
        await self._aclose_battlemetrics_client()

    async def _aclose_steam_user_api(self) -> None:
        """Close the SteamUserAPIClient session."""
        try:
            if self._ctx is None:
                logger.warning(
                    "Application context is None, skipping SteamUserAPIClient shutdown"
                )
                return
            steam_user_api_client = self._ctx.get_initialized("steam_user_api_client")
            if steam_user_api_client is None:
                logger.warning("SteamUserAPIClient not found in application context")
                return
            shutdown: Callable[[], Awaitable[None]] | None = getattr(
                steam_user_api_client, "shutdown", None
            )
            if shutdown is not None and callable(shutdown):
                await _await_close_with_timeout(shutdown())
                logger.debug("SteamUserAPIClient session closed")
        except EXPECTED_ERRORS as e:
            logger.warning(f"Error shutting down SteamUserAPIClient: {e}")

    async def _aclose_http_client(self) -> None:
        """Close the AsyncHttpClient shared session."""
        try:
            if self._ctx is None:
                logger.warning(
                    "Application context is None, skipping HTTP client shutdown"
                )
                return
            async_http_client = self._ctx.get_initialized("async_http_client")
            if async_http_client is None:
                logger.warning("AsyncHttpClient not found in application context")
                return
            close: Callable[[], Awaitable[None]] | None = getattr(
                async_http_client, "close", None
            )
            if close is not None and callable(close):
                await _await_close_with_timeout(close())
                logger.debug("AsyncHttpClient session closed")
        except EXPECTED_ERRORS as e:
            logger.warning(f"Error shutting down AsyncHttpClient: {e}")

    async def _aclose_battlemetrics_client(self) -> None:
        """Close the BattleMetrics API client session."""
        try:
            if self._ctx is None:
                return
            bm_client = self._ctx.get_initialized("battlemetrics_api_client")
            if bm_client is None:
                return
            close = getattr(bm_client, "close", None)
            typed_close: Callable[[], Awaitable[None]] | None = close
            if typed_close is not None and callable(typed_close):
                await _await_close_with_timeout(typed_close())
                preferences = self._ctx.get_initialized("preferences_controller")
                enabled = bool(
                    preferences.get("battlemetrics_api_enabled", False)
                    if preferences is not None
                    else False
                )
                if enabled:
                    logger.debug("BattleMetrics API client session closed")
        except EXPECTED_ERRORS as e:
            logger.warning(f"Error shutting down BattleMetrics API client: {e}")

    def _shutdown_async_runtime(self) -> None:
        """Stop the AsyncRuntime to prevent lingering background tasks.

        This must run after network resource cleanup (which uses the
        runtime to close HTTP sessions) but before the process exits.
        Without this, the singleton event loop thread and its executor
        threads survive past interpreter shutdown, causing
        'cannot schedule new futures after interpreter shutdown' errors
        from any background worker still running.
        """
        try:
            if async_runtime.is_running():
                async_runtime.stop()
                logger.info("AsyncRuntime stopped during shutdown")
        except EXPECTED_ERRORS as e:
            logger.warning(f"Error stopping AsyncRuntime: {e}")

    @property
    def is_shutdown_complete(self) -> bool:
        """Check if shutdown sequence has completed."""
        return self._shutdown_complete
