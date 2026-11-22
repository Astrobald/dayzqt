"""Centralized message constants for the DayZQt application.

This module contains common error messages to avoid duplication and ensure
consistency across the application.
"""


class ErrorMessages:
    """Centralized error messages."""

    # Steam-related errors
    STEAM_NOT_FOUND = (
        "Could not find Steam installation. Please install Steam and try again."
    )
    STEAM_NOT_RUNNING = "Steam is not running. Please start Steam and try again."
    STEAM_WORKSHOP_NOT_FOUND = (
        "Could not find workshop directory. Please ensure Steam is installed "
        "and you have subscribed to at least one Steam Workshop item."
    )

    # DayZ-related errors
    DAYZ_NOT_FOUND = (
        "Could not find DayZ game installation path. Please ensure "
        "DayZ is properly installed through Steam and try again."
    )
    DAYZ_PREREQUISITES_FAILED = (
        "DayZ prerequisites validation failed: {error}. "
        "To fix this, please ensure DayZ is properly installed via Steam "
        "and all required dependencies are available."
    )

    # Network/API errors
    NETWORK_ERROR = "Network connection failed. Please check your internet connection and try again."
    API_REQUEST_FAILED = "Failed to make request to {url}. Please try again later."
    API_KEY_INVALID = "Invalid API key. Please check your configuration and try again."

    # File/IO errors
    FILE_NOT_FOUND = "File not found: {path}. Please check the file path and try again."
    PERMISSION_DENIED = (
        "Permission denied accessing {path}. Please check file permissions."
    )
    DISK_FULL = "Disk full. Please free up space and try again."

    # Mod-related errors
    MOD_DOWNLOAD_FAILED = "Failed to download mod {mod_id}. Please try again."
    MOD_INSTALL_FAILED = "Failed to install mod {mod_id}. Please check available space."
    MOD_CORRUPTED = "Mod {mod_id} appears to be corrupted. Please re-download."

    # General errors
    UNKNOWN_ERROR = "An unexpected error occurred. Please check the logs for details."
    INVALID_INPUT = "Invalid input: {input}. Please provide valid values."
    OPERATION_CANCELLED = "Operation was cancelled by the user."
    OPERATION_TIMEOUT = "Operation timed out. Please try again."
