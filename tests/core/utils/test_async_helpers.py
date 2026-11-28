"""Tests for the async helpers.

Covers safe_create_task task creation success paths and graceful error
handling when the event loop is unavailable, closed, or not yet running,
plus close_aiohttp_session loop-ownership handling.
"""

import asyncio
import threading
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest

from core.utils.async_helpers import (
    close_aiohttp_session,
    is_session_bound_loop_changed,
    safe_create_task,
)


async def _noop() -> None:
    """Simple coroutine used as a task payload."""


class TestSafeCreateTask:
    """Tests for safe_create_task."""

    @pytest.mark.asyncio
    async def test_creates_task_with_running_loop(self) -> None:
        """A task is created and returned when a loop is running."""
        task = safe_create_task(_noop())
        assert isinstance(task, asyncio.Task)
        await task

    @pytest.mark.asyncio
    async def test_uses_provided_loop(self) -> None:
        """An explicitly provided loop is used."""
        loop = asyncio.get_running_loop()
        task = safe_create_task(_noop(), loop=loop)
        assert isinstance(task, asyncio.Task)
        await task

    @pytest.mark.asyncio
    async def test_accepts_not_running_loop(self) -> None:
        """A loop not yet running is accepted (qasync scenario)."""
        loop = MagicMock()
        loop.is_running.return_value = False
        mock_task = MagicMock()
        loop.create_task.return_value = mock_task
        task = safe_create_task(_noop(), loop=loop)
        assert task is mock_task
        loop.create_task.assert_called_once()

    @pytest.mark.asyncio
    async def test_no_running_loop_returns_none(self) -> None:
        """Without a running loop and with fallback, None is returned."""
        with patch(
            "asyncio.get_running_loop", side_effect=RuntimeError("no event loop")
        ):
            task = safe_create_task(_noop())
        assert task is None

    @pytest.mark.asyncio
    async def test_no_running_loop_raises_without_fallback(self) -> None:
        """Without a running loop and no fallback, RuntimeError propagates."""
        with (
            patch(
                "asyncio.get_running_loop",
                side_effect=RuntimeError("no running event loop"),
            ),
            pytest.raises(RuntimeError),
        ):
            safe_create_task(_noop(), fallback_on_error=False)

    @pytest.mark.asyncio
    async def test_closed_loop_returns_none(self) -> None:
        """A closed loop is handled gracefully."""
        loop = MagicMock()
        loop.create_task.side_effect = RuntimeError("event loop is closed")
        task = safe_create_task(_noop(), loop=loop)
        assert task is None

    @pytest.mark.asyncio
    async def test_not_running_loop_message_returns_none(self) -> None:
        """The qasync 'not the running loop' message is handled."""
        loop = MagicMock()
        loop.create_task.side_effect = RuntimeError(
            "task gets its own event loop, not the running loop"
        )
        task = safe_create_task(_noop(), loop=loop)
        assert task is None

    @pytest.mark.asyncio
    async def test_generic_error_returns_none(self) -> None:
        """Any other creation error returns None with fallback enabled."""
        loop = MagicMock()
        loop.create_task.side_effect = RuntimeError("unexpected failure")
        task = safe_create_task(_noop(), loop=loop)
        assert task is None

    @pytest.mark.asyncio
    async def test_generic_error_raises_without_fallback(self) -> None:
        """Any other creation error propagates without fallback."""
        loop = MagicMock()
        loop.create_task.side_effect = RuntimeError("unexpected failure")
        with pytest.raises(RuntimeError):
            safe_create_task(_noop(), loop=loop, fallback_on_error=False)


class TestCloseAiohttpSession:
    """Tests for close_aiohttp_session."""

    @pytest.mark.asyncio
    async def test_none_session_is_noop(self) -> None:
        """A None session is accepted without error."""
        await close_aiohttp_session(None)

    @pytest.mark.asyncio
    async def test_closed_session_is_noop(self) -> None:
        """An already closed session is not closed again."""
        session = MagicMock()
        session.closed = True
        await close_aiohttp_session(session)
        session.close.assert_not_called()

    @pytest.mark.asyncio
    async def test_close_on_current_loop(self) -> None:
        """A session bound to the running loop closes directly."""
        session = aiohttp.ClientSession()
        assert session._loop is asyncio.get_running_loop()
        await close_aiohttp_session(session)
        assert session.closed

    @pytest.mark.asyncio
    async def test_mock_session_without_bound_loop_closes_directly(self) -> None:
        """A mock session without a real bound loop closes on the running loop."""
        session = MagicMock()
        session.closed = False
        session.close = AsyncMock()
        await close_aiohttp_session(session)
        session.close.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_close_skips_when_owner_loop_closed(self) -> None:
        """A closed owner loop is skipped instead of raising."""
        owner_loop = asyncio.new_event_loop()
        owner_loop.close()
        session = MagicMock()
        session.closed = False
        session._loop = owner_loop
        session.close = AsyncMock()
        await close_aiohttp_session(session)
        session.close.assert_not_called()

    @pytest.mark.asyncio
    async def test_close_forwards_to_owner_loop(self) -> None:
        """Closing from a foreign loop forwards the close to the owner loop."""
        created = threading.Event()
        holder: dict[str, Any] = {}
        owner_loop = asyncio.new_event_loop()

        def _run_owner_loop() -> None:
            asyncio.set_event_loop(owner_loop)

            async def _create_session() -> None:
                holder["session"] = aiohttp.ClientSession()
                created.set()

            owner_loop.run_until_complete(_create_session())
            owner_loop.run_forever()
            owner_loop.close()

        thread = threading.Thread(target=_run_owner_loop, daemon=True)
        thread.start()
        try:
            assert created.wait(5.0), "Owner loop failed to start"
            session = holder["session"]
            assert session._loop is owner_loop
            await close_aiohttp_session(session)
            assert session.closed
        finally:
            if owner_loop.is_running():
                owner_loop.call_soon_threadsafe(owner_loop.stop)
            thread.join(timeout=5.0)


class TestIsSessionBoundLoopChanged:
    """Tests for loop-change detection."""

    @pytest.mark.asyncio
    async def test_no_bound_loop(self) -> None:
        """Without a bound loop, no change is reported."""
        changed, current_loop = is_session_bound_loop_changed(None, MagicMock())
        assert changed is False
        assert current_loop is asyncio.get_running_loop()

    @pytest.mark.asyncio
    async def test_same_loop(self) -> None:
        """When bound loop equals current loop, no change is reported."""
        loop = asyncio.get_running_loop()
        changed, current_loop = is_session_bound_loop_changed(loop, MagicMock())
        assert changed is False
        assert current_loop is loop

    @pytest.mark.asyncio
    async def test_different_loop(self) -> None:
        """When bound loop differs from current loop, change is reported."""
        other_loop = asyncio.new_event_loop()
        try:
            changed, current_loop = is_session_bound_loop_changed(
                other_loop, MagicMock()
            )
            assert changed is True
            assert current_loop is asyncio.get_running_loop()
        finally:
            other_loop.close()

    @pytest.mark.asyncio
    async def test_closed_bound_loop(self) -> None:
        """A closed bound loop is treated as changed."""
        owner_loop = asyncio.new_event_loop()
        owner_loop.close()
        changed, current_loop = is_session_bound_loop_changed(owner_loop, MagicMock())
        assert changed is True
        assert current_loop is asyncio.get_running_loop()
