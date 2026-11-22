"""Steam Ownership Verifier Module.

This module provides a service for verifying game ownership via the Steam
API. It checks if a user owns specific games, particularly DayZ.

Classes:
    SteamOwnershipVerifier: Service for verifying game ownership via Steam API.

"""

import logging

from core.interfaces.steam_interfaces import (
    ISteamOwnershipVerifier,
    ISteamUserAPIClient,
)
from core.types.ownership_status import OwnershipStatus

__all__ = ["OwnershipStatus", "SteamOwnershipVerifier"]


class SteamOwnershipVerifier(ISteamOwnershipVerifier):
    """Service for verifying game ownership via Steam API.

    Checks if a user owns specific games by querying the Steam Web API.
    Used primarily to verify DayZ ownership before allowing certain operations.

    Attributes:
        steam_user_api_client: Client for querying Steam owned-games.

    """

    def __init__(
        self,
        steam_user_api_client: ISteamUserAPIClient,
        app_id: int,
    ):
        """Initialize the SteamOwnershipVerifier.

        Args:
            steam_user_api_client: Client for querying Steam owned-games.
            app_id: Steam AppID used for the ownership check.

        """
        self.steam_user_api_client = steam_user_api_client
        self._app_id: int = app_id

    async def verify_dayz_ownership(self, steam_id: str) -> OwnershipStatus:
        """Verify if a user owns DayZ.

        Args:
            steam_id (str): The Steam ID of the user.

        Returns:
            OwnershipStatus: OWNED, NOT_OWNED, or UNVERIFIABLE when the API
            cannot answer (no key, transport error, or empty response).

        """
        try:
            owned_games = await self.steam_user_api_client.get_owned_games(steam_id)

            if not owned_games:
                # An empty list hides two different situations: the account
                # owns no game, or the API could not answer. They are not
                # distinguished here on purpose, so callers must treat this
                # as UNVERIFIABLE instead of NOT_OWNED.
                logging.warning(
                    "Owned games list empty for Steam ID %s; "
                    "ownership cannot be verified",
                    steam_id,
                )
                return OwnershipStatus.UNVERIFIABLE

            for game in owned_games:
                if game.get("appid") == self._app_id:
                    logging.info("Game ownership verified for Steam ID %s", steam_id)
                    return OwnershipStatus.OWNED

            logging.info("Game ownership NOT found for Steam ID %s", steam_id)
            return OwnershipStatus.NOT_OWNED

        except (OSError, RuntimeError, ValueError) as e:
            logging.error(
                "Failed to verify DayZ ownership for Steam ID %s: %s",
                steam_id,
                e,
            )
            return OwnershipStatus.UNVERIFIABLE
