"""Shared fixtures for external service boundary tests."""

from collections.abc import Generator
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.interfaces.infrastructure_interfaces import (
    ICacheService,
    IPreferencesController,
)
from core.interfaces.server_interfaces import (
    IBattleMetricsAPIClientAsync,
    IBattleMetricsResponseParser,
    IFavoritesStore,
)
from core.services.cache.servers_cache_service import ServersCacheService
from core.services.servers.battlemetrics_server_source import BattleMetricsServerSource
from core.services.servers.steam_api_server_source import SteamAPIServerSource
from tests.mock_factories import make_service_mock

# --- BattleMetricsServerSource ---


@pytest.fixture
def mock_api_client() -> MagicMock:
    """Provides a mocked IBattleMetricsAPIClientAsync."""
    mock = make_service_mock(
        IBattleMetricsAPIClientAsync,
        test_api_key_async=AsyncMock(return_value=True),
        make_request_async=AsyncMock(),
    )
    mock.subscription_blocked = False
    return mock


@pytest.fixture
def mock_response_parser() -> MagicMock:
    """Provides a mocked IBattleMetricsResponseParser."""
    mock = make_service_mock(IBattleMetricsResponseParser)
    mock.parse_server_data.side_effect = lambda server_data, _: server_data
    return mock


@pytest.fixture
def async_runtime_started() -> Generator[None, None, None]:
    """Start AsyncRuntime for tests that need it."""
    from core.async_runtime import AsyncRuntime

    runtime = AsyncRuntime()
    try:
        runtime.start()
        yield
    finally:
        if runtime.is_running():
            runtime.stop()


@pytest.fixture
def server_source(
    mock_api_client: MagicMock,
    mock_response_parser: MagicMock,
    mock_cache_service: MagicMock,
    mock_preferences_controller: MagicMock,
    async_runtime_started: None,
) -> BattleMetricsServerSource:
    """Provides a BattleMetricsServerSource instance with mocked dependencies."""
    return BattleMetricsServerSource(
        api_client=mock_api_client,
        response_parser=mock_response_parser,
        cache_service=mock_cache_service,
        preferences_controller=mock_preferences_controller,
    )


# --- SteamAPIServerSource ---


@pytest.fixture
def mock_cache_service() -> MagicMock:
    return make_service_mock(ICacheService)


@pytest.fixture
def mock_preferences_controller() -> MagicMock:
    mock = make_service_mock(IPreferencesController)
    mock.get.side_effect = lambda key, default=None: (
        "test_api_key" if key == "steam_api_key" else default
    )
    return mock


@pytest.fixture
def mock_favorites_store() -> MagicMock:
    return make_service_mock(IFavoritesStore)


@pytest.fixture
def steam_source(
    mock_cache_service: MagicMock,
    mock_preferences_controller: MagicMock,
    mock_favorites_store: MagicMock,
) -> SteamAPIServerSource:
    return SteamAPIServerSource(
        cache_service=mock_cache_service,
        preferences_controller=mock_preferences_controller,
        favorites_store=mock_favorites_store,
    )


@pytest.fixture
def mock_servers_cache_service() -> MagicMock:
    """ServersCacheService-specced mock.

    ``MagicMock(spec=ICacheService)`` fails the constructor's
    ``isinstance(cache_service, ServersCacheService)`` check, leaving
    ``servers_cache`` permanently ``None``. This spec passes it, so the
    servers-cache wiring is exercised for real instead of via
    ``patch.object``.
    """
    return make_service_mock(
        ServersCacheService,
        get_servers=None,
        set_servers=None,
        get_domain=None,
        set_domain=None,
        get_cache_age=None,
    )


@pytest.fixture
def steam_source_with_servers_cache(
    mock_servers_cache_service: MagicMock,
    mock_preferences_controller: MagicMock,
    mock_favorites_store: MagicMock,
) -> SteamAPIServerSource:
    """SteamAPIServerSource whose ``servers_cache`` is wired by the constructor."""
    return SteamAPIServerSource(
        cache_service=mock_servers_cache_service,
        preferences_controller=mock_preferences_controller,
        favorites_store=mock_favorites_store,
    )
