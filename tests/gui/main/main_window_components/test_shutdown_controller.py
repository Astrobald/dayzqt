"""Tests for the main window ShutdownController."""

from __future__ import annotations

import logging
from typing import Any
from unittest.mock import MagicMock

import pytest

from gui.main.main_window_components.shutdown_controller import (
    ShutdownController,
)


class _FakeEvent:
    """Minimal close event recording accept/ignore calls."""

    def __init__(self) -> None:
        self.accepted = False
        self.ignored = False

    def accept(self) -> None:
        """Record that the event was accepted."""
        self.accepted = True

    def ignore(self) -> None:
        """Record that the event was ignored."""
        self.ignored = True


class _FakePreferences:
    """Preferences controller recording config saves."""

    def __init__(self) -> None:
        self.saves = 0

    def save_config(self) -> None:
        """Record a configuration save."""
        self.saves += 1


class _FakeTitleBar:
    """Title bar controller recording cleanup calls."""

    def __init__(self) -> None:
        self.cleanups = 0

    def cleanup(self) -> None:
        """Record a cleanup call."""
        self.cleanups += 1


def _build(
    *,
    geometry_error: Exception | None = None,
    preferences: Any = None,
    title_bar: Any = None,
    async_scheduled: bool = False,
) -> tuple[ShutdownController, dict[str, MagicMock]]:
    """Build a controller wired to fakes and record its callbacks."""
    save_geometry = MagicMock(
        side_effect=geometry_error if geometry_error is not None else None
    )
    start_async = MagicMock(return_value=async_scheduled)
    shutdown_sync = MagicMock()
    controller = ShutdownController(
        save_geometry=save_geometry,
        get_preferences_controller=lambda: preferences,
        get_title_bar_controller=lambda: title_bar,
        start_async_shutdown=start_async,
        shutdown_sync=shutdown_sync,
    )
    callbacks = {
        "save_geometry": save_geometry,
        "start_async": start_async,
        "shutdown_sync": shutdown_sync,
    }
    return controller, callbacks


class TestCloseEventSyncPath:
    def test_first_close_saves_state_and_accepts(self) -> None:
        preferences = _FakePreferences()
        title_bar = _FakeTitleBar()
        controller, callbacks = _build(preferences=preferences, title_bar=title_bar)
        event = _FakeEvent()

        controller.close_event(event)

        callbacks["save_geometry"].assert_called_once()
        assert preferences.saves == 1
        assert title_bar.cleanups == 1
        callbacks["start_async"].assert_called_once()
        callbacks["shutdown_sync"].assert_called_once()
        assert event.accepted is True
        assert event.ignored is False
        assert controller.shutdown_started is True
        assert controller.shutdown_completed is True

    def test_first_close_without_preferences_or_title_bar(self) -> None:
        controller, callbacks = _build()
        event = _FakeEvent()

        controller.close_event(event)

        callbacks["shutdown_sync"].assert_called_once()
        assert event.accepted is True

    def test_title_bar_without_cleanup_is_skipped(self) -> None:
        controller, callbacks = _build(title_bar=object())
        event = _FakeEvent()

        controller.close_event(event)

        callbacks["shutdown_sync"].assert_called_once()
        assert event.accepted is True


class TestCloseEventAsyncPath:
    def test_first_close_with_running_loop_ignores(self) -> None:
        preferences = _FakePreferences()
        title_bar = _FakeTitleBar()
        controller, callbacks = _build(
            preferences=preferences,
            title_bar=title_bar,
            async_scheduled=True,
        )
        event = _FakeEvent()

        controller.close_event(event)

        callbacks["save_geometry"].assert_called_once()
        assert preferences.saves == 1
        assert title_bar.cleanups == 1
        callbacks["shutdown_sync"].assert_not_called()
        assert event.ignored is True
        assert event.accepted is False
        assert controller.shutdown_started is True
        assert controller.shutdown_completed is False


class TestReentrantClose:
    def test_close_while_shutdown_in_flight_is_ignored(self) -> None:
        controller, callbacks = _build(async_scheduled=True)
        first = _FakeEvent()
        controller.close_event(first)

        second = _FakeEvent()
        controller.close_event(second)

        assert second.ignored is True
        assert second.accepted is False
        callbacks["save_geometry"].assert_called_once()
        callbacks["start_async"].assert_called_once()

    def test_close_after_completion_is_accepted(self) -> None:
        controller, callbacks = _build()
        first = _FakeEvent()
        controller.close_event(first)

        second = _FakeEvent()
        controller.close_event(second)

        assert second.accepted is True
        assert second.ignored is False
        callbacks["shutdown_sync"].assert_called_once()

    def test_async_completion_marks_second_close_accepted(self) -> None:
        controller, _ = _build(async_scheduled=True)
        first = _FakeEvent()
        controller.close_event(first)

        controller.shutdown_completed = True
        second = _FakeEvent()
        controller.close_event(second)

        assert second.accepted is True

    def test_shutdown_started_property_delegates(self) -> None:
        controller, callbacks = _build()
        assert controller.shutdown_completed is False
        controller.shutdown_started = True
        controller.shutdown_completed = True
        event = _FakeEvent()

        controller.close_event(event)

        assert event.accepted is True
        callbacks["save_geometry"].assert_not_called()


class TestErrorTolerance:
    def test_geometry_save_error_is_logged_and_close_continues(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        preferences = _FakePreferences()
        title_bar = _FakeTitleBar()
        controller, callbacks = _build(
            geometry_error=OSError("disk full"),
            preferences=preferences,
            title_bar=title_bar,
        )
        event = _FakeEvent()

        with caplog.at_level(logging.ERROR):
            controller.close_event(event)

        assert "Failed to save window geometry" in caplog.text
        assert preferences.saves == 1
        assert title_bar.cleanups == 1
        callbacks["shutdown_sync"].assert_called_once()
        assert event.accepted is True

    def test_preferences_save_error_is_logged_and_close_continues(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        preferences = MagicMock()
        preferences.save_config.side_effect = OSError("read-only")
        title_bar = _FakeTitleBar()
        controller, callbacks = _build(preferences=preferences, title_bar=title_bar)
        event = _FakeEvent()

        with caplog.at_level(logging.ERROR):
            controller.close_event(event)

        assert "Failed to save preferences on close" in caplog.text
        assert title_bar.cleanups == 1
        callbacks["shutdown_sync"].assert_called_once()
        assert event.accepted is True

    def test_title_bar_cleanup_error_is_logged_and_close_continues(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        title_bar = MagicMock()
        title_bar.cleanup.side_effect = RuntimeError("boom")
        controller, callbacks = _build(title_bar=title_bar)
        event = _FakeEvent()

        with caplog.at_level(logging.ERROR):
            controller.close_event(event)

        assert "Failed to cleanup title bar controller" in caplog.text
        callbacks["shutdown_sync"].assert_called_once()
        assert event.accepted is True
        assert controller.shutdown_completed is True
