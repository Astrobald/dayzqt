"""ACF Constants Module.

This module provides constants for ACF file structure keys and paths,
centralizing the definition of ACF key names to avoid hardcoded strings
and prevent structural validation errors.

Constants:
    ACF_APP_WORKSHOP: Key for the AppWorkshop section in ACF files.
    ACF_WORKSHOP_ITEMS: Key for the WorkshopItemsInstalled section.
    ACF_DEFAULT_APP_ID: Default DayZ App ID.
"""

ACF_APP_WORKSHOP: str = "AppWorkshop"
"""Key for the AppWorkshop section in ACF files."""

ACF_WORKSHOP_ITEMS: str = "WorkshopItemsInstalled"
"""Key for the WorkshopItemsInstalled section in ACF files."""

ACF_DEFAULT_APP_ID: str = "221100"
"""Default DayZ App ID (DayZ's Steam AppID)."""
