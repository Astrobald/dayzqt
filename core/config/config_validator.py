"""Configuration dictionary validation for DayZQt.

This module validates the configuration dictionary for data types, path safety,
and value constraints before it is applied by the application.

Classes:
    ConfigValidator: Validates configuration dictionaries.
"""

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from core.utils.exceptions import ConfigError


class ConfigValidator:
    """Validate configuration dictionaries for consistency and correctness.

    Validation covers data types, path safety (absolute paths, no traversal,
    existing directories only), theme name format, and numeric bounds. All
    errors found are accumulated and reported together.

    """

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
        config = {str(k).upper(): v for k, v in config.items()}

        errors: list[str] = []

        # Path fields that should be strings or Path objects
        # Use DefaultConfig.PATH_FIELDS as the source of truth. Imported
        # lazily: importing default_config probes the Steam installation,
        # so merely importing this module must not trigger it.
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
        """Validate that the configured path fields are safe absolute paths."""
        from core.config.app_config import sanitize_path_for_error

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

                # Check raw value BEFORE resolution to catch ".." patterns that
                # get normalized away.
                if ".." in str(p):
                    errors.append(
                        f"Field '{field}' contains path traversal (..) which is not allowed"
                    )

                # Always resolve the path to catch traversal attempts, even for
                # non-existent paths.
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
        """Validate that the configured string fields are non-empty strings."""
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
        from core.config.app_config import SecurityConfig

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
        """Validate that the configured list fields are lists."""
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
        """Validate that the configured numeric fields are positive integers."""
        for field, expected_type in numeric_fields.items():
            if field in config and config[field] is not None:
                if isinstance(config[field], bool) or not isinstance(
                    config[field], expected_type
                ):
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
