"""Local Mod Services Module.

This module provides services for parsing and managing local mod files,
including extracting mod names from meta.cpp files.

Classes:
    LocalModParserService: Service for parsing local mod files to extract information.

Interfaces:
    ILocalModParserService: Abstract interface for parsing local mod files.

Note:
    These services interact with Steam Workshop directory structure.

"""

import re

from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.utils.safe_logging import get_safe_logger

# Create a module-level logger
logger = get_safe_logger(__name__)


class ILocalModParserService:
    """Interface for parsing local mod files.

    Defines the contract for services that extract information from
    local mod files such as meta.cpp.
    """

    async def get_local_mod_name(self, mod_id: str) -> str:
        """Get mod name from local files."""
        raise NotImplementedError


class LocalModParserService(ILocalModParserService):
    """Service for parsing local mod files to extract information.

    Extracts mod names from local meta.cpp files in the Steam Workshop
    directory. Falls back to "Mod {mod_id}" if the name cannot be found.

    Attributes:
        steam_integration: ISteamIntegrationService for finding Steam path.

    """

    def __init__(
        self,
        steam_integration: ISteamIntegrationService,
        app_id: str,
    ):
        """Initialize the LocalModParserService.

        Args:
            steam_integration: ISteamIntegrationService for finding Steam path.
            app_id: Steam App ID whose Workshop content is inspected.

        """
        self.steam_integration = steam_integration
        self._app_id = app_id

    async def get_local_mod_name(self, mod_id: str) -> str:
        """Get the mod name from local files (meta.cpp) if available.

        Falls back to "Mod {mod_id}" if not found.
        """
        # Guard against path traversal: mod_id must be a plain numeric value.
        if not mod_id or not mod_id.isdigit():
            return f"Mod {mod_id}"
        try:
            steam_path = await self.steam_integration.find_steam_path()
            if not steam_path:
                return f"Mod {mod_id}"

            meta_file = (
                steam_path
                / "steamapps"
                / "workshop"
                / "content"
                / self._app_id
                / mod_id
                / "meta.cpp"
            )

            if meta_file.exists():
                with open(meta_file, encoding="utf-8", errors="ignore") as f:
                    content = f.read()

                # Try to extract name from meta.cpp
                name_match = re.search(r'name\s*=\s*"([^"]*)"', content, re.IGNORECASE)
                if name_match:
                    return name_match.group(1).strip()

        except (OSError, ValueError, TypeError) as e:
            logger.debug(f"Could not read local mod name for {mod_id}: {e}")

        return f"Mod {mod_id}"
