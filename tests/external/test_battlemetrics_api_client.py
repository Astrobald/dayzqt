from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.interfaces.server_interfaces import IBattleMetricsAPIClientAsync
from core.services.servers.battlemetrics_api_client import (
    BattleMetricsAPIClientAsync,
    RequestError,
)

API_KEY = "test_api_key_abcdefghijklmnopqrstuvwxyz"


class APIClientFixture:
    def __init__(self, client: BattleMetricsAPIClientAsync, mock_session: MagicMock):
        self.client = client
        self.mock_session = mock_session


@pytest.fixture
def api_client(mocker: Any) -> APIClientFixture:
    """Provides a BattleMetricsAPIClientAsync instance with a test API key and mocked session."""
    client = BattleMetricsAPIClientAsync(api_key=API_KEY)
    # Mock the aiohttp session for this instance
    mock_session = MagicMock()
    mock_session.get = AsyncMock()
    mock_session.head = AsyncMock()
    mock_session.close = AsyncMock()
    # _get_session is async, so we need to return an async mock that yields the session
    mocker.patch.object(
        client, "_get_session", new_callable=AsyncMock, return_value=mock_session
    )
    return APIClientFixture(client, mock_session)


def test_init_with_valid_key() -> None:
    """Test that initialization succeeds with a non-empty API key."""
    client = BattleMetricsAPIClientAsync(api_key=API_KEY)
    assert client.api_key == API_KEY


def test_init_with_empty_key_succeeds() -> None:
    """Test that initialization succeeds with an empty API key for initial setup."""
    client = BattleMetricsAPIClientAsync(api_key="")
    assert client.api_key == ""


@pytest.mark.asyncio
async def test_test_api_key_success(api_client: APIClientFixture) -> None:
    """Test a successful API key validation (P1-C9: async)."""
    # Simulate a successful response from the API
    mock_response = MagicMock()
    mock_response.status = 200
    mock_response.raise_for_status = MagicMock()

    # Create a proper async context manager mock
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def mock_get_context(
        *args: Any, **kwargs: Any
    ) -> AsyncGenerator[MagicMock, None]:
        yield mock_response

    api_client.mock_session.get = mock_get_context

    result = await api_client.client.test_api_key_async()
    assert result is True


@pytest.mark.asyncio
async def test_test_api_key_failure(api_client: APIClientFixture) -> None:
    """Test a failed API key validation due to a non-200 status code (P1-C9: async)."""
    # Simulate a failed response (e.g., 401 Unauthorized)
    mock_response = MagicMock()
    mock_response.status = 401

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def mock_get_context(
        *args: Any, **kwargs: Any
    ) -> AsyncGenerator[MagicMock, None]:
        yield mock_response

    api_client.mock_session.get = mock_get_context

    result = await api_client.client.test_api_key_async()
    assert result is False
    # 401/403 = key without an active paid subscription: breaker trips
    assert api_client.client.subscription_blocked is True


@pytest.mark.asyncio
async def test_test_api_key_request_exception(api_client: APIClientFixture) -> None:
    """Test API key validation when a request exception occurs (P1-C9: async).

    Network errors are transient: the client returns True (assume valid)
    to avoid disabling the source on a temporary failure.
    """
    import aiohttp

    # Create a proper async context manager mock
    class MockAsyncContextManager:
        async def __aenter__(self) -> None:
            raise aiohttp.ClientError("Network Error")

        async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
            pass

    def mock_get(*args: Any, **kwargs: Any) -> MockAsyncContextManager:
        return MockAsyncContextManager()

    api_client.mock_session.get = mock_get

    result = await api_client.client.test_api_key_async()
    # Network errors are transient: client returns True to keep the source active
    assert result is True


@pytest.mark.asyncio
async def test_make_request_success_on_first_try(
    api_client: APIClientFixture, mocker: Any
) -> None:
    """Test a successful request on the first attempt (P1-C9: async)."""
    mock_response = MagicMock()
    mock_response.raise_for_status = MagicMock()  # Simulate no HTTP error
    mock_response.json = AsyncMock(
        return_value={"data": [], "links": {}}
    )  # Mock JSON response

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def mock_get_context(
        *args: Any, **kwargs: Any
    ) -> AsyncGenerator[MagicMock, None]:
        yield mock_response

    api_client.mock_session.get = mock_get_context

    url = "https://api.battlemetrics.com/servers/123"
    response = await api_client.client.make_request_async(url)

    assert response is not None


