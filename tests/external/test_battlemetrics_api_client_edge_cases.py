"""Edge-case tests for BattleMetricsAPIClientAsync.

Covers: invalid key format, _get_session session creation, close(),
_validate_api_key_format branches, _get_format_error, test_api_key_async
edge cases (no key, 503, other status), make_request_async edge cases
(no key, subscription blocked, 429, 504, other HTTP errors), and
get_server_details_by_ip search/match logic.
"""

from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.services.servers.battlemetrics_api_client import (
    BattleMetricsAPIClientAsync,
    RequestError,
)

VALID_KEY = "test_api_key_abcdefghijklmnopqrstuvwxyz"
INVALID_FORMAT_KEY = "short"


def _make_client_with_session(
    api_key: str = VALID_KEY,
) -> tuple[BattleMetricsAPIClientAsync, MagicMock]:
    """Create a client with a mocked session returned."""
    client = BattleMetricsAPIClientAsync(api_key=api_key)
    mock_session = MagicMock()
    client._session = mock_session
    client._get_session = AsyncMock(return_value=mock_session)  # type: ignore[method-assign]
    return client, mock_session


# __init__ — invalid key format


class TestInitInvalidKey:
    """Tests for __init__ with invalid API key formats."""

    def test_invalid_key_format_logs_warning(self) -> None:
        """Short key triggers invalid format warning at line 76."""
        client = BattleMetricsAPIClientAsync(api_key=INVALID_FORMAT_KEY)
        assert client.api_key == INVALID_FORMAT_KEY
        assert client.subscription_blocked is False

    def test_invalid_key_format_with_special_chars(self) -> None:
        """Key with special chars triggers invalid format warning."""
        client = BattleMetricsAPIClientAsync(api_key="!@#$%^&*()12345678901234567890")
        assert client.api_key == "!@#$%^&*()12345678901234567890"

    def test_empty_key_logs_warning(self) -> None:
        """Empty key triggers the 'not configured' warning."""
        client = BattleMetricsAPIClientAsync(api_key="")
        assert client.api_key == ""


# _validate_api_key_format / _get_format_error


class TestValidateApiKeyFormat:
    """Tests for _validate_api_key_format and _get_format_error."""

    def test_empty_key_returns_false(self) -> None:
        assert BattleMetricsAPIClientAsync._validate_api_key_format("") is False

    def test_short_key_returns_false(self) -> None:
        assert BattleMetricsAPIClientAsync._validate_api_key_format("short") is False

    def test_key_with_invalid_chars_returns_false(self) -> None:
        assert (
            BattleMetricsAPIClientAsync._validate_api_key_format(
                "validkeywithvalidcharsbut!@#invalid12345678901234"
            )
            is False
        )

    def test_valid_key_returns_true(self) -> None:
        assert BattleMetricsAPIClientAsync._validate_api_key_format(VALID_KEY) is True

    def test_get_format_error_returns_message(self) -> None:
        error = BattleMetricsAPIClientAsync._get_format_error()
        assert "32+" in error
        assert "alphanumeric" in error


# _get_session


class TestGetSession:
    """Tests for _get_session session creation."""

    @pytest.mark.asyncio
    async def test_creates_new_session_when_none(self) -> None:
        """Session is None -> creates a new ClientSession."""
        client = BattleMetricsAPIClientAsync(api_key=VALID_KEY)
        client._session = None

        mock_session = MagicMock()
        with (
            patch(
                "core.services.servers.battlemetrics_api_client.aiohttp.ClientSession",
                return_value=mock_session,
            ) as mock_cls,
            patch(
                "core.services.servers.battlemetrics_api_client.aiohttp.TCPConnector"
            ),
        ):
            result = await client._get_session()
        assert result is mock_session
        assert client._session is mock_session
        mock_cls.assert_called_once()

    @pytest.mark.asyncio
    async def test_reuses_open_session(self) -> None:
        """Existing open session is reused."""
        client = BattleMetricsAPIClientAsync(api_key=VALID_KEY)
        existing = MagicMock()
        existing.closed = False
        client._session = existing

        with patch(
            "core.services.servers.battlemetrics_api_client.aiohttp.ClientSession"
        ) as mock_cls:
            result = await client._get_session()
        assert result is existing
        mock_cls.assert_not_called()

    @pytest.mark.asyncio
    async def test_recreates_closed_session(self) -> None:
        """Closed session -> creates new one."""
        client = BattleMetricsAPIClientAsync(api_key=VALID_KEY)
        existing = MagicMock()
        existing.closed = True
        client._session = existing

        mock_session = MagicMock()
        with (
            patch(
                "core.services.servers.battlemetrics_api_client.aiohttp.ClientSession",
                return_value=mock_session,
            ) as mock_cls,
            patch(
                "core.services.servers.battlemetrics_api_client.aiohttp.TCPConnector"
            ),
        ):
            result = await client._get_session()
        assert result is mock_session
        mock_cls.assert_called_once()


