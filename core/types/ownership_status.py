"""Ownership check result shared by the steam interfaces and services.

``OwnershipStatus`` is part of the ``ISteamOwnershipVerifier`` contract,
so it lives in ``core.types`` next to the other shared data types rather
than inside the service implementation.
"""

import enum

__all__ = ["OwnershipStatus"]


class OwnershipStatus(enum.StrEnum):
    """Result of a DayZ ownership check.

    Values:
        OWNED: The Steam account owns the game.
        NOT_OWNED: The Steam account does not own the game.
        UNVERIFIABLE: Ownership could not be determined (no API key, API
            error, empty response).

    """

    OWNED = "owned"
    NOT_OWNED = "not_owned"
    UNVERIFIABLE = "unverifiable"
