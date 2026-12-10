"""Tests for AsyncHttpClient, RateLimiter, HttpResponse and RestClient.

Targets 100% coverage of core/services/network/async_http_client.py.
"""

import asyncio
import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest

from core.services.network.async_http_client import (
    AsyncHttpClient,
    HttpResponse,
    RateLimiter,
    RestClient,
)
from core.utils.cancellation import CancellationToken


def _make_response(
    status: int = 200,
    body: str = "hello",
    headers: dict[str, str] | None = None,
    url: str = "https://example.com/api",
) -> MagicMock:
    """Builds a mocked aiohttp response."""
    response = MagicMock()
    response.status = status
    response.headers = (
        headers if headers is not None else {"Content-Type": "text/plain"}
    )
    response.url = url
    response.text = AsyncMock(return_value=body)
    return response


class _FakeContextManager:
    """Async context manager wrapping a mocked response."""

    def __init__(self, response: MagicMock):
        self._response = response

    async def __aenter__(self) -> MagicMock:
        return self._response

    async def __aexit__(self, *args: Any) -> bool:
        return False


def _make_session(response_or_side_effect: Any) -> MagicMock:
    """Builds a mocked session whose request() returns a context manager."""
    session = MagicMock()
    if isinstance(response_or_side_effect, BaseException):
        session.request = MagicMock(side_effect=response_or_side_effect)
    else:
        session.request = MagicMock(
            return_value=_FakeContextManager(response_or_side_effect)
        )
    return session


def _make_client(**kwargs: Any) -> AsyncHttpClient:
    """Builds an AsyncHttpClient with a dummy runtime."""
    return AsyncHttpClient(MagicMock(), **kwargs)


def _patch_request_path(client: AsyncHttpClient, session: MagicMock) -> Any:
    """Patches rate limiter and session lookup for _make_request tests."""
    limiter = MagicMock()
    limiter.acquire = AsyncMock(return_value=None)
    return (
        patch.object(client, "_get_rate_limiter", return_value=limiter),
        patch.object(client, "_get_session", new=AsyncMock(return_value=session)),
    )


class TestHttpResponse:
    """Tests for HttpResponse dataclass."""

    def test_json_valid(self) -> None:
        response = HttpResponse(200, '{"key": "value"}', {}, "https://x.test", 5)
        assert response.json == {"key": "value"}

    def test_json_invalid_returns_none(self) -> None:
        response = HttpResponse(200, "not-json{{{", {}, "https://x.test", 5)
        assert response.json is None

    def test_json_list_payload(self) -> None:
        payload = json.dumps([1, 2, 3])
        response = HttpResponse(200, payload, {}, "https://x.test", 1)
        assert response.json == [1, 2, 3]

    def test_text_returns_content(self) -> None:
        response = HttpResponse(200, "body-text", {"a": "b"}, "https://x.test", 3)
        assert response.text == "body-text"


class TestRateLimiter:
    """Tests for RateLimiter."""

    def test_init_defaults(self) -> None:
        limiter = RateLimiter()
        assert limiter.requests_per_minute == 60
        assert limiter.burst == 10
        assert limiter.tokens == float(10)

    def test_init_custom(self) -> None:
        limiter = RateLimiter(requests_per_minute=120, burst=5)
        assert limiter.requests_per_minute == 120
        assert limiter.burst == 5
        assert limiter.tokens == float(5)

    @pytest.mark.asyncio
    async def test_acquire_with_tokens_no_wait(self) -> None:
        limiter = RateLimiter(requests_per_minute=60, burst=10)
        with patch("asyncio.sleep", new=AsyncMock()) as sleep_mock:
            await limiter.acquire()
        sleep_mock.assert_not_called()
        assert limiter.tokens == float(9)

    @pytest.mark.asyncio
    async def test_acquire_refills_capped_at_burst(self) -> None:
        limiter = RateLimiter(requests_per_minute=60, burst=10)
        limiter.tokens = 9.0
        limiter.last_update -= 3600.0
        with patch("asyncio.sleep", new=AsyncMock()) as sleep_mock:
            await limiter.acquire()
        sleep_mock.assert_not_called()
        assert limiter.tokens == float(9)

    @pytest.mark.asyncio
    async def test_acquire_waits_when_no_tokens(self) -> None:
        limiter = RateLimiter(requests_per_minute=60, burst=10)
        limiter.tokens = 0.0
        with patch("asyncio.sleep", new=AsyncMock()) as sleep_mock:
            await limiter.acquire()
        sleep_mock.assert_awaited_once()
        assert limiter.tokens == float(0)