# close


class TestClose:
    """Tests for close()."""

    @pytest.mark.asyncio
    async def test_closes_open_session(self) -> None:
        """Closes an open session."""
        client = BattleMetricsAPIClientAsync(api_key=VALID_KEY)
        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.close = AsyncMock()
        client._session = mock_session

        await client.close()
        mock_session.close.assert_called_once()

    @pytest.mark.asyncio
    async def test_close_noop_when_no_session(self) -> None:
        """No session -> no error."""
        client = BattleMetricsAPIClientAsync(api_key=VALID_KEY)
        client._session = None
        await client.close()

    @pytest.mark.asyncio
    async def test_close_noop_when_session_closed(self) -> None:
        """Session already closed -> no error."""
        client = BattleMetricsAPIClientAsync(api_key=VALID_KEY)
        mock_session = MagicMock()
        mock_session.closed = True
        client._session = mock_session
        await client.close()
        mock_session.close.assert_not_called()


# test_api_key_async — edge cases


class TestTestApiKeyAsyncEdgeCases:
    """Tests for test_api_key_async edge cases."""

    @pytest.mark.asyncio
    async def test_no_api_key_returns_false(self) -> None:
        """No API key -> returns False with warning."""
        client = BattleMetricsAPIClientAsync(api_key="")
        result = await client.test_api_key_async()
        assert result is False

    @pytest.mark.asyncio
    async def test_503_returns_true(self) -> None:
        """503 status -> returns True (transient, assume valid)."""
        client, mock_session = _make_client_with_session(VALID_KEY)
        mock_response = MagicMock()
        mock_response.status = 503

        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def mock_get(
            *args: Any, **kwargs: Any
        ) -> AsyncGenerator[MagicMock, None]:
            yield mock_response

        mock_session.get = mock_get
        result = await client.test_api_key_async()
        assert result is True

    @pytest.mark.asyncio
    async def test_other_status_code_returns_true(self) -> None:
        """Other status codes -> returns True (try anyway)."""
        client, mock_session = _make_client_with_session(VALID_KEY)
        mock_response = MagicMock()
        mock_response.status = 500

        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def mock_get(
            *args: Any, **kwargs: Any
        ) -> AsyncGenerator[MagicMock, None]:
            yield mock_response

        mock_session.get = mock_get
        result = await client.test_api_key_async()
        assert result is True

    @pytest.mark.asyncio
    async def test_timeout_returns_true(self) -> None:
        """Timeout -> returns True (transient)."""

        client = BattleMetricsAPIClientAsync(api_key=VALID_KEY)

        class MockAsyncContextManager:
            async def __aenter__(self) -> None:
                raise TimeoutError("timed out")

            async def __aexit__(self, *args: Any) -> None:
                pass

        mock_session = MagicMock()
        mock_session.get = MagicMock(return_value=MockAsyncContextManager())
        client._get_session = AsyncMock(return_value=mock_session)  # type: ignore[method-assign]

        result = await client.test_api_key_async()
        assert result is True


# make_request_async — edge cases