@pytest.mark.asyncio
async def test_make_request_failure_after_retries(
    api_client: APIClientFixture, mocker: Any
) -> None:
    """Test that a request fails after all retry attempts (P1-C9: async)."""
    # Mock asyncio.sleep to avoid waiting during the test
    mocker.patch("asyncio.sleep")

    # Simulate a persistent network error
    import aiohttp

    # Create a proper async context manager mock
    class MockAsyncContextManager:
        async def __aenter__(self) -> None:
            raise aiohttp.ClientError("Connection timed out")

        async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
            pass

    def mock_get(*args: Any, **kwargs: Any) -> MockAsyncContextManager:
        return MockAsyncContextManager()

    api_client.mock_session.get = mock_get

    url = "https://api.battlemetrics.com/servers/123"
    with pytest.raises(RequestError, match="Failed to make request to"):
        await api_client.client.make_request_async(url)


@pytest.mark.asyncio
async def test_make_request_success_after_one_failure(
    api_client: APIClientFixture, mocker: Any
) -> None:
    """Test a successful request on the second attempt (P1-C9: async)."""
    mock_sleep = mocker.patch("asyncio.sleep")

    # First call raises an exception, second call returns a valid response
    mock_success_response = MagicMock()
    mock_success_response.raise_for_status = MagicMock()
    mock_success_response.json = AsyncMock(
        return_value={"data": [], "links": {}}
    )  # Mock JSON response

    call_count = 0
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def mock_get_context(
        *args: Any, **kwargs: Any
    ) -> AsyncGenerator[MagicMock, None]:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            import aiohttp

            raise aiohttp.ClientError("First error")
        yield mock_success_response

    api_client.mock_session.get = mock_get_context

    url = "https://api.battlemetrics.com/servers/123"
    response = await api_client.client.make_request_async(url)

    assert response is not None
    assert call_count == 2
    mock_sleep.assert_called_once()


@pytest.mark.asyncio
async def test_make_request_403_trips_subscription_breaker(
    api_client: APIClientFixture,
) -> None:
    """A 403 rejection disables BattleMetrics for the session (paid API)."""
    import aiohttp

    mock_response = MagicMock()
    mock_response.raise_for_status = MagicMock(
        side_effect=aiohttp.ClientResponseError(
            request_info=MagicMock(), history=(), status=403
        )
    )

    call_count = 0
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def mock_get_context(
        *args: Any, **kwargs: Any
    ) -> AsyncGenerator[MagicMock, None]:
        nonlocal call_count
        call_count += 1
        yield mock_response

    api_client.mock_session.get = mock_get_context

    url = "https://api.battlemetrics.com/servers/123"
    response = await api_client.client.make_request_async(url)

    # No retry (with or without auth): single call, empty result
    assert response == {}
    assert call_count == 1
    assert api_client.client.subscription_blocked is True

    # Subsequent requests short-circuit without any HTTP call
    response2 = await api_client.client.make_request_async(url)
    assert response2 == {}
    assert call_count == 1


class TestApiKeyCharsValidator:
    """The charset validator lives on the interface (GUI reaches it there)."""

    @pytest.mark.parametrize(
        ("api_key", "expected"),
        [
            ("abcXYZ_09-.", True),
            ("  abcXYZ_09-.  ", True),
            ("", False),
            ("has space", False),
            ("bad!chars", False),
            ("accentsé", False),
        ],
    )
    def test_interface_validator(self, api_key: str, expected: bool) -> None:
        assert IBattleMetricsAPIClientAsync.is_valid_api_key_chars(api_key) is expected

    def test_concrete_inherits_interface_validator(self) -> None:
        """The concrete client inherits the interface validator unchanged."""
        assert BattleMetricsAPIClientAsync.is_valid_api_key_chars(
            "abc_123-."
        ) is IBattleMetricsAPIClientAsync.is_valid_api_key_chars("abc_123-.")
