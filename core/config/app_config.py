"""Application-wide configuration and path management.

This module provides centralized configuration and path management for DayZQt,
ensuring consistency across all registries and services. All paths are XDG-compliant
for proper integration with Linux desktop environments.

Classes:
    TimeoutConfig: Centralized timeout configuration for all services.
    AppConfig: Application configuration and XDG-compliant path management.
"""

import json
import os
import re
import sys
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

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


class SecurityConfig:
    """Security limits and validation configuration.

    Provides security-related limits for file sizes, rate limiting,
    and input validation to prevent abuse and ensure system stability.
    """

    # Maximum mod size (10GB)
    MAX_MOD_SIZE_BYTES: int = 10 * 1024 * 1024 * 1024  # 10 GB

    # Maximum filename length
    MAX_FILENAME_LENGTH: int = 255

    # Rate limiting defaults (requests per minute)
    DEFAULT_RATE_LIMIT_PER_MINUTE: int = 60
    RATE_LIMIT_BURST: int = 10

    # Maximum config file size (1MB)
    MAX_CONFIG_FILE_SIZE: int = 1024 * 1024  # 1 MB

    # Valid theme name pattern
    VALID_THEME_NAME_PATTERN: str = r"^[a-zA-Z0-9_-]+$"

    @classmethod
    def validate_mod_size(cls, size_bytes: int) -> bool:
        """Validate that mod size is within safe limits."""
        return 0 < size_bytes <= cls.MAX_MOD_SIZE_BYTES

    @classmethod
    def validate_filename(cls, filename: str) -> bool:
        """Validate filename for dangerous characters."""
        if not filename or len(filename) > cls.MAX_FILENAME_LENGTH:
            return False
        dangerous = ["..", "/", "\\", "\0", "~", "$"]
        return not any(d in filename for d in dangerous)


def sanitize_path_for_error(path: Path) -> str:
    """Sanitize a path for error messages by replacing user home with ~."""
    try:
        home = Path.home().resolve()
        path_str = str(path.resolve())
        home_str = str(home)
        if path_str.startswith(home_str):
            return path_str.replace(home_str, "~", 1)
        return path_str
    except (OSError, ValueError):
        return str(path)


