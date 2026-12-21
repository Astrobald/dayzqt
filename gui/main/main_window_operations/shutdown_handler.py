"""Shutdown sequencing for MainWindow.

Runs the registered ``IShutdownService`` either on the running asyncio
event loop (normal GUI close) or synchronously (no loop available). The
window keeps thin delegates so tests can patch them; this handler owns
the actual orchestration.
"""

import asyncio
from typing import Any

from core.utils.safe_logging import get_safe_logger
from gui.common.background_tasks import background_tasks

logger = get_safe_logger(__name__)


class ShutdownHandler:
    """Coordinates the two shutdown paths for the main window.

    Args:
        window: The MainWindow instance; used for service resolution via
            ``_build_shutdown_service`` and for the final ``close()``.

    """

    def __init__(self, window: Any) -> None:
        """Initialize the handler bound to ``window``."""
        self._window = window

    def start_async(self) -> bool:
        """Schedule the asynchronous shutdown on the running loop.

        Returns:
            True when the shutdown was scheduled on a running event
            loop, False when no event loop is available.
        """
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return False
        coro = self._window._shutdown_then_close()
        try:
            task = loop.create_task(coro)
        except RuntimeError:
            # Loop closed between the check and scheduling: close the
            # never-started coroutine and let the caller fall back to
            # the synchronous shutdown instead of aborting closeEvent.
            coro.close()
            return False
        background_tasks.add(task)
        task.add_done_callback(background_tasks.discard)
        task.add_done_callback(self.on_task_done)
        return True

    async def shutdown_then_close(self) -> None:
        """Run the asynchronous shutdown, then close the window."""
        try:
            shutdown_service = self._window._build_shutdown_service()
            await shutdown_service.shutdown_application_async()
            logger.info("Application shutdown completed")
        except (AttributeError, RuntimeError, OSError, ValueError, TypeError) as e:
            logger.exception("Error during shutdown: %s", e)
        finally:
            # Mark completion before close() re-enters closeEvent, whose
            # "already started" branch must accept only a finished shutdown.
            if hasattr(self._window, "_shutdown_completed"):
                self._window._shutdown_completed = True
            self._window.close()

    def shutdown_sync(self) -> None:
        """Run the synchronous shutdown when no loop is running."""
        try:
            shutdown_service = self._window._build_shutdown_service()
            shutdown_service.shutdown_application()
            logger.info("Application shutdown completed")
        except (AttributeError, RuntimeError, OSError) as e:
            # logger.exception preserves the traceback; this is the
            # last-chance handler and we never want to abort the close.
            logger.exception("Error during shutdown: %s", e)

    @staticmethod
    def on_task_done(task: asyncio.Task[None]) -> None:
        """Log an exception raised by the asynchronous shutdown task."""
        if task.cancelled():
            logger.error("Asynchronous shutdown task was cancelled")
            return
        exc = task.exception()
        if exc is not None:
            logger.error("Asynchronous shutdown task failed: %s", exc, exc_info=exc)
