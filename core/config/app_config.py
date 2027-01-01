"""Application-wide configuration and path management.

This module provides centralized configuration and path management for DayZQt,
ensuring consistency across all registries and services. All paths are XDG-compliant
for proper integration with Linux desktop environments.

Classes:
    TimeoutConfig: Centralized timeout configuration for all services.
    AppConfig: Application configuration and XDG-compliant path management.
"""

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from core.config.config_validator import ConfigValidator
from core.config.platform_paths import PlatformPaths, resolve_app_name
from core.utils.exceptions import ConfigError
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

__all__ = [
    "AppConfig",
    "SecurityConfig",
    "TimeoutConfig",
    "resolve_app_name",
    "sanitize_path_for_error",
]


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
    APP_NAME = PlatformPaths.APP_NAME

    # XDG subdirectory names (constants to avoid magic strings)
    DATA_SUBDIR = PlatformPaths.DATA_SUBDIR
    CONFIG_SUBDIR = PlatformPaths.CONFIG_SUBDIR
    CACHE_SUBDIR = PlatformPaths.CACHE_SUBDIR
    LOGS_SUBDIR = PlatformPaths.LOGS_SUBDIR
    GEOLOCATION_SUBDIR = PlatformPaths.GEOLOCATION_SUBDIR
    MODS_SUBDIR = PlatformPaths.MODS_SUBDIR
    STATE_SUBDIR = PlatformPaths.STATE_SUBDIR
    RUNTIME_SUBDIR = PlatformPaths.RUNTIME_SUBDIR

    @classmethod
    def _get_xdg_dir(cls, env_var: str, linux_subdirs: list[str]) -> Path:
        """Delegate to PlatformPaths for XDG directory resolution."""
        return PlatformPaths._get_xdg_dir(env_var, linux_subdirs)

    @classmethod
    def _get_windows_default(cls, env_var: str) -> Path:
        """Delegate to PlatformPaths for the Windows default path."""
        return PlatformPaths._get_windows_default(env_var)

    @classmethod
    def _get_macos_default(cls, env_var: str) -> Path:
        """Delegate to PlatformPaths for the macOS default path."""
        return PlatformPaths._get_macos_default(env_var)

    @classmethod
    @lru_cache(maxsize=1)
    def get_user_data_dir(cls) -> Path:
        """Get the XDG-compliant user data directory.

        Returns:
            Path to the user data directory (e.g., ~/.local/share/dayzqt).

        """
        return PlatformPaths.get_user_data_dir()

    @classmethod
    @lru_cache(maxsize=1)
    def get_user_config_dir(cls) -> Path:
        """Get the XDG-compliant user config directory.

        Returns:
            Path to the user config directory (e.g., ~/.config/dayzqt).

        """
        return PlatformPaths.get_user_config_dir()

    @classmethod
    @lru_cache(maxsize=1)
    def get_user_cache_dir(cls) -> Path:
        """Get the XDG-compliant user cache directory.

        Returns:
            Path to the user cache directory (e.g., ~/.cache/dayzqt).

        """
        return PlatformPaths.get_user_cache_dir()

    @classmethod
    def get_user_log_dir(cls) -> Path:
        """Get the user log directory.

        Returns:
            Path to the user log directory (e.g., ~/.local/share/dayzqt/logs).

        """
        return PlatformPaths.ensure_dir(cls.get_user_data_dir() / cls.LOGS_SUBDIR)

    @classmethod
    def get_geolocation_dir(cls) -> Path:
        """Get the geolocation data directory.

        Returns:
            Path to the geolocation directory (e.g., ~/.local/share/dayzqt/geolocation).

        """
        return PlatformPaths.ensure_dir(
            cls.get_user_data_dir() / cls.GEOLOCATION_SUBDIR
        )

    @classmethod
    def get_config_path(cls) -> Path:
        """Get the path to the main configuration file.

        Returns:
            Path to config.json stored in the user config directory.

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
        except (ConfigError, OSError, ValueError):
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

        Returns:
            Path to the state directory (e.g., ~/.local/state/dayzqt on Linux,
            ~/Library/Application Support on macOS, %LOCALAPPDATA% on Windows).

        """
        return PlatformPaths.get_user_state_dir()

    @classmethod
    @lru_cache(maxsize=1)
    def get_user_runtime_dir(cls) -> Path:
        r"""Get the XDG-compliant runtime directory.

        Returns:
            Path to the runtime directory (e.g., /run/user/1000/dayzqt on Linux,
            %TEMP%\dayzqt on Windows, /tmp/dayzqt on macOS).

        """
        return PlatformPaths.get_user_runtime_dir()

    @classmethod
    def get_mods_dir(cls) -> Path:
        """Get the directory for storing downloaded mods.

        Returns:
            Path to the mods directory (e.g., ~/.local/share/dayzqt/mods).

        """
        return PlatformPaths.ensure_dir(cls.get_user_data_dir() / cls.MODS_SUBDIR)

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
        return PlatformPaths.get_steamapps_dir()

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
        return ConfigValidator.validate_config(config)