class TimeoutConfig:
    """Centralized timeout configuration for all services.

    Provides timeout values for downloads, API calls, and service operations.
    All timeouts are in seconds unless otherwise specified.

    Attributes:
        MOD_DOWNLOAD_BASE_TIMEOUT (int): Base download timeout per mod or per GB (300s = 5 minutes).
        MOD_DOWNLOAD_MINIMUM (int): Minimum download timeout (300s = 5 minutes).
        MOD_DOWNLOAD_MAXIMUM (int): Maximum download timeout (14400s = 4 hours).
        TIMEOUT_RESET_THRESHOLD (float): Progress threshold to reset timeout (0.1 = 10%).
        DEFAULT_SERVICE_TIMEOUT (int): Default timeout for general operations (900s = 15 minutes).
        A2S_QUERY_TIMEOUT (int): Timeout for A2S server queries (5 seconds).
        A2S_FALLBACK_TIMEOUT (int): Timeout for A2S fallback queries (6 seconds).
        A2S_FALLBACK_MAX_RETRIES (int): Maximum retry attempts for A2S fallback (2).
        SELECTED_SERVER_TIMEOUT (int): Timeout for selected server operations (12 seconds).
        STEAM_API_TIMEOUT (int): Timeout for Steam API calls (30 seconds).
        STEAM_ENSURE_RUNNING_TIMEOUT (int): Timeout for ensuring Steam is running (60 seconds).
        STEAM_PROCESS_CHECK_TIMEOUT (int): Timeout for checking Steam process (5 seconds).
        STEAM_URL_TRIGGER_INTERVAL (int): Delay between triggering individual mod download URLs (3s).
        ACF_STALE_GRACE_PERIOD (int): Seconds before treating ACF 100% with no
            files as stale.
        SILENT_TRIGGER_GRACE_PERIOD (int): Minimum delay after a trigger before a
            mod may be declared a silent trigger.
        PER_MOD_MINIMUM_BUDGET (int): Minimum budget reserved for each remaining
            mod of a batch.
        PER_MOD_BUDGET_RESERVE_FRACTION (float): Maximum share of the batch budget
            reserved for the remaining mods.
        SUBPROCESS_TIMEOUT_SHORT (int): Short subprocess timeout (5 seconds).
        SUBPROCESS_TIMEOUT_MEDIUM (int): Medium subprocess timeout (10 seconds).
        SUBPROCESS_TIMEOUT_LONG (int): Long subprocess timeout (30 seconds).
        GAME_APPEARANCE_TIMEOUT (int): Time to wait for the DayZ process to appear (120s).
        HTTP_TIMEOUT_DEFAULT (int): Default HTTP request timeout (10 seconds).
        HTTP_TIMEOUT_LONG (int): Long HTTP request timeout (30 seconds).
        A2S_MAX_RETRIES (int): Maximum retry attempts for A2S queries (default 1).

    """

    # Download timeouts (in seconds)
    # Base timeout per mod (number of mods, not size, for batch download estimation)
    MOD_DOWNLOAD_BASE_TIMEOUT: int = 300  # 5 minutes per mod
    MOD_DOWNLOAD_MINIMUM: int = 300  # 5 minutes minimum
    MOD_DOWNLOAD_MAXIMUM: int = 14400  # 4 hours maximum
    # Progress threshold for resetting timeout (used by TimeoutManagementService)
    TIMEOUT_RESET_THRESHOLD: float = 0.1  # Reset if 10% progress made

    # Service timeouts
    DEFAULT_SERVICE_TIMEOUT: int = 900  # 15 minutes for general operations
    A2S_QUERY_TIMEOUT: int = 5  # 5 seconds for server queries
    A2S_FALLBACK_TIMEOUT: int = 6  # 6 seconds for A2S fallback queries
    A2S_FALLBACK_MAX_RETRIES: int = 2  # 2 retries for A2S fallback
    SELECTED_SERVER_TIMEOUT: int = 12  # 12 seconds for selected server operations
    STEAM_API_TIMEOUT: int = 30  # 30 seconds for Steam API
    STEAM_ENSURE_RUNNING_TIMEOUT: int = 60  # 60 seconds for ensuring Steam is running
    STEAM_PROCESS_CHECK_TIMEOUT: int = 5  # 5 seconds for checking Steam process
    STEAM_TRIGGER_RETRY_DELAY: int = (
        4  # Delay before re-issuing a swallowed download trigger
    )
    STEAM_URL_TRIGGER_INTERVAL: int = (
        3  # Delay between triggering individual mod download URLs
    )
    ACF_STALE_GRACE_PERIOD: int = (
        120  # Seconds to wait before treating ACF 100% as stale (no files on disk).
        # Steam queues the workshop downloads and validates the files it has
        # just written: with a batch of mods, it can take more than a minute
        # before it starts the next one (90 s observed in production), and it
        # then writes several mods at once.  A shorter grace period abandons
        # downloads that Steam was about to start.
    )
    SILENT_TRIGGER_GRACE_PERIOD: int = (
        8  # Minimum delay after a trigger before declaring a silent trigger.
        # Kept well below NEVER_STARTED_TIMEOUT so the first re-trigger of a
        # cold-started Steam client happens within seconds, not minutes.
    )
    PER_MOD_MINIMUM_BUDGET: int = (
        120  # Minimum budget reserved for each remaining mod of a batch
    )
    PER_MOD_BUDGET_RESERVE_FRACTION: float = (
        0.25  # Maximum share of the batch budget reserved for the remaining mods
    )

    # Subprocess timeouts
    SUBPROCESS_TIMEOUT_SHORT: int = 5  # 5 seconds
    SUBPROCESS_TIMEOUT_MEDIUM: int = 10  # 10 seconds
    SUBPROCESS_TIMEOUT_LONG: int = 30  # 30 seconds

    # Launch execution timeouts
    GAME_APPEARANCE_TIMEOUT: int = 120  # 120 seconds for DayZ process to appear
    GAME_MONITOR_INTERVAL: int = 5  # 5 seconds between process polling
    # Shorter poll while waiting for the process to appear: a crash inside
    # one 10s interval would otherwise go unnoticed by the exit monitor.
    GAME_APPEARANCE_POLL_INTERVAL: float = 1.0
    # Grace before aborting the launch wait when Steam exits while DayZ
    # has not appeared yet (account chooser closed, client crash).
    STEAM_EXIT_GRACE: int = 5

    # HTTP timeouts
    HTTP_TIMEOUT_DEFAULT: int = 10  # 10 seconds default
    HTTP_TIMEOUT_LONG: int = 30  # 30 seconds long

    # A2S retry configuration
    A2S_MAX_RETRIES: int = 1  # 1 attempt (immediate failure to manual fallback)

    @classmethod
    def calculate_download_timeout(cls, mod_count: int) -> int:
        """Calculate download timeout based on number of mods to download.

        The timeout scales linearly with the number of mods, using a base
        timeout per mod. The result is clamped between minimum and maximum
        bounds to prevent unreasonable values.

        Args:
            mod_count: Number of mods to download (must be >= 0).

        Returns:
            Calculated timeout in seconds, bounded between MOD_DOWNLOAD_MINIMUM
            and MOD_DOWNLOAD_MAXIMUM.

        Raises:
            ValueError: If mod_count is negative.

        """
        if mod_count < 0:
            raise ValueError(f"mod_count must be non-negative, got {mod_count}")

        # Special case: 0 mods means no download needed, return minimum as fallback
        if not mod_count:
            return cls.MOD_DOWNLOAD_MINIMUM

        total_timeout = mod_count * cls.MOD_DOWNLOAD_BASE_TIMEOUT
        return max(
            cls.MOD_DOWNLOAD_MINIMUM, min(total_timeout, cls.MOD_DOWNLOAD_MAXIMUM)
        )

    @classmethod
    def calculate_adaptive_timeout(
        cls, mod_size_bytes: int, current_progress: int = 0
    ) -> int:
        """Calculate adaptive timeout based on mod size and current download progress.

        Adjusts the timeout dynamically based on how much of the download has
        completed. If progress is made (current_progress > 0), the timeout is
        reduced proportionally to reflect the remaining work.

        Args:
            mod_size_bytes: Total size of the mod in bytes (must be >= 0).
            current_progress: Current download progress percentage (0-100).

        Returns:
            Adaptive timeout in seconds, bounded between MOD_DOWNLOAD_MINIMUM
            and MOD_DOWNLOAD_MAXIMUM.

        Raises:
            ValueError: If mod_size_bytes is negative.

        """
        if mod_size_bytes < 0:
            raise ValueError(
                f"mod_size_bytes must be non-negative, got {mod_size_bytes}"
            )

        # Clamp progress to [0, 100] range and warn if out of bounds
        if current_progress < 0:
            logger.warning(
                f"current_progress {current_progress} is negative, clamping to 0"
            )
            current_progress = 0
        elif current_progress > 100:
            logger.warning(
                f"current_progress {current_progress} exceeds 100, clamping to 100"
            )
            current_progress = 100

        # Calculate base timeout from mod size
        mod_size_gb = mod_size_bytes / (1024 * 1024 * 1024)
        base_timeout = max(
            cls.MOD_DOWNLOAD_MINIMUM,
            min(
                cls.MOD_DOWNLOAD_MAXIMUM,
                int(mod_size_gb * cls.MOD_DOWNLOAD_BASE_TIMEOUT),
            ),
        )

        # If no progress yet, return full base timeout
        if current_progress <= 0:
            return base_timeout

        # Progress made: reduce timeout proportionally to remaining work
        remaining_percentage = 100 - current_progress
        adjusted_timeout = int(base_timeout * (remaining_percentage / 100))
        return max(cls.MOD_DOWNLOAD_MINIMUM, adjusted_timeout)

    @classmethod
    def calculate_timeout_from_total_size(cls, total_size_bytes: int) -> int:
        """Calculate download timeout based on total bytes to download.

        Scales the timeout proportionally to the total download size, using
        MOD_DOWNLOAD_BASE_TIMEOUT per GB. This gives large mods (multi-GB)
        adequate time while avoiding excessively long timeouts for small mods.

        Args:
            total_size_bytes: Total size in bytes of all mods to download
                (must be >= 0).

        Returns:
            Timeout in seconds, bounded between MOD_DOWNLOAD_MINIMUM and
            MOD_DOWNLOAD_MAXIMUM.

        Raises:
            ValueError: If total_size_bytes is negative.

        """
        if total_size_bytes < 0:
            raise ValueError(
                f"total_size_bytes must be non-negative, got {total_size_bytes}"
            )
        total_size_gb = total_size_bytes / (1024 * 1024 * 1024)
        total_timeout = int(total_size_gb * cls.MOD_DOWNLOAD_BASE_TIMEOUT)
        return max(
            cls.MOD_DOWNLOAD_MINIMUM,
            min(total_timeout, cls.MOD_DOWNLOAD_MAXIMUM),
        )