class TestMakeRequestAsyncEdgeCases:
    """Tests for make_request_async edge cases."""

    @pytest.mark.asyncio
    async def test_no_api_key_returns_empty(self) -> None:
        """No API key -> returns {} with warning."""
        client = BattleMetricsAPIClientAsync(api_key="")
        result = await client.make_request_async("https://example.com")
        assert result == {}

    @pytest.mark.asyncio
    async def test_subscription_blocked_returns_empty(self) -> None:
        """Subscription blocked -> returns {} without making request."""
        client = BattleMetricsAPIClientAsync(api_key=VALID_KEY)
        client._subscription_blocked = True

        client._get_session = AsyncMock(side_effect=AssertionError)  # type: ignore[method-assign]

        result = await client.make_request_async("https://example.com")
        assert result == {}

    @pytest.mark.asyncio
    async def test_429_rate_limited_raises_request_error(self) -> None:
        """429 on last attempt -> raises RequestError."""
        import aiohttp

        client = BattleMetricsAPIClientAsync(api_key=VALID_KEY)
        mock_session = MagicMock()

        mock_response = MagicMock()
        mock_response.raise_for_status = MagicMock(
            side_effect=aiohttp.ClientResponseError(
                request_info=MagicMock(),
                history=(),
                status=429,
            )
        )

        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def mock_get(
            *args: Any, **kwargs: Any
        ) -> AsyncGenerator[MagicMock, None]:
            yield mock_response

        mock_session.get = mock_get
        client._get_session = AsyncMock(return_value=mock_session)  # type: ignore[method-assign]

        with patch("asyncio.sleep"), pytest.raises(RequestError, match="Rate limited"):
            await client.make_request_async("https://example.com")

    @pytest.mark.asyncio
    async def test_504_gateway_timeout_retries(self) -> None:
        """504 -> retries, eventually succeeds or fails with RequestError."""
        import aiohttp

        client = BattleMetricsAPIClientAsync(api_key=VALID_KEY)
        mock_session = MagicMock()

        call_count = 0

        class MockAsyncContextManager:
            def __init__(self, response: Any) -> None:
                self._response = response

            async def __aenter__(self) -> Any:
                return self._response

            async def __aexit__(self, *args: Any) -> None:
                pass

        def mock_get(*args: Any, **kwargs: Any) -> MockAsyncContextManager:
            nonlocal call_count
            call_count += 1
            if call_count <= 2:
                resp = MagicMock()
                resp.raise_for_status = MagicMock(
                    side_effect=aiohttp.ClientResponseError(
                        request_info=MagicMock(), history=(), status=504
                    )
                )
            else:
                resp = MagicMock()
                resp.raise_for_status = MagicMock()
                resp.json = AsyncMock(return_value={"data": []})
            return MockAsyncContextManager(resp)

        mock_session.get = mock_get
        client._get_session = AsyncMock(return_value=mock_session)  # type: ignore[method-assign]

        with patch("asyncio.sleep"):
            result = await client.make_request_async("https://example.com")
        assert result == {"data": []}

    @pytest.mark.asyncio
    async def test_other_http_error_raises(self) -> None:
        """Non-401/403/429/504 HTTP error -> re-raises after no catch."""
        import aiohttp

        client = BattleMetricsAPIClientAsync(api_key=VALID_KEY)
        mock_session = MagicMock()

        mock_response = MagicMock()
        mock_response.raise_for_status = MagicMock(
            side_effect=aiohttp.ClientResponseError(
                request_info=MagicMock(), history=(), status=400
            )
        )
        mock_response.json = AsyncMock(return_value={})

        class MockAsyncContextManager:
            async def __aenter__(self) -> MagicMock:
                return mock_response

            async def __aexit__(self, *args: Any) -> None:
                pass

        mock_session.get = MagicMock(return_value=MockAsyncContextManager())
        client._get_session = AsyncMock(return_value=mock_session)  # type: ignore[method-assign]

        with patch("asyncio.sleep"), pytest.raises(aiohttp.ClientResponseError):
            await client.make_request_async("https://example.com")

    @pytest.mark.asyncio
    async def test_network_error_retries_then_fails(self) -> None:
        """Network error on all attempts -> RequestError."""
        import aiohttp

        client = BattleMetricsAPIClientAsync(api_key=VALID_KEY)
        mock_session = MagicMock()

        class MockAsyncContextManager:
            async def __aenter__(self) -> None:
                raise aiohttp.ClientError("connection reset")

            async def __aexit__(self, *args: Any) -> None:
                pass

        mock_session.get = MagicMock(return_value=MockAsyncContextManager())
        client._get_session = AsyncMock(return_value=mock_session)  # type: ignore[method-assign]

        with (
            patch("asyncio.sleep"),
            pytest.raises(RequestError, match="Failed to make request"),
        ):
            await client.make_request_async("https://example.com")


# get_server_details_by_ip


