"""
Tests for async SteamOwnershipVerifier.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from core.interfaces.steam_interfaces import ISteamUserAPIClient
from core.services.steam.steam_ownership_verifier import (
    OwnershipStatus,
    SteamOwnershipVerifier,
)


@pytest.fixture
def mock_steam_api_client() -> MagicMock:
    """Provides a mocked ISteamUserAPIClient."""
    mock = MagicMock(spec=ISteamUserAPIClient)
    # Make get_owned_games return a coroutine by default
    mock.get_owned_games = AsyncMock()
    return mock


@pytest.fixture
def ownership_verifier(mock_steam_api_client: MagicMock) -> SteamOwnershipVerifier:
    """Provides a SteamOwnershipVerifier instance with mocked dependencies."""
    return SteamOwnershipVerifier(mock_steam_api_client, app_id=221100)


class TestSteamOwnershipVerifier:
    """Tests for SteamOwnershipVerifier."""

    def test_init(self, mock_steam_api_client: MagicMock) -> None:
        """Test that SteamOwnershipVerifier initializes correctly."""
        verifier = SteamOwnershipVerifier(mock_steam_api_client, app_id=221100)
        assert verifier.steam_user_api_client == mock_steam_api_client
        assert verifier._app_id == 221100

    @pytest.mark.asyncio
    async def test_verify_dayz_ownership_success(
        self,
        mock_steam_api_client: MagicMock,
        ownership_verifier: SteamOwnershipVerifier,
    ) -> None:
        """Test successful DayZ ownership verification."""
        mock_steam_api_client.get_owned_games.return_value = [
            {"appid": 440, "name": "Team Fortress 2"},
            {"appid": 221100, "name": "DayZ"},
            {"appid": 730, "name": "Counter-Strike 2"},
        ]

        result = await ownership_verifier.verify_dayz_ownership("76561198000000000")

        assert result is OwnershipStatus.OWNED
        mock_steam_api_client.get_owned_games.assert_called_once_with(
            "76561198000000000"
        )

    @pytest.mark.asyncio
    async def test_verify_dayz_ownership_no_dayz(
        self,
        mock_steam_api_client: MagicMock,
        ownership_verifier: SteamOwnershipVerifier,
    ) -> None:
        """Test ownership verification when user doesn't own DayZ."""
        mock_steam_api_client.get_owned_games.return_value = [
            {"appid": 440, "name": "Team Fortress 2"},
            {"appid": 730, "name": "Counter-Strike 2"},
        ]

        result = await ownership_verifier.verify_dayz_ownership("76561198000000000")

        assert result is OwnershipStatus.NOT_OWNED
        mock_steam_api_client.get_owned_games.assert_called_once_with(
            "76561198000000000"
        )

    @pytest.mark.asyncio
    async def test_verify_dayz_ownership_empty_games_list(
        self,
        mock_steam_api_client: MagicMock,
        ownership_verifier: SteamOwnershipVerifier,
    ) -> None:
        """An empty owned-games list is indistinguishable from an API failure."""
        mock_steam_api_client.get_owned_games.return_value = []

        result = await ownership_verifier.verify_dayz_ownership("76561198000000000")

        assert result is OwnershipStatus.UNVERIFIABLE
        mock_steam_api_client.get_owned_games.assert_called_once_with(
            "76561198000000000"
        )

    @pytest.mark.asyncio
    async def test_verify_dayz_ownership_api_error_fallback(
        self,
        mock_steam_api_client: MagicMock,
        ownership_verifier: SteamOwnershipVerifier,
    ) -> None:
        """An API error must be reported as unverifiable, not as ownership."""
        mock_steam_api_client.get_owned_games.side_effect = RuntimeError("API Error")

        result = await ownership_verifier.verify_dayz_ownership("76561198000000000")

        assert result is OwnershipStatus.UNVERIFIABLE
        mock_steam_api_client.get_owned_games.assert_called_once_with(
            "76561198000000000"
        )

    @pytest.mark.asyncio
    async def test_verify_dayz_ownership_different_app_id(
        self,
        mock_steam_api_client: MagicMock,
        ownership_verifier: SteamOwnershipVerifier,
    ) -> None:
        """Test ownership verification with different app ID constant."""
        # Temporarily change the resolved app ID (instance attribute)
        original_app_id = ownership_verifier._app_id
        ownership_verifier._app_id = 999999

        mock_steam_api_client.get_owned_games.return_value = [
            {"appid": 221100, "name": "DayZ"}
        ]

        result = await ownership_verifier.verify_dayz_ownership("76561198000000000")

        assert result is OwnershipStatus.NOT_OWNED  # Wrong app ID

        # Restore original app ID
        ownership_verifier._app_id = original_app_id

    @pytest.mark.asyncio
    async def test_verify_dayz_ownership_multiple_dayz_entries(
        self,
        mock_steam_api_client: MagicMock,
        ownership_verifier: SteamOwnershipVerifier,
    ) -> None:
        """Test ownership verification when DayZ appears multiple times in the list."""
        mock_steam_api_client.get_owned_games.return_value = [
            {"appid": 221100, "name": "DayZ"},
            {"appid": 440, "name": "Team Fortress 2"},
            {"appid": 221100, "name": "DayZ (duplicate)"},
        ]

        result = await ownership_verifier.verify_dayz_ownership("76561198000000000")

        assert result is OwnershipStatus.OWNED  # Duplicates still owned
        mock_steam_api_client.get_owned_games.assert_called_once_with(
            "76561198000000000"
        )

    @pytest.mark.asyncio
    async def test_verify_dayz_ownership_case_insensitive_name(
        self,
        mock_steam_api_client: MagicMock,
        ownership_verifier: SteamOwnershipVerifier,
    ) -> None:
        """Test that ownership verification only checks app ID, not name."""
        mock_steam_api_client.get_owned_games.return_value = [
            {"appid": 221100, "name": "dayz"},  # lowercase name
            {"appid": 221100, "name": ""},  # empty name
            {"appid": 221100, "name": None},  # null name
        ]

        result = await ownership_verifier.verify_dayz_ownership("76561198000000000")

        assert result is OwnershipStatus.OWNED  # Name is ignored
        mock_steam_api_client.get_owned_games.assert_called_once_with(
            "76561198000000000"
        )

    @pytest.mark.asyncio
    async def test_verify_dayz_ownership_no_api_key_is_unverifiable(
        self,
        ownership_verifier: SteamOwnershipVerifier,
        mock_steam_api_client: MagicMock,
    ) -> None:
        """A missing API key surfaces as UNVERIFIABLE, never as owned.

        The Steam user client swallows transport errors and returns an empty
        list, so the verifier must not treat that as a successful ownership
        check.
        """
        mock_steam_api_client.get_owned_games.return_value = []

        result = await ownership_verifier.verify_dayz_ownership("76561198000000000")

        assert result is OwnershipStatus.UNVERIFIABLE

    @pytest.mark.asyncio
    async def test_verify_dayz_ownership_client_error_is_unverifiable(
        self,
        ownership_verifier: SteamOwnershipVerifier,
        mock_steam_api_client: MagicMock,
    ) -> None:
        """OSError and value errors do not block the launch."""
        for exc in (OSError("network"), ValueError("bad json")):
            mock_steam_api_client.get_owned_games.side_effect = exc
            result = await ownership_verifier.verify_dayz_ownership("76561198000000000")
            assert result is OwnershipStatus.UNVERIFIABLE

    @pytest.mark.asyncio
    async def test_verify_dayz_ownership_status_enum_values(
        self,
        ownership_verifier: SteamOwnershipVerifier,
        mock_steam_api_client: MagicMock,
    ) -> None:
        """The three statuses are distinct string values for logging."""
        assert set(OwnershipStatus) == {
            OwnershipStatus.OWNED,
            OwnershipStatus.NOT_OWNED,
            OwnershipStatus.UNVERIFIABLE,
        }
        assert str(OwnershipStatus.OWNED) == "owned"
        assert str(OwnershipStatus.NOT_OWNED) == "not_owned"
        assert str(OwnershipStatus.UNVERIFIABLE) == "unverifiable"
