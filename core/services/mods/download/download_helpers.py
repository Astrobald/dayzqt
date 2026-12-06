"""Helper classes for mod downloading.

This module provides small, focused helper classes used by the download
subsystem. They are intentionally lightweight and single-responsibility.

Classes:
    ModExistenceChecker: Check if a mod exists on disk
    SteamDownloadTrigger: Trigger Steam Workshop downloads via external URL
    SteamWorkshopUrlBuilder: Build Steam Workshop download URLs
    SteamPathResolver: Resolve Steam library and mod paths

Note:
    These classes are re-exported from core.services.mods.workshop_mod_downloader

"""

import asyncio
from pathlib import Path

from core.config.default_config import DefaultConfig
from core.interfaces.download_interfaces import IWorkshopUrlBuilder
from core.interfaces.infrastructure_interfaces import IExternalLinkService
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class ModExistenceChecker:
    """Checks if a mod exists in Steam workshop content directories.

    Searches for the mod directory under steamapps/workshop/content/<app_id>/<mod_id>.
    """

    def __init__(self, app_id: int = int(DefaultConfig.GAME_APP_ID)):
        """Initialize existence checker.

        Args:
            app_id: Steam AppID (default from DefaultConfig.GAME_APP_ID)

        """
        self.app_id = app_id

    async def check_mod_exists(self, mod_id: str, library_paths: list[Path]) -> bool:
        """Check if the mod directory exists and contains files.

        The filesystem calls are offloaded to a worker thread so they do not
        block the event loop: ``path.exists()`` and ``path.iterdir()`` are
        synchronous, blocking calls.

        Args:
            mod_id: Workshop mod ID
            library_paths: List of Steam library paths

        Returns:
            True if the mod directory contains at least one file, False otherwise

        """
        path = await asyncio.to_thread(self._resolve_mod_path, mod_id, library_paths)
        if path is None:
            return False
        return await asyncio.to_thread(self._directory_has_content, path)

    async def resolve_existing_mod_path(
        self, mod_id: str, library_paths: list[Path]
    ) -> Path | None:
        """Resolve the content path of a mod already present on disk.

        Args:
            mod_id: Workshop mod ID
            library_paths: List of Steam library paths

        Returns:
            The mod directory path when it exists, None otherwise

        """
        return await asyncio.to_thread(self._resolve_mod_path, mod_id, library_paths)

    def _resolve_mod_path(self, mod_id: str, library_paths: list[Path]) -> Path | None:
        """Resolve the mod content path without checking existence.

        Args:
            mod_id: Workshop mod ID
            library_paths: List of Steam library paths

        Returns:
            Path if found in any library, None otherwise

        """
        # Guard against path traversal: mod_id must be a non-empty digit string.
        if not mod_id or not mod_id.isdigit():
            return None
        for lib in library_paths:
            path = (
                lib / "steamapps" / "workshop" / "content" / str(self.app_id) / mod_id
            )
            # Resolve and verify the path stays within the library
            try:
                resolved = path.resolve()
                base = (
                    lib / "steamapps" / "workshop" / "content" / str(self.app_id)
                ).resolve()
                if not resolved.is_relative_to(base):
                    return None
            except (OSError, ValueError):
                return None
            if path.exists():
                return path
        return None

    @staticmethod
    def _directory_has_content(path: Path) -> bool:
        """Tell whether a directory holds at least one regular file.

        Args:
            path: Directory to inspect.

        Returns:
            True when the directory contains at least one file.

        """
        try:
            return any(entry.is_file() for entry in path.rglob("*"))
        except OSError:
            return False


class SteamDownloadTrigger:
    """Triggers Steam Workshop downloads via steam:// URLs.

    Opens the system's default browser/Steam client to initiate download.
    """

    def __init__(
        self,
        external_links: IExternalLinkService,
        url_builder: IWorkshopUrlBuilder,
    ):
        """Initialize trigger.

        Args:
            external_links: Service for opening URLs
            url_builder: Service for building download URLs

        """
        self.external_links = external_links
        self.url_builder = url_builder

    def trigger_download(self, mod_id: str) -> None:
        """Trigger a download via Steam URL.

        Args:
            mod_id: Workshop mod ID

        """
        download_url = self.url_builder.build_download_url(mod_id)
        self.external_links.open_url(download_url)
        logger.info(f"Triggered download URL for mod {mod_id}")

    def build_launch_commands(self, mod_ids: list[str]) -> list[str]:
        """Build Steam CLI tokens queueing downloads at client launch.

        Args:
            mod_ids: Mod IDs to queue.

        Returns:
            ``+workshop_download_item <app_id> <mod_id>`` token triples.

        """
        commands: list[str] = []
        for mod_id in mod_ids:
            commands += [
                "+workshop_download_item",
                str(self.url_builder.app_id),
                mod_id,
            ]
        return commands


class SteamWorkshopUrlBuilder:
    """Builds Steam Workshop download URLs for DayZ (AppID 221100)."""

    def __init__(self, app_id: int = int(DefaultConfig.GAME_APP_ID)):
        """Initialize URL builder.

        Args:
            app_id: Steam AppID

        """
        self.app_id = app_id

    def build_download_url(self, mod_id: str) -> str:
        """Build steam:// URL for triggering a workshop mod download.

        Uses the Steam browser protocol ``steam://url/CommunityFilePage/``
        prefix with the ``+workshop_download_item`` suffix as a transport
        encoding: ``open_url`` parses it back into the app ID and mod ID
        and asks the Steam client to download the item directly.

        Args:
            mod_id: Workshop mod ID

        Returns:
            Steam protocol URL string

        """
        return f"steam://url/CommunityFilePage/{mod_id}+workshop_download_item {self.app_id} {mod_id}"


class SteamPathResolver:
    """Resolves Steam library paths and mod content directories.

    Uses ISteamIntegrationService to discover library locations.
    """

    def __init__(
        self,
        steam_integration: ISteamIntegrationService,
        app_id: int = int(DefaultConfig.GAME_APP_ID),
    ):
        """Initialize path resolver.

        Args:
            steam_integration: Service to query Steam installation
            app_id: Steam AppID for mod content

        """
        self.steam_integration = steam_integration
        self.app_id = app_id

    async def get_library_paths(self) -> list[Path]:
        """Get all configured Steam library paths.

        Returns:
            List of resolved Path objects

        """
        paths = await self.steam_integration.get_steam_library_paths()
        return [p.resolve() for p in paths or []]

    async def resolve_mod_path(
        self, mod_id: str, library_paths: list[Path]
    ) -> Path | None:
        """Resolve the full path to a downloaded mod.

        Checks all library paths in order. If not found, attempts to
        return the primary library path for potential creation.

        Args:
            mod_id: Workshop mod ID
            library_paths: Known library paths

        Returns:
            Path if found, or primary library path for creation, or None

        """
        # Guard against path traversal
        if not mod_id or not mod_id.isdigit():
            return None

        for lib in library_paths:
            path = (
                lib / "steamapps" / "workshop" / "content" / str(self.app_id) / mod_id
            )
            try:
                resolved = path.resolve()
                base = (
                    lib / "steamapps" / "workshop" / "content" / str(self.app_id)
                ).resolve()
                if not resolved.is_relative_to(base):
                    return None
            except (OSError, ValueError):
                return None
            if path.exists():
                return path

        # Not found in any library: try primary library for creation
        primary_lib = await self.steam_integration.find_steam_path()
        if primary_lib:
            return (
                primary_lib
                / "steamapps"
                / "workshop"
                / "content"
                / str(self.app_id)
                / mod_id
            )
        return None