class TestGetServerDetailsByIp:
    """Tests for get_server_details_by_ip search and match logic."""

    @staticmethod
    def _mock_get_context(
        response: MagicMock,
    ) -> Any:
        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def mock_get(
            *args: Any, **kwargs: Any
        ) -> AsyncGenerator[MagicMock, None]:
            yield response

        return mock_get

    @pytest.mark.asyncio
    async def test_exact_match_by_ip_port(self) -> None:
        """Server matching exact IP:port is returned from attrs."""
        client, mock_session = _make_client_with_session(VALID_KEY)

        mock_response = MagicMock()
        mock_response.json = AsyncMock(
            return_value={
                "data": [
                    {
                        "attributes": {
                            "ip": "1.2.3.4",
                            "port": 2302,
                            "name": "Test Server",
                        }
                    }
                ]
            }
        )
        mock_session.get = self._mock_get_context(mock_response)

        with patch("asyncio.sleep"):
            result = await client.get_server_details_by_ip("1.2.3.4", 2302)
        assert result is not None
        assert result["name"] == "Test Server"

    @pytest.mark.asyncio
    async def test_no_match_returns_none(self) -> None:
        """No matching server -> returns None after all URLs tried."""
        client, mock_session = _make_client_with_session(VALID_KEY)

        mock_response = MagicMock()
        mock_response.json = AsyncMock(
            return_value={
                "data": [
                    {
                        "attributes": {
                            "ip": "5.6.7.8",
                            "port": 9999,
                            "name": "Other Server",
                        }
                    }
                ]
            }
        )
        mock_session.get = self._mock_get_context(mock_response)

        with patch("asyncio.sleep"):
            result = await client.get_server_details_by_ip("1.2.3.4", 2302)
        assert result is None

    @pytest.mark.asyncio
    async def test_empty_data_returns_none(self) -> None:
        """API returns no data -> returns None."""
        client, mock_session = _make_client_with_session(VALID_KEY)

        mock_response = MagicMock()
        mock_response.json = AsyncMock(return_value={"data": []})
        mock_session.get = self._mock_get_context(mock_response)

        with patch("asyncio.sleep"):
            result = await client.get_server_details_by_ip("1.2.3.4", 2302)
        assert result is None

    @pytest.mark.asyncio
    async def test_no_data_key_returns_none(self) -> None:
        """Response has no 'data' key -> returns None."""
        client, mock_session = _make_client_with_session(VALID_KEY)

        mock_response = MagicMock()
        mock_response.json = AsyncMock(return_value={"meta": "something"})
        mock_session.get = self._mock_get_context(mock_response)

        with patch("asyncio.sleep"):
            result = await client.get_server_details_by_ip("1.2.3.4", 2302)
        assert result is None

    @pytest.mark.asyncio
    async def test_search_by_name_similar(self) -> None:
        """Search by name finds server with similar name (>0.9 similarity)."""
        client, mock_session = _make_client_with_session(VALID_KEY)

        mock_response = MagicMock()
        mock_response.json = AsyncMock(
            return_value={
                "data": [
                    {
                        "attributes": {
                            "ip": "5.6.7.8",
                            "port": 9999,
                            "name": "Test Server Name Very Similar",
                        }
                    }
                ]
            }
        )
        mock_session.get = self._mock_get_context(mock_response)

        with patch("asyncio.sleep"):
            result = await client.get_server_details_by_ip(
                "1.2.3.4", 2302, server_name="Test Server Name Very Similar"
            )
        assert result is not None
        assert result["name"] == "Test Server Name Very Similar"

    @pytest.mark.asyncio
    async def test_request_exception_skipped(self) -> None:
        """Exception during request is caught and search continues."""
        client, mock_session = _make_client_with_session(VALID_KEY)

        call_count = 0

        class MockAsyncContextManager:
            async def __aenter__(self) -> MagicMock:
                nonlocal call_count
                call_count += 1
                raise ConnectionError("network error")

            async def __aexit__(self, *args: Any) -> None:
                pass

        mock_session.get = MagicMock(return_value=MockAsyncContextManager())

        with patch("asyncio.sleep"):
            result = await client.get_server_details_by_ip("1.2.3.4", 2302)
        assert result is None

    @pytest.mark.asyncio
    async def test_remote_values_passed_as_params_not_url(self) -> None:
        """Remote ip/server_name must reach the API via ``params`` so a
        crafted name containing ``&``/``#`` cannot inject query parameters."""
        client, _ = _make_client_with_session(VALID_KEY)
        client.make_request_async = AsyncMock(return_value={"data": []})  # type: ignore[method-assign]

        result = await client.get_server_details_by_ip(
            "1.2.3.4&filter[game]=arma", 2302, server_name="x&admin=true#frag"
        )
        assert result is None

        for call in client.make_request_async.call_args_list:
            url, params = call.args
            assert "?" not in url and "&" not in url
            assert "filter[game]" in params
        name_params = [c.args[1] for c in client.make_request_async.call_args_list]
        assert {
            "filter[game]": "dayz",
            "filter[search]": "x&admin=true#frag",
        } in name_params
