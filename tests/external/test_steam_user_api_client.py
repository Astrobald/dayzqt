"""
Tests for async SteamUserAPIClient.
"""

from collections.abc import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest
import pytest_asyncio

from core.interfaces.infrastructure_interfaces import IPreferencesController
from core.services.steam.steam_user_api_client import SteamUserAPIClient
from tests.mock_factories import make_service_mock


@pytest.fixture
def mock_preferences_controller() -> MagicMock:
    """Provides a mocked IPreferencesController."""
    return make_service_mock(
        IPreferencesController, get="0123456789ABCDEF0123456789ABCDEF"
    )


@pytest_asyncio.fixture
async def api_client(
    mock_preferences_controller: MagicMock,
) -> AsyncGenerator[SteamUserAPIClient, None]:
    """Provides a SteamUserAPIClient instance with mocked dependencies."""
    client = SteamUserAPIClient(mock_preferences_controller)
    yield client
    # Cleanup
    await client.shutdown()


class TestSteamUserAPIClient:
    """Tests for SteamUserAPIClient."""

    def test_init(self, mock_preferences_controller: MagicMock) -> None:
        """Test that SteamUserAPIClient initializes correctly."""
        client = SteamUserAPIClient(mock_preferences_controller)
        assert client.preferences_controller == mock_preferences_controller
        assert client._session is None

    @pytest.mark.asyncio
    async def test_get_session_creates_session(
        self, api_client: SteamUserAPIClient
    ) -> None:
        """Test that _get_session creates a new session."""
        session = await api_client._get_session()
        assert session is not None
        assert not session.closed

    @pytest.mark.asyncio
    async def test_shutdown_closes_session(
        self, api_client: SteamUserAPIClient
    ) -> None:
        """Test that shutdown closes the session."""
        # Create a session first
        await api_client._get_session()
        assert api_client._session is not None

        # Shutdown
        await api_client.shutdown()

        assert api_client._session.closed

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_validate_steam_api_key_success(
        self, mock_get: AsyncMock, api_client: SteamUserAPIClient
    ) -> None:
        """Test successful API key validation."""
        # Setup mock response
        mock_response = AsyncMock()
        mock_response.status = 200
        mock_response.json.return_value = {
            "response": {"players": [{"steamid": "76561197960287930"}]}
        }
        mock_get.return_value.__aenter__.return_value = mock_response

        result = await api_client.validate_steam_api_key()

        assert result is True
        mock_get.assert_called_once()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_validate_steam_api_key_failure(
        self, mock_get: AsyncMock, api_client: SteamUserAPIClient
    ) -> None:
        """Test failed API key validation."""
        # Setup mock response
        mock_response = AsyncMock()
        mock_response.status = 200
        mock_response.json.return_value = {"response": {}}  # No players
        mock_get.return_value.__aenter__.return_value = mock_response

        result = await api_client.validate_steam_api_key()

        assert result is False

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_make_api_request_get_success(
        self, mock_get: AsyncMock, api_client: SteamUserAPIClient
    ) -> None:
        """Test successful GET API request."""
        mock_response = AsyncMock()
        mock_response.status = 200
        mock_response.json.return_value = {"test": "data"}
        mock_get.return_value.__aenter__.return_value = mock_response

        params = {"steamid": "123456789", "key": "test_api_key"}
        result = await api_client.make_api_request(
            "IPlayerService", "GetOwnedGames", "v0001", params, "GET"
        )

        assert result == {"test": "data"}
        mock_get.assert_called_once()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_make_api_request_http_error(
        self, mock_get: AsyncMock, api_client: SteamUserAPIClient
    ) -> None:
        """Test API request with HTTP error."""
        mock_response = AsyncMock()
        mock_response.status = 404
        mock_get.return_value.__aenter__.return_value = mock_response

        params = {"steamid": "123456789"}
        result = await api_client.make_api_request(
            "IPlayerService", "GetOwnedGames", "v0001", params
        )

        assert result == {}

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_make_api_request_exception(
        self, mock_get: AsyncMock, api_client: SteamUserAPIClient
    ) -> None:
        """Test API request that raises an exception."""
        mock_get.side_effect = aiohttp.ClientError("Network error")

        params = {"steamid": "123456789"}
        result = await api_client.make_api_request(
            "IPlayerService", "GetOwnedGames", "v0001", params
        )

        assert result == {}

    @pytest.mark.asyncio
    @patch(
        "core.services.steam.steam_user_api_client.SteamUserAPIClient.make_api_request"
    )
    async def test_get_owned_games_success(
        self, mock_make_request: AsyncMock, api_client: SteamUserAPIClient
    ) -> None:
        """Test successful retrieval of owned games."""
        mock_make_request.return_value = {
            "response": {
                "games": [
                    {"appid": 221100, "name": "DayZ"},
                    {"appid": 440, "name": "Team Fortress 2"},
                ]
            }
        }

        result = await api_client.get_owned_games("76561198000000000")

        assert len(result) == 2
        assert result[0]["appid"] == 221100
        assert result[0]["name"] == "DayZ"

    @pytest.mark.asyncio
    @patch(
        "core.services.steam.steam_user_api_client.SteamUserAPIClient.make_api_request"
    )
    async def test_get_owned_games_no_games(
        self, mock_make_request: AsyncMock, api_client: SteamUserAPIClient
    ) -> None:
        """Test retrieval when no games are returned."""
        mock_make_request.return_value = {"response": {}}

        result = await api_client.get_owned_games("76561198000000000")

        assert result == []
