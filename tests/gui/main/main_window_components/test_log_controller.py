"""Tests for the main window LogController."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Coroutine
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from gui.main.main_window_components.log_controller import LogController
from gui.main.main_window_components.log_sink import LogSink


def _make_controller(
    *,
    service: Any = None,
    max_attempts: int = 3,
    single_shot_fn: Callable[[int, Callable[[], None]], None] | None = None,
    schedule_fn: Callable[[Coroutine[Any, Any, Any], str], object] | None = None,
) -> tuple[LogController, MagicMock]:
    """Build a controller with a mock sink and injected schedule helpers."""
    sink = MagicMock(spec=LogSink)
    controller = LogController(
        sink,
        lambda: service,
        max_attempts=lambda: max_attempts,
        single_shot_fn=single_shot_fn,
        schedule_fn=schedule_fn,
    )
    return controller, sink


class TestLogSinkDelegation:
    """Tests for message appending and buffer flushing."""

    def test_append_log_appends_to_sink(self) -> None:
        controller, sink = _make_controller()
        controller._append_log("hello")
        sink.append.assert_called_once_with("hello")

    def test_public_append_log_delegates_to_private(self) -> None:
        controller, sink = _make_controller()
        controller.append_log("world")
        sink.append.assert_called_once_with("world")

    def test_flush_log_queue_flushes_sink(self) -> None:
        controller, sink = _make_controller()
        controller._flush_log_queue()
        sink.flush.assert_called_once_with()


class TestInitialStatusScheduling:
    """Tests for the deferred initial Steam status log."""

    def test_log_initial_status_resets_attempts_and_schedules(self) -> None:
        scheduled: list[tuple[int, Callable[[], None]]] = []
        controller, _ = _make_controller(
            single_shot_fn=lambda delay, func: scheduled.append((delay, func)),
        )
        controller.log_status_attempts = 5

        controller._log_initial_status()

        assert controller.log_status_attempts == 0
        assert len(scheduled) == 1
        assert scheduled[0][0] == 1
        assert scheduled[0][1] == controller._schedule_log_initial_status

    def test_retry_loop_stops_after_max_attempts(self) -> None:
        scheduled_coros: list[Coroutine[Any, Any, Any]] = []

        def schedule(coro: Coroutine[Any, Any, Any], name: str) -> object:
            scheduled_coros.append(coro)
            coro.close()
            return name

        controller, _ = _make_controller(max_attempts=3, schedule_fn=schedule)
        timer_calls: list[tuple[int, Callable[[], None]]] = []
        controller._single_shot = lambda delay, func: timer_calls.append((delay, func))

        for _ in range(3):
            controller._schedule_log_initial_status()

        assert len(scheduled_coros) == 3
        assert controller.log_status_attempts == 3

        controller._schedule_log_initial_status()

        assert len(scheduled_coros) == 3
        assert controller.log_status_attempts == 4
        assert timer_calls == []

    def test_runtime_error_reschedules_with_delay(self) -> None:
        def schedule(coro: Coroutine[Any, Any, Any], name: str) -> object:
            raise RuntimeError("no running loop")

        timer_calls: list[tuple[int, Callable[[], None]]] = []
        controller, _ = _make_controller(
            service=MagicMock(),
            schedule_fn=schedule,
            single_shot_fn=lambda delay, func: timer_calls.append((delay, func)),
        )

        controller._schedule_log_initial_status()

        assert controller.log_status_attempts == 1
        assert len(timer_calls) == 1
        assert timer_calls[0][0] == 10
        assert timer_calls[0][1] == controller._schedule_log_initial_status


class TestAsyncInitialStatus:
    """Tests for the async Steam connectivity probe."""

    def test_connected_logs_info(self, caplog: pytest.LogCaptureFixture) -> None:
        service = MagicMock()
        service.is_steam_connected = AsyncMock(return_value=True)
        controller, _ = _make_controller(service=service)

        with caplog.at_level(logging.INFO):
            asyncio.run(controller._async_log_initial_status())

        assert "Internet: Connected to Steam services" in caplog.text

    def test_disconnected_logs_warning(self, caplog: pytest.LogCaptureFixture) -> None:
        service = MagicMock()
        service.is_steam_connected = AsyncMock(return_value=False)
        controller, _ = _make_controller(service=service)

        with caplog.at_level(logging.INFO):
            asyncio.run(controller._async_log_initial_status())

        assert "Cannot reach Steam services" in caplog.text

    def test_oserror_logs_error(self, caplog: pytest.LogCaptureFixture) -> None:
        service = MagicMock()
        service.is_steam_connected = AsyncMock(side_effect=OSError("network down"))
        controller, _ = _make_controller(service=service)

        with caplog.at_level(logging.INFO):
            asyncio.run(controller._async_log_initial_status())

        assert "Error checking initial status: network down" in caplog.text

    def test_missing_service_raises_assertion_error(self) -> None:
        controller, _ = _make_controller(service=None)

        with pytest.raises(AssertionError, match="steam_integration_service"):
            asyncio.run(controller._async_log_initial_status())
