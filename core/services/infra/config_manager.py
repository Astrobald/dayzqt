"""Configuration Manager Service.

This module provides configuration management for DayZQt, including
loading, saving, backup, and restoration of configuration files with auto-detected
paths.

Classes:
    ConfigManager: Manages application configuration storage, loading, saving,
                    backup, and restoration with auto-detected game and Steam paths.

Note:
    The ConfigManager implements the IConfigStore interface and provides automatic
    backup before saving, cleanup of old backups, and support for restoring from
    backup files.

"""

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from core.config.app_config import AppConfig
from core.config.default_config import DefaultConfig
from core.interfaces.infrastructure_interfaces import IConfigStore, IPathAutoDetector
from core.services.infra.secure_config_storage import SecureConfigStorage

# Create a module-level logger with safe sanitization
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class ConfigManager(IConfigStore):
    """Manages application configuration storage with backup and auto-detection.

    Provides loading, saving, backup, and restoration of configuration files.
    Supports automatic path detection for Steam and DayZ game directories.

    Attributes:
        config_path: Path to the configuration JSON file.
        _config: Cached configuration dictionary (lazy-loaded).
        path_auto_detector: Optional service for auto-detecting game and Steam paths.

    """

    def __init__(
        self,
        config_path: str | None = None,
        path_auto_detector: IPathAutoDetector | None = None,
    ) -> None:
        """Initialize the ConfigManager.

        Args:
            config_path: Path to the configuration JSON file. Uses AppConfig if None.
            path_auto_detector: Optional service to auto-detect game and Steam paths.

        """
        if config_path:
            self.config_path = Path(config_path)
        else:
            self.config_path = AppConfig.get_config_path()

        self._config: dict[str, Any] | None = None
        self.path_auto_detector = path_auto_detector

        # Initialize secure storage for sensitive values
        self._secure_storage = SecureConfigStorage(self.config_path.parent)

    @property
    def config(self) -> dict[str, Any]:
        """Provides lazy-loaded access to the application's configuration.

        The configuration is loaded from the file only when first accessed.

        Returns:
            Dict[str, Any]: The application's configuration dictionary.

        """
        if self._config is None:
            loaded = self.load_config()
            AppConfig.validate_config(loaded)
            self._config = loaded
        return self._config

    def load_config(self) -> dict[str, Any]:
        """Load the configuration from the JSON file specified by `config_path`.

        If the file doesn't exist, is empty, or contains invalid JSON, a minimal
        default configuration is created and saved. User config is merged with
        DefaultConfig values at runtime.

        Returns:
            Dict[str, Any]: The loaded configuration merged with defaults.

        """
        config: dict[str, Any] = {}

        # Check config existence once to avoid multiple filesystem calls
        config_exists = self.config_path.exists()

        # Load from the current config_path
        config_loaded = False
        if config_exists:
            try:
                # Validate config file size before loading
                from core.config.app_config import SecurityConfig

                file_size = self.config_path.stat().st_size
                if file_size > SecurityConfig.MAX_CONFIG_FILE_SIZE:
                    logger.error(
                        f"Config file too large ({file_size} bytes > {SecurityConfig.MAX_CONFIG_FILE_SIZE} bytes). "
                        f"Creating minimal default config."
                    )
                    config = self._create_default_config()
                    self.save_config(config)
                else:
                    with open(self.config_path, encoding="utf-8") as f:
                        raw_config = json.load(f)
                        if not isinstance(raw_config, dict):
                            raise ValueError(
                                "Configuration root must be a JSON object, "
                                f"got {type(raw_config).__name__}"
                            )
                        has_lowercase_keys = any(k != k.upper() for k in raw_config)
                        config = {k.upper(): v for k, v in raw_config.items()}

                    if has_lowercase_keys:
                        logger.info("Migrating configuration keys to uppercase...")
                        self._migrate_config(config)
                    config_loaded = True
            except (OSError, ValueError) as e:
                logger.error(
                    f"Failed to load configuration from {self.config_path}: {e}. Creating a minimal default one."
                )
                config = self._create_default_config()
                self.save_config(config)

        # If still no config (file missing or invalid), create minimal default
        if not config and not config_loaded:
            logger.warning(
                "Configuration file not found or invalid. Creating a new minimal one."
            )
            config = self._create_default_config()
            self.save_config(config)

        # If steamapps_path is not set, use the default Steam location from AppConfig
        if not config.get("STEAMAPPS_PATH"):
            default_path = AppConfig.get_steamapps_dir()
            logger.info(f"STEAMAPPS_PATH not set, using default: {default_path}")
            config["STEAMAPPS_PATH"] = str(default_path)

        if "STEAM_USERNAME" not in config:
            config["STEAM_USERNAME"] = None

        # Load API keys from secure storage. None marks "not read": it must
        # never be treated as an explicit clear, so a failed secure read
        # cannot cause save_config() to delete a stored secret.
        steam_api_key = self._secure_storage.get_secure_value("steam_api_key")
        config["STEAM_API_KEY"] = steam_api_key if steam_api_key else None

        battlemetrics_api_key = self._secure_storage.get_secure_value(
            "battlemetrics_api_key"
        )
        config["BATTLEMETRICS_API_KEY"] = (
            battlemetrics_api_key if battlemetrics_api_key else None
        )

        # Merge with DefaultConfig values - user config takes precedence
        defaults = DefaultConfig.get_all_defaults()
        for key, default_value in defaults.items():
            if key not in config:
                config[key] = default_value

        return config

    def _migrate_config(self, config: dict[str, Any]) -> None:
        """Migrates configuration from lowercase keys to uppercase keys.

        Saves the migrated configuration to disk to ensure future loads
        use the normalized format.

        Args:
            config: The normalized configuration dictionary (already uppercase keys).

        """
        try:
            self.save_config(config)
            logger.info("Configuration migration completed successfully")
        except OSError as e:
            logger.error(f"Failed to save migrated configuration: {e}")

    def validate_config(self, config: dict[str, Any]) -> bool:
        """Validate the configuration dictionary before saving.

        Performs basic validation to ensure the configuration is valid
        and can be safely saved. Logs warnings for invalid values but
        does not prevent saving.

        Args:
            config (Dict[str, Any]): The configuration dictionary to validate.

        Returns:
            bool: True if configuration is valid, False otherwise.

        """
        if not config:
            logger.error("Configuration must be provided")
            return False

        # Validate path fields
        for field in DefaultConfig.PATH_FIELDS:
            value = config.get(field)
            if value is not None and not isinstance(value, (str, Path)):
                logger.warning(
                    f"Invalid type for {field}: expected str or Path, got {type(value)}"
                )

        # Validate integer fields
        int_fields = [
            "SERVER_PAGE_SIZE",
            "SERVER_MAX_PAGES",
            "SERVER_MAX_DISPLAYED",
            "BATTLEMETRICS_API_TIMEOUT",
            "STEAM_API_TIMEOUT",
            "AUDIO_LATENCY_MS",
            "MAIN_WINDOW_WIDTH",
            "MAIN_WINDOW_HEIGHT",
        ]
        for field in int_fields:
            value = config.get(field)
            if value is not None and not isinstance(value, int):
                logger.warning(
                    f"Invalid type for {field}: expected int, got {type(value)}"
                )

        # Validate boolean fields
        bool_fields = [
            "SERVER_CACHE_ENABLED",
            "AUTO_REFRESH_ENABLED",
            "DISABLE_STEAM_OVERLAY",
            "SHOW_STEAM_OUTPUT",
        ]
        for field in bool_fields:
            value = config.get(field)
            if value is not None and not isinstance(value, bool):
                logger.warning(
                    f"Invalid type for {field}: expected bool, got {type(value)}"
                )

        return True

    def save_config(self, config: dict[str, Any]) -> bool:
        """Save the provided configuration dictionary to the JSON file.

        Only saves values that differ from DefaultConfig to keep the file minimal.

        Args:
            config (Dict[str, Any]): The configuration dictionary to save.

        Returns:
            True if the configuration was written successfully, False otherwise.

        """
        # Validate configuration before saving
        self.validate_config(config)

        # Extract and securely store API keys
        # Use uppercase keys to match normalized config
        api_keys = ["STEAM_API_KEY", "BATTLEMETRICS_API_KEY"]
        config_to_save = config.copy()

        for key in api_keys:
            if key in config:
                value = config[key]
                # Convert to lowercase for secure storage (consistent naming)
                secure_key = key.lower()
                try:
                    if value:
                        # Store securely
                        self._secure_storage.store_secure_value(secure_key, value)
                    elif isinstance(value, str) and not value:
                        # Only an explicit empty string means "user cleared the
                        # key"; None means the value was never read successfully
                        # and the stored secret must be preserved.
                        self._secure_storage.delete_secure_value(secure_key)
                except (OSError, RuntimeError, ValueError, TypeError) as e:
                    # Secure storage failures must surface as a failed save,
                    # not an exception escaping save_config().
                    logger.error(f"Failed to store secure value for {key}: {e}")
                    return False
                # Remove from plain text config
                config_to_save.pop(key, None)

        # Get default values to filter out unchanged values
        defaults = DefaultConfig.get_all_defaults()

        # Only save values that differ from defaults or are essential fields
        essential_fields = [
            "GAME_PATH",
            "STEAM_PATH",
            "STEAMAPPS_PATH",
            "MODS",
            "STEAM_USERNAME",
        ]
        minimal_config: dict[str, Any] = {}

        for key, value in config_to_save.items():
            # Always save essential fields
            if (
                key in essential_fields
                or (key in defaults and value != defaults[key])
                or key not in defaults
            ):
                minimal_config[key] = value

        # Ensure all Path objects are converted to strings before serialization
        import pathlib

        def _prepare_json(data: Any) -> Any:
            if isinstance(data, dict):
                return {k: _prepare_json(v) for k, v in data.items()}
            elif isinstance(data, list):
                return [_prepare_json(v) for v in data]
            elif isinstance(data, pathlib.Path):
                return str(data)
            return data

        minimal_config = _prepare_json(minimal_config)

        # Force all keys to uppercase before saving
        minimal_config = {k.upper(): v for k, v in minimal_config.items()}

        # Backup the current configuration before saving
        if DefaultConfig.CONFIG_BACKUP_ENABLED:
            self._backup_config()

        try:
            temp_path = self.config_path.with_name(self.config_path.name + ".tmp")
            with open(temp_path, "w", encoding="utf-8") as f:
                json.dump(minimal_config, f, indent=2)
            temp_path.replace(self.config_path)
            logger.info(f"Configuration saved to {self.config_path}")
            return True
        except OSError as e:
            logger.error(f"Failed to save configuration to {self.config_path}: {e}")
            return False

    def _backup_config(self) -> None:
        """Create a backup of the current configuration file with a timestamp.

        Also cleans up old backups to keep only the specified number.
        """
        if not self.config_path.exists():
            logger.debug("No configuration file to backup")
            return

        try:
            # Create backup directory if it doesn't exist
            backup_dir = self.config_path.parent / "config_backups"
            backup_dir.mkdir(exist_ok=True)

            # Create backup filename with timestamp
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup_filename = f"config_{timestamp}.json"
            backup_path = backup_dir / backup_filename

            # Copy the current config to backup
            shutil.copy2(self.config_path, backup_path)
            logger.info(f"Configuration backed up to {backup_path}")

            # Clean up old backups
            self._cleanup_old_backups(backup_dir)

        except OSError as e:
            logger.warning(f"Failed to backup configuration: {e}")

    def _cleanup_old_backups(self, backup_dir: Path) -> None:
        """Remove old backup files, keeping only the most recent ones.

        Args:
            backup_dir (Path): Directory containing backup files.

        """
        try:
            # Get all backup files sorted by modification time (newest first)
            backup_files = sorted(
                backup_dir.glob("config_*.json"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )

            # Remove old backups beyond the specified count
            max_backups = DefaultConfig.CONFIG_BACKUP_COUNT
            for old_backup in backup_files[max_backups:]:
                old_backup.unlink()
                logger.debug(f"Removed old backup: {old_backup}")

        except OSError as e:
            logger.warning(f"Failed to cleanup old backups: {e}")

    def restore_backup(self, backup_filename: str) -> bool:
        """Restores a configuration from a backup file.

        Args:
            backup_filename (str): Name of the backup file to restore (e.g., "config_20260423_123456.json").

        Returns:
            bool: True if restoration was successful, False otherwise.

        """
        if Path(backup_filename).name != backup_filename:
            logger.error(f"Invalid backup filename: {backup_filename}")
            return False

        backup_dir = self.config_path.parent / "config_backups"
        backup_path = backup_dir / backup_filename

        if not backup_path.exists():
            logger.error(f"Backup file not found: {backup_path}")
            return False

        try:
            # Validate the backup file is a valid JSON config object
            with open(backup_path, encoding="utf-8") as f:
                backup_data = json.load(f)
            if not isinstance(backup_data, dict):
                logger.error(
                    f"Backup file {backup_path} does not contain a JSON object"
                )
                return False

            # Backup the current config before restoring
            if self.config_path.exists():
                self._backup_config()

            # Copy the backup to the main config file
            shutil.copy2(backup_path, self.config_path)

            # Reload the configuration
            self._config = None
            _ = self.config  # Trigger reload

            logger.info(f"Configuration restored from {backup_path}")
            return True

        except (json.JSONDecodeError, OSError) as e:
            logger.error(f"Failed to restore backup from {backup_path}: {e}")
            return False

    def list_backups(self) -> list[str]:
        """List all available backup files sorted by date (newest first).

        Returns:
            list[str]: List of backup filenames.

        """
        backup_dir = self.config_path.parent / "config_backups"
        if not backup_dir.exists():
            return []

        try:
            backup_files = sorted(
                backup_dir.glob("config_*.json"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            return [f.name for f in backup_files]
        except OSError as e:
            logger.warning(f"Failed to list backups: {e}")
            return []

    def save_steam_username(self, username: str) -> None:
        """Save only the Steam username to the configuration file."""
        current_config = self.load_config()
        current_config["STEAM_USERNAME"] = username
        self.save_config(current_config)

    def _create_default_config(self) -> dict[str, Any]:
        """Create a minimal default configuration dictionary.

        Only includes essential fields that must be persisted (paths, username, mods).
        All other values use defaults from DefaultConfig at runtime.

        Returns:
            Dict[str, Any]: A dictionary representing the minimal default configuration.

        """
        logger.info("Creating minimal default configuration.")

        # Start with minimal configuration - only fields that must be persisted
        config: dict[str, Any] = {
            "GAME_PATH": None,
            "STEAM_PATH": None,
            "STEAMAPPS_PATH": None,
            "MODS": [],
            # API keys stored securely, not in plain text
            "STEAM_USERNAME": None,  # Steam username for mod downloads (not password)
        }

        # Auto-detect paths if available
        if self.path_auto_detector:
            steam_path = self.path_auto_detector.find_steam_path()
            if steam_path:
                config["STEAM_PATH"] = str(steam_path)
                game_path = self.path_auto_detector.find_dayz_path(steam_path)
                if game_path:
                    config["GAME_PATH"] = str(game_path)

        return config
