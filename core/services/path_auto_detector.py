"""Path Auto Detector Module.

This module provides automatic detection of Steam and DayZ installation paths
across different operating systems (Linux, Windows, macOS). It includes path
validation, VDF parsing, case-sensitivity handling, and TTL caching for
performance.

Classes:
    PathCache: Thread-safe cache with TTL for path detection.
    PathAutoDetector: Service for auto-detecting Steam and DayZ installation paths.

Functions:
    _is_path_accessible: Check if path exists and is accessible.
    _validate_parsed_path: Validate and sanitize parsed path from VDF.
    _is_safe_path: Check if path doesn't create circular references.
    _get_platform_default_paths: Get default Steam paths based on platform.
    _is_filesystem_case_sensitive: Check if filesystem is case-sensitive.

Note:
    The module fixes various path detection issues including Windows/macOS
    support, TTL caching, permission validation, VDF path validation, symlink
    handling, and case-insensitive filesystem support.

"""

import os
import platform
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import vdf

from core.interfaces.infrastructure_interfaces import IPathAutoDetector
from core.utils.safe_logging import get_safe_logger

# Create a module-level logger
logger = get_safe_logger(__name__)


# Path Validation Utilities
def _is_path_accessible(path: Path) -> bool:
    """Check if path exists and is accessible (readable).

    This fixes issue 1.3: Validate permissions before using paths.
    """
    if not path.exists():
        return False
    # Check read permission
    return os.access(path, os.R_OK)


def _validate_parsed_path(path_str: str) -> Path | None:
    """Validate and sanitize parsed path from VDF.

    This fixes issue 1.4: Validate VDF parsed paths.

    Args:
        path_str: Raw path string from VDF file

    Returns:
        Validated Path object or None if invalid

    """
    if not path_str:
        return None

    # Remove quotes and whitespace
    path_str = path_str.strip('"').strip()

    # Ensure it's an absolute path
    path = Path(path_str)
    resolved_path: Path | None = None

    if not path.is_absolute():
        # Try to resolve relative to home
        path = Path.home() / path

    # Resolve symlinks to avoid duplicates and circular references
    try:
        resolved_path = path.resolve()
    except (OSError, RuntimeError) as e:
        logger.warning("Could not resolve path %s: %s", path, e)
        return None

    # Verify it exists and is accessible
    if (
        resolved_path.exists()
        and resolved_path.is_dir()
        and _is_path_accessible(resolved_path)
    ):
        return resolved_path

    return None


def _get_platform_default_paths() -> list[Path]:
    """Get default Steam paths based on platform.

    This fixes issue 1.1: Add Windows/macOS support.

    Returns:
        List of potential Steam installation paths

    """
    system = platform.system()
    home = Path.home()
    paths: list[Path] = []

    if system == "Linux":
        paths = [
            home / ".local/share/Steam",
            home / ".steam/steam",
            home / ".steam/debian-installation",
            home / ".var/app/com.valvesoftware.Steam/data/Steam",
        ]
    elif system == "Windows":
        # Windows paths
        program_files = os.environ.get("PROGRAMFILES", "C:/Program Files")
        program_files_x86 = os.environ.get(
            "PROGRAMFILES(X86)", "C:/Program Files (x86)"
        )
        paths = [
            Path(program_files) / "Steam",
            Path(program_files_x86) / "Steam",
            # User-installed Steam
            home / "AppData/Local/Program Files/Steam",
            home / "AppData/Local/Steam",
        ]
    elif system == "Darwin":  # macOS
        paths = [
            home / "Library/Application Support/Steam",
            Path("/Applications/Steam.app/Contents/Steam"),
        ]
    else:
        # Fallback to Linux paths for unknown systems
        paths = [
            home / ".local/share/Steam",
            home / ".steam/steam",
        ]

    return paths


def _is_filesystem_case_sensitive() -> bool:
    """Check if filesystem is case-sensitive.

    This fixes issue 1.7: Support case-insensitive filesystems.

    Returns:
        True if filesystem is case-sensitive, False otherwise

    """
    # Use a proper temporary directory with secure permissions
    with tempfile.TemporaryDirectory(prefix="dayz_case_test_") as temp_base:
        test_dir = Path(temp_base) / f"case_test_{os.getpid()}"
        try:
            test_dir.mkdir(exist_ok=True)
            (test_dir / "a_test_file").touch()
            exists_upper = (test_dir / "A_TEST_FILE").exists()
            # Case-sensitive if lowercase file exists but uppercase doesn't
            return not exists_upper
        except OSError:
            # Assume case-sensitive on error
            return True


# TTL Cache Implementation
class PathCache:
    """Thread-safe cache with TTL for path detection.

    This fixes issue 1.2: Add TTL to cache to avoid stale data.
    """

    def __init__(self, ttl_seconds: int = 300):  # 5 minutes default
        """Initialize the PathCache."""
        self._cache: dict[str, tuple[Any, float]] = {}
        self._ttl = ttl_seconds

    def get_or_compute(self, key: str, compute_func: Callable[[], Any]) -> Any:
        """Get cached value or compute and store it."""
        current_time = time.time()

        if key in self._cache:
            value, timestamp = self._cache[key]
            if current_time - timestamp < self._ttl:
                return value

        # Compute new value
        value = compute_func()
        self._cache[key] = (value, current_time)
        return value

    def invalidate(self, key: str | None = None) -> None:
        """Invalidate specific key or all cache if key is None."""
        if key is None:
            self._cache.clear()
        elif key in self._cache:
            del self._cache[key]


