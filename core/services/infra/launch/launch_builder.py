"""Game Launch Builder - Build launch command parameters.

This module handles the construction of launch command parameters:
- Mod string building and symlink creation
- Player name and preferences extraction
- Audio environment and performance options
- Game environment building
"""

from typing import Any

from core.config.default_config import DefaultConfig
from core.utils.game_environment_builder import GameEnvironmentBuilder
from core.utils.preference_values import pref_int
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class LaunchBuilder:
    """Build launch command parameters."""

    def __init__(
        self,
        mod_file_system: Any,
        preferences: Any,
    ):
        """Initialize the LaunchBuilder."""
        self.mod_file_system = mod_file_system
        self.preferences = preferences

    def build_launch_command(
        self,
        server_data: dict[str, Any],
        mod_ids: list[str],
    ) -> dict[str, Any]:
        """Build launch command parameters."""
        logger.info("Building launch command...")
        logger.info(f"Server data keys: {list(server_data.keys())}")
        logger.info(f"Processing {len(mod_ids)} mods for launch command")

        mod_string = ""
        # A reused server_data dict must not leak the previous build's
        # temp mods file into this launch's parameters.
        server_data.pop("mods_file_path", None)
        if mod_ids:
            if not self.mod_file_system:
                raise RuntimeError(
                    "Mod file system unavailable for building the launch command"
                )
            workshop_base_path = server_data.get("workshop_base_path")
            dayz_game_path = server_data.get("dayz_game_path")
            logger.debug("Workshop and DayZ paths resolved for mod symlinks")

            if not (workshop_base_path and dayz_game_path):
                raise RuntimeError(
                    "Missing paths for mod symlinks: "
                    f"workshop={workshop_base_path}, dayz={dayz_game_path}"
                )

            try:
                logger.info("Creating mod symlinks...")
                symlink_result = self.mod_file_system.create_mod_symlinks(
                    dayz_game_path, workshop_base_path, mod_ids
                )
                if not isinstance(symlink_result, dict):
                    raise RuntimeError(
                        "create_mod_symlinks returned an invalid result: "
                        f"{type(symlink_result).__name__}"
                    )
                if not symlink_result.get("success", False):
                    failed = symlink_result.get("failed", [])
                    logger.error(
                        f"Failed to create symlinks for {len(failed)} mods: {failed}"
                    )
                    raise RuntimeError(
                        f"Symlink creation failed for {len(failed)} mods"
                    )
                logger.info("Mod symlinks created successfully")

                missing_mods = symlink_result.get("missing", [])
                if missing_mods is not None and not isinstance(missing_mods, list):
                    raise RuntimeError(
                        "Invalid 'missing' value in create_mod_symlinks result: "
                        f"{missing_mods!r}"
                    )
                if missing_mods:
                    # Launching with a partial -mod= set would kick or
                    # black-screen; fail preparation instead of warning.
                    logger.error(
                        f"Mod source folders missing for {len(missing_mods)} "
                        f"mods: {missing_mods[:10]}"
                    )
                    raise RuntimeError(
                        f"Mod source folders missing for {len(missing_mods)} mods: "
                        f"{list(missing_mods)[:10]}"
                    )

                logger.info("Building mod string...")
                from core.services.infra.launch.launch_components import (
                    build_mod_parameter,
                )

                mod_list = self.mod_file_system.build_mod_string(
                    mod_ids, dayz_game_path, workshop_base_path
                )
                if not isinstance(mod_list, str):
                    raise RuntimeError(
                        "build_mod_string returned an invalid result: "
                        f"{type(mod_list).__name__}"
                    )
                mod_string, mods_file_path = build_mod_parameter(
                    mod_list, len(mod_ids), logger
                )

                logger.info(f"Mod string built successfully: {len(mod_string)} chars")

                if mods_file_path:
                    server_data["mods_file_path"] = mods_file_path

            except (OSError, RuntimeError) as e:
                logger.error(f"Failed to build mod string: {e}")
                logger.error(f"Mod IDs: {mod_ids[:5]}...")
                raise

        player_name = self.preferences.get("player_name", "Survivor")

        ui_options = {
            "nolauncher": self.preferences.get("ui_option_nolauncher", False),
            "nosplash": self.preferences.get("ui_option_nosplash", False),
            "skipintro": self.preferences.get("ui_option_skipintro", True),
        }

        performance_options = {
            "cpu_count": pref_int(self.preferences, "perf_option_cpu_count", 0),
            "exthreads": pref_int(self.preferences, "perf_option_exthreads", 0),
            "malloc_system": self.preferences.get("perf_option_malloc_system", ""),
            "winxp": self.preferences.get("perf_option_winxp", False),
            "nologs": self.preferences.get("perf_option_nologs", False),
        }

        extra_params = self.preferences.get("extra_launch_params", "")

        audio_preset = self.preferences.get("audio_preset", "")
        custom_audio_vars = self.preferences.get("custom_env_vars", "")
        launch_wrapper_command = self.preferences.get("launch_wrapper_command", "")

        default_config_instance = DefaultConfig()
        prefs = {
            "audio_preset": audio_preset,
            "custom_env_vars": custom_audio_vars,
            "enable_pulse_latency": self.preferences.get("enable_pulse_latency", False),
            "audio_latency_ms": pref_int(self.preferences, "audio_latency_ms", 0),
            "disable_steam_overlay": self.preferences.get(
                "disable_steam_overlay", False
            ),
            "pipewire_low_latency": self.preferences.get("pipewire_low_latency", False),
            "pipewire_quantum": pref_int(
                self.preferences,
                "pipewire_quantum",
                default_config_instance.PIPEWIRE_QUANTUM,
            ),
        }
        builder = GameEnvironmentBuilder.from_preferences(prefs)
        audio_env_dict = builder.build()
        # Only apply PipeWire low latency when PipeWire is the active backend.
        # The preference may still be True from a previous PipeWire configuration
        # even after switching to ALSA/PulseAudio.
        audio_preset = prefs.get("audio_preset", "")
        pipewire_low_latency = (
            prefs.get("pipewire_low_latency", False) and audio_preset == "pipewire"
        )
        pipewire_quantum = prefs.get(
            "pipewire_quantum", default_config_instance.PIPEWIRE_QUANTUM
        )

        preset = prefs.get("audio_preset") or "Default (System)"
        sdl_audio = audio_env_dict.get("SDL_AUDIODRIVER", "unset (SDL auto-detect)")
        logger.info(
            f"Audio preset: {preset} | SDL_AUDIODRIVER={sdl_audio} | "
            f"PipeWire low-latency={pipewire_low_latency}, quantum={pipewire_quantum}"
        )

        server_ip = server_data.get("server_ip") or server_data.get("ip")
        server_port = server_data.get("server_port") or server_data.get("port")
        if not server_ip or not server_port:
            raise RuntimeError(
                "Missing server address in launch parameters: "
                f"ip={server_ip}, port={server_port}"
            )

        return {
            "ip": server_ip,
            "port": server_port,
            "password": server_data.get("server_password"),
            "mod_string": mod_string,
            "final_mod_ids": mod_ids,
            "player_name": player_name,
            "ui_options": ui_options,
            "performance_options": performance_options,
            "extra_params": extra_params,
            "audio_env_dict": audio_env_dict,
            "pipewire_low_latency": pipewire_low_latency,
            "pipewire_quantum": pipewire_quantum,
            "launch_wrapper_command": launch_wrapper_command,
            "mods_file_path": server_data.get("mods_file_path"),
        }
