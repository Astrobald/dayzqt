"""Game Environment Builder Module.

This module provides a builder for game environment variables with centralized
validation and construction logic. It creates environment variables based on
user preferences and default configuration, covering audio, video, Wayland,
Steam overlay, and custom game-specific variables.

Classes:
    GameEnvironmentBuilder: Builds validated game environment variables
                             from preferences and configuration.

Note:
    Audio-related and standard variables are filtered by STANDARD_ENV_VARS whitelist.
    Custom variables (added via add_custom_vars) are included without whitelist
    filtering to allow game-specific variables like DXVK_ASYNC, VK_INSTANCE_LAYERS, etc.
    The builder supports audio presets (ALSA, PulseAudio, PipeWire), Wayland,
    and Steam overlay disabling. Per-device selection (AUDIODEV, PULSE_SINK)
    is not supported by Wine/Proton and must be done via system configuration.

"""

import re
import shlex
from typing import Any

from core.constants.env_vars import (
    LD_PRELOAD,
    PULSE_LATENCY_MSEC,
    SDL_AUDIODRIVER,
    STANDARD_ENV_VARS,  # Security allowlist
)
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

# Valid environment variable names: letters, digits, underscore; must not
# start with a digit. Keys are injected unquoted into Steam Launch Options,
# so anything else could corrupt or inject into that string.
_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class GameEnvironmentBuilder:
    """Builds validated game environment variables from preferences and configuration.

    This class centralizes the creation of game environment variables with security
    validation. It supports audio presets (ALSA, PulseAudio, PipeWire), Wayland,
    Steam overlay disabling, and integrates with both basic and advanced
    configuration.

    The builder validates all environment variables against STANDARD_ENV_VARS
    to prevent malicious injection, while supporting custom game environment strings
    for advanced users.
    """

    # Backend identifiers
    ALSA = "alsa"
    PULSEAUDIO = "pulseaudio"
    PIPEWIRE = "pipewire"

    # Environment variable constants
    SDL_AUDIODRIVER_VAR = SDL_AUDIODRIVER
    PULSE_LATENCY_VAR = PULSE_LATENCY_MSEC

    def __init__(self) -> None:
        """Initialize the game environment builder with an empty environment dict."""
        self.environment: dict[str, str] = {}
        self._custom_vars: set[str] = set()

    @classmethod
    def from_preferences(cls, preferences: dict[str, Any]) -> "GameEnvironmentBuilder":
        """Create a GameEnvironmentBuilder instance from user preferences.

        Args:
            preferences: User preferences dictionary with game settings

        Returns:
            Configured GameEnvironmentBuilder instance

        """
        builder = cls()

        # Get audio settings from preferences with defaults
        audio_preset = preferences.get("audio_preset", "")
        custom_audio_vars = preferences.get("custom_env_vars", "")
        enable_pulse_latency = preferences.get("enable_pulse_latency", False)
        try:
            audio_latency_ms = int(preferences.get("audio_latency_ms", 0))
        except (TypeError, ValueError):
            audio_latency_ms = 0
        disable_steam_overlay = preferences.get("disable_steam_overlay", False)

        # Apply audio preset if specified
        if audio_preset:
            builder.apply_preset(audio_preset)

        # Apply latency settings if enabled
        if enable_pulse_latency and audio_latency_ms > 0:
            builder.set_pulse_latency(audio_latency_ms)

        # Apply Steam overlay disabling if requested
        if disable_steam_overlay:
            builder.disable_steam_overlay()

        # Apply custom game environment variables
        if custom_audio_vars:
            builder.add_custom_vars(custom_audio_vars)

        return builder

    def apply_preset(self, preset: str) -> "GameEnvironmentBuilder":
        """Apply an audio preset (e.g., "alsa", "pulseaudio", "pipewire").

        Args:
            preset: Audio preset identifier

        Returns:
            Self instance for method chaining

        """
        if preset == self.ALSA:
            self.environment[self.SDL_AUDIODRIVER_VAR] = self.ALSA
        elif preset == self.PULSEAUDIO:
            self.environment[self.SDL_AUDIODRIVER_VAR] = self.PULSEAUDIO
        elif preset == self.PIPEWIRE:
            self.environment[self.SDL_AUDIODRIVER_VAR] = self.PIPEWIRE

        return self

    def set_pulse_latency(self, latency_ms: int) -> "GameEnvironmentBuilder":
        """Set PulseAudio latency.

        Args:
            latency_ms: Latency in milliseconds

        Returns:
            Self instance for method chaining

        """
        if latency_ms > 0:
            self.environment[self.PULSE_LATENCY_VAR] = str(latency_ms)
        return self

    def disable_steam_overlay(self) -> "GameEnvironmentBuilder":
        """Disable Steam overlay by setting LD_PRELOAD to empty string.

        Returns:
            Self instance for method chaining

        """
        # This disables the Steam overlay by unsetting the library
        self.environment[LD_PRELOAD] = ""  # Empty LD_PRELOAD disables overlay
        return self

    def add_custom_vars(self, custom_vars_str: str) -> "GameEnvironmentBuilder":
        """Add custom environment variables from string format.

        Custom variables are unrestricted (not filtered by whitelist) to allow
        users to add game-specific variables like DXVK_ASYNC, VK_INSTANCE_LAYERS, etc.

        Args:
            custom_vars_str: Space-separated string of KEY=VALUE pairs.
                Parsed with shlex: quoted values may contain spaces
                (e.g. MANGOHUD_CONFIG="fps, frametime").

        Returns:
            Self instance for method chaining

        """
        if not custom_vars_str:
            return self

        try:
            pairs = shlex.split(custom_vars_str)
        except ValueError as e:
            logger.warning(f"Malformed custom variables string ignored: {e}")
            return self

        for var_pair in pairs:
            if "=" in var_pair:
                key, cleaned_value = var_pair.split("=", 1)

                if not _ENV_KEY_RE.match(key):
                    logger.warning(
                        f"Custom variable key '{key}' rejected: "
                        "not a valid environment variable name"
                    )
                    continue

                dangerous = next(
                    (
                        char
                        for char in ["..", ";", "&", "|", "`", "$(", "${"]
                        if char in cleaned_value
                    ),
                    None,
                )
                if dangerous is not None:
                    logger.warning(
                        f"Custom variable '{key}' rejected: contains potentially "
                        f"dangerous character: {dangerous}"
                    )
                    continue

                # Normalize empty quoted strings to actual empty string
                # Both "" and '' represent an empty value
                if cleaned_value in ('""', "''"):
                    cleaned_value = ""

                self.environment[key] = cleaned_value
                self._custom_vars.add(key)
                logger.debug(
                    f"Added custom environment variable: {key}={cleaned_value}"
                )

        return self

    def set_var(self, key: str, value: str) -> "GameEnvironmentBuilder":
        """Set a specific environment variable with security validation.

        Args:
            key: Environment variable name
            value: Environment variable value

        Returns:
            Self instance for method chaining

        """
        if key in STANDARD_ENV_VARS:
            # Clean value: remove trailing quotes and whitespace
            cleaned_value = str(value).rstrip("\"'").strip()
            self.environment[key] = cleaned_value
            logger.debug(f"Set game environment variable: {key}={cleaned_value}")
        else:
            logger.warning(f"Variable '{key}' not in allowlist, skipping")

        return self

    def remove_var(self, key: str) -> "GameEnvironmentBuilder":
        """Remove a specific environment variable.

        Args:
            key: Environment variable name to remove

        Returns:
            Self instance for method chaining

        """
        if key in self.environment:
            del self.environment[key]
            logger.debug(f"Removed game environment variable: {key}")

        return self

    def build(self) -> dict[str, str]:
        """Build the final environment dictionary with security validation.

        Audio-related and standard variables are filtered by STANDARD_ENV_VARS whitelist.
        Custom variables (added via add_custom_vars) are included without whitelist filtering
        to allow game-specific variables like DXVK_ASYNC, VK_INSTANCE_LAYERS, etc.

        Returns:
            Dictionary of validated environment variables

        """
        validated_env = {}
        for key, value in self.environment.items():
            if key not in STANDARD_ENV_VARS and key not in self._custom_vars:
                logger.debug(f"Skipping non-allowed environment variable: {key}")
                continue
            if not self.validate_environment({key: value}):
                logger.warning(f"Skipping unsafe environment variable: {key}={value!r}")
                continue
            validated_env[key] = value

        return validated_env

    def build_for_display(self) -> str:
        """Build a display-friendly string representation of environment variables.

        Returns:
            Space-separated string of KEY=VALUE pairs for display/logging

        """
        env_pairs = []
        for key, value in self.build().items():
            env_pairs.append(f"{key}={shlex.quote(str(value))}")

        return " ".join(env_pairs)

    def get_supported_presets(self) -> list[str]:
        """Get list of supported audio presets.

        Returns:
            List of supported preset identifiers

        """
        return [self.ALSA, self.PULSEAUDIO, self.PIPEWIRE]

    @staticmethod
    def validate_environment(env_dict: dict[str, str]) -> bool:
        """Validate an environment dictionary for safety.

        Custom variables are allowed (not restricted to whitelist) but values
        are checked for potentially dangerous characters.

        Args:
            env_dict: Environment dictionary to validate

        Returns:
            True if the environment appears safe, False otherwise

        """
        dangerous_chars = ["..", ";", "&", "|", "`", "$(", "${"]
        for key, value in env_dict.items():
            if not key or not _ENV_KEY_RE.match(key):
                return False
            for char in dangerous_chars:
                if char in str(value):
                    return False
        return True