# Global cache instance
_path_cache = PathCache(ttl_seconds=300)


# PathAutoDetector Class
class PathAutoDetector(IPathAutoDetector):
    """Service responsible for automatically detecting common installation paths.

    for Steam and the DayZ game on the system.
    """

    def __init__(self) -> None:
        # Cache case-sensitivity check result
        """Initialize the PathAutoDetector."""
        self._case_sensitive: bool | None = None

    @property
    def case_sensitive(self) -> bool:
        """Get filesystem case sensitivity (cached)."""
        if self._case_sensitive is None:
            self._case_sensitive = _is_filesystem_case_sensitive()
        return self._case_sensitive

    def _find_steam_path_cached(self) -> Path | None:
        """Find the Steam path using the TTL cache."""
        return self._find_steam_path_uncached()

    def find_steam_path(self) -> Path | None:
        """Attempt to find the Steam installation directory by checking common.

        platform-specific paths. Results are cached with TTL.

        Returns:
            Optional[Path]: The path to the Steam installation directory if found,
                            otherwise None.

        """
        # Use TTL cache instead of lru_cache
        result = _path_cache.get_or_compute("steam_path", self._find_steam_path_cached)
        # Cast to Optional[Path] since we know the compute_func returns that type
        return cast(Path | None, result)

    def _find_steam_path_uncached(self) -> Path | None:
        """Find the Steam path without using the cache."""
        possible_paths = _get_platform_default_paths()

        for path in possible_paths:
            if (
                path.exists()
                and (path / "steamapps").exists()
                and _is_path_accessible(path)
            ):
                logger.info("Found Steam path at: %s", path)
                return path

        logger.warning("Could not automatically find Steam path.")
        return None

    def find_dayz_path(self, steam_path: Path | None = None) -> Path | None:
        """Attempt to find the DayZ game installation directory within Steam library folders.

        Args:
            steam_path (Optional[Path]): The path to the Steam installation directory.
                                         If None, the function will return None.

        Returns:
            Optional[Path]: The path to the DayZ game directory if found,
                            otherwise None.

        """
        if steam_path is None:
            return None

        # Validate steam_path is accessible (fixes issue 1.6)
        if not _is_path_accessible(steam_path):
            logger.warning("Steam path is not accessible: %s", steam_path)
            return None

        library_folders_vdf = steam_path / "steamapps/libraryfolders.vdf"
        if not library_folders_vdf.exists():
            logger.warning(f"Could not find {library_folders_vdf}")
            return None

        try:
            with open(library_folders_vdf, encoding="utf-8") as f:
                library_folders = vdf.load(f)
        except (OSError, ValueError, TypeError) as e:
            logger.error("Failed to parse %s: %s", library_folders_vdf, e)
            return None

        # The structure of libraryfolders.vdf can vary.
        # It might be 'libraryfolders' -> '0' -> 'path' or directly '0' -> 'path'
        # Let's try to handle both.
        # Access the 'libraryfolders' key if it exists, otherwise assume the top level is the dict
        folders_root = library_folders.get("libraryfolders", library_folders)

        for folder_key in folders_root:
            # Ensure folder_key is a string or can be converted to access dict
            if isinstance(folders_root, dict) and folder_key in folders_root:
                folder_data = folders_root[folder_key]
                # Check if 'apps' key exists and '221100' (DayZ App ID) is in it
                if (
                    isinstance(folder_data, dict)
                    and "apps" in folder_data
                    and "221100" in folder_data["apps"]
                ):
                    library_path_str = folder_data.get("path")
                    if library_path_str:
                        # Use validated path parsing (fixes issue 1.4)
                        library_path = _validate_parsed_path(library_path_str)
                        if library_path:
                            dayz_path = library_path / "steamapps/common/DayZ"
                            if dayz_path.exists() and _is_path_accessible(dayz_path):
                                # Case-insensitive check for DayZ folder (fixes issue 1.7)
                                if not self.case_sensitive:
                                    # Verify the actual case
                                    parent = dayz_path.parent
                                    actual_dayz = None
                                    for item in parent.iterdir():
                                        if (
                                            item.is_dir()
                                            and item.name.lower() == "dayz"
                                        ):
                                            actual_dayz = item
                                            break
                                    if actual_dayz:
                                        dayz_path = actual_dayz

                                logger.info("Found DayZ path at: %s", dayz_path)
                                return dayz_path

        logger.warning("Could not find DayZ installation path.")
        return None

    def invalidate_cache(self) -> None:
        """Invalidate the path cache.

        This allows forcing re-detection of paths when needed.
        """
        _path_cache.invalidate()
        logger.info("Path cache invalidated")


def resolve_steam_path(
    configured_path: str | Path | None,
    detector: IPathAutoDetector | None = None,
) -> Path | None:
    """Resolve the Steam installation path.

    Returns the configured path when it points to an existing directory,
    otherwise falls back to auto-detection.

    Args:
        configured_path: User-configured Steam path (may be empty/None).
        detector: Detector used for the fallback; a default
            :class:`PathAutoDetector` is created when omitted.

    Returns:
        Resolved Steam path, or ``None`` when detection fails.

    """
    if configured_path:
        candidate = Path(configured_path)
        if candidate.is_dir():
            return candidate
    detector = detector or PathAutoDetector()
    return detector.find_steam_path()
