"""Steam library path resolution helpers.

Extracted from :class:`SteamIntegrationService` to separate the pure path/location
logic (Steam install directory, library folders, workshop base, DayZ game path)
from the Steam client lifecycle concerns (launch, environment, running-state).
"""

import asyncio
from functools import partial
from pathlib import Path

import aiofiles

from core.interfaces.infrastructure_interfaces import (
    IPathAutoDetector,
    IPreferencesController,
)
from core.services.path_auto_detector import _is_path_accessible, _validate_parsed_path
from core.utils.game_app_id import get_game_app_id
from core.utils.safe_logging import get_safe_logger

__all__ = ["SteamPathResolver"]

logger = get_safe_logger(__name__)


class SteamPathResolver:
    """Locate Steam installation, library, workshop and DayZ game paths.

    Holds the per-path logging-dedup state previously owned by
    ``SteamIntegrationService``.
    """

    def __init__(
        self,
        preferences_controller: IPreferencesController,
        path_auto_detector: IPathAutoDetector,
    ) -> None:
        """Initialize the resolver with path preferences and auto-detector.

        Args:
            preferences_controller: Controller for user preferences.
            path_auto_detector: Service for auto-detecting paths.
        """
        self._preferences_controller = preferences_controller
        self._path_auto_detector = path_auto_detector
        self._logged_configured_steam_path: bool = False
        self._logged_steamapps_path: str | None = None
        self._logged_libraries: str | None = None
        self._logged_workshop_path: str | None = None

    @property
    def app_id(self) -> str:
        """Effective Steam Game AppID used to locate workshop content.

        Resolved lazily from preferences so that toggling the experimental
        "Enable custom Game AppID" option takes effect without restarting the
        application. Defaults to DayZ (221100) when the option is disabled/unset.
        """
        return get_game_app_id(self._preferences_controller)

    async def find_steam_path(self) -> Path | None:
        """Attempt to find the Steam installation directory."""
        configured_path = self._preferences_controller.get("steam_path")
        if configured_path and await asyncio.to_thread(Path(configured_path).is_dir):
            if not self._logged_configured_steam_path:
                logger.debug(f"Using configured Steam path: {configured_path}")
                self._logged_configured_steam_path = True
            return Path(configured_path)

        return await asyncio.to_thread(self._path_auto_detector.find_steam_path)

    async def get_steam_library_paths(self) -> list[Path]:
        """Parse `libraryfolders.vdf` to find all Steam library paths.

        A "library path" is the root folder containing a `steamapps` directory.
        """
        paths: list[Path] = []
        found_libraries = []
        vdf_path: Path | None = None

        # Prioritize configured steamapps_path if available
        configured_steamapps_path = self._preferences_controller.get("steamapps_path")
        if configured_steamapps_path and await asyncio.to_thread(
            Path(configured_steamapps_path).is_dir
        ):
            # Fix 1.3: Validate permissions
            if not await asyncio.to_thread(
                _is_path_accessible, Path(configured_steamapps_path)
            ):
                logger.warning(
                    f"Configured steamapps path is not accessible: {configured_steamapps_path}"
                )
            else:
                # Log only if path changed
                if self._logged_steamapps_path != configured_steamapps_path:
                    logger.info(
                        f"Using configured steamapps path: {configured_steamapps_path}"
                    )
                    self._logged_steamapps_path = configured_steamapps_path
                configured_library_path = Path(configured_steamapps_path).parent
                paths.append(configured_library_path)
                found_libraries.append(
                    f"configured: {configured_library_path.resolve()}"
                )
                # If steamapps_path is explicitly set, assume libraryfolders.vdf is within this steamapps
                vdf_path = Path(configured_steamapps_path) / "libraryfolders.vdf"
        else:
            steam_path = await self.find_steam_path()
            if not steam_path:
                logger.error("Could not determine Steam installation path.")
                return []

            # Fix 1.3: Validate permissions on Steam path
            if not await asyncio.to_thread(_is_path_accessible, steam_path):
                logger.error(f"Steam path is not accessible: {steam_path}")
                return []

            # The main Steam installation is always a library path
            paths.append(steam_path)
            found_libraries.append(f"default: {steam_path.resolve()}")
            vdf_path = steam_path / "steamapps" / "libraryfolders.vdf"

        if vdf_path is None or not await asyncio.to_thread(vdf_path.exists):
            if vdf_path is None:
                logger.warning(
                    "Could not determine libraryfolders.vdf path. "
                    "Only the default library will be used."
                )
            else:
                logger.warning(
                    f"Could not find {vdf_path}. "
                    "Only the default library will be used."
                )
        else:
            # Fix 1.3: Validate VDF file accessibility
            if not _is_path_accessible(vdf_path):
                logger.warning(f"VDF file is not accessible: {vdf_path}")
            try:
                async with aiofiles.open(vdf_path, encoding="utf-8") as f:
                    content = await f.read()

                # Parse VDF properly instead of using regex
                import io

                from core.utils.vdf_parser import load

                vdf_data = load(io.StringIO(content))

                # Navigate to libraryfolders section
                folders_root = vdf_data.get("libraryfolders", vdf_data)

                # Dedup on resolved paths: entries in ``paths`` may be
                # unresolved while VDF paths are already resolved.
                known_paths = {p.resolve() for p in paths}

                for folder_key in folders_root:
                    if isinstance(folders_root, dict) and folder_key in folders_root:
                        folder_data = folders_root[folder_key]
                        if isinstance(folder_data, dict) and "path" in folder_data:
                            path_str = folder_data["path"]
                            path = _validate_parsed_path(path_str)
                            if (
                                path
                                and path not in known_paths
                                and await asyncio.to_thread(_is_path_accessible, path)
                            ):
                                paths.append(path)
                                known_paths.add(path)
                                found_libraries.append(f"additional: {path.resolve()}")

            except PermissionError as e:
                logger.error(f"Permission denied accessing {vdf_path}: {e}")
                # Critical error - cannot recover from this
                raise
            except (OSError, ValueError) as e:
                logger.warning(f"VDF file corrupted or malformed {vdf_path}: {e}")
                # Non-critical - continue with default library only
            except TypeError as e:
                logger.error(
                    f"VDF parsing failed due to unexpected data structure in {vdf_path}: {e}"
                )
                # Critical - indicates VDF format issue
                raise

        # Log all found libraries in a single message (only if changed)
        if found_libraries:
            libraries_key = ",".join(sorted(found_libraries))
            if self._logged_libraries != libraries_key:
                logger.info(
                    f"Found Steam libraries ({len(found_libraries)}): "
                    f"{', '.join(found_libraries)}"
                )
                self._logged_libraries = libraries_key

        # Return resolved, unique paths - Fix 1.5: Ensure all paths are resolved
        resolved_paths = [p.resolve() for p in paths]
        return list(dict.fromkeys(resolved_paths))

    async def find_workshop_base_path(
        self, steam_library_paths: list[Path]
    ) -> Path | None:
        """Find the correct workshop base path containing the DayZ mods.

        Validates path permissions before use (Fix 1.3) and validates paths
        just before use (Fix 1.6).
        """
        for library_path in steam_library_paths:
            # Fix 1.6: Validate path before use
            if not _is_path_accessible(library_path):
                logger.warning(f"Library path not accessible: {library_path}")
                continue

            workshop_path = library_path / "steamapps" / "workshop"
            dayz_mods_path = workshop_path / "content" / self.app_id
            # Convert synchronous checks to async
            path_exists = await asyncio.to_thread(dayz_mods_path.exists)
            path_accessible = await asyncio.to_thread(
                _is_path_accessible, dayz_mods_path
            )
            if path_exists and path_accessible:
                # Log only if path changed
                workshop_str = str(workshop_path)
                if self._logged_workshop_path != workshop_str:
                    logger.info(f"Found DayZ workshop content at: {workshop_path}")
                    self._logged_workshop_path = workshop_str
                return workshop_path
        return None

    async def find_dayz_game_path(self, steam_library_paths: list[Path]) -> Path | None:
        """Search for the DayZ game installation directory within library paths.

        Falls back to auto-detection if not found. Validates path permissions
        before use (Fixes 1.3, 1.6) and performs a case-insensitive search
        (Fix 1.7).
        """
        configured_path = self._preferences_controller.get("game_path")
        if configured_path and await asyncio.to_thread(Path(configured_path).is_dir):
            # Fix 1.3: Validate configured path permissions
            if not await asyncio.to_thread(_is_path_accessible, Path(configured_path)):
                logger.warning(
                    f"Configured game path is not accessible: {configured_path}"
                )
            else:
                logger.info(f"Using configured DayZ game path: {configured_path}")
                return Path(configured_path)

        for library_path in steam_library_paths:
            # Fix 1.6: Validate path before use
            if not await asyncio.to_thread(_is_path_accessible, library_path):
                logger.warning(f"Library path not accessible: {library_path}")
                continue

            # Fix 1.7: Case-insensitive search
            common_path = library_path / "steamapps" / "common"
            if await asyncio.to_thread(common_path.exists) and await asyncio.to_thread(
                common_path.is_dir
            ):
                # Try exact match first
                dayz_path = common_path / "DayZ"
                if await asyncio.to_thread(
                    dayz_path.exists
                ) and await asyncio.to_thread(_is_path_accessible, dayz_path):
                    logger.info(f"Found DayZ game path at: {dayz_path}")
                    return dayz_path

                # Try case-insensitive search
                items: list[Path] = await asyncio.to_thread(
                    partial(list, common_path.iterdir())
                )
                for item in items:
                    if (
                        await asyncio.to_thread(item.is_dir)
                        and item.name.lower() == "dayz"
                    ) and await asyncio.to_thread(_is_path_accessible, item):
                        logger.info(
                            f"Found DayZ game path at (case-insensitive): {item}"
                        )
                        return item

        logger.warning(
            "Could not find DayZ installation path in Steam libraries. "
            "Trying auto-detection."
        )
        return await asyncio.to_thread(
            self._path_auto_detector.find_dayz_path,
            steam_library_paths[0] if steam_library_paths else None,
        )