class TestAsyncHttpClientInit:
    """Tests for construction and helpers."""

    def test_init_stores_attributes(self) -> None:
        runtime = MagicMock()
        client = AsyncHttpClient(
            runtime, timeout=12.0, max_connections=7, max_connections_per_host=3
        )
        assert client.runtime is runtime
        assert client.default_timeout == 12.0
        assert client.timeout == aiohttp.ClientTimeout(total=12.0)
        assert client.max_connections == 7
        assert client.max_connections_per_host == 3
        assert client._session is None
        assert client._session_lock is None
        assert client._bound_loop is None
        assert client._stats == {
            "requests_count": 0,
            "total_time_ms": 0,
            "errors_count": 0,
        }
        assert client._rate_limiters == {}

    def test_get_rate_limiter_creates_and_reuses(self) -> None:
        client = _make_client()
        first = client._get_rate_limiter("https://example.com/api?a=1")
        second = client._get_rate_limiter("https://example.com/other")
        assert first is second
        other = client._get_rate_limiter("https://other.test/x")
        assert other is not first


class TestGetSession:
    """Tests for _get_session."""

    @pytest.mark.asyncio
    async def test_creates_session_and_reuses(self) -> None:
        client = _make_client()
        fake_session = MagicMock()
        fake_session.closed = False
        with (
            patch(
                "core.services.network.async_http_client.aiohttp.TCPConnector"
            ) as conn_mock,
            patch(
                "core.services.network.async_http_client.aiohttp.ClientSession",
                return_value=fake_session,
            ) as session_mock,
        ):
            first = await client._get_session()
            second = await client._get_session()
        assert first is fake_session
        assert second is fake_session
        assert session_mock.call_count == 1
        conn_mock.assert_called_once_with(
            limit=client.max_connections,
            limit_per_host=client.max_connections_per_host,
            ttl_dns_cache=300,
            use_dns_cache=True,
            enable_cleanup_closed=True,
            force_close=True,
        )
        assert client._bound_loop is asyncio.get_running_loop()
        client._session = None

    @pytest.mark.asyncio
    async def test_recreates_closed_session(self) -> None:
        client = _make_client()
        closed_session = MagicMock()
        closed_session.closed = True
        fresh_session = MagicMock()
        fresh_session.closed = False
        client._session = closed_session
        client._bound_loop = asyncio.get_running_loop()
        client._session_lock = asyncio.Lock()
        with (
            patch("core.services.network.async_http_client.aiohttp.TCPConnector"),
            patch(
                "core.services.network.async_http_client.aiohttp.ClientSession",
                return_value=fresh_session,
            ),
        ):
            result = await client._get_session()
        assert result is fresh_session

    @pytest.mark.asyncio
    async def test_loop_change_closes_and_recreates(self) -> None:
        client = _make_client()
        old_session = MagicMock()
        old_session.closed = False
        client._session = old_session
        client._session_lock = asyncio.Lock()
        client._bound_loop = MagicMock()
        fresh_session = MagicMock()
        fresh_session.closed = False
        with (
            patch(
                "core.services.network.async_http_client.close_aiohttp_session",
                new=AsyncMock(),
            ) as close_mock,
            patch("core.services.network.async_http_client.aiohttp.TCPConnector"),
            patch(
                "core.services.network.async_http_client.aiohttp.ClientSession",
                return_value=fresh_session,
            ),
        ):
            result = await client._get_session()
        close_mock.assert_awaited_once_with(old_session)
        assert result is fresh_session
        assert client._bound_loop is asyncio.get_running_loop()

    @pytest.mark.asyncio
    async def test_loop_change_concurrent_calls_share_one_session(self) -> None:
        """Concurrent first calls after a loop change create one session."""
        import asyncio

        client = _make_client()
        old_session = MagicMock()
        old_session.closed = False
        client._session = old_session
        client._session_lock = asyncio.Lock()
        client._bound_loop = MagicMock()
        fresh_session = MagicMock()
        fresh_session.closed = False

        async def _slow_close(_session: Any) -> None:
            await asyncio.sleep(0.05)

        with (
            patch(
                "core.services.network.async_http_client.close_aiohttp_session",
                side_effect=_slow_close,
            ),
            patch("core.services.network.async_http_client.aiohttp.TCPConnector"),
            patch(
                "core.services.network.async_http_client.aiohttp.ClientSession",
                return_value=fresh_session,
            ) as session_mock,
        ):
            results = await asyncio.gather(client._get_session(), client._get_session())
        assert session_mock.call_count == 1
        assert results[0] is fresh_session
        assert results[1] is fresh_session

    @pytest.mark.asyncio
    async def test_stale_lock_from_failed_creation_is_replaced(self) -> None:
        """Lock orphaned by a failed creation on a dead loop is swapped."""
        client = _make_client()
        stale_lock = asyncio.Lock()
        client._session_lock = stale_lock
        client._session_lock_loop = MagicMock()  # a dead loop, not running
        client._bound_loop = None
        client._session = None
        fresh_session = MagicMock()
        fresh_session.closed = False
        with (
            patch("core.services.network.async_http_client.aiohttp.TCPConnector"),
            patch(
                "core.services.network.async_http_client.aiohttp.ClientSession",
                return_value=fresh_session,
            ),
        ):
            result = await client._get_session()
        assert result is fresh_session
        assert client._session_lock is not stale_lock
        assert client._session_lock_loop is asyncio.get_running_loop()

    @pytest.mark.asyncio
    async def test_loop_change_stale_close_failure_does_not_block_creation(
        self,
    ) -> None:
        """A failing stale-session close is logged, creation proceeds."""
        client = _make_client()
        old_session = MagicMock()
        old_session.closed = False
        client._session = old_session
        client._session_lock = asyncio.Lock()
        client._bound_loop = MagicMock()
        fresh_session = MagicMock()
        fresh_session.closed = False
        with (
            patch(
                "core.services.network.async_http_client.close_aiohttp_session",
                new=AsyncMock(side_effect=RuntimeError("loop is closed")),
            ),
            patch("core.services.network.async_http_client.aiohttp.TCPConnector"),
            patch(
                "core.services.network.async_http_client.aiohttp.ClientSession",
                return_value=fresh_session,
            ),
        ):
            result = await client._get_session()
        assert result is fresh_session

    @pytest.mark.asyncio
    async def test_session_creation_error_closes_partial_session(self) -> None:
        client = _make_client()
        partial = MagicMock()
        partial.closed = False
        partial.close = AsyncMock()
        with (
            patch("core.services.network.async_http_client.aiohttp.TCPConnector"),
            patch(
                "core.services.network.async_http_client.aiohttp.ClientSession",
                return_value=partial,
            ),
            patch("core.services.network.async_http_client.logger") as logger_mock,
        ):
            logger_mock.debug.side_effect = ValueError("boom")
            with pytest.raises(ValueError, match="boom"):
                await client._get_session()
        partial.close.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_session_creation_error_no_session_to_close(self) -> None:
        client = _make_client()
        with (
            patch("core.services.network.async_http_client.aiohttp.TCPConnector"),
            patch(
                "core.services.network.async_http_client.aiohttp.ClientSession",
                side_effect=RuntimeError("cannot create"),
            ),
            pytest.raises(RuntimeError, match="cannot create"),
        ):
            await client._get_session()


