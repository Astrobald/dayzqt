"""Shutdown lifecycle controller for the main window.

Handles the window close sequence: persisting geometry and preferences,
releasing the custom title bar, and running the shutdown service either on
the running event loop or synchronously when no loop is available.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class ShutdownController:
    """Coordinate the main window close lifecycle.

    Args:
        save_geometry: Callback persisting the window geometry.
        get_preferences_controller: Accessor returning the preferences
            controller at call time.
        get_title_bar_controller: Accessor returning the custom title bar
            controller at call time.
        start_async_shutdown: Callback scheduling the asynchronous shutdown;
            returns True when it was scheduled on a running event loop.
        shutdown_sync: Callback running the synchronous shutdown sequence.

    """

    def __init__(
        self,
        *,
        save_geometry: Callable[[], None],
        get_preferences_controller: Callable[[], Any],
        get_title_bar_controller: Callable[[], Any],
        start_async_shutdown: Callable[[], bool],
        shutdown_sync: Callable[[], None],
    ) -> None:
        """Initialize the shutdown controller."""
        self._save_geometry_cb = save_geometry
        self._get_preferences_controller = get_preferences_controller
        self._get_title_bar_controller = get_title_bar_controller
        self._start_async_shutdown_cb = start_async_shutdown
        self._shutdown_sync_cb = shutdown_sync
        self._shutdown_started: bool = False
        self._shutdown_completed: bool = False

    @property
    def shutdown_started(self) -> bool:
        """Whether the shutdown sequence has been started."""
        return self._shutdown_started

    @shutdown_started.setter
    def shutdown_started(self, value: bool) -> None:
        """Set whether the shutdown sequence has been started."""
        self._shutdown_started = value

    @property
    def shutdown_completed(self) -> bool:
        """Whether the shutdown sequence has completed."""
        return self._shutdown_completed

    @shutdown_completed.setter
    def shutdown_completed(self, value: bool) -> None:
        """Set whether the shutdown sequence has completed."""
        self._shutdown_completed = value

    def close_event(self, event: Any) -> None:
        """Handle a window close event.

        A repeated close is accepted once the asynchronous shutdown finished
        and ignored while that shutdown is still in flight. On the first
        close, the window state is persisted, then the shutdown runs on the
        running event loop (the event is ignored and the window closes again
        once the shutdown completes) or synchronously when no loop is
        available (the event is accepted).

        Args:
            event: The close event exposing ``accept`` and ``ignore``.

        """
        if self._shutdown_started:
            if self._shutdown_completed:
                event.accept()
            else:
                event.ignore()
            return

        self._save_window_state()

        self._shutdown_started = True
        if self._start_async_shutdown_cb():
            event.ignore()
            return

        self._shutdown_sync_cb()
        self._shutdown_completed = True
        event.accept()

    def _save_window_state(self) -> None:
        """Persist geometry and preferences and clean up the title bar."""
        self._save_geometry()
        self._save_preferences()
        self._cleanup_title_bar()

    def _save_geometry(self) -> None:
        """Persist the window geometry, logging failures."""
        try:
            self._save_geometry_cb()
        except (AttributeError, RuntimeError, OSError) as exc:
            logger.error("Failed to save window geometry: %s", exc)

    def _save_preferences(self) -> None:
        """Flush pending preference writes, logging failures."""
        try:
            preferences_controller = self._get_preferences_controller()
            if preferences_controller is not None:
                preferences_controller.save_config()
        except (AttributeError, RuntimeError, OSError) as exc:
            logger.error("Failed to save preferences on close: %s", exc)

    def _cleanup_title_bar(self) -> None:
        """Release the custom title bar controller, logging failures."""
        try:
            title_bar_controller = self._get_title_bar_controller()
            if title_bar_controller is not None and hasattr(
                title_bar_controller, "cleanup"
            ):
                title_bar_controller.cleanup()
        except (AttributeError, RuntimeError) as exc:
            logger.error("Failed to cleanup title bar controller: %s", exc)
