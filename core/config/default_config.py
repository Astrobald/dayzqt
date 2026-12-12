"""Default Configuration Values - Application Settings.

This module provides a single source of truth for all default configuration values
used throughout the DayZQt application. It ensures consistency by providing
centralized default settings for all configurable parameters.

Classes:
    DefaultConfig: Centralized default configuration values with platform-specific
                   path detection and cache management.
"""

import copy
import os
import sys
from pathlib import Path
from types import MappingProxyType
from typing import Any, ClassVar, Final, TypedDict

from core.utils.safe_logging import get_safe_logger


class DefaultConfigDict(TypedDict, total=False):
    """TypedDict for the default configuration values returned by get_all_defaults().

    This type definition provides compile-time type checking for configuration keys
    and their expected value types. It excludes CACHE_CONFIG which is accessed separately.
    """

    # Network and Server Settings
    SERVER_SOURCE: str
    SERVER_PAGE_SIZE: int
    SERVER_MAX_PAGES: int
    SERVER_MAX_DISPLAYED: int
    DZSA_API_ENABLED: bool

    # API Timeout Settings
    BATTLEMETRICS_API_TIMEOUT: int
    DAYZSALAUNCHER_API_TIMEOUT: int
    STEAM_API_TIMEOUT: int

    # Cache Settings
    SERVER_CACHE_ENABLED: bool
    SERVER_CACHE_TTL: int
    SERVER_INFO_CACHE_TTL: int

    # Cache Memory Limits
    SERVER_CACHE_MAX_MEMORY_ITEMS: int
    A2S_CACHE_MAX_MEMORY_ITEMS: int
    API_CACHE_MAX_MEMORY_ITEMS: int
    BATTLEMETRICS_CACHE_MAX_MEMORY_ITEMS: int
    STEAM_CACHE_MAX_MEMORY_ITEMS: int
    DZSA_CACHE_MAX_MEMORY_ITEMS: int
    MOD_CACHE_MAX_MEMORY_ITEMS: int

    # Auto-refresh Settings
    AUTO_REFRESH_ENABLED: bool
    AUTO_REFRESH_INTERVAL: int

    # Status Update Settings
    STATUS_UPDATE_INTERVAL: int

    # Geolocation Settings
    USER_LATITUDE: str
    USER_LONGITUDE: str
    USE_GEOIP_API: bool
    USE_ONLINE_GEOLOCATION: bool
    USE_ENHANCED_GEOLOCATION: bool
    USE_OFFLINE_GEOLOCATION_CACHE: bool

    # Steam API Settings
    STEAM_EXCLUDE_EMPTY: bool
    STEAM_SECURE_ONLY: bool

    # BattleMetrics Settings
    BATTLEMETRICS_API_ENABLED: bool
    BATTLEMETRICS_MAX_SERVERS: int
    BATTLEMETRICS_EXCLUDE_OFFLINE: bool
    BATTLEMETRICS_SORT_BY: str
    BATTLEMETRICS_REGION: str

    # General Settings
    PLAYER_NAME: str
    LOG_LEVEL: str
    EXTRA_LAUNCH_PARAMS: str
    CUSTOM_ENV_VARS: str
    AUDIO_LATENCY_MS: int
    DISABLE_STEAM_OVERLAY: bool
    SHOW_STEAM_OUTPUT: bool
    STEAM_DISPLAY_BACKEND: str
    STEAM_CLIENT_WRAPPER: str
    AUDIO_PRESET: str
    PIPEWIRE_LOW_LATENCY: bool
    PIPEWIRE_QUANTUM: int

    # UI Options
    UI_OPTION_NOLAUNCHER: bool
    UI_OPTION_NOSPLASH: bool
    UI_OPTION_SKIPINTRO: bool
    UI_SHOW_CANCEL_AFTER_DOWNLOAD_DIALOG: bool
    UI_PROMPT_ADD_FAVORITE: bool

    # Performance Options
    PERF_OPTION_CPU_COUNT: int
    PERF_OPTION_EXTHREADS: int
    PERF_OPTION_MALLOC_SYSTEM: bool
    PERF_OPTION_WINXP: bool
    PERF_OPTION_NOLOGS: bool
    CLEAN_DAYZ_LOGS_ON_LAUNCH: bool

    # UI Performance Options
    UI_BATCH_PROCESSING: bool
    UI_BATCH_SIZE: int

    # Steam Settings
    USER_STEAM_ID: str
    STEAM_PATH: Path
    STEAMAPPS_PATH: Path
    GAME_PATH: Path
    USE_DIRECT_LAUNCH: bool

    # API Keys
    BATTLEMETRICS_API_KEY: str
    STEAM_API_KEY: str

    # Mod Settings
    MOD_CACHE_ENABLED: bool
    MOD_CACHE_TTL: int
    GAME_APP_ID: str

    # Window Settings
    MAIN_WINDOW_WIDTH: int
    MAIN_WINDOW_HEIGHT: int
    MAIN_WINDOW_CENTERED: bool
    MAIN_WINDOW_MAXIMIZED: bool
    MAIN_WINDOW_MIN_WIDTH: int
    MAIN_WINDOW_MIN_HEIGHT: int

    # About Settings
    ABOUT_WINDOW_MAX_WIDTH: int
    ABOUT_WINDOW_MAX_HEIGHT: int
    ABOUT_WINDOW_MIN_WIDTH: int
    ABOUT_WINDOW_MIN_HEIGHT: int

    # Window Geometry Persistence
    WINDOW_GEOMETRY_KEY: str
    WINDOW_STATE_KEY: str
    WINDOW_SCREEN_INDEX_KEY: str

    SETTINGS_WINDOW_MAX_WIDTH: int
    SETTINGS_WINDOW_MAX_HEIGHT: int
    SETTINGS_WINDOW_MIN_WIDTH: int
    SETTINGS_WINDOW_MIN_HEIGHT: int

    # Dialog Size Constraints
    CLEANUP_UNUSED_MODS_DIALOG_WIDTH: int
    CLEANUP_UNUSED_MODS_DIALOG_HEIGHT: int

    # Widget Dimensions
    WIDGET_BUTTON_SMALL_SIZE: int
    WIDGET_BUTTON_MEDIUM_SIZE: int
    WIDGET_TITLE_BAR_HEIGHT: int
    WIDGET_TITLE_BAR_BUTTON_SIZE: int
    WIDGET_TITLE_BAR_ICON_SIZE: int
    WIDGET_TITLE_BAR_LAYOUT_MARGIN_LEFT: int
    WIDGET_TITLE_BAR_ICON_SPACING: int
    WIDGET_FONT_FALLBACK_SIZE: int

    # Panel Dimensions
    PANEL_LEFT_MIN_WIDTH: int
    PANEL_LEFT_MAX_WIDTH: int
    PANEL_RIGHT_MIN_WIDTH: int
    PANEL_RIGHT_MAX_WIDTH: int
    PANEL_SETTINGS_LEFT_WIDTH: int
    PANEL_BOTTOM_HEIGHT: int

    # Support Links
    KO_FI_URL: str
    PAYPAL_URL: str

    # Dialog Dimensions
    DIALOG_DIRECT_CONNECT_MIN_WIDTH: int
    DIALOG_LICENSE_BUTTON_MIN_HEIGHT: int
    DIALOG_LICENSE_TEXT_MIN_HEIGHT: int
    FORM_LAYOUT_VERTICAL_SPACING: int

    # Theme Settings
    USE_CUSTOM_TITLE_BAR: bool
    SAVE_WINDOW_GEOMETRY: bool

    # Qt Platform Settings
    QT_PLATFORM: str

    # Language Settings
    LANGUAGE: str

    # Backup Settings
    CONFIG_BACKUP_ENABLED: bool
    CONFIG_BACKUP_COUNT: int