class TestClose:
    """Tests for close()."""

    @pytest.mark.asyncio
    async def test_close_no_session(self) -> None:
        client = _make_client()
        client._session = None
        await client.close()

    @pytest.mark.asyncio
    async def test_close_already_closed(self) -> None:
        client = _make_client()
        session = MagicMock()
        session.closed = True
        session.close = AsyncMock()
        client._session = session
        await client.close()
        session.close.assert_not_called()

    @pytest.mark.asyncio
    async def test_close_open_session(self) -> None:
        client = _make_client()
        session = MagicMock()
        session.closed = False
        session.close = AsyncMock()
        client._session = session
        await client.close()
        session.close.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_close_error_is_logged(self) -> None:
        client = _make_client()
        session = MagicMock()
        session.closed = False
        session.close = AsyncMock(side_effect=OSError("close failed"))
        client._session = session
        await client.close()


class TestMakeRequest:
    """Tests for _make_request."""

    @pytest.mark.asyncio
    async def test_cancelled_before_start(self) -> None:
        client = _make_client()
        token = CancellationToken()
        token.cancel()
        with pytest.raises(asyncio.CancelledError):
            await client._make_request("GET", "https://example.com/x", token)

    @pytest.mark.asyncio
    async def test_success_without_token(self) -> None:
        client = _make_client()
        response = _make_response(status=200, body="ok")
        session = _make_session(response)
        limiter_ctx, session_ctx = _patch_request_path(client, session)
        with limiter_ctx, session_ctx:
            result = await client._make_request("GET", "https://example.com/x")
        assert isinstance(result, HttpResponse)
        assert result.status_code == 200
        assert result.content == "ok"
        assert result.headers == {"Content-Type": "text/plain"}
        assert result.url == "https://example.com/api"
        assert client._stats["requests_count"] == 1
        assert client._stats["errors_count"] == 0

    @pytest.mark.asyncio
    async def test_error_status_without_token(self) -> None:
        client = _make_client()
        response = _make_response(status=404, body="missing")
        session = _make_session(response)
        limiter_ctx, session_ctx = _patch_request_path(client, session)
        with limiter_ctx, session_ctx:
            result = await client._make_request("GET", "https://example.com/x")
        assert result.status_code == 404
        assert client._stats["requests_count"] == 1
        assert client._stats["errors_count"] == 1

    @pytest.mark.asyncio
    async def test_success_with_token_content_first(self) -> None:
        client = _make_client()
        response = _make_response(status=200, body="token-ok")
        session = _make_session(response)
        token = MagicMock()
        token.is_cancelled = False
        content_task = MagicMock()
        cancel_task = MagicMock()
        content_task.result.return_value = "token-ok"
        token.create_task.side_effect = [content_task, cancel_task]
        limiter_ctx, session_ctx = _patch_request_path(client, session)
        with (
            limiter_ctx,
            session_ctx,
            patch(
                "core.services.network.async_http_client.asyncio.wait",
                new=AsyncMock(return_value=({content_task}, set())),
            ),
        ):
            result = await client._make_request("GET", "https://example.com/x", token)
        assert result.content == "token-ok"
        assert client._stats["requests_count"] == 1
        assert client._stats["errors_count"] == 0

    @pytest.mark.asyncio
    async def test_error_status_with_token(self) -> None:
        client = _make_client()
        response = _make_response(status=500, body="boom")
        session = _make_session(response)
        token = MagicMock()
        token.is_cancelled = False
        content_task = MagicMock()
        cancel_task = MagicMock()
        content_task.result.return_value = "boom"
        token.create_task.side_effect = [content_task, cancel_task]
        limiter_ctx, session_ctx = _patch_request_path(client, session)
        with (
            limiter_ctx,
            session_ctx,
            patch(
                "core.services.network.async_http_client.asyncio.wait",
                new=AsyncMock(return_value=({content_task}, set())),
            ),
        ):
            result = await client._make_request("GET", "https://example.com/x", token)
        assert result.status_code == 500
        assert client._stats["errors_count"] == 1

    @pytest.mark.asyncio
    async def test_cancelled_during_headers(self) -> None:
        client = _make_client()
        response = _make_response()
        token = CancellationToken()

        def _fake_request(*args: Any, **kwargs: Any) -> Any:
            token.cancel()
            return _FakeContextManager(response)

        session = MagicMock()
        session.request = MagicMock(side_effect=_fake_request)
        limiter_ctx, session_ctx = _patch_request_path(client, session)
        with limiter_ctx, session_ctx, pytest.raises(asyncio.CancelledError):
            await client._make_request("GET", "https://example.com/x", token)

    @pytest.mark.asyncio
    async def test_cancelled_during_body(self) -> None:
        client = _make_client()
        response = _make_response(body="partial")
        session = _make_session(response)
        token = MagicMock()
        token.is_cancelled = False
        content_task = MagicMock()
        cancel_task = MagicMock()
        token.create_task.side_effect = [content_task, cancel_task]
        limiter_ctx, session_ctx = _patch_request_path(client, session)
        with (
            limiter_ctx,
            session_ctx,
            patch(
                "core.services.network.async_http_client.asyncio.wait",
                new=AsyncMock(return_value=({cancel_task}, set())),
            ),
            pytest.raises(asyncio.CancelledError),
        ):
            await client._make_request("GET", "https://example.com/x", token)
        content_task.cancel.assert_called_once()

    @pytest.mark.asyncio
    async def test_timeout_error(self) -> None:
        client = _make_client()
        session = _make_session(TimeoutError("timed out"))
        limiter_ctx, session_ctx = _patch_request_path(client, session)
        with limiter_ctx, session_ctx, pytest.raises(TimeoutError):
            await client._make_request("GET", "https://example.com/x")
        assert client._stats["errors_count"] == 1

    @pytest.mark.asyncio
    async def test_cancelled_error_propagates(self) -> None:
        client = _make_client()
        session = _make_session(asyncio.CancelledError("stop"))
        limiter_ctx, session_ctx = _patch_request_path(client, session)
        with limiter_ctx, session_ctx, pytest.raises(asyncio.CancelledError):
            await client._make_request("GET", "https://example.com/x")

    @pytest.mark.asyncio
    async def test_os_error(self) -> None:
        client = _make_client()
        session = _make_session(OSError("net"))
        limiter_ctx, session_ctx = _patch_request_path(client, session)
        with limiter_ctx, session_ctx, pytest.raises(OSError):
            await client._make_request("GET", "https://example.com/x")
        assert client._stats["errors_count"] == 1

    @pytest.mark.asyncio
    async def test_runtime_error(self) -> None:
        client = _make_client()
        session = _make_session(RuntimeError("rt"))
        limiter_ctx, session_ctx = _patch_request_path(client, session)
        with limiter_ctx, session_ctx, pytest.raises(RuntimeError):
            await client._make_request("GET", "https://example.com/x")
        assert client._stats["errors_count"] == 1

    @pytest.mark.asyncio
    async def test_connection_error(self) -> None:
        client = _make_client()
        session = _make_session(ConnectionError("conn"))
        limiter_ctx, session_ctx = _patch_request_path(client, session)
        with limiter_ctx, session_ctx, pytest.raises(ConnectionError):
            await client._make_request("GET", "https://example.com/x")
        assert client._stats["errors_count"] == 1


