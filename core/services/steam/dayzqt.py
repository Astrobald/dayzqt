"""DayZQt Module.

This module provides a service for launching the DayZ game client via Steam.
It handles various launch methods, parameter validation, and file integrity
verification.

Classes:
    DayZQt: Service for managing DayZ game launching.

Note:
    The service supports both direct subprocess calls to Steam and steam:// URL
    protocol methods, with validation for launch parameters and UI/performance options.

"""

import asyncio
import ipaddress
import logging
import re
import shlex
import subprocess
import urllib.parse
from collections.abc import Callable
from typing import Any

from core.config.default_config import DefaultConfig
from core.constants.env_vars import (
    GDK_BACKEND,
    QT_QPA_PLATFORM,
    SDL_VIDEODRIVER,
)
from core.interfaces.infrastructure_interfaces import (
    IDayZQt,
    IExternalLinkService,
    IPreferencesController,
)
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.utils.display_detection import is_wayland_session
from core.utils.game_app_id import get_game_app_id


def _raise_if_cancelled(is_cancelled: Callable[[], bool] | None) -> None:
    """Abort the launch when the caller cancelled it while Steam started."""
    if is_cancelled is not None and is_cancelled():
        raise RuntimeError("Launch cancelled by user")


class DayZQt(IDayZQt):
    """Service for managing DayZ game launching via Steam.

    Handles various launch methods including direct subprocess calls and
    steam:// URL protocol. Validates launch parameters, UI options, and
    performance options. Supports file integrity verification via Steam.

    Attributes:
        external_link_service: Service to open URLs externally.
        steam_integration_service: Service to interact with Steam.
        preferences_controller: Controller for user preferences.

    """

    def __init__(
        self,
        external_link_service: IExternalLinkService,
        steam_integration_service: ISteamIntegrationService,
        preferences_controller: IPreferencesController,
    ):
        """Initialize the DayZQt with necessary services.

        Args:
            external_link_service (IExternalLinkService): Service to open URLs externally.
            steam_integration_service (ISteamIntegrationService): Service to interact with Steam.
            preferences_controller (IPreferencesController): Controller for user preferences.

        """
        self.external_link_service = external_link_service
        self.steam_integration_service = steam_integration_service
        self.preferences_controller = preferences_controller

    @staticmethod
    def _validate_launch_params(ip: str, port: str, player_name: str) -> None:
        """Validate launch parameters with support for IPv4, IPv6, and domains.

        Args:
            ip: Server IP address or domain name
            port: Server port
            player_name: Player name

        Raises:
            ValueError: If any parameter is invalid

        """
        if not ip:
            raise ValueError("IP address or domain cannot be empty")

        # Improved validation for IPv4, IPv6, and domains
        ipv4_pattern = r"^(\d{1,3}\.){3}\d{1,3}$"
        # Domain name pattern (RFC 1035/1123)
        domain_pattern = (
            r"^([a-zA-Z0-9]([a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,}$"
        )

        is_valid_ip = False

        # Check IPv4
        if re.match(ipv4_pattern, ip):
            for octet in ip.split("."):
                if not 0 <= int(octet) <= 255:
                    raise ValueError(f"Invalid IPv4 octet: {octet}")
            is_valid_ip = True
        # Check IPv6 (a colon can only belong to an IPv6 literal)
        elif ":" in ip:
            try:
                ipaddress.ip_address(ip)
                is_valid_ip = True
            except ValueError:
                pass
        # Check domain name or localhost
        elif re.match(domain_pattern, ip) or ip == "localhost":
            is_valid_ip = True

        if not is_valid_ip:
            raise ValueError(f"Invalid server address format: {ip}")

        # Validate port
        try:
            port_int = int(port)
            if not 1 <= port_int <= 65535:
                raise ValueError(f"Port must be between 1 and 65535: {port}")
        except ValueError:
            raise ValueError(f"Invalid port number: {port}") from None

        # Validate player name
        if not player_name:
            raise ValueError("Player name cannot be empty")

    @staticmethod
    def _validate_ui_options(ui_options: dict[str, Any] | None) -> dict[str, bool]:
        """Validate and normalize UI options.

        Args:
            ui_options: UI options dictionary

        Returns:
            Normalized UI options with defaults applied

        """
        if not ui_options:
            return {}

        normalized = {}
        valid_keys = ["nolauncher", "nosplash", "skipintro"]

        for key, value in ui_options.items():
            if key not in valid_keys:
                logging.warning("Unknown UI option: %s, ignoring", key)
                continue
            if not isinstance(value, bool):
                logging.warning(
                    "Invalid type for UI option %s: %s, ignoring",
                    key,
                    type(value).__name__,
                )
                continue
            normalized[key] = value

        return normalized

    @staticmethod
    def _validate_performance_options(
        performance_options: dict[str, Any] | None,
    ) -> dict[str, Any]:
        """Validate and normalize performance options.

        Args:
            performance_options: Performance options dictionary

        Returns:
            Normalized performance options with defaults applied

        """
        if not performance_options:
            return {}

        normalized = {}
        valid_keys = [
            "cpu_count",
            "exthreads",
            "malloc_system",
            "winxp",
            "nologs",
        ]

        for key, value in performance_options.items():
            if key not in valid_keys:
                logging.warning("Unknown performance option: %s, ignoring", key)
                continue

            if key in ["cpu_count", "exthreads"]:
                if not isinstance(value, int) or value < 0:
                    logging.warning(
                        "Performance option %s must be non-negative integer, got %s, ignoring",
                        key,
                        value,
                    )
                    continue
            elif key in ["malloc_system", "winxp", "nologs"] and not isinstance(
                value, bool
            ):
                logging.warning(
                    "Performance option %s must be boolean, got %s, ignoring",
                    key,
                    type(value),
                )
                continue

            normalized[key] = value

        return normalized

    async def launch_dayz(
        self,
        ip: str,
        port: str,
        mod_string: str,
        player_name: str,
        ui_options: dict[str, bool] | None = None,
        performance_options: dict[str, Any] | None = None,
        extra_params: str = "",
        password: str = "",
        is_cancelled: Callable[[], bool] | None = None,
    ) -> None:
        """Launch DayZ. Tries to use direct subprocess call to Steam first to avoid.

        confirmation dialogs, if enabled in preferences. Falls back to steam:// URL if that fails.

        Environment variables are NOT injected here: they are applied through
        the per-app Launch Options in localconfig.vdf (see
        SteamLaunchOptionsService), which Steam expands via /bin/sh at game
        startup.
        """
        # Validate input parameters
        DayZQt._validate_launch_params(ip, port, player_name)

        # Validate and normalize options
        ui_options = DayZQt._validate_ui_options(ui_options)
        performance_options = DayZQt._validate_performance_options(performance_options)

        game_app_id = get_game_app_id(self.preferences_controller)

        # DayZ accepts ``?password=`` in the connect target for
        # password-protected servers. The value is kept raw: the steam://
        # URL encoding and the subprocess argv already protect it, and
        # DayZ does not URL-decode it a second time.
        connect_target = f"{ip}:{port}"
        if password:
            connect_target += f"?password={password}"

        # Build parameter list once (DRY optimization)
        params = DayZQt._build_launch_params(
            connect_target,
            mod_string,
            player_name,
            ui_options,
            performance_options,
            extra_params,
        )

        # Check user preference for direct launch
        use_direct_launch = self.preferences_controller.get(
            "use_direct_launch", DefaultConfig.USE_DIRECT_LAUNCH
        )

        _raise_if_cancelled(is_cancelled)

        if use_direct_launch:
            # Try launching via subprocess (direct Steam executable)
            if await self._launch_via_subprocess(game_app_id, params, is_cancelled):
                return
        else:
            logging.info("Direct launch disabled by user preference.")

        # Fallback to URL method. Environment variables are unaffected: they
        # live in the per-app Launch Options (localconfig.vdf), which Steam
        # applies regardless of the launch trigger. A Steam client wrapper
        # (gamescope) cannot be applied through the URL scheme though.
        logging.info("Falling back to URL launch method...")
        if self.preferences_controller.get(
            "steam_client_wrapper", DefaultConfig.STEAM_CLIENT_WRAPPER
        ):
            logging.warning(
                "URL launch fallback: the Steam client wrapper is not applied "
                "when launching via steam:// URL."
            )
        launch_url = DayZQt._build_steam_url_from_params(game_app_id, params)

        _raise_if_cancelled(is_cancelled)

        try:
            # Never log the server password: rebuild the launch parameters
            # from a bare ``ip:port`` connect target so the secret has no
            # dataflow into the log, and mask ``?password=`` values that
            # may come from extra_params.
            log_params = DayZQt._mask_password_in_params(
                DayZQt._build_launch_params(
                    f"{ip}:{port}",
                    mod_string,
                    player_name,
                    ui_options,
                    performance_options,
                    extra_params,
                )
            )
            log_url = DayZQt._build_steam_url_from_params(game_app_id, log_params)
            logging.info("Launching DayZ with URL: %s", log_url)
            self.external_link_service.open_url(launch_url)
            logging.info("Steam launch URL opened successfully.")
        except (OSError, RuntimeError, ValueError) as e:
            raise RuntimeError(f"Failed to launch DayZ via Steam URL: {e}") from e

    async def _launch_via_subprocess(
        self,
        app_id: str,
        params: list[str],
        is_cancelled: Callable[[], bool] | None = None,
    ) -> bool:
        """Attempt to launch the game by calling the Steam executable directly.

        This avoids the security confirmation dialog on some systems.

        Args:
            app_id: Steam application ID
            params: Launch parameters
            is_cancelled: Optional predicate; when it returns True before
                the command is issued, the launch aborts.

        Returns:
            True if launch command was issued successfully, False otherwise.
            Note: This only verifies the command was issued, not that DayZ actually started.

        """
        steam_exe = await self.steam_integration_service.find_steam_executable()
        if not steam_exe:
            logging.warning("Could not find Steam executable for direct launch.")
            return False

        is_steam_running = await self.steam_integration_service.is_steam_running()
        if not is_steam_running:
            logging.info("Steam client not running, ensuring it is started...")
            is_steam_running = (
                await self.steam_integration_service.ensure_steam_running(timeout=60)
            )
            if not is_steam_running:
                logging.warning("Steam client could not be started.")
                return False

            logging.info(
                "Steam started. Waiting %ds for full initialization before launch...",
                DefaultConfig.STEAM_LAUNCH_STABILIZATION_DELAY,
            )
            await asyncio.sleep(DefaultConfig.STEAM_LAUNCH_STABILIZATION_DELAY)

        is_connected = await self.steam_integration_service.is_steam_connected()
        logging.info(
            "Steam client status: running=%s, connected=%s",
            is_steam_running,
            is_connected,
        )

        if steam_exe == "flatpak":
            cmd = [
                "flatpak",
                "run",
                *self._flatpak_display_env_args(),
                "com.valvesoftware.Steam",
                "-applaunch",
                app_id,
                *params,
            ]
        else:
            cmd = [str(steam_exe), "-applaunch", app_id, *params]

        # Last checkpoint before issuing the command: a Stop pressed
        # during the Steam-startup awaits above must not start the game.
        _raise_if_cancelled(is_cancelled)

        try:
            logging.info(
                "Launching DayZ via direct Steam command: %s",
                DayZQt._mask_password_in_params(cmd),
            )
            # Use Popen to not block the launcher
            # start_new_session=True ensures the process is detached on Unix
            process = subprocess.Popen(  # pylint: disable=consider-using-with  # Detached process - must not be killed by context manager exit
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )

            # Verify the process was created successfully
            if process.poll() is None:
                logging.info(
                    "Direct Steam launch command issued successfully. Process ID: %s",
                    process.pid,
                )
                return True
            else:
                # Process exited immediately - likely an error
                logging.error(
                    "Steam process exited immediately with code %s. Command: %s",
                    process.returncode,
                    DayZQt._mask_password_in_params(cmd),
                )
                return False

        except (OSError, RuntimeError, ValueError) as e:
            logging.error("Failed to launch via subprocess: %s", e)
            return False

    @staticmethod
    def _build_launch_params(
        connect_target: str,
        mod_string: str,
        player_name: str,
        ui_options: dict[str, bool] | None = None,
        performance_options: dict[str, Any] | None = None,
        extra_params: str = "",
    ) -> list[str]:
        """Construct the list of launch parameters."""
        params = [f"-connect={connect_target}"]

        # Add UI options
        ui_opts = ui_options or {}
        if ui_opts.get("nolauncher", DefaultConfig.UI_OPTION_NOLAUNCHER):
            params.append("-nolauncher")
        if ui_opts.get("nosplash", DefaultConfig.UI_OPTION_NOSPLASH):
            params.append("-nosplash")
        if ui_opts.get("skipintro", DefaultConfig.UI_OPTION_SKIPINTRO):
            params.append("-skipintro")

        # Add performance options
        perf_opts = performance_options or {}
        if perf_opts.get("cpu_count", DefaultConfig.PERF_OPTION_CPU_COUNT) > 0:
            params.append(f"-cpuCount={perf_opts['cpu_count']}")
        if (
            perf_opts.get("exthreads", DefaultConfig.PERF_OPTION_EXTHREADS)
            != DefaultConfig.PERF_OPTION_EXTHREADS
        ):
            params.append(f"-exThreads={perf_opts['exthreads']}")
        if perf_opts.get("malloc_system", DefaultConfig.PERF_OPTION_MALLOC_SYSTEM):
            params.append("-malloc=system")
        if perf_opts.get("winxp", DefaultConfig.PERF_OPTION_WINXP):
            params.append("-winxp")
        if perf_opts.get("nologs", DefaultConfig.PERF_OPTION_NOLOGS):
            params.append("-nologs")

        # Add extra parameters (shlex: quoted arguments may contain spaces)
        if extra_params:
            try:
                params.extend(shlex.split(extra_params))
            except ValueError as e:
                logging.warning("Malformed extra launch parameters ignored: %s", e)

        if player_name:
            params.append(f"-name={player_name}")

        if mod_string:
            # mod_string already contains "-mod=" prefix from _build_mod_string
            params.append(mod_string)

        return params

    def _flatpak_display_env_args(self) -> list[str]:
        """Build ``--env`` args honoring the ``steam_display_backend`` preference.

        Mirrors the backend resolution of
        ``SteamIntegrationService._build_base_steam_environment`` so a
        Flatpak game launch does not force Wayland on X11 users.
        """
        backend = self.preferences_controller.get(
            "steam_display_backend", DefaultConfig.STEAM_DISPLAY_BACKEND
        )
        if backend == "auto":
            backend = "wayland" if is_wayland_session() else ""

        if backend == "wayland":
            return [
                f"--env={SDL_VIDEODRIVER}=wayland,x11",
                f"--env={QT_QPA_PLATFORM}=wayland",
                f"--env={GDK_BACKEND}=wayland",
            ]
        if backend == "x11":
            return [
                f"--env={SDL_VIDEODRIVER}=x11",
                f"--env={QT_QPA_PLATFORM}=xcb",
                f"--env={GDK_BACKEND}=x11",
            ]
        return []

    @staticmethod
    def _mask_password_in_params(params: list[str]) -> list[str]:
        """Mask ``?password=`` values in launch params for safe logging."""
        return [
            p.split("?password=", 1)[0] + "?password=***" if "?password=" in p else p
            for p in params
        ]

    @staticmethod
    def _build_steam_url_from_params(app_id: str, params: list[str]) -> str:
        """Construct the full steam://run/ URL from pre-built parameters."""
        base_url = f"steam://run/{app_id}//"

        # URL-encode the parameters
        encoded_params = " ".join(urllib.parse.quote(p) for p in params)

        return f"{base_url}{encoded_params}"

    def validate_game_files(self) -> None:
        """Triggers Steam's file integrity verification for the game."""
        game_app_id = get_game_app_id(self.preferences_controller)
        validate_url = f"steam://validate/{game_app_id}"

        logging.info("DayZQt.validate_game_files() called - APP ID: %s", game_app_id)
        logging.info("Generated Steam validation URL: %s", validate_url)

        try:
            logging.info("Triggering Steam file integrity verification for DayZ")
            self.external_link_service.open_url(validate_url)
            logging.info("Steam file verification URL opened successfully")
        except (OSError, RuntimeError, ValueError) as e:
            logging.error("Failed to trigger Steam file verification: %s", e)
            raise RuntimeError(f"Could not open Steam file verification: {e}") from e