class DefaultConfig:
    """Centralized default configuration values for DayZQt.

    Ensures consistency across the application by providing a single source
    of truth for all default settings. Includes platform-specific path detection,
    cache configuration, network settings, and UI preferences.

    Attributes:
        PATH_FIELDS (list): List of path configuration keys for validation.
        CACHE_CONFIG (Dict[str, int]): Centralized cache TTL values for various services.
        SERVER_SOURCE (str): Source identifier for server queries.
        SERVER_PAGE_SIZE (int): Number of servers per page in paginated queries.
        SERVER_MAX_PAGES (int): Maximum number of pages to fetch.
        SERVER_MAX_DISPLAYED (int): Maximum servers to display for performance.
        BATTLEMETRICS_API_TIMEOUT (int): Timeout for BattleMetrics API calls (seconds).
        DAYZSALAUNCHER_API_TIMEOUT (int): Timeout for DayZSALauncher API calls (seconds).
        STEAM_API_TIMEOUT (int): Timeout for Steam API calls (seconds).
        And many other configuration constants...

    Note:
        Platform-specific paths (STEAM_PATH, STEAMAPPS_PATH, GAME_PATH) are
        set after class definition using platform detection methods.

    """

    # Path fields that should be strings or Path objects
    PATH_FIELDS: ClassVar[list[str]] = [
        "STEAM_PATH",
        "GAME_PATH",
        "STEAMAPPS_PATH",
    ]

    # Cache TTL Configuration (P4 optimization)
    # Centralized cache time-to-live values for consistency across services
    # Using MappingProxyType to make this dict read-only and prevent accidental modification
    _CACHE_CONFIG_DICT: ClassVar[dict[str, int]] = {
        "installed_mods_ttl": 60,  # WorkshopModDisplayService cache (1 minute) - Cache for installed mods list to avoid frequent Steam Workshop queries
        "server_info_ttl": 60,  # Server info cache in selected_server_widget (1 minute) - Cache for detailed server information (players, ping, mods)
        "mod_metadata_ttl": 3600,  # Mod metadata from Steam API (1 hour) - Cache for mod details (size, name, description) from Steam Workshop
        "geo_cache_ttl": 86400,  # Geolocation cache (24 hours) - Cache for IP geolocation results to reduce API calls
        "server_list_ttl": 300,  # Server list cache (5 minutes) - Cache for server list from API sources to reduce refresh frequency
    }
    CACHE_CONFIG: MappingProxyType[str, int] = MappingProxyType(_CACHE_CONFIG_DICT)

    @staticmethod
    def get_default_steam_path() -> Path:
        r"""Get the default Steam installation path for the current platform.

        Detects the Steam installation directory based on the operating system.
        Checks common installation locations and returns the first existing path.

        Returns:
            Platform-specific default Steam path as a Path object:
            - Windows: C:\Program Files (x86)\Steam (or ProgramFiles\Steam)
            - macOS: ~/Library/Application Support/Steam
            - Linux: ~/.local/share/steam (Flatpak), ~/.steam/steam (native)

        Note:
            On Windows, multiple common paths are checked. The first existing
            path is returned. If none exist, returns the first candidate with
            a warning. On Linux, checks Flatpak and Snap installations before
            the traditional ~/.steam/steam.

        """
        logger = get_safe_logger(__name__)
        if sys.platform.startswith("win"):
            # Windows: Check common Steam installation paths
            raw_paths = [
                r"%ProgramFiles(x86)%\Steam",
                r"%ProgramFiles%\Steam",
                r"C:\Program Files (x86)\Steam",
                r"C:\Program Files\Steam",
            ]
            paths = []
            for raw_path in raw_paths:
                expanded = os.path.expandvars(raw_path)
                # Check if environment variable was expanded (no % left)
                if "%" in expanded:
                    logger.debug(f"Environment variable not found in: {raw_path}")
                    continue
                paths.append(Path(expanded))

            # If no valid paths after expansion, use hardcoded fallbacks
            if not paths:
                paths = [
                    Path(r"C:\Program Files (x86)\Steam"),
                    Path(r"C:\Program Files\Steam"),
                ]

            for p in paths:
                try:
                    if p.exists():
                        logger.debug(f"Detected Steam installation at: {p}")
                        return p
                except (PermissionError, OSError):
                    continue
            # No valid path found, return first candidate with warning
            logger.warning(
                f"No standard Steam installation found. Using default: {paths[0]}"
            )
            return paths[0]
        elif sys.platform.startswith("darwin"):
            # macOS: Steam in ~/Library/Application Support/Steam
            p = Path.home() / "Library" / "Application Support" / "Steam"
            if p.exists():
                logger.debug(f"Detected Steam installation at: {p}")
            else:
                logger.warning(f"Steam not found at expected location: {p}")
            return p
        else:
            # Linux: Check Flatpak, Snap, then traditional
            candidates = [
                Path.home() / ".local" / "share" / "steam",
                Path.home() / "snap" / "steam" / "common" / ".steam" / "steam",
                Path.home() / ".steam" / "steam",
            ]
            for p in candidates:
                try:
                    if p.exists():
                        logger.debug(f"Detected Steam installation at: {p}")
                        return p
                except (PermissionError, OSError):
                    continue
            # Fallback to traditional path even if not found
            p = Path.home() / ".steam" / "steam"
            logger.warning(
                f"No Steam installation found in standard locations. Using fallback: {p}"
            )
            return p

    @staticmethod
    def get_default_steamapps_path() -> Path:
        r"""Get the default SteamApps directory path for the current platform.

        The SteamApps directory contains installed games and workshop content.
        This path is constructed by appending 'steamapps' to the Steam path
        returned by get_default_steam_path().

        Returns:
            Platform-specific default SteamApps path as a Path object:
            - Windows: {SteamPath}\steamapps
            - macOS: {SteamPath}/steamapps
            - Linux: {SteamPath}/steamapps

        Note:
            If steam_path is empty (Path()), returns an empty Path to indicate
            that auto-detection should be used. This prevents returning a relative
            "steamapps" path which would be invalid.

        Warning:
            Steam users can configure multiple Steam library folders. This method
            only returns the steamapps directory for the primary Steam installation
            path. For applications that need to scan all Steam libraries (e.g., to
            find games installed in secondary locations), use the Steam library
            folder detection mechanism provided by SteamIntegrationService instead.

        """
        logger = get_safe_logger(__name__)
        steam_path = DefaultConfig.get_default_steam_path()

        # If steam_path is empty, return empty Path for auto-detection
        if not steam_path or steam_path == Path():
            logger.debug(
                "Steam path is empty, returning empty steamapps path for auto-detection"
            )
            return Path()

        steamapps_path = steam_path / "steamapps"
        logger.debug(f"Default steamapps path: {steamapps_path}")
        return steamapps_path

    @staticmethod
    def get_default_game_path() -> Path:
        """Get the default DayZ game installation path.

        Returns an empty Path to indicate that the path should be auto-detected
        by the launcher's path detector, which will search through all Steam
        library locations.

        Returns:
            Empty Path (Path()) to enable auto-detection via Steam library scanning.
            If a default is needed, it can be constructed as:
            DefaultConfig.get_default_steamapps_path() / "common" / "DayZ"

        Note:
            DayZ path auto-detection is preferred over hardcoded defaults
            because users may have Steam installed in non-standard locations
            or use multiple Steam library folders.

        """
        # DayZ path is typically auto-detected, so return empty Path
        # The path auto-detector will find it in Steam libraries
        return Path()

    @staticmethod
    def get_all_defaults() -> dict[str, Any]:
        """Get all default configuration values as a dictionary.

        Collects all non-callable, non-private class attributes into a dictionary.
        This is useful for initializing configuration files or comparing against
        user settings.

        Returns:
            Dictionary mapping configuration keys to their default values.
            The structure matches DefaultConfigDict for type checking purposes.
            Excludes methods, private attributes (starting with _), class types,
            and CACHE_CONFIG (which is a nested dict with its own structure).

        Note:
            Returns a deep copy to prevent accidental mutation of the original
            configuration values. CACHE_CONFIG is excluded because it's a nested
            structure that should be accessed separately via DefaultConfig.CACHE_CONFIG.

            The return type is Dict[str, Any] (not DefaultConfigDict) to allow
            dynamic key access in tests and config_manager while maintaining
            type documentation through DefaultConfigDict.

        """
        defaults: dict[str, Any] = {}
        for attr_name in dir(DefaultConfig):
            if not attr_name.startswith("_") and not callable(
                getattr(DefaultConfig, attr_name)
            ):
                # Exclude CACHE_CONFIG (nested dict) and PATH_FIELDS (list of
                # field names, not a config value)
                if attr_name in ("CACHE_CONFIG", "PATH_FIELDS"):
                    continue
                attr_value = getattr(DefaultConfig, attr_name)
                if not isinstance(attr_value, type):
                    # Deep copy to prevent mutation of the original
                    defaults[attr_name] = copy.deepcopy(attr_value)
        return defaults

    @staticmethod
    def get_default(key: str, default: Any = None) -> Any:
        """Get a specific default configuration value by key.

        Retrieves a single configuration value from the DefaultConfig class.
        If the key doesn't exist or points to a callable, returns the provided default value.

        Args:
            key: The configuration key to retrieve (e.g., 'LOG_LEVEL', 'STEAM_PATH').
            default: Default value to return if the key is not found or is callable.

        Returns:
            The configuration value if the key exists and is not callable, otherwise the default value.

        """
        if key.startswith("_"):
            return default
        value = getattr(DefaultConfig, key, default)
        if callable(value):
            return default
        return value

    # Network and Server Settings
    SERVER_SOURCE: Final[str] = "steam_api"
    SERVER_PAGE_SIZE: Final[int] = 50  # Balanced default: faster initial load than 100
    SERVER_MAX_PAGES: Final[int] = 200
    SERVER_MAX_DISPLAYED: Final[int] = 2000  # Réduit de 10000 pour optimiser mémoire
    INITIAL_SERVER_LOAD_LIMIT: Final[int] = 100  # Première page au démarrage
    LAZY_LOADING_ENABLED: Final[bool] = True  # Chargement lazy activé
    # Master switch gating every DZSA (dayzsalauncher.com) API usage: server
    # source and mod-list source. Disabled by default (DZSA is an optional
    # fallback source). Users can enable it in Settings if needed.
    DZSA_API_ENABLED: Final[bool] = False

    # API Timeout Settings (configurable)
    BATTLEMETRICS_API_TIMEOUT: Final[int] = 60  # 60 seconds for BattleMetrics API
    DAYZSALAUNCHER_API_TIMEOUT: Final[int] = 30  # 30 seconds for DayZSALauncher API
    STEAM_API_TIMEOUT: Final[int] = 30  # 30 seconds for Steam API

    # Cache Settings
    SERVER_CACHE_ENABLED: Final[bool] = True
    SERVER_CACHE_TTL: Final[int] = 3600  # 1 hour in seconds
    SERVER_INFO_CACHE_TTL: Final[int] = 60  # 60 seconds

    # Cache Memory Limits
    SERVER_CACHE_MAX_MEMORY_ITEMS: Final[int] = 1500
    A2S_CACHE_MAX_MEMORY_ITEMS: Final[int] = 200
    API_CACHE_MAX_MEMORY_ITEMS: Final[int] = 500
    BATTLEMETRICS_CACHE_MAX_MEMORY_ITEMS: Final[int] = 1500
    STEAM_CACHE_MAX_MEMORY_ITEMS: Final[int] = 3000
    DZSA_CACHE_MAX_MEMORY_ITEMS: Final[int] = 15000
    MOD_CACHE_MAX_MEMORY_ITEMS: Final[int] = 2000

    # Auto-refresh Settings
    AUTO_REFRESH_ENABLED: Final[bool] = True
    AUTO_REFRESH_INTERVAL: Final[int] = 900  # 15 minutes in seconds

    # Status Update Settings
    STATUS_UPDATE_INTERVAL: Final[int] = 5000  # 5 seconds in milliseconds

    # Geolocation Settings
    USER_LATITUDE: Final[str] = ""
    USER_LONGITUDE: Final[str] = ""
    USE_GEOIP_API: Final[bool] = False
    USE_ONLINE_GEOLOCATION: Final[bool] = False  # ip-api.com online geolocation
    USE_ENHANCED_GEOLOCATION: Final[bool] = True
    USE_OFFLINE_GEOLOCATION_CACHE: Final[bool] = True

    # Steam API Settings
    STEAM_EXCLUDE_EMPTY: Final[bool] = False
    STEAM_SECURE_ONLY: Final[bool] = True

    # BattleMetrics Settings
    # Master switch gating every BattleMetrics API usage (server source,
    # A2S mod-list fallback, IP -> BattleMetrics ID resolution). Disabled by
    # default because the BattleMetrics API now requires a paid subscription
    # and is unusable without one. The user must opt in knowingly.
    BATTLEMETRICS_API_ENABLED: Final[bool] = False
    BATTLEMETRICS_MAX_SERVERS: Final[int] = 10000
    BATTLEMETRICS_EXCLUDE_OFFLINE: Final[bool] = False
    BATTLEMETRICS_SORT_BY: Final[str] = "rank"
    BATTLEMETRICS_REGION: Final[str] = ""

    # A2S Query Settings
    A2S_MAX_RETRIES: Final[int] = 1

    # Filter: Hide Modded Servers
    # When True, only vanilla servers (no mods) are shown in the browser.
    # Default is False: all servers are shown (transparency — the user can
    # see Mods: 0 / 3 / N/A in the table and decide).
    FILTER_MODDED_ENABLED: Final[bool] = False

    # General Settings
    PLAYER_NAME: Final[str] = "Survivor"
    LOG_LEVEL: Final[str] = "WARNING"
    LOG_REDACT_PATHS: Final[bool] = True  # Redact sensitive paths in logs
    EXTRA_LAUNCH_PARAMS: Final[str] = ""
    CUSTOM_ENV_VARS: Final[str] = ""
    AUDIO_LATENCY_MS: Final[int] = 0  # 0 = use system default
    DISABLE_STEAM_OVERLAY: Final[bool] = False
    SHOW_STEAM_OUTPUT: Final[bool] = False
    # First-run guide: if False, the welcome dialog has not been shown yet
    FIRST_RUN_GUIDE_SHOWN: Final[bool] = False
    # Display backend forced on the Steam client: auto, wayland or x11
    STEAM_DISPLAY_BACKEND: Final[str] = "auto"
    # Command prefixed to the Steam client launch (e.g. "gamescope -e --")
    STEAM_CLIENT_WRAPPER: Final[str] = ""
    AUDIO_PRESET: Final[str] = ""
    PIPEWIRE_LOW_LATENCY: Final[bool] = False
    PIPEWIRE_QUANTUM: Final[int] = 512  # Buffer size in samples (512 = 10.7ms @ 48kHz)

    # UI Options
    UI_OPTION_NOLAUNCHER: Final[bool] = True
    UI_OPTION_NOSPLASH: Final[bool] = True
    UI_OPTION_SKIPINTRO: Final[bool] = True
    # Show the explanatory dialog when cancelling after the current download
    UI_SHOW_CANCEL_AFTER_DOWNLOAD_DIALOG: Final[bool] = True
    # Ask to add a launched server to favorites ("Don't ask again" opt-out)
    UI_PROMPT_ADD_FAVORITE: Final[bool] = True

    # Performance Options
    PERF_OPTION_CPU_COUNT: Final[int] = 0  # Auto-detect
    PERF_OPTION_EXTHREADS: Final[int] = 7
    PERF_OPTION_MALLOC_SYSTEM: Final[bool] = False
    PERF_OPTION_WINXP: Final[bool] = False
    PERF_OPTION_NOLOGS: Final[bool] = False
    CLEAN_DAYZ_LOGS_ON_LAUNCH: Final[bool] = False

    # UI Performance Options
    UI_BATCH_PROCESSING: Final[bool] = (
        True  # Enable batch processing for large server lists
    )
    UI_BATCH_SIZE: Final[int] = 500  # Number of servers to process in each UI batch

    # Steam Settings
    USER_STEAM_ID: Final[str] = ""
    STEAM_PATH: Path = (
        Path()
    )  # Will be set after class definition (not Final due to late assignment)
    STEAMAPPS_PATH: Path = (
        Path()
    )  # Will be set after class definition (not Final due to late assignment)
    GAME_PATH: Path = (
        Path()
    )  # Will be set after class definition (empty means auto-detect, not Final due to late assignment)
    USE_DIRECT_LAUNCH: Final[bool] = True

    # API Keys
    BATTLEMETRICS_API_KEY: Final[str] = ""
    STEAM_API_KEY: Final[str] = ""

    # Mod Settings
    MOD_CACHE_ENABLED: Final[bool] = True
    MOD_CACHE_TTL: Final[int] = 7200  # 2 hours in seconds
    GAME_APP_ID: Final[str] = "221100"  # DayZ Steam AppID (default)
    # Experimental opt-in for editing Game AppID (defaults to DayZ). Kept here so
    # the UI and runtime share one source of truth for the flag's default.
    GAME_APP_ID_EDITABLE: Final[bool] = False

    # Validation Settings
    VALIDATE_MOD_FORMAT_ENABLED: Final[bool] = True
    VALIDATE_MOD_OPERATIONS_ENABLED: Final[bool] = True
    VERIFY_OWNERSHIP_ENABLED: Final[bool] = True

    # Window Settings
    MAIN_WINDOW_WIDTH: Final[int] = 1280
    MAIN_WINDOW_HEIGHT: Final[int] = 720
    MAIN_WINDOW_CENTERED: Final[bool] = True
    MAIN_WINDOW_MAXIMIZED: Final[bool] = False
    MAIN_WINDOW_MIN_WIDTH: Final[int] = 1280
    MAIN_WINDOW_MIN_HEIGHT: Final[int] = 720

    # About Settings
    ABOUT_WINDOW_MAX_WIDTH: Final[int] = 720
    ABOUT_WINDOW_MAX_HEIGHT: Final[int] = 720
    ABOUT_WINDOW_MIN_WIDTH: Final[int] = 720
    ABOUT_WINDOW_MIN_HEIGHT: Final[int] = 720

    # Window Geometry Persistence
    WINDOW_GEOMETRY_KEY: Final[str] = "window_geometry"
    WINDOW_STATE_KEY: Final[str] = "window_state"
    WINDOW_SCREEN_INDEX_KEY: Final[str] = "window_screen_index"

    SETTINGS_WINDOW_MAX_WIDTH: Final[int] = 720
    SETTINGS_WINDOW_MAX_HEIGHT: Final[int] = 720
    SETTINGS_WINDOW_MIN_WIDTH: Final[int] = 720
    SETTINGS_WINDOW_MIN_HEIGHT: Final[int] = 720

    # Dialog Size Constraints
    CLEANUP_UNUSED_MODS_DIALOG_WIDTH: Final[int] = 720
    CLEANUP_UNUSED_MODS_DIALOG_HEIGHT: Final[int] = 720

    # Widget Dimensions
    WIDGET_BUTTON_SMALL_SIZE: Final[int] = 24  # Small square buttons (icons)
    WIDGET_BUTTON_MEDIUM_SIZE: Final[int] = 32  # Medium square buttons
    WIDGET_TITLE_BAR_HEIGHT: Final[int] = 32  # Custom title bar height
    WIDGET_TITLE_BAR_BUTTON_SIZE: Final[int] = 32  # Title bar button size
    WIDGET_TITLE_BAR_ICON_SIZE: Final[int] = 16  # Title bar icon size
    WIDGET_TITLE_BAR_LAYOUT_MARGIN_LEFT: Final[int] = (
        8  # Left margin for title bar layout
    )
    WIDGET_TITLE_BAR_ICON_SPACING: Final[int] = 8  # Spacing between title bar icons
    WIDGET_FONT_FALLBACK_SIZE: Final[int] = 10  # Fallback font size

    # Panel Dimensions
    PANEL_LEFT_MIN_WIDTH: Final[int] = 250  # Left panel minimum width
    PANEL_LEFT_MAX_WIDTH: Final[int] = 350  # Left panel maximum width
    PANEL_RIGHT_MIN_WIDTH: Final[int] = 350  # Right panel minimum width
    PANEL_RIGHT_MAX_WIDTH: Final[int] = 450  # Right panel maximum width
    PANEL_SETTINGS_LEFT_WIDTH: Final[int] = (
        150  # Settings left panel width (categories)
    )
    PANEL_BOTTOM_HEIGHT: Final[int] = 100  # Bottom panel height (pagination/controls)

    # Support Links
    KO_FI_URL: Final[str] = "https://ko-fi.com/"  # Ko-fi support page
    PAYPAL_URL: Final[str] = "https://www.paypal.com/donate"  # PayPal donation page

    # Dialog Dimensions
    DIALOG_DIRECT_CONNECT_MIN_WIDTH: Final[int] = (
        350  # Direct connect dialog minimum width
    )
    DIALOG_LICENSE_BUTTON_MIN_HEIGHT: Final[int] = 30  # License button minimum height
    DIALOG_LICENSE_TEXT_MIN_HEIGHT: Final[int] = 300  # License text minimum height
    FORM_LAYOUT_VERTICAL_SPACING: Final[int] = 6  # Vertical spacing between form rows

    # Theme Settings
    USE_CUSTOM_TITLE_BAR: Final[bool] = False  # Use custom title bar instead of native
    SAVE_WINDOW_GEOMETRY: Final[bool] = True  # Save window geometry and state on close

    # Qt Platform Settings
    QT_PLATFORM: Final[str] = "auto"  # Qt platform: auto, xcb, wayland

    # Language Settings
    LANGUAGE: Final[str] = ""  # UI language code; empty = system default

    # Backup Settings
    CONFIG_BACKUP_ENABLED: Final[bool] = (
        True  # Enable automatic config backup before changes
    )
    CONFIG_BACKUP_COUNT: Final[int] = 5  # Number of backup files to keep

    # Operation Timeout Settings
    STEAM_ENSURE_RUNNING_TIMEOUT: Final[int] = (
        60  # Timeout for ensure_steam_running (seconds)
    )
    STEAM_LAUNCH_STABILIZATION_DELAY: Final[int] = (
        3  # Delay after Steam starts before issuing -applaunch (seconds)
    )
    MOD_DOWNLOAD_MAX_RETRIES: Final[int] = 3  # Maximum retries for mod downloads
    ASYNC_RUNTIME_DEFAULT_TIMEOUT: Final[int] = (
        30  # Default timeout for async operations
    )
    DIALOG_TASK_TIMEOUT: Final[int] = 30  # Timeout for dialog tasks (seconds)
    HTTP_REQUEST_TIMEOUT: Final[int] = 30  # Default HTTP request timeout (seconds)
    PROGRESS_MANAGER_TIMEOUT: Final[int] = 300  # Progress manager timeout (seconds)


# Set platform-specific defaults after class is fully defined
DefaultConfig.STEAM_PATH = DefaultConfig.get_default_steam_path()
DefaultConfig.STEAMAPPS_PATH = DefaultConfig.get_default_steamapps_path()
DefaultConfig.GAME_PATH = DefaultConfig.get_default_game_path()