class TestHttpVerbs:
    """Tests for get/post/put/delete wrappers."""

    @pytest.mark.asyncio
    async def test_get_forwards_params(self) -> None:
        client = _make_client()
        with patch.object(
            client, "_make_request", new=AsyncMock(return_value=MagicMock())
        ) as m:
            token = CancellationToken()
            await client.get(
                "https://example.com/x",
                params={"a": "1"},
                headers={"H": "v"},
                cancellation_token=token,
            )
        m.assert_awaited_once_with(
            "GET",
            "https://example.com/x",
            params={"a": "1"},
            headers={"H": "v"},
            cancellation_token=token,
        )

    @pytest.mark.asyncio
    async def test_post_all_kwargs(self) -> None:
        client = _make_client()
        with patch.object(
            client, "_make_request", new=AsyncMock(return_value=MagicMock())
        ) as m:
            await client.post(
                "https://example.com/x",
                data={"f": "1"},
                json_data={"j": 1},
                headers={"H": "v"},
            )
        m.assert_awaited_once_with(
            "POST",
            "https://example.com/x",
            cancellation_token=None,
            data={"f": "1"},
            json={"j": 1},
            headers={"H": "v"},
        )

    @pytest.mark.asyncio
    async def test_post_no_kwargs(self) -> None:
        client = _make_client()
        with patch.object(
            client, "_make_request", new=AsyncMock(return_value=MagicMock())
        ) as m:
            await client.post("https://example.com/x")
        m.assert_awaited_once_with(
            "POST", "https://example.com/x", cancellation_token=None
        )

    @pytest.mark.asyncio
    async def test_post_data_only_str(self) -> None:
        client = _make_client()
        with patch.object(
            client, "_make_request", new=AsyncMock(return_value=MagicMock())
        ) as m:
            await client.post("https://example.com/x", data="raw-body")
        m.assert_awaited_once_with(
            "POST", "https://example.com/x", cancellation_token=None, data="raw-body"
        )

    @pytest.mark.asyncio
    async def test_put_all_kwargs(self) -> None:
        client = _make_client()
        with patch.object(
            client, "_make_request", new=AsyncMock(return_value=MagicMock())
        ) as m:
            await client.put(
                "https://example.com/x",
                data={"f": "1"},
                json_data={"j": 2},
                headers={"H": "v"},
            )
        m.assert_awaited_once_with(
            "PUT",
            "https://example.com/x",
            cancellation_token=None,
            data={"f": "1"},
            json={"j": 2},
            headers={"H": "v"},
        )

    @pytest.mark.asyncio
    async def test_put_no_kwargs(self) -> None:
        client = _make_client()
        with patch.object(
            client, "_make_request", new=AsyncMock(return_value=MagicMock())
        ) as m:
            await client.put("https://example.com/x")
        m.assert_awaited_once_with(
            "PUT", "https://example.com/x", cancellation_token=None
        )

    @pytest.mark.asyncio
    async def test_delete_forwards_headers(self) -> None:
        client = _make_client()
        with patch.object(
            client, "_make_request", new=AsyncMock(return_value=MagicMock())
        ) as m:
            token = CancellationToken()
            await client.delete(
                "https://example.com/x", headers={"H": "v"}, cancellation_token=token
            )
        m.assert_awaited_once_with(
            "DELETE",
            "https://example.com/x",
            headers={"H": "v"},
            cancellation_token=token,
        )


