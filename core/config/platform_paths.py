"""Platform-specific path resolution for DayZQt.

This module provides XDG-compliant directory resolution on Linux and the
matching per-platform defaults on Windows and macOS, together with the
directory getters derived from them.

Classes:
    PlatformPaths: Resolves and creates application directories per platform.
"""

import os
import re
import sys
from functools import lru_cache
from pathlib import Path

from core.utils.exceptions import ConfigError
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

# Valid DAYZQT_APP_NAME: a single safe path component (alphanumerics,
# underscore, dash, dot; no leading dot, no "..").
_APP_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


def resolve_app_name(raw: str) -> str:
    """Validate DAYZQT_APP_NAME and fall back to 'dayzqt' when invalid."""
    if raw and _APP_NAME_RE.match(raw) and ".." not in raw:
        return raw
    if raw:
        logger.warning("Invalid DAYZQT_APP_NAME %r, falling back to 'dayzqt'", raw)
    return "dayzqt"


class PlatformPaths:
    """Resolve application directories for Linux, Windows, and macOS.

    All paths follow the XDG Base Directory Specification on Linux and the
    platform conventions on Windows (APPDATA/LOCALAPPDATA) and macOS
    (Library folders).

    Attributes:
        APP_NAME (str): Application identifier used in path construction.

    """

    # Application name (DAYZQT_APP_NAME env var, for testing/multi-instance).
    # The value is concatenated into XDG paths, so it must be a single safe
    # path component — validated by resolve_app_name at import time.
    APP_NAME = resolve_app_name(os.environ.get("DAYZQT_APP_NAME", ""))

    # XDG subdirectory names (constants to avoid magic strings)
    DATA_SUBDIR = "data"
    CONFIG_SUBDIR = "config"
    CACHE_SUBDIR = "cache"
    LOGS_SUBDIR = "logs"
    GEOLOCATION_SUBDIR = "geolocation"
    MODS_SUBDIR = "mods"
    STATE_SUBDIR = "state"
    RUNTIME_SUBDIR = "run"

    @classmethod
    def _get_xdg_dir(cls, env_var: str, linux_subdirs: list[str]) -> Path:
        """Get an XDG-compliant directory with security validations.

        Supports Linux (XDG), Windows (APPDATA/LOCALAPPDATA), and macOS (Library folders).

        Args:
            env_var: Environment variable name (e.g., "XDG_DATA_HOME").
            linux_subdirs: List of subdirectories to append to default path on Linux
                          (e.g., ["local", "share"]).

        Returns:
            Path to the XDG directory, created if it doesn't exist.

        Raises:
            ConfigError: If the environment variable points to an invalid path.

        """
        # Get environment variable or construct platform-specific default
        if os.environ.get(env_var):
            raw_path = os.environ[env_var]
            raw_path = os.path.expanduser(raw_path)
            base = Path(raw_path)

            if not base.is_absolute():
                raise ConfigError(
                    f"{env_var} must be an absolute path, got: {raw_path}",
                    details={"env_var": env_var, "path": raw_path},
                )
            # Check for path traversal attempts with proper resolution
            # Resolve the path and check if it tries to escape expected boundaries
            try:
                resolved = base.resolve()
                # For environment variables, we allow any absolute path that doesn't contain traversal
                # after resolution. The ".." check alone is insufficient as it can be bypassed.
                if ".." in str(base) or not resolved.is_absolute():
                    raise ConfigError(
                        f"{env_var} contains path traversal (..) or is not absolute: {raw_path}",
                        details={
                            "env_var": env_var,
                            "path": raw_path,
                            "resolved": str(resolved),
                        },
                    )
            except (OSError, ValueError) as e:
                raise ConfigError(
                    f"Invalid path in {env_var}: {e}",
                    details={"env_var": env_var, "path": raw_path, "error": str(e)},
                ) from e
        else:
            # Platform-specific defaults
            if sys.platform.startswith("win"):
                base = cls._get_windows_default(env_var)
            elif sys.platform.startswith("darwin"):
                base = cls._get_macos_default(env_var)
            else:
                # Linux/Unix: use XDG defaults
                base = Path.home()
                for subdir in linux_subdirs:
                    base = base / subdir

        # Ensure the directory exists
        try:
            base.mkdir(parents=True, exist_ok=True)
            logger.debug(f"Ensured XDG directory exists: {base}")
        except PermissionError as e:
            raise ConfigError(
                f"Permission denied creating directory: {base}",
                details={"env_var": env_var, "error": str(e)},
            ) from e
        except OSError as e:
            raise ConfigError(
                f"Failed to create directory {base}: {e}",
                details={"env_var": env_var, "error": str(e)},
            ) from e

        return base

    @classmethod
    def _get_windows_default(cls, env_var: str) -> Path:
        """Get Windows-specific default path for XDG-like variable.

        Args:
            env_var: The XDG environment variable name.

        Returns:
            Default Path for Windows.

        """
        if env_var in ("XDG_DATA_HOME", "XDG_CONFIG_HOME"):
            appdata = os.environ.get("APPDATA")
            if appdata:
                return Path(appdata)
            return Path.home() / "AppData" / "Roaming"
        elif env_var == "XDG_CACHE_HOME" or env_var == "XDG_STATE_HOME":
            localappdata = os.environ.get("LOCALAPPDATA")
            if localappdata:
                return Path(localappdata)
            return Path.home() / "AppData" / "Local"
        elif env_var == "XDG_RUNTIME_DIR":
            temp = os.environ.get("TEMP", "~")
            return Path(os.path.expanduser(temp))
        else:
            return Path.home()

    @classmethod
    def _get_macos_default(cls, env_var: str) -> Path:
        """Get macOS-specific default path for XDG-like variable.

        Args:
            env_var: The XDG environment variable name.

        Returns:
            Default Path for macOS.

        """
        if env_var in ("XDG_DATA_HOME", "XDG_CONFIG_HOME"):
            return Path.home() / "Library" / "Application Support"
        elif env_var == "XDG_CACHE_HOME":
            return Path.home() / "Library" / "Caches"
        elif env_var == "XDG_STATE_HOME":
            return Path.home() / "Library" / "Application Support"
        elif env_var == "XDG_RUNTIME_DIR":
            return Path("/tmp")
        else:
            return Path.home()

    @classmethod
    def ensure_dir(cls, path: Path) -> Path:
        """Create a directory tree if needed and return the path."""
        path.mkdir(parents=True, exist_ok=True)
        return path

    @classmethod
    @lru_cache(maxsize=1)
    def get_user_data_dir(cls) -> Path:
        """Get the XDG-compliant user data directory.

        Returns:
            Path to the user data directory (e.g., ~/.local/share/dayzqt).

        """
        return cls._get_xdg_dir("XDG_DATA_HOME", [".local", "share"]) / cls.APP_NAME

    @classmethod
    @lru_cache(maxsize=1)
    def get_user_config_dir(cls) -> Path:
        """Get the XDG-compliant user config directory.

        Returns:
            Path to the user config directory (e.g., ~/.config/dayzqt).

        """
        return cls._get_xdg_dir("XDG_CONFIG_HOME", [".config"]) / cls.APP_NAME

    @classmethod
    @lru_cache(maxsize=1)
    def get_user_cache_dir(cls) -> Path:
        """Get the XDG-compliant user cache directory.

        Returns:
            Path to the user cache directory (e.g., ~/.cache/dayzqt).

        """
        return cls._get_xdg_dir("XDG_CACHE_HOME", [".cache"]) / cls.APP_NAME

    @classmethod
    def get_user_log_dir(cls) -> Path:
        """Get the user log directory.

        Returns:
            Path to the user log directory (e.g., ~/.local/share/dayzqt/logs).

        """
        return cls.ensure_dir(cls.get_user_data_dir() / cls.LOGS_SUBDIR)

    @classmethod
    def get_geolocation_dir(cls) -> Path:
        """Get the geolocation data directory.

        Returns:
            Path to the geolocation directory (e.g., ~/.local/share/dayzqt/geolocation).

        """
        return cls.ensure_dir(cls.get_user_data_dir() / cls.GEOLOCATION_SUBDIR)

    @classmethod
    def get_config_path(cls) -> Path:
        """Get the path to the main configuration file.

        Returns:
            Path to config.json stored in the user config directory.

        """
        return cls.get_user_config_dir() / "config.json"

    @classmethod
    def get_favorites_path(cls) -> Path:
        """Get the path to the favorites file.

        Returns:
            Path to favorites.json stored in the user data directory.

        """
        return cls.get_user_data_dir() / "favorites.json"

    @classmethod
    @lru_cache(maxsize=1)
    def get_user_state_dir(cls) -> Path:
        """Get the XDG-compliant user state directory.

        Returns:
            Path to the state directory (e.g., ~/.local/state/dayzqt on Linux,
            ~/Library/Application Support on macOS, %LOCALAPPDATA% on Windows).

        """
        return cls._get_xdg_dir("XDG_STATE_HOME", [".local", "state"]) / cls.APP_NAME

    @classmethod
    @lru_cache(maxsize=1)
    def get_user_runtime_dir(cls) -> Path:
        r"""Get the XDG-compliant runtime directory.

        Returns:
            Path to the runtime directory (e.g., /run/user/1000/dayzqt on Linux,
            %TEMP%\dayzqt on Windows, /tmp/dayzqt on macOS).

        """
        xdg_runtime = os.environ.get("XDG_RUNTIME_DIR")
        if xdg_runtime:
            raw = os.path.expanduser(xdg_runtime)
            base = Path(raw)
            if not base.is_absolute() or ".." in raw:
                raise ConfigError(
                    "XDG_RUNTIME_DIR must be an absolute path without '..': " f"{raw}",
                    details={"env_var": "XDG_RUNTIME_DIR", "path": raw},
                )
            base = base / cls.APP_NAME
        else:
            # Fallback to platform-specific temp
            if sys.platform.startswith("win"):
                temp = os.environ.get("TEMP", "~")
                base = Path(os.path.expanduser(temp)) / cls.APP_NAME
            elif sys.platform.startswith("darwin"):
                base = Path("/tmp") / cls.APP_NAME
            else:
                # Linux: use /run/user/$(id -u) if available, else /tmp
                uid = os.getuid() if hasattr(os, "getuid") else 1000
                run_dir = Path(f"/run/user/{uid}")
                if run_dir.exists():
                    base = run_dir / cls.APP_NAME
                else:
                    base = Path("/tmp") / cls.APP_NAME
        # Ensure directory exists
        if not base.exists():
            base.mkdir(parents=True, exist_ok=True)
        return base

    @classmethod
    def get_mods_dir(cls) -> Path:
        """Get the directory for storing downloaded mods.

        Returns:
            Path to the mods directory (e.g., ~/.local/share/dayzqt/mods).

        """
        return cls.ensure_dir(cls.get_user_data_dir() / cls.MODS_SUBDIR)

    @classmethod
    def get_tags_path(cls) -> Path:
        """Get the path to the tags file.

        Returns:
            Path to tags.json stored in the state directory.

        """
        return cls.get_user_state_dir() / "tags.json"

    @classmethod
    def get_fallback_favorites_path(cls) -> Path:
        """Get the path to the fallback favorites file.

        Returns:
            Path to fallback_favorites.json stored in the state directory.

        """
        return cls.get_user_state_dir() / "fallback_favorites.json"

    @classmethod
    def get_recent_visits_path(cls) -> Path:
        """Get the path to the recent-visits file.

        Returns:
            Path to recent_visits.json stored in the state directory.

        """
        return cls.get_user_state_dir() / "recent_visits.json"

    @classmethod
    def get_workshop_versions_path(cls) -> Path:
        """Get the path to the workshop versions cache file.

        Returns:
            Path to workshop_versions.txt stored in the state directory.

        """
        return cls.get_user_state_dir() / "workshop_versions.txt"

    @classmethod
    def get_database_path(cls) -> Path:
        """Get the path to the unified SQLite cache database.

        Returns:
            Path to the cache database file (e.g., ~/.cache/dayzqt/cache.db).

        """
        return cls.get_user_cache_dir() / "cache.db"

    @classmethod
    def get_log_file_path(cls) -> Path:
        """Get the path to the main application log file.

        Returns:
            Path to the log file (e.g., ~/.local/share/dayzqt/logs/dayzqt.log).

        """
        return cls.get_user_log_dir() / "dayzqt.log"

    @classmethod
    def get_steamapps_dir(cls) -> Path:
        r"""Get the default SteamApps directory path.

        Returns:
            Path to the SteamApps directory (e.g., ~/.local/share/Steam/steamapps on Linux,
            %APPDATA%\Steam\steamapps on Windows, ~/Library/Application Support/Steam/steamapps on macOS).

        """
        from core.config.default_config import DefaultConfig

        return Path(DefaultConfig.get_default_steamapps_path())