class AppConfig:
    """Centralized application configuration and XDG-compliant path management.

    Ensures consistency across all registries and services by providing a single
    source of truth for application paths. All paths follow XDG Base Directory
    Specification for proper integration with Linux desktop environments.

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
    @lru_cache(maxsize=1)
    def get_user_data_dir(cls) -> Path:
        """Get the XDG-compliant user data directory.

        Returns the directory for storing user data files following the XDG
        Base Directory Specification. Creates the directory if it doesn't exist.

        Returns:
            Path to the user data directory (e.g., ~/.local/share/dayzqt).

        Note:
            Uses XDG_DATA_HOME environment variable if set, otherwise defaults
            to ~/.local/share/{APP_NAME}. Result is cached for performance.

        """
        base_dir = cls._get_xdg_dir("XDG_DATA_HOME", [".local", "share"]) / cls.APP_NAME
        return base_dir

    @classmethod
    @lru_cache(maxsize=1)
    def get_user_config_dir(cls) -> Path:
        """Get the XDG-compliant user config directory.

        Returns the directory for storing configuration files following the XDG
        Base Directory Specification. Creates the directory if it doesn't exist.

        Returns:
            Path to the user config directory (e.g., ~/.config/dayzqt).

        Note:
            Uses XDG_CONFIG_HOME environment variable if set, otherwise defaults
            to ~/.config/{APP_NAME}. Result is cached for performance.

        """
        base_dir = cls._get_xdg_dir("XDG_CONFIG_HOME", [".config"]) / cls.APP_NAME
        return base_dir

    @classmethod
    @lru_cache(maxsize=1)
    def get_user_cache_dir(cls) -> Path:
        """Get the XDG-compliant user cache directory.

        Returns the directory for storing cache files following the XDG
        Base Directory Specification. Creates the directory if it doesn't exist.

        Returns:
            Path to the user cache directory (e.g., ~/.cache/dayzqt).

        Note:
            Uses XDG_CACHE_HOME environment variable if set, otherwise defaults
            to ~/.cache/{APP_NAME}. Result is cached for performance.

        """
        base_dir = cls._get_xdg_dir("XDG_CACHE_HOME", [".cache"]) / cls.APP_NAME
        return base_dir

    @classmethod
    def get_user_log_dir(cls) -> Path:
        """Get the user log directory.

        Returns the directory for storing application log files. Located within
        the user data directory to ensure logs persist across cache clears.

        Returns:
            Path to the user log directory (e.g., ~/.local/share/dayzqt/logs).

        """
        base_dir = cls.get_user_data_dir() / cls.LOGS_SUBDIR
        base_dir.mkdir(parents=True, exist_ok=True)
        return base_dir

    @classmethod
    def get_geolocation_dir(cls) -> Path:
        """Get the geolocation data directory.

        Returns the directory for storing geolocation data files used for
        server distance calculations and filtering.

        Returns:
            Path to the geolocation directory (e.g., ~/.local/share/dayzqt/geolocation).

        """
        base_dir = cls.get_user_data_dir() / cls.GEOLOCATION_SUBDIR
        base_dir.mkdir(parents=True, exist_ok=True)
        return base_dir

    @classmethod
    def get_config_path(cls) -> Path:
        """Get the path to the main configuration file.

        Returns:
            Path to config.json stored in the user config directory (XDG-compliant).

        Note:
            Since version 0.2.0, config.json is stored in the XDG config directory
            (~/.config/dayzqt/config.json). The legacy
            location (~/.local/share/dayzqt/config.json) is checked during load
            and automatically migrated if found.

        """
        return cls.get_user_config_dir() / "config.json"

    @classmethod
    def get_stored_preference(cls, key: str) -> str:
        """Read a single preference from the config file.

        Keys are matched case-insensitively (normalized to uppercase),
        mirroring the key migration applied by the configuration loader,
        so a legacy lowercase key is honored before the file is rewritten.

        Args:
            key: Preference key to look up (e.g. ``"LANGUAGE"``).

        Returns:
            The stored value as a string, or ``""`` when the file is
            missing, unreadable, or the key is absent.
        """
        try:
            with open(cls.get_config_path(), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return ""
        if not isinstance(data, dict):
            return ""
        normalized = {str(k).upper(): v for k, v in data.items()}
        value = normalized.get(key.upper())
        return "" if value is None else str(value)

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

        Returns the directory for storing persistent state files that should
        be preserved across application restarts but can be cleared by the user.
        Typically used for data that should persist but is not user-configurable.

        Returns:
            Path to the state directory (e.g., ~/.local/state/dayzqt on Linux,
            ~/Library/Application Support on macOS, %LOCALAPPDATA% on Windows).

        """
        base = cls._get_xdg_dir("XDG_STATE_HOME", [".local", "state"]) / cls.APP_NAME
        return base

    @classmethod
    @lru_cache(maxsize=1)
    def get_user_runtime_dir(cls) -> Path:
        r"""Get the XDG-compliant runtime directory.

        Returns the directory for storing temporary files that should be cleared
        on reboot. Used for sockets, pipes, and other runtime artifacts.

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
        base_dir = cls.get_user_data_dir() / cls.MODS_SUBDIR
        base_dir.mkdir(parents=True, exist_ok=True)
        return base_dir

    @classmethod
    def get_tags_path(cls) -> Path:
        """Get the path to the tags file.

        Returns:
            Path to tags.json stored in the state directory for server metadata.

        """
        return cls.get_user_state_dir() / "tags.json"

    @classmethod
    def get_fallback_favorites_path(cls) -> Path:
        """Get the path to the fallback favorites file.

        Returns:
            Path to fallback_favorites.json stored in the state directory for offline servers.

        """
        return cls.get_user_state_dir() / "fallback_favorites.json"

    @classmethod
    def get_recent_visits_path(cls) -> Path:
        """Get the path to the recent-visits file.

        Returns:
            Path to recent_visits.json stored in the state directory for
            recently viewed servers.

        """
        return cls.get_user_state_dir() / "recent_visits.json"

    @classmethod
    def get_workshop_versions_path(cls) -> Path:
        """Get the path to the workshop versions cache file.

        Returns:
            Path to workshop_versions.txt stored in the state directory for mod update detection.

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

        Returns the directory where Steam installs games and workshop content.
        This is not XDG-compliant as it follows Steam's own convention.

        Returns:
            Path to the SteamApps directory (e.g., ~/.local/share/Steam/steamapps on Linux,
            %APPDATA%\Steam\steamapps on Windows, ~/Library/Application Support/Steam/steamapps on macOS).

        """
        from core.config.default_config import DefaultConfig

        return Path(DefaultConfig.get_default_steamapps_path())

    @classmethod
    def validate_config(cls, config: dict[str, Any] | None) -> bool:
        """Validate configuration dictionary for consistency and correctness.

        Performs comprehensive validation of configuration values including:
        - Data type validation
        - Path validation (absolute, no traversal, correct type)
        - Value constraints

        Args:
            config: Configuration dictionary to validate.

        Returns:
            True if the configuration is valid.

        Raises:
            ConfigError: If validation fails, with detailed error information.

        """
        if config is None:
            raise ConfigError("Configuration dictionary cannot be None")

        # Normalize config keys to uppercase for consistent validation
        config = {k.upper(): v for k, v in config.items()}

        errors: list[str] = []

        # Define expected schema (keys and their expected types)
        # Path fields that should be strings or Path objects
        # Use DefaultConfig.PATH_FIELDS as the source of truth
        from core.config.default_config import DefaultConfig

        path_fields = DefaultConfig.PATH_FIELDS
        # String fields that should not be empty (uppercase keys)
        string_fields = ["STEAM_USERNAME", "PLAYER_NAME", "LOG_LEVEL"]
        # List fields
        list_fields = ["MODS"]
        # Numeric fields with expected type
        numeric_fields = {
            "MAIN_WINDOW_WIDTH": int,
            "MAIN_WINDOW_HEIGHT": int,
            "MAIN_WINDOW_MIN_WIDTH": int,
            "MAIN_WINDOW_MIN_HEIGHT": int,
        }

        # Validate each field group via focused helpers
        cls._validate_path_fields(config, path_fields, errors)
        cls._validate_string_fields(config, string_fields, errors)
        cls._validate_theme(config, errors)
        cls._validate_list_fields(config, list_fields, errors)
        cls._validate_numeric_fields(config, numeric_fields, errors)

        # If there are any errors, raise ConfigError with all details
        if errors:
            raise ConfigError(
                "Configuration validation failed",
                details={"errors": errors, "config_keys": list(config.keys())},
            )

        return True

    @classmethod
    def _validate_path_fields(
        cls,
        config: dict[str, Any],
        path_fields: list[str],
        errors: list[str],
    ) -> None:
        # Validate path fields
        for field in path_fields:
            if field in config and config[field] is not None:
                value = config[field]
                # An empty path means auto-detection: it is valid and skips
                # the remaining path checks.
                if isinstance(value, str) and not value.strip():
                    continue
                # Accept both str and Path
                try:
                    p = Path(value)
                except (TypeError, ValueError) as e:
                    errors.append(
                        f"Field '{field}' must be a valid path string, got {type(value).__name__}: {e}"
                    )
                    continue

                # Check that path is absolute
                if not p.is_absolute():
                    errors.append(
                        f"Field '{field}' must be an absolute path, got: {value}"
                    )

                # Comprehensive path traversal validation
                # Check raw value BEFORE resolution to catch ".." patterns that get normalized
                if ".." in str(p):
                    errors.append(
                        f"Field '{field}' contains path traversal (..) which is not allowed"
                    )

                # Always resolve the path to catch traversal attempts, even for non-existent paths
                try:
                    resolved = p.resolve()

                    # Paths may live anywhere on the filesystem (e.g. /opt,
                    # /mnt, network mounts): only reject the filesystem root,
                    # which is never a valid install directory.
                    if resolved == Path(resolved.anchor):
                        errors.append(
                            f"Field '{field}' resolves to the filesystem root, which is not a valid install directory"
                        )
                except (OSError, ValueError) as e:
                    errors.append(
                        f"Field '{field}' contains invalid path that cannot be resolved: {e}"
                    )

                # If path exists, verify it's a directory (not a file)
                if p.exists() and not p.is_dir():
                    errors.append(
                        f"Path '{field}' {sanitize_path_for_error(p)} exists but is not a directory"
                    )

    @classmethod
    def _validate_string_fields(
        cls,
        config: dict[str, Any],
        string_fields: list[str],
        errors: list[str],
    ) -> None:
        # Validate string fields are strings and not empty if provided
        for field in string_fields:
            if field in config and config[field] is not None:
                if not isinstance(config[field], str):
                    errors.append(
                        f"Field '{field}' must be a string, got {type(config[field]).__name__}"
                    )
                elif not config[field].strip():
                    errors.append(f"Field '{field}' cannot be empty")

        # Validate log level is a valid value
        if "LOG_LEVEL" in config and config["LOG_LEVEL"] is not None:
            valid_log_levels = [
                "DEBUG",
                "INFO",
                "WARNING",
                "ERROR",
                "CRITICAL",
                "TRACE",
            ]
            if config["LOG_LEVEL"] not in valid_log_levels:
                errors.append(
                    f"Field 'LOG_LEVEL' must be one of {valid_log_levels}, got {config['LOG_LEVEL']}"
                )

    @classmethod
    def _validate_theme(cls, config: dict[str, Any], errors: list[str]) -> None:
        """Validate the theme name against its pattern when present."""
        if (
            "THEME_NAME" in config
            and config["THEME_NAME"] is not None
            and (
                not isinstance(config["THEME_NAME"], str)
                or not re.match(
                    SecurityConfig.VALID_THEME_NAME_PATTERN, config["THEME_NAME"]
                )
            )
        ):
            errors.append(
                f"Field 'THEME_NAME' must match pattern {SecurityConfig.VALID_THEME_NAME_PATTERN}, got {config['THEME_NAME']}"
            )

    @classmethod
    def _validate_list_fields(
        cls,
        config: dict[str, Any],
        list_fields: list[str],
        errors: list[str],
    ) -> None:
        # Validate list fields
        for field in list_fields:
            if (
                field in config
                and config[field] is not None
                and not isinstance(config[field], list)
            ):
                errors.append(
                    f"Field '{field}' must be a list, got {type(config[field]).__name__}"
                )

    @classmethod
    def _validate_numeric_fields(
        cls,
        config: dict[str, Any],
        numeric_fields: Mapping[str, type],
        errors: list[str],
    ) -> None:
        # Validate numeric fields
        for field, expected_type in numeric_fields.items():
            if field in config and config[field] is not None:
                if not isinstance(config[field], expected_type):
                    errors.append(
                        f"Field '{field}' must be {expected_type.__name__}, got {type(config[field]).__name__}"
                    )
                elif expected_type is int:
                    if config[field] <= 0:
                        errors.append(
                            f"Field '{field}' must be positive, got {config[field]}"
                        )
                    # Upper bound validation for window dimensions
                    if (
                        field in ("MAIN_WINDOW_WIDTH", "MAIN_WINDOW_HEIGHT")
                        and config[field] > 10000
                    ):
                        errors.append(
                            f"Field '{field}' must be <= 10000, got {config[field]}"
                        )