class TestStats:
    """Tests for get_stats / reset_stats."""

    def test_get_stats_empty(self) -> None:
        client = _make_client()
        stats = client.get_stats()
        assert stats["requests_count"] == 0
        assert stats["avg_time_ms"] == 0

    def test_get_stats_with_requests(self) -> None:
        client = _make_client()
        client._stats = {
            "requests_count": 4,
            "total_time_ms": 100,
            "errors_count": 1,
        }
        stats = client.get_stats()
        assert stats["avg_time_ms"] == 25
        assert stats["requests_count"] == 4

    def test_reset_stats(self) -> None:
        client = _make_client()
        client._stats = {
            "requests_count": 4,
            "total_time_ms": 100,
            "errors_count": 1,
        }
        client.reset_stats()
        assert client._stats == {
            "requests_count": 0,
            "total_time_ms": 0,
            "errors_count": 0,
        }


class TestRestClientMethods:
    """Tests for RestClient high-level methods."""

    def test_init_strips_trailing_slash(self) -> None:
        http_client = MagicMock()
        client = RestClient("https://api.example.com/", http_client)
        assert client.base_url == "https://api.example.com"
        assert client.http_client is http_client

    @pytest.mark.asyncio
    async def test_get(self) -> None:
        http_client = MagicMock()
        http_client.get = AsyncMock(return_value=MagicMock())
        client = RestClient("https://api.example.com", http_client)
        token = CancellationToken()
        await client.get(
            "items", params={"a": "1"}, headers={"H": "v"}, cancellation_token=token
        )
        http_client.get.assert_awaited_once_with(
            "https://api.example.com/items", {"a": "1"}, {"H": "v"}, token
        )

    @pytest.mark.asyncio
    async def test_post(self) -> None:
        http_client = MagicMock()
        http_client.post = AsyncMock(return_value=MagicMock())
        client = RestClient("https://api.example.com", http_client)
        await client.post(
            "items", data={"f": "1"}, json_data={"j": 1}, headers={"H": "v"}
        )
        http_client.post.assert_awaited_once_with(
            "https://api.example.com/items", {"f": "1"}, {"j": 1}, {"H": "v"}, None
        )

    @pytest.mark.asyncio
    async def test_put(self) -> None:
        http_client = MagicMock()
        http_client.put = AsyncMock(return_value=MagicMock())
        client = RestClient("https://api.example.com", http_client)
        await client.put("items/1", data="raw", json_data={"j": 1})
        http_client.put.assert_awaited_once_with(
            "https://api.example.com/items/1", "raw", {"j": 1}, None, None
        )

    @pytest.mark.asyncio
    async def test_delete(self) -> None:
        http_client = MagicMock()
        http_client.delete = AsyncMock(return_value=MagicMock())
        client = RestClient("https://api.example.com/", http_client)
        await client.delete("/items/1", headers={"H": "v"})
        http_client.delete.assert_awaited_once_with(
            "https://api.example.com/items/1", {"H": "v"}, None
        )
