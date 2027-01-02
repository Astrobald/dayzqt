"""Log controller for the main window.

This module owns console logging for the main window: buffering messages
until the console tab exists, flushing the buffer, and logging the deferred
initial Steam connection status with a bounded retry loop.
"""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from typing import Any

from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.utils.safe_logging import get_safe_logger
from gui.common.background_tasks import schedule_and_track
from gui.common.gui_thread_safe import single_shot
from gui.main.main_window_components.log_sink import LogSink

logger = get_safe_logger(__name__)


class LogController:
    """Coordinate console logging and the initial Steam status log.

    Args:
        log_sink: Sink that delivers messages to the console or buffers them.
        get_steam_service: Accessor returning the Steam integration service.
        max_attempts: Accessor returning the retry limit for scheduling the
            initial status log.
        single_shot_fn: Optional replacement for the Qt single-shot timer helper.
        schedule_fn: Optional replacement for the asyncio task scheduler.
        retry_target: Callback scheduled for the bounded retry. Pass the
            main window's bound delegating method so ``single_shot`` can
            skip the callback when the window QObject has been destroyed
            (this controller is a plain Python object, invisible to that
            guard). Defaults to this controller's own method.

    """

    def __init__(
        self,
        log_sink: LogSink,
        get_steam_service: Callable[[], ISteamIntegrationService | None],
        *,
        max_attempts: Callable[[], int],
        single_shot_fn: Callable[[int, Callable[[], None]], None] | None = None,
        schedule_fn: Callable[[Coroutine[Any, Any, Any], str], object] | None = None,
        retry_target: Callable[[], None] | None = None,
    ) -> None:
        """Initialize the log controller."""
        self._log_sink = log_sink
        self._get_steam_service = get_steam_service
        self._max_attempts = max_attempts
        self._retry_target = retry_target
        self._single_shot: Callable[[int, Callable[[], None]], None] = (
            single_shot_fn or single_shot
        )
        self._schedule: Callable[[Coroutine[Any, Any, Any], str], object] = (
            schedule_fn
            if schedule_fn is not None
            else lambda coro, name: schedule_and_track(coro, name=name)
        )
        self._log_status_attempts: int = 0

    @property
    def log_status_attempts(self) -> int:
        """Number of attempts made to schedule the initial status log."""
        return self._log_status_attempts

    @log_status_attempts.setter
    def log_status_attempts(self, value: int) -> None:
        """Set the number of attempts made to schedule the initial status log."""
        self._log_status_attempts = value

    def _append_log(self, msg: str) -> None:
        """Append a log message to the console widget.

        Args:
            msg: The log message to append.

        """
        self._log_sink.append(msg)

    def _flush_log_queue(self) -> None:
        """Flush buffered log messages to the console."""
        self._log_sink.flush()

    def append_log(self, msg: str) -> None:
        """Append a log message to the console widget.

        Args:
            msg: The log message to append.

        """
        self._append_log(msg)

    def _retry_callback(self) -> Callable[[], None]:
        """Return the callback to hand to ``single_shot`` for the retry."""
        return self._retry_target or self._schedule_log_initial_status

    def _log_initial_status(self) -> None:
        """Log initial status of Steam connection."""
        self._log_status_attempts = 0
        self._single_shot(1, self._retry_callback())

    def _schedule_log_initial_status(self) -> None:
        """Schedule async log when event loop is available.

        Bounded retry: stop after a few attempts to avoid an infinite
        re-schedule loop if RuntimeError keeps firing.
        """
        self._log_status_attempts += 1
        if self._log_status_attempts > self._max_attempts():
            logger.warning(
                "Aborting initial Steam status log after %d attempts",
                self._log_status_attempts,
            )
            return
        coro = self._async_log_initial_status()
        try:
            self._schedule(coro, "async_log_initial_status")
        except RuntimeError:
            coro.close()
            self._single_shot(10, self._retry_callback())

    async def _async_log_initial_status(self) -> None:
        """Async helper for logging initial status."""
        try:
            service = self._get_steam_service()
            assert service is not None, "steam_integration_service is required"

            if await service.is_steam_connected():
                logger.info("\U0001f310 Internet: Connected to Steam services")
            else:
                logger.warning("\u26a0\ufe0f Internet: Cannot reach Steam services")
        except (OSError, RuntimeError) as e:
            logger.error("Error checking initial status: %s", e)
