"""Tests for check_steam_connectivity function."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Generator
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest

from core.services.steam.steam_utils import (
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_USER_AGENT,
    STEAM_STORE_URL,
    check_steam_connectivity,
    reset_connectivity_cache,
)


@pytest.fixture(autouse=True)
def _reset_connectivity_cache() -> Generator[None, None, None]:
    """Isolate the module-level connectivity cache between tests."""
    reset_connectivity_cache()
    yield
    reset_connectivity_cache()


def _make_mock_response(status: int) -> MagicMock:
    """Create a mock async context manager for an HTTP response."""
    mock_response = MagicMock()
    mock_response.status = status
    mock_response.__aenter__ = AsyncMock(return_value=mock_response)
    mock_response.__aexit__ = AsyncMock(return_value=None)
    mock_response.__aiter__ = MagicMock()
    return mock_response


@pytest.fixture
def mock_session_factory() -> Callable[[int, Exception | None], MagicMock]:
    """Factory to create mock session with configurable response."""

    def _create(
        status: int = 200, get_side_effect: Exception | None = None
    ) -> MagicMock:
        mock_session = MagicMock()
        mock_response = _make_mock_response(status)
        if get_side_effect:
            mock_session.get.side_effect = get_side_effect
        else:
            mock_session.get.return_value = mock_response
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)
        return mock_session

    return _create


class TestCheckSteamConnectivity:
    """Tests for check_steam_connectivity."""

    @pytest.mark.asyncio
    async def test_success_returns_true(self) -> None:
        """HTTP 200 response returns True."""
        mock_session = MagicMock()
        mock_response = _make_mock_response(200)
        mock_session.get.return_value = mock_response
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)

        with patch(
            "core.services.steam.steam_utils.aiohttp.ClientSession",
            return_value=mock_session,
        ):
            result = await check_steam_connectivity()

        assert result is True

    @pytest.mark.asyncio
    async def test_non_200_status_returns_false(self) -> None:
        """Non-200 HTTP status returns False."""
        mock_session = MagicMock()
        mock_response = _make_mock_response(503)
        mock_session.get.return_value = mock_response
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)

        with patch(
            "core.services.steam.steam_utils.aiohttp.ClientSession",
            return_value=mock_session,
        ):
            result = await check_steam_connectivity()

        assert result is False

    @pytest.mark.asyncio
    async def test_client_error_returns_false(self) -> None:
        """aiohttp.ClientError returns False."""
        mock_session = MagicMock()
        mock_session.get.side_effect = aiohttp.ClientError("connection refused")
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)

        with patch(
            "core.services.steam.steam_utils.aiohttp.ClientSession",
            return_value=mock_session,
        ):
            result = await check_steam_connectivity()

        assert result is False

    @pytest.mark.asyncio
    async def test_timeout_error_returns_false(self) -> None:
        """TimeoutError returns False."""
        mock_session = MagicMock()
        mock_session.get.side_effect = TimeoutError("timed out")
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)

        with patch(
            "core.services.steam.steam_utils.aiohttp.ClientSession",
            return_value=mock_session,
        ):
            result = await check_steam_connectivity()

        assert result is False

    @pytest.mark.asyncio
    async def test_os_error_returns_false(self) -> None:
        """OSError (unexpected) returns False."""
        mock_session = MagicMock()
        mock_session.get.side_effect = OSError("network unreachable")
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)

        with patch(
            "core.services.steam.steam_utils.aiohttp.ClientSession",
            return_value=mock_session,
        ):
            result = await check_steam_connectivity()

        assert result is False

    @pytest.mark.asyncio
    async def test_runtime_error_returns_false(self) -> None:
        """RuntimeError (unexpected) returns False."""
        mock_session = MagicMock()
        mock_session.get.side_effect = RuntimeError("unexpected")
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)

        with patch(
            "core.services.steam.steam_utils.aiohttp.ClientSession",
            return_value=mock_session,
        ):
            result = await check_steam_connectivity()

        assert result is False

    @pytest.mark.asyncio
    async def test_value_error_returns_false(self) -> None:
        """ValueError (unexpected) returns False."""
        mock_session = MagicMock()
        mock_session.get.side_effect = ValueError("bad value")
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)

        with patch(
            "core.services.steam.steam_utils.aiohttp.ClientSession",
            return_value=mock_session,
        ):
            result = await check_steam_connectivity()

        assert result is False

    @pytest.mark.asyncio
    async def test_without_task_manager(self) -> None:
        """Calling without task_manager uses direct await path."""
        mock_session = MagicMock()
        mock_response = _make_mock_response(200)
        mock_session.get.return_value = mock_response
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)

        with patch(
            "core.services.steam.steam_utils.aiohttp.ClientSession",
            return_value=mock_session,
        ):
            result = await check_steam_connectivity(task_manager=None)

        assert result is True

    @pytest.mark.asyncio
    async def test_with_task_manager(self) -> None:
        """Calling with task_manager delegates through create_task."""
        mock_session = MagicMock()
        mock_response = _make_mock_response(200)
        mock_session.get.return_value = mock_response
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)

        async def _dummy_task() -> bool:
            return True

        mock_task_manager = MagicMock()
        mock_task_manager.create_task.return_value = _dummy_task()

        with patch(
            "core.services.steam.steam_utils.aiohttp.ClientSession",
            return_value=mock_session,
        ):
            result = await check_steam_connectivity(task_manager=mock_task_manager)

        mock_task_manager.create_task.assert_called_once()
        assert result is True

    @pytest.mark.asyncio
    async def test_task_manager_refusal_returns_false(self) -> None:
        """create_task RuntimeError (shutdown) -> False, not an exception."""
        mock_task_manager = MagicMock()
        mock_task_manager.create_task.side_effect = RuntimeError("shutting down")

        result = await check_steam_connectivity(task_manager=mock_task_manager)

        assert result is False

    @pytest.mark.asyncio
    async def test_externally_cancelled_task_returns_false(self) -> None:
        """A task cancelled by the manager (not the caller) -> False."""

        async def _hang() -> bool:
            await asyncio.sleep(60)
            return True

        inner = asyncio.create_task(_hang())
        inner.cancel()
        mock_task_manager = MagicMock()
        mock_task_manager.create_task.return_value = inner

        result = await check_steam_connectivity(task_manager=mock_task_manager)

        assert result is False

    @pytest.mark.asyncio
    async def test_caller_cancellation_still_propagates(self) -> None:
        """Cancelling the caller itself must not be swallowed as False."""

        async def _hang() -> bool:
            await asyncio.sleep(60)
            return True

        inner = asyncio.create_task(_hang())
        mock_task_manager = MagicMock()
        mock_task_manager.create_task.return_value = inner

        outer = asyncio.create_task(
            check_steam_connectivity(task_manager=mock_task_manager)
        )
        await asyncio.sleep(0.05)
        outer.cancel()
        with pytest.raises(asyncio.CancelledError):
            await outer
        inner.cancel()

    @pytest.mark.asyncio
    async def test_custom_timeout_and_user_agent(self) -> None:
        """Custom timeout and user_agent are used."""
        mock_session = MagicMock()
        mock_response = _make_mock_response(200)
        mock_session.get.return_value = mock_response
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)

        with patch(
            "core.services.steam.steam_utils.aiohttp.ClientSession",
            return_value=mock_session,
        ) as mock_session_class:
            await check_steam_connectivity(
                timeout_seconds=10.0, user_agent="CustomAgent/2.0"
            )

        # Verify ClientTimeout was called with custom timeout
        call_args = mock_session_class.call_args
        assert call_args is not None
        timeout_arg = call_args[1].get("timeout") or call_args[0][0]
        assert timeout_arg.total == 10.0
        # Verify User-Agent header was set
        headers = mock_session.get.call_args[1]["headers"]
        assert headers["User-Agent"] == "CustomAgent/2.0"

    @pytest.mark.asyncio
    async def test_concurrent_calls_share_single_fetch(self) -> None:
        """Concurrent cache-miss calls perform a single network fetch (single-flight).

        Verifies the asyncio.Lock serializes concurrent callers so that only one
        connectivity check hits the network; the second caller returns the
        freshly-populated cache result.
        """
        mock_session = MagicMock()
        mock_response = _make_mock_response(200)
        mock_session.get.return_value = mock_response
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=None)

        with patch(
            "core.services.steam.steam_utils.aiohttp.ClientSession",
            return_value=mock_session,
        ) as mock_session_class:
            results = await asyncio.gather(
                *[check_steam_connectivity() for _ in range(2)]
            )

        assert results == [True, True]
        assert mock_session_class.call_count == 1


class TestConstants:
    """Tests for module-level constants."""

    def test_steam_store_url(self) -> None:
        """STEAM_STORE_URL is the expected value."""
        assert STEAM_STORE_URL == "https://store.steampowered.com/"

    def test_default_user_agent(self) -> None:
        """DEFAULT_USER_AGENT is set."""
        assert DEFAULT_USER_AGENT == "Mozilla/5.0 (compatible; DayZQt/1.0)"

    def test_default_timeout(self) -> None:
        """DEFAULT_TIMEOUT_SECONDS is 5.0."""
        assert DEFAULT_TIMEOUT_SECONDS == 5.0
